"""Publish a verifiable exposure table from the sealed draw, without rerolling it."""

import argparse
from collections import Counter
from itertools import combinations
import json
from math import atan2
from pathlib import Path

from league import unpack
from engine.maps import terrain
from engine.rules import decode_setup


def describe(path):
    doc, digest = unpack(path)
    groups, pairs, neighbors, appearances, starts = (Counter() for _ in range(5))
    rings = {}
    for row in doc["rows"]:
        seats = row["seats"]
        n = len(seats)
        var, kit, heroes, slots = decode_setup(n, row["seed"])
        for name, h, slot in zip(seats, heroes, slots):
            appearances[n, name, h] += 1
            starts[n, name, slot] += 1
        for a, b in combinations(sorted(seats), 2):
            pairs[n, a, b] += 1
        if n == 5:
            groups[tuple(sorted(seats))] += 1
            key = (row["map"], var)
            if key not in rings:
                rows, _, _, positions, _ = terrain(*key)
                cx, cy = len(rows[0])/2, len(rows)/2
                rings[key] = sorted(range(n), key=lambda i: atan2(positions[i][1]-cy, positions[i][0]-cx))
            names = [seats[slots.index(slot)] for slot in rings[key]]
            for i, name in enumerate(names):
                neighbors[tuple(sorted((name, names[(i+1) % n])))] += 1

    def records(counts):
        return [[*key, value] for key, value in sorted(counts.items())]

    return dict(schedule_sha256=digest, groups=records(groups), pairs=records(pairs),
                adjacent_starts=records(neighbors), hero_appearances=records(appearances),
                spawn_appearances=records(starts))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("schedule", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    report = describe(args.schedule)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
