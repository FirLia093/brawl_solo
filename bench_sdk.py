"""Time Solo referee batches with compiled bots on the competition map pool."""
import argparse
import concurrent.futures
from dataclasses import replace
import json
from pathlib import Path
from queue import SimpleQueue
import statistics
import time

import arena  # makes ai_arena available in the source workspace
from ai_arena.data import sha256
from ai_arena.referee import Match, Player, play
from ai_arena.registry import load_game
from ai_arena.runner import Artifact
from engine import Game
from cpu_policy import Calibration
from isolated import play_official
from maps import MAPS, load_map_file, spawn_points
from rules import decode_setup, encode_setup


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bot", type=Path)
    cli.add_argument("--organizer-maps", type=Path)
    cli.add_argument("--workers", type=int, default=1)
    cli.add_argument("--repeats", type=int, default=1)
    cli.add_argument("--calibration", type=Path)
    execution = cli.add_mutually_exclusive_group(required=True)
    execution.add_argument("--isolated-windows", action="store_true")
    execution.add_argument("--trusted-local", action="store_true")
    args = cli.parse_args()
    if args.workers < 1 or args.repeats < 1:
        cli.error("workers and repeats must be positive")
    if args.isolated_windows and not args.calibration:
        cli.error("--isolated-windows requires --calibration")
    slots = SimpleQueue()
    if args.isolated_windows:
        for slot in Calibration(args.calibration).slots(2, args.workers):
            slots.put(slot)
    bot = Artifact.read(args.bot)
    layouts = {k: v for k, v in MAPS.items() if k.startswith("solo_m")}
    registered = load_game("brawl_solo", ["adapter"])
    if args.organizer_maps:
        layouts.update(load_map_file(args.organizer_maps))
        if set(layouts) != {f"solo_m{i:02d}" for i in range(1, 7)}:
            cli.error("expected all six Solo competition maps")

    def create(name, seed, count):
        v, _, _, _ = decode_setup(count, seed)
        base = layouts[name]
        layout = dict(rows=base["rows"], spawns=spawn_points(base["spawns"], v),
                      boxes=[(x + 0.5, y + 0.5) for x, y in base["boxes"]])
        return Game(name, seed, count, layout=layout)

    fingerprint = sha256((registered.fingerprint + json.dumps(layouts, sort_keys=True)).encode())
    pool = replace(registered, create=create, fingerprint=fingerprint,
                   spec=replace(registered.spec, maps=tuple(sorted(layouts)), player_counts=(2,), max_steps=1100))
    jobs = [
        (name, encode_setup(2, repeat % 6, repeat % 4, [index % 5] * 2, [side, 1 - side]))
        for repeat in range(args.repeats) for index, name in enumerate(sorted(layouts)) for side in (0, 1)
    ]

    def run(job):
        started = time.perf_counter()
        match = Match(pool, *job, tuple(Player(f"seat-{i}", bot) for i in range(2)))
        if args.isolated_windows:
            slot = slots.get()
            try:
                result, _ = play_official(match, slot)
            finally:
                slots.put(slot)
        else:
            result, _ = play(match)
        for p in result["players"]:
            if p["faults"]:
                raise RuntimeError(f"seat {p['seat']}: {p['faults']} {p['stderr_tail']}")
        return result["steps"], time.perf_counter() - started

    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        results = list(executor.map(run, jobs))
    elapsed = time.perf_counter() - started
    print(json.dumps(dict(execution="windows-appcontainer" if args.isolated_windows else "trusted-local",
                          workers=args.workers, maps=len(layouts), matches=len(jobs), ticks=sum(n for n, _ in results),
                          wall_seconds=round(elapsed, 3), matches_per_second=round(len(jobs) / elapsed, 3),
                          median_match_seconds=round(statistics.median(t for _, t in results), 3), seat_faults=0)))


if __name__ == "__main__":
    main()
