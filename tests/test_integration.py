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
    def test_verified_inputs_bind_source_headers_profile_binary_and_log(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = b"int main() {}\n"
            manifest = {"files": {"player.cpp": {"sha256": digest(source)}}}
            submission = digest(encode(manifest))
            sealed = root / "submissions" / "demo" / submission
            sealed.mkdir(parents=True)
            write(sealed / "manifest.json", manifest)
            (sealed / "player.cpp").write_bytes(source)
            headers = {name: (ROOT / name).read_bytes() for name in builder.HEADER_NAMES}
            profile = {"kind": "msvc-rehearsal"}
            def kit(contents):
                with ZipFile(root / "player-kit.zip", "w") as archive:
                    for name, data in contents.items():
                        archive.writestr(name, data)
            kit(headers)
            job, _ = builder.sealed_job(root, "demo", submission, profile)
            info = dict(job=digest(encode(job)), status="ok", binary_sha256=digest(b"exe"), log_sha256=digest(b"log"))
            attempt = digest(encode(info))
            folder = root / "builds" / "demo" / attempt
            folder.mkdir(parents=True)
            write(folder / "result.json", info)
            (folder / "player.exe").write_bytes(b"exe")
            (folder / "compile.log").write_bytes(b"log")
            seat = dict(status="received", build={**info, "attempt": attempt}, submission=submission, job=info["job"])
            state = dict(id="demo", commitment="demo", members={"demo": seat})
            config = dict(config=dict(toolchain=profile, workers=1))
            self.assertIn("demo", results.inputs(root, state, config)[0])
            for file in (sealed / "player.cpp", folder / "player.exe", folder / "compile.log"):
                with self.subTest(file=file.name):
                    original = file.read_bytes()
                    file.write_bytes(original + b"changed")
                    with self.assertRaisesRegex(ValueError, "changed"):
                        results.inputs(root, state, config)
                    file.write_bytes(original)
            kit({**headers, "sdk/solo_cpu.hpp": b"changed"})
            with self.assertRaisesRegex(ValueError, "sealed source or SDK"):
                results.inputs(root, state, config)
            kit(headers)
            with self.assertRaisesRegex(ValueError, "sealed source or SDK"):
                results.inputs(root, state, dict(config=dict(toolchain={"kind":"different"}, workers=1)))

    def test_publication_verification_uses_both_receipts_and_rebuilds_tables(self):
        from shutil import copytree
        original = ROOT / "reports/solo-core-v2/mock/published"
        commitment = original / "commitment.public.json"
        with TemporaryDirectory() as tmp:
            stage = Path(tmp) / "published"
            copytree(original, stage)
            index = stage / "SHA256.json"
            receipt = digest(index.read_bytes())
            self.assertEqual(results.verify_publication(stage, commitment, receipt)["verified_files"], 17)
            with self.assertRaisesRegex(ValueError, "receipt"):
                results.verify_publication(stage, commitment, "0"*64)
            with self.assertRaisesRegex(ValueError, "pre-event"):
                results.verify_publication(stage, original/"judge.json", receipt)
            table = stage / "standings.csv"
            table.unlink()
            with self.assertRaisesRegex(ValueError, "missing"):
                results.verify_publication(stage, commitment, receipt)
            table.write_bytes(b"incomplete standings")
            hashes = json.loads(index.read_bytes())
            hashes[table.name] = digest(table.read_bytes())
            write(index, hashes)
            with self.assertRaisesRegex(ValueError, "derived score or table"):
                results.verify_publication(stage, commitment, digest(index.read_bytes()))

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

    def test_rehashed_truncated_or_incomplete_match_stream_is_rejected(self):
        import gzip
        from shutil import copytree
        original = ROOT / "reports/solo-core-v2/mock/published"
        with TemporaryDirectory() as tmp:
            release = Path(tmp) / "release"
            copytree(original, release)
            raw = release / "matches.jsonl.gz"
            compressed = raw.read_bytes()
            rows = gzip.decompress(compressed).splitlines(keepends=True)
            index = release / "SHA256.json"
            hashes = json.loads(index.read_bytes())
            for case, material, error in (
                    ("partial gzip", compressed[:-5], EOFError),
                    ("missing leg", gzip.compress(b"".join(rows[:-1])), ValueError),
                    ("extra leg", gzip.compress(b"".join(rows+[rows[-1]])), ValueError)):
                with self.subTest(case=case):
                    raw.write_bytes(material)
                    hashes[raw.name] = digest(material)
                    write(index, hashes)
                    with self.assertRaises(error):
                        results.verify_publication(release, original / "commitment.public.json", digest(index.read_bytes()))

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
