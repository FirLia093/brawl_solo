from ai_arena.game import GameSpec, InvalidAction

SPEC = GameSpec("interface-stub", "1", ("fixture",), (2, 3), 3)


class Stub:
    def __init__(self, seed, count):
        self.seed = seed
        self.tick = 0
        self.values = [0] * count

    def game_info(self, seat):
        return {"seat_marker": f"private-{seat}"}

    def active_seats(self):
        return (tuple(range(len(self.values))), (len(self.values) - 1,), ())[self.tick]

    def observe(self, seat):
        return {"seat": seat, "tick": self.tick}

    def validate_action(self, seat, action):
        if type(action) is not int or action != 7:
            raise InvalidAction("expected fixture marker 7")
        return action

    def fallback(self, seat):
        return 0

    def step(self, actions):
        for seat, value in actions.items():
            self.values[seat] += value
        self.tick += 1
        return [{"received": len(actions)}]

    def snapshot(self):
        return {"tick": self.tick, "values": self.values, "seed": self.seed}

    def finished(self):
        return self.tick == SPEC.max_steps

    def scores(self):
        return self.values


def create(map_id, seed, count):
    return Stub(seed, count)
