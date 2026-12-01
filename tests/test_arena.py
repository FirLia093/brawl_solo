import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from ai_arena.batch import load_batch
from ai_arena.build import build_cpp, find_compiler
from ai_arena.data import read_document, sha256
from ai_arena.referee import Limits, Match, Player, play, verify_replay
from ai_arena.registry import load_game
from ai_arena.runner import Artifact, STDERR_TAIL

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
ADAPTER = "tests.stub_adapter"
GAME = "interface-stub"
NORMAL_BOT = Artifact.read(TESTS / "stub_bot.py")


def python_bot(source):
    content = source.encode("utf-8")
    return Artifact("python", content, sha256(content))


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "ai_arena", *map(str, args)], cwd=ROOT,
                          capture_output=True, encoding="utf-8", timeout=30)


class ArenaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.adapter = load_game(GAME, [ADAPTER])

    def match(self, *bots, limits=Limits()):
        players = tuple(Player(str(index), bot) for index, bot in enumerate(bots))
        return Match(self.adapter, "fixture", 31, players, limits)

    def test_step_modes_and_replay(self):
        for count in (2, 3):
            with self.subTest(count=count):
                result, replay = play(self.match(*[NORMAL_BOT] * count), record=True)
                scores = [row["score"] for row in result["players"]]
                self.assertEqual(scores, [7] * (count - 1) + [14])
                self.assertEqual(replay["initial"]["values"], [0] * count)
                self.assertEqual(replay["frames"][-1]["actions"], [])
                self.assertTrue(all(not row["faults"] for row in result["players"]))
                self.assertEqual(result, verify_replay(replay, self.adapter))
                changed = deepcopy(replay)
                changed["frames"][0]["actions"][0][1] = 4
                with self.assertRaisesRegex(ValueError, "state or events"):
                    verify_replay(changed, self.adapter)

    def test_terminal_faults_preserve_other_seats(self):
        bots = {
            "timeout": "import time\ntime.sleep(5)",
            "protocol": "print('ACTION 999 7', flush=True)",
            "exited": "sys.exit(3)",
            "output_limit": "print('x' * 65537, flush=True)",
        }
        for code, statement in bots.items():
            source = "import sys\nsys.stdin.readline()\nprint('READY', flush=True)\nsys.stdin.readline()\n" + statement
            with self.subTest(code=code):
                result, replay = play(self.match(python_bot(source), NORMAL_BOT,
                                                limits=Limits(2000, 300)), record=True)
                self.assertEqual(result["players"][0]["faults"], [
                    {"terminal": True, "tick": 0, "code": code},
                ])
                self.assertEqual(result["players"][1]["score"], 14)
                self.assertEqual(verify_replay(replay, self.adapter), result)

    def test_exit_before_ready_preserves_match_and_replay(self):
        result, replay = play(self.match(python_bot("raise SystemExit(7)\n"), NORMAL_BOT), record=True)
        self.assertEqual(result["players"][0]["faults"], [
            {"terminal": True, "tick": None, "code": "exited"},
        ])
        self.assertEqual(verify_replay(replay, self.adapter), result)

    def test_illegal_action_uses_fallback_for_only_that_step(self):
        bot = python_bot(
            "import sys\nsys.stdin.readline()\nprint('READY', flush=True)\n"
            "for line in sys.stdin:\n"
            "    tick = line.split()[1]\n"
            "    print(f'ACTION {tick} {99 if tick == \"0\" else 7}', flush=True)\n"
            "    print('x' * 15000, file=sys.stderr, flush=True)\n"
        )
        result, _ = play(self.match(NORMAL_BOT, bot))
        self.assertEqual(result["players"][1]["score"], 7)
        self.assertEqual(result["players"][1]["faults"], [
            {"terminal": False, "tick": 0, "code": "illegal_action"},
        ])
        self.assertLessEqual(len(result["players"][1]["stderr_tail"]), STDERR_TAIL)

    def test_batch_cli_and_replay_cli(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            config = {
                "batch_version": 1,
                "players": {"甲": str(TESTS / "stub_bot.py"), "乙": str(TESTS / "stub_bot.py")},
                "matches": [
                    {"id": key, "game": GAME, "map": "fixture", "seed": 6, "seats": seats}
                    for key, seats in [("one", ["甲", "乙"]), ("two", ["乙", "甲"])]
                ],
            }
            path = output / "batch.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            call = run_cli("batch", path, "--adapter", ADAPTER, "--trusted-local",
                           "--workers", 2, "--replay-dir", output)
            self.assertEqual(call.returncode, 0, call.stderr)
            results = {row["match_id"]: row for row in map(json.loads, call.stdout.splitlines())}
            self.assertEqual(set(results), {"one", "two"})
            for key, result in results.items():
                replay_path = output / f"{key}.json.gz"
                self.assertEqual(read_document(replay_path)["result"], result)
                verification = run_cli("replay", replay_path, "--adapter", ADAPTER, "--verify")
                self.assertEqual(verification.returncode, 0, verification.stderr)
                self.assertEqual(json.loads(verification.stdout), {"verified": True, "result": result})
            duplicate = run_cli("batch", path, "--adapter", ADAPTER, "--trusted-local", "--replay-dir", output)
            self.assertNotEqual(duplicate.returncode, 0)
            self.assertIn("already exists", duplicate.stderr)
            config["matches"][1]["id"] = "ONE"
            path.write_text(json.dumps(config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate match ID"):
                load_batch(path, [ADAPTER])

    def test_play_cli_requires_trusted_local(self):
        args = ("play", "--game", GAME, "--adapter", ADAPTER, "--map", "fixture",
                "--bot", f"A={TESTS / 'stub_bot.py'}", "--bot", f"B={TESTS / 'stub_bot.py'}")
        self.assertNotEqual(run_cli(*args).returncode, 0)
        run = run_cli(*args, "--trusted-local")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["execution"], "trusted-local")

    def test_cpp_build_cache_and_match(self):
        try:
            compiler = find_compiler()
        except ValueError as exc:
            self.skipTest(str(exc))
        with TemporaryDirectory() as directory:
            cache = Path(directory)
            source = TESTS / "stub_bot.cpp"
            header = ROOT / "sdk" / "arena_bot.hpp"
            compiled = run_cli("build", source, "--header", header, "--cache", cache, "--trusted-local")
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            built = json.loads(compiled.stdout)
            self.assertFalse(built["cache_hit"])
            template = build_cpp(TESTS / "arena_template.cpp", [header], cache, compiler, 60)
            self.assertTrue(Path(template["artifact"]).is_file())
            hit = build_cpp(source, [header], cache, compiler, 60)
            self.assertTrue(hit["cache_hit"])
            self.assertEqual(built["sha256"], hit["sha256"])
            copied = cache / header.name
            copied.write_bytes(header.read_bytes() + b"\n// fixture cache invalidation\n")
            changed = build_cpp(source, [copied], cache, compiler, 60)
            self.assertNotEqual(changed["artifact"], built["artifact"])
            invalid = cache / "invalid.cpp"
            invalid.write_text("int !!!", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "compilation failed"):
                build_cpp(invalid, [], cache, compiler, 60)
            bot = Artifact.read(Path(built["artifact"]))
            result, _ = play(self.match(NORMAL_BOT, bot))
            self.assertEqual(result["players"][1]["faults"], [])
            self.assertEqual(result["players"][1]["score"], 14)


if __name__ == "__main__":
    unittest.main()
