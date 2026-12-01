"""Non-enforcing diagnostics for trusted local Solo tests."""

from math import ceil
import os
from statistics import mean
from subprocess import TimeoutExpired

import arena
from ai_arena.runner import BotFault, LocalBot

if os.name == "nt":
    import ctypes as C
    from ctypes import wintypes as W
    from windows_seat import K, P, SIZE, api, cpu_ms

    class Memory(C.Structure):
        _fields_ = [("size", W.DWORD), ("faults", W.DWORD), *(
            (key, SIZE) for key in ("peak_working", "working", "peak_paged", "paged",
                                    "peak_nonpaged", "nonpaged", "commit", "peak_commit")
        )]

    query_memory = api(K, "K32GetProcessMemoryInfo", W.BOOL, P, P, W.DWORD)


class MeasuredLocalBot(LocalBot):
    def __init__(self, artifact, directory, seat):
        self.init_wall = self.init_cpu = self.peak_commit = self.exit_code = self.total_cpu = None
        self.previous_cpu = 0
        self.cpu_steps = []
        super().__init__(artifact, directory)

    def sample_reply(self):
        if os.name == "nt":
            try:
                return cpu_ms(self.process._handle)
            except OSError:
                pass
        return None

    def check_reply(self, sample, wall_ms):
        if self.init_wall is None:
            self.init_cpu = sample
            self.init_wall = wall_ms
        elif sample is not None:
            self.cpu_steps.append(sample - self.previous_cpu)
        if sample is not None:
            self.previous_cpu = sample

    def exited_fault(self):
        try:
            self.exit_code = self.process.wait(timeout=0.01)
        except TimeoutExpired:
            return BotFault("pipe_closed")
        return BotFault("exited" if self.exit_code == 0 else "crash")

    def stop(self):
        if os.name == "nt":
            counters = Memory(C.sizeof(Memory))
            if query_memory(self.process._handle, C.byref(counters), counters.size):
                self.peak_commit = max(self.peak_commit or 0, counters.peak_commit)
        super().stop()

    def close(self):
        super().close()
        self.total_cpu = self.sample_reply()

    def diagnostics(self):
        samples = sorted(self.cpu_steps)
        return dict(
            accounting="windows-process-times-approximate" if os.name == "nt" else "unavailable",
            init_wall_ms=self.init_wall, init_cpu_ms=self.init_cpu, cpu_samples=len(samples),
            cpu_mean_ms=mean(samples) if samples else None, cpu_p95_ms=samples[ceil(.95 * len(samples)) - 1]
            if samples else None, cpu_max_ms=samples[-1] if samples else None,
            peak_commit_bytes=self.peak_commit, process_cpu_ms=self.total_cpu, exit_code=self.exit_code,
        )
