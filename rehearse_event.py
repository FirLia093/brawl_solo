"""Run the organizer flow against two simulated seat devices using legal C++ samples."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

from event_admin import control, device, results
from event_admin import compile as builder
from event_admin.common import digest, read, write
from event_admin.freeze import freeze_event
from event_admin.solo import audit_solo, draw_solo

ROOT = Path(__file__).resolve().parent


def until(check, timeout=25):
    end = monotonic() + timeout
    while monotonic() < end:
        if value := check():
            return value
        sleep(.08)
    raise RuntimeError("simulation assertion timed out")


def simulate(run):
    run = run.resolve()
    run.mkdir(parents=True)
    host = run / "host"
    kit = ROOT / "dist/AI乱斗_第一期_Solo_选手开发工具包.zip"
    from zipfile import ZipFile
    with ZipFile(kit) as public_kit:
        sample = public_kit.read("player.cpp").decode("utf-8")
    fixture = {
        "demo-a": sample.replace("return {solo::unit", """if (!obs.enemies.empty()) {
            auto target = obs.enemies.front().pos;
            return {solo::unit(target - obs.me.pos), target, solo::Ability::attack};
        }
        return {solo::unit"""),
        "demo-b": sample,
    }
    roster = {"demo-a": "Astra（样例操控者）", "demo-b": "Solo SDK 样例"}
    duration = 10
    control.create(host, kit, duration, True)
    for i, (seat, name) in enumerate(roster.items()):
        control.add(host, seat, name, f"batch-{i + 1}",
                    dict(device=f"simulated-device-{i + 1}", client="fixture", model="none", quota="none used",
                         tools="local Python", compiler="MSVC x64 sample build", resources="shared rehearsal host",
                         test_concurrency="1", isolation="simulated device, separate agent and work directories"))
        provision = run / f"{seat}.provision.json"
        control.provision(host, seat, provision)
        device.initialize(run / seat, provision, kit, run / f"{seat}-work", None)
    confirmation = run / "confirmation.json"
    write(confirmation, dict(confirmed_by="模拟主办方", roster=roster, development_seconds=duration,
                             initial_states=2, maps=["solo_m01", "solo_m02"], games=160, workers=2,
                             toolchain={"kind": "msvc-rehearsal"}))
    frozen = freeze_event(host, confirmation)
    transport = run / "exchange"
    for seat in roster:
        (transport / seat).mkdir(parents=True)

    def launch(stack, name, *args):
        log = stack.enter_context((run / (name + ".log")).open("ab"))
        process = subprocess.Popen([sys.executable, "-B", "-m", "event_admin", *map(str, args)], cwd=ROOT,
                                   stdout=log, stderr=log, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        def stop():
            if process.poll() is None:
                process.terminate()
            process.wait(8)
        stack.callback(stop)
        return process

    def acknowledged(seat):
        p = control.status(host)["seats"][seat]
        return p["applied"] == p["seq"]

    with ExitStack() as stack:
        server = launch(stack, "exchange", "serve-files", host, transport)
        for seat in roster:
            launch(stack, seat, "device-watch", run / seat, "--transport", transport / seat)
        until(lambda: all(control.status(host)["seats"][p]["status"] == "ready" for p in roster))
        control.control(host, "demo-a", "start")
        until(lambda: acknowledged("demo-a"))
        (run / "demo-a-work/player.cpp").write_bytes(fixture["demo-a"].encode("utf-8"))
        control.control(host, "demo-a", "pause", reason="演练主办故障")
        until(lambda: acknowledged("demo-a"))
        before = control.status(host)["seats"]["demo-a"]["remaining_seconds"]
        sleep(.25)
        assert control.status(host)["seats"]["demo-a"]["remaining_seconds"] == before
        control.control(host, "demo-a", "extra", 2, "演练补时")
        until(lambda: acknowledged("demo-a"))
        assert control.status(host)["seats"]["demo-a"]["remaining_seconds"] == before + 2
        control.control(host, "demo-a", "resume")
        until(lambda: acknowledged("demo-a"))
        (run / "demo-a-work/notes.md").write_text("Fixture A, early collection.", encoding="utf-8")
        control.control(host, "demo-a", "finish", reason="演练提前交卷")
        until(lambda: control.status(host)["seats"]["demo-a"]["status"] == "received")
        try:
            results.evaluate(host, limit=0)
        except ValueError as exc:
            assert "every seat" in str(exc)
        else:
            raise AssertionError("evaluation proceeded before all submissions")
        control.control(host, "demo-b", "start")
        until(lambda: acknowledged("demo-b"))
        (run / "demo-b-work/player.cpp").write_bytes(fixture["demo-b"].encode("utf-8"))
        (run / "demo-b-work/notes.md").write_text("Fixture B, offline expiry.", encoding="utf-8")
        server.terminate()
        server.wait(8)
        until(lambda: read(run / "demo-b/state.json")["status"] == "sealed")
        assert control.status(host)["seats"]["demo-b"]["status"] == "awaiting_cutoff_receipt"
        local = read(run / "demo-b/state.json")["outbox"][-1]
        assert local["bundle"]["manifest"]["reason"] == "deadline"
        # Simulated work folders stay writable. Later device files must have no effect on sealed bytes.
        (run / "demo-b-work/player.cpp").write_text("// simulated write after deadline", encoding="utf-8")
        launch(stack, "exchange", "serve-files", host, transport)
        until(lambda: control.status(host)["seats"]["demo-b"]["status"] == "received")
        for seat in roster:
            submission = control.status(host)["seats"][seat]["submission"]
            archived = host / "submissions" / seat / submission
            assert (archived / "player.cpp").read_bytes() == fixture[seat].encode("utf-8")
            assert read(archived / "manifest.json")["files"]["player.cpp"]["sha256"] == digest(
                (archived / "player.cpp").read_bytes())

    def build(seat):
        job, artifact = run / f"{seat}-job.zip", run / f"{seat}-build.zip"
        builder.export_build(host, seat, job)
        out = builder.worker(job, artifact)
        if out["status"] != "ok":
            raise RuntimeError(f"legal sample build failed, inspect {artifact}")
        builder.import_build(host, seat, artifact)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(build, roster))
    initial = results.evaluate(host, limit=8)
    assert initial["complete"] == 8
    evaluated = results.evaluate(host)
    assert evaluated["complete"] == frozen["games"]
    release = run / "published"
    results.publish(host, release)
    report = results.recompute(release, run / "independently-recomputed.json")
    assert read(release / "results.json") == report
    full = {f"seat-{i}": str(i) for i in range(10)}
    maps = [f"solo_m{i:02d}" for i in range(1, 7)]
    rows = draw_solo(full, maps, 6, "coverage-check")
    pairs = audit_solo(dict(roster=full, maps=maps, variants=6, rows=rows))
    assert len(rows) == 64800 and len(pairs) == 32400
    with control.state_at(host) as s:
        records = s["audit"]
    evidence = dict(transport="two separate seat processes with per-seat file relay; deliberate demo-b exchange outage",
                    vm_gate="simulation", official_coverage_games=len(rows), official_coverage_pairs=len(pairs),
                    frozen=frozen, first_batch=initial, final_batch=evaluated,
                    independent_recompute=True, standings=report["standings"], audit=records)
    write(run / "evidence.json", evidence)
    return run / "evidence.json"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    print(simulate(cli.parse_args().run))
