"""Reproducible organizer-only draw. Seat order is independent of hero and spawn."""

from collections import Counter
from itertools import combinations
import json
from pathlib import Path
from random import Random

from engine.maps import MAPS
from engine.rules import encode_setup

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

VARIANTS = {"full": (6, 3), "reduced": (3, 2), "demo": (1, 1), "solo": (6, 0)}


def map_pools(profile):
    if profile == "solo":
        manifest = json.loads((Path(__file__).resolve().parents[1] / "MAP_MANIFEST.json").read_text(encoding="utf-8"))
        names = sorted(item["id"] for item in manifest["maps"])
        if len(names) != 6 or len(set(names)) != 6 or any(len(MAPS.get(n, {}).get("spawns", [])) != 2 for n in names):
            raise ValueError("the six-map Solo pool from MAP_MANIFEST.json is required in the organizer maps directory")
        return {2: names, 5: []}
    prefix = "practice" if profile == "demo" else "league"
    pools = {n: sorted(m for m, layout in MAPS.items()
                       if m.startswith(prefix) and len(layout["spawns"]) == n) for n in (2, 5)}
    return {n: names[:1] for n, names in pools.items()} if profile == "demo" else pools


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
    if profile not in VARIANTS:
        raise ValueError("unknown schedule")
    rng = Random(key)
    maps = map_pools(profile)
    duels, survivals = maps[2], maps[5]
    if profile in ("full", "reduced") and (len(duels) != 6 or len(survivals) != 6):
        raise ValueError("the organizer map pool is incomplete")
    variants = VARIANTS[profile]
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
    if profile == "solo":
        return rows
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
