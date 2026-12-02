import unittest
from collections import Counter, deque
from itertools import permutations
import arena
from ai_arena.game import InvalidAction
from engine import Game, IDLE
from engine.geometry import wall_hit, move, sub, length
from engine.maps import MAPS
from engine.rules import HEROES, decode_setup, encode_setup
from legacy.schedule import tables


def duel(hero=0, kit=0):
    game = Game("practice_duel_open", encode_setup(2, 0, kit, [hero] * 2, [0, 1]), 2)
    game.people[0]["pos"], game.people[1]["pos"] = (7.0, 7.0), (8.0, 7.0)
    return game


def step(g, act="none", aim=(8.0, 7.0), ticks=1):
    for k in range(ticks):
        if g.finished():
            break
        commands = {i: IDLE for i in g.active_seats()}
        commands[0] = IDLE | dict(act=act if k == 0 else "none", aim=list(aim))
        g.step(commands)


class Rules(unittest.TestCase):
    def test_maps(self):
        for name, data in MAPS.items():
            n = len(data["spawns"])
            starts = set()
            for v in range(6 if n == 2 else 3):
                seed = encode_setup(n, v, 0, [0, 0] if n == 2 else list(range(5)), list(range(n)))
                g = Game(name, seed, n)
                starts.add(tuple(g.spawns))
                self.assertTrue(
                    all(g.standable(p) for p in [*g.spawns, g.center, *(b["pos"] for b in g.boxes)]),
                    name,
                )
                todo = deque([tuple(map(int, g.center))])
                visited = set(todo)
                while todo:
                    x, y = todo.popleft()
                    for c in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                        if c not in visited and c not in g.walls:
                            todo.append(c)
                            visited.add(c)
                self.assertTrue(all(tuple(map(int, p)) in visited for p in g.spawns), name)
            self.assertEqual(len(starts), 6 if n == 2 else 3)

    def test_geometry(self):
        w = {(3, 3): "#"}
        self.assertAlmostEqual(wall_hit(w, (0, 3.5), (10, 3.5), 0.1)[0], 0.29)
        self.assertIsNone(wall_hit(w, (2, 2.9), (2.91, 2.9), 0.1)[0])
        self.assertLess(move(w, (2, 3.5), (4, 0))[0], 2.651)

    def test_action(self):
        g = duel()
        for a in ([1], {"act": []}, {"move": [float("nan"), 0]}, {"aim": [10**100, 0]}):
            with self.assertRaises(InvalidAction):
                g.validate_action(0, a)
        self.assertEqual(g.validate_action(0, {}), IDLE)

    def test_visibility(self):
        g = duel()
        g.history = [deque(maxlen=5) for _ in g.people]
        g.grass.add((8, 7))
        g.people[0]["pos"] = (4.0, 7.0)
        g.walls = {}
        g.capture()
        for _ in range(4):
            self.assertIsNone(g.observe(0)["seen"]["tick"])
            step(g)
        self.assertEqual(g.observe(0)["seen"]["enemies"], [])
        g.people[1]["reveal"] = 99
        step(g, ticks=5)
        self.assertEqual(len(g.observe(0)["seen"]["enemies"]), 1)
        g.walls[6, 7] = "#"
        step(g, ticks=5)
        self.assertEqual(g.observe(0)["seen"]["enemies"], [])

    def test_shots_and_charge(self):
        for h, damage, timing in [(0, 1500, 19), (1, 1650, 15), (2, 1400, 20), (3, 1050, 10)]:
            # Jun's S2 preserves the base blast damage. S1 trades 8% for radius.
            g = duel(h, 1 if h == 2 else 0)
            step(g, "attack", ticks=timing)
            self.assertAlmostEqual(g.people[1]["hp"], HEROES[h].hp - damage)
            self.assertAlmostEqual(g.people[0]["energy"], damage)
        g = duel(4)
        step(g, "attack", ticks=14)
        self.assertAlmostEqual(g.people[0]["energy"], 600 + 0.55 * 90)

    def test_gadgets(self):
        for h in range(5):
            for gadget in (1, 2):
                g = duel(h, 2 * (gadget - 1))
                p = g.people[0]
                p["gadget_ready"] = 0
                p["ammo"] = 1
                step(g, "gadget")
                self.assertEqual(p["gadget_ready"], HEROES[h].gadget_cd[gadget - 1])
                if (h, gadget) == (0, 1):
                    self.assertEqual(p["ammo"], 2)
                if (h, gadget) == (3, 1):
                    self.assertEqual(p["progress"], 17)
                if (h, gadget) in ((1, 2), (2, 1), (4, 2)):
                    self.assertGreater(p["primed"], 0)
                if (h, gadget) in ((0, 2), (1, 1), (2, 2), (3, 2)):
                    self.assertIsNotNone(p["motion"])
                if (h, gadget) == (4, 1):
                    step(g, ticks=10)
                    self.assertEqual(g.people[1]["hp"], 3980)

    def test_super(self):
        for h in range(5):
            g = duel(h)
            p = g.people[0]
            p["energy"] = HEROES[h].threshold
            p["hp"] -= 500
            step(g, "super", ticks=30)
            self.assertEqual(p["energy"], 0)
            self.assertLess(g.people[1]["hp"], HEROES[h].hp)
            if h == 3:
                self.assertGreater(p["hp"], 5000)
            if h == 4:
                self.assertAlmostEqual(p["pos"][0], 8)

    def test_stars(self):
        for h in range(5):
            for star in (1, 2):
                g = duel(h, star - 1)
                p = g.people[0]
                if h == 0:
                    g.people[1]["pos"] = (12.0, 7.0)
                    g.walls = {}
                    step(g, "attack", ticks=7)
                    if star == 1:
                        self.assertEqual([b["speed"] for b in g.projectiles], [14, 14, 16])
                    else:
                        x = p["pos"][0]
                        g.step({0: IDLE | {"move": [1, 0]}, 1: IDLE})
                        self.assertAlmostEqual(p["pos"][0] - x, 3.1 * 1.1 / 20)
                elif h == 1:
                    if star == 2:
                        g.people[1]["hp"] = 3000
                    step(g, "attack", ticks=8)
                    self.assertGreater(g.people[1]["slow" if star == 1 else "shield"], 0)
                elif h == 2:
                    p["ammo"] = 1
                    step(g, "attack", ticks=5)
                    self.assertEqual(g.blasts[0]["radius"], 1.15 if star == 1 else 1.0)
                    if star == 2:
                        self.assertGreater(p["haste"], 0)
                elif h == 3:
                    step(g, ticks=25)
                    p["hp"] -= 400
                    step(g, "attack", ticks=10)
                    if star == 1:
                        self.assertAlmostEqual(p["pos"][0], 10.05)
                    else:
                        self.assertEqual(p["hp"], 5280)
                else:
                    if star == 1:
                        g.walls = {}
                        g.people[1]["pos"] = (15.0, 7.0)
                        step(g, "attack", aim=(15, 7), ticks=20)
                        self.assertAlmostEqual(p["energy"], 600 + 7.55 * 90 + 120)
                    else:
                        step(g, ticks=6)
                        step(g, "attack")
                        self.assertGreater(p["haste"], g.tick)

    def test_equal_pickup_and_double_ko(self):
        g = duel()
        g.drops = [dict(id=888, pos=(7.5, 7.0))]
        step(g)
        self.assertEqual(len(g.drops), 1)
        g.people[1]["pos"] = (8.2, 7.0)
        step(g)
        self.assertEqual(g.people[0]["cubes"], 1)
        for p in g.people:
            p["hp"] = 10
        g.step({0: IDLE | dict(act="attack", aim=[8, 7]), 1: IDLE | dict(act="attack", aim=[7, 7])})
        step(g, ticks=15)
        self.assertEqual(g.scores(), [50, 50])

    def test_draw(self):
        group = list(tables(range(10)))
        self.assertEqual(len({tuple(sorted(g)) for g in group}), 36)
        counts = Counter(tuple(sorted((a, b))) for g in group for a in g for b in g if a < b)
        self.assertEqual(set(counts.values()), {8})
        for heroes in permutations(range(5)):
            pos = list(reversed(heroes))
            seed = encode_setup(5, 2, 3, heroes, pos)
            self.assertEqual(decode_setup(5, seed), (2, 3, list(heroes), pos))


if __name__ == "__main__":
    unittest.main()
