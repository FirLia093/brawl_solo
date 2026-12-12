"""Calibrate cumulative Windows CPU cycles and compare short-window accounting."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
from hashlib import sha256
import json
import multiprocessing
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from cpu_policy import (TIMING, calibration_failures, host, primary_cores, repeat_passed,
                        thread_affinity, valid_core_set)
from windows_seat import K, P, U64, api, check, cpu_ms, cycles

thread_cycles = api(K, "QueryThreadCycleTime", W.BOOL, P, P)


class DispatchData(C.Structure):
    # winnt.h PERFORMANCE_DATA v1. No hardware counters are enabled.
    _fields_ = [("size", W.WORD), ("version", W.BYTE), ("count", W.BYTE),
                ("switches", W.DWORD), ("reasons", U64), ("cycles", U64),
                ("retry", W.DWORD), ("reserved", W.DWORD), ("unused", U64 * 32)]


@contextmanager
def profile_thread():
    enable = api(K, "EnableThreadProfiling", W.DWORD, P, W.DWORD, U64, P)
    read = api(K, "ReadThreadProfilingData", W.DWORD, P, W.DWORD, P)
    disable = api(K, "DisableThreadProfiling", W.DWORD, P)
    handle = P()

    def check_status(error):
        if error:
            raise C.WinError(error)

    def snapshot():
        data = DispatchData(C.sizeof(DispatchData), 1)
        check_status(read(handle, 1, C.byref(data)))
        return data

    check_status(enable(P(-2), 1, 0, C.byref(handle)))
    try:
        yield snapshot
    finally:
        check_status(disable(handle))


def timed_sample(snapshot, duration_ns, counter):
    # Keep the coarse CPU clock and profiling calls outside the billed interval.
    # QPC brackets each counter call. No subtraction for preemption or discarded samples.
    before = snapshot()
    a = perf_counter_ns()
    start = counter()
    b = perf_counter_ns()
    burn(duration_ns)
    c = perf_counter_ns()
    end = counter()
    d = perf_counter_ns()
    after = snapshot()
    return dict(cycles=end-start, inner_ns=c-b, outer_ns=d-a,
                switches=after.switches-before.switches, dispatch_cycles=after.cycles-before.cycles)


def process_cycles():
    return cycles(P(-1))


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


def _set_barrier(barrier):
    global _load_barrier
    _load_barrier = barrier


def characterize(cpu, repetitions, soak_seconds=0, meter_rate=None, *, synchronized=False):
    with thread_affinity(1 << cpu), profile_thread() as snapshot:
        if synchronized:
            _load_barrier.wait(timeout=60)
        if soak_seconds:
            burn(int(soak_seconds * 1e9))
        burn(30_000_000)
        if synchronized:
            _load_barrier.wait(timeout=60)
        fit = [timed_sample(snapshot, 35_000_000, cycle_thread) for _ in range(repetitions)]
        ratios = [2_000_000 * s["cycles"] / (s["inner_ns"] + s["outer_ns"]) for s in fit]
        # Sampling a runnable pinned thread. Preemption lowers ratios, so fit the upper half
        # and keep the full spread in the output for review.
        rate = median(sorted(ratios)[len(ratios) // 2:])
        report = {"fit": fit, "ratio_samples": ratios, "rate": rate, "ratio_min": min(ratios), "ratio_max": max(ratios),
                  "ratio_relative_spread": (max(ratios) - min(ratios)) / rate}
        meter_rate = rate if meter_rate is None else meter_rate
        report["windows"] = {}
        if synchronized:
            report["participants"] = _load_barrier.parties
        for ms in (2, 8, 10, 12, 18, 20, 22, 30):
            if synchronized:
                _load_barrier.wait(timeout=60)
            legacy, precise, evidence = [], [], []
            for _ in range(repetitions):
                t0 = cpu_ms(P(-1))
                sample = timed_sample(snapshot, ms * 1_000_000, process_cycles)
                legacy.append(cpu_ms(P(-1)) - t0)
                evidence.append(sample)
                precise.append(sample["cycles"] / meter_rate)
            report["windows"][str(ms)] = dict(
                evidence=evidence,
                process_ms_samples=precise, cycle_ms_median=median(precise), legacy_ms_median=median(legacy),
                cycle_abs_error_p95=p95([abs(x - ms) for x in precise]),
                legacy_abs_error_p95=p95([abs(x - ms) for x in legacy]),
                cycles_over_10=sum(x > 10 for x in precise),
                legacy_over_10=sum(x > 10 for x in legacy),
                legacy_zero_samples=legacy.count(0.0),
            )
        long_wall = perf_counter_ns()
        long_cycles, long_cpu = cycles(P(-1)), cpu_ms(P(-1))
        burn(500_000_000)
        report["long_window"] = dict(cycle_ms=(cycles(P(-1))-long_cycles)/meter_rate,
                                     os_cpu_ms=cpu_ms(P(-1))-long_cpu,
                                     wall_ms=(perf_counter_ns()-long_wall)/1e6)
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
    cli.add_argument("--repeat-of", type=Path, help="embed a previous v2 run on the same host and cores")
    args = cli.parse_args()
    if args.samples < 8 or args.soak_seconds < 0:
        cli.error("use at least eight samples per window")
    machine = host()
    eligible = primary_cores(machine)
    chosen = args.cpu or eligible
    if not valid_core_set(machine, chosen):
        cli.error(f"choose one logical CPU on each distinct performance core, e.g. {eligible}")
    if args.output.exists():
        cli.error("keep the original calibration and choose a new output")
    prior = None
    if args.repeat_of:
        prior = json.loads(args.repeat_of.read_bytes())
        if (args.repeat_of.resolve() == args.output.resolve() or prior.get("version") != 2
                or prior.get("host") != machine or prior.get("samples") != args.samples
                or prior.get("timing") != TIMING
                or prior.get("soak_seconds") != args.soak_seconds or prior.get("load_sync") != "barrier-v1"
                or list(prior.get("cycles_per_ms", {})) != list(map(str, chosen))):
            cli.error("repeat requires a different output and matching host, synchronization, ordered CPUs, soak and sample count")
        prior.pop("previous_run", None)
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
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(len(chosen))
    with ProcessPoolExecutor(max_workers=len(chosen), mp_context=ctx,
                             initializer=_set_barrier, initargs=(barrier,)) as pool:
        futures = {cpu: pool.submit(characterize, cpu, args.samples, args.soak_seconds, measured[cpu]["rate"],
                                    synchronized=True)
                   for cpu in chosen}
        loaded = {cpu: task.result() for cpu, task in futures.items()}
    rates = {cpu: value["rate"] for cpu, value in measured.items()}
    policy = dict(
        version=2, timing=TIMING, host=machine, samples=args.samples, cycles_per_ms=rates, isolated_windows=measured,
        concurrent_measurements=loaded,
        comparison_cores=comparison,
        soak_seconds=args.soak_seconds, load_sync="barrier-v1",
    )
    policy["failures"] = calibration_failures(policy)
    policy["passed"] = not policy["failures"]
    if prior is not None:
        policy["previous_run"] = prior
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(policy, indent=2) + "\n")
    # Evaluate the same JSON representation the judge will consume (string CPU keys).
    paired = repeat_passed(json.loads(args.output.read_bytes()))
    print(json.dumps(dict(passed=policy["passed"], repeat_passed=paired, cpu=machine["cpu"],
                          rates=rates, failures=policy["failures"])))
    return 0 if (paired if prior is not None else policy["passed"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
