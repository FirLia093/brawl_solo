"""Regression tests for jointly eliminated seats, equal weights and entire-block reruns."""

import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from analysis_scores import summarize
from diagnostics import indicators
from league import audit, connect, encode, seal, unpack
from retake import prepare
from schedule import draw


def tied_results(rows):
    for row in rows:
        yield dict(players=[dict(id=n, score=50, faults=[]) for n in row["seats"]])


class Tournament(unittest.TestCase):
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
