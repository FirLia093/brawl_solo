"""Bind the native referee to sealed organizer material and export verifiable raw data."""

from argparse import Namespace
from contextlib import closing
import csv
import gzip
import json
from pathlib import Path
import sqlite3

from .common import digest, encode, read, write
from .control import audit, state_at
from .freeze import check


def inputs(root, state, manifest):
    from .compile import sealed_job
    paths, builds = {}, {}
    for seat, p in state["members"].items():
        if p["status"] == "forfeit":
            paths[seat] = None
            builds[seat] = {"ruling": digest(p["ruling"].encode())}
            continue
        build = p.get("build", {})
        if p["status"] != "received" or build.get("status") != "ok":
            raise ValueError("collect or resolve every seat and import all successful builds before evaluation")
        folder = root / "builds" / seat / build["attempt"]
        info = read(folder / "result.json")
        job, _ = sealed_job(root, seat, p["submission"], manifest["config"]["toolchain"])
        if digest(encode(job)) != info["job"] or info["job"] != p["job"]:
            raise ValueError(f"accepted build for {seat} differs from sealed source or SDK")
        if (digest(encode(info)) != build["attempt"] or build != {**info, "attempt": build["attempt"]}
                or digest((folder / "player.exe").read_bytes()) != info["binary_sha256"]
                or digest((folder / "compile.log").read_bytes()) != info["log_sha256"]):
            raise ValueError(f"accepted build for {seat} changed")
        paths[seat] = (folder / "player.exe").relative_to(root).as_posix()
        builds[seat] = {"submission": p["submission"], "build": build["attempt"]}
    return paths, dict(event=state["id"], commitment=state["commitment"], builds=builds,
                       workers=manifest["config"]["workers"])


def evaluate(root, limit=None, db=None):
    import league

    if limit is not None and limit < 0:
        raise ValueError("limit must be nonnegative")
    with state_at(root, True) as s:
        if not s["rehearsal"]:
            from .readiness import require_approved_release
            require_approved_release()
        manifest = check(root, s)
        paths, binding = inputs(root, s, manifest)
        if not s.get("evaluation_started"):
            s["evaluation_started"] = True
            audit(s, "evaluation_started", commitment=s["commitment"])
        write(root / "verified-entries.json", paths)
        native = not s["rehearsal"] or manifest.get("referee", {}).get("execution") == league.EXECUTION
    return league.run(Namespace(schedule=root / "schedule.json.gz", db=db or root / "results.sqlite",
                                players=root / "verified-entries.json", isolated_windows=native,
                                calibration=(root / "calibration.json") if native else None,
                                init_ms=2000, step_ms=250, executor="process" if native else "thread",
                                workers=binding["workers"], limit=limit, event_identity=binding))


def csv_table(path, rows):
    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in row.items()})


def public_result(result):
    cpu_keys = {"init_cpu_ms", "cpu_samples", "cpu_mean_ms", "cpu_p95_ms", "cpu_p99_ms", "cpu_max_ms",
                "cpu_timeouts", "cpu_excess_ms", "cpu_termination", "tail_cpu_ms", "process_cpu_ms", "peak_commit_bytes", "wall_timeout_cpu_ms", "illegal_actions"}
    result = {k: result[k] for k in ("match_id", "map", "seed", "setup", "engine_sha256", "steps",
                                      "ruling", "players") if k in result}
    for p in result["players"]:
        p.pop("stderr_tail", None)
        p.pop("metrics", None)
        p["faults"] = [{k: f[k] for k in ("code", "terminal", "tick") if k in f} for f in p["faults"]]
        if "resources" in p:
            p["resources"] = {k: v for k, v in p["resources"].items() if k in cpu_keys}
    return result


def publish(root, output, db=None):
    import league
    from hero_catalog import HERO_CATALOG
    from shutil import copyfile
    from tempfile import TemporaryDirectory

    with state_at(root) as s:
        manifest = check(root, s)
        paths, binding = inputs(root, s, manifest)
        public_maps = [k for k, v in manifest["config"].get("map_history", {}).items() if v["status"] == "public"]
        if s["rehearsal"]:
            public_maps = manifest["config"]["maps"]
    schedule = root / "schedule.json.gz"
    doc, checksum = league.unpack(schedule)
    db = db or root / "results.sqlite"
    if output.exists():
        raise ValueError("publication destination already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, ignore_cleanup_errors=True) as tmp:
        stage = Path(tmp) / "release"
        stage.mkdir()
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.execute("BEGIN")
            identity = league.identity(conn)
            expected_players = {p: digest((root / path).read_bytes()) if path else None for p, path in paths.items()}
            if (identity["schedule"] != checksum or identity.get("event_binding") != binding
                    or identity["engine"] != doc["rules"] or identity["players"] != expected_players
                    or conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
                    or conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] != len(doc["rows"])):
                raise ValueError("wrong or incomplete results database, or unresolved incident")
            judge = {k: identity[k] for k in ("engine", "players", "schedule", "execution")}
            if "referee" in doc:
                from .solo import referee_profile
                measured = referee_profile(doc["rehearsal"], identity.get("calibration_sha256"))
                if (measured != doc["referee"] or measured != manifest["referee"]
                        or identity["execution"] != measured["execution"]):
                    raise ValueError("database execution differs from frozen referee")
                judge["referee"] = measured
            judge.update(public_maps=public_maps, commitment=binding["commitment"],
                         heroes={str(h): info["hero_name"] for h, info in HERO_CATALOG.items()})
            copyfile(schedule, stage / "schedule.json.gz")
            copyfile(root / "commitment.public.json", stage / "commitment.public.json")
            write(stage / "judge.json", judge)
            with gzip.open(stage / "matches.jsonl.gz", "wb") as raw:
                for row in doc["rows"]:
                    record = conn.execute("SELECT result FROM games WHERE id=?", (row["id"],)).fetchone()
                    if not record:
                        raise ValueError(f"missing result {row['id']}")
                    raw.write(encode(public_result(json.loads(record[0]))) + b"\n")
        report = recompute(stage, stage / "results.json")
        export_tables(stage, report)
        write(stage / "SHA256.json", {p.name: digest(p.read_bytes()) for p in sorted(stage.iterdir())})
        stage.rename(output)
    return {"matches": report["matches"], "output": str(output),
            "inventory_sha256": digest((output / "SHA256.json").read_bytes())}


def export_tables(stage, report):
    for name in ("standings", "heroes", "maps", "loadouts", "spawns", "head_to_head",
                 "adjacent_gaps", "leave_one_map_out", "replay_index"):
        csv_table(stage / (name + ".csv"), report[name])
    for name in ("faults", "cpu"):
        csv_table(stage / (name + ".csv"), [{"entrant_id": p, "stats": v} for p, v in report[name].items()])
    by_map = report["durations"]["by_map"]
    csv_table(stage / "durations.csv", [{"scope": k, "stats": v} for k, v in
                                         {"overall": report["durations"]["overall"], **by_map}.items()])


def verify_publication(release, commitment, inventory_sha256):
    from tempfile import TemporaryDirectory
    from hashlib import sha256
    # Start with trusted receipts. Derive file names from disk, never from the received manifest.
    paths = list(release.iterdir())
    if any(path.is_symlink() or not path.is_file() for path in paths):
        raise ValueError("unexpected publication entry")
    if digest((release / "SHA256.json").read_bytes()) != inventory_sha256:
        raise ValueError("release inventory differs from the organizer receipt")
    if (release / "commitment.public.json").read_bytes() != commitment.read_bytes():
        raise ValueError("publication differs from the pre-event commitment")
    observed = {}
    for path in paths:
        if path.name != "SHA256.json":
            with path.open("rb") as data:
                checksum = sha256()
                for chunk in iter(lambda: data.read(1024*1024), b""):
                    checksum.update(chunk)
                observed[path.name] = checksum.hexdigest()
    if read(release / "SHA256.json") != observed:
        raise ValueError("missing, extra or modified publication file")
    with TemporaryDirectory() as scratch:
        stage = Path(scratch)
        report = recompute(release, stage / "results.json")
        export_tables(stage, report)
        expected = {"matches.jsonl.gz", "schedule.json.gz", "commitment.public.json", "judge.json"}
        for path in stage.iterdir():
            expected.add(path.name)
            if observed.get(path.name) != digest(path.read_bytes()):
                raise ValueError(f"derived score or table differs: {path.name}")
        if set(observed) != expected:
            raise ValueError("unexpected publication file set")
    return dict(matches=report["matches"], verified_files=len(observed), inventory_sha256=inventory_sha256)


def recompute(release, output):
    from .scoring import summarize

    material = gzip.decompress((release / "schedule.json.gz").read_bytes())
    doc = json.loads(material)
    judge = read(release / "judge.json")
    commitment = read(release / "commitment.public.json")
    if (judge["schedule"] != digest(material) or commitment["schedule_sha256"] != judge["schedule"]
            or judge["commitment"] != commitment["commitment"] or doc["rules"] != judge["engine"]
            or commitment["event"] != doc["event"] or commitment["games"] != len(doc["rows"])):
        raise ValueError("public commitments disagree")
    if commitment["rehearsal"] != doc.get("rehearsal"):
        raise ValueError("schedule and public commitment disagree on rehearsal status")
    if doc["rehearsal"] is False:
        from isolated import EXECUTION
        if judge["execution"] != EXECUTION:
            raise ValueError("formal results require a native Windows judge")
    if any("referee" in item for item in (doc, judge, commitment)):
        from .solo import referee_profile
        frozen = doc.get("referee") or {}
        expected = referee_profile(doc["rehearsal"], frozen.get("calibration_sha256"))
        if (any(item.get("referee") != expected for item in (doc, judge, commitment))
                or judge["execution"] != expected["execution"]):
            raise ValueError("published execution or calibration differs from frozen referee")
    if not commitment["rehearsal"] and set(doc["maps"]) != {"solo_m04", "solo_m05", "solo_m06"}:
        raise ValueError("formal standings require exactly the three blind maps")
    with gzip.open(release / "matches.jsonl.gz", "rb") as raw:
        report = summarize(doc, (json.loads(line) for line in raw), judge, judge["heroes"])
    if output.exists():
        raise ValueError("score destination already exists")
    write(output, report)
    return report
