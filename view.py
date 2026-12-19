"""Export a verified replay as an offline HTML player, with actual seat observations."""

import argparse
import json
from pathlib import Path
import arena
from ai_arena.data import read_document, guard_private_replay
from ai_arena.referee import verify_replay
from ai_arena.registry import load_game
from hero_catalog import HERO_CATALOG
from engine.rules import HEROES


def export(replay, path, controller_names=None, *, private=False):
    if controller_names is None:
        controller_names = {}
    if not isinstance(controller_names, dict) or any(
        not isinstance(name, str) or not name.strip() for name in controller_names.values()
    ):
        raise ValueError("expected an object mapping contestant IDs to nonempty controller names")
    registered = load_game("brawl_solo", ["adapter"])
    result = verify_replay(replay, registered)
    guard_private_replay(result["map"], path, private)
    n = len(result["players"])
    game = registered.create(result["map"], result["seed"], n, **({"setup": result["setup"]} if "setup" in result else {}))

    def scene(events=()):
        world = game.snapshot()
        world = {
            k: world[k]
            for k in ("tick", "ring", "broken", "people", "shots", "warnings", "cubes", "boxes")
        }
        active = () if game.finished() else game.active_seats()
        eyes = [game.observe(i) if i in active else None for i in range(n)]
        return [world, eyes, events]

    frames = [scene()]
    for frame in replay["frames"]:
        events = game.step(dict(frame["actions"]))
        frames.append(scene(events))
    contestants = [
        dict(contestant_id=p["id"], controller_name=controller_names.get(p["id"], p["id"]))
        for p in result["players"]
    ]
    heroes = {
        hero_id: dict(hero_name=hero["hero_name"], hero_class=hero["hero_class"], hp=HEROES[hero_id].hp)
        for hero_id, hero in HERO_CATALOG.items()
    }
    data = dict(rows=game.rows, contestants=contestants, heroes=heroes,
                scores=[p.get("competition_score", p["score"]) for p in result["players"]],
                forfeits=[p.get("forfeited", False) for p in result["players"]], frames=frames)
    # Keep entrant strings inside JSON even if they contain HTML delimiters.
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    template = Path(__file__).with_name("viewer.html").read_text(encoding="utf-8")
    with path.open("x", encoding="utf-8") as f:
        f.write(template.replace("/*REPLAY_DATA*/null", payload))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("replay", type=Path)
    p.add_argument("--private", action="store_true", help="render a private map outside the checkout")
    p.add_argument("output", type=Path)
    p.add_argument("--controllers", type=Path, help="JSON object mapping contestant IDs to display names")
    a = p.parse_args()
    names = json.loads(a.controllers.read_text(encoding="utf-8-sig")) if a.controllers else {}
    export(read_document(a.replay), a.output, names, private=a.private)
