"""Run the native sample in two isolated seats and reject silent fallbacks."""

import argparse
from time import perf_counter
from contextlib import ExitStack
from pathlib import Path
import arena
from ai_arena.runner import Artifact
from ai_arena.referee import Match, Player, Limits, play
from ai_arena.registry import load_game
from isolated import wrap

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    args = parser.parse_args()
    for mode, count in (("duel", 2), ("survival", 5)):
        start = perf_counter()
        with ExitStack() as stack:
            sample = Artifact.read(args.sample)
            match = Match(
                load_game("brawl_solo", ["adapter"]),
                "practice_" + mode + "_open",
                0,
                tuple(Player(str(i), stack.enter_context(wrap(sample))) for i in range(count)),
                Limits(5000, 250),
            )
            result, _ = play(match)
        for p in result["players"]:
            if p["faults"]:
                raise SystemExit(f"seat {p['seat']}: {p['faults']} {p.get('stderr_tail','')}")
        print(
            f"Isolated native {mode}: {result['steps']} ticks, zero faults, {perf_counter()-start:.2f} s."
        )
