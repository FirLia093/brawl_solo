"""Convenience entry point for the shared arena CLI."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if not (ROOT / "ai_arena").is_dir():
    sys.path.insert(0, str(ROOT.parent / "general_framework"))
from ai_arena.__main__ import main

if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd in (["play"], ["batch"], ["replay"]):
        sys.argv.extend(["--adapter", "adapter"])
    if cmd == ["play"]:
        sys.argv.extend(["--game", "brawl_solo"])
    raise SystemExit(main())
