"""Export single-source builds to an offline worker and verify their return."""

from contextlib import closing
from pathlib import Path
import os
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .common import digest, encode, read, save, write
from .control import audit, state_at
from .freeze import check

TIMEOUT = 90
MAX_EXE = 32 * 1024 * 1024
MAX_LOG = 256 * 1024
VM_LIMITS = {"vcpus": 2, "memory_mib": 4096, "scratch_mib": 2048, "network": "detached",
             "build_seconds": TIMEOUT}
MSVC = ["/Bv", "/nologo", "/std:c++17", "/O2", "/EHsc", "/MT", "/utf-8", "/Isdk", "/Foplayer.obj",
        "/Feplayer.exe", "player.cpp"]
HEADER_NAMES = {f"sdk/{name}.hpp" for name in
                ("arena_bot", "solo", "solo_cpu", "solo_geometry", "solo_observation", "solo_rules_data", "solo_sim")}


def validate_profile(profile):
    if (profile.get("kind") != "msvc-x64" or profile.get("msvc_tools") != "14.44.35207"
            or not re.fullmatch(r"10\.0\.\d+\.0", profile.get("windows_sdk", ""))
            or not re.fullmatch(r"[a-f0-9]{64}", profile.get("cl_sha256", ""))
            or not re.fullmatch(r"[a-f0-9]{64}", profile.get("image_sha256", ""))
            or profile.get("vm") != VM_LIMITS):
        raise ValueError("confirm pinned x64 MSVC, Windows SDK, compiler and VM image SHA-256, and build VM limits")


def archive_to(path, files):
    if path.exists():
        raise ValueError("destination exists")
    with ZipFile(path, "x", ZIP_DEFLATED) as archive:
        try:
            for name, data in files.items():
                archive.writestr(name, data)
        except BaseException:
            archive.close()
            path.unlink(missing_ok=True)
            raise


def sealed_job(root, seat, submission, profile):
    submission_path = root / "submissions" / seat / submission
    manifest = read(submission_path / "manifest.json")
    source = (submission_path / "player.cpp").read_bytes()
    if digest(encode(manifest)) != submission or digest(source) != manifest["files"]["player.cpp"]["sha256"]:
        raise ValueError("sealed source changed")
    with ZipFile(root / "player-kit.zip") as kit:
        contents = {name: kit.read(name) for name in sorted(HEADER_NAMES)}
    contents["player.cpp"] = source
    return dict(version=1, profile=profile, files={name: digest(v) for name,v in contents.items()}), contents


def export_build(root, seat, output):
    with state_at(root, True) as state:
        m = check(root, state)
        entrant = state["members"][seat]
        if entrant["status"] != "received" or entrant.get("build", {}).get("status") == "ok":
            raise ValueError("build export needs a sealed source without an accepted executable")
        job, contents = sealed_job(root, seat, entrant["submission"], m["config"]["toolchain"])
        job_id = digest(encode(job))
        archive_to(output, {"job.json": encode(job), **contents})
        entrant["job"] = job_id
        audit(state, "build_export", seat, job=job_id)
    return {"job": job_id}


def read_archive(path, allowed):
    with ZipFile(path) as z:
        entries = z.infolist()
        if len(entries) != len({f.filename for f in entries}):
            raise ValueError("duplicate archive member")
        if any(f.filename not in allowed or f.file_size > allowed[f.filename] for f in entries):
            raise ValueError("unexpected or oversized build archive member")
        return {f.filename: z.read(f) for f in entries}


def worker(job_path, output, isolated_vm=False):
    import json

    caps = {name: 2 * 1024 * 1024 for name in HEADER_NAMES | {"player.cpp", "job.json"}}
    files = read_archive(job_path, caps)
    job = json.loads(files.pop("job.json"))
    if (set(files) != HEADER_NAMES | {"player.cpp"}
            or job["files"] != {name: digest(data) for name, data in files.items()}):
        raise ValueError("build payload checksum mismatch")
    profile = job["profile"]
    official = profile["kind"] == "msvc-x64"
    if official:
        validate_profile(profile)
        if not isolated_vm or os.name != "nt":
            raise ValueError("formal build must run inside the dedicated, detached build VM")
        from .readiness import require_approved_release
        require_approved_release()
    elif profile != {"kind": "msvc-rehearsal"}:
        raise ValueError("unknown build profile")
    compiler = shutil.which("cl.exe")
    if (not compiler or os.environ.get("VCToolsVersion") != "14.44.35207"
            or os.environ.get("VSCMD_ARG_TGT_ARCH") != "x64"):
        raise ValueError("start the build worker in an x64 MSVC 14.44.35207 developer shell")
    compiler_hash = digest(Path(compiler).read_bytes())
    windows_sdk = os.environ.get("WindowsSDKVersion", "").rstrip("\\/")
    if official and (compiler_hash != profile["cl_sha256"] or windows_sdk != profile["windows_sdk"]):
        raise ValueError("MSVC/Windows SDK environment does not match the frozen build profile")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "sdk").mkdir()
        for name, data in files.items():
            (work / name).write_bytes(data)
        allow = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "INCLUDE", "LIB", "LIBPATH", "SYSTEMDRIVE", "COMSPEC"}
        env = {k: v for k, v in os.environ.items() if k.upper() in allow}
        env.update(TEMP=tmp, TMP=tmp)
        command = [compiler, *MSVC]
        with (work / "compile.log").open("w+b") as log:
            proc = subprocess.Popen(command, cwd=work, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, env=env)
            try:
                rc = proc.wait(TIMEOUT)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    kill = Path(os.environ["SYSTEMROOT"]) / "System32/taskkill.exe"
                    subprocess.run([str(kill), "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=10)
                if proc.poll() is None:
                    proc.kill()
                proc.wait(10)
                rc = -1
            log.seek(0)
            log_bytes = log.read(MAX_LOG + 1)
            if len(log_bytes) > MAX_LOG:
                log_bytes = log_bytes[:MAX_LOG - 24] + b"\n[diagnostic truncated]\n"
        exe = work / "player.exe"
        ok = rc == 0 and exe.is_file() and 0 < exe.stat().st_size <= MAX_EXE and not exe.is_symlink()
        binary = exe.read_bytes() if ok else None
        result = {"job": digest(encode(job)), "profile": profile, "compiler_sha256": compiler_hash,
                  "windows_sdk": windows_sdk, "flags": MSVC, "returncode": rc, "log_sha256": digest(log_bytes),
                  "binary_sha256": digest(binary) if binary else None, "status": "ok" if binary else "failed"}
        archive_to(output, {"result.json": encode(result), "compile.log": log_bytes,
                            **({"player.exe": binary} if binary else {})})
    return result


def import_build(root, seat, result_path):
    import json

    files = read_archive(result_path, {"result.json": 65536, "compile.log": MAX_LOG, "player.exe": MAX_EXE})
    info = json.loads(files.pop("result.json"))
    with state_at(root, True) as state:
        frozen = check(root, state)
        p = state["members"][seat]
        profile = frozen["config"]["toolchain"]
        binary = files.get("player.exe")
        if (p["status"] != "received" or not p.get("job") or p.get("build", {}).get("status") == "ok"
                or info["job"] != p["job"] or profile != info["profile"]
                or info["log_sha256"] != digest(files["compile.log"])
                or info["binary_sha256"] != (digest(binary) if binary else None)
                or info["flags"] != MSVC
                or info["status"] != ("ok" if binary else "failed")
                or (binary and (info["returncode"] != 0 or not binary.startswith(b"MZ")))
                or (not state["rehearsal"] and (info["compiler_sha256"] != profile["cl_sha256"]
                                                or info["windows_sdk"] != profile["windows_sdk"]))):
            raise ValueError("worker result does not match the pending verified job")
        attempt = digest(encode(info))
        directory = root / "builds" / seat / attempt
        directory.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            save(directory / name, data)
        write(directory / "result.json", info)
        p["build"] = info | {"attempt": attempt}
        audit(state, "build_import", seat, status=info["status"], job=info["job"], attempt=attempt)
        return p["build"]


def forfeit(root, seat, reason):
    if not reason.strip():
        raise ValueError("a confirmed organizer ruling and evidence are required")
    with state_at(root, True) as s:
        if not s.get("commitment") or (root / "results.sqlite").exists() or s.get("evaluation_started"):
            raise ValueError("forfeit rulings are only available before evaluation starts")
        p = s["members"][seat]
        if p["status"] not in ("missing", "review", "received", "ready", "waiting"):
            raise ValueError("close the development window before ruling")
        p.update(status="forfeit", ruling=reason)
        audit(s, "forfeit", seat, reason=reason)
