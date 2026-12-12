"""Organizer CLI: seal a draw, run resumable batches, score and replay."""

import argparse
from contextlib import closing, contextmanager, nullcontext
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
from dataclasses import replace
from functools import lru_cache
import gzip
import json
from pathlib import Path
import secrets
import sqlite3
from time import perf_counter
import zlib

import arena
from ai_arena.data import encode, sha256, publish_replay, guard_private_replay
from ai_arena.registry import load_game
from ai_arena.referee import Match, Player, play, Limits
from ai_arena.runner import Artifact
from legacy.analysis_scores import summarize
from engine.rules import decode_setup
from legacy.schedule import ROSTER, VARIANTS, draw, map_pools
from telemetry import Telemetry
from cpu_policy import Calibration
from isolated import EXECUTION, InfrastructureFailure, WALL_LIMITS, apply_forfeits, play_official


def host_fingerprints():
    base = Path(__file__).resolve().parent
    files = (
        "isolated.py",
        "windows_seat.py",
        "cpu_policy.py",
        "cpu_calibrate.py",
        "build_native.cmd",
        "retake.py",
        "MAP_MANIFEST.json",
        "telemetry.py",
        "legacy/analysis_scores.py",
        "legacy/diagnostics.py",
        "league.py",
        "event_admin/fleet.py",
        "legacy/schedule.py",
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
    maps = map_pools(profile)
    duel_variants, survival_variants = VARIANTS[profile]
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
            if heroes[0] != heroes[1]:
                raise ValueError("a mirror duel requires matching heroes")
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
    expected = {"full": (64800, 64800), "reduced": (32400, 43200), "demo": (100, 50),
                "solo": (64800, 0)}[profile]
    if (modes[2], modes[5]) != expected:
        raise ValueError("incorrect mode totals")
    for n in modes:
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
    if profile in ("full", "reduced") and len(groups) != 252:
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
    if doc.get("version") in (3, 4, 5):
        from event_admin.solo import audit_solo
        audit_solo(doc)
    else:
        audit(doc["rows"], doc["profile"])
    return doc, sha256(data)


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS run (identity TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS games (id TEXT PRIMARY KEY,result BLOB NOT NULL,tape BLOB NOT NULL)"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS incidents (id TEXT PRIMARY KEY, detected_utc TEXT NOT NULL, reason TEXT NOT NULL)")
    return conn


def identity(conn):
    row = conn.execute("SELECT identity FROM run").fetchone()
    if not row:
        raise ValueError("no initialized run")
    return json.loads(row[0])


@lru_cache(maxsize=1)
def registered_game():
    return load_game("brawl_solo", ["adapter"])


def evaluate(row, artifacts, limits, slot, *, record_meter=False):
    match_started = perf_counter()
    registered = registered_game()
    tape = []
    timings = {}

    def recorded(name, seed, count, **kwargs):
        nonlocal telemetry
        game = registered.create(name, seed, count, **kwargs)
        telemetry = Telemetry(game)
        step = game.step

        def advance(actions):
            start = perf_counter()
            tape.append([[i, a] for i, a in actions.items()])
            telemetry.before()
            before = perf_counter()
            events = step(actions)
            after = perf_counter()
            telemetry.after(events)
            timings["combat_engine"] = timings.get("combat_engine", 0) + after - before
            timings["telemetry_and_tape"] = timings.get("telemetry_and_tape", 0) + (before - start) + (perf_counter() - after)
            return events

        game.step = advance
        return game

    telemetry = None
    match = Match(replace(registered, create=recorded), row["map"], row["seed"],
                  tuple(Player(name, artifacts[name]) for name in row["seats"]), limits, row["id"], row.get("setup"))
    if slot is None:
        result, _ = play(match, timings=timings)
    else:
        result, _ = play_official(match, slot, timings=timings, pair_leg=row["id"] if "pair_id" in row else None,
                                  record_meter=record_meter)
    for player, metrics in zip(result["players"], telemetry.finish(), strict=True):
        player["metrics"] = metrics
    start = perf_counter()
    compressed = zlib.compress(encode(tape).encode(), 3)
    timings["tape_encode_and_compress"] = perf_counter() - start
    result["referee_wall_seconds"] = timings
    timings["match_total"] = perf_counter() - match_started
    return row["id"], encode(result), compressed


def _initialize_worker(artifacts, limits, record_meter=False):
    global _artifacts, _limits, _record_meter
    _artifacts, _limits, _record_meter = artifacts, limits, record_meter


def _evaluate(row, slot):
    if any(_artifacts[name] is None for name in row["seats"]):
        result = dict(match_id=row["id"], map=row["map"], seed=row["seed"],
                      engine_sha256=registered_game().fingerprint, steps=None,
                      setup=row.get("setup"), result_version=1, ruling="entrant_forfeit", players=[])
        for name in row["seats"]:
            artifact = _artifacts[name]
            result["players"].append(dict(id=name, sha256=artifact.digest if artifact else None,
                                          score=0, faults=[] if artifact else [dict(code="entrant_forfeit", terminal=True)]))
        apply_forfeits(result)
        return row["id"], encode(result), b""
    return evaluate(row, _artifacts, _limits, slot, record_meter=_record_meter)


def run(args):
    doc, digest = unpack(args.schedule)
    if "distribution" in doc:
        raise ValueError("distributed draws require a verified node ticket")
    paths = json.loads(args.players.read_text(encoding="utf-8-sig"))
    modern = doc.get("version") in (3, 4, 5)
    if set(paths) != set(doc["roster"] if modern else ROSTER):
        raise ValueError("artifact roster differs from the sealed roster")
    if modern and not getattr(args, "event_identity", None):
        raise ValueError("use the organizer CLI to evaluate a frozen Solo event")
    artifacts = {name: Artifact.read(args.players.parent / path) if path is not None or not modern else None
                 for name, path in paths.items()}
    isolated = args.isolated_windows
    execution = EXECUTION if isolated else "trusted-local"
    registered = registered_game()
    if doc.get("version") in (2, 3, 4, 5) and (
        doc["rules"] != registered.fingerprint or doc["host"] != host_fingerprints()
    ):
        raise ValueError("the sealed rules or organizer implementation changed")
    if isolated and doc.get("version") not in (2, 3, 4, 5):
        raise ValueError("isolated matches require a rule-bound schedule")
    limits = Limits(args.init_ms, args.step_ms)
    if isolated and (args.calibration is None or limits != WALL_LIMITS):
        raise ValueError("isolated matches require --calibration and the fixed formal wall-clock limits")
    if not isolated and args.calibration is not None:
        raise ValueError("--calibration applies to isolated matches")
    executor = args.executor or ("process" if isolated else "thread")
    calibration = Calibration(args.calibration) if isolated else None
    meter_hash = sha256(encode(calibration.document).encode()) if calibration else None
    if modern and "referee" in doc:
        from event_admin.solo import referee_profile
        expected = referee_profile(doc["rehearsal"], meter_hash)
        if expected != doc["referee"] or expected["execution"] != execution:
            raise ValueError("execution mode or calibration differs from frozen referee")
    width = max(len(row["seats"]) for row in doc["rows"])
    slots = calibration.slots(width, args.workers, exact=modern, require_repeat=modern) if isolated else [None] * args.workers
    ident = dict(
        schedule=digest,
        engine=registered.fingerprint,
        players={k: v.digest if v else None for k, v in artifacts.items()},
        wall_ms=[limits.init_ms, limits.step_ms],
        execution=execution,
    )
    if isolated:
        ident.update(calibration_sha256=meter_hash,
                     core_assignment="paired-physical-v1" if doc.get("version") in (4, 5) else "match-hash-v1",
                     cpu_slots=slots, executor=executor, host=doc["host"])
        # JSON represents the slot tuples as lists.
        ident = json.loads(encode(ident))
    else:
        ident["broker_sha256"] = None  # Maintain trusted-local database identity.
    if modern:
        ident["event_binding"] = args.event_identity
    from event_admin.common import database
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with database(args.db.with_suffix(".writer-lock.sqlite"), True), closing(connect(args.db)) as conn:
        return _run_batch(args, conn, doc, ident, artifacts, limits, slots, executor)


def slot_assignments(rows, workers):
    """Assign each opponents' successive mirror blocks round-robin before resume filtering."""
    seen, next_slot = {}, {}
    for index, row in enumerate(rows):
        pair = row.get("pair_id")
        if pair is None:
            yield index % workers, row
            continue
        if pair not in seen:
            entrants = tuple(sorted(row["seats"]))
            slot = next_slot.get(entrants, len(seen) % workers)
            seen[pair] = slot
            next_slot[entrants] = (slot + 1) % workers
        yield seen[pair], row


@lru_cache(maxsize=1)
def _power_query():
    import ctypes
    query = ctypes.WinDLL("powrprof").CallNtPowerInformation
    query.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
    query.restype = ctypes.c_long
    return query


def last_wake_time():
    import ctypes
    value = ctypes.c_ulonglong()
    status = _power_query()(14, None, 0, ctypes.byref(value), ctypes.sizeof(value))
    if status != 0:
        raise InfrastructureFailure(f"cannot read Windows LastWakeTime: {status:#x}")
    return value.value


@contextmanager
def prevent_idle_sleep():
    """Keep the active native batch awake, restoring this thread's previous request on exit."""
    import ctypes
    set_state = ctypes.WinDLL("kernel32", use_last_error=True).SetThreadExecutionState
    set_state.argtypes, set_state.restype = [ctypes.c_uint32], ctypes.c_uint32
    previous = set_state(0x80000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    if not previous:
        raise InfrastructureFailure(f"cannot request awake state: {ctypes.get_last_error()}")
    try:
        yield
    finally:
        if not set_state(previous):
            raise InfrastructureFailure(f"cannot restore awake state: {ctypes.get_last_error()}")


def _run_batch(args, conn, doc, ident, artifacts, limits, slots, executor, *, on_commit=None):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM run").fetchone():
            conn.execute("INSERT INTO run VALUES (?)", (encode(ident),))
        if identity(conn) != ident:
            raise ValueError("run identity changed; choose another database")
    if (incident := conn.execute("SELECT id,reason FROM incidents ORDER BY detected_utc LIMIT 1").fetchone()):
        raise InfrastructureFailure(f"unresolved incident for {incident[0]}: {incident[1]}")
    existing = {x[0] for x in conn.execute("SELECT id FROM games")}
    jobs = [(slot, row) for slot, row in slot_assignments(doc["rows"], len(slots)) if row["id"] not in existing]
    if args.limit is not None:
        jobs = jobs[: args.limit]

    added = 0
    db_seconds = 0.0
    started = perf_counter()
    partitions = [[] for _ in slots]
    for index, row in jobs:
        partitions[index].append(row)
    pending = [iter(rows) for rows in partitions]
    pool_type = ProcessPoolExecutor if executor == "process" else ThreadPoolExecutor
    record_meter = doc.get("referee", {}).get("execution") == EXECUTION
    awake = prevent_idle_sleep() if record_meter and jobs else nullcontext()
    with awake, pool_type(max_workers=args.workers, initializer=_initialize_worker, initargs=(artifacts, limits, record_meter)) as pool:
        running = {}

        def submit(index):
            if (row := next(pending[index], None)) is not None:
                wake = None
                if record_meter:
                    # Only a committed result releases this reservation. It survives a dead coordinator.
                    with conn:
                        conn.execute("INSERT INTO incidents VALUES (?,datetime('now'),?)",
                                     (row["id"], "native match dispatched without a committed result"))
                    wake = last_wake_time()
                running[pool.submit(_evaluate, row, slots[index])] = (index, row["id"], wake)

        for index in range(len(slots)):
            submit(index)
        while running:
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            in_flight = sorted(item[1] for item in running.values())
            answers = []
            for task in done:
                index, match_id, wake = running.pop(task)
                try:
                    if record_meter:
                        current_wake = last_wake_time()
                        if current_wake != wake:
                            raise InfrastructureFailure(f"Windows resume during match: LastWakeTime {wake} -> {current_wake}")
                    answers.append((index, task.result()))
                except Exception as exc:
                    # Include every uncommitted in-flight match in an unknown host failure.
                    with conn:
                        conn.executemany("INSERT OR REPLACE INTO incidents VALUES (?,datetime('now'),?)",
                                         ((mid, f"{type(exc).__name__}: {exc}") for mid in in_flight))
                    raise InfrastructureFailure(f"run paused at {match_id}: {exc}") from exc
            before = perf_counter()
            with conn:
                conn.executemany("INSERT INTO games VALUES (?,?,?)", (answer for _, answer in answers))
                if record_meter:
                    conn.executemany("DELETE FROM incidents WHERE id=?", ((answer[0],) for _, answer in answers))
            db_seconds += perf_counter() - before
            added += len(answers)
            if on_commit is not None:
                on_commit(added, perf_counter() - started)
            for index, _ in answers:
                submit(index)
    return dict(added=added, complete=len(existing) + added, expected=len(doc["rows"]),
                wall_seconds=perf_counter() - started, db_write_seconds=db_seconds)


def score(args):
    doc, digest = unpack(args.schedule)
    if doc.get("version") in (3, 4, 5):
        raise ValueError("use the organizer CLI to export and verify v3 results")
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
            if info["execution"] == EXECUTION:
                fields = ("forfeited", "competition_score", "competition_rank")
                stored = [tuple(p[key] for key in fields) for p in r["players"]]
                apply_forfeits(r)
                if stored != [tuple(p[key] for key in fields) for p in r["players"]]:
                    raise ValueError("adjudicated result mismatch")
            yield r

    report = summarize(doc["rows"], results(), doc["profile"])
    report["execution"] = info["execution"]
    report["schedule_sha256"] = digest
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return dict(file=str(args.output), standings=[(p["name"], p["total"]) for p in report["standings"]])


def replay(args):
    with closing(connect(args.db)) as conn:
        record = conn.execute("SELECT result,tape FROM games WHERE id=?", (args.id,)).fetchone()
    if not record:
        raise ValueError("unknown match")
    result = json.loads(record[0])
    private = getattr(args, "private", False)
    guard_private_replay(result["map"], args.output, private)
    if result.get("ruling") == "entrant_forfeit":
        raise ValueError("administratively resolved match has no replay")
    registered = load_game("brawl_solo", ["adapter"])
    if result["engine_sha256"] != registered.fingerprint:
        raise ValueError("rules fingerprint mismatch")
    initial, frames = verify_tape(result, record[1], capture=True)
    publish_replay(args.output, dict(replay_version=2 if "setup" in result else 1, initial=initial, frames=frames, result=result), private=private)
    return dict(file=str(args.output), steps=len(frames))


def verify_tape(result, tape, *, capture=False):
    """Re-run authoritative physics. Merge checks can omit the visualization snapshots."""
    registered = registered_game()
    game = registered.create(result["map"], result["seed"], len(result["players"]), **({"setup": result["setup"]} if "setup" in result else {}))
    initial = game.snapshot() if capture else None
    frames = []
    history = json.loads(zlib.decompress(tape))
    for tick, actions in enumerate(history):
        if game.finished() or [i for i, _ in actions] != list(game.active_seats()):
            raise ValueError("unexpected action frame")
        events = game.step(dict(actions))
        if capture:
            frames.append(dict(tick=tick, actions=actions, events=events, state=game.snapshot()))
    if (
        not game.finished()
        or len(history) != result["steps"]
        or game.scores() != [p["score"] for p in result["players"]]
    ):
        raise ValueError("action tape disagrees with result")
    return initial, frames


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="cmd", required=True)
    seal_cmd = subs.add_parser("seal")
    seal_cmd.add_argument("output", type=Path)
    seal_cmd.add_argument("--profile", choices=VARIANTS, default="full")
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
            cmd.add_argument("--calibration", type=Path)
            cmd.add_argument("--executor", choices=["thread", "process"])
            cmd.add_argument("--limit", type=int)
            cmd.add_argument("--init-ms", type=int, default=2000)
            cmd.add_argument("--step-ms", type=int, default=250)
        if name == "score":
            cmd.add_argument("output", type=Path)
    cmd = subs.add_parser("replay")
    cmd.add_argument("db", type=Path)
    cmd.add_argument("id")
    cmd.add_argument("--private", action="store_true", help="allow private maps in an external organizer directory")
    cmd.add_argument("output", type=Path)
    args = cli.parse_args()
    if args.cmd in ("seal", "run"):
        cli.error("archived v2 scheduling/execution is disabled; create or rehearse a Solo event with event_admin")
    if getattr(args, "workers", 1) < 1 or (getattr(args, "limit", None) is not None and args.limit < 0):
        cli.error("invalid batch size")
    if args.cmd == "check":
        doc, digest = unpack(args.schedule)
        result = (dict(matches=len(doc["rows"])) if doc.get("version") in (3, 4, 5) else audit(doc["rows"], doc["profile"])) | dict(commitment=digest)
    else:
        result = {"seal": seal, "run": run, "score": score, "replay": replay}[args.cmd](args)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
