"""Resume a collected simulation and produce a shareable, verified result folder."""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import league
from ai_arena.data import read_document
from ai_arena.referee import verify_replay
from event_admin import control, results
from event_admin.common import read
from view import export


def finish(run, output):
    root = run / "host"
    with control.state_at(root) as state:
        if not state["rehearsal"]:
            raise ValueError("simulation required")
        audit = list(state["audit"])
    status = results.evaluate(root)
    if status["complete"] != status["expected"]:
        raise ValueError("incomplete simulation")
    publication = run / "published"
    if not publication.exists():
        results.publish(root, publication)
    with TemporaryDirectory(dir=run) as scratch:
        temp = Path(scratch)
        score = results.recompute(publication, temp / "recomputed.json")
        if score != read(publication / "results.json"):
            raise ValueError("score mismatch")
        db = root / "results.sqlite"
        with sqlite3.connect(db.resolve().as_uri()+"?mode=ro", uri=True) as conn:
            match_id = conn.execute("SELECT id FROM games ORDER BY id LIMIT 1").fetchone()[0]
        replay = temp / "mirror.json.gz"
        league.replay(SimpleNamespace(db=db, id=match_id, output=replay))
        record = read_document(replay)
        verify_replay(record, league.registered_game())
        stage = temp / "deliver"
        stage.mkdir()
        export(record, stage / "mirror.html")
        shutil.copyfile(replay, stage / replay.name)
        shutil.copytree(publication, stage / "published")
        receipt = dict(matches=status["complete"], added_on_resume=status["added"],
                       replay_steps=len(record["frames"]), score_recomputed=True,
                       audit_actions=[a["action"] for a in audit], standings=score["standings"])
        (stage/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf8")
        shutil.copytree(stage,output)
        print(json.dumps(receipt,ensure_ascii=True))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    finish(args.run, args.output)
