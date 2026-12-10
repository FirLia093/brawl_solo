"""Measure public engineering opponents on nested, complete mirrored Solo schedules."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path

from engine import Game
from event_admin.solo import audit_solo, draw_solo, map_seeds
from practice import decide

MAPS = ("solo_m01", "solo_m02", "solo_m03")
NAMES = ("novice", "navigator", "tracker")


def trial(task):
    map_id, seed, hero, kit, a, b, first_side = task
    games = []
    for leg in (0, 1):
        entrants = (b, a) if leg else (a, b)
        game = Game(map_id, seed, 2, setup=dict(hero=hero, kit=kit, spawn_indices=[first_side, 1-first_side]))
        info = [game.game_info(i) for i in (0, 1)]
        while not game.finished():
            game.step({i: game.validate_action(i, decide(info[i], game.observe(i), level))
                       for i, level in enumerate(entrants)})
        points = [int(s / 50) for s in game.scores()]
        games.append(points[::-1] if leg else points)
    return map_id, seed, hero, kit, a, b, games


def summarize(rows, pool, seeds, size):
    totals = Counter()
    games = 0
    for m, seed, h, k, a, b, pair in rows:
        if m not in pool or seed not in seeds[m][:size] or a == b:
            continue
        totals[a] += sum(leg[0] for leg in pair)
        totals[b] += sum(leg[1] for leg in pair)
        games += 2
    if games != len(pool)*size*5*4*2*3:
        raise ValueError("incomplete mirrored engineering grid")
    return dict(games=games, standings=[dict(name=NAMES[i], points=totals[i],
                rank=1+sum(v > totals[i] for v in totals.values())) for i in sorted(totals, key=lambda i:(-totals[i],i))])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--workers", type=int, default=1)
    args = cli.parse_args()
    key = "public-engineering-sensitivity-v1"
    roster = list(range(len(NAMES)))
    seeds = map_seeds(MAPS, 6, key)
    schedule = draw_solo(roster, MAPS, 6, key)
    audit_solo(dict(rows=schedule, key=key, maps=MAPS, roster=roster, variants=6, version=5, rehearsal=True))
    tasks = []
    for row in schedule[::2]:
        m, seed, setup = row["map"], row["seed"], row["setup"]
        prefix = m, seed, setup["hero"], setup["kit"]
        side = setup["spawn_indices"][0]
        a, b = row["seats"]
        tasks.append((*prefix, a, b, side))
        if seed == seeds[m][0] and (a, b) == (0, 1):
            tasks.extend((*prefix, i, i, side) for i in roster)
    with ProcessPoolExecutor(args.workers) as pool:
        rows = list(pool.map(trial, tasks, chunksize=4))
    mirrors = [pair for *_,a,b,pair in rows if a == b]
    result = dict(schedule_version=5, maps=MAPS, seeds=seeds, programs=NAMES, physical_games=2*len(rows),
                  self_play_pairs=len(mirrors),
                  self_play_pairs_with_different_physical_scores=sum(x != y[::-1] for x,y in mirrors),
                  comparisons=[dict(seeds=n, all_three=summarize(rows,MAPS,seeds,n),
                               leave_one_out={m:summarize(rows,set(MAPS)-{m},seeds,n) for m in MAPS})
                               for n in (2,4,6)])
    with args.output.open("x",encoding="utf8",newline="\n") as stream:
        json.dump(result,stream,indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
