import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from event_admin import control, device, results
from event_admin.common import digest, encode, write
from event_admin import compile as builder
from package import ROOT, build, verify_player_kit


class Integration(unittest.TestCase):
    def test_public_recompute_rejects_referee_substitution(self):
        import gzip
        from shutil import copyfile
        from event_admin.solo import referee_profile
        archive = ROOT / "reports/solo-core-v2/mock/published"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            schedule = json.loads(gzip.decompress((archive / "schedule.json.gz").read_bytes()))
            commitment = json.loads((archive / "commitment.public.json").read_bytes())
            judge = json.loads((archive / "judge.json").read_bytes())
            native = referee_profile(True, "a" * 64)
            schedule["referee"] = native
            data = encode(schedule)
            (root / "schedule.json.gz").write_bytes(gzip.compress(data))
            commitment.update(referee=native, schedule_sha256=digest(data))
            write(root / "commitment.public.json", commitment)
            copyfile(archive / "matches.jsonl.gz", root / "matches.jsonl.gz")
            judge.update(schedule=digest(data))
            for execution, profile in [("trusted-local", native),
                                       ("windows-appcontainer", referee_profile(True, "b"*64)),
                                       ("windows-appcontainer", None)]:
                with self.subTest(execution=execution, profile=profile):
                    write(root / "judge.json", dict(judge, execution=execution, referee=profile))
                    with self.assertRaisesRegex(ValueError, "frozen referee"):
                        results.recompute(root, root / "scores.json")
                    self.assertFalse((root / "scores.json").exists())

    def test_formal_build_rejects_unverified_worker(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = {name: (ROOT / name).read_bytes() for name in builder.HEADER_NAMES}
            files["player.cpp"] = b"int main(){return 0;}\n"
            profile = dict(kind="msvc-x64", msvc_tools="14.44.35207", windows_sdk="10.0.26100.0",
                           cl_sha256="0"*64, image_sha256="0"*64, vm=builder.VM_LIMITS)
            job = dict(version=1, profile=profile, files={n:digest(data) for n,data in files.items()})
            builder.archive_to(root/"job.zip", {"job.json":encode(job), **files})
            for declared_vm in (False, True):
                with self.assertRaisesRegex(ValueError, "detached build VM|最终冻结"):
                    builder.worker(root/"job.zip", root/"result.zip", declared_vm)
                self.assertFalse((root/"result.zip").exists())

    def test_current_and_modified_player_kit(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good, _ = build(root / "good.zip")
            verify_player_kit(good)
            for member in ("sdk/solo.hpp", "maps/private-fixture.json"):
                destination = root / (Path(member).stem + ".zip")
                with ZipFile(good) as before, ZipFile(destination, "x") as after:
                    for name in before.namelist():
                        after.writestr(name, b"stale" if name == member else before.read(name))
                    if member not in before.namelist():
                        after.writestr(member, b"fixture")
                with self.assertRaises(ValueError):
                    verify_player_kit(destination)

    def test_formal_device_and_evaluation_fail_closed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            kit, _ = build(root / "kit.zip")
            host = root / "event"
            control.create(host, kit, 90, False)
            with self.assertRaisesRegex(ValueError, "最终冻结"):
                results.evaluate(host)
            provision = root / "provision.json"
            write(provision, dict(seat="seat-a", rehearsal=False))
            with self.assertRaisesRegex(ValueError, "Hyper-V"):
                device.initialize(root / "agent", provision, kit, root / "seat", None)
            self.assertFalse((root / "seat").exists())
            self.assertFalse((host / "results.sqlite").exists())

    def test_external_private_map_key_absent_from_packages(self):
        with TemporaryDirectory() as tmp:
            for role in (False, True):
                path, _ = build(Path(tmp)/f"kit-{role}.zip", sparring=role)
                with ZipFile(path) as z:
                    self.assertEqual(set(json.loads(z.read("maps/solo_public.json"))),
                                     {"solo_m01", "solo_m02", "solo_m03"})
                    self.assertFalse(any(name.startswith(("host/", "event_admin/", ".work/")) or
                                         name.endswith((".key", ".fernet", ".sqlite")) for name in z.namelist()))
                    self.assertEqual("PRACTICE_TASK.md" in z.namelist(), role)
