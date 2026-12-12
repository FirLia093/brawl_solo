"""Measure the league scheduler, sandboxed matches, SQLite and replay export."""

import argparse
from collections import Counter, defaultdict, deque
from contextlib import closing
import json
from pathlib import Path
from hashlib import sha256
from math import ceil
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter, time
from types import SimpleNamespace

import arena
from ai_arena.runner import Artifact
from cpu_policy import Calibration, calibration_failures, host, valid_core_set
from isolated import EXECUTION, WALL_LIMITS
from league import _run_batch, connect, registered_game, replay, slot_assignments
from engine.rules import encode_setup
from event_admin.solo import draw_solo
from ai_arena.data import read_document
from ai_arena.referee import verify_replay


def benchmark_rows(seats, games, maps, *, version=5):
    names = tuple(str(i) for i in range(seats))
    if seats == 2:
        if games % 2:
            raise ValueError("Solo benchmarks require complete mirrored pairs")
        pool = maps or ["solo_m01"]
        seeds = ceil(games / (40 * len(pool)))
        draw = draw_solo(names, pool, seeds, "public-capacity-v1", version=version)
        groups = defaultdict(deque)
        for first, second in zip(draw[::2], draw[1::2]):
            key = first["map"], first["setup"]["hero"], first["setup"]["kit"]
            groups[key].append((first, second))
        rows = []
        for index in range(games // 2):
            cell, map_index = divmod(index, len(pool))
            # Five heroes and four kits are coprime. Every 20 cells visit all combinations.
            key = pool[map_index], (cell + 2*map_index) % 5, (cell + map_index) % 4
            rows.extend(groups[key].popleft())
        return rows
    return [dict(id=f"benchmark-{i:03}", map="practice_survival_open", seats=names,
                 seed=encode_setup(seats, i % 3, i % 4, list(range(5)),
                                   [(i + j) % seats for j in range(seats)])) for i in range(games)]


def percentiles(values):
    ordered = sorted(values)
    if not ordered:
        return {}
    return {str(p): ordered[ceil(len(ordered)*p/100)-1] for p in (50, 95, 99, 100)}


def run(output, artifact, slots, executor, seats, games, maps=None, *, opponent=None, resume_after=0, verify_all=False,
        keep_database=None):
    rows = benchmark_rows(seats, games, maps)
    clock_anchor = {"qpc_seconds": perf_counter(), "unix_seconds": time()}
    # Exercise the same private resource writes as the native Solo organizer.
    batch_doc = {"rows": rows, "referee": {"execution": EXECUTION} if seats == 2 else {}}
    artifacts = dict.fromkeys(rows[0]["seats"], artifact)
    if opponent is not None:
        artifacts["1"] = opponent
    args = SimpleNamespace(workers=len(slots), limit=None)
    with TemporaryDirectory(dir=output.parent, prefix="brawl-bench-") as directory:
        root = Path(directory)
        db = keep_database or root / "bench.sqlite"
        if keep_database is not None:
            db.touch(exist_ok=False)
        with closing(connect(db)) as conn:
            completions = []
            def batch(limit):
                prior_count, prior_time = completions[-1] if completions else (0, 0)
                def stamp(count, elapsed):
                    completions.append((prior_count + count, prior_time + elapsed))
                args.limit = limit
                return _run_batch(args, conn, batch_doc, {"benchmark": True},
                                  artifacts, WALL_LIMITS, slots, executor, on_commit=stamp)
            first = batch(resume_after) if resume_after else None
            stats = batch(None)
            if first:
                stats["wall_seconds"] += first["wall_seconds"]
                stats["db_write_seconds"] += first["db_write_seconds"]
                stats["first_batch"] = first["added"]
                stats["resumed_batch"] = stats["added"]
                stats["added"] += first["added"]
            results = [json.loads(row[0]) for row in conn.execute("SELECT result FROM games")]
        start = perf_counter()
        path = root / "one.json.gz"
        for row in rows if verify_all else rows[:1]:
            replay(SimpleNamespace(db=db, id=row["id"], output=path))
            verify_replay(read_document(path), registered_game())
            if row is rows[0]:
                export = perf_counter() - start
                first_replay_bytes = path.stat().st_size
            if verify_all and row is not rows[-1]:
                path.unlink()
        verification_seconds = perf_counter() - start
        replay_bytes = first_replay_bytes
        db_bytes = db.stat().st_size
    phases, faults = Counter(), Counter()
    resources = []
    for result in results:
        phases.update(result["referee_wall_seconds"])
        for player in result["players"]:
            faults.update(f["code"] for f in player["faults"])
            resources.append(player["resources"])
    results_by_id = {r["match_id"]: r for r in results}
    core_pairs = {}
    core_counts = {name: Counter() for name in artifacts}
    if seats == 2:
        for index, row in slot_assignments(rows, len(slots)):
            actual = {p["id"]: p["resources"]["logical_cpu"] for p in results_by_id[row["id"]]["players"]}
            if set(actual.values()) != {cpu for cpu, _ in slots[index]}:
                raise ValueError("runtime core differs from allocated slot")
            previous = core_pairs.get(row["pair_id"])
            if previous and any(actual[p] == previous[p] for p in actual):
                raise ValueError("physical cores did not swap in the paired leg")
            core_pairs[row["pair_id"]] = actual
            for name, cpu in actual.items():
                core_counts[name][cpu] += 1
    sample_count = sum(r["cpu_samples"] for r in resources)
    sample_total_ms = sum(r["cpu_mean_ms"]*r["cpu_samples"] for r in resources if r["cpu_samples"])
    cpu_terminations_by_core = defaultdict(Counter)
    for resource in resources:
        if resource["cpu_termination"]:
            cpu_terminations_by_core[resource["logical_cpu"]][resource["cpu_termination"]] += 1
    ticks = sum(result["steps"] for result in results)
    return stats | dict(
        schedule_version=5 if seats == 2 else None, executor=executor, workers=len(slots), seats=seats, matches=games, ticks=ticks, clock_anchor=clock_anchor,
        matches_per_second=games / stats["wall_seconds"], ticks_per_second=ticks / stats["wall_seconds"],
        replay_verifications=len(rows) if verify_all else 1, replay_verification_seconds=verification_seconds,
        representative_replay_verify_and_export_seconds=export, summed_match_phase_seconds=dict(phases), faults=dict(faults),
        wall_s_percentiles=percentiles([r["referee_wall_seconds"]["match_total"] for r in results]),
        steps_percentiles=percentiles([r["steps"] for r in results]),
        physical_scores_sha256=sha256(json.dumps(
            [(r["id"], [p["score"] for p in results_by_id[r["id"]]["players"]]) for r in rows]
        ).encode()).hexdigest(),
        terminations=dict(Counter(f["code"] for r in results for p in r["players"] for f in p["faults"] if f["terminal"])),
        hero_counts=dict(Counter(row["setup"]["hero"] for row in rows)) if seats == 2 else {},
        kit_counts=dict(Counter(row["setup"]["kit"] for row in rows)) if seats == 2 else {},
        committed_games_and_elapsed_seconds=completions,
        runtime_core_counts=core_counts, cpu_timeouts=sum(r["cpu_timeouts"] for r in resources),
        cpu_terminations_by_core=dict(cpu_terminations_by_core),
        private_meter_replies=sum(len(r.get("meter_trace", {}).get("replies", [])) for r in resources),
        tail_cpu_ms_percentiles=percentiles([r["tail_cpu_ms"] for r in resources]),
        init_wall_ms_percentiles=percentiles([r["init_wall_ms"] for r in resources if r["init_wall_ms"] is not None]),
        core_pairs_checked=len(core_pairs),
        map_counts=dict(Counter(row["map"] for row in rows)),
        mirror_pairs=len({row["pair_id"] for row in rows}) if seats == 2 else None,
        init_cpu_ms_percentiles=percentiles([r["init_cpu_ms"] for r in resources if r["init_cpu_ms"] is not None]),
        matches_mean_wall_s=phases["match_total"] / games, sqlite_bytes=db_bytes,
        first_replay_bytes=replay_bytes, engine_us_per_step=1e6 * phases["combat_engine"] / ticks,
        bot_mean_step_ms=sample_total_ms / sample_count if sample_count else None,
        bot_peak_commit_bytes=max(r["peak_commit_bytes"] for r in resources),
        median_cpu_read_us=median(r["accounting_read_us"] for r in resources if r["accounting_read_us"] is not None),
        median_seat_init_wall_ms=median(r["init_wall_ms"] for r in resources if r["init_wall_ms"] is not None),
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bot", type=Path)
    cli.add_argument("calibration", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--measurement-only", action="store_true",
                     help="report sandbox performance on an unqualified host without publishing standings")
    cli.add_argument("--matches", type=int, default=12)
    cli.add_argument("--public-pool", action="store_true", help="cycle through all three public Solo maps")
    cli.add_argument("--opponent", type=Path)
    cli.add_argument("--resume-after", type=int, default=0)
    cli.add_argument("--verify-all-replays", action="store_true")
    cli.add_argument("--configuration", action="append", metavar="EXECUTOR:WORKERS:SEATS")
    args = cli.parse_args()
    if not 0 <= args.resume_after < args.matches:
        cli.error("resume-after must be smaller than the number of games")
    opponent = Artifact.read(args.opponent) if args.opponent else None
    machine = host()
    doc = json.loads(args.calibration.read_text(encoding="utf-8-sig"))
    if doc["host"] != machine:
        cli.error("the calibration belongs to a different host")
    qualified = doc.get("version") == 2 and doc.get("passed") is True and not calibration_failures(doc)
    if not args.measurement_only:
        calibration = Calibration(args.calibration)
    else:
        rates = {int(i): value for i, value in doc["cycles_per_ms"].items()}
        if not valid_core_set(machine, rates):
            cli.error("measurement requires one logical CPU per performance core")
    configs = args.configuration or ["thread:1:2", "thread:2:2", "process:1:2", "process:2:2", "process:4:2"]
    artifact = Artifact.read(args.bot)
    report = dict(cpu=machine["cpu"], windows=machine["windows"], python=machine["python"],
                  binary_sha256=artifact.digest, calibration_passed=qualified, measurement_only=args.measurement_only,
                  opponent_sha256=opponent.digest if opponent else artifact.digest, runs=[])
    for config in configs:
        executor, workers, seats = config.split(":")
        workers, seats = int(workers), int(seats)
        if executor not in ("thread", "process") or not 0 < workers <= args.matches or seats not in (2, 5):
            cli.error(f"invalid benchmark configuration {config}")
        if args.measurement_only:
            if workers * seats > len(rates):
                cli.error(f"insufficient distinct physical cores for {config}")
            cpus = list(rates)
            slots = [tuple((cpu, rates[cpu]) for cpu in cpus[i:i + seats])
                     for i in range(0, workers * seats, seats)]
        else:
            slots = calibration.slots(seats, workers)
        if args.public_pool and seats != 2:
            cli.error("the public Solo pool requires two seats")
        pool = ["solo_m01", "solo_m02", "solo_m03"] if args.public_pool else None
        answer = run(args.output, artifact, slots, executor, seats, args.matches, pool, opponent=opponent,
                     resume_after=args.resume_after, verify_all=args.verify_all_replays)
        report["runs"].append(answer)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main()

