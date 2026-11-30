from ai_arena.game import GameSpec
from engine import Game
from maps import MAPS, MAP_FILES, ROOT

SPEC = GameSpec("brawl_solo", "solo-1.0", tuple(MAPS), (2, 5), 1800)
RULE_FILES = [
    "engine.py",
    "combat.py",
    "rules.py",
    "geometry.py",
    "maps.py",
    *(p.relative_to(ROOT).as_posix() for p in MAP_FILES),
]
create = Game
