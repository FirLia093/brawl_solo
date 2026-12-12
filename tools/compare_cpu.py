"""Shadow comparison only. Never generates an admission certificate or modifies results."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from math import isfinite
from statistics import median
import subprocess

from ai_arena.runner import BotFault
from build import compile_source, ROOT
from cpu_policy import host, valid_core_set, repeat_passed, calibration_failures, TIMING
from isolated import CpuBudget, STEP_CPU_MS, HARD_STEP_MS


def capture(binary, cores, repetitions):
    """One pinned process per chosen core. Release all processes after their clock probes."""
    with ThreadPoolExecutor(len(cores)) as pool, ExitStack() as stack:
        processes = {}
        for cpu in cores:
            p = stack.enter_context(subprocess.Popen(
                [binary, str(cpu)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
            stack.callback(lambda p=p: p.kill() if p.poll() is None else None)
            processes[cpu] = p
        headers = {c: pool.submit(p.stdout.readline) for c, p in processes.items()}
        ready = {c: list(map(int, future.result(timeout=30).split())) for c, future in headers.items()}
        if any(len(h) != 5 for h in ready.values()):
            raise ValueError("incomplete clock probe")
        futures = {c: pool.submit(p.communicate, f"{repetitions}\n", timeout=180)
                   for c, p in processes.items()}
        rows = {c: [list(map(int, line.split())) for line in f.result()[0].splitlines()]
                for c, f in futures.items()}
        if any(p.returncode for p in processes.values()):
            raise RuntimeError("clock probe failed")
    return {str(c): dict(header=ready[c], rows=rows[c]) for c in cores}


def reference(headers):
    declared = {h[1] for h in headers}
    measured = [r for h in headers for r in h[2:]]
    if len(declared) != 1 or not measured or min(measured) <= 0 or min(declared) < 0:
        raise ValueError("inconsistent clock reference")
    cpuid = declared.pop()
    rate = cpuid or median(measured)
    return dict(source="CPUID.15H" if cpuid else "QPC/RDTSC", cycles_per_ms=rate,
                qpc_range=[min(measured), max(measured)],
                worst_relative_difference=max(abs(r/rate - 1) for r in measured))


def summarize(raw, rates, repetitions):
    ref = reference([v["header"] for v in raw.values()])
    tsc = ref["cycles_per_ms"]
    groups = defaultdict(Counter)
    states = {}
    expected = [(n,0,0) for n in (2250000,5500000,6750000,8250000,13500000)]
    expected += [(2250000,0,1)] + [(4096,t,0) for t in (8,10,12,18,20,22)]
    if set(raw) != set(rates) or any(type(r) not in (int, float) or not isfinite(r) or r <= 0 for r in rates.values()):
        raise ValueError("missing measured CPU")
    for key, data in raw.items():
        freq = data["header"][0]
        if [tuple(row[:3]) for row in data["rows"]] != expected * repetitions:
            raise ValueError("unexpected or incomplete workload")
        for loops, target, pause, state, cycles, inner, outer, dispatch, switches in data["rows"]:
            if min(cycles,inner,dispatch,freq) <= 0 or outer < inner or switches < 0:
                raise ValueError("invalid hardware reading")
            if not target and states.setdefault(loops,state) != state:
                raise ValueError("fixed work produced different states")
            kind = "sleep" if pause else ("fixed" if not target else f"wall_{target}")
            counts = groups[kind + ("_switched" if switches else "_uninterrupted")]
            counts["n"] += 1
            lower, upper = inner*1000/freq, outer*1000/freq
            counts["wall_total_ms"] += lower
            counts["dispatch_ms_at_tsc"] += dispatch/tsc
            a, b = cycles/rates[key], cycles/tsc
            for name, ms in [("local",a),("reference",b)]:
                counts[name+"_total_ms"] += ms
                counts[name+"_below_inner_by_1ms"] += ms < lower-1
                counts[name+"_above_outer_by_1ms"] += ms > upper+1
                for threshold in (STEP_CPU_MS, HARD_STEP_MS):
                    counts[name+"_over_"+str(threshold)] += ms > threshold
            for threshold in (STEP_CPU_MS, HARD_STEP_MS):
                counts["different_at_"+str(threshold)] += (a > threshold) != (b > threshold)
    return dict(reference=ref, samples=sum(v["n"] for v in groups.values()), groups=dict(groups))


def shadow(replies, rate):
    budget = CpuBudget(rate)
    faults = []
    if any(type(c) is not int or c < 0 or type(w) is not int or w < 0 for c,w in replies):
        raise ValueError("invalid private CPU samples")
    for tick, (current, wall_us) in enumerate(replies, start=-1):
        try:
            budget.account(current, wall_us/1000)
        except BotFault as exc:
            faults.append((tick, exc.code, exc.terminal))
            if exc.terminal:
                break
    return faults, budget.summary()


def ledger(path, tsc):
    """Re-price only observed reply prefixes. A different decision cannot predict future actions."""
    totals = Counter()
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        if conn.execute("SELECT 1 FROM incidents").fetchone():
            raise ValueError("unresolved incident")
        for row, in conn.execute("SELECT result FROM games"):
            totals["games"] += 1
            for p in json.loads(row)["players"]:
                r = p["resources"]
                trace = r["meter_trace"]
                bills = trace["replies"]
                original, stats = shadow(bills,trace["cycles_per_ms"])
                if (len(bills) != stats["cpu_samples"] + int(stats["init_cpu_ms"] is not None)
                        or any(stats[k] != r[k] for k in stats if k != "init_wall_ms")
                        or trace["exit_cycles"] < (bills[-1][0] if bills else 0)
                        or trace["exit_cycles"] / trace["cycles_per_ms"] != r["process_cpu_ms"]):
                    raise ValueError("original accounting mismatch")
                other, _ = shadow(bills,tsc)
                totals["seats"] += 1
                totals["replies"] += len(bills)
                totals["changed_seats"] += original != other
                for name, events in (("local",original),("reference",other)):
                    totals[name+"_timeouts"] += len(events)
                    totals[name+"_terminal"] += sum(e[2] for e in events)
    if not totals["games"]:
        raise ValueError("empty ledger")
    return dict(totals)


def calibration_context(data, tsc=None):
    """Classify failing samples by observed context switches. Keep the original verdict."""
    if data.get("timing") != TIMING:
        return None
    failures = calibration_failures(data)
    observed = defaultdict(Counter)
    for mode in ("isolated_windows", "concurrent_measurements"):
        for cpu, item in data[mode].items():
            def note(row, kind, flag):
                counts = observed[mode + ("_switched" if row["switches"] else "_uninterrupted")]
                counts[kind + "_samples"] += 1
                counts[kind + "_flags"] += int(flag)
            for value, row in zip(item["ratio_samples"], item["fit"], strict=True):
                note(row, "fit", abs(value/item["rate"] - 1) >= .12)
            for target in (8, 10, 12, 18, 20, 22):
                window = item["windows"][str(target)]
                for value, row in zip(window["process_ms_samples"], window["evidence"], strict=True):
                    threshold = STEP_CPU_MS if target < 15 else HARD_STEP_MS
                    def outside(value):
                        if target == threshold:
                            return abs(value-target) >= 1
                        return (value > threshold) != (target > threshold)
                    note(row, str(target), outside(value))
                    if tsc:
                        note(row, f"reference_{target}", outside(row["cycles"]/tsc))
    return dict(failures=failures, by_context=dict(observed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calibration",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--samples",type=int,default=48)
    parser.add_argument("--ledger",type=Path,action="append",default=[])
    parser.add_argument("--raw", type=Path, help="recheck an existing raw.json on this host")
    args = parser.parse_args()
    data = json.loads(args.calibration.read_bytes())
    rates = data["cycles_per_ms"]
    cores = list(map(int,rates))
    if (not 1 <= args.samples <= 256 or data["version"] != 2 or data["host"] != host()
            or not valid_core_set(host(),cores) or list(map(str,cores)) != list(rates)):
        parser.error("use an exact local calibration and 1..256 repetitions")
    args.output.mkdir(parents=True,exist_ok=False)
    if args.raw:
        raw = json.loads(args.raw.read_bytes())
        binary_hash = None
    else:
        binary = Path(compile_source(ROOT/"tests/clock_probe.cpp")["artifact"])
        raw = capture(binary, cores, args.samples)
        binary_hash = sha256(binary.read_bytes()).hexdigest()
    blob = json.dumps(raw,separators=(",",":")).encode()
    (args.output/"raw.json").write_bytes(blob)
    report = summarize(raw,rates,args.samples)
    report.update(measurement_only=True, cores=cores, repetitions=args.samples,
                  double_passed=repeat_passed(data), rates=rates,
                  raw_sha256=sha256(blob).hexdigest(), binary_sha256=binary_hash,
                  calibration_sha256=sha256(args.calibration.read_bytes()).hexdigest(),
                  calibration_context=calibration_context(data, report["reference"]["cycles_per_ms"]),
                  ledger=[ledger(path, report["reference"]["cycles_per_ms"]) for path in args.ledger])
    (args.output/"summary.json").write_bytes((json.dumps(report,indent=2)+"\n").encode())
    print(report["samples"],report["reference"],report["ledger"])


if __name__ == "__main__":
    main()
