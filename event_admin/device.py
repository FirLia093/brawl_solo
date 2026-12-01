"""Trusted local watchdog. Network I/O runs separately from the cutoff loop."""

import json
from pathlib import Path
from queue import Empty, Queue
import secrets
import ssl
import subprocess
from threading import Event, Thread
from time import monotonic, sleep, time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import ZipFile

from .common import CONTROL_GRACE, MAX_BODY, captured, database, digest, encode, read, seat_id, sign, utc, verify, write


def initialize(root, provision, kit, workspace, gate):
    config = read(provision)
    seat_id(config["seat"])
    workspace = workspace.resolve()
    root = root.resolve()
    if workspace == root or workspace in root.parents or root in workspace.parents:
        raise ValueError("trusted agent storage and contestant workspace must be separate")
    if not config["rehearsal"] and gate is None:
        raise ValueError("a preconfigured Hyper-V + SMB gate is required for automatic formal collection")
    if digest(kit.read_bytes()) != config["kit_sha256"]:
        raise ValueError("player package checksum mismatch")
    if workspace.is_symlink() or (workspace.exists() and (not workspace.is_dir() or any(workspace.iterdir()))):
        raise ValueError("workspace must be a new or empty operator-provisioned directory")
    root.mkdir(parents=True)
    workspace.mkdir(parents=True, exist_ok=True)
    config.update(device=secrets.token_hex(12), workspace=str(workspace), gate=read(gate) if gate else None,
                  sealed_path=str(root / "sealed.json"))
    # Verify and close the OS gate before exposing the package.
    run_gate(config, "freeze")
    with ZipFile(kit) as archive:
        for item in archive.infolist():
            path = (workspace / item.filename).resolve()
            if workspace not in path.parents or item.filename.endswith("/") or ":" in item.filename:
                raise ValueError("unexpected package entry")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as f:
                f.write(archive.read(item))
    write(root / "device.json", config)
    state = dict(status="ready", seq=0, number=0, outbox=[])
    emit(state, "ready", mode=mode(config))
    write(root / "state.json", state)
    return {"device": config["device"], "workspace": str(workspace), "mode": mode(config)}


def mode(config):
    return "hyper-v-smb" if config["gate"] else "simulation"


def run_gate(config, action):
    if not config["gate"]:
        if config["rehearsal"]:
            return
        raise ValueError("formal access gate missing")
    gate = config["gate"]
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
               str(Path(__file__).with_name("hyperv_gate.ps1")),
               "-Action", action, "-VmId", gate["vm_id"], "-Share", gate["share"],
               "-Account", gate["account"], "-Workspace", config["workspace"]]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
    if result.returncode:
        raise RuntimeError(result.stdout.decode(errors="replace")[-800:])


def emit(state, kind, **fields):
    state["number"] += 1
    state["outbox"].append(dict(number=state["number"], seq=state["seq"], kind=kind, utc=utc(time()), **fields))


def mirror(config, state):
    workspace = Path(config["workspace"])
    start = state.get("start")
    status = state["status"] if state["status"] in ("running", "paused") else ("finished" if start else "waiting")
    paused_at = state.get("pause", state.get("anchor")) if status == "paused" else None
    deadline = state.get("deadline")
    if start and not deadline:
        deadline = max(state.get("anchor", start) + state.get("remaining", 0), start + .001)
    data = dict(version=1, stage="第一期 Solo", status=status, start=utc(start) if start else None,
                deadline=utc(deadline) if deadline else None, paused_at=utc(paused_at) if paused_at else None,
                ended_at=utc(time()) if status == "finished" else None,
                paused_seconds=max(0, state.get("paused_total", 0)), extra_seconds=state.get("extra", 0))
    try:
        # Replace the display atomically without following a contestant-controlled target.
        write(workspace / "clock.json", data)
    except OSError:
        pass


def freeze(config, state, reason, target, *, recovery=False):
    failure = None
    try:
        run_gate(config, "freeze")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        failure = str(exc)[:850]
    tick, wall = monotonic(), time()
    late = max(0, tick - target) if target is not None else None
    details = dict(reason=reason, mode=mode(config), freeze_utc=utc(wall), cutoff_lag_seconds=late,
                   lease_deadline_utc=utc(state["deadline"]) if state.get("deadline") else None,
                   gate_failure=failure)
    lease_start = state.get("lease_received_mono")
    wall_start = state.get("lease_received_wall")
    drift = lease_start is not None and abs((tick - lease_start) - (wall - wall_start)) > CONTROL_GRACE
    if failure or recovery or drift or (late is not None and late > CONTROL_GRACE):
        state["status"] = "review"
        emit(state, "review", **details, clock_discontinuity=drift)
    elif reason == "pause":
        state["status"] = "paused"
        emit(state, "applied", **details)
    else:
        binding = {k: config[k] for k in ("event", "seat", "kit_sha256", "device")}
        binding.update(commitment=state["commitment"], seq=state["seq"])
        bundle = captured(Path(config["workspace"]), binding, details)
        write(Path(config["sealed_path"]), bundle)
        state["status"] = "sealed"
        emit(state, "sealed", **details, bundle=bundle)


def process_command(config, state, path, cmd):
    if cmd["seq"] != state["seq"] + 1 or state["status"] in ("sealed", "review"):
        return
    action = cmd["action"]
    received_wall, received_tick = time(), monotonic()
    age = received_wall - cmd["issued"]
    state.update(seq=cmd["seq"], commitment=cmd["commitment"], extra=cmd["extra"],
                 remaining=cmd["remaining"], anchor=cmd["issued"], pending=True)
    if action == "start":
        state["start"] = cmd["issued"]
    if action == "pause":
        state["pause"] = cmd["issued"]
    if action == "resume":
        state["paused_total"] = state.get("paused_total", 0) + cmd["issued"] - state["pause"]
    write(path, state)
    if abs(age) > CONTROL_GRACE:
        freeze(config, state, "late command or clock offset", None, recovery=True)
    elif action in ("pause", "finish"):
        freeze(config, state, action, received_tick - max(0, age))
    elif cmd["status"] == "running":
        state.update(deadline=cmd["deadline"],
                     due=received_tick + min(cmd["remaining"], cmd["deadline"] - received_wall),
                     lease_received_wall=received_wall, lease_received_mono=received_tick)
        try:
            if action in ("start", "resume"):
                run_gate(config, "thaw")
            if action in ("start", "resume") and monotonic() - received_tick + max(0, age) > CONTROL_GRACE:
                raise RuntimeError("write gate opened outside the accepted control window")
            state["status"] = "running"
            emit(state, "applied", action=action, remaining_seconds=cmd["remaining"],
                 deadline_utc=utc(cmd["deadline"]))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            freeze(config, state, "failed to open gate on time", None, recovery=True)
    else:
        # An extension while paused changes the allowance without opening the gate.
        state["deadline"] = state["pause"] + cmd["remaining"]
        emit(state, "applied", action=action, remaining_seconds=cmd["remaining"])
    state["pending"] = False
    write(path, state)
    mirror(config, state)


def sync_agent(config, path, url, cafile, transport, updates, stopped):
    context = ssl.create_default_context(cafile=str(cafile) if cafile else None)
    while not stopped.is_set():
        try:
            state = read(path)
            nonce = secrets.token_hex(16)
            payload = {k: config[k] for k in ("event", "seat", "kit_sha256", "device")}
            payload.update(nonce=nonce, event_record=state["outbox"][0] if state["outbox"] else None)
            packet = sign(config["key"], payload)
            if transport:
                write(transport / "request.json", packet)
                for _ in range(8):
                    stopped.wait(.1)
                    try:
                        with (transport / "reply.json").open("rb") as f:
                            candidate = verify(config["key"], json.loads(f.read(MAX_BODY)))
                        if candidate["nonce"] == nonce:
                            break
                    except FileNotFoundError:
                        continue
                else:
                    continue
                reply = candidate
            else:
                request = Request(url, encode(packet), {"Content-Type": "application/json"})
                with urlopen(request, timeout=2, context=context) as response:
                    reply = verify(config["key"], json.loads(response.read(MAX_BODY)))
            if (reply["nonce"], reply["event"], reply["seat"]) != (nonce, config["event"], config["seat"]):
                raise ValueError("misrouted or stale host reply")
            try:
                updates.get_nowait()
            except Empty:
                pass
            updates.put_nowait(reply)
        except (OSError, ValueError, KeyError, URLError):
            pass
        stopped.wait(.2)


def watch(root, url=None, cafile=None, transport=None):
    config = read(root / "device.json")
    if bool(url) == bool(transport):
        raise ValueError("specify exactly one exchange URL or trusted transfer directory")
    if url:
        parsed = urlsplit(url)
        if parsed.scheme != "https" and not (config["rehearsal"] and parsed.scheme == "http"
                                               and parsed.hostname in ("localhost", "127.0.0.1")):
            raise ValueError("device exchange requires HTTPS except local rehearsals")
        url = url.rstrip("/") + "/device"
    if transport:
        if not transport.is_dir():
            raise ValueError("provision an existing trusted per-seat transfer directory")
    path = root / "state.json"
    updates, stopped = Queue(maxsize=1), Event()
    with database(root / "watchdog.lock", True):
        state = read(path)
        if state["status"] == "running" or state.get("pending"):
            freeze(config, state, "watchdog restarted during active lease", None, recovery=True)
            state["pending"] = False
            write(path, state)
            mirror(config, state)
        worker = Thread(target=sync_agent, args=(config, path, url, cafile, transport, updates, stopped),
                        daemon=True)
        worker.start()
        try:
            while True:
                tick = monotonic()
                if state["status"] == "running" and tick >= state["due"]:
                    freeze(config, state, "deadline", state["due"])
                    write(path, state)
                    mirror(config, state)
                try:
                    reply = updates.get_nowait()
                except Empty:
                    sleep(.05)
                    continue
                left = [entry for entry in state["outbox"] if entry["number"] > reply["uploaded"]]
                if len(left) != len(state["outbox"]):
                    state["outbox"] = left
                    write(path, state)
                if reply["command"]:
                    process_command(config, state, path, reply["command"])
        finally:
            stopped.set()
            if state["status"] == "running" or state.get("pending"):
                freeze(config, state, "watchdog stopped during active lease", None, recovery=True)
                state["pending"] = False
                write(path, state)
                mirror(config, state)
