"""Draw an annotated top-down PNG from the same terrain loaded by the referee."""

import argparse
import json
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from engine.maps import DUEL_OFFSETS, load_map_file, spawn_points

CELL, LEFT, TOP = 42, 69, 140
INK = "#18242b"
MUTED = "#475762"
HARD = "#59656f"
SOFT = "#a45d32"
GRASS = "#396c53"
MARK = "#f3d17e"
SPAWNS = ("#006b9c", "#b73559")


def point(x, y):
    return LEFT + x * CELL, TOP + (15 - y) * CELL


def render(rows, spawns, annotation, font):
    image = Image.new("RGB", (1280, 850), "#f8f7f2")
    draw = ImageDraw.Draw(image)
    sizes = {n: ImageFont.truetype(font, n) for n in (13, 14, 16, 18, 20, 23, 43)}

    def label(position, value, size=18, fill=INK, anchor=None):
        draw.text(position, value, font=sizes[size], fill=fill, anchor=anchor)

    def dot(x, y, radius, fill, outline=None, width=1):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill, outline, width)

    def tile(kind, left, top, cell, parity=0):
        floor = annotation["floor"][parity]
        draw.rectangle((left, top, left + cell, top + cell), fill=floor, outline="#ffffff")
        if kind in "#+":
            color = HARD if kind == "#" else SOFT
            draw.rounded_rectangle((left + 1, top + 1, left + cell - 1, top + cell - 1), 3, fill=color)
            draw.line((left + 5, top + cell - 5, left + cell - 5, top + cell - 5), fill="#2f353b", width=2)
            if kind == "+":
                draw.line((left + 6, top + 5, left + cell - 6, top + cell - 6), fill="#edc198", width=2)
                draw.line((left + cell - 6, top + 5, left + 6, top + cell - 6), fill="#edc198", width=2)
        elif kind == "~":
            draw.rectangle((left + 1, top + 1, left + cell - 1, top + cell - 1), fill=GRASS)
            for dx, dy in ((.28, .38), (.62, .66), (.79, .28)):
                px, py = left + cell * dx, top + cell * dy
                draw.line((px - 2, py + 2, px, py - 3, px + 2, py + 2), fill="#a4c59a", width=1)

    label((LEFT, 31), f'{annotation["id"]}  {annotation["name"]}', 43)
    label((LEFT + 2, 92), f'{annotation["access"]}　·　{annotation["theme"]}　·　17 × 15 格', 18, MUTED)
    for y, row in enumerate(rows):
        for x, kind in enumerate(row):
            left, top = point(x, y + 1)
            tile(kind, left, top, CELL, (x + y) % 2)
    for x in range(0, 17, 2):
        label((point(x + .5, 0)[0], 790), str(x), 14, MUTED, "mm")
    for y in range(0, 15, 2):
        label((45, point(0, y + .5)[1]), str(y), 14, MUTED, "mm")
    label((LEFT, 816), "坐标原点在左下角，y 轴向上", 14, MUTED)
    cx, cy = point(8.5, 7.5)
    for angle in range(0, 360, 20):
        draw.arc((cx - CELL, cy - CELL, cx + CELL, cy + CELL), angle, angle + 10, fill="#35434a", width=2)

    for variant in range(1, len(DUEL_OFFSETS)):
        for i, p in enumerate(spawn_points(spawns, variant)):
            dot(*point(*p), 4, SPAWNS[i], "#ffffff")
    for i, p in enumerate(spawn_points(spawns, 0)):
        x, y = point(*p)
        dot(x, y, 14, SPAWNS[i], "#ffffff", 2)
        label((x, y), "AB"[i], 16, "#ffffff", "mm")

    sidebar = 834
    label((sidebar, 141), "地形与出生点", 23)
    for i, (kind, title) in enumerate(((".", "普通地面"), ("#", "硬墙 / 边界"), ("+", "可破坏墙"), ("~", "草丛"))):
        x, y = sidebar + (i % 2) * 182, 183 + (i // 2) * 43
        tile(kind, x, y, 27)
        label((x + 35, y + 3), title, 16)
    for i in range(2):
        dot(sidebar + 14 + 38 * i, 287, 12, SPAWNS[i])
        label((sidebar + 14 + 38 * i, 287), "AB"[i], 14, "#ffffff", "mm")
    label((sidebar + 79, 275), "基准出生位 · 小圆为初态变体", 16)
    draw.line((sidebar + 2, 327, sidebar + 23, 327), fill=INK, width=2)
    draw.line((sidebar + 31, 327, sidebar + 52, 327), fill=INK, width=2)
    label((sidebar + 79, 315), "第 45 秒终局安全圆", 16)
    draw.line((sidebar, 367, 1208, 367), fill="#c5cbc7")

    label((sidebar, 394), "主要战术区域", 23)
    for index, (x, y, title, lines) in enumerate(annotation["zones"], 1):
        px, py = point(x, y)
        dot(px, py, 12, MARK, INK)
        label((px, py), str(index), 16, INK, "mm")
        row = 446 + (index - 1) * 100
        dot(sidebar + 13, row + 14, 13, MARK)
        label((sidebar + 13, row + 14), str(index), 16, INK, "mm")
        label((sidebar + 38, row), title, 20)
        for i, line in enumerate(lines):
            label((sidebar + 38, row + 31 + i * 23), line, 16, MUTED)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("maps", type=Path)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", default=str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"))
    args = parser.parse_args()
    layouts = load_map_file(args.maps)
    annotations = json.loads(args.annotations.read_text(encoding="utf-8"))
    if layouts.keys() != annotations.keys():
        parser.error("annotation IDs must match the input maps")
    args.output.mkdir(parents=True, exist_ok=True)
    for name, layout in layouts.items():
        image = render(layout["rows"], layout["spawns"], annotations[name], args.font)
        image.save(args.output / f"{name}.png", optimize=True)


if __name__ == "__main__":
    main()
