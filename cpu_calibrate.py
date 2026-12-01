"""Calibrate cumulative Windows CPU cycles and compare short-window accounting."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import ctypes as C
from ctypes import wintypes as W
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from cpu_policy import host, primary_cores, thread_affinity
from windows_seat import K, P, U64, api, check, cpu_ms, cycles

thread_cycles = api(K, "QueryThreadCycleTime", W.BOOL, P, P)


def cycle_thread():
    count = U64()
    check(thread_cycles(P(-2), C.byref(count)))
    return count.value


def burn(ns):
    value = b"brawl calibrated CPU work"
    start = perf_counter_ns()
    while perf_counter_ns() - start < ns:
        for _ in range(16):
            value = sha256(value).digest()
    return (perf_counter_ns() - start) / 1e6


def p95(samples):
    return sorted(samples)[ceil(len(samples) * .95) - 1]


def characterize(cpu, repetitions, soak_seconds=0, meter_rate=None):
    with thread_affinity(1 << cpu):
        if soak_seconds:
            burn(int(soak_seconds * 1e9))
        burn(30_000_000)
        ratios = []
        for _ in range(repetitions):
            start = cycle_thread()
            elapsed = burn(35_000_000)
            ratios.append((cycle_thread() - start) / elapsed)
        # Sampling a runnable pinned thread. Preemption lowers ratios, so fit the upper half
        # and keep the full spread in the output for review.
        rate = median(sorted(ratios)[len(ratios) // 2:])
        report = {"rate": rate, "ratio_min": min(ratios), "ratio_max": max(ratios),
                  "ratio_relative_spread": (max(ratios) - min(ratios)) / rate}
        meter_rate = rate if meter_rate is None else meter_rate
        report["windows"] = {}
        for ms in (2, 8, 10, 12, 30):
            legacy, precise = [], []
            for _ in range(repetitions):
                c0, t0 = cycles(P(-1)), cpu_ms(P(-1))
                burn(ms * 1_000_000)
                t1, c1 = cpu_ms(P(-1)), cycles(P(-1))
                legacy.append(t1 - t0)
                precise.append((c1 - c0) / meter_rate)
            report["windows"][str(ms)] = dict(
                cycle_ms_median=median(precise), legacy_ms_median=median(legacy),
                cycle_abs_error_p95=p95([abs(x - ms) for x in precise]),
                legacy_abs_error_p95=p95([abs(x - ms) for x in legacy]),
                cycles_over_10=sum(x > 10 for x in precise),
                legacy_over_10=sum(x > 10 for x in legacy),
                legacy_zero_samples=legacy.count(0.0),
            )
        work = []
        for _ in range(repetitions):
            value = b"fixed SHA-256 work"
            initial = cycle_thread()
            for _ in range(20_000):
                value = sha256(value).digest()
            work.append(20_000 * meter_rate / (cycle_thread() - initial))
        report["sha256_per_cpu_ms"] = median(work)
        report["read_cost_us"] = {}
        for func in (cycles, cpu_ms):
            start = perf_counter_ns()
            for _ in range(5000):
                func(P(-1))
            report["read_cost_us"][func.__name__] = (perf_counter_ns() - start) / 5_000_000
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--samples", type=int, default=15)
    cli.add_argument("--cpu", type=int, action="append", help="repeat to select physical cores")
    cli.add_argument("--soak-seconds", type=int, default=5)
    cli.add_argument("--compare-efficiency", action="store_true", help="include lower performance classes")
    args = cli.parse_args()
    if args.samples < 8 or args.soak_seconds < 0:
        cli.error("use at least eight samples per window")
    machine = host()
    eligible = primary_cores(machine)
    chosen = args.cpu or eligible
    if not chosen or len(set(chosen)) != len(chosen) or not set(chosen) <= set(eligible):
        cli.error(f"choose distinct physical cores from {eligible}")
    measured = {cpu: characterize(cpu, args.samples) for cpu in chosen}
    comparison = {}
    if args.compare_efficiency:
        lower_classes = {}
        peak = max(row["efficiency_class"] for row in machine["topology"])
        for row in machine["topology"]:
            if row["efficiency_class"] < peak:
                lower_classes.setdefault(row["efficiency_class"], row["cpu"])
        comparison = {cpu: characterize(cpu, args.samples) for cpu in lower_classes.values()}
    # Each process runs its own pinned load outside the GIL.
    with ProcessPoolExecutor(max_workers=len(chosen)) as pool:
        futures = {cpu: pool.submit(characterize, cpu, args.samples, args.soak_seconds, measured[cpu]["rate"])
                   for cpu in chosen}
        loaded = {cpu: task.result() for cpu, task in futures.items()}
    rates = {cpu: value["rate"] for cpu, value in measured.items()}
    policy = dict(
        version=1, host=machine, samples=args.samples, cycles_per_ms=rates, isolated_windows=measured,
        concurrent_measurements=loaded,
        comparison_cores=comparison,
        soak_seconds=args.soak_seconds,
        passed=all(
            value["windows"]["8"]["cycles_over_10"] == 0
            and value["windows"]["12"]["cycles_over_10"] == args.samples
            and value["windows"]["10"]["cycle_abs_error_p95"] < 1.0
            and loaded[cpu]["windows"]["8"]["cycles_over_10"] == 0
            and loaded[cpu]["windows"]["12"]["cycles_over_10"] == args.samples
            and loaded[cpu]["windows"]["10"]["cycle_abs_error_p95"] < 1.0
            and abs(loaded[cpu]["rate"] / rates[cpu] - 1) < .03
            and value["ratio_relative_spread"] < .12
            and loaded[cpu]["ratio_relative_spread"] < .12
            for cpu, value in measured.items()
        ),
    )
    args.output.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(passed=policy["passed"], cpu=machine["cpu"], rates=rates)))
    return 0 if policy["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
