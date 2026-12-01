"""Run the native sample in two isolated seats and reject silent fallbacks."""

import argparse
from time import perf_counter
from pathlib import Path
import arena
from ai_arena.runner import Artifact
from ai_arena.referee import Match, Player
from ai_arena.registry import load_game
from cpu_policy import Calibration
from isolated import play_official

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--with-survival", action="store_true")
    args = parser.parse_args()
    calibration = Calibration(args.calibration)
    sample = Artifact.read(args.sample)
    cases = [("solo_m01", 2)]
    if args.with_survival:
        cases.append(("practice_survival_open", 5))
    for map_id, count in cases:
        start = perf_counter()
        match = Match(load_game("brawl_solo", ["adapter"]), map_id, 0,
                      tuple(Player(str(i), sample) for i in range(count)))
        slot, = calibration.slots(count, 1)
        result, _ = play_official(match, slot)
        for p in result["players"]:
            if p["faults"]:
                raise SystemExit(f"seat {p['seat']}: {p['faults']} {p.get('stderr_tail','')}")
        print(
            f"Isolated native {map_id}: {result['steps']} ticks, zero faults, {perf_counter()-start:.2f} s."
        )
