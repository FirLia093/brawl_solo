"""Export anonymous counters from a completed independent kit acceptance run."""
import argparse
import json
from pathlib import Path


def summarize(directory):
    results = {}
    for name in ("checks", "batch", "compared", "seat-legal", "seat-overbudget"):
        doc = json.loads((directory/name/"report.json").read_text("utf8"))
        games = doc["games"]
        results[name] = dict(
            games=len(games), mode=doc["mode"], steps=sum(g["steps"] for g in games),
            faults=[f for g in games for p in g["players"].values() for f in p["faults"]],
            replays_verified=sum(bool((g.get("replay") or {}).get("resimulated")) for g in games),
            maps=sorted({g["map"] for g in games}),
        )
    results["calibrations"] = [
        {"file":name, "passed":json.loads((directory/name).read_text("utf8"))["passed"]}
        for name in ("integrated-cpu.json", "idle-cpu.json")
    ]
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    with a.output.open("x", encoding="utf8") as f:
        json.dump(summarize(a.directory), f, indent=2)
