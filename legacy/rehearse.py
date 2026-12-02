"""Prepare self-contained local fixtures and a ten-seat manifest for a rehearsal."""

import argparse
import json
from pathlib import Path
from legacy.schedule import ROSTER

ROOT = Path(__file__).resolve().parents[1]


def write_fixtures(directory):
    directory.mkdir(parents=True, exist_ok=True)
    source = (ROOT / "practice.py").read_text(encoding="utf-8")
    before, marker = source.rsplit("    serve()", 1)
    bots = []
    for level, name in enumerate(("novice", "navigator", "tracker")):
        path = directory / (name + ".py")
        path.write_text(before + f"    serve({level})" + marker, encoding="utf-8")
        bots.append(path.name)
    manifest = {name: bots[i % 3] for i, name in enumerate(ROSTER)}
    path = directory / "fixtures.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(write_fixtures(parser.parse_args().directory))
