"""Scoring a complete, balanced schedule; map-level paired bootstrap."""

from collections import Counter, defaultdict
from random import Random
from statistics import mean
from engine.maps import MAPS
from engine.rules import HEROES, decode_setup
from legacy.diagnostics import indicators


def summarize(rows, results, profile):
    buckets = defaultdict(list)
    duel_records = defaultdict(Counter)
    faults = Counter()
    detail = defaultdict(Counter)
    starts = defaultdict(Counter)
    for row, result in zip(rows, results, strict=True):
        players = result["players"]
        n = len(players)
        variant, kit, heroes, slots = decode_setup(n, row["seed"])
        for i, p in enumerate(players):
            score = p.get("competition_score", p["score"])
            buckets[p["id"], n, heroes[i], row["map"]].append(score)
            faults[p["id"]] += len(p["faults"])
            group = detail[p["id"], n, heroes[i], row["map"], kit]
            group.update(p.get("metrics", {}))
            group["games"] += 1
            group["score_sum"] += score
            if n == 5 and not p.get("forfeited", False):
                eligible = [q["score"] for q in players if not q.get("forfeited", False)]
                better = sum(other > p["score"] for other in eligible)
                tied = eligible.count(p["score"])
                group["firsts"] += max(0, min(1 - better, tied)) / tied
                group["top_two"] += max(0, min(2 - better, tied)) / tied
            start = starts[p["id"], n, heroes[i], slots[i]]
            start["games"] += 1
            start["score_sum"] += score
            if n == 2:
                duel_records[p["id"], players[1 - i]["id"]][str(score)] += 1
    members = sorted({k[0] for k in buckets})
    values = {k: mean(v) for k, v in buckets.items()}
    modes = (2,) if profile == "solo" else (2, 5)
    maps = {n: sorted({k[3] for k in buckets if k[1] == n}) for n in modes}
    mode_by_map = {m: n for n in modes for m in maps[n]}

    def aggregate(name, n, hero):
        return mean(values[name, n, hero, m] for m in maps[n])

    total = {}
    vectors = {}
    for name in members:
        cards = []
        for h in range(5):
            scores = {"duel": aggregate(name, 2, h)}
            if 5 in modes:
                scores["survival"] = aggregate(name, 5, h)
            cards.append(dict(hero=HEROES[h].name, **scores, total=mean(scores.values()),
                              games={str(n): sum(len(buckets[name, n, h, m]) for m in maps[n]) for n in modes}))
        totals = {key: mean(card[key] for card in cards) for key in ("duel", "survival", "total") if key in cards[0]}
        total[name] = dict(name=name, **totals, heroes=cards, faults=faults[name])
        vectors[name] = {
            m: mean(values[name, n, h, m] for h in range(5)) for n in modes for m in maps[n]
        }
    ranking = sorted(total.values(), key=lambda p: -p["total"])
    for entry in ranking:
        entry["rank"] = 1 + sum(other["total"] > entry["total"] + 1e-10 for other in ranking)
    gaps = []
    omit_map = []
    if profile != "demo":
        rng = Random(2401)
        strata = [maps[2]] if profile == "solo" else [
            [m for m in maps[n] if MAPS[m]["category"] == cat]
            for n in (2, 5)
            for cat in ("open", "walls", "grass")
        ]
        samples = {n: [] for n in members}
        hero_samples = defaultdict(list)
        for _ in range(2000):
            selected = [rng.choice(group) for group in strata for _ in group]
            for n in members:
                samples[n].append(mean(vectors[n][m] for m in selected))
                for h in range(5):
                    hero_samples[n, h].append(
                        sum(values[n, mode_by_map[m], h, m] for m in selected)
                        / len(selected)
                    )

        def interval(vals):
            vals = sorted(vals)
            return [vals[49], vals[1949]]

        for n in members:
            total[n]["map_bootstrap95"] = interval(samples[n])
            for h, card in enumerate(total[n]["heroes"]):
                card["map_bootstrap95"] = interval(hero_samples[n, h])
                card["independent_maps"] = len(mode_by_map)
        for a, b in zip(ranking, ranking[1:]):
            gaps.append(
                dict(
                    pair=[a["name"], b["name"]],
                    difference=a["total"] - b["total"],
                    map_bootstrap95=interval(
                        [x - y for x, y in zip(samples[a["name"]], samples[b["name"]])]
                    ),
                )
            )
        for group in strata:
            for omitted in group:
                # Each category keeps its original weight after dropping one base map.
                estimates = {
                    n: mean(mean(vectors[n][m] for m in s if m != omitted) for s in strata)
                    for n in members
                }
                omit_map.append(dict(omitted=omitted, totals=estimates))
    return dict(
        profile=profile,
        games=len(rows),
        standings=ranking,
        adjacent=gaps,
        leave_one_map_out=omit_map,
        by_spawn=[dict(player=p, seats=n, hero=HEROES[h].name, spawn=s, **v)
                  for (p,n,h,s),v in sorted(starts.items())],
        performance=[
            dict(player=k[0], seats=k[1], hero=HEROES[k[2]].name, map=k[3], kit=k[4],
                 counters=v, indicators=indicators(v, k[1], k[2], k[4]))
            for k, v in sorted(detail.items())
        ],
        duel_head_to_head=[dict(player=a, opponent=b, counts=v) for (a, b), v in duel_records.items()],
    )
