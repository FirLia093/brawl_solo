"""Compare a compiled C++17 SDK driver with the Python Solo referee, step by step."""
import argparse
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import time

import arena  # makes ai_arena available in the source workspace
from ai_arena.game import InvalidAction
from engine import Game, IDLE
from maps import MAPS, load_map_file, spawn_points
from rules import HEROES, encode_setup
from sdk_rules import OUTPUT, generate

ABS_TOL = 1e-8
REL_TOL = 1e-12


def fields(d, names):
    return [d[k] for k in names.split()]


def motion(m):
    if m is None:
        return None
    return [fields(m, "start end begin until cast") + [m.get("power", 1.0), m.get("stopped", False)],
            m["kind"], m["touched"]]


def signature(g):
    def seen(seat):
        enemies = g.observe(seat)["seen"]["enemies"]
        return enemies[0]["pos"] if enemies else None

    return [
        [g.tick, g.ring(), g.finished(), *map(int, g.scores()), seen(0), seen(1), g.serial],
        [[fields(p, "id hero gadget star pos vel hp ammo progress energy cubes death gadget_ready "
                    "passive_ready unlock full_since primed haste slow shield reveal action combat"), motion(p["motion"])]
         for p in g.people],
        [[fields(b, "id source cast kind pos direction speed remaining traveled damage radius pierce breaks push power"),
          b["touched"]] for b in g.projectiles],
        [fields(b, "id source cast kind pos due radius damage breaks push direction power") for b in g.blasts],
        [fields(e, "due source kind direction cast aim power") + [e.get("buff", False), e.get("long", False), e.get("index", 0)]
         for e in g.pending],
        [fields(b, "id pos hp") for b in g.boxes],
        [fields(b, "id pos") for b in g.drops],
        g.broken,
        [[e["type"], [e["seat"], e.get("target", -1), e.get("cast", 0), e.get("kind", e.get("action", "none")),
                      e.get("id"), float(e.get("damage", 0))]] for e in g.events],
    ]


def compare(want, got, path=""):
    if isinstance(want, (list, tuple)) and isinstance(got, list) and len(want) == len(got):
        for i, (w, g) in enumerate(zip(want, got)):
            compare(w, g, f"{path}[{i}]")
        return
    if isinstance(want, float) and type(got) in (float, int) and math.isclose(want, got, abs_tol=ABS_TOL, rel_tol=REL_TOL):
        return
    if isinstance(want, (int, bool, str, type(None))) and type(got) is type(want) and want == got:
        return
    raise AssertionError(f"{path}: Python {want!r}, C++ {got!r}")


class Driver:
    def __init__(self, executable):
        self.process = subprocess.Popen([str(executable.resolve())], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, encoding="utf-8")
        self.steps = self.matches = self.observations = self.invalid = 0
        self.events = set()
        self.draws = self.wins = self.broken = 0
        self.rules_exercised = set()

    def exchange(self, op, data):
        self.process.stdin.write(op + " " + json.dumps(data, separators=(",", ":")) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError(f"SDK driver exited with code {self.process.wait()}")
        return json.loads(line)

    def start(self, g):
        for h in g.history:
            h.clear()
        g.capture()
        got = self.exchange("I", dict(rows=g.rows, boxes=[b["pos"] for b in g.boxes], people=g.people, max_steps=g.max_steps))
        compare(signature(g), got, "initial")
        self.matches += 1

    def step(self, g, actions, label):
        normalized, accepted = {}, []
        for seat, a in enumerate(actions):
            try:
                normalized[seat] = g.validate_action(seat, a)
                accepted.append(True)
            except InvalidAction:
                normalized[seat] = g.fallback(seat)
                accepted.append(False)
                self.invalid += 1
        got = self.exchange("S", actions)
        before = len(g.broken)
        g.step(normalized)
        compare([accepted, signature(g)], got, f"{label} tick={g.tick}")
        self.steps += 1
        self.events.update(e["type"] for e in g.events)
        self.broken += len(g.broken) - before
        for p in g.people:
            if p["motion"]:
                self.rules_exercised.add(p["motion"]["kind"])
            for k in ("slow", "shield", "haste", "primed"):
                if p[k] > g.tick:
                    self.rules_exercised.add(k)
        if g.finished():
            if g.scores() == [50, 50]:
                self.draws += 1
            else:
                self.wins += 1

    def observe(self, g, seat):
        info = dict(data=g.game_info(seat), seats=2, game="brawl_solo", rules="solo-1.0")
        o = g.observe(seat)
        seen = o["seen"]
        enemies = seen["enemies"]
        signature = [
            [o["tick"], seen["tick"], o["alive"], o["ring"], bool(enemies), enemies[0]["pos"] if enemies else None],
            [fields(b, "id mine pos direction speed radius remaining kind pierce breaks") for b in seen["shots"]],
            [[None if b["id"] == "landing" else b["id"], b.get("mine", False), b["pos"], b["due"],
              b["radius"], b["id"] == "landing"] for b in seen["warnings"]],
            seen["broken"],
        ]
        compare(signature, self.exchange("O", dict(info=json.dumps(info), observation=json.dumps(o), seat=seat)),
                f"wire seat={seat} tick={g.tick}")
        self.observations += 1
        return seen


def at(kind, aim, move=(0, 0)):
    return dict(act=kind, aim=list(aim), move=list(move))


def fresh(hero, kit, name="practice_duel_open", layout=None, variant=0, side=0):
    seed = encode_setup(2, variant, kit, [hero] * 2, [side, 1 - side])
    return Game(name, seed, 2, layout=layout)


def maps_for_test(private):
    layouts = {k: v for k, v in MAPS.items() if k.startswith("solo_m")}
    if private:
        layouts.update(load_map_file(private))
        if set(layouts) != {f"solo_m{i:02d}" for i in range(1, 7)}:
            raise ValueError("expected all six Solo competition maps")
    return layouts


def matrix(d, layouts, base_seed):
    for name, base in sorted(layouts.items()):
        for hero in range(5):
            for kit in range(4):
                for side in (0, 1):
                    for variant in range(6):
                        seed = base_seed + 10000 * int(name[-2:]) + 1000 * hero + 100 * kit + 10 * side + variant
                        rng = random.Random(seed)
                        layout = dict(rows=base["rows"], spawns=spawn_points(base["spawns"], variant),
                                      boxes=[(x + 0.5, y + 0.5) for x, y in base["boxes"]])
                        g = fresh(hero, kit, name, layout, variant, side)
                        for p in g.people:
                            p["hp"] *= (0.68, 0.84, 1)[variant % 3]
                            p["ammo"] = 1 + variant % 3
                            p["energy"] = HEROES[hero].threshold if variant % 2 else 0
                            p["gadget_ready"] = variant % 3
                        # Variant zero runs to an official terminal state for every map/kit/side.
                        limit = 49 if variant else g.max_steps
                        d.start(g)
                        label = f"{name} h={hero} kit={kit} side={side} variant={variant} seed={seed}"
                        for t in range(limit):
                            if g.finished():
                                break
                            if t >= 85:
                                d.step(g, [IDLE, IDLE], label)
                                continue
                            actions = []
                            for seat, p in enumerate(g.people):
                                aim = g.people[1 - seat]["pos"]
                                dx, dy = (aim[axis] - p["pos"][axis] for axis in range(2))
                                direction = (dx + rng.uniform(-5, 5), dy + rng.uniform(-5, 5))
                                kind = ("super", "gadget", "attack")[(t // 4 + variant + seat) % 3]
                                actions.append(at(kind, aim, direction))
                            d.step(g, actions, label)


def room(*, grass=False, wall=False, boxes=()):
    rows = ["#############"] + ["#...........#"] * 7 + ["#############"]
    rows[4] = "#..." + ("+" if wall else ".") + "..." + ("~" if grass else ".") + "...#"
    return dict(rows=rows, spawns=[(2.5, 4.5), (8.5, 4.5)], boxes=list(boxes))


def focused(d, layouts):
    illegal = ([1], {"act": []}, {"move": [True, 0]}, {"aim": [1e7, 0]}, {"action": "attack"},
               {"act": "push"}, {"move": [1]}, {"move": "bad"})
    for hero in range(5):
        for kit in range(4):
            g = fresh(hero, kit, layout=room())
            p, q = g.people
            q["pos"] = (3.5, 4.5)
            for i in (p, q):
                i["energy"] = HEROES[hero].threshold
                i["gadget_ready"] = 0
                i["hp"] *= 0.55
                i["ammo"] = 2
            d.start(g)
            for t in range(g.max_steps):
                if g.finished():
                    break
                a = at({0: "gadget", 10: "attack", 27: "super"}.get(t, "attack" if 50 <= t < 75 else "none"), q["pos"])
                b = at("attack", p["pos"]) if t >= 50 else IDLE
                if 35 <= t < 35 + len(illegal):
                    b = illegal[t - 35]
                elif t == 45:
                    b = {"act": "attack"}
                elif t == 46:
                    b = {}
                d.step(g, [a, b], f"focus h={hero} kit={kit}")
            assert g.finished()

    for name, base in sorted(layouts.items()):
        layout = dict(rows=base["rows"], spawns=spawn_points(base["spawns"], 1), boxes=[])
        g = fresh(0, 0, name, layout)
        d.start(g)
        while not g.finished():
            d.step(g, [IDLE, IDLE], f"{name} storm")

    for case in ("double KO", "quiet healing", "long strike", "sniper seven", "blocked jump", "crate drop", "timeout"):
        hero = {"long strike": 3, "sniper seven": 4, "blocked jump": 4}.get(case, 0)
        g = fresh(hero, 0, layout=room(wall=case == "blocked jump", boxes=[(4.5, 4.5)] if case == "crate drop" else []))
        p, q = g.people
        q["pos"] = (3.5, 4.5)
        if case == "double KO":
            p["hp"] = q["hp"] = 10
        if case == "quiet healing":
            p["hp"] = 1000
        if case == "sniper seven":
            q["pos"] = (9.95, 4.5)
        if case == "blocked jump":
            p["energy"] = HEROES[hero].threshold
        if case == "crate drop":
            q["pos"] = (8.5, 4.5)
        if case == "timeout":
            p["pos"] = (6.0, 4.5)
            q["pos"] = (7.0, 4.5)
        d.start(g)
        steps = g.max_steps if case == "timeout" else 120
        for t in range(steps):
            if g.finished():
                break
            a, b = IDLE, IDLE
            if case == "double KO" and t == 0:
                a, b = at("attack", q["pos"]), at("attack", p["pos"])
            elif case == "long strike" and t == 24 or case == "sniper seven" and t == 0:
                a = at("attack", q["pos"])
            elif case == "blocked jump" and t == 0:
                a = at("super", (4.5, 4.5))
            elif case == "crate drop":
                a = at("attack", q["pos"]) if t < 38 else at("none", (0, 0), (1, 0)) if t < 51 else IDLE
            d.step(g, [a, b], case)
        if case in ("double KO", "timeout"):
            assert g.finished() and g.scores() == [50, 50]


def privacy(d):
    g = fresh(2, 0, layout=room(grass=True, wall=True))
    g.people[0]["energy"] = HEROES[2].threshold
    g.people[1]["reveal"] = 10
    d.start(g)
    for t in range(54):
        seen = d.observe(g, 0)
        assert seen["tick"] == (None if t < 4 else t - 4)
        assert bool(seen["broken"]) == (t >= 25)
        assert bool(seen["enemies"]) == (35 <= t <= 52)
        if t < 25:
            assert seen["enemies"] == []
        a = at("super", (4.5, 4.5)) if t == 0 else IDLE
        b = at("attack", (4.5, 4.5)) if t == 30 else IDLE
        d.step(g, [a, b], "wall/grass/reveal")

    a = fresh(4, 1, layout=room(grass=True, wall=True))
    b = a.clone()
    b.people[1]["pos"] = (8.8, 4.5)
    b.projectiles.append(dict(pos=(8.5, 4.5), direction=(1.0, 0), radius=.1, speed=1, remaining=2,
                              traveled=0, kind="attack", pierce=False, breaks=False, id=123,
                              source=1, damage=600, cast=1, touched=[], push=0, power=1))
    for game in (a, b):
        for h in game.history:
            h.clear()
        game.capture()
        for _ in range(6):
            game.step({0: IDLE, 1: IDLE})
    assert a.observe(0) == b.observe(0)
    d.observe(a, 0)
    d.observe(b, 0)

    g = fresh(4, 1, layout=room())
    g.people[0]["energy"] = HEROES[4].threshold
    d.start(g)
    landing_seen = shot_seen = False
    for t in range(25):
        seen = d.observe(g, 1)
        landing_seen |= any(b["id"] == "landing" for b in seen["warnings"])
        shot_seen |= bool(seen["shots"])
        d.step(g, [at("super", (6.5, 4.5)) if t == 0 else IDLE,
                   at("attack", (2.5, 4.5)) if t == 9 else IDLE], "wire threats")
    assert landing_seen and shot_seen


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("driver", type=Path)
    cli.add_argument("--organizer-maps", type=Path)
    cli.add_argument("--seed", type=int, default=240625)
    cli.add_argument("--focused-only", action="store_true")
    args = cli.parse_args()
    if OUTPUT.read_text(encoding="ascii") != generate():
        cli.exit(1, "C++ SDK rule stamp is out of date\n")
    layouts = maps_for_test(args.organizer_maps)
    start = time.perf_counter()
    d = Driver(args.driver)
    try:
        privacy(d)
        focused(d, layouts)
        if not args.focused_only:
            matrix(d, layouts, args.seed)
    finally:
        d.process.stdin.close()
        d.process.stdout.close()
        d.process.wait(timeout=10)
    assert d.events == {"cast", "shot", "throw", "hit", "crate_hit", "storm", "death", "pickup"}, d.events
    assert d.rules_exercised == {"dash", "flight", "hop", "strike", "slow", "shield", "haste", "primed"}, d.rules_exercised
    assert d.draws and d.wins and d.broken and d.invalid
    print(f"PASS: {len(layouts)} maps, {d.matches} scenarios, {d.steps} steps, {d.observations} wire samples, "
          f"{d.invalid} illegal actions, {d.broken} walls, {d.wins} wins, {d.draws} draws, "
          f"{time.perf_counter() - start:.2f} s")


if __name__ == "__main__":
    main()
