"""Regression tests for jointly eliminated seats, equal weights and entire-block reruns."""

import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from legacy.analysis_scores import summarize
from legacy.diagnostics import indicators
from league import audit, connect, encode, seal, unpack
from retake import prepare
from legacy.schedule import draw
from engine.maps import MAPS
from isolated import CpuBudget, apply_forfeits
from ai_arena.runner import BotFault


def tied_results(rows):
    for row in rows:
        yield dict(players=[dict(id=n, score=50, faults=[]) for n in row["seats"]])


class Tournament(unittest.TestCase):
    def test_legacy_solo_draw_and_score_with_complete_map_pool(self):
        public = MAPS["solo_m01"]
        with patch.dict(MAPS, {f"solo_m{i:02d}": public for i in (4, 5, 6)}):
            rows = draw("solo-audit", "solo")
            self.assertEqual(audit(rows, "solo"), dict(duel=64800, survival=0, groups=0, matches=64800))
            report = summarize(rows, tied_results(rows), "solo")
            self.assertTrue(all(r["total"] == r["duel"] == 50 for r in report["standings"]))

    def test_hidden_replay_requires_private_external_destination(self):
        import league
        with TemporaryDirectory() as tmp:
            db = Path(tmp)/"ledger.sqlite"
            with closing(connect(db)) as conn:
                conn.execute("INSERT INTO games(id,result,tape) VALUES(?,?,?)",
                             ("one", '{"map":"solo_m04"}', b""))
                conn.commit()
            args = argparse.Namespace(db=db, id="one", output=Path(tmp)/"share.json.gz")
            with self.assertRaisesRegex(ValueError, "only public"):
                league.replay(args)
            args.private, args.output = True, Path(league.__file__).parent/"hidden.json.gz"
            with self.assertRaisesRegex(ValueError, "outside"):
                league.replay(args)

    def test_archived_public_and_unknown_maps(self):
        from ai_arena.data import guard_private_replay
        target = Path(__file__).resolve().parent / "unused.json"
        guard_private_replay("practice_survival_open", target, False)
        with self.assertRaisesRegex(ValueError, "only public"):
            guard_private_replay("practice_unknown", target, False)
        with TemporaryDirectory() as tmp:
            guard_private_replay("solo_m04", Path(tmp)/"unused.json", True)

    def test_cpu_accounting_and_forfeit(self):
        budget = CpuBudget(100, 1)
        budget.account(800, 10)
        budget.account(900, 2)
        budget.account(1900, 11)
        with self.assertRaises(BotFault) as fault:
            budget.account(2901, 11)
        self.assertEqual(fault.exception.code, "cpu_timeout")
        self.assertTrue(fault.exception.terminal)
        self.assertEqual(budget.summary()["init_cpu_ms"], 8)
        self.assertEqual(budget.summary()["cpu_timeouts"], 1)
        result = dict(players=[dict(score=100, faults=[{"terminal": True}]), dict(score=0, faults=[])])
        apply_forfeits(result)
        self.assertEqual([p["competition_score"] for p in result["players"]], [0, 100])
        result["players"][1]["faults"].append({"terminal": True})
        apply_forfeits(result)
        self.assertEqual([p["competition_rank"] for p in result["players"]], [None, None])

    def test_shared_places_and_denominators(self):
        rows = draw("equal-policies", "demo")
        report = summarize(rows, tied_results(rows), "demo")
        self.assertEqual(len(report["standings"]), 10)
        self.assertTrue(all(p["rank"] == 1 and p["total"] == 50 for p in report["standings"]))
        cell = next(p for p in report["performance"] if p["seats"] == 5)
        self.assertAlmostEqual(cell["indicators"]["first_share"]["value"], .2)
        self.assertAlmostEqual(cell["indicators"]["top_two_share"]["value"], .4)
        self.assertIsNone(indicators(Counter(), 2, 0, 0)["damage_per_attack"]["value"])

    def test_hero_mode_weights(self):
        rows = draw("weights", "demo")
        first = rows[0]["seats"][0]
        results = list(tied_results(rows))
        for row, result in zip(rows, results):
            if len(row["seats"]) == 2:
                for p in result["players"]:
                    p["score"] = 100 if p["id"] == first else 0
        report = summarize(rows, results, "demo")
        entry = next(p for p in report["standings"] if p["name"] == first)
        self.assertEqual((entry["duel"], entry["survival"], entry["total"]), (100, 50, 75))

    def test_duplicate_rotations_rejected(self):
        rows = draw("duplicate", "demo")
        rows[-1] = rows[-2] | {"id": rows[-1]["id"]}
        with self.assertRaises(ValueError):
            audit(rows, "demo")

    def test_entire_block_retake(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sealed = root / "demo.gz"
            seal(argparse.Namespace(key="audit", profile="demo", output=sealed))
            doc, digest = unpack(sealed)
            original = root / "initial.sqlite"
            with closing(connect(original)) as db, db:
                db.execute("INSERT INTO run VALUES (?)", (encode(dict(schedule=digest)),))
                db.executemany("INSERT INTO games VALUES (?, '{}', X'00')", ((r["id"],) for r in doc["rows"]))
            for index, size in ((0,2), (100,25)):
                new = root / f"new-{size}.sqlite"
                ids = prepare(sealed, original, new, doc["rows"][index]["id"], "演练机器故障")
                self.assertEqual(len(ids), size)
                with closing(connect(new)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM games").fetchone()[0], 150-size)
                    self.assertEqual(db.execute("SELECT count(*) FROM rulings").fetchone()[0], 1)
            with closing(connect(original)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM games").fetchone()[0], 150)


if __name__ == "__main__":
    unittest.main()
