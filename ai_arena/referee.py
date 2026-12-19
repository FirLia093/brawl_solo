from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from . import __version__
from .data import match_id
from .game import InvalidAction
from .protocol import WIRE_VERSION, init_message, parse_action, turn_message
from .registry import RegisteredGame
from .runner import Artifact, BotFault, LocalBot

RESULT_VERSION = 1
REPLAY_VERSION = 2
LEGACY_REPLAY_VERSION = 1


@dataclass(frozen=True)
class Player:
    id: str
    artifact: Artifact


@dataclass(frozen=True)
class Limits:
    init_ms: int = 2000
    step_ms: int = 250

    def __post_init__(self):
        if any(type(ms) is not int or ms < 1 for ms in (self.init_ms, self.step_ms)):
            raise ValueError("wall time limits must be positive integer milliseconds")


@dataclass(frozen=True)
class Match:
    game: RegisteredGame
    map_id: str
    seed: int
    players: tuple[Player, ...]
    limits: Limits = Limits()
    id: str = ""
    setup: dict | None = None

    def __post_init__(self):
        if self.id == "":
            object.__setattr__(self, "id", uuid4().hex)
        match_id(self.id)
        identifiers = [player.id for player in self.players]
        if any(not name.strip() for name in identifiers) or len(set(identifiers)) != len(identifiers):
            raise ValueError("entrant IDs must be unique and nonempty within a match")
        _validate_setup(self.game, self.map_id, self.seed, len(self.players))


def _validate_setup(game: RegisteredGame, map_id: str, seed: int, player_count: int):
    if map_id not in game.spec.maps:
        raise ValueError(f"unknown map {map_id!r} for game {game.spec.id}")
    if player_count not in game.spec.player_counts:
        raise ValueError(f"{game.spec.id} does not support {player_count} seats")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")


def _active(game, count: int) -> tuple[int, ...]:
    seats = tuple(game.active_seats())
    if any(type(seat) is not int or not 0 <= seat < count for seat in seats):
        raise ValueError("adapter returned an invalid active seat")
    if len(set(seats)) != len(seats):
        raise ValueError("adapter returned a duplicate active seat")
    return tuple(sorted(seats))


def _scores(game, count: int) -> list[int | float]:
    scores = game.scores()
    if len(scores) != count or any(
        type(score) is not int and (type(score) is not float or not isfinite(score))
        for score in scores
    ):
        raise ValueError("adapter must return one finite numeric score per seat")
    return list(scores)


def _ranks(scores: list[int | float]) -> list[int]:
    return [1 + sum(other > score for other in scores) for score in scores]


def _identity(registered: RegisteredGame) -> dict:
    spec = registered.spec
    return {"game": spec.id, "rules_version": spec.version, "adapter_version": spec.adapter_version,
            "engine_sha256": registered.fingerprint}


def first_request_seat(setup, tick=0):
    spawns = (setup or {}).get("spawn_indices")
    if spawns in ([0, 1], [1, 0]):
        return spawns.index(0) ^ (tick % 2)
    return 0


def _exchange(seats, messages, sessions, budget_ms, first=0):
    starts = {}
    # Dispatch both requests before waiting. Preserve adapter order when applying replies.
    for seat in sorted(seats, key=lambda seat: seat != first):
        starts[seat] = perf_counter()
        sessions[seat].send(messages[seat])
    for seat in seats:
        try:
            yield seat, sessions[seat].receive(starts[seat], starts[seat] + budget_ms / 1000)
        except BotFault as fault:
            yield seat, fault


@contextmanager
def _paired_sessions(players, factory):
    """Start suspended native seats together. Keep each lifetime separate even on partial failure."""
    stacks = [ExitStack() for _ in players]

    def start(seat):
        stack = stacks[seat]
        directory = Path(stack.enter_context(TemporaryDirectory(prefix="arena-bot-")))
        try:
            bot = factory(players[seat].artifact, directory, seat)
        except BotFault as failure:
            return failure
        stack.callback(bot.close)
        return bot

    # Register a final safety net before submitting work, including failed pool startup.
    with ExitStack() as fallback, ThreadPoolExecutor(max_workers=2, thread_name_prefix="solo-seat") as pool:
        for stack in stacks:
            fallback.callback(stack.close)
        opening = []
        try:
            for seat in range(len(players)):
                opening.append(pool.submit(start, seat))
            yield [task.result() for task in opening]
        finally:
            # A sibling may still be acquiring resources when the other seat fails.
            wait(opening)
            closing = [pool.submit(stack.close) for stack in stacks]
            for task in closing:
                task.result()


def play(job: Match, record: bool = False, *, session_factory=None, execution="trusted-local",
         timings=None, parallel_seats=False) -> tuple[dict, dict | None]:
    phase = perf_counter()
    registered = job.game
    count = len(job.players)
    game = registered.create(job.map_id, job.seed, count, **({"setup": job.setup} if job.setup is not None else {}))
    metadata = {
        **_identity(registered), "match_id": job.id, "map": job.map_id, "seed": job.seed,
        "platform_version": __version__, "wire_version": WIRE_VERSION,
        **({"setup": job.setup} if job.setup is not None else {}),
        "execution": execution, "wall_limits_ms": asdict(job.limits),
    }
    entries = [
        {"id": player.id, "seat": seat, "kind": player.artifact.kind,
         "sha256": player.artifact.digest, "faults": []}
        for seat, player in enumerate(job.players)
    ]
    initial = deepcopy(game.snapshot()) if record else None
    frames = [] if record else None
    initial_messages = {
        seat: init_message(seat, {"game": registered.spec.id, "rules": registered.spec.version,
                                 "seats": count, "data": game.game_info(seat)})
        for seat in range(count)
    }
    sessions = {}
    available = set()

    def measured(name):
        nonlocal phase
        if timings is not None:
            now = perf_counter()
            timings[name] = timings.get(name, 0.0) + now - phase
            phase = now

    measured("game_setup")

    def fault(seat, tick, code, terminal=True):
        entries[seat]["faults"].append({"tick": tick, "code": code, "terminal": terminal})
        if terminal:
            available.discard(seat)
            if seat in sessions:
                sessions[seat].stop()

    with ExitStack() as stack:
        if parallel_seats:
            if count != 2 or session_factory is None:
                raise ValueError("paired startup requires two suspended native seats")
            opened = stack.enter_context(_paired_sessions(job.players, session_factory))
            for seat, session in enumerate(opened):
                if isinstance(session, BotFault):
                    fault(seat, None, session.code)
                else:
                    sessions[seat] = session
                    available.add(seat)
        else:
            for seat, player in enumerate(job.players):
                directory = Path(stack.enter_context(TemporaryDirectory(prefix="arena-bot-")))
                try:
                    session = (LocalBot(player.artifact, directory) if session_factory is None else
                               session_factory(player.artifact, directory, seat))
                except BotFault as failure:
                    fault(seat, None, failure.code)
                    continue
                except OSError:
                    if session_factory is not None:
                        raise
                    fault(seat, None, "start_failed")
                    continue
                stack.callback(session.close)
                sessions[seat] = session
                available.add(seat)
        measured("seat_startup")

        first = first_request_seat(job.setup)
        for seat, reply in _exchange(sorted(available), initial_messages, sessions, job.limits.init_ms, first):
            if isinstance(reply, BotFault):
                fault(seat, None, reply.code)
            elif reply != "READY":
                fault(seat, None, "protocol")
        measured("init_exchange")

        tick = 0
        while not game.finished():
            if tick >= registered.spec.max_steps:
                raise ValueError("game exceeded the adapter's maximum step count")
            active = _active(game, count)
            if session_factory is not None:
                for seat in available.difference(active):
                    sessions[seat].stop()
                    available.remove(seat)
            live = [seat for seat in active if seat in available]
            observations = {seat: game.observe(seat) for seat in live}
            measured("observation")
            messages = {seat: turn_message(tick, obs) for seat, obs in observations.items()}
            measured("observation_json")
            actions = {}
            for seat, reply in _exchange(live, messages, sessions, job.limits.step_ms, first_request_seat(job.setup, tick)):
                if isinstance(reply, BotFault):
                    if reply.code == "cpu_timeout" and hasattr(reply, "reply"):
                        try:
                            parse_action(reply.reply, tick)
                        except (ValueError, RecursionError):
                            fault(seat, tick, "protocol")
                            continue
                    fault(seat, tick, reply.code, reply.terminal)
                    continue
                try:
                    action = parse_action(reply, tick)
                except (ValueError, RecursionError):
                    fault(seat, tick, "protocol")
                    continue
                try:
                    actions[seat] = game.validate_action(seat, action)
                except InvalidAction:
                    fault(seat, tick, "illegal_action", terminal=False)
            measured("pipe_and_action")
            executed = {seat: actions[seat] if seat in actions else game.fallback(seat) for seat in active}
            recorded_actions = [[seat, deepcopy(action)] for seat, action in executed.items()] if record else None
            events = game.step(executed)
            measured("engine_step")
            if frames is not None:
                frames.append({"tick": tick, "actions": recorded_actions,
                               "state": deepcopy(game.snapshot()), "events": deepcopy(events)})
            measured("replay_capture")
            tick += 1
        scores = _scores(game, count)
        measured("game_scores")
    measured("seat_cleanup")

    for seat, (entry, score, rank) in enumerate(zip(entries, scores, _ranks(scores), strict=True)):
        entry.update(score=score, rank=rank)
        if seat in sessions:
            entry["stderr_tail"] = sessions[seat].stderr_tail.decode("utf-8", errors="replace")
            diagnostics = sessions[seat].diagnostics()
            if diagnostics:
                entry["resources"] = diagnostics | {
                    "illegal_actions": sum(f["code"] == "illegal_action" for f in entry["faults"]),
                }
    result = {**metadata, "result_version": RESULT_VERSION, "steps": tick, "players": entries}
    if frames is None:
        return result, None
    return result, {"replay_version": REPLAY_VERSION if job.setup is not None else LEGACY_REPLAY_VERSION, "initial": initial, "frames": frames, "result": result}


def verify_replay(replay: dict, registered: RegisteredGame) -> dict:
    if replay["replay_version"] != (REPLAY_VERSION if "setup" in replay["result"] else LEGACY_REPLAY_VERSION):
        raise ValueError("unsupported replay version")
    result = replay["result"]
    if result["result_version"] != RESULT_VERSION:
        raise ValueError("unsupported result version")
    if any(result[key] != value for key, value in _identity(registered).items()):
        raise ValueError("replay was recorded with a different adapter or engine")
    count = len(result["players"])
    _validate_setup(registered, result["map"], result["seed"], count)
    game = registered.create(result["map"], result["seed"], count, **({"setup": result["setup"]} if "setup" in result else {}))
    if replay["initial"] != game.snapshot():
        raise ValueError("initial state does not match the replay")
    for tick, frame in enumerate(replay["frames"]):
        if game.finished() or tick >= registered.spec.max_steps or frame["tick"] != tick:
            raise ValueError(f"unexpected replay frame at step {tick}")
        if [seat for seat, _ in frame["actions"]] != list(_active(game, count)):
            raise ValueError(f"active seats do not match at step {tick}")
        executed = {seat: deepcopy(action) for seat, action in frame["actions"]}
        if game.step(executed) != frame["events"] or game.snapshot() != frame["state"]:
            raise ValueError(f"state or events do not match at step {tick}")
    if not game.finished() or result["steps"] != len(replay["frames"]):
        raise ValueError("replay is missing its terminal state")
    scores = _scores(game, count)
    for seat, (entry, score, rank) in enumerate(zip(result["players"], scores, _ranks(scores), strict=True)):
        if (entry["seat"], entry["score"], entry["rank"]) != (seat, score, rank):
            raise ValueError("final standings do not match the replay")
    return result
