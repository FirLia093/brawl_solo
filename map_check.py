"""Validate the phase-one Solo pool and run paired matches with the existing practice bots."""

import argparse
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import combinations, product
import json
from math import dist, hypot, isfinite
from pathlib import Path

import arena  # Locates the shared referee package in a development checkout.
from ai_arena.data import publish_replay
from engine import Game, IDLE
from engine.geometry import BODY, wall_hit
from engine.maps import DUEL_OFFSETS, MAPS, ROOT, load_map_file, spawn_points
from practice import decide
from engine.rules import HEROES, encode_setup

STEP = 0.05
SPARRING = ("navigator", "tracker")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def select_pool(organizer_maps):
    manifest = load_map_file(ROOT / "MAP_MANIFEST.json")
    entries = manifest["maps"]
    require(len(entries) == len({e["id"] for e in entries}) == 6, "expected six unique maps")
    require(all(e["weight"] == 1 for e in entries), "each map must have equal weight")
    require(sum(e["access"] == "public" for e in entries) == 3, "expected three public maps")
    require(sum(e["access"] == "organizer" for e in entries) == 3, "expected three organizer maps")
    layouts = {}
    for access, path in (("public", ROOT / manifest["public_file"]), ("organizer", organizer_maps)):
        if path is None:
            continue
        expected = {e["id"]: e["category"] for e in entries if e["access"] == access}
        loaded = load_map_file(path)
        require(loaded.keys() == expected.keys(), f"{path.name} has unexpected map IDs")
        for name, layout in loaded.items():
            require(isinstance(layout, dict) and layout.get("category") == expected[name],
                    f"{name} has an unexpected category")
        layouts.update(loaded)
    return manifest["size"], layouts


def install(layouts):
    for name, layout in layouts.items():
        require(name not in MAPS or MAPS[name] == layout, f"loaded map conflicts with {name}")
    MAPS.update(layouts)


def make_game(name, variant=0, hero=0, kit=0, side=0):
    return Game(name, encode_setup(2, variant, kit, [hero, hero], [side, 1 - side]), 2)


def walk_graph(game):
    centers = {(x + .5, y + .5) for y, row in enumerate(game.rows) for x in range(len(row))
               if game.standable((x + .5, y + .5))}
    graph = {p: [] for p in centers}
    for x, y in centers:
        p = (x, y)
        for q in ((x + 1, y), (x, y + 1)):
            if q in graph and wall_hit(game.walls, p, q, BODY)[0] is None:
                graph[p].append(q)
                graph[q].append(p)
    return graph


def routes(graph, start, allowed):
    parents = {start: None}
    queue = deque([start])
    while queue:
        p = queue.popleft()
        for q in graph[p]:
            if q in allowed and q not in parents:
                parents[q] = p
                queue.append(q)
    return parents


def ring_detour(graph, center, safe):
    """Conservatively charge a whole edge when either endpoint is outside."""
    queue = deque([center])
    cost = {center: 0}
    while queue:
        p = queue.popleft()
        for q in graph[p]:
            outside = p not in safe or q not in safe
            candidate = cost[p] + outside
            if candidate < cost.get(q, float("inf")):
                cost[q] = candidate
                if outside:
                    queue.append(q)
                else:
                    queue.appendleft(q)
    return max(cost[p] for p in safe)


def verify_breach(name, breakables, graph):
    if not breakables:
        return
    game = make_game(name, hero=2)
    target = min(((x + .5, y + .5) for x, y in breakables), key=lambda p: (dist(p, game.center), p))
    source = min(graph, key=lambda p: (dist(p, target), p))
    game.people[0].update(pos=source, energy=HEROES[2].threshold)
    game.step({0: IDLE | {"act": "super", "aim": list(target)}, 1: IDLE})
    while game.tick < 24 and not game.finished():
        game.step({seat: IDLE for seat in game.active_seats()})
    cell = tuple(map(int, target))
    require(cell in game.broken and cell not in game.walls and game.standable(target),
            f"{name} live wall destruction did not open terrain")


def static_check(name, layout, size):
    width, height = size
    rows = layout.get("rows")
    require(size == [17, 15] and isinstance(rows, list) and len(rows) == height and all(
        isinstance(row, str) and len(row) == width and set(row) <= set(".#+~") for row in rows
    ), f"{name} invalid dimensions or terrain characters")
    require(all(tile == "#" for tile in rows[0] + rows[-1]) and
            all(row[0] == row[-1] == "#" for row in rows), f"{name} has an open boundary")
    require(rows == [row[::-1] for row in rows[::-1]], f"{name} terrain is not rotationally symmetric")
    require(layout.get("boxes") == [], f"{name} cannot contain boxes")
    base = layout.get("spawns")
    require(isinstance(base, list) and len(base) == 2 and all(
        isinstance(p, list) and len(p) == 2 and all(type(v) is int for v in p) for p in base
    ), f"{name} requires two integer spawn cells")
    require(all(rows[y][x] == "." for y in range(6, 9) for x in range(7, 10)),
            f"{name} requires a clear 3x3 finish area")
    game = make_game(name)
    center = game.center
    breakables = {cell for cell, tile in game.walls.items() if tile == "+"}
    graph = walk_graph(game)
    verify_breach(name, breakables, graph)
    longest_ray = max((dist(a, b) for a, b in combinations(graph, 2)
                       if min(dist(a, center), dist(b, center)) <= 4 and 7 <= dist(a, b) <= 10
                       and wall_hit(game.walls, a, b, .10)[0] is None), default=0)
    require(longest_ray >= 8, f"{name} has no practical sniper ray into mid-map")
    tree = routes(graph, center, graph)
    longest = 0
    for variant in range(len(DUEL_OFFSETS)):
        variant_game = make_game(name, variant)
        first, second = variant_game.spawns
        require([first, second] == spawn_points(base, variant), f"{name} spawn decoding differs")
        require(tuple(a + b for a, b in zip(first, second)) == (width, height),
                f"{name} variant {variant} has asymmetric starts")
        require(all(p in graph and rows[int(p[1])][int(p[0])] == "." for p in (first, second)),
                f"{name} variant {variant} starts outside open floor")
        require(dist(first, second) > HEROES[4].reach + BODY + .10 or
                wall_hit(game.walls, first, second, .10)[0] is not None,
                f"{name} variant {variant} permits an immediate direct shot")
        distances = []
        for start in (first, second):
            p = start
            steps = 0
            while p != center:
                require(p in tree, f"{name} variant {variant} cannot reach center")
                p = tree[p]
                steps += 1
                if p != center:
                    require(start in routes(graph, center, graph.keys() - {p}),
                            f"{name} variant {variant} has only one route to center")
            distances.append(steps)
        require(distances[0] == distances[1], f"{name} variant {variant} unequal approach distance")
        longest = max(longest, distances[0])
    require(longest / min(hero.speed for hero in HEROES) < 20, f"{name} late spawn-to-center route")

    # Every possible offset stays in one of nine cells around each base.
    # Certify alternate routes for these cells on the original, intact map.
    for x, y in base:
        for dx, dy in product(range(-1, 2), repeat=2):
            cell = (x + dx + .5, y + dy + .5)
            if cell not in graph or rows[int(cell[1])][int(cell[0])] != ".":
                continue
            p = tree[cell]
            while p != center:
                require(cell in routes(graph, center, graph.keys() - {p}),
                        f"{name} seeded spawn cell lacks an alternate route")
                p = tree[p]
    starts, fallbacks = set(), 0
    for seed in range(1024):
        seeded = Game(name, seed, 2, setup=dict(hero=0, kit=0, spawn_indices=[0, 1]))
        for p in seeded.spawns:
            cell = tuple(int(v) + .5 for v in p)
            require(cell in tree and wall_hit(game.walls, p, cell, BODY)[0] is None,
                    f"{name} seeded spawn cannot reach center")
        starts.add(tuple(seeded.spawns))
        fallbacks += bool(seed and not seeded.spawn_attempt)

    max_ring_detour = 0
    # Check the intact map and its worst-case change in cover, with every weak wall removed.
    for destroyed in (False, True):
        if destroyed:
            for cell in breakables:
                del game.walls[cell]
            graph = walk_graph(game)
        require(routes(graph, center, graph).keys() == graph.keys(), f"{name} has isolated floor")
        # At every radius where protected centers change, bound any brief excursion needed.
        radii = {1.0, *(dist(p, center) for p in graph if dist(p, center) > 1)}
        for radius in sorted(radii):
            safe = {p for p in graph if dist(p, center) <= radius}
            detour = ring_detour(graph, center, safe)
            require(detour <= (0 if radius == 1 else 3),
                    f"{name} ring at radius {radius:.3f} needs {detour} exposed edges (destroyed={destroyed})")
            max_ring_detour = max(detour, max_ring_detour)
    return {"tested_seeds": 1024, "unique_starts": len(starts), "repeated": 1024-len(starts),
            "fallbacks": fallbacks, "spawn_variants": len(DUEL_OFFSETS), "max_center_steps": longest,
            "max_ring_detour_edges": max_ring_detour, "breakables": len(breakables),
            "brush_cells": len(game.grass),
            "sha256": sha256(json.dumps(layout, sort_keys=True, separators=(",", ":"),
                                        ensure_ascii=False).encode("utf-8")).hexdigest()}


def trial(task):
    name, variant, hero, kit, side = task
    game = Game(name, variant, 2, setup=dict(hero=hero, kit=kit, spawn_indices=[side, 1-side]))
    info = [game.game_info(i) for i in range(2)]
    first_seen, first_hit, first_lost = [None, None], [None, None], [None, None]
    hit_damage, storm_damage, attack_casts = [0., 0.], [0., 0.], [0, 0]
    storm_deaths = []
    first_sniper_ray, sniper_ray_samples = None, 0
    last_hit = dry = hidden = longest_hidden = occluded = longest_occluded = 0
    orbit_entries = {}
    orbit_detected = False
    while not game.finished():
        tick = game.tick
        if hero == 4 and tick % 4 == 0:
            a, b = [p["pos"] for p in game.people]
            if 7 <= dist(a, b) <= HEROES[4].reach and wall_hit(game.walls, a, b, .10)[0] is None:
                first_sniper_ray = tick if first_sniper_ray is None else first_sniper_ray
                sniper_ray_samples += 1
        observations = [game.observe(i) for i in range(2)]
        for i, observation in enumerate(observations):
            if observation["seen"]["enemies"] and first_seen[i] is None:
                first_seen[i] = tick
        hidden = hidden + 1 if not any(o["seen"]["enemies"] for o in observations) else 0
        longest_hidden = max(longest_hidden, hidden)
        actions = {i: game.validate_action(i, decide(info[i], observations[i], i + 1)) for i in range(2)}
        # Death clears motion. Preserve the exact airborne segment for the terminal
        # position check, including only deaths genuinely on the in-flight path.
        flights = {p["id"]: p["motion"].copy() for p in game.people if game.airborne(p)}
        events = game.step(actions)
        storm_this_step = set()
        for event in events:
            kind, seat = event["type"], event["seat"]
            if kind == "cast" and event["action"] == "attack":
                attack_casts[seat] += 1
            if kind == "hit" and event["damage"] > 0:
                hit_damage[seat] += event["damage"]
                first_hit[seat] = tick if first_hit[seat] is None else first_hit[seat]
                first_lost[event["target"]] = tick if first_lost[event["target"]] is None else first_lost[event["target"]]
                dry, last_hit = max(dry, tick - last_hit), tick
            if kind == "storm":
                storm_damage[seat] += event["damage"]
                storm_this_step.add(seat)
            if kind == "death" and seat in storm_this_step:
                storm_deaths.append(seat)
        for p in game.people:
            x, y = p["pos"]
            require(isfinite(x) and isfinite(y) and BODY <= x <= 17 - BODY and BODY <= y <= 15 - BODY,
                    f"{task} left the map")
            flight = flights.get(p["id"])
            died_in_flight = False
            if flight and p["death"] == tick and tick + 1 < flight["until"]:
                fraction = (tick + 1 - flight["begin"]) / (flight["until"] - flight["begin"])
                expected = tuple(a + fraction * (b-a) for a, b in zip(flight["start"], flight["end"]))
                died_in_flight = dist(p["pos"], expected) < 1e-8
            if not game.airborne(p) and not died_in_flight:
                require(wall_hit(game.walls, p["pos"], p["pos"], BODY - 1e-5)[0] is None,
                        f"{task} entered a wall")
        if tick % 4 == 0 and not game.finished():
            a, b = [p["pos"] for p in game.people]
            chasing = (dist(a, b) <= 6.5 and all(hypot(*p["vel"]) >= 1 for p in game.people) and
                       wall_hit(game.walls, a, b)[0] is not None and tick - last_hit > 20)
            if chasing:
                occluded += 4
                longest_occluded = max(longest_occluded, occluded)
                pair = (tuple(map(int, a)), tuple(map(int, b)))
                previous = orbit_entries.setdefault(pair, tick)
                if tick - previous >= 40 and occluded >= 120:
                    orbit_detected = True
            else:
                occluded = 0
                orbit_entries.clear()
    scores = game.scores()
    require(0 < game.tick <= game.max_steps and scores in ([100, 0], [0, 100], [50, 50]),
            f"{task} produced an invalid result")
    return dict(map=name, variant=variant, hero=hero, kit=kit, navigator_side=side,
                seed=variant, ticks=game.tick,
                scores=scores, deaths=[p["death"] for p in game.people],
                first_seen=first_seen, first_hit=first_hit, first_received_hit=first_lost,
                hit_damage=hit_damage, storm_damage=storm_damage, storm_deaths=storm_deaths,
                first_sniper_ray=first_sniper_ray, sniper_ray_samples=sniper_ray_samples,
                attack_casts=attack_casts, wall_cells_broken=len(game.broken),
                longest_no_hit=max(dry, game.tick - last_hit), longest_mutual_hidden=longest_hidden,
                longest_occluded_pursuit=longest_occluded, orbit_candidate=orbit_detected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--organizer-maps", type=Path, help="explicit organizer-only JSON file")
    parser.add_argument("--variants", type=int, nargs="+", default=[0])
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--output", type=Path, help="write detailed match results, with no map rows")
    args = parser.parse_args()
    if args.workers < 1 or len(set(args.variants)) != len(args.variants):
        parser.error("positive workers and distinct variants are required")
    if args.organizer_maps and args.output and args.output.resolve().is_relative_to(ROOT):
        parser.error("write full-pool match data outside the development repository")
    size, layouts = select_pool(args.organizer_maps)
    install(layouts)
    checks = {name: static_check(name, layout, size) for name, layout in layouts.items()}
    print(f"Static checks passed for {len(checks)} maps and {sum(c['spawn_variants'] for c in checks.values())} starts.",
          flush=True)
    if args.output:
        tasks = list(product(layouts, args.variants, range(len(HEROES)), range(4), range(2)))
        with ProcessPoolExecutor(args.workers, initializer=install, initargs=(layouts,)) as pool:
            games = list(pool.map(trial, tasks, chunksize=4))
        report = dict(step_seconds=STEP, seats=SPARRING, static=checks, games=games)
        publish_replay(args.output, report)
        print(f"{len(games)} legal games completed.")


if __name__ == "__main__":
    main()
