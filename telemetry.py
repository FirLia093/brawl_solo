"""Organizer-only counters. A hit and an attempt always retain separate denominators."""

from collections import Counter, defaultdict
from math import dist
from engine.geometry import add, sub, scale, move, circle, wall_hit
from engine.rules import HEROES


class Telemetry:
    def __init__(self, game):
        self.game = game
        self.totals = [Counter() for _ in game.people]
        self.casts = {}
        self.enemy_hits = defaultdict(Counter)
        self.shots_hit = set()
        self.already_threatened = set()
        self.threats = {}
        self.engaged = [-1] * game.count
        self.full = [None] * game.count
        self.last_gadget = [-100] * game.count
        self.last_empty = [None] * game.count
        self.first_contact = [None] * game.count
        self.first_cube = [None] * game.count
        self.shields = {}
        self.short_fuse = set()
        self.push_casts_hit = set()
        self.historical_walls = [game.walls.copy() for _ in game.people]

    def before(self):
        g = self.game
        self.seen = {}
        self.primed = set()
        for i in g.active_seats():
            p = g.people[i]
            if p["hero"] == 2 and p["gadget"] == 1 and p["primed"] > g.tick:
                self.primed.add(i)
            seen = g.history[i][0] if g.tick >= 4 else {}
            distances = [dist(p["pos"], q["pos"]) for q in seen.get("enemies", ())]
            self.seen[i] = (
                "hidden"
                if not distances
                else "near" if min(distances) < 3 else "mid" if min(distances) < 7 else "far"
            )
            wall = self.historical_walls[i]
            for cell in seen.get("broken", ()):
                wall.pop(tuple(cell), None)
            # Project delayed projectiles to now, then compare a constant-motion
            # forecast with eventual ground truth. No hidden wall or enemy inputs.
            for b in (*seen.get("shots", ()), *seen.get("warnings", ())):
                key = (i, b["id"])
                if b.get("mine", True) or key in self.already_threatened:
                    continue
                if "direction" in b:
                    speed = b["speed"]
                    age = (g.tick - seen["tick"]) * 0.05
                    if speed * age >= b["remaining"]:
                        continue
                    pos = add(b["pos"], scale(b["direction"], speed * age))
                    if wall_hit(wall, b["pos"], pos, b["radius"])[0] is not None:
                        continue
                    seconds = min(0.6, b["remaining"] / speed - age)
                    travel = scale(b["direction"], speed * seconds)
                    hero_end = move(wall, p["pos"], scale(p["vel"], seconds), True)
                    impact = circle(
                        pos, sub(travel, sub(hero_end, p["pos"])), p["pos"], 0.35 + b["radius"]
                    )
                    blocked = wall_hit(wall, pos, add(pos, travel), b["radius"])[0]
                    danger = impact is not None and (blocked is None or impact < blocked)
                else:
                    delay = (b["due"] - g.tick) * 0.05
                    if not 0 <= delay <= 0.6:
                        continue
                    danger = (
                        dist(move(wall, p["pos"], scale(p["vel"], delay), True), b["pos"]) <= b["radius"]
                    )
                if danger:
                    self.already_threatened.add(key)
                    self.threats[key] = g.tick + 12
                    self.totals[i]["visible_threats"] += 1

    def after(self, events):
        g = self.game
        tick = g.tick - 1
        for e in events:
            kind = e["type"]
            i = e["seat"]
            stat = self.totals[i]
            if kind == "cast":
                act = e["action"]
                stat[act + "_casts"] += 1
                band = self.seen[i]
                self.casts[e["cast"]] = (i, act, band)
                if act == "attack":
                    if i in self.primed:
                        self.short_fuse.add(e["cast"])
                        stat["short_fuse_attacks"] += 1
                    stat["attempts_" + band] += 1
                    if band != "hidden":
                        self.engaged[i] = tick + 40
                    if (
                        0 < tick - self.last_gadget[i] <= 40
                        and g.people[i]["hero"] == 0
                        and g.people[i]["gadget"] == 1
                    ):
                        stat["attacks_after_reload_gadget"] += 1
                    if g.people[i]["hero"] == 3 and g.people[i]["ammo"] == 0:
                        stat["last_ammo_dash_" + band] += 1
                        self.last_empty[i] = tick
                elif act == "super" and self.full[i] is not None:
                    stat["full_to_super_ticks"] += tick - self.full[i]
                    stat["super_wait_samples"] += 1
                    self.full[i] = None
                elif act == "gadget":
                    self.last_gadget[i] = tick
            elif kind in ("shot", "throw") and e["kind"] == "attack":
                stat["attack_objects"] += 1
            elif kind == "hit":
                target = e["target"]
                stat[e["kind"] + "_damage"] += e["damage"]
                self.engaged[target] = tick + 40
                if self.first_contact[target] is None:
                    self.first_contact[target] = tick
                if e["kind"] == "attack":
                    self.enemy_hits[e["cast"]][target] += 1
                    band = self.casts[e["cast"]][2]
                    stat["damage_" + band] += e["damage"]
                    if e["id"] is not None and e["id"] not in self.shots_hit:
                        self.shots_hit.add(e["id"])
                        stat["attack_objects_hit"] += 1
                elif e["kind"] == "push":
                    if e["cast"] not in self.push_casts_hit:
                        self.push_casts_hit.add(e["cast"])
                        stat["push_hits"] += 1
                track = g.tracks[target].get(e["id"])
                key = (target, track)
                if self.threats.pop(key, -1) >= tick:
                    self.totals[target]["visible_threats_hit"] += 1
            elif kind == "crate_hit":
                stat["crate_damage"] += e["damage"]
            elif kind == "storm":
                stat["storm_fraction"] += 0.02 if g.count == 2 else 0.01
            elif kind == "pickup" and self.first_cube[i] is None:
                self.first_cube[i] = tick
            elif kind == "death":
                if self.last_empty[i] is not None and tick - self.last_empty[i] <= 30:
                    stat["death_after_last_dash"] += 1
                if g.people[i]["energy"] >= HEROES[g.people[i]["hero"]].threshold:
                    stat["died_full_super"] += 1
        for i in self.seen:
            p = g.people[i]
            stat = self.totals[i]
            stat["alive_ticks"] += 1
            if self.engaged[i] > tick:
                stat["combat_ticks"] += 1
                stat["empty_combat_ticks"] += int(p["ammo"] == 0)
            if p["energy"] >= HEROES[p["hero"]].threshold and self.full[i] is None:
                self.full[i] = g.tick
            if p["shield"] == tick + 21:
                stat["shield_triggers"] += 1
                self.shields[i] = tick + 20
            if self.shields.get(i) == tick and p["death"] is None:
                stat["shield_survived"] += 1

    def finish(self):
        for cast, (i, kind, band) in self.casts.items():
            if kind != "attack":
                continue
            hits = self.enemy_hits[cast]
            best = max(hits.values(), default=0)
            if cast in self.short_fuse and best >= 2:
                self.totals[i]["short_fuse_double"] += 1
            self.totals[i]["max_same_target_" + band + "_" + str(best)] += 1
            self.totals[i]["multitarget_casts"] += int(len(hits) > 1)
        for i, stat in enumerate(self.totals):
            if self.first_cube[i] is not None:
                stat["first_cube_ticks"] = self.first_cube[i]
                stat["first_cube_samples"] = 1
            if self.first_contact[i] is not None:
                stat["first_damage_ticks"] = self.first_contact[i]
                stat["first_damage_samples"] = 1
        return [dict(s) for s in self.totals]
