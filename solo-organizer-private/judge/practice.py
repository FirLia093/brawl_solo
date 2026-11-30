"""Self-contained wire-protocol sparring bot. LEVEL is set in exported variants."""

import json
import math
import sys
from collections import deque


def direction(a, b):
    return [b[0] - a[0], b[1] - a[1]]


def decide(info, o, level):
    p = o["me"]
    pos = p["pos"]
    seen = o["seen"]
    rows = info["rows"]
    center = [len(rows[0]) / 2, len(rows) / 2]

    def distance(obj):
        return math.dist(pos, obj["pos"])

    enemies = sorted(seen["enemies"], key=distance)
    boxes = sorted(seen["boxes"], key=distance)
    cubes = sorted(seen["cubes"], key=distance)
    target = (enemies or boxes or [None])[0]
    goal = center
    aim = center
    act = "none"
    h = p["hero"]
    reach = [8, 5.8, 7, 2.45, 10][h]
    if target:
        aim = list(target["pos"])
        if level >= 2 and enemies:
            lead = 0.2 + (0.6 if h == 2 else distance(target) / 15)
            aim = [x + v * lead for x, v in zip(aim, target["vel"])]
        goal = target["pos"]
        if distance(target) < reach + 0.4:
            act = "attack"
            if level >= 2 and enemies and h not in (1, 3):
                diff = direction(pos, target["pos"])
                size = math.hypot(*diff) or 1
                turn = 1 if (o["tick"] // 17 + p["id"]) % 2 else -1
                goal = [pos[0] - diff[1] / size * turn, pos[1] + diff[0] / size * turn]
        if level >= 1 and p["energy"] >= [4050, 3960, 3500, 3150, 3750][h] and enemies:
            act = "super"
            if h == 4:
                aim = [2 * x - y for x, y in zip(pos, target["pos"])]
        elif (
            level >= 1
            and p["gadget_ready"] <= o["tick"]
            and (p["ammo"] < 2 or (enemies and distance(target) < 4))
        ):
            act = "gadget"
    if cubes and p["cubes"] < 3 and distance(cubes[0]) < 4:
        goal = cubes[0]["pos"]
    if math.dist(center, pos) > o["ring"] - 0.75:
        goal = center
    moved = direction(pos, goal)
    if level >= 1:
        broken = set(map(tuple, seen["broken"]))

        def free(c):
            x, y = c
            return (
                0 <= y < len(rows) and 0 <= x < len(rows[0]) and (rows[y][x] not in "#+" or c in broken)
            )

        start = tuple(map(math.floor, pos))
        end = tuple(map(math.floor, goal))
        if free(end) and start != end:
            todo = deque([start])
            path = {start: start}
            while todo and end not in path:
                x, y = todo.popleft()
                for c in ((x + 1, y), (x, y + 1), (x - 1, y), (x, y - 1)):
                    if c not in path and free(c):
                        path[c] = (x, y)
                        todo.append(c)
            if end in path:
                while path[end] != start:
                    end = path[end]
                moved = direction(pos, [end[0] + 0.5, end[1] + 0.5])
    if level == 0 and o["tick"] % 12:
        act = "none"
    return dict(move=moved, aim=aim, act=act)


def serve(level=1):
    for line in sys.stdin:
        fields = line.split(" ", 3)
        if fields[0] == "INIT":
            info = json.loads(fields[3])["data"]
            print("READY", flush=True)
        elif fields[0] == "TURN":
            _, tick, body = line.split(" ", 2)
            print("ACTION", tick, json.dumps(decide(info, json.loads(body), level)), flush=True)


if __name__ == "__main__":
    serve()
