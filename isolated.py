"""Production Windows seat and Solo adjudication, shared by league and player CLI."""

from contextlib import ExitStack
from dataclasses import dataclass
from math import ceil
from statistics import mean
from time import perf_counter
from uuid import uuid4

from ai_arena.data import sha256
from ai_arena.referee import Limits, play
from ai_arena.runner import BotFault, PipeBot
from cpu_policy import host, referee_mask, thread_affinity

EXECUTION = "windows-appcontainer"
WALL_LIMITS = Limits(2000, 250)
INIT_CPU_MS = 2000
STEP_CPU_MS = 10
MEMORY_MIB = 256
# A rejected action cannot roll a contestant's own memory back.
FORMAL_TIMEOUT_LIMIT = 20
HARD_STEP_MS = 20
GAME_EXCESS_MS = 20


class InfrastructureFailure(RuntimeError):
    """A referee or platform failure with no admissible match result."""


@dataclass
class CpuBudget:
    rate: float
    timeout_limit: int = FORMAL_TIMEOUT_LIMIT
    previous: int = 0
    init_cpu_ms: float | None = None
    init_wall_ms: float | None = None
    timeouts: int = 0

    def __post_init__(self):
        self.step_samples = []
        self.numerator, self.denominator = self.rate.as_integer_ratio()
        self.excess_units = 0
        self.termination_reason = None

    def account(self, current, wall_ms):
        if current < self.previous:
            raise InfrastructureFailure("Windows process cycle counter went backwards")
        units = (current - self.previous) * self.denominator
        cpu = units / self.numerator
        self.previous = current
        if self.init_cpu_ms is None:
            self.init_cpu_ms, self.init_wall_ms = cpu, wall_ms
            if cpu > INIT_CPU_MS:
                self.timeouts += 1
                raise BotFault("init_cpu_timeout")
        else:
            self.step_samples.append(cpu)
            if units > STEP_CPU_MS * self.numerator:
                self.timeouts += 1
                self.excess_units += units - STEP_CPU_MS * self.numerator
                if units > HARD_STEP_MS * self.numerator:
                    self.termination_reason = "single_step"
                elif self.timeouts >= self.timeout_limit:
                    self.termination_reason = "timeout_count"
                elif self.excess_units > GAME_EXCESS_MS * self.numerator:
                    self.termination_reason = "game_excess"
                raise BotFault("cpu_timeout", terminal=self.termination_reason is not None)

    def summary(self):
        samples = sorted(self.step_samples)
        return dict(
            init_cpu_ms=self.init_cpu_ms, init_wall_ms=self.init_wall_ms,
            cpu_excess_ms=self.excess_units / self.numerator, cpu_termination=self.termination_reason,
            cpu_samples=len(samples), cpu_timeouts=self.timeouts,
            cpu_mean_ms=mean(samples) if samples else None,
            cpu_p95_ms=samples[ceil(.95 * len(samples)) - 1] if samples else None,
            cpu_p99_ms=samples[ceil(.99 * len(samples)) - 1] if samples else None,
            cpu_max_ms=samples[-1] if samples else None,
        )


class WindowsBot(PipeBot):
    def __init__(self, artifact, directory, core, rate, *, timeout_limit=FORMAL_TIMEOUT_LIMIT,
                 host_mask=None, record_meter=False):
        from windows_seat import InvalidExecutable, NativeProcess, appcontainer, cycles

        if artifact.kind != "native" or not artifact.content.startswith(b"MZ"):
            raise BotFault("invalid_executable")
        start = perf_counter()
        self.budget = CpuBudget(rate, timeout_limit)
        self.meter_samples = [] if record_meter else None
        self.transport_trace = ({k: [] for k in ("enqueued", "write_start", "flushed", "read_and_sampled")}
                                if record_meter else None)
        self.cpu_windows = []
        self.core = core
        self.host_mask = host_mask
        self.read_cycles = cycles
        self.stack = ExitStack()
        self.resumed = False
        self.last_exit_code = None
        self.sample_cost = 0.0
        self.sample_count = 0
        self.wall_timeout_cycles_ms = None
        try:
            profile = "Brawl.Solo." + uuid4().hex
            sid = self.stack.enter_context(appcontainer(profile))
            binary = directory / "entry.exe"
            binary.write_bytes(artifact.content)
            process = NativeProcess(binary, sid, core, MEMORY_MIB * 1024 * 1024)
            self.stack.callback(process.close)
            super().__init__(process)
        except Exception as exc:
            self.stack.close()
            if isinstance(exc, InvalidExecutable):
                raise BotFault("invalid_executable") from exc
            raise InfrastructureFailure(f"start Windows seat on CPU {core}: {exc}") from exc
        self.setup_ms = (perf_counter() - start) * 1000

    def run_worker(self, worker):
        if self.host_mask is None:
            return super().run_worker(worker)
        try:
            with thread_affinity(self.host_mask):
                super().run_worker(worker)
        except OSError as exc:
            self.read_error = InfrastructureFailure(f"set referee worker affinity: {exc}")

    def send(self, data):
        if not self.resumed:
            try:
                self.process.resume()
            except (OSError, RuntimeError) as exc:
                raise InfrastructureFailure(f"resume Windows seat: {exc}") from exc
            self.resumed = True
        super().send(data)

    def sample_reply(self):
        start = perf_counter()
        try:
            return self.read_cycles(self.process.handle)
        except OSError as exc:
            raise InfrastructureFailure(f"read Windows CPU cycles: {exc}") from exc
        finally:
            self.sample_cost += perf_counter() - start
            self.sample_count += 1

    def check_reply(self, sample, wall_ms):
        if self.meter_samples is not None:
            self.meter_samples.append([sample, round(wall_ms * 1000)])
        try:
            self.budget.account(sample, wall_ms)
        finally:
            # Independent, coarse kernel CPU clock for paired short-window diagnostics.
            # These samples never enter the ruling and are only collected in private traces.
            if self.meter_samples is not None:
                tick = len(self.meter_samples) - 2
                steps = self.budget.step_samples
                if tick % 16 == 0 or (steps and steps[-1] > STEP_CPU_MS):
                    from windows_seat import cpu_ms
                    self.cpu_windows.append([tick, perf_counter(), cpu_ms(self.process.handle)])

    def receive(self, started, deadline):
        try:
            return super().receive(started, deadline)
        except BotFault as exc:
            if exc.code != "timeout":
                raise
            # A deadline miss with low charged CPU can be either blocking or preemption.
            self.wall_timeout_cycles_ms = (self.sample_reply() - self.budget.previous) / self.budget.rate
            if self.budget.init_wall_ms is None:
                self.budget.init_wall_ms = (perf_counter() - started) * 1000
            raise BotFault("wall_timeout") from None

    def exited_fault(self):
        from windows_seat import wait_process

        # Pipe EOF can precede process signalling. Leave a live process classified as pipe_closed.
        wait_process(self.process.handle, 10)
        self.last_exit_code = self.process.poll()
        if self.last_exit_code is None:
            return BotFault("pipe_closed")
        return BotFault("exited" if self.last_exit_code == 0 else "crash")

    def close(self):
        from windows_seat import cpu_ms, cycles

        try:
            super().close()
            self.peak = self.process.peak_commit()
            self.final_cycles = cycles(self.process.handle)
            self.total_cpu_ms = self.final_cycles / self.budget.rate
            self.legacy_cpu_ms = cpu_ms(self.process.handle)
            if self.read_error is not None:
                raise self.read_error
        except (OSError, RuntimeError) as exc:
            raise InfrastructureFailure(f"clean up Windows seat: {exc}") from exc
        finally:
            self.stack.close()

    def diagnostics(self):
        resources = self.budget.summary() | dict(
            logical_cpu=self.core, setup_ms=self.setup_ms, peak_commit_bytes=self.peak,
            tail_cpu_ms=self.total_cpu_ms - self.budget.previous / self.budget.rate,
            process_cpu_ms=self.total_cpu_ms, process_legacy_cpu_ms=self.legacy_cpu_ms,
            accounting_read_us=self.sample_cost * 1e6 / self.sample_count if self.sample_count else None,
            wall_timeout_cpu_ms=self.wall_timeout_cycles_ms, exit_code=self.last_exit_code,
        )
        if self.meter_samples is not None:
            resources["meter_trace"] = dict(version=1, cycles_per_ms=self.budget.rate,
                                           replies=self.meter_samples, exit_cycles=self.final_cycles,
                                           process_id=self.process.pid, kernel_cpu_windows=self.cpu_windows, transport_qpc_seconds=self.transport_trace)
        return resources


def apply_forfeits(result):
    players = result["players"]
    forfeits = [any(f["terminal"] for f in p["faults"]) for p in players]
    eligible = [p["score"] for p, forfeited in zip(players, forfeits) if not forfeited]
    for player, forfeited in zip(players, forfeits):
        score = player["score"]
        wins = len(players) - len(eligible) + sum(other < score for other in eligible)
        ties = eligible.count(score) - 1
        player.update(
            forfeited=forfeited,
            competition_score=0.0 if forfeited else 100 * (wins + ties / 2) / (len(players) - 1),
            competition_rank=(1 + (len(eligible) if forfeited else sum(other > score for other in eligible))
                              if eligible else None),
        )


def paired_slot(match_id, entrants, slot):
    pair, leg = match_id.rsplit("-", 1)
    if len(entrants) != 2 or len(slot) != 2 or leg not in ("0", "1"):
        raise ValueError("invalid mirrored CPU assignment")
    first = int(sha256(pair.encode())[:8], 16) % 2
    order = sorted(entrants)
    return tuple(slot[first ^ int(leg) ^ order.index(name)] for name in entrants)


def play_official(match, slot, *, record=False, timings=None, pair_leg=None, record_meter=False):
    if match.limits != WALL_LIMITS:
        raise ValueError("formal mode uses fixed wall-clock limits")
    if len(slot) < len(match.players):
        raise ValueError("not enough calibrated cores for the match")
    mask = referee_mask(host())
    if any(mask & (1 << core) for core, _ in slot):
        raise InfrastructureFailure("referee and contestant CPU sets overlap")
    # Rotate assignments across the frozen match IDs to spread residual same-class differences.
    if pair_leg is not None:
        slot = paired_slot(pair_leg, [p.id for p in match.players], slot)
    else:
        offset = int(sha256(match.id.encode())[:8], 16) % len(slot)
        slot = slot[offset:] + slot[:offset]

    def session(artifact, directory, seat):
        core, rate = slot[seat]
        # Fresh worker threads do not inherit the judge thread's restricted CPU mask.
        with thread_affinity(mask):
            return WindowsBot(artifact, directory, core, rate, host_mask=mask, record_meter=record_meter)

    with thread_affinity(mask):
        result, replay = play(match, record, session_factory=session, execution=EXECUTION, timings=timings,
                              parallel_seats=len(match.players) == 2)
    result["resource_policy"] = dict(
        cpu_step_ms=STEP_CPU_MS, cpu_init_ms=INIT_CPU_MS, memory_mib=MEMORY_MIB,
        hard_step_ms=HARD_STEP_MS, game_excess_ms=GAME_EXCESS_MS, timeout_limit=FORMAL_TIMEOUT_LIMIT, accounting="calibrated-process-cycles-v1",
    )
    apply_forfeits(result)
    return result, replay


def main():
    import argparse
    from pathlib import Path

    from ai_arena.__main__ import _player
    from ai_arena.data import encode, publish_replay
    from ai_arena.referee import Match
    from ai_arena.registry import load_game
    from cpu_policy import Calibration

    parser = argparse.ArgumentParser(description="Run one Solo match with formal Windows resource limits.")
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--map", required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--hero", type=int, choices=range(5), default=0)
    parser.add_argument("--kit", type=int, choices=range(4), default=0)
    parser.add_argument("--bot", action="append", required=True, metavar="ID=PATH")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay is not None and args.replay.exists():
        parser.error(f"replay already exists: {args.replay}")
    players = tuple(map(_player, args.bot))
    slot, = Calibration(args.calibration).slots(len(players), 1)
    match = Match(load_game("brawl_solo", ["adapter"]), args.map, args.seed, players,
                  setup=dict(hero=args.hero, kit=args.kit, spawn_indices=[0, 1]))
    result, replay = play_official(match, slot, record=args.replay is not None)
    if replay is not None:
        publish_replay(args.replay, replay)
    print(encode(result))
