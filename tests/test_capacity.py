import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cpu_policy import Calibration
from event_admin.solo import draw_solo
from isolated import paired_slot
from league import slot_assignments
from tools.bench_referee import benchmark_rows


class CapacityTests(unittest.TestCase):
    def test_all_formal_blocks_have_equal_core_exposure(self):
        for seeds in (4, 6):
            with self.subTest(seeds=seeds):
                self.check_core_exposure(seeds)

    def check_core_exposure(self, seeds):
        roster = [str(i) for i in range(10)]
        rows = draw_solo(roster, ["solo_m04", "solo_m05", "solo_m06"], seeds, "audit")
        assignments = list(slot_assignments(rows, 2))
        self.assertEqual(len(assignments), 5400 * seeds)
        from ai_arena.referee import first_request_seat
        exposure = {name: [0]*4 for name in roster}
        asked_first = dict.fromkeys(roster, 0)
        for (slot, a), (other, b) in zip(assignments[::2], assignments[1::2]):
            self.assertEqual((slot, a["pair_id"]), (other, b["pair_id"]))
            for row in (a, b):
                initial = first_request_seat(row["setup"])
                asked_first[row["seats"][initial]] += 1
                self.assertEqual(first_request_seat(row["setup"], 1), 1 - initial)
            self.assertNotEqual(a["seats"][first_request_seat(a["setup"])],
                                b["seats"][first_request_seat(b["setup"])])
            cores = (2*slot, 2*slot+1)
            first = paired_slot(a["id"], a["seats"], cores)
            second = paired_slot(b["id"], b["seats"], cores)
            self.assertEqual(a["seats"], b["seats"][::-1])
            by_player = dict(zip(b["seats"], second))
            for name, x in zip(a["seats"], first):
                y = by_player[name]
                self.assertNotEqual(x, y)
                exposure[name][x] += 1
                exposure[name][y] += 1
        self.assertEqual(set(asked_first.values()), {540 * seeds})
        self.assertTrue(all(v == [270 * seeds]*4 for v in exposure.values()))

    def test_bench_has_complete_same_map_pairs(self):
        maps = ["solo_m01", "solo_m02", "solo_m03"]
        rows = benchmark_rows(2, 120, maps)
        self.assertEqual(len({(r["map"],r["setup"]["hero"],r["setup"]["kit"]) for r in rows}), 60)
        for a, b in zip(rows[::2], rows[1::2]):
            self.assertEqual((a["map"],a["seed"],a["pair_id"]), (b["map"],b["seed"],b["pair_id"]))
            self.assertEqual(a["setup"], b["setup"])
            self.assertEqual(a["seats"], b["seats"][::-1])
        sample = benchmark_rows(2, 12, maps)
        self.assertEqual({row["map"] for row in sample}, set(maps))
        self.assertEqual({row["setup"]["hero"] for row in sample}, set(range(5)))
        self.assertEqual({row["setup"]["kit"] for row in sample}, set(range(4)))
        with self.assertRaises(ValueError):
            benchmark_rows(2, 5, maps)

    def test_calibration_requires_original_measurements(self):
        machine = {"topology": [dict(cpu=i, core=i, efficiency_class=1) for i in range(3)]}
        measurement = dict(rate=1000, ratio_samples=[1000]*8, ratio_relative_spread=0,
                           windows={str(t): {"process_ms_samples": [t]*8} for t in (2,8,10,12,18,20,22,30)})
        base = dict(version=2, passed=True, host=machine, samples=8, cycles_per_ms={"0":1000,"1":1000},
                    isolated_windows={k:deepcopy(measurement) for k in ("0","1")},
                    concurrent_measurements={k:deepcopy(measurement) for k in ("0","1")})
        with TemporaryDirectory() as temp, patch("cpu_policy.host",return_value=machine):
            path = Path(temp)/"calibration.json"
            path.write_text(json.dumps(base))
            self.assertEqual(Calibration(path).slots(2,1), [((0,1000),(1,1000))])
            with self.assertRaisesRegex(ValueError, "repeat"):
                Calibration(path).slots(2,1,exact=True,require_repeat=True)
            base["previous_run"] = deepcopy(base)
            path.write_text(json.dumps(base))
            with self.assertRaisesRegex(ValueError, "repeat"):
                Calibration(path).slots(2,1,exact=True,require_repeat=True)
            for mode in ("isolated_windows", "concurrent_measurements"):
                for m in base["previous_run"][mode].values():
                    m["ratio_samples"][0] -= 1
            path.write_text(json.dumps(base))
            self.assertEqual(Calibration(path).slots(2,1,exact=True,require_repeat=True), [((0,1000),(1,1000))])
            with self.assertRaisesRegex(ValueError, "exact core set"):
                Calibration(path).slots(1,1,exact=True)
            base["concurrent_measurements"]["1"]["windows"]["12"]["process_ms_samples"][2] = 9
            path.write_text(json.dumps(base))
            with self.assertRaises(ValueError):
                Calibration(path)
