from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice
from pathlib import Path

from .data import match_id, publish_replay, read_document
from .referee import Limits, Match, Player, play
from .registry import load_game
from .runner import Artifact


def load_batch(path: Path, modules: list[str]) -> list[Match]:
    path = path.resolve()
    document = read_document(path)
    if not isinstance(document, dict) or type(document.get("batch_version")) is not int or document["batch_version"] != 1:
        raise ValueError("expected a version 1 batch document")
    players, rows = document.get("players"), document.get("matches")
    if not isinstance(players, dict) or not isinstance(rows, list) or not rows:
        raise ValueError("batch requires a players object and a nonempty matches array")
    games = {}
    artifacts = {}
    jobs = []
    ids = set()
    defaults = Limits(**document.get("limits", {}))
    for row in rows:
        game_name, key = row["game"], match_id(row["id"])
        if key.casefold() in ids:
            raise ValueError(f"duplicate match ID: {key}")
        ids.add(key.casefold())
        if game_name not in games:
            games[game_name] = load_game(game_name, modules)
        if not isinstance(row["seats"], list):
            raise ValueError(f"seats must be an array: {key}")
        seats = []
        for name in row["seats"]:
            bot_file = (path.parent / players[name]).resolve()
            if bot_file not in artifacts:
                artifacts[bot_file] = Artifact.read(bot_file)
            seats.append(Player(name, artifacts[bot_file]))
        jobs.append(Match(games[game_name], row["map"], row["seed"], tuple(seats), defaults, key, row.get("setup", dict(hero=0, kit=0, spawn_indices=[0, 1])
                              if game_name == "brawl_solo" and row["map"].startswith("solo_m") else None)))
    return jobs


def run_batch(jobs: list[Match], workers: int, replay_dir: Path | None = None):
    if not jobs or type(workers) is not int or workers < 1:
        raise ValueError("batch requires matches and a positive worker count")
    if len({job.id.casefold() for job in jobs}) != len(jobs):
        raise ValueError("batch requires distinct match IDs")
    if replay_dir is not None:
        for job in jobs:
            path = replay_dir / f"{job.id}.json.gz"
            if path.exists():
                raise FileExistsError(f"replay already exists: {path}")

    def run(job):
        result, replay = play(job, record=replay_dir is not None)
        if replay_dir is not None:
            publish_replay(replay_dir / f"{job.id}.json.gz", replay)
        return result

    remaining = iter(jobs)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(run, job) for job in islice(remaining, workers)}
        while pending:
            complete, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in complete:
                yield future.result()
            pending.update(pool.submit(run, job) for job in islice(remaining, len(complete)))
