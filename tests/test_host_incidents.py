from contextlib import closing, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import league
from isolated import EXECUTION, InfrastructureFailure


class HostIncidents(unittest.TestCase):
    def batch(self, db, wakes):
        doc = {"rows": [{"id": "first"}, {"id": "second"}], "referee": {"execution": EXECUTION}}
        args = SimpleNamespace(workers=2, limit=None)
        def evaluate(row, slot):
            return row["id"], "{}", b"actions"
        with patch.object(league, "last_wake_time", side_effect=wakes), \
                patch.object(league, "prevent_idle_sleep", return_value=nullcontext()), \
                patch.object(league, "_evaluate", side_effect=evaluate):
            return league._run_batch(args, db, doc, {"test": True}, {}, None, [None, None], "thread")

    def test_resume_blocks_all_uncommitted_slots(self):
        with TemporaryDirectory() as tmp, closing(league.connect(Path(tmp)/"test.sqlite")) as db:
            with self.assertRaisesRegex(InfrastructureFailure, "Windows resume"):
                self.batch(db, [17, 17, 18])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0], 0)
            self.assertEqual(dict(db.execute("SELECT id,reason FROM incidents")).keys(), {"first","second"})
            with self.assertRaisesRegex(InfrastructureFailure, "unresolved incident"):
                self.batch(db, [])

    def test_unchanged_wake_commits_and_releases_slots(self):
        with TemporaryDirectory() as tmp, closing(league.connect(Path(tmp)/"test.sqlite")) as db:
            status = self.batch(db, [17]*4)
            self.assertEqual(status["added"], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM incidents").fetchone()[0], 0)
            self.assertEqual(self.batch(db, [])["added"], 0)
