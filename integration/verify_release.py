"""Rebuild distribution archives and independently verify the published mock evidence."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ai_arena.data import read_document
from ai_arena.referee import verify_replay
from event_admin.results import recompute
from league import registered_game
from package import OUTPUT_ZIP, build, verify_player_kit


def verify():
    receipts = {}
    required = ("README RULES HEROES API CONDITIONS PROJECT ARCHITECTURE ROADMAP TASKS PROGRESS "
                "DECISIONS SECURITY TEST_REPORT KNOWN_ISSUES HANDOFF PERFORMANCE ORGANIZER").split()
    if not all((ROOT / (name + ".md")).is_file() for name in required):
        raise ValueError("missing project document")
    if (ROOT/"API.md").read_bytes() != (ROOT/"sdk/API.md").read_bytes():
        raise ValueError("API documentation diverged")
    with TemporaryDirectory() as scratch:
        for sparring, original in ((False, OUTPUT_ZIP), (True, ROOT/"dist/AI乱斗_第一期_Solo_正式陪练开发包.zip")):
            rebuilt, digest = build(Path(scratch)/original.name, sparring=sparring)
            if rebuilt.read_bytes() != original.read_bytes():
                raise ValueError(f"package does not reproduce: {original.name}")
            with ZipFile(original) as archive:
                expected = {"solo_m01", "solo_m02", "solo_m03"}
                if set(json.loads(archive.read("maps/solo_public.json"))) != expected:
                    raise ValueError("unexpected public maps")
                receipts[original.name] = dict(sha256=digest, files=len(archive.namelist()))
        verify_player_kit(OUTPUT_ZIP)
        run = ROOT/"reports/mock-solo"
        publication = run/"published"
        checksums = json.loads((publication/"SHA256.json").read_bytes())
        if {p.name for p in publication.iterdir()} != set(checksums) | {"SHA256.json"}:
            raise ValueError("unexpected published file list")
        for name, digest in checksums.items():
            if sha256((publication/name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"published file has changed: {name}")
        commitment = json.loads((publication/"commitment.public.json").read_bytes())
        if not commitment["rehearsal"] or receipts[OUTPUT_ZIP.name]["sha256"] != commitment["player_kit_sha256"]:
            raise ValueError("mock event does not match the distribution")
        scores = recompute(publication, Path(scratch)/"scores.json")
        if scores != json.loads((publication/"results.json").read_bytes()):
            raise ValueError("standings do not reproduce")
        replay = read_document(run/"mirror.json.gz")
        verified = verify_replay(replay, registered_game())
    return dict(packages=receipts, mock_games=scores["matches"], mock_replay_steps=verified["steps"],
                published_files_verified=len(checksums))


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=True))
