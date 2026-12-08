"""Compare SDK samples and referee bills for the same Windows process on each measured core."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from ai_arena.protocol import parse_action
from ai_arena.runner import Artifact, BotFault
from build import ROOT, compile_source
from cpu_policy import host, referee_mask, thread_affinity
from isolated import WindowsBot


def sample(artifact, cpu, rate, count, mask):
    with TemporaryDirectory() as tmp, thread_affinity(mask):
        seat = WindowsBot(artifact, Path(tmp), cpu, rate, host_mask=mask)
        def exchange(message, budget):
            started = perf_counter()
            seat.send(message.encode() + b"\n")
            return seat.receive(started, started + budget)
        rows = []
        try:
            if exchange("INIT 1 0 {}", 2) != "READY":
                raise ValueError("invalid initialization")
            for tick in range(count):
                try:
                    reply = exchange(f"TURN {tick} {{}}", .25)
                except BotFault as fault:
                    if fault.terminal or fault.code != "cpu_timeout":
                        raise
                    reply = fault.reply
                values = parse_action(reply, tick)
                rows.append(dict(sdk_cycle_ms=values["cycles"]/rate, sdk_coarse_ms=values["coarse_ms"],
                                 referee_cycle_ms=seat.budget.step_samples[-1]))
        finally:
            seat.close()
        return dict(samples=rows, timeouts=seat.budget.timeouts, tail_cpu_ms=seat.diagnostics()["tail_cpu_ms"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calibration", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    doc = json.loads(args.calibration.read_bytes())
    machine = host()
    if doc["host"] != machine:
        parser.error("use this host's measured core set")
    artifact = Artifact.read(Path(compile_source(ROOT/"tests/cpu_meter.cpp")["artifact"]))
    data = {cpu: sample(artifact, int(cpu), rate, 24, referee_mask(machine))
            for cpu, rate in doc["cycles_per_ms"].items()}
    args.output.write_text(json.dumps(dict(measurement_only=True, binary_sha256=artifact.digest,
                                           cores=data), indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
