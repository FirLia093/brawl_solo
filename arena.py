"""Convenience entry point for the shared arena CLI."""

import sys
from ai_arena.__main__ import main

if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["official"]:
        from isolated import main as official_main

        sys.argv.pop(1)
        raise SystemExit(official_main())
    if cmd in (["play"], ["batch"], ["replay"]):
        sys.argv.extend(["--adapter", "adapter"])
    if cmd == ["play"]:
        sys.argv.extend(["--game", "brawl_solo"])
    raise SystemExit(main())
