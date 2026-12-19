"""Portable regression cases for the Windows-only measurement inputs."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from cpu_policy import calibration_failures, repeat_passed, TIMING, require_current_timing
from isolated import InfrastructureFailure
from tests.test_fleet import meter
from tools.compare_cpu import calibration_context, ledger, reference, shadow, summarize


def evidence(ms):
    return dict(cycles=ms*1000, switches=0, inner_ns=ms*1000000,
                outer_ns=ms*1000000, dispatch_cycles=ms*1000)


def timed():
    doc = meter("clock-test")
    for d in (doc, doc["previous_run"]):
        d["timing"] = TIMING
        for mode in ("isolated_windows","concurrent_measurements"):
            for m in d[mode].values():
                m["fit"] = [dict(evidence(35), cycles=r*35) for r in m["ratio_samples"]]
                for t, w in m["windows"].items():
                    w["evidence"] = [evidence(int(t)) for _ in w["process_ms_samples"]]
    return doc


class ClockEvidence(unittest.TestCase):
    def test_timing_is_bound_to_both_rounds(self):
        doc = timed()
        self.assertTrue(repeat_passed(doc))
        require_current_timing(doc)
        with self.assertRaisesRegex(ValueError,"dispatch evidence"):
            require_current_timing(meter("clock-test"))
        self.assertFalse(repeat_passed(dict(doc, previous_run=meter("clock-test"))))
        del doc["timing"]
        self.assertTrue(calibration_failures(doc))

    def test_formal_nodes_require_current_evidence(self):
        from event_admin.fleet import freeze_nodes
        from event_admin.common import write
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = []
            for name in ("alpha", "beta"):
                doc = timed()
                for d in (doc, doc["previous_run"]):
                    d["host"]["machine"] = name
                path = root/(name+".json")
                write(path, doc)
                paths.append(str(path))
            self.assertEqual(len(freeze_nodes(root, dict(judge_nodes=paths, workers=1, games=40), True)),64)

    def test_fit_and_window_must_reproduce_raw_samples(self):
        for key in ("cycles","inner_ns","outer_ns","dispatch_cycles","switches"):
            doc = timed()
            doc["previous_run"]["isolated_windows"]["0"]["fit"][0][key] = -1
            self.assertFalse(repeat_passed(doc), key)
        doc = timed()
        doc["concurrent_measurements"]["1"]["windows"]["12"]["evidence"][0]["cycles"] += 1
        self.assertFalse(repeat_passed(doc))

    def test_switches_do_not_excuse_bad_measurements(self):
        doc = timed()
        w = doc["concurrent_measurements"]["1"]["windows"]["12"]
        w["evidence"][0].update(switches=1,cycles=9900)
        w["process_ms_samples"][0] = 9.9
        self.assertFalse(repeat_passed(doc))
        result = calibration_context(doc,1000)
        self.assertEqual(result["by_context"]["concurrent_measurements_switched"]["12_flags"],1)
        self.assertIn("concurrent_measurements/CPU1 12 ms",result["failures"])
        self.assertEqual(result["by_context"]["concurrent_measurements_switched"]["reference_12_flags"],1)

    def test_reference_and_fallback(self):
        self.assertEqual(reference([[1000,123,121,122,123]])["cycles_per_ms"],123)
        self.assertEqual(reference([[1000,0,121,122,123]])["cycles_per_ms"],122)
        with self.assertRaises(ValueError):
            reference([[1000,123,123],[1000,120,120]])
        with self.assertRaises(ValueError):
            reference([[1000,0,0]])

    def test_controlled_windows_and_different_decisions(self):
        rows = [[n,0,0,123,10000,99,101,10000,0] for n in (2250000,5500000,6750000,8250000,13500000)]
        rows += [[2250000,0,1,123,10000,200,201,10000,1]]
        rows += [[4096,t,0,1,t*1000,t*10,t*10+1,t*1000,0] for t in (8,10,12,18,20,22)]
        raw = {"4": dict(header=[10000,1000,1000,1000,1000], rows=rows)}
        result = summarize(raw,{"4":990},1)
        self.assertEqual(result["samples"],12)
        self.assertEqual(result["groups"]["fixed_uninterrupted"]["different_at_10"],5)
        self.assertEqual(result["groups"]["sleep_switched"]["reference_below_inner_by_1ms"],1)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            summarize(raw,{"4":990},2)
        rows[5][3] += 1
        with self.assertRaisesRegex(ValueError, "states"):
            summarize(raw,{"4":990},1)

    def test_same_cumulative_counts_compare_actual_policies(self):
        replies = [[1000,50],[11000,20],[31000,40],[32000,50]]
        self.assertEqual(shadow(replies,1000)[0],[(1,"cpu_timeout",False)])
        self.assertEqual(shadow(replies,999)[0],[(0,"cpu_timeout",False),(1,"cpu_timeout",True)])
        with self.assertRaises(InfrastructureFailure):
            shadow([[100,0],[99,0]],1000)

    def test_readonly_ledger_rejects_unresolved_or_changed_evidence(self):
        replies = [[1000,50],[11000,20]]
        _, resource = shadow(replies,1000)
        resource.update(process_cpu_ms=12,meter_trace=dict(replies=replies,cycles_per_ms=1000,exit_cycles=12000))
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"run.sqlite"
            db = sqlite3.connect(path)
            try:
                db.execute("CREATE TABLE games(result)")
                db.execute("CREATE TABLE incidents(id)")
                def record():
                    return json.dumps(dict(players=[dict(resources=resource)]))
                db.execute("INSERT INTO games VALUES (?)",(record(),))
                db.commit()
                before = path.read_bytes()
                self.assertEqual(ledger(path,999)["changed_seats"],1)
                self.assertEqual(before,path.read_bytes())
                db.execute("INSERT INTO incidents VALUES (1)")
                db.commit()
                with self.assertRaisesRegex(ValueError,"incident"):
                    ledger(path,999)
                db.execute("DELETE FROM incidents")
                resource["cpu_timeouts"] = 5
                db.execute("UPDATE games SET result=?",(record(),))
                db.commit()
                with self.assertRaisesRegex(ValueError,"mismatch"):
                    ledger(path,999)
            finally:
                db.close()
