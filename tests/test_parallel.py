from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace
import unittest

from ai_arena.data import decode, encode
from ai_arena.referee import _paired_sessions
from ai_arena.runner import BotFault, PipeBot
from cpu_policy import primary_cores, valid_core_set, repeat_passed
from isolated import InfrastructureFailure


class ParallelSeats(unittest.TestCase):
    players = [SimpleNamespace(artifact=0), SimpleNamespace(artifact=1)]

    def test_start_and_close_are_concurrent_and_ordered(self):
        ready, done = Barrier(2, timeout=3), Barrier(2, timeout=3)
        def create(artifact, directory, seat):
            ready.wait()
            return SimpleNamespace(path=directory, seat=seat, close=done.wait)
        with _paired_sessions(self.players, create) as seats:
            self.assertEqual([s.seat for s in seats], [0, 1])
            self.assertNotEqual(seats[0].path, seats[1].path)
            self.assertTrue(all(s.path.is_dir() for s in seats))
        self.assertTrue(all(not s.path.exists() for s in seats))

    def test_partial_start_failure_and_teardown(self):
        for failure in (InfrastructureFailure("host"), BotFault("invalid_executable")):
            closed = Event()
            paths = []
            def create(artifact, directory, seat):
                paths.append(directory)
                if not seat:
                    raise failure
                return SimpleNamespace(close=closed.set)
            if isinstance(failure, BotFault):
                with _paired_sessions(self.players, create) as seats:
                    self.assertIs(seats[0], failure)
            else:
                with self.assertRaisesRegex(InfrastructureFailure, "host"):
                    with _paired_sessions(self.players, create):
                        self.fail("host error was swallowed")
            self.assertTrue(closed.is_set())
            self.assertFalse(any(path.exists() for path in paths))

    def test_cleanup_failure_still_closes_other_seat(self):
        closed = []
        def create(artifact, directory, seat):
            def close():
                closed.append(seat)
                if seat == 0:
                    raise InfrastructureFailure("cleanup")
            return SimpleNamespace(close=close)
        with self.assertRaisesRegex(InfrastructureFailure, "cleanup"):
            with _paired_sessions(self.players, create):
                pass
        self.assertCountEqual(closed, [0, 1])

    def test_one_outstanding_write(self):
        seat = object.__new__(PipeBot)
        seat.pending_write = True
        with self.assertRaisesRegex(RuntimeError, "outstanding"):
            seat.send(b"test")

    def test_shared_codec_is_strict_and_thread_safe(self):
        def check(i):
            value = {"信息": [i, {"tick": i + .5}]}
            self.assertEqual(decode(encode(value)), value)
            for invalid in ('{"a":1,"a":2}', 'NaN', '1e999', 'Infinity', '{}{}'):
                with self.assertRaises(ValueError):
                    decode(invalid)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(check, range(100)))


class CoreSelection(unittest.TestCase):
    def test_siblings_never_count_twice(self):
        machine = {"topology": [dict(cpu=i, core=i//2, efficiency_class=int(i<4)) for i in range(6)]}
        self.assertEqual(primary_cores(machine), [0, 2])
        for cores in [[1, 3], [0, 3]]:
            self.assertTrue(valid_core_set(machine, cores))
        for cores in ([], [0, 1], [2, 2], [0, 4], [0, 8], [True, 2]):
            self.assertFalse(valid_core_set(machine, cores))
        for row in machine["topology"]:
            row["efficiency_class"] = 1
        self.assertFalse(valid_core_set(machine, [0, 5]))

    def test_incompatible_repeats(self):
        first = dict(passed=True, cycles_per_ms={"1":1, "3":1}, soak_seconds=30, load_sync="barrier-v1")
        for change in (dict(soak_seconds=5), dict(load_sync=None), dict(cycles_per_ms={"3":1,"1":1})):
            self.assertFalse(repeat_passed(dict(first, previous_run=first, **change)))
