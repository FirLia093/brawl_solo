"""Verify raw solo results and derive all public tables from the same match rows."""

from collections import Counter, defaultdict
from itertools import pairwise
from random import Random
from statistics import mean

from .solo import map_seeds

from .solo import audit_solo

KITS = ["G1S1", "G1S2", "G2S1", "G2S2"]
SAMPLES = 2000


def points(result):
    players = result["players"]
    excluded = [any(f["terminal"] for f in p["faults"]) for p in players]
    if all(excluded):
        values = [0, 0]
    elif any(excluded):
        values = [0 if f else 2 for f in excluded]
    else:
        values = [int(p["score"] / 50) for p in players]
        if [p["score"] for p in players] not in ([100, 0], [0, 100], [50, 50]):
            raise ValueError("invalid recorded Solo engine score")
    for p, f, score in zip(players, excluded, values):
        if ("forfeited" in p and p["forfeited"] != f) or (
                "competition_score" in p and p["competition_score"] != score * 50):
            raise ValueError("stored ruling differs from raw facts")
    return values


def interval(samples):
    ordered = sorted(samples)
    return [ordered[49], ordered[1949]]


def ranks(values):
    return {seat: 1 + sum(x > value for x in values.values()) for seat, value in values.items()}


def duration_stats(values):
    if not values:
        return {"samples": 0}
    ordered = sorted(values)
    return dict(samples=len(values), mean=mean(values), p95=ordered[(95 * len(ordered) + 99) // 100 - 1],
                max=ordered[-1])


def summarize(doc, results, judge, heroes):
    groups = audit_solo(doc)
    if set(heroes) != set("01234"):
        raise ValueError("raw data must identify all five heroes")
    roster, map_ids = doc["roster"], list(doc["maps"])
    matrix = defaultdict(Counter)
    cells = defaultdict(Counter)
    faults, outcomes = defaultdict(Counter), defaultdict(Counter)
    cpu_total, cpu_steps, cpu_init = defaultdict(list), defaultdict(list), defaultdict(list)
    excess, terminations = defaultdict(float), defaultdict(Counter)
    durations, duration_by_map, refs = [], defaultdict(list), {}
    legs = {}
    for row, result in zip(doc["rows"], results, strict=True):
        if (row["id"], row["map"], row["seed"], judge["engine"]) != (
                result["match_id"], result["map"], result["seed"], result["engine_sha256"]):
            raise ValueError("raw result differs from the committed schedule or judge")
        if [(p["id"], p["sha256"]) for p in result["players"]] != [(p, judge["players"][p]) for p in row["seats"]]:
            raise ValueError("raw entrant differs from the judge identity")
        if (result.get("ruling") == "entrant_forfeit") != any(judge["players"][p] is None for p in row["seats"]):
            raise ValueError("raw administrative ruling differs from entrant availability")
        leg = points(result)
        pair = tuple(sorted(row["seats"]))
        setup = row["setup"]
        if result.get("setup") != setup:
            raise ValueError("result loadout or spawn differs from schedule")
        hero, kit, slots = setup["hero"], setup["kit"], setup["spawn_indices"]
        map_id = row["map"]
        steps = result["steps"]
        if steps is not None:
            durations.append(steps / 20)
            duration_by_map[map_id].append(steps / 20)
            key = (hero, "draw" if leg == [1, 1] else "decisive")
            if refs.get(key, {}).get("map_id") not in judge["public_maps"]:
                refs[key] = dict(match_id=row["id"], hero_id=hero, map_id=map_id, kind=key[1], seconds=steps / 20)
        for i, (p, score) in enumerate(zip(result["players"], leg)):
            seat, opponent = row["seats"][i], row["seats"][1 - i]
            faults[seat].update(f["code"] for f in p["faults"])
            resource = p.get("resources", {})
            excess[seat] += resource.get("cpu_excess_ms", 0)
            if reason := resource.get("cpu_termination"):
                terminations[seat][reason] += 1
            if (cpu := resource.get("process_cpu_ms")) is not None:
                cpu_total[seat].append(cpu)
            if (cpu := resource.get("init_cpu_ms")) is not None:
                cpu_init[seat].append(cpu)
            if resource.get("cpu_samples") and resource.get("cpu_mean_ms") is not None:
                cpu_steps[seat].append((resource["cpu_samples"], resource["cpu_mean_ms"]))
            outcomes[seat, opponent]["games"] += 1
            outcomes[seat, opponent]["wins" if score == 2 else "draws" if score == 1 else
                                     "losses" if leg[1 - i] == 2 else "double_forfeits"] += 1
            for dimension, item in (("spawn", slots[i]), ("total", None)):
                matrix[seat, dimension, item].update(games=1, points=score)
        legs[row["id"]] = dict(zip(row["seats"], leg))

    for (pair, map_id, var, hero, kit), (first, second) in groups.items():
        for seat in pair:
            value = legs[first][seat] + legs[second][seat]
            cells[seat, map_id, var][hero] += value
            for dimension, item in (("hero", hero), ("map", map_id), ("loadout", kit)):
                matrix[seat, dimension, item].update(games=2, points=value)
    n_initial = doc["variants"]
    seeds = map_seeds(map_ids, n_initial, doc["key"])
    games_per = (len(roster) - 1) * 5 * 4 * n_initial * 2
    map_totals = {seat: {m: sum(sum(cells[seat, m, v].values()) for v in seeds[m])
                         for m in map_ids} for seat in roster}
    totals = {p: matrix[p, "total", None]["points"] for p in roster}
    ranking = ranks(totals)
    ordered = sorted(roster, key=lambda p: (ranking[p], p))
    rng = Random(2401)
    draws = defaultdict(list)
    hero_draws = defaultdict(list)
    divisor = games_per * len(map_ids)
    for _ in range(SAMPLES):
        selection = [(m, rng.choice(seeds[m])) for m in map_ids for _ in range(n_initial)]
        for p in roster:
            h_samples = [sum(cells[p, m, v][h] for m, v in selection) for h in range(5)]
            draws[p].append(sum(h_samples) / divisor)
            for h in range(5):
                hero_draws[p, h].append(h_samples[h] * 5 / divisor)

    def make_row(seat, dimension, item):
        counts = matrix[seat, dimension, item]
        return {"entrant_id": seat, "controller": roster[seat], **counts,
                "points_per_game": counts["points"] / counts["games"]}

    hero_cards = []
    for h in range(5):
        placings = ranks({p: matrix[p, "hero", h]["points"] for p in roster})
        for p in sorted(roster, key=lambda p: (placings[p], p)):
            hero_cards.append(make_row(p, "hero", h) | dict(hero_id=h, hero=heroes[str(h)],
                              rank=placings[p], bootstrap95=interval(hero_draws[p, h])))
    leave_out = []
    if len(map_ids) > 1:
        for excluded in map_ids:
            values = {p: totals[p] - map_totals[p][excluded] for p in roster}
            places = ranks(values)
            leave_out.extend(dict(omitted_map=excluded, entrant_id=p, controller=roster[p],
                                  rank=places[p], rank_change=places[p] - ranking[p],
                                  points_per_game=values[p] / (divisor - games_per))
                             for p in sorted(roster, key=lambda p: (places[p], p)))
    return dict(
        scoring="solo-paired-2-1-0-v1", matches=len(doc["rows"]), paired_blocks=len(groups),
        bootstrap=dict(samples=SAMPLES, seed=2401, strata="map", cluster="initial state with all paired legs",
                       initial_states_per_map=n_initial),
        standings=[make_row(p, "total", None) | dict(rank=ranking[p], bootstrap95=interval(draws[p])) for p in ordered],
        heroes=hero_cards,
        maps=[make_row(p, "map", m) | dict(map_id=m) for p in ordered for m in map_ids],
        loadouts=[make_row(p, "loadout", k) | dict(loadout=label) for p in ordered for k, label in enumerate(KITS)],
        spawns=[make_row(p, "spawn", slot) | dict(spawn=slot) for p in ordered for slot in range(2)],
        head_to_head=[dict(entrant_id=a, controller=roster[a], opponent_id=b, opponent=roster[b],
                           wins=c["wins"], draws=c["draws"], losses=c["losses"], double_forfeits=c["double_forfeits"],
                           games=c["games"], win_rate=c["wins"] / c["games"],
                           points_rate=(2 * c["wins"] + c["draws"]) / (2 * c["games"]))
                      for (a, b), c in sorted(outcomes.items())],
        adjacent_gaps=[dict(entrants=[a, b], points_per_game_gap=(totals[a] - totals[b]) / divisor,
                            bootstrap95=interval([x - y for x, y in zip(draws[a], draws[b])]))
                       for a, b in pairwise(ordered)],
        leave_one_map_out=leave_out, durations=dict(overall=duration_stats(durations),
                    by_map={m: duration_stats(duration_by_map[m]) for m in map_ids}),
        faults={p: dict(faults[p]) for p in ordered},
        cpu={p: dict(excess_ms=excess[p], cpu_terminations=dict(terminations[p]), process_ms=duration_stats(cpu_total[p]), init_ms=duration_stats(cpu_init[p]),
                     step_samples=sum(n for n, _ in cpu_steps[p]),
                     step_weighted_mean_ms=(sum(n * v for n, v in cpu_steps[p]) / sum(n for n, _ in cpu_steps[p])
                                            if cpu_steps[p] else None)) for p in ordered},
        replay_index=[r | {"availability": "public_map" if r["map_id"] in judge["public_maps"] else "organizer_only"}
                      for _, r in sorted(refs.items())],
    )
