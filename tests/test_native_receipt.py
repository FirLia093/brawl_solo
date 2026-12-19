"""A partial, failed or interrupted native run must never count as host acceptance."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ai_arena.runner import Artifact
from tests.test_windows_referee import check


class NativeReceiptTests(unittest.TestCase):
    def test_scope_and_preservation(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), patch("tests.test_windows_referee._run_checks") as execute:
            for resource_subset in (True, False):
                out = Path(tmp) / str(resource_subset)
                args = Artifact("native", b"", "digest"), 0, 1, None, out
                check(*args, resources_only=resource_subset)
                data = json.loads(out.read_bytes())
                self.assertEqual(data["status"], "passed")
                self.assertEqual(data["full_suite_passed"], not resource_subset)
                saved = out.read_bytes()
                with self.assertRaises(FileExistsError):
                    check(*args)
                self.assertEqual(out.read_bytes(), saved)
            self.assertEqual(execute.call_count, 2)

    def test_failed_receipt_keeps_completed_checks(self):
        def fail(probe, core, rate, hidden, tested, resources_only):
            tested["completed_check"] = True
            raise AssertionError("controlled fixture failure")

        with TemporaryDirectory() as tmp, patch("tests.test_windows_referee._run_checks", side_effect=fail):
            out = Path(tmp) / "receipt.json"
            with self.assertRaisesRegex(AssertionError, "fixture failure"):
                check(Artifact("native", b"", "digest"), 0, 1, None, out)
            data = json.loads(out.read_bytes())
            self.assertEqual(data["status"], "failed")
            self.assertFalse(data["full_suite_passed"])
            self.assertEqual(data["checks"], {"completed_check": True})
