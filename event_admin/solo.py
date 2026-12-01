"""Full-factorial mirror Solo schedule with independently checked cell coverage."""

from itertools import combinations, product
from random import Random

from rules import decode_setup, encode_setup


def draw_solo(roster, map_ids, variants, key):
    pool = list(product(combinations(sorted(roster), 2), sorted(map_ids), range(variants), range(5), range(4)))
    rng = Random(key)
    rng.shuffle(pool)
    rows = []
    for idx, (pair, map_id, variant, hero, kit) in enumerate(pool):
        first_side = rng.randrange(2)
        for leg, side in enumerate((first_side, 1 - first_side)):
            seats = rng.sample(pair, 2)
            first_spawn = side if seats[0] == pair[0] else 1 - side
            seed = encode_setup(2, variant, kit, [hero, hero], [first_spawn, 1 - first_spawn])
            rows.append(dict(id=f"solo-{idx:06d}-{leg}", game="brawl_solo", map=map_id,
                             seed=seed, seats=seats))
    return rows


def audit_solo(doc):
    roster, map_ids, variants = list(doc["roster"]), list(doc["maps"]), doc["variants"]
    if len(roster) < 2 or not map_ids or type(variants) is not int or not 1 <= variants <= 6:
        raise ValueError("invalid Solo schedule dimensions")
    expected = set(product(combinations(sorted(roster), 2), map_ids, range(variants), range(5), range(4), range(2)))
    groups = {}
    ids = set()
    for row in doc["rows"]:
        pair = tuple(sorted(row["seats"]))
        if (len(row["seats"]) != 2 or row["id"] in ids or row["game"] != "brawl_solo"
                or type(row["seed"]) is not int or not 0 <= row["seed"] < variants * 40):
            raise ValueError("invalid mirror match")
        variant, kit, heroes, slots = decode_setup(2, row["seed"])
        group = pair, row["map"], variant, heroes[0], kit
        cell = (*group, slots[row["seats"].index(pair[0])])
        if cell not in expected:
            raise ValueError("duplicate or out-of-scope mirror match")
        expected.remove(cell)
        ids.add(row["id"])
        groups.setdefault(group, []).append(row["id"])
    if expected:
        raise ValueError("incomplete mirror coverage")
    return groups
