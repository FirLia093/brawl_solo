"""Phase-one Solo organizer CLI. Run from the trusted brawl_solo copy."""

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from zipfile import BadZipFile

from . import control, device
from .common import read


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="cmd", required=True)

    def add(name, *paths):
        p = subs.add_parser(name)
        for path in paths:
            p.add_argument(path, type=Path)
        return p

    p = add("create", "root", "kit")
    p.add_argument("--seconds", type=int, default=5400)
    p.add_argument("--rehearsal", action="store_true")
    p = add("add", "root")
    p.add_argument("seat")
    p.add_argument("--name", required=True)
    p.add_argument("--batch", required=True)
    p.add_argument("--inventory", required=True, type=Path)
    p = add("provision", "root", "output")
    p.add_argument("--seat", required=True)
    p = add("freeze", "root", "confirmation")
    p.add_argument("--calibration", type=Path)
    p = add("serve", "root")
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--certificate", type=Path)
    p.add_argument("--private-key", type=Path)
    add("serve-files", "root", "transport")
    p = add("device-init", "root", "provision", "kit", "workspace")
    p.add_argument("--gate", type=Path)
    p = add("device-watch", "root")
    p.add_argument("url", nargs="?")
    p.add_argument("--ca", type=Path)
    p.add_argument("--transport", type=Path)
    for name in ("start", "pause", "resume", "extra", "finish", "fault", "manual-ready", "manual-ack", "manual-collect", "forfeit",
                 "build-export", "build-import"):
        p = add(name, "root")
        p.add_argument("seat")
        if name in ("pause", "extra", "finish", "fault", "manual-ready", "manual-ack", "manual-collect", "forfeit"):
            p.add_argument("--reason", required=True)
        if name == "extra":
            p.add_argument("--seconds", type=int, required=True)
        if name in ("manual-collect", "build-export", "build-import"):
            p.add_argument("file", type=Path)
    p = add("build-worker", "job", "output")
    p.add_argument("--isolated-vm", action="store_true")
    add("dispatch-nodes", "root", "output")
    p = add("run-node", "folder", "db")
    p.add_argument("--ticket-sha256", required=True)
    p.add_argument("--limit", type=int)
    p = add("merge-nodes", "root", "output")
    p.add_argument("--part", nargs=2, metavar=("DB", "RECEIPT"), action="append", required=True)
    p = add("evaluate", "root")
    p.add_argument("--limit", type=int)
    p.add_argument("--db", type=Path)
    p = add("publish", "root", "output")
    p.add_argument("--db", type=Path)
    add("recompute", "release", "output")
    add("verify-publication", "release", "commitment").add_argument("--inventory-sha256", required=True)
    add("map-audit", "checkout")
    add("status", "root").add_argument("--db", type=Path)
    add("audit", "root")
    return cli


def dispatch(a):
    if a.cmd == "create":
        return control.create(a.root, a.kit, a.seconds, a.rehearsal)
    if a.cmd == "add":
        return control.add(a.root, a.seat, a.name, a.batch, read(a.inventory))
    if a.cmd == "provision":
        return control.provision(a.root, a.seat, a.output)
    if a.cmd == "serve":
        return control.serve(a.root, a.bind, a.port, a.certificate, a.private_key)
    if a.cmd == "serve-files":
        return control.serve_files(a.root, a.transport)
    if a.cmd == "device-init":
        return device.initialize(a.root, a.provision, a.kit, a.workspace, a.gate)
    if a.cmd == "device-watch":
        return device.watch(a.root, a.url, a.ca, a.transport)
    if a.cmd in ("start", "pause", "resume", "extra", "finish"):
        info = control.control(a.root, a.seat, a.cmd, getattr(a, "seconds", None), getattr(a, "reason", None))
        return {k: v for k, v in info.items() if k not in ("issued", "deadline")}
    if a.cmd == "manual-collect":
        return control.manual(a.root, a.seat, a.file, a.reason)
    if a.cmd in ("manual-ready", "manual-ack"):
        return control.manual_control(a.root, a.seat, a.cmd, a.reason)
    if a.cmd in ("audit", "fault"):
        with control.state_at(a.root, edit=a.cmd == "fault") as s:
            if a.cmd == "audit":
                return s["audit"]
            if a.seat not in s["members"] and a.seat != "event":
                raise ValueError("use a registered seat or the literal event")
            return control.audit(s, "fault", a.seat, reason=a.reason)
    if a.cmd == "status":
        return control.status(a.root, a.db)
    if a.cmd in ("freeze", "map-audit"):
        from . import freeze
        if a.cmd == "map-audit":
            return freeze.map_audit(a.checkout)
        return freeze.freeze_event(a.root, a.confirmation, a.calibration)
    if a.cmd in ("build-export", "build-import", "build-worker", "forfeit"):
        from . import compile as builder
        if a.cmd == "build-worker":
            return builder.worker(a.job, a.output, a.isolated_vm)
        if a.cmd == "forfeit":
            return builder.forfeit(a.root, a.seat, a.reason)
        if a.cmd == "build-export":
            return builder.export_build(a.root, a.seat, a.file)
        return builder.import_build(a.root, a.seat, a.file)
    if a.cmd in ("dispatch-nodes", "run-node", "merge-nodes"):
        from . import fleet
        if a.cmd == "dispatch-nodes":
            return fleet.dispatch(a.root, a.output)
        if a.cmd == "run-node":
            return fleet.evaluate(a.folder, a.db, a.ticket_sha256, a.limit)
        return fleet.merge(a.root, a.output, a.part)
    from . import results
    if a.cmd == "evaluate":
        return results.evaluate(a.root, a.limit, a.db)
    if a.cmd == "publish":
        return results.publish(a.root, a.output, a.db)
    if a.cmd == "verify-publication":
        return results.verify_publication(a.release, a.commitment, a.inventory_sha256)
    return {"matches": results.recompute(a.release, a.output)["matches"], "file": str(a.output)}


def main():
    cli = parser()
    args = cli.parse_args()
    try:
        result = dispatch(args)
    except KeyboardInterrupt:
        return 130
    except (EOFError, OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, subprocess.SubprocessError, BadZipFile) as exc:
        cli.exit(2, f"{args.cmd}: {exc}\n")
    if result is not None:
        print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
