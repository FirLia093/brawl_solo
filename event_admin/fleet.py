"""Offline distribution of complete mirror pairs to trusted, separately calibrated judges."""
from argparse import Namespace
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

import league
from ai_arena.runner import Artifact
from cpu_policy import Calibration, checked_rates, repeat_passed, require_current_timing
from isolated import EXECUTION, WALL_LIMITS, paired_slot
from .common import database, digest, encode, read, save, write
from .control import audit, state_at
from .freeze import check
from .results import inputs
from .scoring import points
from .solo import referee_profile


def _meter_path(root, index):
    return root / f"meter-{index}.json"


def freeze_nodes(root, config, formal):
    """Replace local filenames with ordered commitments. Nulls model public dry runs only."""
    nodes = config["judge_nodes"]
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= config["games"] // 2:
        raise ValueError("supply at least two judges and one complete pair per judge")
    if not formal and all(node is None for node in nodes):
        return None
    if not all(isinstance(node, str) and node for node in nodes):
        raise ValueError("supply a double calibration for every judge")
    materials, machines = [], set()
    hardware = None
    for path in nodes:
        raw = Path(path).read_bytes()
        meter = json.loads(raw)
        host = meter["host"]
        rates = checked_rates(meter, host)
        if not repeat_passed(meter) or len(rates) != 2 * config["workers"]:
            raise ValueError("judge needs two passes on the exact core set")
        profile = ({k: v for k, v in host.items() if k != "machine"}, list(rates),
                   meter["samples"], meter["soak_seconds"], meter.get("load_sync"), meter.get("timing"))
        if hardware is not None and hardware != profile:
            raise ValueError("different judge hardware, platform or calibration conditions")
        hardware = profile
        name = host["machine"].casefold()
        if not name or name in machines:
            raise ValueError("duplicate judge machine")
        machines.add(name)
        materials.append(raw)
    if formal:
        for raw in materials:
            require_current_timing(json.loads(raw))
    config["judge_nodes"] = [digest(raw) for raw in materials]
    for i, raw in enumerate(materials):
        save(_meter_path(root, i), raw)
    return digest(encode(config["judge_nodes"]))


def partitions(doc):
    """Use the same per-opponent rotation as local cores, before any resume filtering."""
    count = doc["distribution"]["nodes"]
    parts = [[] for _ in range(count)]
    for i, row in league.slot_assignments(doc["rows"], count):
        parts[i].append(row)
    if any(not part or len(part) % 2 for part in parts):
        raise ValueError("empty or incomplete judge partition")
    return parts


def _ticket(doc, checksum, binding, players, nodes, index):
    return dict(version=1, node=index, schedule=checksum, event_binding=binding, players=players,
                engine=doc["rules"], execution=doc["referee"]["execution"], meters=nodes,
                calibration_sha256=doc["referee"]["calibration_sha256"])


def _sealed(root, state):
    if not state["rehearsal"]:
        from .readiness import require_approved_release
        require_approved_release()
    manifest = check(root, state)
    paths, binding = inputs(root, state, manifest)
    doc, checksum = league.unpack(root / "schedule.json.gz")
    if "distribution" not in doc or checksum != manifest["schedule_sha256"]:
        raise ValueError("a frozen distributed event is required")
    players = {p: digest((root / path).read_bytes()) if path else None for p, path in paths.items()}
    nodes = manifest["config"]["judge_nodes"]
    tickets = [_ticket(doc, checksum, binding, players, nodes, i) for i in range(len(nodes))]
    return doc, paths, tickets


def dispatch(root, destination):
    with state_at(root, True) as state:
        doc, paths, tickets = _sealed(root, state)
        parts = partitions(doc)
        destination.mkdir(parents=True, exist_ok=False)
        tasks = []
        for i, ticket in enumerate(tickets):
            folder = destination / str(i)
            folder.mkdir()
            if ticket["meters"][i]:
                raw = _meter_path(root, i).read_bytes()
                if digest(raw) != ticket["meters"][i]:
                    raise ValueError("node calibration changed")
                save(folder / "calibration.json", raw)
            save(folder / "schedule.json.gz", (root / "schedule.json.gz").read_bytes())
            for seat, path in paths.items():
                if path:
                    save(folder / (ticket["players"][seat] + ".exe"), (root / path).read_bytes())
            write(folder / "ticket.json", ticket)
            tasks.append(dict(node=i, games=len(parts[i]), ticket_sha256=digest(encode(ticket))))
        state["evaluation_started"] = True
        audit(state, "dispatch", tasks=tasks)
        return tasks


def _receipt(conn, identity, ids):
    """Commit to the logical rows, independent of SQLite page order, paths and timestamps."""
    if league.identity(conn) != identity or conn.execute("SELECT count(*) FROM run").fetchone()[0] != 1:
        raise ValueError("node database identity mismatch")
    if conn.execute("SELECT 1 FROM incidents").fetchone():
        raise ValueError("node has unresolved incidents")
    actual = [row[0] for row in conn.execute("SELECT id FROM games ORDER BY id")]
    if actual != sorted(ids):
        raise ValueError("wrong, missing or duplicate node games")
    checksum = sha256(encode(identity))
    for key, result, tape in conn.execute("SELECT id,result,tape FROM games ORDER BY id"):
        checksum.update(encode([key, digest(result.encode()), digest(tape)]))
    return checksum.hexdigest()


def evaluate(folder, output, expected, limit=None):
    ticket = read(folder / "ticket.json")
    if digest(encode(ticket)) != expected:
        raise ValueError("node ticket does not match the independent dispatch receipt")
    doc, checksum = league.unpack(folder / "schedule.json.gz")
    plan = doc["distribution"]
    i, nodes = ticket["node"], ticket["meters"]
    if not doc["rehearsal"]:
        from .readiness import require_approved_release
        require_approved_release()
    native = ticket["execution"] == EXECUTION
    meter_hash = digest(encode(nodes)) if native else None
    binding = ticket["event_binding"]
    if (type(i) is not int or not 0 <= i < plan["nodes"] or len(nodes) != plan["nodes"]
            or binding["workers"] != plan["workers_per_node"] or binding["event"] != doc["event"]
            or doc["host"] != league.host_fingerprints() or doc["rules"] != league.registered_game().fingerprint
            or set(ticket["players"]) != set(doc["roster"])
            or doc["referee"] != referee_profile(doc["rehearsal"], meter_hash)
            or ticket != _ticket(doc, checksum, binding, ticket["players"], nodes, i)):
        raise ValueError("node does not match the frozen schedule, host or referee")
    workers = plan["workers_per_node"]
    slots = [None] * workers
    if native:
        path = folder / "calibration.json"
        meter = Calibration(path)
        if digest(path.read_bytes()) != nodes[i]:
            raise ValueError("node meter differs from commitment")
        slots = meter.slots(2, workers, exact=True, require_repeat=True)
    artifacts = {}
    for name, fingerprint in ticket["players"].items():
        artifact = Artifact.read(folder / (fingerprint + ".exe")) if fingerprint else None
        if (artifact.digest if artifact else None) != fingerprint:
            raise ValueError("node binary differs from accepted build")
        artifacts[name] = artifact
    if limit is not None and (limit < 0 or limit % 2):
        raise ValueError("use a nonnegative even limit")
    rows = partitions(doc)[i]
    output.parent.mkdir(parents=True, exist_ok=True)
    with database(output.with_suffix(".writer-lock.sqlite"), True), closing(league.connect(output)) as db:
        stats = league._run_batch(Namespace(workers=workers, limit=limit), db, dict(doc, rows=rows),
                                  ticket, artifacts, WALL_LIMITS, slots, "process")
        if stats["complete"] == len(rows):
            stats["receipt"] = _receipt(db, ticket, [r["id"] for r in rows])
        return stats


def _verify_game(row, result, tape, ticket, slot):
    players = result["players"]
    if (result["match_id"] != row["id"] or result["engine_sha256"] != ticket["engine"]
            or any(result[k] != row[k] for k in ("map", "seed", "setup"))
            or [(p["id"], p["sha256"]) for p in players] !=
               [(seat, ticket["players"][seat]) for seat in row["seats"]]):
        raise ValueError("node result does not match assigned game or binaries")
    points(result)
    if any(p["sha256"] is None for p in players):
        if (result.get("ruling") != "entrant_forfeit" or tape or result["steps"] is not None
                or any(p["forfeited"] != (p["sha256"] is None) for p in players)):
            raise ValueError("incorrect administrative ruling")
        return
    if result.get("ruling") or result["execution"] != ticket["execution"]:
        raise ValueError("unexpected execution or ruling")
    if slot:
        expected = paired_slot(row["id"], row["seats"], slot)
        for p, (cpu, rate) in zip(players, expected, strict=True):
            if "resources" not in p and p["faults"] == [
                    dict(tick=None, code="invalid_executable", terminal=True)]:
                continue
            resource = p["resources"]
            if (resource["logical_cpu"] != cpu or resource["meter_trace"]["cycles_per_ms"] != rate):
                raise ValueError("wrong physical core or CPU meter")
            _verify_cpu(resource, p["faults"])
    league.verify_tape(result, tape)


def _verify_cpu(resource, faults):
    from ai_arena.runner import BotFault
    from isolated import CpuBudget
    trace = resource["meter_trace"]
    budget = CpuBudget(trace["cycles_per_ms"])
    expected = []
    for tick, (sample, wall_us) in enumerate(trace["replies"], start=-1):
        if expected and expected[-1][2]:
            raise ValueError("CPU readings after terminal ruling")
        try:
            budget.account(sample, wall_us / 1000)
        except BotFault as fault:
            expected.append((tick if tick >= 0 else None, fault.code, fault.terminal))
    actual = [(f["tick"], f["code"], f["terminal"]) for f in faults
              if f["code"] in ("init_cpu_timeout", "cpu_timeout")]
    # A malformed late action carries a protocol ruling instead of the CPU fault.
    if expected and any(f["code"] == "protocol" and f["terminal"]
                        and f["tick"] == expected[-1][0] for f in faults):
        expected.pop()
    summary = budget.summary()
    if (actual != expected or trace["exit_cycles"] < budget.previous
            or any(resource[k] != summary[k] for k in summary if k != "init_wall_ms")
            or trace["exit_cycles"] / budget.rate != resource["process_cpu_ms"]
            or resource["process_cpu_ms"] - budget.previous / budget.rate != resource["tail_cpu_ms"]):
        raise ValueError("node CPU evidence differs from ruling")


def _slots(root, ticket):
    workers = ticket["event_binding"]["workers"]
    if ticket["execution"] != EXECUTION:
        return [None] * workers
    i = ticket["node"]
    raw = _meter_path(root, i).read_bytes()
    if digest(raw) != ticket["meters"][i]:
        raise ValueError("frozen node meter changed")
    doc = json.loads(raw)
    rates = list(checked_rates(doc, doc["host"]).items())
    if not repeat_passed(doc) or len(rates) != workers * 2:
        raise ValueError("invalid frozen node meter")
    return [rates[i:i+2] for i in range(0, len(rates), 2)]


def merge(root, output, parts):
    """Import exactly one complete database per frozen node into a fresh master ledger."""
    with state_at(root, True) as state:
        doc, _, tickets = _sealed(root, state)
        if not state.get("evaluation_started") or len(parts) != len(tickets):
            raise ValueError("need one receipt per dispatched node in order")
        receipts = [receipt for path, receipt in parts]
        master = {k: v for k, v in tickets[0].items() if k not in ("meters", "node", "version")}
        master.update(distribution=doc["distribution"], receipts=receipts)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb"):
            pass
        with closing(league.connect(output)) as target, target:
            target.execute("INSERT INTO run VALUES (?)", (league.encode(master),))
            for ticket, rows, (path, receipt) in zip(tickets, partitions(doc), parts, strict=True):
                slots = _slots(root, ticket)
                with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as source:
                    source.execute("BEGIN")
                    if _receipt(source, ticket, [r["id"] for r in rows]) != receipt:
                        raise ValueError("database differs from independent node receipt")
                    for index, row in league.slot_assignments(rows, len(slots)):
                        result, tape = source.execute("SELECT result,tape FROM games WHERE id=?", (row["id"],)).fetchone()
                        _verify_game(row, json.loads(result), tape, ticket, slots[index])
                        target.execute("INSERT INTO games VALUES (?,?,?)", (row["id"], result, tape))
            ledger = _receipt(target, master, [r["id"] for r in doc["rows"]])
        state["merged_ledger"] = ledger
        audit(state, "merge", receipts=receipts, ledger=ledger)
        return dict(matches=len(doc["rows"]), nodes=len(parts), ledger=ledger)


def verify_merged(conn, doc, identity, state):
    if (identity.get("distribution") != doc["distribution"]
            or state.get("merged_ledger") != _receipt(conn, identity, [r["id"] for r in doc["rows"]])):
        raise ValueError("publication requires the complete verified merge")
