"""Build a deterministic standalone player zip from an explicit public file list."""

from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import hashlib

ROOT = Path(__file__).resolve().parent
PUBLIC = (
    "RULES.md",
    "adapter.py",
    "arena.py",
    "combat.py",
    "engine.py",
    "geometry.py",
    "maps.py",
    "rules.py",
    "build_native.cmd",
    "sdk/arena_bot.hpp",
    "sdk/solo.hpp",
    "sdk/player.cpp",
    "maps/practice.json",
    "view.py",
    "viewer.html",
)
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


def build():
    entries = {name: (ROOT / name).read_bytes() for name in PUBLIC}
    entries["README.md"] = (ROOT / "TASK.md").read_bytes()
    for f in FRAMEWORK:
        entries["ai_arena/" + f] = (ROOT.parent / "general_framework" / "ai_arena" / f).read_bytes()
    base = (ROOT / "practice.py").read_text(encoding="utf-8").rsplit("    serve()", 1)[0]
    for i, name in enumerate(("novice", "navigator", "tracker")):
        entries["sparring/" + name + ".py"] = (base + f"    serve({i})\n").encode()
    output = ROOT / "dist" / "AI乱斗_第一期_选手包.zip"
    output.parent.mkdir(exist_ok=True)
    temp = output.with_suffix(".tmp")
    with ZipFile(temp, "w") as archive:
        for name, data in sorted(entries.items()):
            item = ZipInfo(name, date_time=(2026, 11, 30, 0, 0, 0))
            item.compress_type = ZIP_DEFLATED
            archive.writestr(item, data)
    temp.replace(output)
    return output, hashlib.sha256(output.read_bytes()).hexdigest()


if __name__ == "__main__":
    output, digest = build()
    print(output, digest)
