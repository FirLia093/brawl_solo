"""Regressions for the organizer identity, mirror cells and terminal collection."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from event_admin import control
from event_admin.common import captured, digest, encode, sign, validate_capture
from event_admin.scoring import points, summarize
from event_admin.solo import audit_solo, draw_solo, referee_profile


class OrganizerTests(unittest.TestCase):
    def test_formal_confirmation_uses_published_seed_count(self):
        from contextlib import nullcontext
        from event_admin.common import read, write
        from event_admin.freeze import ROOT, freeze_event

        cfg = read(ROOT / "host/event-confirmation.example.json")
        self.assertEqual(read(ROOT / "RELEASE.json")["official_seeds_per_map"], 4)
        self.assertEqual((cfg["initial_states"], cfg["games"]), (4, 480))
        state = dict(members={seat: {"name": name} for seat, name in cfg["roster"].items()},
                     duration=cfg["development_seconds"], rehearsal=False)
        maps = {k: {"spawns": [0, 1]} for k in cfg["maps"]}
        with TemporaryDirectory() as tmp, patch("engine.maps.MAPS", maps), \
                patch("event_admin.freeze.state_at", return_value=nullcontext(state)):
            root = Path(tmp)
            config = root / "confirmation.json"
            write(config, cfg | {"initial_states": 6, "games": 720})
            with self.assertRaisesRegex(ValueError, "formal seed count"):
                freeze_event(root, config)
            write(config, cfg)
            with self.assertRaisesRegex(ValueError, "等待正式陪练"):
                freeze_event(root, config)

    def test_native_rehearsal_admission_is_bound_to_event_role(self):
        calibration = "a" * 64
        with self.assertRaisesRegex(ValueError, "requires a calibrated"):
            referee_profile(False, None)
        with self.assertRaisesRegex(ValueError, "status"):
            referee_profile(1, calibration)
        with self.assertRaisesRegex(ValueError, "digest"):
            referee_profile(True, "wrong")
        self.assertEqual(referee_profile(True, None)["execution"], "trusted-local")
        self.assertEqual(referee_profile(True, calibration)["admission"], "public-rehearsal")
        self.assertEqual(referee_profile(False, calibration)["admission"], "formal-repeat")

    def test_private_meter_is_removed_from_shared_scores(self):
        from event_admin.results import public_result
        player = dict(id="a", faults=[], resources=dict(meter_trace={"replies": [[1, 2]]}, cpu_samples=1))
        self.assertEqual(public_result(dict(players=[player]))["players"][0]["resources"], {"cpu_samples": 1})

    def test_allowlisted_replay_leaves_private_evidence_intact(self):
        from ai_arena.data import shareable_result
        from copy import deepcopy
        player = dict(id="a", faults=[dict(code="cpu_timeout", terminal=True, tick=1, diagnostic="secret")],
                      resources=dict(cpu_samples=2, meter_trace="secret", future="secret"),
                      metrics="secret", stderr_tail="secret", future="secret", competition_score=0)
        raw = dict(players=[player], future="secret", setup=dict(hero=1, kit=2, spawn_indices=[0,1], future="secret"))
        before = deepcopy(raw)
        for mode in (False, True):
            self.assertNotIn("secret", str(shareable_result(raw, replay=mode)))
            self.assertEqual(shareable_result(raw, replay=mode)["players"][0]["competition_score"], 0)
        self.assertEqual(before, raw)

    def test_duplicate_spawn_rejected_despite_correct_game_count(self):
        roster = {"a": "Astra", "b": "Other"}
        rows = draw_solo(roster, ["map"], 1, "test")
        doc = dict(key="test", version=5, roster=roster, maps=["map"], variants=1, rows=rows)
        self.assertEqual(len(audit_solo(doc)), 20)
        rows[1] = rows[0] | {"id": rows[1]["id"]}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            audit_solo(doc)

    def test_fault_points_and_raw_standings(self):
        self.assertEqual(points({"players": [
            {"score": 100, "faults": [{"terminal": True}], "competition_score": 0},
            {"score": 0, "faults": [{"terminal": True}], "competition_score": 0}
        ]}), [0, 0])
        roster = {"a": "Astra", "b": "Other"}
        rows = draw_solo(roster, ["map"], 1, "test")
        doc = dict(key="test", version=5, roster=roster, maps=["map"], variants=1, rows=rows)
        judge = dict(engine="fixed", players={"a": "ha", "b": "hb"}, public_maps=["map"])
        raw = [
            dict(match_id=row["id"], map=row["map"], seed=row["seed"], setup=row["setup"], engine_sha256="fixed", steps=20,
                 players=[dict(id=n, sha256=judge["players"][n], score=100 if n == "a" else 0, faults=[])
                          for n in row["seats"]])
            for row in rows
        ]
        report = summarize(doc, iter(raw), judge, {str(i): f"hero {i}" for i in range(5)})
        self.assertEqual([(r["rank"], r["points_per_game"]) for r in report["standings"]], [(1, 2), (2, 0)])
        self.assertEqual(report["adjacent_gaps"][0]["bootstrap95"], [2, 2])
        self.assertEqual(report["durations"]["overall"]["mean"], 1)
        with self.assertRaisesRegex(ValueError, "shorter"):
            summarize(doc, iter(raw[:-1]), judge, {str(i): f"hero {i}" for i in range(5)})

    def test_signed_receipt_is_idempotent_and_manual_seat_is_distinct(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            kit = root / "kit.zip"
            kit.write_bytes(b"fixture")
            event = root / "event"
            control.create(event, kit, 5400, True)
            inventory = dict.fromkeys(("device", "client", "model", "quota", "tools", "compiler",
                                       "resources", "test_concurrency", "isolation"), "fixture")
            control.add(event, "a", "Astra", "one", inventory)
            with control.state_at(event) as state:
                packet = dict(event=state["id"], seat="a", kit_sha256=state["kit_sha256"], device="device-a",
                              nonce="test", event_record=dict(number=1, seq=0, kind="ready"))
                key = state["members"]["a"]["key"]
            with self.assertRaisesRegex(ValueError, "authentication"):
                control.exchange(event, sign("00" * 32, packet))
            for _ in range(2):
                self.assertEqual(control.exchange(event, sign(key, packet))["data"]["uploaded"], 1)
            with self.assertRaises(ValueError):
                control.manual_control(event, "a", "manual-ready", "operator")
            control.add(event, "b", "Other", "two", inventory)
            control.manual_control(event, "b", "manual-ready", "operator")
            self.assertEqual(control.status(event)["seats"]["b"]["mode"], "manual")

    def test_capture_checksum_and_no_hard_links(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "player.cpp").write_bytes(b"source")
            original = Path.lstat

            def linked(path, *args, **kwargs):
                info = original(path, *args, **kwargs)
                return SimpleNamespace(st_mode=info.st_mode, st_nlink=2) if path.name == "player.cpp" else info

            with patch.object(Path, "lstat", linked):
                bundle = captured(root, {}, {})
            self.assertEqual(validate_capture(bundle), {})
            self.assertIn("player.cpp", bundle["manifest"]["errors"])
            bundle = captured(root, {}, {})
            self.assertEqual(validate_capture(bundle), {"player.cpp": b"source"})
            bundle["manifest"]["files"]["player.cpp"]["sha256"] = digest(encode("different"))
            with self.assertRaisesRegex(ValueError, "checksum"):
                validate_capture(bundle)


if __name__ == "__main__":
    unittest.main()
