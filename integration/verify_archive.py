"""Verify the original mock with its committed judge, packages and evidence."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
FROZEN = "e270b24597d74f97e74f41d6890b09dee7fd47d1"


def verify():
    with TemporaryDirectory() as tmp:
        archive = Path(tmp) / "source.zip"
        subprocess.run(["git", "archive", "--format=zip", "-o", str(archive), FROZEN,
                        "--", ".", ":(exclude)solo-organizer-private"], cwd=ROOT, check=True)
        with ZipFile(archive) as z:
            z.extractall(tmp)
        saved = ROOT / "reports/history/1.1/mock-solo"
        expected = Path(tmp) / "reports/mock-solo"
        def inventory(folder):
            from hashlib import sha256
            return {p.relative_to(folder): sha256(p.read_bytes()).digest()
                    for p in folder.rglob("*") if p.is_file()}
        if inventory(saved) != inventory(expected):
            raise ValueError("archived mock evidence differs from its frozen commit")
        result = subprocess.check_output([sys.executable, "-B", __file__, "--frozen"], cwd=tmp)
        return {"commit": FROZEN, **json.loads(result)}


def verify_frozen():
    # Resolve every judge and scoring import from the archived source.
    import hashlib
    from tempfile import TemporaryDirectory
    root = Path.cwd()
    sys.path.insert(0, str(root))
    from ai_arena.data import read_document
    from ai_arena.referee import verify_replay
    from event_admin.results import recompute
    from league import registered_game
    from package import OUTPUT_ZIP, verify_player_kit

    run = root / "reports/mock-solo"
    release = run / "published"
    manifest = read_document(release / "SHA256.json")
    observed = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in release.iterdir() if p.name != "SHA256.json"}
    if observed != manifest:
        raise ValueError("archived publication inventory or hashes differ")
    commitment = read_document(release / "commitment.public.json")
    if not commitment["rehearsal"] or hashlib.sha256(OUTPUT_ZIP.read_bytes()).hexdigest() != commitment["player_kit_sha256"]:
        raise ValueError("archived player kit differs from commitment")
    verify_player_kit(OUTPUT_ZIP)
    with TemporaryDirectory() as scratch:
        score = recompute(release, Path(scratch)/"result.json")
        if score != read_document(release/"results.json"):
            raise ValueError("archived standings changed")
    replay = verify_replay(read_document(run/"mirror.json.gz"), registered_game())
    return dict(games=score["matches"], replay_steps=replay["steps"], published_files=len(manifest),
                player_kit_sha256=commitment["player_kit_sha256"])


if __name__ == "__main__":
    print(json.dumps(verify_frozen() if sys.argv[1:] == ["--frozen"] else verify()))
