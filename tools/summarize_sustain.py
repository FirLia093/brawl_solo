"""Verify the private fixed-load ledger and summarize one monitored, single-lane capacity run."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from hashlib import file_digest
import json
from math import ceil
from pathlib import Path
import sqlite3
from statistics import mean

from ai_arena.referee import first_request_seat
from isolated import FORMAL_TIMEOUT_LIMIT, GAME_EXCESS_MS, HARD_STEP_MS, STEP_CPU_MS
from tools.bench_referee import benchmark_rows


def distribution(values):
    ordered = sorted(values)
    if not ordered:
        return {"n": 0}
    return {"n": len(ordered), "mean": mean(ordered), **{
        f"p{p}": ordered[ceil(p*len(ordered)/100)-1] for p in (5, 50, 95, 99, 100)}}


def verify_meter(resource):
    trace = resource["meter_trace"]
    replies = trace["replies"]
    rate = trace["cycles_per_ms"]
    numerator, denominator = rate.as_integer_ratio()
    excess, late, first_late, reason = 0, 0, None, None
    cpu = []
    for tick, (previous, current) in enumerate(zip(replies, replies[1:])):
        delta = (current[0] - previous[0]) * denominator
        if reason or delta < 0:
            raise ValueError("CPU readings continue after termination or go backwards")
        cpu.append(delta / numerator)
        if delta > STEP_CPU_MS * numerator:
            late += 1
            excess += delta - STEP_CPU_MS*numerator
            if first_late is None:
                first_late = tick
            if delta > HARD_STEP_MS*numerator:
                reason = "single_step"
            elif late >= FORMAL_TIMEOUT_LIMIT:
                reason = "timeout_count"
            elif excess > GAME_EXCESS_MS*numerator:
                reason = "game_excess"
    if (not replies or trace["exit_cycles"] is None or len(cpu) != resource["cpu_samples"] or
            (late, excess/numerator, reason) !=
            (resource["cpu_timeouts"], resource["cpu_excess_ms"], resource["cpu_termination"]) or
            trace["exit_cycles"] < replies[-1][0] or
            replies[0][0] / rate != resource["init_cpu_ms"] or
            trace["exit_cycles"] / rate != resource["process_cpu_ms"] or
            trace["exit_cycles"] / rate - replies[-1][0] / rate != resource["tail_cpu_ms"]):
        raise ValueError("private CPU ledger differs from native ruling")
    return cpu, first_late, reason


def summarize(root, calibration):
    result_file = root/"run/long-heavy.json"
    profile = json.loads(result_file.read_bytes())
    bench = profile["stats"]
    with calibration.open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != profile["calibration_sha256"]:
            raise ValueError("supplied calibration differs from the one used by the batch")
    rates = json.loads(calibration.read_bytes())["cycles_per_ms"]
    maps = ["solo_m01", "solo_m02", "solo_m03"]
    rows = benchmark_rows(2, bench["matches"], maps, version=bench.get("schedule_version", 4))
    if (profile["profile"] != "long-heavy" or profile["bots"]["a"] != profile["bots"]["b"]
            or profile["measured_only"] or not profile["calibration_passed"] or len(rates) != 2):
        raise ValueError("expected qualified single-lane identical heavy workloads")
    db = root/"run/long-heavy.sqlite"
    anchor = bench["clock_anchor"]
    host_log = root/"capacity-host.jsonl"
    host = [json.loads(line) for line in host_log.read_bytes().splitlines()]
    if not host:
        raise ValueError("missing host observations")
    by_pid = defaultdict(list)
    for snapshot in host:
        time = datetime.fromisoformat(snapshot["utc"]).timestamp() - anchor["unix_seconds"] + anchor["qpc_seconds"]
        for pid in snapshot.get("bot_pids", []):
            threads = [r for r in snapshot.get("threads", []) if r["IDProcess"] == pid]
            if threads:
                by_pid[pid].append((time, threads))

    timings = defaultdict(list)
    per_core = defaultdict(list)
    first_ticks, terminal_ticks, seat_walls = [], [], []
    match_walls_by_outcome = defaultdict(list)
    reasons = defaultdict(Counter)
    by_seat = defaultdict(Counter)
    by_entrant = defaultdict(Counter)
    by_seat_and_core = defaultdict(Counter)
    paired_core_ms = []
    paired_overruns = Counter()
    dispatch_order = Counter()
    ruling_windows = defaultdict(list)
    kernel_window_count = 0
    other_faults = Counter()
    terminated_core_sets = Counter()
    live_threads, matched_seats = [], 0
    segments = []
    previous_pair_cores = None
    steps, raw_count, seat_count = 0, 0, 0
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro", uri=True)) as conn:
        count = conn.execute("SELECT count(*) FROM games").fetchone()[0]
        if count != len(rows) or count != bench["complete"] or bench["workers"] != 1 or conn.execute("SELECT count(*) FROM incidents").fetchone()[0]:
            raise ValueError("expected a complete single-lane run without host incidents")
        marks = bench["committed_games_and_elapsed_seconds"]
        if [n for n,t in marks] != list(range(1,count+1)):
            raise ValueError("incomplete commit history")
        for i, (record,) in enumerate(conn.execute("SELECT result FROM games ORDER BY rowid")):
            game = json.loads(record)
            row = rows[i]
            if (any(game[k] != row[j] for k,j in (("match_id","id"),("map","map"),("seed","seed"),("setup","setup")))
                    or [p["id"] for p in game["players"]] != row["seats"]):
                raise ValueError("committed match differs from its expected mirrored scenario")
            actual = {p["id"]: p["resources"]["logical_cpu"] for p in game["players"]}
            if (set(map(str, actual.values())) != set(rates) or
                    (i % 2 and any(actual[name] == previous_pair_cores[name] for name in actual))):
                raise ValueError("expected both calibrated cores and a swap for the second leg")
            previous_pair_cores = actual
            terminated = sum(any(fault["terminal"] for fault in player["faults"]) for player in game["players"])
            match_walls_by_outcome[terminated].append(game["referee_wall_seconds"]["match_total"])
            if i % max(1,ceil(count/4)) == 0:
                segments.append(dict(games=0, wall_seconds=0, charged_ms=[], terminations=0))
            segment = segments[-1]
            segment["games"] += 1
            segment["wall_seconds"] += marks[i][1] - (marks[i-1][1] if i else 0)
            steps += game["steps"]
            paired = []
            concurrent_cpu = {}
            stopped_cores = []
            for seat, player in enumerate(game["players"]):
                r = player["resources"]
                trace = r["meter_trace"]
                if trace["cycles_per_ms"] != rates[str(r["logical_cpu"])]:
                    raise ValueError("charged rate differs from the supplied per-core calibration")
                cpu, first, reason = verify_meter(r)
                terminal = [f["code"] for f in player["faults"] if f["terminal"]]
                if bool(reason) != ("cpu_timeout" in terminal):
                    raise ValueError("recorded CPU termination differs from the fault ruling")
                other_faults.update(code for code in terminal if code != "cpu_timeout")
                by_seat[seat][reason or "no_cpu_termination"] += 1
                by_entrant[player["id"]][reason or "no_cpu_termination"] += 1
                by_seat_and_core[f"{seat}@{r['logical_cpu']}"][reason or "no_cpu_termination"] += 1
                concurrent_cpu[r["logical_cpu"]] = cpu
                kernel = trace.get("kernel_cpu_windows", [])
                kernel_window_count += len(kernel)
                for start, end in zip(kernel, kernel[1:]):
                    a, ta, ka = start
                    b, tb, kb = end
                    if not (0 <= a < b < len(cpu) and ta <= tb and ka <= kb):
                        raise ValueError("invalid private kernel CPU window")
                    if cpu[b] > STEP_CPU_MS:
                        ruling_windows["ticks"].append(b-a)
                        ruling_windows["charged_ms"].append(sum(cpu[a+1:b+1]))
                        ruling_windows["os_process_ms"].append(kb-ka)
                        ruling_windows["elapsed_ms"].append((tb-ta)*1000)
                if first is not None:
                    first_ticks.append(first)
                if reason:
                    stopped_cores.append(r["logical_cpu"])
                    terminal_ticks.append(len(cpu)-1)
                    segment["terminations"] += 1
                    reasons[r["logical_cpu"]][reason] += 1
                per_core[r["logical_cpu"]].extend(cpu)
                segment["charged_ms"].extend(cpu)
                raw_count += len(trace["replies"])
                t = trace["transport_qpc_seconds"]
                if not (len(t["enqueued"]) >= len(t["write_start"]) >= len(t["flushed"]) and
                        len(t["read_and_sampled"]) >= len(trace["replies"])):
                    raise ValueError("inconsistent private transport samples")
                paired.append(t)
                seat_count += 1
                for key1,key2,label in (("enqueued","write_start","queue_wait_us"),("write_start","flushed","write_and_flush_us")):
                    timings[label].extend((b-a)*1e6 for a,b in zip(t[key1],t[key2]))
                timings["read_to_sample_us"].extend((b-a)*1e6 for a,b in t["read_and_sampled"])
                if t["enqueued"] and t["read_and_sampled"]:
                    start, end = t["enqueued"][0],t["read_and_sampled"][-1][1]
                    samples = [threads for when,threads in by_pid[trace["process_id"]] if start <= when <= end]
                    matched_seats += bool(samples)
                    for threads in samples:
                        live_threads.extend(tr["ContextSwitchesPersec"] for tr in threads)
                seat_walls.extend(us/1000 for _,us in trace["replies"][1:])
            for key in ("enqueued","write_start","flushed"):
                timings["seat1_minus_seat0_"+key+"_us"].extend(
                    (b-a)*1e6 for a,b in zip(paired[0][key],paired[1][key]))
            for step, (a,b) in enumerate(zip(paired[0]["enqueued"],paired[1]["enqueued"])):
                first = first_request_seat(row["setup"], max(0, step-1))
                label = "tied" if a == b else "expected" if int(b < a) == first else "reversed"
                dispatch_order[label] += 1
            lower, higher = sorted(concurrent_cpu)
            for a,b in zip(concurrent_cpu[lower],concurrent_cpu[higher]):
                paired_core_ms.append(b-a)
                paired_overruns[int(a > STEP_CPU_MS) + int(b > STEP_CPU_MS)] += 1
            terminated_core_sets[",".join(map(str,sorted(stopped_cores))) or "neither"] += 1
    if raw_count != bench["private_meter_replies"] or steps != bench["ticks"]:
        raise ValueError("summary differs from persistent database")
    for segment in segments:
        segment["cpu_ms"] = distribution(segment.pop("charged_ms"))
    with db.open("rb") as f, host_log.open("rb") as h:
        db_hash, log_hash = file_digest(f, "sha256").hexdigest(), file_digest(h, "sha256").hexdigest()
    skew = timings["seat1_minus_seat0_flushed_us"]
    projection = {}
    for seeds in (2, 4, 6):
        games = 45 * 3 * seeds * 5 * 4 * 2
        overhead = (bench["wall_seconds"] - sum(map(sum,match_walls_by_outcome.values()))) / count
        running = match_walls_by_outcome[0]
        projection[seeds] = dict(matches=games, wall_hours=games/count*bench["wall_seconds"]/3600,
                                 all_controlled_hours=games*(mean(running)+overhead)/3600 if running else None,
                                 ledger_gib=games/count*db.stat().st_size/(1024**3))
    initial_plan = json.loads((root/"environment.json").read_text("utf-8-sig"))["plan"]
    final_plan = (root/"final-plan.txt").read_text("utf-8-sig").strip()
    host_times = [datetime.fromisoformat(s["utc"]) for s in host]
    return dict(matches=count, seats=seat_count, steps=steps, metered_replies=raw_count,
                environment={key:profile[key] for key in ("cpu_model","os","python","calibration_sha256","bots")},
                database_sha256=db_hash, host_log_sha256=log_hash, database_bytes=db.stat().st_size,
                wall_seconds=bench["wall_seconds"], terminations_by_core=dict(reasons), cpu_timeouts=bench["cpu_timeouts"],
                by_seat=dict(by_seat), by_entrant=dict(by_entrant), other_terminal_faults=dict(other_faults),
                by_seat_and_core=dict(by_seat_and_core), paired_higher_minus_lower_core_ms=distribution(paired_core_ms),
                cpu_terminated_cores_per_game=dict(terminated_core_sets),
                runtime_core_counts=bench["runtime_core_counts"], mirror_pairs=bench["core_pairs_checked"],
                map_counts=bench["map_counts"], hero_counts=bench["hero_counts"], kit_counts=bench["kit_counts"],
                replay_verifications=bench["replay_verifications"], db_write_seconds=bench["db_write_seconds"],
                match_walls_by_number_terminated={k:distribution(v) for k,v in match_walls_by_outcome.items()},
                per_core_ms={k:distribution(v) for k,v in per_core.items()}, first_overrun_tick=distribution(first_ticks),
                cpu_terminal_tick=distribution(terminal_ticks), segments=segments,
                schedule_version=bench.get("schedule_version", 4), paired_enqueue_order=dict(dispatch_order),
                paired_steps_by_number_over_budget=dict(paired_overruns), os_process_clock_samples=kernel_window_count,
                windows_ending_in_overrun={k:distribution(v) for k,v in ruling_windows.items()},
                transport={k:distribution(v) for k,v in timings.items()},
                absolute_flush_skew_us=distribution([abs(v) for v in skew]),
                seat1_flushed_later=sum(v > 0 for v in skew), reply_wall_ms=distribution(seat_walls),
                host_samples=len(host), first_snapshot_utc=host[0]["utc"], last_snapshot_utc=host[-1]["utc"],
                snapshot_gap_seconds=distribution([(b-a).total_seconds() for a,b in zip(host_times,host_times[1:])]),
                matched_seats=matched_seats, ten_entrant_projection=projection,
                observed_thread_lifetime_switch_counts=distribution(live_threads),
                ac_samples=sum(s.get("power_online")==[True] for s in host), host_read_errors=sum(len(s["errors"]) for s in host),
                same_power_plan_at_end=initial_plan.strip()==final_plan,
                firmware_temperature_samples=distribution([s["firmware_cpu_reading"] for s in host
                                                          if s.get("firmware_cpu_reading") is not None]),
                cpu_temperature_sensor_status=json.loads((root/"sensor-status.json").read_text("utf-8-sig")),
                system_queue=distribution([s["scheduler"]["ProcessorQueueLength"] for s in host if s.get("scheduler")]),
                per_logical_cpu={k:{"busy_percent":distribution([c["PercentProcessorTime"] for c in v]),
                                    "frequency_mhz":distribution([c["ActualFrequency"] for c in v])}
                                 for k,v in group_cores(host).items()})


def group_cores(host):
    grouped = defaultdict(list)
    for sample in host:
        for core in sample.get("cores", []):
            grouped[core["Name"]].append(core)
    return grouped


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("private_run", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--calibration", type=Path, required=True, help="independently retained per-core calibration")
    args = cli.parse_args()
    report = summarize(args.private_run, args.calibration)
    with args.output.open("x", encoding="utf8", newline="\n") as out:
        json.dump(report, out, indent=2, ensure_ascii=False)
        out.write("\n")
