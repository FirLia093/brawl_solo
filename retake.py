"""Open a new results database for a whole-block organizer ruling; preserve the old one."""

import argparse
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from league import identity, unpack
from engine.rules import decode_setup
from event_admin.common import database


def block(row):
    if "setup" in row:
        return row["pair_id"]
    seats = row["seats"]
    variant, kit, heroes, _ = decode_setup(len(seats), row["seed"])
    return row["map"], tuple(sorted(seats)), variant, kit, heroes[0] if len(seats) == 2 else None


def prepare(schedule, source, output, match_id, reason):
    doc, digest = unpack(schedule)
    wanted = next((r for r in doc["rows"] if r["id"] == match_id), None)
    if wanted is None or not reason.strip():
        raise ValueError("a valid match ID and a written organizer ruling are required")
    scope = block(wanted)
    ids = [r["id"] for r in doc["rows"] if block(r) == scope]
    if len(ids) != (2 if len(wanted["seats"]) == 2 else 25):
        raise ValueError("invalid retake block")
    if output.exists():
        raise FileExistsError(output)
    with ExitStack() as stack:
        old = stack.enter_context(closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)))
        # A native dispatcher holds this lock until every worker exits. Never adjudicate a live reservation.
        source_lock = source.with_suffix(".writer-lock.sqlite")
        if source_lock.exists():
            stack.enter_context(database(source_lock, True))
        stack.enter_context(database(output.with_suffix(".writer-lock.sqlite"), True))
        if identity(old)["schedule"] != digest:
            raise ValueError("unrelated source database")
        # Exclusive name reservation protects the original and previous adjudications.
        with output.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(output)) as new:
                old.backup(new)
                with new:
                    new.execute("CREATE TABLE IF NOT EXISTS rulings (utc TEXT, original TEXT, reason TEXT, matches TEXT)")
                    new.execute("INSERT INTO rulings VALUES (?,?,?,?)",
                                (datetime.now(timezone.utc).isoformat(), source.name, reason, json.dumps(ids)))
                    new.executemany("DELETE FROM games WHERE id=?", ((i,) for i in ids))
                    if new.execute("SELECT 1 FROM sqlite_master WHERE name='incidents'").fetchone():
                        new.executemany("DELETE FROM incidents WHERE id=?", ((i,) for i in ids))
        except BaseException:
            output.unlink(missing_ok=True)
            raise
    return ids


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("schedule", "source", "output"):
        p.add_argument(key, type=Path)
    p.add_argument("match_id")
    p.add_argument("--reason", required=True)
    args = p.parse_args()
    print(json.dumps(prepare(args.schedule, args.source, args.output, args.match_id, args.reason)))
