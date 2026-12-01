from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def decode(value: str):
    def invalid(constant):
        raise ValueError(f"invalid JSON value: {constant}")

    def finite_float(token):
        value = float(token)
        return value if math.isfinite(value) else invalid(token)

    def unique_object(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = item
        return result

    return json.loads(value, parse_constant=invalid, parse_float=finite_float,
                      object_pairs_hook=unique_object)


def read_document(path: Path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig") as stream:
        return decode(stream.read())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def match_id(value: str) -> str:
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in range(1, 10))
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value) or value.upper() in reserved:
        raise ValueError("match ID must be a filesystem-safe identifier of 1–80 characters")
    return value


def publish_replay(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(temporary, "wt", encoding="utf-8", newline="\n") as stream:
            stream.write(encode(value) + "\n")
        if os.name == "nt":
            temporary.rename(path)  # Windows rename fails if the destination exists.
        else:
            path.hardlink_to(temporary)
    finally:
        temporary.unlink(missing_ok=True)
