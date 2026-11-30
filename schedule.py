"""Reproducible organizer-only draw. Seat order is independent of hero and spawn."""

from collections import Counter
from itertools import combinations
from random import Random

from maps import MAPS
from rules import encode_setup

ROSTER = [
    "GPT-6.2 Astra",
    "GPT-6.2 Sol",
    "Claude Fable 5.2",
    "Claude Opus 5.5",
    "Gemini 4 Neon",
    "Gemini 4 Hydrogen",
    "DeepSeek V4.1 Flash",
    "GLM 5.4",
    "Qwen4",
    "豆包 Seed",
]


def tables(order):
    for base in ((0, 1, 2, 4), (0, 1, 4, 6)):
        for r in range(9):
            first = [9, *((x + r) % 9 for x in base)]
            yield [order[i] for i in first]
            yield [order[i] for i in range(10) if i not in first]


def group_draw(rng, blocks):
    patterns = [sum(1 << i for i in g) for g in tables(range(10))][::2]
    used = Counter()
    permutations = []
    for _ in range(blocks):
        best_cost = float("inf")
        for attempt in range(1000):
            p = rng.sample(range(10), 10)
            bits = [1 << x for x in p]
            masks = []
            for base in patterns:
                mask = sum(bits[i] for i in range(10) if base & (1 << i))
                masks.append(min(mask, 1023 ^ mask))
            cost = sum(4 ** used[m] for m in masks)
            if cost < best_cost:
                best_cost, best, matches = cost, p, masks
        permutations.append(best)
        used.update(matches)
    return permutations, len(used)


def draw(key, profile="full"):
    if profile not in ("full", "reduced", "demo"):
        raise ValueError("unknown schedule")
    rng = Random(key)
    prefix = "practice" if profile == "demo" else "league"
    maps = [
        [m for m in sorted(MAPS) if m.startswith(prefix) and len(MAPS[m]["spawns"]) == n] for n in (2, 5)
    ]
    duels, survivals = maps
    if profile == "demo":
        duels, survivals = duels[:1], survivals[:1]
    elif len(duels) != 6 or len(survivals) != 6:
        raise ValueError("the organizer map pool is incomplete")
    variants = {"full": (6, 3), "reduced": (3, 2), "demo": (1, 1)}[profile]
    pairs = list(combinations(range(10), 2))
    rows = []

    def append(name, var, kit, group, heroes, spawns):
        order = rng.sample(range(len(group)), len(group))
        seats = [ROSTER[group[i]] for i in order]
        seed = encode_setup(len(seats), var, kit, [heroes[i] for i in order], [spawns[i] for i in order])
        rows.append(
            dict(id=f"solo-{len(rows):06d}", game="brawl_solo", map=name, seed=seed, seats=seats)
        )

    for name in duels:
        for var in range(variants[0]):
            for kit in range(4 if profile != "demo" else 1):
                for h in range(5):
                    for a, b in pairs if profile != "demo" else [(i, (i + 1) % 10) for i in range(10)]:
                        for side in range(2):
                            append(name, var, kit, [a, b], [h, h], [side, 1 - side])
    blocks = len(survivals) * variants[1]
    if profile == "demo":
        layouts = [list(range(10))]
    else:
        for _ in range(64):
            layouts, covered = group_draw(rng, blocks)
            if covered == 126:
                break
        else:
            raise ValueError("draw failed complete five-player coverage; use another key")
    for idx, name in enumerate(survivals):
        for var in range(variants[1]):
            order = layouts[idx * variants[1] + var]
            groups = list(tables(order))
            if profile == "demo":
                groups = groups[:2]
            for group in groups:
                group = rng.sample(group, 5)
                heroes = rng.sample(range(5), 5)
                seats = rng.sample(range(5), 5)
                for kit in range(4 if profile != "demo" else 1):
                    for r in range(5):
                        for s in range(5):
                            append(
                                name,
                                var,
                                kit,
                                group,
                                [heroes[(i + r) % 5] for i in range(5)],
                                [seats[(i + s) % 5] for i in range(5)],
                            )
    return rows
