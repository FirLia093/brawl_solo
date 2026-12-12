from collections import Counter
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from event_admin import fleet
from event_admin.common import write
from event_admin.solo import audit_solo, draw_solo
import league
from isolated import CpuBudget


def meter(name):
    host = dict(machine=name, cpu="fixture", topology=[
        dict(cpu=i, core=i, efficiency_class=1) for i in range(3)])
    row = dict(rate=1000, ratio_samples=[1000]*8, participants=2,
               windows={str(t): {"process_ms_samples": [t]*8} for t in (2,8,10,12,18,20,22,30)})
    doc = dict(version=2, passed=True, host=host, samples=8, cycles_per_ms={"0":1000,"1":1000},
               load_sync="barrier-v1", soak_seconds=30,
               isolated_windows={k:deepcopy(row) for k in ("0","1")},
               concurrent_measurements={k:deepcopy(row) for k in ("0","1")})
    doc["previous_run"] = deepcopy(doc)
    for mode in ("isolated_windows", "concurrent_measurements"):
        for m in doc["previous_run"][mode].values():
            m["ratio_samples"][0] -= 1
    return doc


class FleetTests(unittest.TestCase):
    def test_whole_pairs_and_per_opponent_balance(self):
        roster, maps = [str(i) for i in range(10)], ["solo_m04","solo_m05","solo_m06"]
        doc = dict(version=5, roster=roster, maps=maps, variants=4, key="partition", rehearsal=False,
                   distribution=dict(version=1, nodes=4, workers_per_node=2),
                   rows=draw_solo(roster, maps, 4, "partition"))
        audit_solo(doc)
        nodes = fleet.partitions(doc)
        self.assertEqual([len(p) for p in nodes], [5400]*4)
        self.assertEqual(len({r["id"] for part in nodes for r in part}), 21600)
        for part in nodes:
            self.assertEqual(set(Counter(r["pair_id"] for r in part).values()), {2})
            self.assertEqual(set(Counter(tuple(sorted(r["seats"])) for r in part).values()), {120})
            for slot in (0,1):
                rows = [r for i,r in league.slot_assignments(part,2) if i == slot]
                self.assertEqual(set(Counter(r["pair_id"] for r in rows).values()), {2})
        doc["distribution"]["nodes"] = 1
        with self.assertRaisesRegex(ValueError, "node plan"):
            audit_solo(doc)

    def test_calibration_identity_and_repeat(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            paths = [str(root/"a.json"), str(root/"b.json")]
            a = meter("first")
            write(Path(paths[0]), a)
            def freeze():
                return fleet.freeze_nodes(root, dict(judge_nodes=paths, workers=1, games=40), True)
            for bad in (meter("first"), meter("FIRST")):
                write(Path(paths[1]), bad)
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    freeze()
            b = meter("second")
            for doc in (dict(b, previous_run=None), dict(b, passed=False),
                        dict(b, host=dict(b["host"], cpu="different"))):
                write(Path(paths[1]), doc)
                with self.assertRaises(ValueError):
                    freeze()
            write(Path(paths[1]), b)
            # The previous schema still validates for rehearsals, never for new formal freezes.
            with self.assertRaisesRegex(ValueError, "dispatch evidence"):
                freeze()
            self.assertEqual(len(fleet.freeze_nodes(root, dict(judge_nodes=paths, workers=1, games=40), False)), 64)
            with self.assertRaises(ValueError):
                fleet.freeze_nodes(root, dict(judge_nodes=[None,None], workers=1, games=40), True)

    def test_receipt_binds_tapes_and_blocks_missing_or_unresolved(self):
        with TemporaryDirectory() as td, closing(league.connect(Path(td)/"node.sqlite")) as conn:
            ticket = dict(node=0)
            conn.execute("INSERT INTO run VALUES (?)", (json.dumps(ticket),))
            conn.execute("INSERT INTO games VALUES (?,?,?)", ("g","{}",b"tape"))
            original = fleet._receipt(conn,ticket,["g"])
            with self.assertRaisesRegex(ValueError, "identity"):
                fleet._receipt(conn,dict(node=1),["g"])
            for expected in ([], ["g","h"], ["g","g"]):
                with self.assertRaisesRegex(ValueError, "missing"):
                    fleet._receipt(conn,ticket,expected)
            conn.execute("UPDATE games SET tape=?", (b"changed",))
            self.assertNotEqual(original, fleet._receipt(conn,ticket,["g"]))
            conn.execute("INSERT INTO incidents VALUES (?,?,?)", ("g","utc","crash"))
            with self.assertRaisesRegex(ValueError, "incident"):
                fleet._receipt(conn,ticket,["g"])

    def test_cpu_ruling_uses_per_node_rate(self):
        budget = CpuBudget(1000)
        budget.account(1000, 1)
        budget.account(11000,10)
        item = budget.summary() | dict(process_cpu_ms=12, tail_cpu_ms=1,
            meter_trace=dict(cycles_per_ms=1000, replies=[[1000,1000],[11000,10000]], exit_cycles=12000))
        fleet._verify_cpu(item, [])
        item["meter_trace"]["replies"][1][0] += 1
        with self.assertRaisesRegex(ValueError, "CPU"):
            fleet._verify_cpu(item, [])

    def test_reject_foreign_ticket_before_accessing_binaries(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            write(root/"ticket.json",dict(node=1))
            with self.assertRaisesRegex(ValueError, "ticket"):
                fleet.evaluate(root,root/"db.sqlite","0"*64)
            self.assertFalse((root/"db.sqlite").exists())
