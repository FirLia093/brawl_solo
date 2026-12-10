"""Compare SDK samples and referee bills for the same Windows process on each measured core."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from ai_arena.protocol import parse_action
from ai_arena.runner import Artifact, BotFault
from build import ROOT, compile_source
from cpu_policy import Calibration, host, referee_mask, thread_affinity
from isolated import WindowsBot


def sample(artifact, cpu, rate, count, mask, *, dispatch=False):
    with TemporaryDirectory() as tmp, thread_affinity(mask):
        seat = WindowsBot(artifact, Path(tmp), cpu, rate, host_mask=mask)
        def exchange(message, budget):
            started = perf_counter()
            seat.send(message.encode() + b"\n")
            return seat.receive(started, started + budget)
        rows = []
        try:
            if exchange("INIT 1 0 dispatch" if dispatch else "INIT 1 0 {}", 2) != "READY":
                raise ValueError("invalid initialization")
            for tick in range(count):
                stopped = False
                try:
                    reply = exchange(f"TURN {tick} {{}}", .25)
                except BotFault as fault:
                    if fault.code != "cpu_timeout" or (fault.terminal and not dispatch):
                        raise
                    stopped = fault.terminal
                    reply = fault.reply
                values = parse_action(reply, tick)
                row = dict(sdk_cycle_ms=values["cycles"]/rate, referee_cycle_ms=seat.budget.step_samples[-1])
                if dispatch:
                    row.update(switches=values["switches"], dispatch_ms=values["dispatch_cycles"]/rate,
                               work_wall_ms=values["wall_us"]/1000)
                else:
                    row["sdk_coarse_ms"] = values["coarse_ms"]
                rows.append(row)
                if stopped:
                    break
        finally:
            seat.close()
        return dict(samples=rows, timeouts=seat.budget.timeouts, terminated=bool(seat.budget.termination_reason),
                    tail_cpu_ms=seat.diagnostics()["tail_cpu_ms"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calibration", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dispatch", action="store_true", help="paired fixed-work Windows thread switch measurements")
    args = parser.parse_args()
    doc = json.loads(args.calibration.read_bytes())
    machine = host()
    if doc["host"] != machine:
        parser.error("use this host's measured core set")
    artifact = Artifact.read(Path(compile_source(ROOT/"tests/cpu_meter.cpp")["artifact"]))
    if args.dispatch:
        from tools.summarize_sustain import distribution
        slot, = Calibration(args.calibration).slots(2, 1, exact=True, require_repeat=True)
        groups = defaultdict(list)
        counts = defaultdict(int)
        terminal = defaultdict(int)
        with ThreadPoolExecutor(2) as pool:
            for _ in range(8):
                runs = [pool.submit(sample, artifact, cpu, rate, 256, referee_mask(machine), dispatch=True)
                        for cpu, rate in slot]
                for (cpu, _rate), run in zip(slot, runs):
                    result = run.result()
                    rows = result["samples"]
                    terminal[cpu] += int(result.get("terminated", False))
                    counts[cpu] += len(rows)
                    for row in rows:
                        groups["switched" if row["switches"] else "uninterrupted"].append(row)
        data = dict(measurement_only=True, binary_sha256=artifact.digest, samples_by_core=counts, terminated_runs_by_core=terminal,
                    groups={k:dict(samples=len(rows), judge_over_10ms=sum(row["referee_cycle_ms"] > 10 for row in rows),
                                   **{field:distribution([r[field] for r in rows]) for field in rows[0]})
                            for k, rows in groups.items()})
    else:
        cores = {cpu: sample(artifact, int(cpu), rate, 24, referee_mask(machine))
                 for cpu, rate in doc["cycles_per_ms"].items()}
        data = dict(measurement_only=True, binary_sha256=artifact.digest, cores=cores)
    with args.output.open("x",encoding="utf8",newline="\n") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
