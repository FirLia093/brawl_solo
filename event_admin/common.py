"""Signed seat messages and crash-safe local files."""

import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import NamedTemporaryFile


FILES = {"player.cpp": 1024 * 1024, "notes.md": 256 * 1024}
MAX_BODY = 2 * 1024 * 1024
CONTROL_GRACE = 3.0


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def write(path, value):
    save(path, encode(value) + b"\n")


def seat_id(value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", value) or value in {
        "con", "prn", "aux", "nul", *(f"{p}{i}" for p in ("com", "lpt") for i in range(10))
    }:
        raise ValueError("use a safe ASCII seat ID")
    return value


def sign(key, data):
    return {"data": data, "mac": hmac.digest(bytes.fromhex(key), encode(data), "sha256").hex()}


def verify(key, packet):
    if not hmac.compare_digest(sign(key, packet["data"])["mac"], packet["mac"]):
        raise ValueError("invalid device authentication")
    return packet["data"]


def captured(work, binding, details):
    contents, errors = {}, {}
    for name, bound in FILES.items():
        path = work / name
        try:
            before = path.lstat()
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or getattr(before, "st_file_attributes", 0) & 0x400):
                raise ValueError("expected a regular file without links")
            with path.open("rb") as f:
                data = f.read(bound + 1)
                if len(data) > bound:
                    raise ValueError("file exceeds the published size limit")
                data.decode("utf-8-sig")
                after = os.fstat(f.fileno())
                if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                    after.st_size, after.st_mtime_ns, after.st_ino
                ):
                    raise ValueError("file changed during capture")
            contents[name] = data
        except FileNotFoundError:
            if name == "player.cpp":
                errors[name] = "missing"
        except (OSError, ValueError) as exc:
            errors[name] = str(exc)[:250]
    manifest = binding | details | {
        "files": {k: {"bytes": len(v), "sha256": digest(v)} for k, v in contents.items()},
        "errors": errors,
    }
    return {"manifest": manifest, "contents": {k: base64.b64encode(v).decode("ascii") for k, v in contents.items()}}


def validate_capture(bundle):
    manifest = bundle["manifest"]
    files = bundle["contents"]
    if files.keys() != manifest["files"].keys() or not files.keys() <= FILES.keys():
        raise ValueError("unexpected submission contents")
    output = {}
    for name, value in files.items():
        data = base64.b64decode(value, validate=True)
        if len(data) > FILES[name] or manifest["files"][name] != {"bytes": len(data), "sha256": digest(data)}:
            raise ValueError("submission checksum mismatch")
        data.decode("utf-8-sig")
        output[name] = data
    return output


@contextmanager
def database(path, lock=False):
    db = sqlite3.connect(path, timeout=4, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE" if lock else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
