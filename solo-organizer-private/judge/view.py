"""Export a verified replay as an offline HTML player, with actual seat observations."""

import argparse
import json
from pathlib import Path
import arena
from ai_arena.data import read_document
from ai_arena.referee import verify_replay
from ai_arena.registry import load_game


def export(replay, path):
    registered = load_game("brawl_solo", ["adapter"])
    result = verify_replay(replay, registered)
    n = len(result["players"])
    game = registered.create(result["map"], result["seed"], n)

    def scene():
        world = game.snapshot()
        world = {
            k: world[k]
            for k in ("tick", "ring", "broken", "people", "shots", "warnings", "cubes", "boxes")
        }
        active = () if game.finished() else game.active_seats()
        eyes = [game.observe(i) if i in active else None for i in range(n)]
        return [world, eyes]

    frames = [scene()]
    for frame in replay["frames"]:
        game.step(dict(frame["actions"]))
        frames.append(scene())
    data = dict(rows=game.rows, names=[p["id"] for p in result["players"]],
                scores=[p["score"] for p in result["players"]], frames=frames)
    # Keep entrant strings inside JSON even if they contain HTML delimiters.
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    template = Path(__file__).with_name("viewer.html").read_text(encoding="utf-8")
    with path.open("x", encoding="utf-8") as f:
        f.write(template.replace("/*REPLAY_DATA*/null", payload))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("replay", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    export(read_document(a.replay), a.output)
