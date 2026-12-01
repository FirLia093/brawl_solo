from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .batch import load_batch, run_batch
from .build import build_cpp, find_compiler
from .data import encode, publish_replay, read_document
from .referee import Limits, Match, Player, play, verify_replay
from .registry import load_game
from .runner import Artifact


def _parser():
    parser = argparse.ArgumentParser(prog="python -m ai_arena", description="Headless competition tools")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="report Python and the available C++ compiler")
    check.add_argument("--compiler")
    build = commands.add_parser("build", help="compile a trusted standalone C++17 submission")
    build.add_argument("source", type=Path)
    build.add_argument("--header", type=Path, action="append", default=[])
    build.add_argument("--cache", type=Path, default=Path("build"))
    build.add_argument("--compiler")
    build.add_argument("--timeout", type=int, default=120)
    single = commands.add_parser("play", help="run one match")
    single.add_argument("--game", required=True)
    single.add_argument("--map", required=True)
    single.add_argument("--seed", type=int, default=0)
    single.add_argument("--id", default="")
    single.add_argument("--bot", required=True, action="append", metavar="ID=PATH")
    single.add_argument("--init-ms", type=int, default=Limits.init_ms)
    single.add_argument("--step-ms", type=int, default=Limits.step_ms)
    single.add_argument("--replay", type=Path)
    batch = commands.add_parser("batch", help="stream results for a fixed JSON manifest")
    batch.add_argument("manifest", type=Path)
    batch.add_argument("--workers", type=int, default=1)
    batch.add_argument("--replay-dir", type=Path)
    replay = commands.add_parser("replay", help="read a replay, optionally replaying its actions through the adapter")
    replay.add_argument("file", type=Path)
    mode = replay.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--full", action="store_true")
    for command in (build, single, batch):
        command.add_argument("--trusted-local", action="store_true", required=True,
                             help="use local fixtures or programs you trust")
    for command in (single, batch, replay):
        command.add_argument("--adapter", action="append", default=[], metavar="MODULE",
                             help="organizer-owned Python module exporting SPEC and create")
    return parser


def _player(value: str) -> Player:
    name, delimiter, path = value.partition("=")
    if not delimiter or not name.strip() or not path:
        raise ValueError("--bot requires ID=PATH")
    return Player(name, Artifact.read(Path(path)))


def _execute(args):
    if args.command == "check":
        try:
            compiler = find_compiler(args.compiler)
            toolchain = {"path": str(compiler.path), "version": compiler.version}
        except ValueError as exc:
            toolchain = {"available": False, "reason": str(exc)}
        yield {"arena": __version__, "python": sys.version.split()[0], "compiler": toolchain}
    elif args.command == "build":
        yield build_cpp(args.source, args.header, args.cache, find_compiler(args.compiler), args.timeout)
    elif args.command == "play":
        if args.replay is not None and args.replay.exists():
            raise FileExistsError(f"replay already exists: {args.replay}")
        game = load_game(args.game, args.adapter)
        match = Match(game, args.map, args.seed, tuple(map(_player, args.bot)),
                      Limits(args.init_ms, args.step_ms), args.id,
                      dict(hero=0, kit=0, spawn_indices=[0, 1]) if args.game == "brawl_solo"
                      and args.map.startswith("solo_m") else None)
        result, replay = play(match, record=args.replay is not None)
        if args.replay is not None:
            publish_replay(args.replay, replay)
        yield result
    elif args.command == "batch":
        yield from run_batch(load_batch(args.manifest, args.adapter), args.workers, args.replay_dir)
    elif args.command == "replay":
        replay = read_document(args.file)
        if args.verify:
            result = verify_replay(replay, load_game(replay["result"]["game"], args.adapter))
            yield {"verified": True, "result": result}
        else:
            yield replay if args.full else replay["result"]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = _parser().parse_args()
    try:
        for value in _execute(args):
            print(encode(value), flush=True)
    except (KeyError, TypeError, ValueError, OSError, ImportError, AttributeError) as exc:
        print(f"arena: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
