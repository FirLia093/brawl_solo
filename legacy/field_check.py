"""Independent survival check: alternate openings, opponents and spacing policy."""

from concurrent.futures import ProcessPoolExecutor
from itertools import product
from math import dist
from statistics import mean
import argparse
import json
import random
from pathlib import Path
import arena
from engine import Game
from engine.maps import MAPS
from engine.rules import encode_setup
from practice import decide


def run(task):
    name, kit, variant, shift, policy = task
    order = random.Random(f"{name}/{kit}/{variant}").sample(range(5), 5)
    seats = [order[(i + shift) % 5] for i in range(5)]
    g = Game(name, encode_setup(5, variant, kit, list(range(5)), seats), 5)
    infos = [g.game_info(i) for i in range(5)]
    while not g.finished():
        commands = {}
        for i in g.active_seats():
            obs = g.observe(i)
            p = obs["me"]
            action = decide(infos[i], obs, 2)
            enemies = obs["seen"]["enemies"]
            if policy and enemies:
                target = min(enemies, key=lambda enemy: dist(p["pos"], enemy["pos"]))
                gap = dist(p["pos"], target["pos"])
                min_gap = [4.5, 1.0, 4.8, 0.2, 6.0][i]
                if gap < min_gap and dist(p["pos"], g.center) < obs["ring"] - 1:
                    action["move"] = [x - y for x, y in zip(p["pos"], target["pos"])]
                    if i in (2, 4) and p["gadget"] == 2 and action["act"] == "gadget" and i == 2:
                        action["aim"] = [x + v for x, v in zip(p["pos"], action["move"])]
                if i == 3 and p["ammo"] == 1 and gap > 2 and p["hp"] < 2000:
                    action["act"] = "none"
            commands[i] = action
        g.step(commands)
    return g.scores()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    a = parser.parse_args()
    maps = [m for m in MAPS if m.startswith("league_survival")]
    tasks = list(product(maps, range(4), (1, 2), range(5), range(2)))
    with ProcessPoolExecutor(a.workers) as pool:
        scores = list(pool.map(run, tasks, chunksize=5))
    groups = [
        [round(mean(s[i] for t, s in zip(tasks, scores) if t[-1] == policy), 3) for i in range(5)]
        for policy in range(2)
    ]
    with a.output.open("x", encoding="utf8") as file:
        json.dump(dict(games=len(tasks), policy_mean=groups, results=list(zip(tasks, scores))), file)
    print(groups)
