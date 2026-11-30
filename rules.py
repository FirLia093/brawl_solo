from itertools import permutations
from dataclasses import dataclass


@dataclass(frozen=True)
class Hero:
    name: str
    hp: int
    speed: float
    reload: int
    wind: int
    lock: int
    reach: float
    threshold: int
    gadget_cd: tuple


HEROES = (
    Hero("妙妙", 5000, 3.10, 30, 2, 12, 8.0, 4050, (320, 240)),
    Hero("寒冰", 5900, 3.15, 32, 2, 11, 5.8, 3960, (280, 260)),
    Hero("俊", 4500, 3.05, 35, 3, 12, 7.0, 3500, (280, 320)),
    Hero("佐佐木", 5500, 3.35, 38, 1, 10, 2.45, 3150, (280, 300)),
    Hero("柚子", 4200, 3.00, 38, 3, 13, 10.0, 3750, (300, 240)),
)
ORDERS = tuple(permutations(range(5)))


def encode_setup(count, variant, kit, heroes, spawns):
    if count == 2:
        return (variant * 4 + kit) * 10 + heroes[0] * 2 + spawns[0]
    return ((variant * 4 + kit) * 120 + ORDERS.index(tuple(heroes))) * 120 + ORDERS.index(tuple(spawns))


def decode_setup(count, seed):
    if not isinstance(seed, int) or seed < 0:
        raise ValueError("setup seed must be nonnegative")
    if count == 2:
        rest, side = divmod(seed, 2)
        rest, h = divmod(rest, 5)
        variant, kit = divmod(rest, 4)
        return variant % 6, kit, [h, h], [side, 1 - side]
    rest, s = divmod(seed, 120)
    rest, h = divmod(rest, 120)
    variant, kit = divmod(rest, 4)
    return variant % 3, kit, list(ORDERS[h]), list(ORDERS[s])
