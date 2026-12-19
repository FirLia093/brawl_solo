import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ai_arena.referee import Match, Player, play
from ai_arena.registry import load_game
from ai_arena.runner import Artifact, BotFault
from engine import Game
from event_admin.solo import audit_solo, draw_solo
from isolated import CpuBudget, InfrastructureFailure
from engine.maps import seeded_spawns
from retake import block


class CpuPolicy(unittest.TestCase):
    def setUp(self):
        self.budget = CpuBudget(1000)
        self.budget.account(500, 1)

    def account(self, cycles):
        try:
            self.budget.account(self.budget.previous + cycles, 0)
        except BotFault as exc:
            self.assertEqual(exc.code, "cpu_timeout")
            return exc.terminal
        return None

    def test_boundaries_and_no_credit(self):
        self.assertIsNone(self.account(10000))
        self.assertFalse(self.account(20000))
        self.assertIsNone(self.account(0))
        self.assertFalse(self.account(20000))
        self.assertEqual(self.budget.summary()["cpu_excess_ms"], 20)
        self.assertTrue(self.account(10001))
        self.assertEqual(self.budget.termination_reason, "game_excess")

    def test_twentieth_timeout(self):
        for _ in range(19):
            self.assertFalse(self.account(10001))
            self.assertIsNone(self.account(1))
        self.assertTrue(self.account(10001))
        self.assertEqual(self.budget.termination_reason, "timeout_count")

    def test_severe_and_infrastructure(self):
        self.assertTrue(self.account(20001))
        self.assertEqual(self.budget.termination_reason, "single_step")
        with self.assertRaises(InfrastructureFailure):
            self.budget.account(0, 0)

    def test_separate_wall_windows_and_stable_result_order(self):
        from ai_arena.referee import _exchange
        from unittest.mock import Mock
        sessions = [Mock(), Mock()]
        log = []
        for i, session in enumerate(sessions):
            session.send.side_effect = lambda data: log.append(data)
            session.receive.side_effect = lambda start, end: (start, end)
        with patch("ai_arena.referee.perf_counter", side_effect=[10, 11]):
            replies = list(_exchange([0, 1], ["left", "right"], sessions, 250, first=1))
        self.assertEqual(log, ["right", "left"])
        self.assertEqual(replies, [(0, (11, 11.25)), (1, (10, 10.25))])

    def test_writer_delay_and_unsolicited_reply(self):
        from ai_arena.runner import PipeBot
        from queue import Queue
        from threading import Event
        from unittest.mock import Mock
        session = PipeBot.__new__(PipeBot)
        session.offered, session.stdout, session.overflow = Queue(), Queue(), Event()
        session.writer_closed, session.read_error, session.process = Event(), None, Mock()
        session.process.poll.return_value = None
        with patch("ai_arena.runner.time.perf_counter", return_value=21):
            with self.assertRaisesRegex(RuntimeError, "host deadline"):
                session.receive(20, 20.25)
            for arrival, expected in [(20.36, "OK"), (20.1, "unsolicited_output"), (20.46, "timeout")]:
                session.offered.put(20.2)
                session.stdout.put((arrival, b"OK\n", None))
                if expected == "OK":
                    self.assertEqual(session.receive(20, 20.25), expected)
                else:
                    with self.assertRaisesRegex(BotFault, expected):
                        session.receive(20, 20.25)

    def test_protocol_precedence(self):
        from tests.stub_adapter import SPEC
        game = load_game(SPEC.id, ["tests.stub_adapter"])
        artifact = Artifact("native", b"", "")
        players = tuple(Player(n, artifact) for n in ("a", "b"))

        class BothFaults:
            stderr_tail = b""
            def send(self, msg):
                self.init = msg.startswith(b"INIT")
            def receive(self, started, deadline):
                if self.init:
                    return "READY"
                exc = BotFault("cpu_timeout", terminal=False)
                exc.reply = "ACTION 0 {invalid"
                raise exc
            def stop(self): pass
            def close(self): pass
            def diagnostics(self): return {}

        result, _ = play(Match(game, "fixture", 0, players), session_factory=lambda *args: BothFaults())
        for p in result["players"]:
            self.assertEqual(p["faults"], [dict(tick=0, code="protocol", terminal=True)])


class SpawnSchedule(unittest.TestCase):
    def test_seed_and_mirror(self):
        def game(seed, order):
            return Game("solo_m01", seed, 2, setup=dict(hero=4, kit=3, spawn_indices=order))
        a, b = game(1, [0, 1]), game(1, [1, 0])
        self.assertEqual(a.spawns, [(1.855, 5.84), (15.145, 9.16)])
        self.assertEqual(a.spawns, b.spawns)
        self.assertEqual(a.people[0]["pos"], b.people[1]["pos"])
        self.assertEqual(a.snapshot(), game(1, [0, 1]).snapshot())
        self.assertEqual(game(0, [0, 1]).spawn_attempt, 0)
        edge = game(2**64-1, [0, 1])
        self.assertTrue(all(edge.standable(p) for p in edge.spawns))
        for invalid in (True, -1, 2**64):
            with self.assertRaises(ValueError):
                game(invalid, [0, 1])

    def test_rejected_attempts_fall_back(self):
        rows = ["#################", "#.#############.#", "#################"]
        walls = {(x, y) for y, row in enumerate(rows) for x, t in enumerate(row) if t == "#"}
        with patch("engine.maps.hashlib.sha256", return_value=SimpleNamespace(digest=lambda: bytes(32))) as digest:
            points, attempts = seeded_spawns(rows, walls, [[1, 1], [15, 1]], 1)
        self.assertEqual(points, [(1.5, 1.5), (15.5, 1.5)])
        self.assertEqual((attempts, digest.call_count), (0, 32))

    def test_common_pool_and_complete_swaps(self):
        maps, roster = ["solo_m04", "solo_m05", "solo_m06"], ["a","b","c"]
        for count in (1,6,9):
            rows = draw_solo(roster, maps, count, "commit")
            doc = dict(version=5, roster=roster, maps=maps, variants=count, key="commit", rows=rows)
            self.assertEqual(len(audit_solo(doc)), 3*3*count*20)
            self.assertEqual(block(rows[0]), block(rows[1]))
            rows[0]["seed"] ^= 1
            with self.assertRaises(ValueError):
                audit_solo(doc)


    def test_archived_and_current_seat_assignments(self):
        maps = ["solo_m01"]
        rows = draw_solo(["a","b"], maps, 1, "version-test", version=4)
        doc = dict(key="version-test", version=4, roster=["a","b"], maps=maps, variants=1, rows=rows)
        self.assertEqual(len(audit_solo(doc)), 20)
        with self.assertRaisesRegex(ValueError, "swap protocol seats"):
            audit_solo(doc | {"version":5})

    def test_public_check_seed_grid(self):
        from match import plan
        args = SimpleNamespace(command="check", map="all", seed=None, seeds=[0, 1, 2**64-1],
                               initial=None, side=None, hero=None, gadget=None, star=None, games=None)
        rows = plan(args)
        self.assertEqual(len(rows), 360)
        self.assertEqual(len({(r.map,r.seed,r.hero,r.gadget,r.star,r.spawn_a) for r in rows}), 360)
        for bad in ([], [0,0], [-1], [2**64]):
            with self.assertRaises(ValueError):
                plan(SimpleNamespace(**(vars(args) | {"seeds": bad})))
        for extra in ({"seed": 0}, {"initial":"all"}):
            with self.assertRaises(ValueError):
                plan(SimpleNamespace(**(vars(args) | extra)))

    def test_event_map_roles(self):
        m, players = ["solo_m01"], ["a", "b"]
        doc = dict(version=5, roster=players, maps=m, variants=1, key="x",
                   rows=draw_solo(players, m, 1, "x"), rehearsal=False)
        with self.assertRaisesRegex(ValueError, "blind"):
            audit_solo(doc)
        doc.update(rehearsal=True)
        audit_solo(doc)
        doc.update(maps=["solo_m04"])
        with self.assertRaisesRegex(ValueError, "public"):
            audit_solo(doc)

    def test_development_package_cannot_pass_binary_approval(self):
        from package import OUTPUT_ZIP, verify_player_kit
        with self.assertRaisesRegex(ValueError, "unexpected sparring"):
            verify_player_kit(OUTPUT_ZIP, {"bots/weak.exe": "0"*64})
        with self.assertRaisesRegex(ValueError, "inventory"):
            verify_player_kit(OUTPUT_ZIP, {"bots/"+s+".exe": "0"*64 for s in ("weak", "mid", "strong")})
