import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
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
