"""Summarize the private map_check output without publishing layouts or action traces."""
import argparse
import gzip
import json
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path
from statistics import mean, median


def summarize(games):
    hits = [min(t for t in g["first_hit"] if t is not None) / 20 for g in games
            if any(t is not None for t in g["first_hit"])]
    storm = sum(sum(g["storm_damage"]) for g in games)
    damage = sum(sum(g["hit_damage"]) for g in games)
    sides = [mean(g["scores"][0] for g in games if g["navigator_side"] == s) for s in (0, 1)]
    draws = [g for g in games if g["scores"] == [50, 50]]
    double_ko = sum(g["deaths"][0] is not None and g["deaths"][0] == g["deaths"][1] for g in draws)
    at_limit = sum(g["deaths"] == [None, None] and g["ticks"] == 1100 for g in draws)
    if double_ko + at_limit != len(draws):
        raise ValueError("draw disagrees with terminal death records")
    return dict(games=len(games), draws=len(draws), double_ko=double_ko, both_alive_at_limit=at_limit,
                duration_seconds=mean(g["ticks"] / 20 for g in games), no_hits=len(games)-len(hits),
                first_hit_median_s=median(hits) if hits else None, first_hit_samples=len(hits),
                storm_damage_fraction=storm/(damage+storm) if damage+storm else None,
                navigator_score_by_spawn=sides, orbit_candidates=sum(g["orbit_candidate"] for g in games))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    a = cli.parse_args()
    data = json.loads(gzip.decompress(a.source.read_bytes()))
    games = data["games"]
    ids = [f"solo_m{i:02}" for i in range(1,7)]
    counts = Counter((g["map"],g["hero"],g["kit"],g["variant"],g["navigator_side"]) for g in games)
    if counts != Counter(product(ids,range(5),range(4),range(6),range(2))):
        raise ValueError("expected exactly one result per full-pool combination")
    report = dict(source_sha256=sha256(a.source.read_bytes()).hexdigest(), seats=data["seats"], total=summarize(games),
                  maps={m:summarize([g for g in games if g["map"]==m]) for m in ids},
                  by_hero_and_kit=[dict(hero=h, kit=k, **summarize([g for g in games if (g["hero"],g["kit"])==(h,k)]))
                                   for h,k in product(range(5),range(4))])
    # Each prefix has the same paired scenarios on all three counted maps.
    counted_maps = ids[3:]
    def standings(pool, n):
        rows = [g for g in games if g["map"] in pool and g["seed"] < n]
        if len(rows) != len(pool)*n*5*4*2:
            raise ValueError("incomplete paired seed prefix")
        totals = [int(sum(g["scores"][i] for g in rows) / 50) for i in range(2)]
        ranks = [1 + sum(t > score for t in totals) for score in totals]
        return dict(games=len(rows), points=totals, ranks=ranks, gap_per_game=abs(totals[0]-totals[1])/len(rows))
    report["paired_sensitivity"] = [
        dict(seeds=n, all_three=standings(counted_maps, n),
             leave_one_map_out={m:standings([x for x in counted_maps if x != m], n) for m in counted_maps})
        for n in (2, 4, 6)]
    a.output.write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf8"))
