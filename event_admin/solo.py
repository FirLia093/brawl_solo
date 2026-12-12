"""Frozen Solo schedules. V5 mirrors both protocol seats and physical spawns."""
from hashlib import sha256
from itertools import combinations, product
from random import Random
import re


def referee_profile(rehearsal, calibration_sha256):
    """Bind the backend and CPU admission level to the frozen Solo schedule."""
    from isolated import EXECUTION
    if type(rehearsal) is not bool:
        raise ValueError("explicit rehearsal status required")
    if calibration_sha256 is None:
        if not rehearsal:
            raise ValueError("formal schedule requires a calibrated Windows judge")
        return dict(execution="trusted-local", admission="trusted-rehearsal", calibration_sha256=None)
    if not isinstance(calibration_sha256, str) or not re.fullmatch("[a-f0-9]{64}", calibration_sha256):
        raise ValueError("invalid judge calibration digest")
    return dict(execution=EXECUTION, admission="public-rehearsal" if rehearsal else "formal-repeat",
                calibration_sha256=calibration_sha256)


def map_seeds(map_ids, count, key):
    if type(count) is not int or count < 1:
        raise ValueError("expected a positive seed count")
    return {m: [int.from_bytes(sha256(f"solo-v4/{key}/{m}/{i}".encode()).digest()[:8], "big")
                for i in range(count)] for m in sorted(map_ids)}


def draw_solo(roster, map_ids, variants, key, *, version=5):
    if version not in (4, 5):
        raise ValueError("unknown Solo schedule version")
    seeds = map_seeds(map_ids, variants, key)
    pool = list(product(combinations(sorted(roster), 2), sorted(map_ids), range(variants), range(5), range(4)))
    rng = Random(key)
    rng.shuffle(pool)
    rows = []
    for idx, (pair, map_id, index, hero, kit) in enumerate(pool):
        first = rng.randrange(2)
        pair_id = f"solo-{idx:06d}"
        for leg in (0, 1):
            side = first ^ leg if version == 4 else first
            seats = pair[::-1] if version == 5 and leg else pair
            setup = dict(hero=hero, kit=kit, spawn_indices=[side, 1 - side])
            rows.append(dict(id=f"{pair_id}-{leg}", pair_id=pair_id, game="brawl_solo", map=map_id,
                             seed=seeds[map_id][index], setup=setup, seats=list(seats)))
    return rows


def audit_solo(doc):
    if doc.get("version") not in (4, 5):
        raise ValueError("use the archived verifier for earlier schedule versions")
    roster, maps, count = sorted(doc["roster"]), list(doc["maps"]), doc["variants"]
    if doc.get("rehearsal") is False and set(maps) != {"solo_m04", "solo_m05", "solo_m06"}:
        raise ValueError("formal schedule must contain exactly three blind maps")
    if doc.get("rehearsal") is True and not set(maps) <= {"solo_m01", "solo_m02", "solo_m03"}:
        raise ValueError("rehearsal publication requires public maps")
    if "distribution" in doc:
        plan = doc["distribution"]
        if (doc["version"] != 5 or not isinstance(plan, dict)
                or set(plan) != {"version", "nodes", "workers_per_node"}
                or not all(type(v) is int for v in plan.values()) or plan["version"] != 1
                or not 2 <= plan["nodes"] <= len(doc["rows"]) // 2 or plan["workers_per_node"] < 1):
            raise ValueError("invalid frozen node plan")
    seeds = map_seeds(maps, count, doc["key"])
    if len(roster) < 2 or not maps or any(len(set(pool)) != count for pool in seeds.values()):
        raise ValueError("invalid Solo schedule dimensions or repeated seed")
    expected = {(pair, m, seed, h, k, side) for pair in combinations(roster, 2) for m in maps
                for seed, h, k, side in product(seeds[m], range(5), range(4), range(2))}
    groups, pair_ids, ids = {}, {}, set()
    protocol_seats = {}
    for row in doc["rows"]:
        seats, setup = row["seats"], row["setup"]
        pair = tuple(sorted(seats))
        slots = setup["spawn_indices"]
        group = (pair, row["map"], row["seed"], setup["hero"], setup["kit"])
        if (len(pair) != 2 or pair[0] == pair[1] or row["game"] != "brawl_solo"
                or set(setup) != {"spawn_indices", "hero", "kit"} or sorted(slots) != [0, 1]
                or any(type(x) is not int for x in [*slots, *group[2:]])
                or row["id"] in ids or row["id"] not in (row["pair_id"]+"-0", row["pair_id"]+"-1")):
            raise ValueError("invalid mirror match")
        cell = (*group, slots[seats.index(pair[0])])
        if cell not in expected or pair_ids.setdefault(group, row["pair_id"]) != row["pair_id"]:
            raise ValueError("duplicate or out-of-scope mirror match")
        if doc["version"] == 5:
            first_seats = protocol_seats.setdefault(group, set())
            if seats[0] in first_seats:
                raise ValueError("mirror pair must swap protocol seats")
            first_seats.add(seats[0])
        ids.add(row["id"])
        expected.remove(cell)
        groups.setdefault(group, []).append(row["id"])
    if expected:
        raise ValueError("incomplete mirror coverage")
    return groups
