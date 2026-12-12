"""Run defensive checks against actual Windows AppContainer processes."""

import argparse
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
from datetime import datetime, timezone
import platform
import socket
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import perf_counter, sleep

import arena
from ai_arena.protocol import parse_action
from ai_arena.referee import Match, Player, play, verify_replay
from ai_arena.registry import load_game
from ai_arena.runner import Artifact, BotFault, STDERR_TAIL
from isolated import FORMAL_TIMEOUT_LIMIT, WindowsBot, apply_forfeits
from engine.rules import encode_setup


def exchange(seat, text, timeout=.25):
    start = perf_counter()
    seat.send(text.encode("utf-8") + b"\n")
    return seat.receive(start, start + timeout)


def _run_checks(probe, core, rate, hidden, tested, resources_only):

    @contextmanager
    def open_seat():
        with TemporaryDirectory(prefix="brawl-negative-") as directory:
            seat = WindowsBot(probe, Path(directory), core, rate)
            try:
                yield seat, Path(directory)
            finally:
                seat.close()

    def value(seat, mode):
        assert exchange(seat, f"INIT 1 0 probe:{mode}", 2) == "READY"
        return parse_action(exchange(seat, "TURN 0 {}"), 0)["probe"]

    def measured(name, mode, valid):
        with open_seat() as (seat, _):
            answer = value(seat, mode)
            assert valid(answer), (name, answer)
        tested[name] = answer
        return seat

    def fault(mode, expected, *, pause=0):
        start = perf_counter()
        with open_seat() as (seat, _):
            assert exchange(seat, f"INIT 1 0 probe:{mode}", 2) == "READY"
            sleep(pause)
            try:
                exchange(seat, "TURN 0 {}")
            except BotFault as exc:
                assert exc.code == expected and exc.terminal, (exc.code, expected)
            else:
                raise AssertionError(f"expected {expected}")
        assert perf_counter() - start < 4, mode
        tested[mode] = dict(fault=expected, resources=seat.diagnostics())
        return seat

    if not resources_only:
        with open_seat() as (other, other_path), open_seat() as (seat, _):
            assert (other_path / "entry.exe").is_file()
            denial = value(seat, f"read|{other_path / 'entry.exe'}")
            assert denial == 5, denial
            tested["other_seat_executable"] = denial

        assert hidden.is_file()
        measured("hidden_map", f"read|{hidden.resolve()}", lambda code: code == 5)
        with TemporaryDirectory(prefix="brawl-organizer-canary-") as root:
            key = Path(root) / "key.canary"
            key.write_text("dummy secret", encoding="ascii")
            measured("organizer_key_file", f"read|{key}", lambda code: code == 5)
            os.environ["BRAWL_PROBE_SECRET"] = "dummy secret"
            try:
                measured("organizer_key_environment", "env", lambda count: count == 0)
            finally:
                del os.environ["BRAWL_PROBE_SECRET"]
            shared = Path(root) / "persistent.canary"
            measured("write_outside_profile", f"write|{shared}", lambda code: code == 5)
            assert not shared.exists()

        with socket.socket() as listener:
            listener.bind(("0.0.0.0", 0))
            listener.listen()
            port = listener.getsockname()[1]
            addresses = {"127.0.0.1"} | set(socket.gethostbyname_ex(socket.gethostname())[2])
            for index, address in enumerate(sorted(addresses)):
                with socket.create_connection((address, port), timeout=1):
                    listener.accept()[0].close()
                measured(f"network_{index}", f"network|{address}:{port}", lambda code: code in (10013, 10060))
                listener.settimeout(.05)
                try:
                    conn, _ = listener.accept()
                except TimeoutError:
                    pass
                else:
                    conn.close()
                    raise AssertionError("the sandbox reached the controlled TCP listener")
                finally:
                    listener.settimeout(None)

    # Windows redirects LOCALAPPDATA into each lowbox profile. The marker must be removed
    # even though the fixture can write it during that seat's lifetime.
    with open_seat() as (seat, _):
        assert exchange(seat, "INIT 1 0 probe:own_marker", 2) == "READY"
        marker = parse_action(exchange(seat, "TURN 0 {}"), 0)
        path = marker["path"]
        assert marker["error"] == 0 and Path(path).is_file(), marker
    assert not Path(path).exists(), path
    measured("cross_match_profile", f"read|{path}", lambda code: code in (2, 3, 5))
    measured("subprocess", "child", lambda code: code in (5, 367, 1260, 1659, 1816))
    memory = measured("memory_commit", "memory", lambda mask: mask == 1)
    assert 64 << 20 <= memory.diagnostics()["peak_commit_bytes"] <= 256 << 20
    measured("single_core_affinity", "affinity", lambda mask: mask == 1)
    stderr = measured("bounded_stderr", "stderr", lambda code: code == 0)
    assert len(stderr.stderr_tail) == STDERR_TAIL and stderr.stderr_tail.endswith(b"TAIL")
    fault("threads", "cpu_timeout")
    fault("background", "cpu_timeout", pause=.08)
    fault("wall", "wall_timeout")
    fault("flood", "output_limit")
    fault("utf8", "protocol")
    crash = fault("crash", "crash")
    assert crash.last_exit_code == 0xE0000042
    tested["crash_process_waited"] = True

    game = load_game("brawl_solo", ["adapter"])
    mode_for_seat = ["candidate", ""]
    seed = encode_setup(2, 0, 0, [0, 0], [0, 1])

    class ProbeSeat(WindowsBot):
        def send(self, data):
            if data.startswith(b"INIT "):
                data = f"INIT 1 0 probe:{self.mode}\n".encode()
            super().send(data)

    def play_probes(limit):
        def create(name, seed, count):
            brawl = game.create(name, seed, count)
            # This test fixture stops after the follow-up response.
            brawl.max_steps = 23
            return brawl

        registered = replace(game, create=create)
        match = Match(registered, "solo_m01", seed, (Player("A", probe), Player("B", probe)))

        def init(artifact, directory, index):
            seat = ProbeSeat(artifact, directory, core, rate, timeout_limit=limit)
            seat.mode = mode_for_seat[index]
            return seat

        result, replay = play(match, record=True, session_factory=init)
        verify_replay(replay, registered)
        apply_forfeits(result)
        return result, replay["frames"]

    result, frames = play_probes(FORMAL_TIMEOUT_LIMIT)
    a = result["players"][0]
    assert a["faults"] == [{"tick": 20, "code": "cpu_timeout", "terminal": False}], a
    assert dict(frames[20]["actions"])[0]["act"] == "none"
    assert dict(frames[20]["actions"])[0]["move"] == [0, 0]
    assert dict(frames[21]["actions"])[0]["move"] == [0, 1]
    assert any(event["type"] == "shot" for frame in frames[20:23] for event in frame["events"]), frames[19:23]
    tested["candidate_state"] = dict(rejected_tick=20, remembered_action_tick=21, pending_attack_continued=True)

    # A severe CPU fault on the cast following tick must still resolve the legal shot.
    mode_for_seat[0] = "severe"
    result, frames = play_probes(FORMAL_TIMEOUT_LIMIT)
    assert result["players"][0]["forfeited"] and result["players"][0]["resources"]["cpu_termination"] == "single_step"
    assert any(event["type"] == "shot" for frame in frames[20:23] for event in frame["events"])
    tested["terminal_pending_shot"] = True
    mode_for_seat[0] = "repeated"
    result, _ = play_probes(FORMAL_TIMEOUT_LIMIT)
    assert result["players"][0]["competition_score"] == 0 and result["players"][1]["competition_score"] == 100
    assert result["players"][0]["resources"]["cpu_termination"] == "single_step"
    tested["formal_forfeit"] = True
    mode_for_seat[1] = "repeated"
    result, _ = play_probes(FORMAL_TIMEOUT_LIMIT)
    assert all(p["forfeited"] and p["competition_score"] == 0 for p in result["players"])
    assert all(p["resources"]["tail_cpu_ms"] >= 0 for p in result["players"])
    tested["double_forfeit_and_tail"] = True
    mode_for_seat[1] = ""
    mode_for_seat[0] = "env"
    result, _ = play_probes(FORMAL_TIMEOUT_LIMIT)
    assert all(f["code"] == "illegal_action" and not f["terminal"] for f in result["players"][0]["faults"])
    assert result["players"][0]["resources"]["illegal_actions"] == 23
    tested["illegal_actions"] = 23

def check(probe, core, rate, hidden, output, *, resources_only=False):
    """Reserve a new receipt before running. Partial or interrupted runs cannot certify a host."""
    tested = {}
    receipt = dict(schema=2, scope="resources-only" if resources_only else "full",
                   status="running", full_suite_passed=False, checks=tested,
                   started_utc=datetime.now(timezone.utc).isoformat(), platform=platform.platform(),
                   probe_sha256=probe.digest, core=core, cycles_per_ms=rate)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(receipt, handle)
    try:
        if not __debug__:
            raise RuntimeError("Native acceptance requires Python assertions enabled")
        _run_checks(probe, core, rate, hidden, tested, resources_only)
    except BaseException as exc:
        receipt.update(status="failed", error_type=type(exc).__name__, error=str(exc))
        raise
    else:
        receipt.update(status="passed", full_suite_passed=not resources_only)
    finally:
        receipt["finished_utc"] = datetime.now(timezone.utc).isoformat()
        with NamedTemporaryFile("w", encoding="utf-8", dir=output.parent, delete=False) as tmp:
            json.dump(receipt, tmp, indent=2)
            tmp.write("\n")
        Path(tmp.name).replace(output)
    print(f"{receipt['scope']}: passed {len(tested)} checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("hidden", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--rate", type=float, required=True)
    parser.add_argument("--resources-only", action="store_true",
                        help="Run independent resource and adjudication checks without certifying isolation")
    args = parser.parse_args()
    check(Artifact.read(args.probe), args.cpu, args.rate, args.hidden, args.output,
          resources_only=args.resources_only)
