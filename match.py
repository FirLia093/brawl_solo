"""Run and analyze public mirror Solo matches."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from itertools import product
import os
from pathlib import Path
from threading import Lock
from statistics import mean
import subprocess
import sys
from time import perf_counter
from uuid import uuid4

import build
from ai_arena.data import publish_replay, read_document, sha256, shareable_result
from ai_arena.referee import Match, Player, play, verify_replay
from ai_arena.registry import load_game
from ai_arena.runner import Artifact
from cpu_policy import Calibration
from hero_catalog import HERO_CATALOG
from isolated import MEMORY_MIB, STEP_CPU_MS, apply_forfeits, play_official
from local_metrics import MeasuredLocalBot
from engine.maps import MAPS
from view import export

ROOT = build.ROOT
PUBLIC_MAPS = tuple(name for name in ("solo_m01", "solo_m02", "solo_m03")
                    if name in MAPS and len(MAPS[name]["spawns"]) == 2)
PRACTICE = {"weak": "novice", "mid": "navigator", "strong": "tracker"}
TIMEOUTS = {"timeout", "wall_timeout", "init_cpu_timeout", "cpu_timeout"}
CRASHES = {"crash", "exited", "pipe_closed", "start_failed", "invalid_executable"}


@dataclass(frozen=True)
class Scenario:
    map: str
    seed: int
    initial: int
    hero: int
    gadget: int
    star: int
    spawn_a: int
    pair: int
    flipped: bool


def resolve(name, role, mode):
    if name == "template":
        path = ROOT / "sdk" / "player.cpp"
    elif name in PRACTICE:
        path = ROOT / "bots" / f"{name}.exe"
        if not path.is_file():
            raise ValueError(f"正式陪练 {name} 尚未安装。工程测试可使用 novice、navigator 或 tracker。")
    elif name in PRACTICE.values():
        path = ROOT / "bots" / f"{name}.py"
        if mode == "formal":
            raise ValueError("正式资源模式需要原生程序")
        if not path.is_file():
            base = (ROOT / "practice.py").read_text(encoding="utf-8").rsplit("    serve()", 1)[0]
            content = (base + f"    serve({list(PRACTICE.values()).index(name)})\n").encode("utf-8")
            return Player(role, Artifact("python", content, sha256(content))), dict(
                input=name, artifact=f"practice.py ({name})", sha256=sha256(content))
    else:
        path = Path(name).resolve()
    detail = (build.compile_source(path) if path.suffix.lower() in {".cpp", ".cc", ".cxx"}
              else {"artifact": str(path)})
    artifact = Artifact.read(Path(detail["artifact"]))
    if mode == "formal" and (artifact.kind != "native" or not artifact.content.startswith(b"MZ")):
        raise ValueError(f"{name} 需要 Windows 原生可执行文件")
    return Player(role, artifact), detail | {"input": name, "sha256": artifact.digest}


def plan(args):
    seeds = getattr(args, "seeds", None)
    if sum(x is not None for x in (seeds, args.seed, args.initial)) > 1:
        raise ValueError("choose one of --seed, --seeds and --initial")
    if seeds is None:
        seeds = ([args.seed] if args.seed is not None else list(range(6)) if args.initial == "all"
                 else [int(args.initial or 0)])
    if not seeds or any(type(s) != int or not 0 <= s < 2**64 for s in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("expected distinct uint64 seeds")
    kit, heroes, sides = 0, [0, 0], [0, 1]
    first_side = sides[0] if args.side is None else args.side
    check = args.command == "check"
    compare = args.command == "compare"
    batch = args.command in ("check", "compare", "duel")

    def select(raw, default, choices):
        return choices if raw == "all" or (raw is None and default == "all") else (
            default if raw is None else int(raw),
        )

    maps = PUBLIC_MAPS if args.map == "all" else (args.map or PUBLIC_MAPS[0],)
    all_kits = check or compare or args.hero == "all"
    settings = list(product(
        maps, select(args.hero, "all" if check or compare else heroes[0], range(len(HERO_CATALOG))),
        select(args.gadget, "all" if all_kits else kit // 2 + 1, (1, 2)),
        select(args.star, "all" if all_kits else kit % 2 + 1, (1, 2)),
        seeds,
    ))
    swapped = check or compare or (batch and not args.no_swap)
    width = 2 if swapped else 1
    default_games = len(settings) * width
    games = args.games if args.games is not None else default_games
    if games < default_games or games % width:
        raise ValueError(f"--games 至少为 {default_games}，并须为 {width} 的倍数以覆盖所选场景")

    setups = []
    for pair in range(games // width):
        map_id, hero, gadget, star, variant = settings[pair % len(settings)]
        if batch and args.initial is None and args.seed is None and getattr(args, "seeds", None) is None:
            variant += pair // len(settings)
        setup_seed = variant
        for flipped in range(width):
            setups.append(Scenario(map_id, setup_seed, variant, hero, gadget, star,
                                   first_side ^ flipped, pair, bool(flipped)))
    return setups


def verdict(player, mode):
    faults = {f["code"] for f in player["faults"]}
    resources = player.get("resources", {})
    warnings = []
    peak = resources.get("peak_commit_bytes")
    if peak is not None and peak >= MEMORY_MIB * 1024**2 * .8:
        warnings.append("峰值提交内存达到正式上限的 80%")
    # GetProcessTimes is too coarse for a reliable 10 ms single-step comparison.
    metric = resources.get("cpu_max_ms" if mode == "formal" else "cpu_mean_ms")
    if metric is not None and metric >= STEP_CPU_MS * .8:
        warnings.append("CPU 达到单步预算的 80%" if mode == "formal" else "近似平均 CPU 达到单步预算的 80%")
    if faults & CRASHES:
        status = "程序退出或崩溃"
    elif faults & TIMEOUTS:
        status = "超时"
    elif faults & {"illegal_action", "protocol", "output_limit", "unsolicited_output"}:
        status = "非法动作或协议错误"
    elif faults:
        status = "运行故障"
    elif warnings:
        status = "资源警告"
    else:
        status = "正常运行"
    return dict(status=status, warnings=warnings,
                initialized=all(f["tick"] is not None for f in player["faults"]),
                completed_without_fallback=not player["faults"],
                cpu_memory_measured=metric is not None and peak is not None)


def summarize(rows, role):
    players = [row["players"][role] for row in rows if "players" in row]
    cpu = [p["resources"]["process_cpu_ms"] for p in players
           if p.get("resources", {}).get("process_cpu_ms") is not None]
    return dict(
        planned=len(rows), completed=len(players),
        **{outcome: sum(p["outcome"] == outcome for p in players)
           for outcome in ("win", "draw", "loss", "both_forfeited")},
        points_mean=mean(p["competition_score"] for p in players) if players else None,
        cpu_ms_mean=mean(cpu) if cpu else None, cpu_ms_total=sum(cpu) if cpu else None,
        cpu_games=len(cpu), faults=sum(len(p["faults"]) for p in players),
        faulty_games=sum(bool(p["faults"]) for p in players),
    )


def run(args):
    setups = plan(args)
    if args.mode == "formal" and os.name != "nt":
        raise ValueError("正式模式需要 Windows x64。参阅 README 的主办方正式测试流程。")
    workers = min(args.workers, len(setups))
    if args.mode == "formal":
        workers = min(workers, len({setup.pair for setup in setups}))
        slots = Calibration(args.calibration).slots(2, workers)
        locks = [Lock() for slot in slots]
    opponent = args.opponent or ("template" if args.mode == "formal" else "novice")
    a, a_info = resolve(args.source, "A", args.mode)
    b, b_info = resolve(opponent, "B", args.mode)
    registered = load_game("brawl_solo", ["adapter"])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = (args.out or Path(".runs") / f"{args.command}-{stamp}-{uuid4().hex[:8]}").resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(f"{args.mode.upper()} · {len(setups)} 局 · {workers} 并发 · {out}", flush=True)

    def execute(task):
        index, setup = task
        entries = (b, a) if setup.flipped else (a, b)
        job = Match(registered, setup.map, setup.seed, entries, id=f"local-{index:05d}",
                    setup=dict(hero=setup.hero, kit=(setup.gadget-1)*2 + setup.star-1,
                               spawn_indices=[setup.spawn_a ^ setup.flipped, 1 ^ setup.spawn_a ^ setup.flipped]))
        row = vars(setup) | {"match_id": job.id}
        start = perf_counter()
        try:
            if args.mode == "formal":
                slot = setup.pair % workers
                with locks[slot]:
                    result, replay = play_official(job, slots[slot], record=args.replays,
                                                  pair_leg=f"local-{setup.pair}-{int(setup.flipped)}")
            else:
                result, replay = play(job, args.replays, session_factory=MeasuredLocalBot)
                apply_forfeits(result)
            replay_info = None
            if replay is not None:
                if args.command == "check":
                    verify_replay(replay, registered)
                path = out / f"{job.id}.json.gz"
                publish_replay(path, replay)
                replay_info = dict(path=path.name, sha256=sha256(path.read_bytes()),
                                   resimulated=args.command == "check")
            forfeited = all(player["forfeited"] for player in result["players"])
            row.update(result=result, steps=result["steps"], replay=replay_info, players={})
            for player in result["players"]:
                score = player["competition_score"]
                outcome = ("both_forfeited" if forfeited else "win" if score == 100 else
                           "draw" if score == 50 else "loss")
                row["players"][player["id"]] = player | verdict(player, args.mode) | {"outcome": outcome}
        except (OSError, RuntimeError, ValueError) as exc:
            row["error"] = str(exc)
        row["wall_seconds"] = perf_counter() - start
        return row

    with ThreadPoolExecutor(max_workers=workers) as executor:
        rows = list(executor.map(execute, enumerate(setups)))

    groups = {"hero": {}, "loadout": {}, "map": {}, "loadout_by_map": {}}
    for row in rows:
        hero = str(row["hero"])
        loadout = f"{hero}/G{row['gadget']}S{row['star']}"
        for dimension, key in (("hero", hero), ("loadout", loadout), ("map", row["map"]),
                               ("loadout_by_map", f"{row['map']}/{loadout}")):
            groups[dimension].setdefault(key, []).append(row)
    summary = {role: summarize(rows, role) for role in ("A", "B")}
    breakdown = {
        dimension: {key: {role: summarize(members, role) for role in ("A", "B")}
                    for key, members in values.items()}
        for dimension, values in groups.items()
    }
    coverage = {}
    if args.command == "check":
        for key, members in groups["loadout_by_map"].items():
            recorded = [row for row in members if "players" in row]
            statuses = sorted({row["players"]["A"]["status"] for row in recorded})
            uncovered = len(members) - len(recorded)
            if uncovered:
                statuses.append("尚未覆盖")
            coverage[key] = dict(
                statuses=statuses, uncovered_games=uncovered,
                unmeasured_games=sum(not row["players"]["A"]["cpu_memory_measured"] for row in recorded),
                sides_completed=sorted({row["spawn_a"] for row in recorded
                                        if row["players"]["A"]["completed_without_fallback"]
                                        and not row["players"]["B"]["faults"] and row["replay"]["resimulated"]}),
            )
    publish_replay(out / "report.json", dict(
        command=args.command, mode=args.mode, workers=workers, inputs={"A": a_info, "B": b_info},
        summary=summary, breakdown=breakdown, coverage=coverage, games=rows,
    ))
    print_report(args, rows, summary, groups, breakdown, out)
    return int(any("error" in row or row["players"]["A"]["faults"] or row["players"]["B"]["faults"]
                   for row in rows))


def format_stats(stats):
    points = stats["points_mean"]
    cpu = stats["cpu_ms_mean"]
    points_text = f"{points:.2f}" if points is not None else "未覆盖"
    cpu_text = f"{cpu:.2f} ms/局" if cpu is not None else "未测"
    return (f"胜/平/负 {stats['win']}/{stats['draw']}/{stats['loss']} · 双弃 {stats['both_forfeited']} · "
            f"平均积分 {points_text} · CPU {cpu_text} · 故障 {stats['faults']} 次 · "
            f"完成 {stats['completed']}/{stats['planned']}")


def print_report(args, rows, summary, groups, breakdown, out):
    def describe(row):
        if "error" in row:
            return f"边{row['spawn_a']} 尚未覆盖 ({row['error']})"
        p = row["players"]["A"]
        resources = p.get("resources", {})
        codes = sorted({f["code"] for f in p["faults"]})
        detail = ", ".join(codes + p["warnings"])
        peak = resources.get("peak_commit_bytes")
        cpu = resources.get("cpu_mean_ms")
        peak_text = f"{peak / 1024**2:.2f} MiB" if peak is not None else "未测"
        cpu_text = f"{cpu:.3f} ms/步" if cpu is not None else "未测"
        path = row["replay"]["path"] if row["replay"] else "未生成"
        ref = row["players"]["B"]
        referee_faults = ", ".join(sorted({f["code"] for f in ref["faults"]}))
        return (f"边{row['spawn_a']} {p['status']}{f' ({detail})' if detail else ''} · "
                f"INIT {'通过' if p['initialized'] else '失败'} · {row['steps']} 步 · CPU {cpu_text} · "
                f"内存 {peak_text} · 回放 {path}"
                + (f" · 对手故障 {referee_faults}" if referee_faults else ""))

    for role, stats in summary.items():
        print(f"{role} · {format_stats(stats)}")
    if args.command in ("check", "duel", "compare"):
        for hero, roles in breakdown["hero"].items():
            print(f"{HERO_CATALOG[int(hero)]['hero_name']} ({hero}) · A {format_stats(roles['A'])}")
        for key, roles in breakdown["loadout_by_map"].items():
            print(f"{key} · A {format_stats(roles['A'])}")
            if args.command == "check":
                for row in groups["loadout_by_map"][key]:
                    print("  " + describe(row))
        for key, roles in breakdown["map"].items():
            print(f"{key} · A {format_stats(roles['A'])}")
    else:
        for row in rows:
            print(describe(row))
    print(f"报告 {out / 'report.json'}")


def replay_command(args):
    digest = sha256(args.file.read_bytes())
    if args.sha256 and digest != args.sha256.lower():
        raise ValueError("回放 SHA-256 与主办方记录不一致")
    replay = read_document(args.file)
    registry = load_game("brawl_solo", ["adapter"])
    if args.verify_only:
        result = verify_replay(replay, registry)
    else:
        result = replay["result"]
    if "competition_score" in result["players"][0]:
        marked = [{key: p.get(key) for key in ("competition_score", "competition_rank", "forfeited")}
                  for p in result["players"]]
        regraded = deepcopy(result)
        apply_forfeits(regraded)
        if marked != [{key: p[key] for key in item}
                      for p, item in zip(regraded["players"], marked)]:
            raise ValueError("回放技术弃权积分不一致")
    if args.result:
        trusted = read_document(args.result)
        if trusted != result and shareable_result(trusted, replay=True) != result:
            raise ValueError("回放结果与指定的主办方记录不一致")
    if not args.verify_only:
        name = args.file.name.removesuffix(".gz").removesuffix(".json") + ".html"
        output = args.html or args.file.with_name(name)
        export(replay, output, private=getattr(args, "private", False))
        print(f"浏览器打开 {output.resolve()}")
    print(f"复算通过 · {result['match_id']} · {result['steps']} 步 · SHA-256 {digest}")
    return 0


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("需要正整数")
    return number


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "play", "duel", "compare", "profile"):
        cmd = sub.add_parser(name)
        cmd.add_argument("source")
        cmd.add_argument("opponent", nargs=None if name == "compare" else "?")
        cmd.add_argument("--mode", choices=("fast", "formal"), default="fast")
        cmd.add_argument("--calibration", type=Path, default=Path("calibration.json"))
        cmd.add_argument("--map", choices=(*PUBLIC_MAPS, *(("all",) if name in ("duel", "compare", "check") else ())))
        seed_options = cmd.add_mutually_exclusive_group()
        if name in ("duel", "compare", "check"):
            seed_options.add_argument("--seeds", type=int, nargs="+", help="同图共同测试种子列表，逐一完整换边")
        seed_options.add_argument("--seed", type=int, help="非负裁判初态种子")
        cmd.add_argument("--side", type=int, choices=(0, 1), help="A 在首局的出生侧")
        seed_options.add_argument("--initial", choices=tuple(map(str, range(6))) + (
            ("all",) if name in ("duel", "compare", "check") else ()))
        if name != "check":
            also_all = ("all",) if name in ("duel", "compare") else ()
            cmd.add_argument("--hero", choices=tuple(map(str, HERO_CATALOG)) + also_all)
            cmd.add_argument("--gadget", choices=("1", "2") + also_all)
            cmd.add_argument("--star", choices=("1", "2") + also_all)
        if name in ("duel", "compare"):
            cmd.add_argument("--games", type=positive)
        if name == "duel":
            cmd.add_argument("--no-swap", action="store_true")
        cmd.add_argument("--workers", type=positive, default=1)
        cmd.add_argument("--out", type=Path, help="结果目录，必须尚不存在")
        if name == "check":
            cmd.set_defaults(replays=True)
        else:
            cmd.add_argument("--replays", action=argparse.BooleanOptionalAction,
                             default=name in ("play", "compare"))
        cmd.set_defaults(hero=None, gadget=None, star=None, games=None, no_swap=False)
    cmd = sub.add_parser("replay")
    cmd.add_argument("file", type=Path)
    render = cmd.add_mutually_exclusive_group()
    render.add_argument("--html", type=Path)
    render.add_argument("--verify-only", action="store_true")
    cmd.add_argument("--private", action="store_true", help="在主办私有目录渲染隐藏图")
    cmd.add_argument("--sha256", help="主办方发布的回放文件 SHA-256")
    cmd.add_argument("--result", type=Path, help="可信裁判结果 JSON")
    args = parser.parse_args()
    try:
        return replay_command(args) if args.command == "replay" else run(args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"错误 · {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
