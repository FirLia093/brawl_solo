"""Hero casts and effects. Timers are absolute ticks; hit resolution lives in engine."""

import math
from engine.geometry import BODY, EPS, add, sub, scale, unit, length, toward, wall_hit
from engine.rules import HEROES


class Combat:
    def queue(self, due, p, kind, **values):
        self.pending.append(dict(due=due, source=p["id"], kind=kind, **values))

    def jump_target(self, p, aim, reach):
        start = p["pos"]
        end = toward(start, aim, reach)
        size = length(sub(end, start))
        # Search backwards, then refine the first legal interval near a wall face.
        previous = end
        for step in range(math.ceil(size * 128) + 1):
            point = toward(start, end, max(0, size - step / 128))
            if self.standable(point):
                if point != end:
                    for _ in range(20):
                        mid = scale(add(point, previous), 0.5)
                        if self.standable(mid):
                            point = mid
                        else:
                            previous = mid
                return point if length(sub(point, start)) > 1e-6 else None
            previous = point
        return None

    def motion(self, p, end, duration, kind, cast):
        p["motion"] = dict(
            start=p["pos"],
            end=end,
            begin=self.tick,
            until=self.tick + duration,
            kind=kind,
            cast=cast,
            touched=[],
        )

    def cast(self, p, action):
        kind = action["act"]
        t = self.tick
        if kind == "none" or t < p["unlock"] or p["motion"]:
            return
        h, g, s = p["hero"], p["gadget"], p["star"]
        hero = HEROES[h]
        aim = tuple(action["aim"])
        direction = unit(sub(aim, p["pos"]))
        if direction == (0.0, 0.0) and (
            kind in ("attack", "super")
            and h != 2
            and not (h == 4 and kind == "super")
            or kind == "gadget"
            and (h, g) in ((0, 2), (1, 1), (3, 2), (4, 1))
        ):
            return
        cast = t * 8 + p["id"]
        spec = dict(direction=direction, cast=cast, aim=aim, power=1 + 0.04 * p["cubes"])
        if h == 2 and kind in ("attack", "super"):
            spec["aim"] = toward(p["pos"], aim, hero.reach if kind == "attack" else 7.5)
        if kind == "attack":
            if p["ammo"] == 0:
                return
            spec["buff"] = p["primed"] > t
            spec["long"] = h == 3 and s == 1 and p["ammo"] == 3 and t - p["full_since"] >= 24
            p["primed"] = 0
            p["ammo"] -= 1
            p["unlock"] = t + hero.lock
            if h == 2 and s == 2 and p["ammo"] == 0:
                p["haste"] = t + 20
            if h == 4 and s == 2 and p["passive_ready"] <= t:
                seen = self.observe(p["id"])["seen"]["enemies"]
                if any(length(sub(e["pos"], p["pos"])) <= 4 for e in seen):
                    p["haste"], p["passive_ready"] = t + 16, t + 60
            self.queue(t + hero.wind, p, kind, **spec)
        elif kind == "super":
            if p["energy"] + EPS < hero.threshold:
                return
            if h == 4:
                landing = self.jump_target(p, aim, 4)
                if landing is None:
                    return
                spec["aim"] = landing
            p["energy"] = 0
            p["unlock"] = t + (19, 13, 14, 11, 16)[h]
            self.queue(t + (3, 2, 3, 2, 3)[h], p, kind, **spec)
        else:
            if t < p["gadget_ready"]:
                return
            lock = 3
            if (h, g) in ((0, 1), (3, 1)):
                if p["ammo"] == 3:
                    return
                if h == 0:
                    self.refill(p)
                else:
                    self.reload(p, 16)
            elif (h, g) in ((0, 2), (1, 1), (3, 2)):
                dist, steps, lock = {(0, 2): (1.55, 4, 5), (1, 1): (1.65, 4, 6), (3, 2): (1.35, 3, 5)}[
                    h, g
                ]
                self.motion(p, add(p["pos"], scale(direction, dist)), steps, "dash", cast)
            elif (h, g) == (2, 2):
                end = self.jump_target(p, aim, 2)
                if end is None:
                    return
                self.motion(p, end, 7, "hop", cast)
                lock = 8
            elif (h, g) == (4, 1):
                self.queue(t + 2, p, "push", **spec)
                lock = 7
            else:
                p["primed"] = t + 60
            p["unlock"], p["gadget_ready"] = t + lock, t + hero.gadget_cd[g - 1]
        p["action"], p["combat"], p["reveal"] = kind, t, t + 16
        self.events.append(dict(type="cast", seat=p["id"], action=kind, cast=cast))

    def bullet(
        self, p, e, direction, speed, reach, dmg, radius=0.10, pierce=False, breaks=False, push=0
    ):
        self.projectiles.append(
            dict(
                id=self.new_id(),
                source=p["id"],
                cast=e["cast"],
                kind=e["kind"],
                pos=p["pos"],
                direction=direction,
                speed=speed,
                remaining=reach,
                traveled=0.0,
                damage=dmg,
                radius=radius,
                pierce=pierce,
                breaks=breaks,
                push=push,
                power=e["power"],
                touched=[],
            )
        )
        self.events.append(
            dict(
                type="shot", seat=p["id"], cast=e["cast"], id=self.projectiles[-1]["id"], kind=e["kind"]
            )
        )

    def blast(self, p, e, point, delay, radius, dmg, breaks=False, push=0):
        self.blasts.append(
            dict(
                id=self.new_id(),
                source=p["id"],
                cast=e["cast"],
                kind=e["kind"],
                pos=point,
                due=self.tick + delay,
                radius=radius,
                damage=dmg,
                breaks=breaks,
                push=push,
                direction=e["direction"],
                power=e["power"],
            )
        )
        self.events.append(
            dict(type="throw", seat=p["id"], cast=e["cast"], id=self.blasts[-1]["id"], kind=e["kind"])
        )

    def emit(self, e):
        p = self.people[e["source"]]
        if p["death"] is not None:
            return
        h, s = p["hero"], p["star"]
        kind = e["kind"]
        normal = kind == "attack"
        d = e["direction"]
        if kind == "push":
            self.bullet(p, e, d, 13, 3.2, 220, push=1.1)
        elif h == 0:
            index = e.get("index", 0)
            count = 5 if normal else 8
            speed = 14 if normal and (s != 1 or index < 2) else 16
            self.bullet(
                p,
                e,
                d,
                speed,
                8 if normal else 9,
                300 if normal else 310,
                pierce=not normal,
                breaks=not normal,
            )
            if index + 1 < count:
                self.pending.append({**e, "due": self.tick + 2, "index": index + 1})
        elif h == 1:
            narrow = normal and e.get("buff")
            for angle in (-18, -9, 0, 9, 18):
                a = math.atan2(d[1], d[0]) + math.radians(angle * (0.5 if narrow else 1))
                self.bullet(
                    p,
                    e,
                    (math.cos(a), math.sin(a)),
                    12 if normal else 14,
                    (6.6 if narrow else 5.8) if normal else 5,
                    (285 if narrow else 330) if normal else 400,
                    breaks=not normal,
                    push=0 if normal else 1.5,
                )
        elif h == 2:
            center = e["aim"]
            if normal:
                side = (-d[1], d[0]) if length(d) else (1.0, 0.0)
                for sign in (-1, 1):
                    point = add(center, scale(side, 0.45 * sign))
                    self.blast(
                        p,
                        e,
                        point,
                        8 if e["buff"] else 12,
                        1.15 if s == 1 else 1.0,
                        (610 if e["buff"] else 700) * (0.92 if s == 1 else 1),
                    )
            else:
                self.blast(p, e, center, 17, 1.8, 1750, True, 1.2)
        elif h == 3 and normal:
            dist = 3.05 if e["long"] else 2.45
            self.motion(p, add(p["pos"], scale(d, dist)), 5 if e["long"] else 4, "strike", e["cast"])
            p["motion"]["power"] = e["power"]
        elif h == 3:
            self.bullet(p, e, d, 12, 7, 1100, 0.50, True)
        elif normal:
            self.bullet(p, e, d, 21 if e["buff"] else 17, 10, 600)
        else:
            end = self.jump_target(p, e["aim"], 4)
            if end is not None:
                self.motion(p, end, 11, "flight", e["cast"])
                self.blast(p, e, p["pos"], 11, 1.4, 950)
        p["reveal"] = self.tick + 16
