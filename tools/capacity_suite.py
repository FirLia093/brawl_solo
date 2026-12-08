"""Run public Solo capacity profiles sequentially on one explicitly selected core set."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from ai_arena.runner import Artifact
from build import ROOT, compile_source
from cpu_policy import Calibration, calibration_failures, host, primary_cores
from tools.bench_referee import run

MAPS = ["solo_m01", "solo_m02", "solo_m03"]
# Same centre-seeking movement for every fixed workload; only the compute / wait differs.
PROFILES = {
    "template": ("template", "template", 120),
    "long-light": ("light", "light", 12),
    "long-medium": ("medium", "medium", 12),
    "long-heavy": ("heavy", "heavy", 12),
    "mixed": ("template", "heavy", 12),
    "slow-reply": ("waiting", "waiting", 12),
}
FIXTURES = {"light": (0, 0, 0), "medium": (2250000, 0, 0),
            "heavy": (6750000, 0, 0), "waiting": (0, 500, 80)}


def build_fixtures(directory, profiles):
    files = {}
    source = (ROOT / "integration/workload.cpp").read_text(encoding="utf8")
    for key in sorted({bot for name in profiles for bot in PROFILES[name][:2]}):
        path = ROOT / "sdk/player.cpp"
        if key != "template":
            work, init, wait = FIXTURES[key]
            path = directory / (key + ".cpp")
            path.write_text(f"#define SOLO_WORK {work}\n#define SOLO_INIT_WALL_MS {init}\n"
                            f"#define SOLO_PERIODIC_WALL_MS {wait}\n" + source, encoding="utf8")
        files[key] = Artifact.read(Path(compile_source(path)["artifact"]))
    return files


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("calibration", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--workers", type=int, required=True)
    cli.add_argument("--measurement-only", action="store_true")
    cli.add_argument("--keep-databases", action="store_true", help="keep private per-profile SQLite records in the new output directory")
    cli.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    cli.add_argument("--matches", type=int, help="override the number of games per profile (complete pairs)")
    args = cli.parse_args()
    if args.matches is not None and (args.matches < 2 or args.matches % 2):
        cli.error("matches must be even and at least two")
    doc = json.loads(args.calibration.read_bytes())
    if doc["version"] != 2 or doc["host"] != host():
        cli.error("version 2 calibration on this exact host is required")
    failures = calibration_failures(doc)
    if not args.measurement_only:
        slots = Calibration(args.calibration).slots(2, args.workers, exact=True)
    else:
        cores = [(int(k), v) for k, v in doc["cycles_per_ms"].items()]
        if (args.workers < 1 or len(cores) != 2 * args.workers or
                any(cpu not in primary_cores(host()) for cpu, _ in cores)):
            cli.error("use a measured set of two distinct physical cores per worker")
        slots = [tuple(cores[i:i+2]) for i in range(0, len(cores), 2)]
    args.output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as scratch:
        before = perf_counter()
        bots = build_fixtures(Path(scratch), args.profiles)
        prepare_seconds = perf_counter()-before
        for name in args.profiles:
            left, right, count = PROFILES[name]
            count = args.matches or count
            stats = run(args.output/"bench.json", bots[left], slots, "process", 2, count, MAPS,
                        opponent=bots[right], resume_after=8 if name == "template" and count > 8 else 0,
                        verify_all=name == "template", keep_database=args.output/(name+".sqlite") if args.keep_databases else None)
            row = dict(profile=name, measured_only=args.measurement_only,
                       calibration_passed=doc["passed"] is True and not failures, calibration_failures=failures,
                       calibration_sha256=sha256(args.calibration.read_bytes()).hexdigest(),
                       cpu_model=doc["host"]["cpu"], os=doc["host"]["windows"], python=sys.version.split()[0],
                       build_cache_and_prepare_seconds=prepare_seconds,
                       bots={side: bots[key].digest for side, key in (("a",left),("b",right))}, stats=stats)
            (args.output/(name+".json")).write_text(json.dumps(row, indent=2)+"\n", encoding="utf8")
            print(name, stats["complete"], round(stats["matches_per_second"], 3), stats["faults"], flush=True)


if __name__ == "__main__":
    main()
