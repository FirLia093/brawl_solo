"""Freeze and verify the complete organizer-side competition identity."""

import gzip
import json
from pathlib import Path
import secrets
from time import time
from zipfile import ZipFile

from .common import digest, encode, read, write, save, utc
from .control import audit, state_at

ROOT = Path(__file__).resolve().parents[1]


def layout_hash(layout):
    return digest(encode({k: layout[k] for k in ("rows", "spawns", "boxes")}))


def materials(kit, calibration=None):
    import league
    from maps import MAP_FILES

    if (ROOT / "CONDITIONS.md").is_file():
        direct = ["CONDITIONS.md", "RULES.md", "RESOURCE_LIMITS.md", "assets/heroes/catalog.json",
                  "adapter.py", "engine.py", "combat.py", "geometry.py", "rules.py", "maps.py",
                  "package.py", "practice.py", "clock.py", "player_kit/prompt.md"]
    else:
        raise ValueError("the judge copy is missing CONDITIONS.md")
    files = [ROOT / p for p in direct] + list(MAP_FILES)
    files += sorted((ROOT / "sdk").glob("*.hpp"))
    files += sorted((ROOT / "event_admin").glob("*.py")) + [ROOT / "event_admin/hyperv_gate.ps1"]
    result = {p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in files}
    result.update({"referee/" + key: value for key, value in league.host_fingerprints().items()})
    with ZipFile(kit) as z:
        result.update({"kit/" + p: digest(z.read(p)) for p in z.namelist() if p.startswith("bots/") or p == "prompt.md"})
    result["player-kit.zip"] = digest(kit.read_bytes())
    if calibration:
        result["calibration.json"] = digest(calibration.read_bytes())
    return result


def freeze_event(root, config_path, calibration=None):
    import league
    from cpu_policy import Calibration
    from maps import MAPS
    from .solo import audit_solo, draw_solo

    cfg = read(config_path)
    with state_at(root, True) as state:
        if state.get("commitment") or len(state["members"]) < 2:
            raise ValueError("event is already frozen or has fewer than two seats")
        roster = {seat: p["name"] for seat, p in state["members"].items()}
        confirmed = cfg["roster"]
        if confirmed != roster or cfg["development_seconds"] != state["duration"]:
            raise ValueError("confirmation must include the exact roster, display names and development duration")
        initial = cfg["initial_states"]
        workers = cfg["workers"]
        if type(workers) is not int or workers < 1:
            raise ValueError("at least one judge worker is required")
        map_ids = cfg["maps"]
        if (not isinstance(map_ids, list) or len(set(map_ids)) != len(map_ids)
                or not set(map_ids) <= {k for k, v in MAPS.items() if len(v["spawns"]) == 2}):
            raise ValueError("invalid mirror map pool for this judge")
        if type(initial) is not int or not 1 <= initial <= 6 or not map_ids:
            raise ValueError("confirm the calculated game count and 1–6 initial states")
        count = len(roster) * (len(roster) - 1) // 2 * len(map_ids) * initial * 5 * 4 * 2
        if cfg["games"] != count:
            raise ValueError(f"confirm the calculated game count of {count}")
        if not cfg["confirmed_by"].strip():
            raise ValueError("organizer confirmation is required")
        formal = not state["rehearsal"]
        if formal:
            from .readiness import require_approved_release
            require_approved_release()
            from .compile import validate_profile
            validate_profile(cfg["toolchain"])
            ids = {item["id"] for item in read(ROOT / "MAP_MANIFEST.json")["maps"]}
            if set(map_ids) != ids or calibration is None:
                raise ValueError("formal evaluation needs the six candidate map IDs and judge calibration")
            Calibration(calibration).slots(2, workers)
            if set(cfg["map_history"]) != ids:
                raise ValueError("provide all six map history rulings")
            for map_id, item in cfg["map_history"].items():
                if (item["status"] not in ("public", "private-verified")
                        or (map_id in {"solo_m01", "solo_m02", "solo_m03"} and item["status"] != "public")
                        or not item["evidence"].strip() or item["layout_sha256"] != layout_hash(MAPS[map_id])):
                    raise ValueError(f"map exposure has not been resolved for exact layout {map_id}")
        elif calibration or cfg.get("toolchain") != {"kind": "msvc-rehearsal"}:
            raise ValueError("rehearsals use the fixed MSVC sample profile")
        if cfg.get("formal_practice"):
            if not formal:
                raise ValueError("this event profile uses the regular player kit practice fixtures")
            private_practice = Path(cfg["formal_practice"])
            if not private_practice.is_file():
                raise ValueError("freeze the exact private practice artifact")
            cfg["formal_practice"] = {"sha256": digest(private_practice.read_bytes())}
        else:
            cfg["formal_practice"] = None
        key = secrets.token_hex(32)
        rows = draw_solo(roster, map_ids, initial, key)
        doc = dict(version=3, profile="solo", event=state["id"], roster=roster, key=key, rows=rows,
                   maps={m: {"category": MAPS[m]["category"], "layout_sha256": layout_hash(MAPS[m])}
                         for m in map_ids}, variants=initial,
                   rules=league.registered_game().fingerprint, host=league.host_fingerprints())
        audit_solo(doc)
        schedule = encode(doc)
        kit = root / "player-kit.zip"
        from package import verify_player_kit
        verify_player_kit(kit, cfg.get("practice_binaries"))
        hashes = materials(kit, calibration)
        if hashes["player-kit.zip"] != state["kit_sha256"]:
            raise ValueError("participant kit changed")
        if calibration:
            save(root / "calibration.json", calibration.read_bytes())
        save(root / "schedule.json.gz", gzip.compress(schedule, mtime=0))
        manifest = dict(version=1, event=state["id"], sealed_utc=utc(time()), rehearsal=state["rehearsal"],
                        schedule_sha256=digest(schedule), files=hashes, config=cfg,
                        scoring="solo-paired-2-1-0-v1", resources=dict(init_wall_ms=2000, step_wall_ms=250,
                        init_cpu_ms=2000, step_cpu_ms=10, memory_mib=256, seat_processes=1, seat_cpus=1))
        commitment = digest(encode(manifest))
        write(root / "manifest.private.json", manifest)
        public = dict(event=state["id"], commitment=commitment, schedule_sha256=manifest["schedule_sha256"],
                      sealed_utc=manifest["sealed_utc"], scoring=manifest["scoring"], rehearsal=state["rehearsal"],
                      public_rules_sha256=hashes["RULES.md"], conditions_sha256=hashes["CONDITIONS.md"],
                      player_kit_sha256=hashes["player-kit.zip"], resources=manifest["resources"],
                      players=len(roster), heroes=5, loadouts=4, maps=len(map_ids), initial_states=initial,
                      sides=2, games=count, development_seconds=state["duration"])
        write(root / "commitment.public.json", public)
        state.update(commitment=commitment, games=count)
        audit(state, "freeze", commitment=commitment, confirmed_by=cfg["confirmed_by"])
    return public


def check(root, state, current=True):
    manifest = read(root / "manifest.private.json")
    if (digest(encode(manifest)) != state["commitment"]
            or digest(gzip.decompress((root / "schedule.json.gz").read_bytes())) != manifest["schedule_sha256"]):
        raise ValueError("frozen manifest or schedule changed")
    if current:
        calibration = root / "calibration.json"
        if materials(root / "player-kit.zip", calibration if calibration.is_file() else None) != manifest["files"]:
            raise ValueError("frozen files, calibration or scoring implementation changed")
    return manifest


def map_audit(checkout):
    """Scan reachable JSON blobs in a verified public mirror for exact map layouts."""
    import subprocess
    from maps import MAPS

    def git(*args):
        return subprocess.run(["git", "-C", str(checkout), *args], check=True, capture_output=True).stdout

    matches = {name: [] for name in MAPS if name.startswith("solo_m")}
    layouts = {name: layout_hash(MAPS[name]) for name in matches}
    hashes = {value: name for name, value in layouts.items()}
    for line in git("rev-list", "--all", "--objects").decode(errors="replace").splitlines():
        sha, _, path = line.partition(" ")
        if not path.lower().endswith(".json"):
            continue
        blob = git("cat-file", "blob", sha)
        try:
            obj = json.loads(blob)
        except (ValueError, UnicodeError):
            continue
        for layout in [obj, *(obj.values() if isinstance(obj, dict) else [])]:
            if not isinstance(layout, dict) or not {"rows", "spawns", "boxes"} <= layout.keys():
                continue
            if name := hashes.get(layout_hash(layout)):
                matches[name].append({"blob": sha, "path": path})
    return {"matches": matches, "scope": "exact layout in reachable JSON blobs of supplied checkout",
            "layout_sha256": layouts,
            "refs": git("for-each-ref", "--format=%(refname) %(objectname)").decode().splitlines()}
