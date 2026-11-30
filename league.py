"""Organizer CLI: seal a draw, run resumable batches, score and replay."""

import argparse
from contextlib import ExitStack
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import gzip
import json
from pathlib import Path
import secrets
import sqlite3
import zlib

import arena
from ai_arena.data import encode, sha256, publish_replay
from ai_arena.registry import load_game
from ai_arena.referee import Match, Player, play, Limits
from ai_arena.runner import Artifact
from analysis_scores import summarize
from rules import decode_setup
from schedule import ROSTER, draw
from maps import MAPS
from telemetry import Telemetry
from isolated import wrap, SOURCE


def host_fingerprints():
    base = Path(__file__).resolve().parent
    files = (
        "isolated.py",
        "windows_seat.py",
        "telemetry.py",
        "analysis_scores.py",
        "diagnostics.py",
        "league.py",
        "schedule.py",
    )
    hashes = {name: sha256((base / name).read_bytes()) for name in files}
    import ai_arena
    framework = Path(ai_arena.__file__).resolve().parent
    for path in sorted(framework.glob("*.py")):
        hashes["ai_arena/" + path.name] = sha256(path.read_bytes())
    return hashes


def audit(rows, profile):
    ids = set()
    appearances = Counter()
    groups = set()
    pairs = Counter()
    cells = Counter()
    modes = Counter()
    duel_sides = set()
    table_cells = set()
    from itertools import combinations
    prefix = "practice" if profile == "demo" else "league"
    maps = {n: sorted(m for m, layout in MAPS.items()
                      if m.startswith(prefix) and len(layout["spawns"]) == n) for n in (2,5)}
    if profile == "demo":
        maps = {n: names[:1] for n, names in maps.items()}
    duel_variants, survival_variants = {"demo": (1, 1), "reduced": (3, 2), "full": (6, 3)}[profile]
    variants = {2: duel_variants, 5: survival_variants}

    for row in rows:
        seats = row["seats"]
        n = len(seats)
        if row["id"] in ids or n not in (2, 5) or len(set(seats)) != n or not set(seats) <= set(ROSTER):
            raise ValueError("bad match identity or seats")
        ids.add(row["id"])
        var, kit, heroes, slots = decode_setup(n, row["seed"])
        if (row["game"] != "brawl_solo" or row["map"] not in maps[n]
                or var >= variants[n] or (profile == "demo" and kit != 0)):
            raise ValueError("map, initial state or kit outside this profile")
        modes[n] += 1
        group = tuple(sorted(seats))
        if n == 5:
            groups.add(group)
        else:
            side_key = (group, row["map"], var, kit, heroes[0], slots[seats.index(group[0])])
            if side_key in duel_sides:
                raise ValueError("duplicate side in a duel pair")
            duel_sides.add(side_key)
        for pair in combinations(sorted(seats), 2):
            pairs[n, pair] += 1
        for name, hero, slot in zip(seats, heroes, slots):
            if n == 5:
                entry=(group,row["map"],var,kit,name,hero,slot)
                if entry in table_cells:
                    raise ValueError("duplicated hero/start within a five-player table")
                table_cells.add(entry)
            appearances[n, name] += 1
            cells[n, name, row["map"], var, kit, hero, slot] += 1
    expected = {"full": (64800, 64800), "reduced": (32400, 43200), "demo": (100, 50)}[profile]
    if (modes[2], modes[5]) != expected:
        raise ValueError("incorrect mode totals")
    for n in (2, 5):
        if len({appearances[n, name] for name in ROSTER}) != 1:
            raise ValueError("unequal appearances")
        subset = [v for k, v in cells.items() if k[0] == n]
        kit_count = 1 if profile == "demo" else 4
        cell_count = len(ROSTER) * len(maps[n]) * variants[n] * kit_count * 5 * n
        expected_cell = (9 if n == 2 else 18) if profile != "demo" else (2 if n == 2 else 1)
        if len(subset) != cell_count or set(subset) != {expected_cell}:
            raise ValueError("unbalanced hero, start, map or kit")
        pair_counts = [v for (mode, _), v in pairs.items() if mode == n]
        if profile != "demo" and (len(pair_counts) != 45 or len(set(pair_counts)) != 1):
            raise ValueError("unequal opponent exposure")
    if profile != "demo" and len(groups) != 252:
        raise ValueError("missing survival group")
    return dict(duel=modes[2], survival=modes[5], groups=len(groups), matches=len(rows))


def seal(args):
    key = args.key or secrets.token_hex(32)
    rows = draw(key, args.profile)
    report = audit(rows, args.profile)
    doc = dict(
        version=2,
        profile=args.profile,
        key=key,
        rows=rows,
        host=host_fingerprints(),
        rules=load_game("brawl_solo", ["adapter"]).fingerprint,
    )
    data = encode(doc).encode()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as f:
        f.write(gzip.compress(data, mtime=0))
    return report | dict(commitment=sha256(data), file=str(args.output))


def unpack(path):
    data = gzip.decompress(path.read_bytes())
    doc = json.loads(data)
    audit(doc["rows"], doc["profile"])
    return doc, sha256(data)


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS run (identity TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS games (id TEXT PRIMARY KEY,result BLOB NOT NULL,tape BLOB NOT NULL)"
    )
    return conn


def identity(conn):
    row = conn.execute("SELECT identity FROM run").fetchone()
    if not row:
        raise ValueError("no initialized run")
    return json.loads(row[0])


def run(args):
    doc, digest = unpack(args.schedule)
    paths = json.loads(args.players.read_text(encoding="utf-8-sig"))
    if set(paths) != set(ROSTER):
        raise ValueError("the roster must contain all ten registered IDs")
    artifacts = {name: Artifact.read(args.players.parent / path) for name, path in paths.items()}
    isolated = args.isolated_windows
    execution = "windows-appcontainer" if isolated else "trusted-local"
    registered = load_game("brawl_solo", ["adapter"])
    if doc.get("version") == 2 and (
        doc["rules"] != registered.fingerprint or doc["host"] != host_fingerprints()
    ):
        raise ValueError("the sealed rules or organizer implementation changed")
    if isolated and doc.get("version") != 2:
        raise ValueError("isolated matches require the rule-bound v2 schedule")
    conn = connect(args.db)
    limits = Limits(args.init_ms, args.step_ms)
    ident = dict(
        schedule=digest,
        engine=registered.fingerprint,
        players={k: v.digest for k, v in artifacts.items()},
        wall_ms=[limits.init_ms, limits.step_ms],
        execution=execution,
        broker_sha256=sha256(SOURCE.read_bytes()) if isolated else None,
    )
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM run").fetchone():
            conn.execute("INSERT INTO run VALUES (?)", (encode(ident),))
        if identity(conn) != ident:
            raise ValueError("run identity changed; choose another database")
    existing = {x[0] for x in conn.execute("SELECT id FROM games")}
    jobs = [row for row in doc["rows"] if row["id"] not in existing]
    if args.limit is not None:
        jobs = jobs[: args.limit]

    def one(row):
        tape = []
        telemetry = None

        def recorded(name, seed, count):
            nonlocal telemetry
            game = registered.create(name, seed, count)
            telemetry = Telemetry(game)
            step = game.step

            def advance(actions):
                tape.append([[i, a] for i, a in actions.items()])
                telemetry.before()
                events = step(actions)
                telemetry.after(events)
                return events

            game.step = advance
            return game

        with ExitStack() as stack:
            players = tuple(
                Player(n, stack.enter_context(wrap(artifacts[n])) if isolated else artifacts[n])
                for n in row["seats"]
            )
            result, _ = play(
                Match(
                    replace(registered, create=recorded),
                    row["map"],
                    row["seed"],
                    players,
                    limits,
                    row["id"],
                )
            )
        result["execution"] = execution
        if isolated:
            result["cpu_turn_ms"] = 10
            result["cpu_quantization_allowance_ms"] = 16
            result["memory_mib"] = 256
            for player in result["players"]:
                if "BRAWL_HOST_FAILURE" in player.get("stderr_tail", "") or any(
                    f["code"] == "start_failed" for f in player["faults"]
                ):
                    raise RuntimeError("isolated seat failed to start: " + player.get("stderr_tail", ""))
                player["sha256"] = artifacts[player["id"]].digest
                player["kind"] = "native"
                if "BRAWL_CPU_LIMIT" in player.get("stderr_tail", "") and player["faults"]:
                    player["faults"][-1]["code"] = "cpu_limit"
        for player, metrics in zip(result["players"], telemetry.finish(), strict=True):
            player["metrics"] = metrics
        return row["id"], encode(result), zlib.compress(encode(tape).encode(), 3)

    added = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for offset in range(0, len(jobs), args.workers * 4):
            for answer in pool.map(one, jobs[offset : offset + args.workers * 4]):
                with conn:
                    conn.execute("INSERT INTO games VALUES (?,?,?)", answer)
                added += 1
    return dict(added=added, complete=len(existing) + added, expected=len(doc["rows"]))


def score(args):
    doc, digest = unpack(args.schedule)
    conn = connect(args.db)
    info = identity(conn)
    if info["schedule"] != digest:
        raise ValueError("schedule hash mismatch")
    if doc.get("version")==2 and doc["host"]!=host_fingerprints():
        raise ValueError("use the scoring implementation sealed with this schedule")

    def results():
        for row in doc["rows"]:
            stored = conn.execute("SELECT result FROM games WHERE id=?", (row["id"],)).fetchone()
            if not stored:
                raise ValueError(f"incomplete schedule: missing {row['id']}")
            r = json.loads(stored[0])
            if (r["match_id"], r["map"], r["seed"], r["engine_sha256"]) != (
                row["id"],
                row["map"],
                row["seed"],
                info["engine"],
            ):
                raise ValueError("result identity mismatch")
            if [(p["id"], p["sha256"]) for p in r["players"]] != [
                (n, info["players"][n]) for n in row["seats"]
            ]:
                raise ValueError("entrant mismatch")
            yield r

    report = summarize(doc["rows"], results(), doc["profile"])
    report["execution"] = info["execution"]
    report["schedule_sha256"] = digest
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return dict(file=str(args.output), standings=[(p["name"], p["total"]) for p in report["standings"]])


def replay(args):
    conn = connect(args.db)
    record = conn.execute("SELECT result,tape FROM games WHERE id=?", (args.id,)).fetchone()
    if not record:
        raise ValueError("unknown match")
    result = json.loads(record[0])
    registered = load_game("brawl_solo", ["adapter"])
    if result["engine_sha256"] != registered.fingerprint:
        raise ValueError("rules fingerprint mismatch")
    game = registered.create(result["map"], result["seed"], len(result["players"]))
    initial = game.snapshot()
    frames = []
    for tick, actions in enumerate(json.loads(zlib.decompress(record[1]))):
        if game.finished() or [i for i, _ in actions] != list(game.active_seats()):
            raise ValueError("unexpected action frame")
        events = game.step(dict(actions))
        frames.append(dict(tick=tick, actions=actions, events=events, state=game.snapshot()))
    if (
        not game.finished()
        or len(frames) != result["steps"]
        or game.scores() != [p["score"] for p in result["players"]]
    ):
        raise ValueError("action tape disagrees with result")
    publish_replay(args.output, dict(replay_version=1, initial=initial, frames=frames, result=result))
    return dict(file=str(args.output), steps=len(frames))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="cmd", required=True)
    seal_cmd = subs.add_parser("seal")
    seal_cmd.add_argument("output", type=Path)
    seal_cmd.add_argument("--profile", choices=["demo", "full", "reduced"], default="full")
    seal_cmd.add_argument("--key")
    for name in ("check", "run", "score"):
        cmd = subs.add_parser(name)
        cmd.add_argument("schedule", type=Path)
        if name != "check":
            cmd.add_argument("db", type=Path)
        if name == "run":
            cmd.add_argument("players", type=Path)
            backend = cmd.add_mutually_exclusive_group(required=True)
            backend.add_argument("--trusted-local", action="store_true")
            backend.add_argument("--isolated-windows", action="store_true")
            cmd.add_argument("--workers", type=int, default=1)
            cmd.add_argument("--limit", type=int)
            cmd.add_argument("--init-ms", type=int, default=2000)
            cmd.add_argument("--step-ms", type=int, default=250)
        if name == "score":
            cmd.add_argument("output", type=Path)
    cmd = subs.add_parser("replay")
    cmd.add_argument("db", type=Path)
    cmd.add_argument("id")
    cmd.add_argument("output", type=Path)
    args = cli.parse_args()
    if getattr(args, "workers", 1) < 1 or (getattr(args, "limit", None) is not None and args.limit < 0):
        cli.error("invalid batch size")
    if args.cmd == "check":
        doc, digest = unpack(args.schedule)
        result = audit(doc["rows"], doc["profile"]) | dict(commitment=digest)
    else:
        result = {"seal": seal, "run": run, "score": score, "replay": replay}[args.cmd](args)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
