import json
from pathlib import Path
import hashlib
import math
from engine.geometry import BODY, wall_hit
from engine.rules import HEROES

ROOT = Path(__file__).resolve().parents[1]
MAP_FILES = sorted((ROOT / "maps").glob("*.json"))
DUEL_OFFSETS = ((0, 0), (0, 1), (0, -1), (1, 0), (-1, 1), (1, -1))


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key in map JSON")
    return result


def load_map_file(path):
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or not data:
        raise ValueError(f"expected a nonempty map object in {path.name}")
    return data


MAPS = {}
for path in MAP_FILES:
    layouts = load_map_file(path)
    if MAPS.keys() & layouts.keys():
        raise ValueError(f"duplicate map ID in {path.name}")
    MAPS.update(layouts)


def spawn_points(base, variant):
    if len(base) == 2:
        dx, dy = DUEL_OFFSETS[variant]
        offsets = [(dx, dy), (-dx, -dy)]
    else:
        offsets = [
            [(0, 0)] * 5,
            [(1, 0), (0, -1), (-1, 0), (-1, 0), (0, 1)],
            [(-1, 0), (0, 1), (1, 0), (1, 0), (0, -1)],
        ][variant]
    return [(x + 0.5 + dx, y + 0.5 + dy) for (x, y), (dx, dy) in zip(base, offsets)]


def terrain(name, variant):
    data = MAPS[name]
    rows = data["rows"]
    walls, grass = {}, set()
    for y, row in enumerate(rows):
        for x, tile in enumerate(row):
            if tile in "#+":
                walls[x, y] = tile
            elif tile == "~":
                grass.add((x, y))
    spawns = spawn_points(data["spawns"], variant)
    boxes = [(x + 0.5, y + 0.5) for x, y in data["boxes"]]
    return rows, walls, grass, spawns, boxes


def seeded_spawns(rows, walls, base, seed):
    """spawn-v2: SHA-256 of uint64 BE seed and uint8 attempt, integer millitiles."""
    if type(seed) is not int or not 0 <= seed < 2**64 or len(base) != 2:
        raise ValueError("expected two physical spawns and a uint64 seed")
    centers = spawn_points(base, 0)
    width, height = len(rows[0]), len(rows)

    def legal(points):
        for x, y in points:
            if not (BODY <= x <= width - BODY and BODY <= y <= height - BODY
                    and rows[int(y)][int(x)] == "."
                    and wall_hit(walls, (x, y), (x, y), BODY)[0] is None):
                return False
        a, b = points
        return math.dist(a, b) > HEROES[4].reach + BODY + .10 or wall_hit(walls, a, b, .10)[0] is not None

    if not legal(centers):
        raise ValueError("illegal base Solo spawns")
    if seed:
        for attempt in range(32):
            data = hashlib.sha256(seed.to_bytes(8, "big") + bytes([attempt])).digest()
            dx, dy = (int.from_bytes(data[i:i+4], "big") % 2001 - 1000 for i in (0, 4))
            points = [(round(x + sign * dx / 1000, 3), round(y + sign * dy / 1000, 3))
                      for (x, y), sign in zip(centers, (1, -1))]
            if legal(points):
                return points, attempt + 1
    return centers, 0
