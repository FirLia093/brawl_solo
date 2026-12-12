from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile


def _invalid(constant):
    raise ValueError(f"invalid JSON value: {constant}")


def _finite_float(token):
    value = float(token)
    return value if math.isfinite(value) else _invalid(token)


def _unique_object(pairs):
    result = {}
    for key, item in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = item
    return result


# Keep the strict wire format, but avoid rebuilding the codecs on every seat and tick.
_encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
_decoder = json.JSONDecoder(parse_constant=_invalid, parse_float=_finite_float, object_pairs_hook=_unique_object)


def encode(value) -> str:
    return _encoder.encode(value)


def decode(value: str):
    return _decoder.decode(value)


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


def shareable_result(result, *, replay=False):
    """Project a raw Solo ruling onto the published schema without mutating the ledger."""
    fields = ("match_id", "map", "seed", "engine_sha256", "steps", "ruling")
    if replay:
        fields += ("game", "rules_version", "adapter_version", "platform_version",
                   "wire_version", "result_version", "execution")
    public = {k: result[k] for k in fields if k in result}
    if "setup" in result:
        setup = result["setup"]
        public["setup"] = (None if setup is None else
                           {k: setup[k] for k in ("hero", "kit", "spawn_indices") if k in setup})
    if replay and "wall_limits_ms" in result:
        public["wall_limits_ms"] = {k: result["wall_limits_ms"][k] for k in ("init_ms", "step_ms")}
    if replay and "resource_policy" in result:
        keys = ("cpu_step_ms", "cpu_init_ms", "memory_mib", "hard_step_ms", "game_excess_ms",
                "timeout_limit", "accounting")
        public["resource_policy"] = {k: result["resource_policy"][k] for k in keys if k in result["resource_policy"]}
    public["players"] = []
    resources = ("init_cpu_ms", "cpu_samples", "cpu_mean_ms", "cpu_p95_ms", "cpu_p99_ms", "cpu_max_ms",
                 "cpu_timeouts", "cpu_excess_ms", "cpu_termination", "tail_cpu_ms", "process_cpu_ms",
                 "peak_commit_bytes", "wall_timeout_cpu_ms", "illegal_actions")
    for player in result["players"]:
        entry = {k: player[k] for k in ("id", "seat", "kind", "sha256", "score", "rank", "forfeited",
                                        "competition_score", "competition_rank") if k in player}
        entry["faults"] = [{k: f[k] for k in ("code", "terminal", "tick") if k in f} for f in player["faults"]]
        if "resources" in player:
            entry["resources"] = {k: player["resources"][k] for k in resources if k in player["resources"]}
        public["players"].append(entry)
    return public


def guard_private_replay(map_id, path, private):
    root = Path(__file__).resolve().parents[1]
    if map_id in ("solo_m01", "solo_m02", "solo_m03"):
        return
    # Only the shipped legacy public inventories identify shareable archival maps.
    family = map_id.split("_", 1)[0]
    if family in ("practice", "league"):
        inventory = root / "maps" / (family + ".json")
        if inventory.is_file() and map_id in read_document(inventory):
            return
    if not private:
        raise ValueError("only public maps can be exported without --private")
    if path.resolve().is_relative_to(root):
        raise ValueError("private replay requires a destination outside the Git checkout")


def publish_replay(path: Path, value: dict, *, private=False) -> None:
    if "replay_version" in value and value["result"].get("game") == "brawl_solo":
        result = value["result"]
        guard_private_replay(result["map"], path, private)
        value = value | {"result": shareable_result(result, replay=True)}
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
