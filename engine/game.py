"""Deterministic 20 Hz referee and forward model for a supplied hypothesis."""

from collections import defaultdict, deque
from copy import deepcopy
from math import floor, hypot, isfinite

from ai_arena.game import InvalidAction
from engine.combat import Combat
from engine.geometry import BODY, EPS, add, sub, scale, unit, length, toward, wall_hit, move, circle
from engine.maps import MAPS, terrain, seeded_spawns
from engine.rules import HEROES, decode_setup

IDLE = {"act": "none", "move": [0.0, 0.0], "aim": [0.0, 0.0]}


def wire(x):
    if isinstance(x, dict):
        return {k: wire(v) for k, v in x.items()}
    if isinstance(x, (tuple, list)):
        return [wire(v) for v in x]
    return x


class Game(Combat):
    def __init__(self, name, seed, count, *, layout=None, setup=None):
        if setup is None:
            var, kit, heroes, order = decode_setup(count, seed)
        else:
            if count != 2 or layout is not None or set(setup) != {"hero", "kit", "spawn_indices"}:
                raise ValueError("invalid Solo setup")
            h, kit, order = setup["hero"], setup["kit"], setup["spawn_indices"]
            if (type(h) is not int or h not in range(5) or type(kit) is not int or kit not in range(4)
                    or not isinstance(order, list) or any(type(i) is not int for i in order)
                    or sorted(order) != [0, 1]):
                raise ValueError("invalid mirror loadout or spawn assignment")
            var, heroes = 0, [h, h]
        if count not in (2, 5):
            raise ValueError("map and player count disagree")
        self.name, self.count, self.tick = name, count, 0
        if layout is None:
            if len(MAPS[name]["spawns"]) != count:
                raise ValueError("map and player count disagree")
            self.rows, self.walls, self.grass, self.spawns, boxes = terrain(name, var)
            if setup is not None:
                self.spawns, self.spawn_attempt = seeded_spawns(self.rows, self.walls, MAPS[name]["spawns"], seed)
        else:
            self.rows = list(layout["rows"])
            self.walls = {
                (x, y): ch for y, row in enumerate(self.rows) for x, ch in enumerate(row) if ch in "#+"
            }
            self.grass = {
                (x, y) for y, row in enumerate(self.rows) for x, ch in enumerate(row) if ch == "~"
            }
            self.spawns = list(map(tuple, layout["spawns"]))
            boxes = list(map(tuple, layout["boxes"]))
            if len(self.spawns) != count:
                raise ValueError("hypothetical start count mismatch")
        self.center = (len(self.rows[0]) / 2, len(self.rows) / 2)
        self.max_steps = 1100 if count == 2 else 1800
        self.broken, self.people, self.projectiles, self.blasts, self.pending = [], [], [], [], []
        self.drops, self.events = [], []
        self.serial = 0
        self.boxes = [dict(id=self.new_id(), pos=p, hp=2200.0) for p in boxes]
        self.history = [deque(maxlen=5) for _ in heroes]
        self.tracks = [{} for _ in heroes]
        self.pellets = {}
        self.pushed = {}
        for i, h in enumerate(heroes):
            self.people.append(
                dict(
                    id=i,
                    hero=h,
                    pos=self.spawns[order[i]],
                    vel=(0.0, 0.0),
                    hp=float(HEROES[h].hp),
                    ammo=3,
                    progress=0,
                    energy=0.0,
                    cubes=0,
                    death=None,
                    gadget=kit // 2 + 1,
                    star=kit % 2 + 1,
                    gadget_ready=60,
                    passive_ready=0,
                    unlock=0,
                    full_since=0,
                    primed=0,
                    haste=0,
                    slow=0,
                    shield=0,
                    motion=None,
                    reveal=0,
                    action="none",
                    combat=0,
                )
            )
        self.capture()

    def new_id(self):
        self.serial += 1
        # Opaque, deterministic identifier. Visibility never includes the owner's seat.
        return (self.serial * 2654435761) % 4294967296

    def clone(self):
        return deepcopy(self)

    def standable(self, point):
        x, y = point
        return (
            BODY < x < len(self.rows[0]) - BODY
            and BODY < y < len(self.rows) - BODY
            and wall_hit(self.walls, point, point, BODY)[0] is None
        )

    def active_seats(self):
        return tuple(p["id"] for p in self.people if p["death"] is None)

    def finished(self):
        return self.tick >= self.max_steps or len(self.active_seats()) <= 1

    def scores(self):
        times = [p["death"] if p["death"] is not None else self.max_steps + 1 for p in self.people]
        return [
            100 * (sum(v < t for v in times) + (times.count(t) - 1) * 0.5) / (self.count - 1)
            for t in times
        ]

    def ring(self):
        start, end, final = (400, 900, 1.0) if self.count == 2 else (360, 1500, 1.5)
        fraction = max(0, min(1, (self.tick - start) / (end - start)))
        outer = hypot(*self.center)
        return outer + (final - outer) * fraction

    def game_info(self, seat):
        return wire(
            dict(
                mode="duel" if self.count == 2 else "survival",
                rows=self.rows,
                spawns=sorted(self.spawns),
                spawn=self.people[seat]["pos"],
                heroes=sorted(p["hero"] for p in self.people),
                hero=self.people[seat]["hero"],
                gadget=self.people[seat]["gadget"],
                star=self.people[seat]["star"],
                boxes=[b["pos"] for b in self.boxes],
                step_seconds=0.05,
            )
        )

    def view(self, p):
        return {
            k: p[k]
            for k in (
                "id",
                "hero",
                "pos",
                "vel",
                "hp",
                "cubes",
                "ammo",
                "energy",
                "gadget",
                "star",
                "progress",
                "unlock",
                "gadget_ready",
                "passive_ready",
                "primed",
                "haste",
                "slow",
                "shield",
                "action",
                "full_since",
            )
        }

    def capture(self):
        for p, history in zip(self.people, self.history):
            tracks = self.tracks[p["id"]]

            def track(obj):
                # Only objects actually observed by this seat advance its numbering.
                return tracks.setdefault(obj["id"], len(tracks) + 1)

            def visible(pos):
                return (
                    length(sub(p["pos"], pos)) <= 12 and wall_hit(self.walls, p["pos"], pos)[0] is None
                )

            seen = dict(
                tick=self.tick,
                enemies=[],
                shots=[],
                warnings=[],
                boxes=[],
                cubes=[],
                broken=list(self.broken),
            )
            if p["death"] is None:
                for q in self.people:
                    if q is p or q["death"] is not None or not visible(q["pos"]):
                        continue
                    cell = tuple(map(floor, q["pos"]))
                    if (
                        cell in self.grass
                        and q["reveal"] <= self.tick
                        and length(sub(q["pos"], p["pos"])) > 2
                    ):
                        continue
                    seen["enemies"].append(
                        {k: q[k] for k in ("id", "hero", "pos", "vel", "hp", "cubes", "action")}
                    )
                for b in self.projectiles:
                    if visible(b["pos"]):
                        seen["shots"].append(
                            {
                                k: b[k]
                                for k in (
                                    "pos",
                                    "direction",
                                    "speed",
                                    "radius",
                                    "remaining",
                                    "kind",
                                    "pierce",
                                    "breaks",
                                )
                            }
                            | {"id": track(b), "mine": b["source"] == p["id"]}
                        )
                for b in self.blasts:
                    if visible(b["pos"]):
                        seen["warnings"].append(
                            {k: b[k] for k in ("pos", "due", "radius")}
                            | {"id": track(b), "mine": b["source"] == p["id"]}
                        )
                for q in self.people:
                    m = q["motion"]
                    if m and m["kind"] in ("flight", "hop") and visible(m["end"]):
                        seen["warnings"].append(
                            dict(id="landing", pos=m["end"], due=m["until"], radius=0)
                        )
                seen["boxes"] = [b | {"id": track(b)} for b in self.boxes if visible(b["pos"])]
                seen["cubes"] = [b | {"id": track(b)} for b in self.drops if visible(b["pos"])]
            history.append(seen)

    def observe(self, seat):
        empty = dict(tick=None, enemies=[], shots=[], warnings=[], boxes=[], cubes=[], broken=[])
        return wire(
            dict(
                tick=self.tick,
                alive=len(self.active_seats()),
                ring=self.ring(),
                me=self.view(self.people[seat]),
                seen=self.history[seat][0] if self.tick >= 4 else empty,
            )
        )

    def snapshot(self):
        return wire(
            dict(
                tick=self.tick,
                ring=self.ring(),
                people=self.people,
                shots=self.projectiles,
                warnings=self.blasts,
                boxes=self.boxes,
                cubes=self.drops,
                broken=self.broken,
                pending=self.pending,
            )
        )

    def validate_action(self, seat, action):
        if not isinstance(action, dict) or set(action) - IDLE.keys():
            raise InvalidAction("unknown action field")
        result = IDLE | action
        if result["act"] not in ("attack", "super", "gadget", "none"):
            raise InvalidAction("unknown ability")
        for name in ("move", "aim"):
            v = result[name]
            if (
                not isinstance(v, list)
                or len(v) != 2
                or not all(type(x) in (int, float) and abs(x) <= 1e6 and isfinite(x) for x in v)
            ):
                raise InvalidAction("expected a finite coordinate pair")
        if result["act"] != "none" and "aim" not in action:
            result["aim"] = list(self.people[seat]["pos"])
        return result

    def fallback(self, seat):
        return IDLE.copy()

    def refill(self, p):
        p["ammo"] += 1
        if p["ammo"] == 3:
            p["progress"], p["full_since"] = 0, self.tick

    def reload(self, p, steps):
        if p["ammo"] < 3:
            p["progress"] += steps
            interval = HEROES[p["hero"]].reload
            if p["progress"] >= interval:
                p["progress"] -= interval
                self.refill(p)

    def walk(self, p, action):
        old = p["pos"]
        m = p["motion"]
        if m:
            delta = scale(sub(m["end"], m["start"]), 1 / (m["until"] - m["begin"]))
            if m["kind"] in ("flight", "hop"):
                end = add(old, delta)
            else:
                end = move(self.walls, old, delta)
                if length(sub(end, add(old, delta))) > EPS:
                    m["stopped"] = True
        else:
            v = action["move"]
            speed = HEROES[p["hero"]].speed
            if p["slow"] > self.tick:
                speed *= 0.85
            if p["haste"] > self.tick:
                speed *= 1.15
            if p["hero"] == 0 and p["star"] == 2 and p["action"] == "attack" and p["unlock"] > self.tick:
                speed *= 1.10
            end = (
                move(self.walls, old, scale(v, speed / (20 * max(1.0, length(v)))), True)
                if any(v)
                else old
            )
        p["pos"], p["vel"] = end, scale(sub(end, old), 20)

    def hit(self, b, target, damage, direction):
        self.hits.append((b, target, damage, direction))

    def shoot(self, b, starts):
        origin = b["pos"]
        dist = min(b["speed"] * 0.05, b["remaining"])
        fraction = dist / (b["speed"] * 0.05)
        delta = scale(b["direction"], dist)
        end = add(origin, delta)
        wall, cells = wall_hit(self.walls, origin, end, b["radius"])
        contacts = []
        for p in self.people:
            i = p["id"]
            if (
                p["death"] is not None
                or i == b["source"]
                or i in b["touched"]
                or self.airborne(p, "flight")
            ):
                continue
            relative = sub(delta, scale(sub(p["pos"], starts[i]), fraction))
            t = circle(origin, relative, starts[i], BODY + b["radius"])
            if t is not None:
                contacts.append((t, i))
        for box in self.boxes:
            t = circle(origin, delta, box["pos"], 0.40 + b["radius"])
            if t is not None:
                contacts.append((t, -box["id"] - 1))
        contacts.sort()
        stopped = False
        while contacts:
            t = contacts[0][0]
            if wall is not None and wall <= t + EPS:
                break
            group = [i for time, i in contacts if abs(time - t) <= EPS]
            contacts = contacts[len(group) :]
            crates = [i for i in group if i < 0]
            targets = crates or group
            hero = self.people[b["source"]]
            dmg = b["damage"]
            if hero["hero"] == 4 and b["kind"] == "attack":
                distance = b["traveled"] + t * dist
                dmg += 90 * distance
                if hero["star"] == 1 and distance >= 7 and not crates:
                    dmg += 120
            for i in targets:
                self.hit(b, i, dmg / (1 if b["pierce"] and not crates else len(targets)), b["direction"])
                b["touched"].append(i)
            if crates or not b["pierce"]:
                stopped = True
                break
        if not stopped and wall is not None:
            if b["breaks"]:
                self.breaks.update(cells)
            stopped = True
        b["pos"], b["remaining"], b["traveled"] = end, b["remaining"] - dist, b["traveled"] + dist
        return not stopped and b["remaining"] > EPS

    @staticmethod
    def airborne(p, kind=None):
        m = p["motion"]
        return m and (m["kind"] == kind if kind else m["kind"] in ("flight", "hop"))

    def effects(self, starts):
        self.projectiles = [b for b in self.projectiles if self.shoot(b, starts)]
        for b in self.blasts:
            if b["due"] != self.tick:
                continue
            for p in self.people:
                if p["id"] != b["source"] and p["death"] is None and not self.airborne(p, "flight"):
                    delta = sub(p["pos"], b["pos"])
                    if length(delta) <= b["radius"]:
                        self.hit(
                            b, p["id"], b["damage"], unit(delta) if length(delta) else b["direction"]
                        )
            for box in self.boxes:
                if length(sub(box["pos"], b["pos"])) <= b["radius"]:
                    self.hit(b, -box["id"] - 1, b["damage"], (0, 0))
            if b["breaks"]:
                self.breaks.update(
                    c for c in self.walls if length(sub(add(c, (0.5, 0.5)), b["pos"])) <= b["radius"]
                )
        self.blasts = [b for b in self.blasts if b["due"] > self.tick]
        for p in self.people:
            m = p["motion"]
            if not m or m["kind"] != "strike":
                continue
            i = p["id"]
            delta = sub(p["pos"], starts[i])
            targets = [
                (q["id"], starts[q["id"]], sub(q["pos"], starts[q["id"]]), BODY)
                for q in self.people
                if q is not p and q["death"] is None and not self.airborne(q, "flight")
            ]
            targets += [(-b["id"] - 1, b["pos"], (0, 0), 0.40) for b in self.boxes]
            for ident, pos, v, r in targets:
                if (
                    ident not in m["touched"]
                    and circle(starts[i], sub(delta, v), pos, BODY + r) is not None
                ):
                    b = dict(kind="attack", source=i, cast=m["cast"], power=m["power"], push=0)
                    self.hit(b, ident, 1050, (0, 0))
                    m["touched"].append(ident)

    def resolve(self):
        totals, heals, pushes = defaultdict(float), defaultdict(float), defaultdict(lambda: (0, 0))
        boxes = {-b["id"] - 1: b for b in self.boxes}
        credited = []
        for b, i, raw, d in self.hits:
            if i < 0:
                boxes[i]["hp"] -= raw
                self.events.append(
                    dict(type="crate_hit", seat=b["source"], target=i, cast=b["cast"], damage=raw)
                )
                continue
            p = self.people[i]
            src = self.people[b["source"]]
            damage = raw * b["power"] * (0.75 if p["shield"] > self.tick else 1)
            totals[i] += damage
            credited.append((b, i, damage))
            key = (b["cast"], i)
            if b["push"] and key not in self.pushed:
                pushes[i] = add(pushes[i], scale(d, b["push"]))
                self.pushed[key] = self.tick
            if src["hero"] == 1 and src["star"] == 1 and b["kind"] == "attack":
                count = self.pellets.get(key, (0, 0))[0] + 1
                self.pellets[key] = (count, self.tick)
                if count == 3:
                    p["slow"] = self.tick + 15
        for b, i, damage in credited:
            src = self.people[b["source"]]
            valid = damage * min(1.0, self.people[i]["hp"] / totals[i])
            self.events.append(
                dict(
                    type="hit",
                    seat=src["id"],
                    target=i,
                    cast=b["cast"],
                    kind=b["kind"],
                    id=b.get("id"),
                    damage=valid,
                )
            )
            if b["kind"] == "attack":
                src["energy"] = min(HEROES[src["hero"]].threshold, src["energy"] + valid)
                if src["hero"] == 3 and src["star"] == 2 and src["passive_ready"] <= self.tick:
                    heals[src["id"]] += 180
                    src["passive_ready"] = self.tick + 50
            elif b["kind"] == "super" and src["hero"] == 3:
                self.drain[b["cast"]] += valid * 0.35
                allowed = min(self.drain[b["cast"]], 770) - min(
                    self.drain[b["cast"]] - valid * 0.35, 770
                )
                heals[src["id"]] += allowed

        newly = []
        for p in self.people:
            if p["death"] is not None:
                continue
            i = p["id"]
            maximum = HEROES[p["hero"]].hp * (1 + 0.04 * p["cubes"])
            damage = totals[i]
            if damage:
                p["reveal"] = self.tick + 16
            if length(sub(p["pos"], self.center)) > self.ring():
                storm = maximum * (0.02 if self.count == 2 else 0.01)
                damage += storm
                self.events.append(dict(type="storm", seat=i, damage=storm))
            if damage:
                p["combat"] = self.tick
            quiet = self.tick - p["combat"]
            if quiet >= 60 and (quiet - 60) % 10 == 0:
                heals[i] += HEROES[p["hero"]].hp * 0.05
            p["hp"] = max(0, min(maximum, p["hp"] + heals[i]) - damage)
            if p["hp"] <= EPS:
                p["death"], p["hp"], p["motion"] = self.tick, 0.0, None
                newly.extend([p["pos"]] * (p["cubes"] // 2))
                self.events.append(dict(type="death", seat=i))
            elif (
                totals[i]
                and p["hero"] == 1
                and p["star"] == 2
                and p["passive_ready"] <= self.tick
                and p["hp"] <= maximum * 0.35
            ):
                p["shield"], p["passive_ready"] = self.tick + 21, self.tick + 240
        for i, d in pushes.items():
            p = self.people[i]
            if p["death"] is None and not self.airborne(p):
                end = toward(p["pos"], add(p["pos"], d), 1.5)
                p["pos"] = move(self.walls, p["pos"], sub(end, p["pos"]))
                p["motion"] = None
        for p in self.people:
            m = p["motion"]
            if m and (m.get("stopped") or m["until"] <= self.tick + 1):
                p["motion"] = None
        for cell in sorted(self.breaks):
            if self.walls.get(cell) == "+":
                del self.walls[cell]
                self.broken.append(cell)
        newly.extend(b["pos"] for b in self.boxes if b["hp"] <= 0)
        self.boxes = [b for b in self.boxes if b["hp"] > 0]
        for item in self.drops.copy():
            candidates = sorted(
                (length(sub(p["pos"], item["pos"])), p["id"])
                for p in self.people
                if p["death"] is None and p["cubes"] < 3 and not self.airborne(p)
            )
            if (
                candidates
                and candidates[0][0] <= 0.55
                and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > EPS)
            ):
                p = self.people[candidates[0][1]]
                p["cubes"] += 1
                p["hp"] += HEROES[p["hero"]].hp * 0.04
                self.drops.remove(item)
                self.events.append(dict(type="pickup", seat=p["id"], id=item["id"]))
        self.drops.extend(dict(id=self.new_id(), pos=point) for point in newly)

    def step(self, actions):
        if self.finished():
            raise ValueError("game already finished")
        self.events, self.hits, self.breaks = [], [], set()
        if self.tick == 0:
            self.drain = defaultdict(float)
        active = self.active_seats()
        starts = [p["pos"] for p in self.people]
        for i in active:
            p = self.people[i]
            self.reload(p, 1)
            self.cast(p, actions[i])
        due = [e for e in self.pending if e["due"] <= self.tick]
        self.pending = [e for e in self.pending if e["due"] > self.tick]
        for e in due:
            self.emit(e)
        for i in active:
            self.walk(self.people[i], actions[i])
        self.effects(starts)
        self.resolve()
        self.tick += 1
        self.capture()
        return wire(self.events)
