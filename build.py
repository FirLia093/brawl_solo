"""Compile a single C++17 submission using the pinned Solo toolchain."""

import argparse
import json
import os
from functools import lru_cache
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import arena  # Locates the shared framework in the repository and the ZIP.
from ai_arena.build import build_cpp, find_compiler
from ai_arena.data import read_document

ROOT = Path(__file__).resolve().parent
MSVC = "14.44.35207"
HEADERS = sorted((ROOT / "sdk").glob("*.hpp"))


def vcvars():
    override = os.environ.get("BRAWL_VCVARS")
    if override:
        path = Path(override).resolve()
        if not path.is_file():
            raise ValueError(f"BRAWL_VCVARS 不存在: {path}")
        return path
    installer = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    vswhere = installer / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if vswhere.is_file():
        result = subprocess.run(
            [str(vswhere), "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
             "-property", "installationPath", "-utf8"],
            capture_output=True, encoding="utf-8-sig", timeout=15, check=True,
        )
        for install in result.stdout.splitlines():
            vc = Path(install) / "VC"
            if (vc / "Tools" / "MSVC" / MSVC).is_dir():
                return vc / "Auxiliary" / "Build" / "vcvars64.bat"
    raise ValueError(f"需要 MSVC x64 {MSVC} 和 Windows SDK。请安装工具链或设置 BRAWL_VCVARS。")


@lru_cache(maxsize=1)
def toolchain():
    if os.name != "nt":
        return find_compiler("g++"), None, "fast-portable-gcc"
    if struct.calcsize("P") != 8:
        raise ValueError("请使用 Windows x64 Python")
    env = {key.upper(): value for key, value in os.environ.items()}
    env["VSLANG"] = "1033"
    for key in ("CL", "_CL_", "LINK", "_LINK_"):
        env.pop(key, None)
    if not (env.get("VCTOOLSVERSION") == MSVC and env.get("VSCMD_ARG_TGT_ARCH") == "x64"):
        # Start vcvars outside any inherited developer prompt for a different toolset.
        for key in ("VSCMD_VER", "VCTOOLSVERSION", "VSCMD_ARG_TGT_ARCH", "VSCMD_ARG_HOST_ARCH",
                    "VCTOOLSINSTALLDIR", "INCLUDE", "LIB", "LIBPATH"):
            env.pop(key, None)
        env["BRAWL_SETUP_SCRIPT"] = str(vcvars())
        cmd = env.get("COMSPEC", "cmd.exe")
        result = subprocess.run(
            f'"{cmd}" /d /u /c call "%BRAWL_SETUP_SCRIPT%" -vcvars_ver={MSVC} >nul && set',
            executable=cmd, env=env, capture_output=True, timeout=45,
        )
        if result.returncode:
            raise ValueError(f"vcvars64 无法加载 MSVC {MSVC}: {result.stderr.decode(errors='replace')}")
        env = dict(line.split("=", 1) for line in result.stdout.decode("utf-16-le").splitlines()
                   if "=" in line and not line.startswith("="))
        env = {key.upper(): value for key, value in env.items()}
        env.pop("BRAWL_SETUP_SCRIPT", None)
    if env.get("VCTOOLSVERSION") != MSVC or env.get("VSCMD_ARG_TGT_ARCH") != "x64":
        raise ValueError(f"需要 MSVC x64 {MSVC}")
    # The pinned x64 target may be hosted by either the x64 or x86 tool.
    folder = Path(env["VCTOOLSINSTALLDIR"]) / "bin"
    cl = next((path for host in ("Hostx64", "Hostx86")
               if (path := folder / host / "x64" / "cl.exe").is_file()), None)
    if cl is None:
        raise ValueError(f"找不到 MSVC x64 编译器: {folder}")
    return find_compiler(str(cl), environment=env), env, f"msvc-x64-{MSVC}"


def compile_source(source, *, cache=ROOT / "build", fresh=False):
    compiler, environment, profile = toolchain()
    if fresh:
        cache.mkdir(parents=True, exist_ok=True)
        cache = Path(tempfile.mkdtemp(prefix="fresh-", dir=cache))
    result = build_cpp(source.resolve(), HEADERS, cache, compiler, 120, environment=environment)
    manifest = read_document(Path(result["metadata"]))
    return result | {"source": str(source.resolve()), "source_sha256": manifest["inputs"]["bot.cpp"],
                     "profile": profile}


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", nargs="?", type=Path, default=Path("player.cpp"))
    cli.add_argument("--show", action="store_true", help="显示编译器和固定参数")
    display = cli.add_mutually_exclusive_group()
    display.add_argument("--path", action="store_true", help="仅打印产物绝对路径，按需编译")
    display.add_argument("--json", action="store_true", help="输出含源码及产物哈希的 JSON")
    cli.add_argument("--fresh", action="store_true", help="在独立目录重新编译")
    args = cli.parse_args()
    try:
        if args.show:
            compiler, _, profile = toolchain()
            print(json.dumps(dict(profile=profile, compiler=str(compiler.path), version=compiler.version,
                                  flags=compiler.flags), ensure_ascii=False, indent=2))
            return 0
        result = compile_source(args.source, fresh=args.fresh)
        if args.path:
            print(result["artifact"])
        elif args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"{'命中缓存' if result['cache_hit'] else '编译完成'} · {result['profile']}")
            print(f"产物 {result['artifact']}\n源码 SHA-256 {result['source_sha256']}\n"
                  f"产物 SHA-256 {result['sha256']}")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cli.exit(2, f"编译失败 · {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
