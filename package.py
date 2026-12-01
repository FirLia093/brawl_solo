"""Build a deterministic standalone player zip from an explicit public file list."""

from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import argparse
import hashlib
from tempfile import NamedTemporaryFile

from sdk_rules import OUTPUT, generate

ROOT = Path(__file__).resolve().parent
PUBLIC = (
    "RELEASE.json",
    "adapter.py",
    "arena.py",
    "assets/heroes/catalog.json",
    "engine/combat.py",
    "cpu_calibrate.py",
    "cpu_policy.py",
    "engine/__init__.py", "engine/game.py",
    "engine/geometry.py",
    "hero_catalog.py",
    "isolated.py",
    "local_metrics.py",
    "match.py",
    "engine/maps.py",
    "engine/rules.py",
    "build_native.cmd",
    "build.py",
    "clock.py",
    "clock.json",
    "sdk/arena_bot.hpp",
    "sdk/solo.hpp",
    "sdk/solo_cpu.hpp",
    "sdk/solo_geometry.hpp",
    "sdk/solo_observation.hpp",
    "sdk/solo_rules_data.hpp",
    "sdk/solo_sim.hpp",
    "API.md",
    "sdk/player.cpp",
    "maps/solo_public.json",
    "view.py",
    "viewer.html",
    "windows_seat.py",
    "RESOURCE_LIMITS.md",
    "CONDITIONS.md",
)
OUTPUT_ZIP = ROOT / "dist" / "AI乱斗_第一期_Solo_选手开发工具包.zip"
FRAMEWORK = (
    "__init__.py",
    "__main__.py",
    "batch.py",
    "build.py",
    "data.py",
    "game.py",
    "protocol.py",
    "referee.py",
    "registry.py",
    "runner.py",
)


def public_entries(bots=None, sparring=False):
    if OUTPUT.read_text(encoding="ascii") != generate():
        raise ValueError("SDK rule stamp is stale. Review the C++ rules and run the differential suite.")
    entries = {name: (ROOT / name).read_bytes() for name in PUBLIC}
    for name in ("README.md", "prompt.md", "notes.md"):
        entries[name] = (ROOT / "player_kit" / name).read_bytes()
    if sparring:
        for level in ("weak", "mid", "strong"):
            name = f"tasks/{level}.md"
            entries[name] = (ROOT / "player_kit" / name).read_bytes()
        entries["PRACTICE_TASK.md"] = (ROOT / "player_kit/PRACTICE_TASK.md").read_bytes()
        entries["README.md"] = ("# 正式陪练开发包\n\n请先读 [独立开发任务](PRACTICE_TASK.md)。\n\n".encode()
                                + entries["README.md"])
    entries["RULES.md"] = (ROOT / "RULES.md").read_bytes()
    entries["sdk/API.md"] = entries["API.md"]
    entries["HEROES.md"] = (ROOT / "HEROES.md").read_bytes()
    entries["player.cpp"] = entries["sdk/player.cpp"]
    for name in ("simulate_branch", "delay_compensation", "pathfinding", "cpu_budget"):
        path = f"examples/{name}.cpp"
        entries[path] = (ROOT / "sdk" / path).read_bytes()
    for f in FRAMEWORK:
        entries["ai_arena/" + f] = (ROOT / "ai_arena" / f).read_bytes()
    base = (ROOT / "practice.py").read_text(encoding="utf-8").rsplit("    serve()", 1)[0]
    for i, name in enumerate(("novice", "navigator", "tracker")):
        entries["bots/" + name + ".py"] = (base + f"    serve({i})\n").encode()
    if bots:
        for name in ("weak.exe", "mid.exe", "strong.exe"):
            path = bots / name
            if not path.is_file():
                raise ValueError(f"missing official practice binary: {name}")
            data = path.read_bytes()
            if not data.startswith(b"MZ"):
                raise ValueError(f"expected a Windows executable: {path}")
            entries["bots/" + name] = data
    return entries


def verify_player_kit(path, approved_binaries=None):
    expected = public_entries()
    binaries = approved_binaries or {}
    if binaries and set(binaries) != {"bots/weak.exe", "bots/mid.exe", "bots/strong.exe"}:
        raise ValueError("unexpected sparring binary")
    with ZipFile(path) as z:
        names = z.namelist()
        if len(names) != len(set(names)) or set(names) != set(expected) | set(binaries):
            raise ValueError("unexpected player kit inventory")
        for name, data in expected.items():
            if z.getinfo(name).file_size != len(data) or z.read(name) != data:
                raise ValueError("player kit version mismatch: " + name)
        for name, digest in binaries.items():
            if z.getinfo(name).file_size > 32*1024*1024:
                raise ValueError("oversized sparring binary: " + name)
            data = z.read(name)
            if not data.startswith(b"MZ") or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("unapproved sparring binary: " + name)


def build(output=None, bots=None, sparring=False):
    entries = public_entries(bots, sparring)
    output = output or (ROOT / "dist/AI乱斗_第一期_Solo_正式陪练开发包.zip" if sparring else OUTPUT_ZIP)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as staged:
        temp = Path(staged.name)
    try:
        with ZipFile(temp, "w") as archive:
            for name, data in sorted(entries.items()):
                item = ZipInfo(name, date_time=(2026, 11, 30, 0, 0, 0))
                item.create_system = 0  # Stable ZIP headers across Windows and POSIX.
                item.compress_type = ZIP_DEFLATED
                archive.writestr(item, data)
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    return output, hashlib.sha256(output.read_bytes()).hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--sparring", action="store_true")
    cli.add_argument("--bots", type=Path, help="optional directory with organizer-provided weak/mid/strong.exe")
    args = cli.parse_args()
    output, digest = build(args.output, args.bots, args.sparring)
    print(output, digest)
