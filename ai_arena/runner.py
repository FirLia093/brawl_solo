from __future__ import annotations

import errno
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .data import sha256
from .protocol import LINE_LIMIT

STDERR_TAIL = 8192


class BotFault(Exception):
    def __init__(self, code: str, *, terminal: bool = True):
        super().__init__(code)
        self.code = code
        self.terminal = terminal


@dataclass(frozen=True)
class Artifact:
    kind: str
    content: bytes
    digest: str

    @classmethod
    def read(cls, path: Path) -> Artifact:
        if path.suffix.lower() in {".cmd", ".bat"}:
            raise ValueError("shell scripts are not supported as bot executables")
        if path.suffix.lower() in {".cpp", ".cc", ".cxx"}:
            raise ValueError("compile the C++ source with the build command first")
        kind = "python" if path.suffix.lower() == ".py" else "native"
        content = path.read_bytes()
        return cls(kind, content, sha256(content))


class PipeBot:
    """Bounded pipe transport shared by trusted and isolated processes."""

    def __init__(self, process):
        self.stdout = queue.Queue(maxsize=2)
        self.stdin = queue.Queue(maxsize=1)
        # Only the referee supplies requests. Keep one outstanding writer notification,
        # and keep untrusted stdout on the independent bounded queue.
        self.offered = queue.SimpleQueue()
        self.pending_write = False
        self.writer_closed = threading.Event()
        self.overflow = threading.Event()
        self.stderr_tail = b""
        self.process = process
        self.read_error = None
        self.threads = [
            threading.Thread(target=self.run_worker, args=(worker,), daemon=True)
            for worker in (self._write, self._read, self._drain_stderr)
        ]
        for thread in self.threads:
            thread.start()

    def run_worker(self, worker):
        worker()

    def _write(self):
        stream = self.process.stdin
        trace = getattr(self, "transport_trace", None)
        try:
            while (message := self.stdin.get()) is not None:
                start = time.perf_counter()
                self.offered.put_nowait(start)
                if trace is not None:
                    trace["write_start"].append(start)
                stream.write(message)
                stream.flush()
                if trace is not None:
                    trace["flushed"].append(time.perf_counter())
        except (OSError, ValueError):
            pass
        finally:
            self.writer_closed.set()

    def _read(self):
        stream = self.process.stdout
        trace = getattr(self, "transport_trace", None)
        try:
            while True:
                line = stream.readline(LINE_LIMIT + 1)
                arrival = time.perf_counter()
                sample = self.sample_reply() if line else None
                if trace is not None and line:
                    trace["read_and_sampled"].append([arrival, time.perf_counter()])
                self.stdout.put_nowait((arrival, line, sample))
                if not line or len(line) > LINE_LIMIT:
                    return
        except queue.Full:
            self.overflow.set()
        except (OSError, ValueError):
            return
        except Exception as exc:
            self.read_error = exc
            try:
                self.stdout.put_nowait((time.perf_counter(), b"", None))
            except queue.Full:
                pass

    def sample_reply(self):
        return None

    def check_reply(self, sample, wall_ms):
        pass

    def exited_fault(self):
        return BotFault("exited")

    def diagnostics(self):
        return {}

    def _drain_stderr(self):
        try:
            while chunk := self.process.stderr.read1(STDERR_TAIL):
                self.stderr_tail = (self.stderr_tail + chunk)[-STDERR_TAIL:]
        except (OSError, ValueError):
            pass

    def send(self, data: bytes):
        if self.pending_write:
            raise RuntimeError("another request is outstanding")
        self.pending_write = True
        trace = getattr(self, "transport_trace", None)
        if trace is not None:
            trace["enqueued"].append(time.perf_counter())
        self.stdin.put_nowait(data)

    def receive(self, started: float, deadline: float) -> str:
        budget = deadline - started
        try:
            started = self.offered.get(timeout=max(0, deadline - time.perf_counter()))
        except queue.Empty:
            if self.read_error is not None:
                raise self.read_error
            if self.writer_closed.is_set() or self.process.poll() is not None:
                raise self.exited_fault()
            raise RuntimeError("referee did not dispatch the request within the host deadline") from None
        self.pending_write = False
        if started > deadline:
            raise RuntimeError("referee dispatched the request after the host deadline")
        deadline = started + budget
        try:
            arrival, line, sample = self.stdout.get(timeout=max(0, deadline - time.perf_counter()))
        except queue.Empty:
            if self.read_error is not None:
                raise self.read_error
            raise BotFault("timeout") from None
        if self.read_error is not None:
            raise self.read_error
        if self.overflow.is_set():
            raise BotFault("unsolicited_output")
        if arrival > deadline:
            raise BotFault("timeout")
        if not line:
            raise self.exited_fault()
        if arrival < started:
            raise BotFault("unsolicited_output")
        if len(line) > LINE_LIMIT:
            raise BotFault("output_limit")
        if not line.endswith(b"\n"):
            raise BotFault("protocol")
        try:
            decoded = line.decode("utf-8").removesuffix("\n").removesuffix("\r")
        except UnicodeError:
            raise BotFault("protocol") from None
        try:
            self.check_reply(sample, (arrival - started) * 1000)
        except BotFault as fault:
            fault.reply = decoded
            raise
        return decoded

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()

    def close(self):
        self.stop()
        self.process.wait()
        try:
            self.stdin.get_nowait()
        except queue.Empty:
            pass
        self.stdin.put_nowait(None)
        for thread in self.threads:
            thread.join()
        try:
            self.process.stdin.close()
        except OSError as exc:
            # Buffered stdin can flush again after an early bot exit. Windows may
            # report the broken pipe as EINVAL.
            if exc.errno != errno.EPIPE and not (os.name == "nt" and exc.errno == errno.EINVAL):
                raise
        finally:
            self.process.stdout.close()
            self.process.stderr.close()


class LocalBot(PipeBot):
    """Bot pipes for trusted local experiments."""

    def __init__(self, artifact: Artifact, directory: Path):
        filename = "bot.py" if artifact.kind == "python" else ("bot.exe" if os.name == "nt" else "bot")
        executable = directory / filename
        executable.write_bytes(artifact.content)
        executable.chmod(0o700)
        command = [str(executable)]
        if artifact.kind == "python":
            command = [sys.executable, "-I", "-u", "-X", "utf8", *command]
        env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR") if key in os.environ}
        env.update(TMP=str(directory), TEMP=str(directory), TMPDIR=str(directory))
        super().__init__(subprocess.Popen(
            command, cwd=directory, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ))
