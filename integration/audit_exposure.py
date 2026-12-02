"""Scan Git blobs/current publishable files and recursively inspect ZIP and GZIP members."""
import argparse
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ROW = re.compile(rb'["\x27]([.#+~]{17})["\x27]')
PRIVATE = re.compile(r"(^|/)(solo-organizer-private|submissions|practice-src)/|solo_hidden\.json$|\.(key|sqlite|fernet)$", re.I)
PREVIEW = re.compile(r"solo_m0[456].*\.(png|jpg|html|json.gz)$", re.I)


def git(root, *args):
    return subprocess.check_output(["git", "-c", "core.quotepath=false", *args], cwd=root)


def inspect(path, blob, known, depth=0):
    if depth > 8:
        raise ValueError("archive nesting exceeds audit capacity")
    reasons = []
    if PRIVATE.search(path):
        reasons.append("private path")
    if PREVIEW.search(path):
        reasons.append("identified map media")
    if blob[:4] == b"PK\x03\x04":
        with ZipFile(BytesIO(blob)) as z:
            for item in z.infolist():
                yield from inspect(path+"!/"+item.filename, z.read(item), known, depth+1)
    elif blob[:2] == b"\x1f\x8b":
        yield from inspect(path+"!payload", gzip.decompress(blob), known, depth+1)
    else:
        rows = ROW.findall(blob)
        for i in range(len(rows)-14):
            terrain = hashlib.sha256(b"\n".join(rows[i:i+15])).hexdigest()
            if terrain in known:
                reasons.append("matched terrain "+known[terrain])
                break
    if reasons:
        yield dict(path=path, sha256=hashlib.sha256(blob).hexdigest(), evidence=reasons)


def audit(history=False, candidates=None, checkout=ROOT):
    manifest = json.loads((ROOT/"MAP_MANIFEST.json").read_bytes())
    known = dict.fromkeys(manifest["retired_terrain_sha256"], "retired")
    if candidates:
        for name, m in json.loads(candidates.read_bytes()).items():
            digest = hashlib.sha256("\n".join(m["rows"]).encode()).hexdigest()
            if digest in known:
                raise ValueError("reused terrain")
            known[digest] = name
    findings, scanned = [], 0
    if history:
        objects = {}
        for commit in git(checkout, "rev-list", "--all").decode().splitlines():
            for record in git(checkout, "ls-tree", "-r", "-z", commit).split(b"\0"):
                if record:
                    meta, name = record.split(b"\t", 1)
                    oid = meta.split()[-1].decode()
                    objects.setdefault((oid, name.decode()), commit)
        for (oid, name), commit in objects.items():
            findings.extend(f | {"commit": commit, "blob": oid} for f in inspect(name, git(checkout, "cat-file","blob",oid), known))
            scanned += 1
    else:
        for name in git(checkout, "ls-files","--cached","--others","--exclude-standard","-z").decode().split("\0"):
            p = checkout / name
            if name and p.is_file():
                findings.extend(inspect(name, p.read_bytes(), known))
                scanned += 1
    return dict(scope="reachable Git history" if history else "tracked and unignored files",
                scanned=scanned, findings=findings)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--history", action="store_true")
    cli.add_argument("--candidates", type=Path)
    args = cli.parse_args()
    report = audit(args.history, args.candidates)
    print(json.dumps(report))
    raise SystemExit(bool(report["findings"]) and not args.history)
