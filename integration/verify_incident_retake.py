"""Exercise native incident recovery on disposable branches of a completed public rehearsal."""
import argparse
from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

import league
from ai_arena.data import read_document
from ai_arena.referee import verify_replay
from event_admin import results
from event_admin.common import digest, read, write
from isolated import InfrastructureFailure
from retake import prepare


def records(db):
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        games = {key: (result, tape) for key, result, tape in conn.execute("SELECT id,result,tape FROM games")}
        return games, dict(conn.execute("SELECT id,reason FROM incidents"))


def exit_at_dispatch(host, db):
    # The child owns only a disposable coordinator; no Bot has started at this injection site.
    with patch.object(league, "last_wake_time", side_effect=lambda: os._exit(71)):
        results.evaluate(host, limit=1, db=db)


def verify(run, output):
    if not __debug__:
        raise RuntimeError("incident verification needs Python assertions enabled")
    host = run / "host"
    schedule = host / "schedule.json.gz"
    doc, _ = league.unpack(schedule)
    if doc.get("rehearsal") is not True or doc["referee"]["admission"] != "public-rehearsal":
        raise ValueError("incident drills require a public native rehearsal")
    output.mkdir(parents=True, exist_ok=False)
    original = host / "results.sqlite"
    original_hash = digest(original.read_bytes())
    original_games, incidents = records(original)
    assert not incidents and len(original_games) == len(doc["rows"])
    row = next(row for row in doc["rows"] if row["setup"]["hero"] == 2)
    receipt = {}
    for mode in ("coordinator-exit", "wake-change"):
        partial = output / (mode + ".sqlite")
        ids = prepare(schedule, original, partial, row["id"], "engineering drill: reserve this pair")
        results.evaluate(host, limit=1, db=partial)
        if mode == "coordinator-exit":
            process = multiprocessing.get_context("spawn").Process(target=exit_at_dispatch, args=(host,partial))
            process.start()
            process.join(30)
            if process.is_alive():
                process.terminate()
                process.join()
            assert process.exitcode == 71
        else:
            real_wake = league.last_wake_time()
            with patch.object(league, "last_wake_time", side_effect=[real_wake, real_wake + 1]):
                try:
                    results.evaluate(host, limit=1, db=partial)
                except InfrastructureFailure as exc:
                    assert "Windows resume during match" in str(exc)
                else:
                    raise AssertionError("match spanning simulated wake was committed")
        damaged, issues = records(partial)
        assert len(issues) == 1 and set(issues) <= set(ids) and len(damaged) == len(original_games)-1
        incident = next(iter(issues))
        assert incident not in damaged
        damaged_hash = digest(partial.read_bytes())
        try:
            results.evaluate(host, db=partial)
        except InfrastructureFailure as exc:
            assert "unresolved incident" in str(exc)
        else:
            raise AssertionError("unresolved incident resumed")
        rejected = output / (mode + "-rejected")
        try:
            results.publish(host, rejected, db=partial)
        except ValueError as exc:
            assert "unresolved incident" in str(exc)
        else:
            raise AssertionError("unresolved incident published")
        assert not rejected.exists()
        repaired = output / (mode + "-retake.sqlite")
        assert prepare(schedule, partial, repaired, incident, "engineering drill: adjudicate both legs") == ids
        pending, issues_after = records(repaired)
        assert not issues_after and set(pending) == set(original_games)-set(ids)
        status = results.evaluate(host, db=repaired)
        assert status["added"] == 2 and status["complete"] == len(original_games)
        restored, issues_after = records(repaired)
        assert not issues_after and all(restored[i] == original_games[i] for i in pending)
        for match in ids:
            tape = output / (mode + "-" + match + ".json.gz")
            league.replay(SimpleNamespace(db=repaired, id=match, output=tape))
            verify_replay(read_document(tape), league.registered_game())
        published = output / (mode + "-published")
        publication = results.publish(host, published, db=repaired)
        verified = results.verify_publication(published, run/"pre-event-commitment.json", publication["inventory_sha256"])
        assert results.recompute(published, output/(mode+"-recomputed.json")) == read(published/"results.json")
        assert digest(partial.read_bytes()) == damaged_hash and digest(original.read_bytes()) == original_hash
        receipt[mode] = dict(reason=issues[incident], preserved_games=len(pending), replayed=len(ids), publication=verified,
                             recomputed_games=status["complete"], original_sha256=original_hash,
                             incident_db_sha256=damaged_hash, retake_db_sha256=digest(repaired.read_bytes()))
    write(output/"receipt.json", receipt)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.run, args.output)))
