"""Paired cold-fighter loadout trials with independent movement policies and public holdouts."""

from concurrent.futures import ProcessPoolExecutor
from itertools import product
from math import dist
from pathlib import Path
from random import Random
import argparse
import json

import arena
from engine import Game
from engine.maps import MAPS
from practice import decide
from engine.rules import encode_setup


def simulate(task):
    name, policy, rotation, gadget, star = task
    n = len(MAPS[name]["spawns"])
    heroes = [1, 1] if n == 2 else list(range(5))
    order = Random(name).sample(range(n), n)
    spawns = order[rotation:] + order[:rotation]
    g = Game(name, encode_setup(n, 2, 0, heroes, spawns), n)
    subject = heroes.index(1)
    for i, p in enumerate(g.people):
        if p["hero"] == 1:
            p.update(gadget=gadget, star=star if i == subject else 3-star)
    infos = [g.game_info(i) for i in range(n)]
    while not g.finished():
        actions = {}
        for i in g.active_seats():
            o = g.observe(i)
            p = o["me"]
            a = decide(infos[i], o, 2)
            enemies = o["seen"]["enemies"]
            if enemies and p["hero"] == 1:
                target = min(enemies, key=lambda e: dist(p["pos"], e["pos"]))
                gap = dist(p["pos"], target["pos"])
                # The same rule controls both stars. It has no access to rival loadouts.
                radius = (1.6 if p["ammo"] else 4.8) if policy == 0 else 2.8
                if gap < radius and dist(p["pos"], g.center) < o["ring"] - 1:
                    a["move"] = [x-y for x,y in zip(p["pos"], target["pos"])]
                if a["act"] == "gadget" and gadget == 1:
                    a["aim"] = [x+v for x,v in zip(p["pos"], a["move"])]
            actions[i] = a
        g.step(actions)
    return g.scores()[subject]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    tasks = [
        (name, policy, rotation, gadget, star)
        for name, layout in MAPS.items()
        for policy, rotation, gadget, star in product(range(2), range(len(layout["spawns"])), (1,2), (1,2))
    ]
    with ProcessPoolExecutor(args.workers) as pool:
        values = list(pool.map(simulate, tasks, chunksize=4))
    with args.output.open("x", encoding="utf8") as out:
        json.dump(dict(games=len(tasks), results=list(zip(tasks, values))), out)
    print(f"{len(tasks)} paired trial games")
