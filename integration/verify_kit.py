"""Exercise both delivered ZIPs in clean directories, using only their contents."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def verify(path, full):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        with ZipFile(path) as archive:
            archive.extractall(root)
        def run(*args):
            return subprocess.check_output([sys.executable, "-B", *args], cwd=root,
                                           env={**os.environ, "PYTHONIOENCODING": "utf-8"}).decode("utf-8")
        for cpp in sorted((root / "examples").glob("*.cpp")):
            exe = run("build.py", str(cpp), "--path").strip()
            subprocess.run([exe], cwd=root, check=True, capture_output=True)
        run("build.py", "player.cpp")
        if full:
            run("match.py", "check", "player.cpp", "novice", "--map", "all", "--workers", "2", "--out", "run")
        else:
            run("match.py", "duel", "player.cpp", "navigator", "--seed", "18446744073709551615",
                "--replays", "--out", "run")
        expected = 120 if full else 2
        if len(list((root/"run").glob("*.json.gz"))) != expected:
            raise ValueError("clean kit replay count differs")
        first = next((root/"run").glob("*.json.gz"))
        run("match.py", "replay", str(first), "--verify-only")
        return dict(package=path.name, examples=4, replays=len(list((root/"run").glob("*.json.gz"))))


if __name__ == "__main__":
    for path in sorted((ROOT / "dist").glob("*.zip")):
        print(json.dumps(verify(path, "陪练" in path.name)), flush=True)
