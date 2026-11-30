import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAP_FILES = sorted((ROOT / "maps").glob("*.json"))
MAPS = {}
for path in MAP_FILES:
    MAPS.update(json.loads(path.read_text(encoding="utf-8")))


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
    base = data["spawns"]
    if len(base) == 2:
        dx, dy = [(0, 0), (0, 1), (0, -1), (1, 0), (-1, 1), (1, -1)][variant]
        offsets = [(dx, dy), (-dx, -dy)]
    else:
        offsets = [
            [(0, 0)] * 5,
            [(1, 0), (0, -1), (-1, 0), (-1, 0), (0, 1)],
            [(-1, 0), (0, 1), (1, 0), (1, 0), (0, -1)],
        ][variant]
    spawns = [(x + 0.5 + dx, y + 0.5 + dy) for (x, y), (dx, dy) in zip(base, offsets)]
    boxes = [(x + 0.5, y + 0.5) for x, y in data["boxes"]]
    return rows, walls, grass, spawns, boxes
