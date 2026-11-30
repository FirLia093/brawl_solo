"""Continuous collision primitives. Time of impact is a fraction of one step."""

from math import floor, hypot, sqrt

EPS = 1e-9
BODY = 0.35


def add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def scale(a, s):
    return (a[0] * s, a[1] * s)


def length(a):
    return hypot(*a)


def unit(a):
    size = length(a)
    return scale(a, 1 / size) if size else (0.0, 0.0)


def toward(a, b, limit):
    d = sub(b, a)
    return add(a, scale(unit(d), min(limit, length(d))))


def circle(origin, delta, center, radius):
    x, y = sub(origin, center)
    dx, dy = delta
    c = x * x + y * y - radius * radius
    if c <= EPS:
        return 0.0
    a, b = dx * dx + dy * dy, x * dx + y * dy
    disc = b * b - a * c
    if a < EPS or b >= 0 or disc < 0:
        return None
    t = (-b - sqrt(disc)) / a
    return t if 0 <= t <= 1 else None


def slab(origin, delta, lo, hi):
    enter, leave = 0.0, 1.0
    for x, v, low, high in zip(origin, delta, lo, hi):
        if abs(v) < EPS:
            if x < low or x > high:
                return None
        else:
            a, b = (low - x) / v, (high - x) / v
            enter, leave = max(enter, min(a, b)), min(leave, max(a, b))
            if enter > leave:
                return None
    return enter


def wall_hit(walls, a, b, radius=0.0):
    delta = sub(b, a)
    best, cells = None, []
    for x in range(floor(min(a[0], b[0]) - radius), floor(max(a[0], b[0]) + radius) + 1):
        for y in range(floor(min(a[1], b[1]) - radius), floor(max(a[1], b[1]) + radius) + 1):
            if (x, y) not in walls:
                continue
            t = slab(a, delta, (x - radius, y - radius), (x + 1 + radius, y + 1 + radius))
            if t is None:
                continue
            if radius:
                contact = add(a, scale(delta, t))
                cx = min(max(contact[0], x), x + 1)
                cy = min(max(contact[1], y), y + 1)
                if length(sub(contact, (cx, cy))) > radius + EPS:
                    hits = [circle(a, delta, (i, j), radius) for i in (x, x + 1) for j in (y, y + 1)]
                    hits += [
                        slab(a, delta, (x - radius, y), (x + 1 + radius, y + 1)),
                        slab(a, delta, (x, y - radius), (x + 1, y + 1 + radius)),
                    ]
                    t = min((v for v in hits if v is not None), default=None)
                    if t is None:
                        continue
            if best is None or t < best - EPS:
                best, cells = t, [(x, y)]
            elif abs(t - best) <= EPS:
                cells.append((x, y))
    return best, cells


def move(walls, pos, delta, slide=False):
    def segment(start, d):
        end = add(start, d)
        hit, _ = wall_hit(walls, start, end, BODY)
        return (end, 1.0) if hit is None else (add(start, scale(d, max(0.0, hit - 1e-7))), hit)

    result, t = segment(pos, delta)
    if slide and t < 1:
        remaining = scale(delta, 1 - t)
        options = [segment(result, d)[0] for d in ((remaining[0], 0.0), (0.0, remaining[1]))]
        result = max(options, key=lambda p: length(sub(p, result)))
    return result
