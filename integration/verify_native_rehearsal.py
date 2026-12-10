"""Recompute a public engineering rehearsal from its private SQLite action and CPU records."""
import argparse
from collections import Counter
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import league
from ai_arena.data import read_document
from ai_arena.referee import first_request_seat, verify_replay
from event_admin import results
from event_admin.common import digest, encode, read
from event_admin.control import state_at
from event_admin.scoring import points
from isolated import EXECUTION, HARD_STEP_MS, STEP_CPU_MS, paired_slot


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(run):
    host, release = run / "host", run / "published"
    db = host / "results.sqlite"
    schedule, schedule_hash = league.unpack(release / "schedule.json.gz")
    manifest = read(host / "manifest.private.json")
    commitment = read(release / "commitment.public.json")
    require(digest(encode(manifest)) == commitment["commitment"] and
            manifest["schedule_sha256"] == schedule_hash and manifest["referee"] == schedule["referee"],
            "publication differs from the private freeze")
    with state_at(host) as state:
        require(state["rehearsal"] is True and state["commitment"] == commitment["commitment"],
                "unexpected event identity")
        paths, binding = results.inputs(host, state, manifest)
    binaries = {name: digest((host / path).read_bytes()) for name, path in paths.items()}
    paired_fault = manifest["config"].get("engineering_probe") == "paired-faults-v2"
    require(schedule["rehearsal"] is True and schedule["referee"]["admission"] == "public-rehearsal"
            and set(schedule["maps"]) == {"solo_m01", "solo_m02", "solo_m03"}, "expected public native rehearsal")
    hashes = read(release / "SHA256.json")
    files = {p.name: digest(p.read_bytes()) for p in release.iterdir() if p.name != "SHA256.json"}
    require(files == hashes, "publication inventory or hash mismatch")
    meter = read(host / "calibration.json")
    require(manifest["files"]["calibration.json"] == digest((host / "calibration.json").read_bytes()),
            "private calibration file differs from freeze")
    rates = meter["cycles_per_ms"]
    faults, pairs, cpu_samples, frames = Counter(), {}, 0, 0
    mismatches, discrepancy_count, checked_sends = 0, 0, 0
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn, TemporaryDirectory(dir=run) as tmp:
        identity = league.identity(conn)
        require(identity["schedule"] == schedule_hash and identity["event_binding"] == binding and
                identity["players"] == binaries and identity["engine"] == schedule["rules"],
                "database differs from frozen game or admitted binaries")
        require(identity["execution"] == EXECUTION and
                identity["calibration_sha256"] == schedule["referee"]["calibration_sha256"] ==
                league.sha256(league.encode(meter).encode()), "mismatched Windows judge")
        require(not conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0], "unresolved host incident")
        slots = identity["cpu_slots"]
        raw = {row[0]: json.loads(row[1]) for row in conn.execute("SELECT id,result FROM games")}
        require(set(raw) == {row["id"] for row in schedule["rows"]}, "incomplete raw records")
        scored = results.recompute(release, Path(tmp) / "scores.json")
        require(scored == read(release / "results.json"), "published scores do not reproduce")
        replay_path = Path(tmp) / "replay.json.gz"
        with gzip.open(release / "matches.jsonl.gz", "rt", encoding="utf8") as stream:
            for (index, row), line in zip(league.slot_assignments(schedule["rows"], len(slots)), stream, strict=True):
                match = raw[row["id"]]
                public = json.loads(line)
                require(results.public_result(match) == public, "raw/public ruling differs")
                expected_slot = paired_slot(row["id"], row["seats"], slots[index])
                for player, (core, rate) in zip(match["players"], expected_slot, strict=True):
                    resource = player["resources"]
                    trace = resource["meter_trace"]
                    require(trace["version"] == 1 and core == resource["logical_cpu"] and
                            trace["cycles_per_ms"] == rate == rates[str(core)], "unexpected physical core or rate")
                    replies = trace["replies"]
                    require(replies and len(replies) == resource["cpu_samples"] + 1, "missing counted replies")
                    require(all(b[0] >= a[0] for a, b in zip(replies, replies[1:])) and
                            all(c >= 0 and us >= 0 for c, us in replies), "invalid reply samples")
                    cpu_samples += len(replies)
                    numerator, denominator = rate.as_integer_ratio()
                    excess = [max(0, (b[0]-a[0])*denominator - STEP_CPU_MS*numerator)
                              for a,b in zip(replies,replies[1:])]
                    require(replies[0][0] / rate == resource["init_cpu_ms"] and
                            sum(x > 0 for x in excess) == resource["cpu_timeouts"] and
                            sum(excess)/numerator == resource["cpu_excess_ms"] and
                            trace["exit_cycles"] >= replies[-1][0] and
                            trace["exit_cycles"]/rate == resource["process_cpu_ms"] and
                            trace["exit_cycles"]/rate - replies[-1][0]/rate == resource["tail_cpu_ms"],
                            "CPU ledger disagrees with ruling")
                    if resource["cpu_termination"] == "single_step":
                        require((replies[-1][0]-replies[-2][0])*denominator > HARD_STEP_MS*numerator,
                                "hard CPU ruling lacks a severe sample")
                    expected = []
                    hero = row["setup"]["hero"]
                    if paired_fault and hero == 2:
                        expected = [(2, "wall_timeout")]
                    elif player["id"] == "demo-b":
                        expected = {0: [(2, "cpu_timeout")], 1: [(2, "wall_timeout")]}.get(hero, [])
                    if [(f["tick"], f["code"]) for f in player["faults"] if f["terminal"]] != expected:
                        mismatches += 1
                    faults.update(f["code"] for f in player["faults"] if f["terminal"])
                if schedule["version"] >= 5:
                    traces = [p["resources"]["meter_trace"]["transport_qpc_seconds"] for p in match["players"]]
                    for step, (a,b) in enumerate(zip(traces[0]["enqueued"], traces[1]["enqueued"])):
                        first = first_request_seat(row["setup"], max(0, step-1))
                        require(a <= b if first == 0 else b <= a, "wire order differs from frozen mirror")
                        checked_sends += 1
                discrepancy_count += any(50*v != p["score"] for v,p in zip(points(match), match["players"]))
                pairs[row["pair_id"]] = pairs.get(row["pair_id"], 0) + 1
                league.replay(SimpleNamespace(db=db, id=row["id"], output=replay_path))
                replay = read_document(replay_path)
                verify_replay(replay, league.registered_game())
                require(all("meter_trace" not in p["resources"] and "stderr_tail" not in p and "metrics" not in p
                            for p in replay["result"]["players"]),
                        "private trace in distributed replay")
                frames += len(replay["frames"])
                replay_path.unlink()
    require(len(raw) == 120 and len(pairs) == 60 and set(pairs.values()) == {2}, "incomplete paired coverage")
    require(mismatches == 0 and faults == Counter(cpu_timeout=24, wall_timeout=72 if paired_fault else 24),
            f"unexpected probe faults {faults}")
    if paired_fault:
        require(discrepancy_count >= 24, "double forfeits did not override the physical score")
    return dict(matches=len(raw), mirror_pairs=len(pairs), verified_replays=len(raw), replay_steps=frames,
                metered_replies=cpu_samples, terminal_faults=dict(faults), physical_vs_competition_differences=discrepancy_count,
                public_files=len(hashes), private_database_bytes=db.stat().st_size, independent_recompute=True,
                checked_paired_sends=checked_sends, schedule_version=schedule["version"],
                execution=identity["execution"], admission=schedule["referee"]["admission"],
                public_calibration_sha256=identity["calibration_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(json.dumps(verify(parser.parse_args().run), indent=2))
