"""Summarize the private map_check output without publishing layouts or action traces."""
import argparse
import gzip
import json
from collections import Counter
from itertools import product
from pathlib import Path
from statistics import mean, median


def summarize(games):
    hits = [min(t for t in g["first_hit"] if t is not None) / 20 for g in games
            if any(t is not None for t in g["first_hit"])]
    storm = sum(sum(g["storm_damage"]) for g in games)
    damage = sum(sum(g["hit_damage"]) for g in games)
    sides = [mean(g["scores"][0] for g in games if g["navigator_side"] == s) for s in (0, 1)]
    return dict(games=len(games), draws=sum(g["scores"][0] == 50 for g in games),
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
    report = dict(seats=data["seats"], total=summarize(games),
                  maps={m:summarize([g for g in games if g["map"]==m]) for m in ids},
                  by_hero_and_kit=[dict(hero=h, kit=k, **summarize([g for g in games if (g["hero"],g["kit"])==(h,k)]))
                                   for h,k in product(range(5),range(4))])
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
