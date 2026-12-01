"""Organizer authority and authenticated device exchange."""

from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
import ssl
from time import monotonic, sleep, time
from uuid import uuid4

from .common import (CONTROL_GRACE, MAX_BODY, captured, database, digest, encode, read, save,
                     seat_id, sign, utc, validate_capture, verify, write)


def audit(state, action, seat=None, **details):
    state["audit"].append({"utc": utc(time()), "action": action, "seat": seat, **details})


@contextmanager
def state_at(root, edit=False):
    path = root / "event.sqlite"
    if not path.is_file():
        raise ValueError("event does not exist")
    with database(path, edit) as db:
        state = json.loads(db.execute("SELECT state FROM event").fetchone()[0])
        yield state
        if edit:
            db.execute("UPDATE event SET state=?", (encode(state),))


def create(root, kit, duration, rehearsal):
    if duration < 1:
        raise ValueError("development time must be positive")
    info = {"id": uuid4().hex, "rehearsal": rehearsal, "duration": duration,
            "kit_sha256": digest(kit.read_bytes()), "members": {}, "audit": []}
    root.mkdir(parents=True)
    save(root / "player-kit.zip", kit.read_bytes())
    audit(info, "create")
    with database(root / "event.sqlite", True) as db:
        db.execute("CREATE TABLE event (state BLOB NOT NULL)")
        db.execute("INSERT INTO event VALUES (?)", (encode(info),))
    return dict(event=info["id"], kit_sha256=info["kit_sha256"])


def add(root, seat, name, batch, inventory):
    seat_id(seat)
    required = {"device", "client", "model", "quota", "tools", "compiler", "resources", "test_concurrency", "isolation"}
    if not isinstance(inventory, dict) or any(not inventory.get(key) for key in required):
        raise ValueError(f"inventory needs: {', '.join(sorted(required))}")
    with state_at(root, True) as s:
        if s.get("commitment") or seat in s["members"]:
            raise ValueError("roster is frozen or seat already exists")
        if not name.strip() or not batch.strip():
            raise ValueError("controller name and batch are required")
        s["members"][seat] = dict(name=name, batch=batch, inventory=inventory,
                                  key=secrets.token_hex(32), status="waiting", seq=0, uploaded=0)
        audit(s, "add", seat, batch=batch)


def provision(root, seat, output):
    with state_at(root) as s:
        player = s["members"][seat]
        payload = {"event": s["id"], "seat": seat, "kit_sha256": s["kit_sha256"],
                   "rehearsal": s["rehearsal"], "key": player["key"]}
        with output.open("xb") as f:
            f.write(encode(payload))


def remaining(p, now_wall, now_mono):
    if p["status"] != "running":
        return p.get("remaining") if p["status"] in ("waiting", "ready", "paused") else 0
    elapsed = now_mono - p["anchor_mono"]
    wall_elapsed = now_wall - p["anchor_wall"]
    if elapsed < 0 or abs(elapsed - wall_elapsed) > CONTROL_GRACE:
        raise ValueError("host clock discontinuity; reconcile against device records")
    return max(0.0, p["remaining"] - elapsed)


def control(root, seat, action, seconds=None, reason=None):
    with state_at(root, True) as s:
        p = s["members"][seat]
        if "commitment" not in s or p["seq"] != p.get("applied"):
            raise ValueError("freeze the event and wait for the prior device acknowledgement")
        now, tick = time(), monotonic()
        current = remaining(p, now, tick)
        old = p["status"]
        allowed = {"start": {"ready"}, "pause": {"running"}, "resume": {"paused"},
                   "extra": {"paused", "running"}, "finish": {"paused", "running"}}
        if old not in allowed[action] or (old == "running" and current <= 0):
            raise ValueError("action is unavailable in this state or the deadline has passed")
        if action in ("extra", "pause", "finish") and not (reason or "").strip():
            raise ValueError("a written reason is required")
        status = {"start": "running", "pause": "paused", "resume": "running",
                  "finish": "ended"}.get(action, old)
        if action == "start":
            current = s["duration"]
        if action == "extra":
            if not seconds or seconds < 1:
                raise ValueError("extra time must be positive")
            current += seconds
            p["extra"] = p.get("extra", 0) + seconds
        p["seq"] += 1
        deadline = now + current if status == "running" else None
        cmd = dict(event=s["id"], seat=seat, seq=p["seq"], action=action, status=status,
                   issued=now, issued_utc=utc(now), deadline=deadline, remaining=current,
                   extra=p.get("extra", 0), reason=reason, commitment=s["commitment"])
        p.update(command=cmd, status=status, remaining=current, anchor_mono=tick, anchor_wall=now)
        audit(s, action, seat, seq=p["seq"], issued_utc=utc(now), deadline_utc=utc(deadline) if deadline else None,
              remaining_seconds=current, seconds=seconds, reason=reason)
    return cmd


def store_submission(root, p, bundle):
    data = validate_capture(bundle)
    manifest = bundle["manifest"]
    fingerprint = digest(encode(manifest))
    path = root / "submissions" / manifest["seat"] / fingerprint
    path.mkdir(parents=True, exist_ok=True)
    for name, content in data.items():
        save(path / name, content)
    write(path / "manifest.json", manifest)
    p.update(submission=fingerprint, submission_status="received" if "player.cpp" in data else "missing")


def exchange(root, packet):
    seat = seat_id(packet["data"]["seat"])
    with state_at(root, True) as s:
        p = s["members"][seat]
        msg = verify(p["key"], packet)
        if p.get("manual"):
            raise ValueError("this seat uses human-operated collection")
        if msg["event"] != s["id"] or msg["kit_sha256"] != s["kit_sha256"]:
            raise ValueError("device provision does not match the event")
        if p.get("device") not in (None, msg["device"]):
            raise ValueError("another device already owns the seat")
        e = msg.get("event_record")
        if e and e["number"] > p["uploaded"]:
            if e["number"] != p["uploaded"] + 1 or not 0 <= e["seq"] <= p["seq"]:
                raise ValueError("unexpected device event sequence")
            p["device"] = msg["device"]
            kind = e["kind"]
            if kind == "ready" and p["status"] == "waiting":
                p.update(status="ready", applied=0)
            elif kind == "applied" and e["seq"] == p["seq"]:
                p["applied"] = e["seq"]
            elif kind in ("sealed", "review"):
                if p["status"] not in ("received", "missing", "forfeit"):
                    if kind == "sealed":
                        bundle = e["bundle"]
                        m = bundle["manifest"]
                        if (m["event"], m["seat"], m["kit_sha256"], m["commitment"], m["device"], m["seq"]) != (
                            s["id"], seat, s["kit_sha256"], s["commitment"], msg["device"], e["seq"]
                        ):
                            raise ValueError("submission does not match the seat and frozen event")
                        store_submission(root, p, bundle)
                        p["status"] = p["submission_status"]
                    else:
                        p["status"] = "review"
                    p["applied"] = p["seq"]
            elif kind != "applied":
                raise ValueError("unexpected device event")
            p["uploaded"] = e["number"]
            audit(s, kind, seat, device=msg["device"],
                  record={k: v for k, v in e.items() if k != "bundle"})
        return sign(p["key"], dict(event=s["id"], seat=seat, nonce=msg["nonce"], uploaded=p["uploaded"],
                                   command=p.get("command")))


def manual(root, seat, work, reason):
    if not reason.strip() or not work.is_dir():
        raise ValueError("provide an independently frozen snapshot directory and evidence")
    with state_at(root, True) as s:
        p = s["members"][seat]
        if "commitment" not in s or not p["seq"] or p["status"] in ("received", "forfeit", "missing"):
            raise ValueError("manual collection requires a started seat with no accepted submission")
        if p["status"] == "running" and remaining(p, time(), monotonic()) > 0:
            raise ValueError("close the development window before manual collection")
        if (root / "results.sqlite").exists():
            raise ValueError("evaluation has already started")
        bundle = captured(work, dict(event=s["id"], seat=seat, kit_sha256=s["kit_sha256"],
                                     commitment=s["commitment"], seq=p["seq"], device=p.get("device")),
                          dict(mode="manual", reason=reason, captured_utc=utc(time())))
        store_submission(root, p, bundle)
        p["status"] = p["submission_status"]
        audit(s, "manual_collection", seat, reason=reason, submission=p["submission"])


def manual_control(root, seat, action, reason):
    if not reason.strip():
        raise ValueError("a trusted operator and evidence must be recorded")
    with state_at(root, True) as s:
        p = s["members"][seat]
        if action == "manual-ready":
            if p["status"] != "waiting":
                raise ValueError("manual mode must be declared before the device is registered")
            p.update(manual=True, status="ready", applied=0)
        else:
            if not p.get("manual") or not p["seq"] or p["applied"] == p["seq"]:
                raise ValueError("no manual seat command is awaiting operator acknowledgement")
            p["applied"] = p["seq"]
        audit(s, action, seat, seq=p["seq"], reason=reason)


def status(root, db=None):
    with state_at(root) as s:
        now, tick = time(), monotonic()
        seats = {}
        for seat, p in s["members"].items():
            data = {k: p[k] for k in ("name", "batch", "status", "seq") if k in p}
            try:
                data["remaining_seconds"] = remaining(p, now, tick)
            except ValueError:
                data["clock_review_required"] = True
            if p["status"] == "running" and data.get("remaining_seconds") == 0:
                data["status"] = "awaiting_cutoff_receipt"
            data.update(applied=p.get("applied"), build=p.get("build"), submission=p.get("submission"),
                        mode="manual" if p.get("manual") else "managed")
            seats[seat] = data
        info = dict(event=s["id"], commitment=s.get("commitment"),
                    games=s.get("games"), seats=seats)
    db = db or root / "results.sqlite"
    if db.is_file():
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='games'").fetchone():
                info["completed_games"] = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
                info["evaluation_incidents"] = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    return info


def serve(root, bind, port, certificate, private_key):
    if not certificate and bind not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("non-loopback device exchange requires TLS")
    if bool(certificate) != bool(private_key):
        raise ValueError("supply both TLS certificate and key")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.connection.settimeout(3)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.path != "/device" or not 0 < size <= MAX_BODY:
                    raise ValueError("invalid request")
                body = encode(exchange(root, json.loads(self.rfile.read(size))))
                code = 200
            except (ValueError, TypeError, KeyError, OverflowError):
                code, body = 400, b'{"error":"device request rejected"}'
            except (OSError, sqlite3.Error):
                code, body = 503, b'{"error":"device exchange unavailable"}'
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer((bind, port), Handler) as http:
        if certificate:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(certificate, private_key)
            http.socket = tls.wrap_socket(http.socket, server_side=True)
        http.serve_forever()


def serve_files(root, transport):
    """Relay via organizer-controlled per-seat folders on a trusted transport."""
    seen = {}
    while True:
        with state_at(root) as s:
            seats = list(s["members"])
        for seat in seats:
            folder = transport / seat
            try:
                request = folder / "request.json"
                with request.open("rb") as stream:
                    raw = stream.read(MAX_BODY + 1)
                if len(raw) > MAX_BODY:
                    continue
                packet = json.loads(raw)
                msg = packet["data"]
                if msg["seat"] != seat or seen.get(seat) == msg["nonce"]:
                    continue
                reply = exchange(root, packet)
                write(folder / "reply.json", reply)
                seen[seat] = msg["nonce"]
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
                continue
        sleep(.1)
