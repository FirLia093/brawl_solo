"""Paired, organizer-only scrimmages; fixed policies, no model calls."""

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
import json
from pathlib import Path
from statistics import mean
import arena
from engine import Game
from engine.maps import MAPS
from practice import decide
from engine.rules import HEROES, encode_setup


def scrimmage(task):
    name, variant, heroes, kits, levels, spawns = task
    n = len(heroes)
    seed = encode_setup(n, variant, kits[0], ([0, 0] if n == 2 else list(range(5))), spawns)
    g = Game(name, seed, n)
    for p, h, kit in zip(g.people, heroes, kits):
        p.update(hero=h, hp=float(HEROES[h].hp), gadget=1 + kit // 2, star=1 + kit % 2)
    infos = [g.game_info(i) for i in range(n)]
    while not g.finished():
        actions = {i: decide(infos[i], g.observe(i), levels[i]) for i in g.active_seats()}
        g.step(actions)
    return g.scores(), g.tick


def experiments():
    for name, data in MAPS.items():
        if not name.startswith("league_"):
            continue
        for level in (0, 1, 2):
            if len(data["spawns"]) == 2:
                for a, b in combinations(range(5), 2):
                    for side in (0, 1):
                        yield ("matchup", name, a, b, level), (
                            name,
                            0,
                            [a, b],
                            [0, 0],
                            [level] * 2,
                            [side, 1 - side],
                        )
                for h in range(5):
                    # Edges of the 2 x 2 loadout square, plus diagonal interaction checks.
                    for a, b in combinations(range(4), 2):
                        for side in (0, 1):
                            yield ("kit", name, h, a, b, level), (
                                name,
                                1,
                                [h, h],
                                [a, b],
                                [level] * 2,
                                [side, 1 - side],
                            )
            else:
                for kit in range(4):
                    for shift in range(5):
                        slots = [(i + shift) % 5 for i in range(5)]
                        yield ("survival", name, kit, level), (
                            name,
                            0,
                            list(range(5)),
                            [kit] * 5,
                            [level] * 5,
                            slots,
                        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    samples = list(experiments())
    groups = defaultdict(list)
    with ProcessPoolExecutor(args.workers) as pool:
        outputs = pool.map(scrimmage, (t for _, t in samples), chunksize=8)
        for (key, _), (scores, ticks) in zip(samples, outputs):
            groups[key].append((scores, ticks))
    rows = [
        dict(
            condition=key,
            games=len(g),
            mean_scores=list(map(mean, zip(*(s for s, t in g)))),
            mean_ticks=mean(t for s, t in g),
        )
        for key, g in groups.items()
    ]
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(dict(games=len(samples), conditions=rows), f, ensure_ascii=False, indent=1)
    print(f"{len(samples)} games, {len(rows)} conditions -> {args.output}")


if __name__ == "__main__":
    main()
