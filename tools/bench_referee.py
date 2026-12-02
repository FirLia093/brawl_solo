"""Measure the league scheduler, sandboxed matches, SQLite and replay export."""

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

import arena
from ai_arena.runner import Artifact
from cpu_policy import Calibration, host, primary_cores
from isolated import WALL_LIMITS
from league import _run_batch, connect, replay
from engine.rules import encode_setup


def run(output, artifact, slots, executor, seats, games, maps=None):
    map_id = "solo_m01" if seats == 2 else "practice_survival_open"
    names = tuple(str(i) for i in range(seats))
    rows = [
        dict(id=f"benchmark-{i:03}", map=maps[i % len(maps)] if maps else map_id, seats=names,
             seed=encode_setup(seats, i % (6 if seats == 2 else 3), i % 4,
                               [i % 5] * 2 if seats == 2 else list(range(5)),
                               [(i + j) % seats for j in range(seats)]))
        for i in range(games)
    ]
    if seats == 2:
        for i, row in enumerate(rows):
            row.update(seed=i // 2, setup=dict(hero=i // 2 % 5, kit=i // 2 % 4, spawn_indices=[i%2, 1-i%2]))
    args = SimpleNamespace(workers=len(slots), limit=None)
    with TemporaryDirectory(dir=output.parent, prefix="brawl-bench-") as directory:
        root = Path(directory)
        db = root / "bench.sqlite"
        with closing(connect(db)) as conn:
            stats = _run_batch(args, conn, {"rows": rows}, {"benchmark": True},
                               dict.fromkeys(names, artifact), WALL_LIMITS, slots, executor)
            results = [json.loads(row[0]) for row in conn.execute("SELECT result FROM games")]
        start = perf_counter()
        replay(SimpleNamespace(db=db, id=rows[0]["id"], output=root / "one.json.gz"))
        export = perf_counter() - start
        replay_bytes = (root / "one.json.gz").stat().st_size
        db_bytes = db.stat().st_size
    phases, faults = Counter(), Counter()
    resources = []
    for result in results:
        phases.update(result["referee_wall_seconds"])
        for player in result["players"]:
            faults.update(f["code"] for f in player["faults"])
            resources.append(player["resources"])
    ticks = sum(result["steps"] for result in results)
    return stats | dict(
        executor=executor, workers=len(slots), seats=seats, matches=games, ticks=ticks,
        matches_per_second=games / stats["wall_seconds"], ticks_per_second=ticks / stats["wall_seconds"],
        representative_replay_export_seconds=export, summed_match_phase_seconds=dict(phases), faults=dict(faults),
        matches_mean_wall_s=phases["match_total"] / games, sqlite_bytes=db_bytes,
        first_replay_bytes=replay_bytes, engine_us_per_step=1e6 * phases["combat_engine"] / ticks,
        bot_mean_step_ms=sum(r["cpu_mean_ms"] * r["cpu_samples"] for r in resources if r["cpu_samples"]) /
                         sum(r["cpu_samples"] for r in resources),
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
    cli.add_argument("--configuration", action="append", metavar="EXECUTOR:WORKERS:SEATS")
    args = cli.parse_args()
    machine = host()
    doc = json.loads(args.calibration.read_text(encoding="utf-8-sig"))
    if doc["host"] != machine:
        cli.error("the calibration belongs to a different host")
    qualified = bool(doc["passed"])
    if not args.measurement_only:
        calibration = Calibration(args.calibration)
    else:
        rates = {i: doc["cycles_per_ms"][str(i)] for i in primary_cores(machine)
                 if str(i) in doc["cycles_per_ms"]}
    configs = args.configuration or ["thread:1:2", "thread:2:2", "process:1:2", "process:2:2", "process:4:2"]
    artifact = Artifact.read(args.bot)
    report = dict(cpu=machine["cpu"], windows=machine["windows"], python=machine["python"],
                  binary_sha256=artifact.digest, calibration_passed=qualified, runs=[])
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
        answer = run(args.output, artifact, slots, executor, seats, args.matches, pool)
        report["runs"].append(answer)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main()

