from ai_arena.game import GameSpec
from engine import Game
from engine.maps import MAPS, MAP_FILES, ROOT

SPEC = GameSpec("brawl_solo", "solo-2.0", tuple(MAPS), (2, 5), 1800)
RULE_FILES = [
    "engine/__init__.py", "engine/game.py",
    "engine/combat.py",
    "engine/rules.py",
    "engine/geometry.py",
    "engine/maps.py",
    *(p.relative_to(ROOT).as_posix() for p in MAP_FILES),
]
create = Game
