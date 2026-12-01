from __future__ import annotations

import locale
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .data import encode, read_document, sha256

BUILD_VERSION = 1


@dataclass(frozen=True)
class Compiler:
    path: Path
    flavor: str
    version: str

    @property
    def flags(self) -> list[str]:
        if self.flavor == "msvc":
            return ["/nologo", "/std:c++17", "/O2", "/EHsc", "/MT", "/utf-8"]
        return ["-std=c++17", "-O2"]


def _output(process: subprocess.CompletedProcess) -> str:
    encoding = locale.getpreferredencoding(False)
    return process.stdout.decode(encoding, errors="replace").strip()


def find_compiler(explicit: str | None = None, *, environment=None) -> Compiler:
    environment = os.environ if environment is None else environment
    override = explicit or environment.get("CXX")
    candidates = [override] if override else ["g++", "clang++", "cl"]
    errors = []
    for candidate in candidates:
        resolved = shutil.which(candidate, path=environment.get("PATH"))
        if not resolved:
            errors.append(f"{candidate}: not found")
            continue
        path = Path(resolved).resolve()
        flavor = "msvc" if path.stem.lower() in {"cl", "clang-cl"} else "gcc"
        if flavor == "msvc" and not (environment.get("INCLUDE") and environment.get("LIB")):
            errors.append(f"{path}: run from a Visual Studio Developer Command Prompt")
            continue
        args = ["/Bv"] if flavor == "msvc" else ["--version"]
        try:
            result = subprocess.run([str(path), *args], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=10, env=environment)
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{path}: {exc}")
            continue
        version = _output(result)
        # MSVC reports D8003 after printing its version when no source is supplied.
        if version and (result.returncode == 0 or flavor == "msvc" and "D8003" in version):
            return Compiler(path, flavor, version)
        errors.append(f"{path}: version query failed ({result.returncode})")
    raise ValueError("no usable C++ compiler; " + " | ".join(errors))


def build_cpp(source: Path, headers: list[Path], cache: Path, compiler: Compiler, timeout: int,
              *, environment=None) -> dict:
    if type(timeout) is not int or timeout < 1:
        raise ValueError("compile timeout must be a positive integer")
    if source.suffix.lower() not in {".cpp", ".cc", ".cxx"}:
        raise ValueError("expected a C++ source file")
    if any(path.suffix.lower() not in {".h", ".hpp", ".hh", ".hxx"} for path in headers):
        raise ValueError("local dependencies must be header files")
    names = ["bot.cpp", *(path.name for path in headers)]
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("build input basenames must be distinct")
    inputs = {name: path.read_bytes() for name, path in zip(names, [source, *headers], strict=True)}
    filename = "bot.exe" if os.name == "nt" else "bot"
    invocation = [*compiler.flags, "bot.cpp"]
    invocation += ["/Fe:artifact/" + filename] if compiler.flavor == "msvc" else ["-o", "artifact/" + filename]
    environment = dict(os.environ if environment is None else environment)
    for name in ("CL", "_CL_", "LINK", "_LINK_", "CPATH", "CPLUS_INCLUDE_PATH", "C_INCLUDE_PATH",
                 "COMPILER_PATH", "LIBRARY_PATH", "GCC_EXEC_PREFIX"):
        environment.pop(name, None)
    metadata = {
        "build_version": BUILD_VERSION, "execution": "trusted-local",
        "inputs": {name: sha256(data) for name, data in sorted(inputs.items())},
        "toolchain": {"path": str(compiler.path), "sha256": sha256(compiler.path.read_bytes()),
                      "version": compiler.version, "target": platform.system() + "-" + platform.machine(),
                      "argv": invocation},
        "environment_sha256": sha256(encode({k: environment.get(k) for k in
                                              ("PATH", "INCLUDE", "LIB", "LIBPATH", "WindowsSDKVersion")}).encode()),
    }
    key = sha256(encode(metadata).encode("utf-8"))
    cache = cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / key
    executable = target / filename
    manifest = target / "metadata.json"
    cached = target.exists()
    if not cached:
        with TemporaryDirectory(prefix=".arena-build-", dir=cache) as directory:
            staging = Path(directory)
            (staging / "artifact").mkdir()
            for name, data in inputs.items():
                (staging / name).write_bytes(data)
            try:
                result = subprocess.run([str(compiler.path), *invocation], cwd=staging,
                                        env=environment, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                raise ValueError(f"compilation exceeded {timeout} seconds") from exc
            if result.returncode:
                raise ValueError(f"compilation failed ({result.returncode})\n{_output(result)}")
            output = staging / "artifact" / filename
            metadata["artifact_sha256"] = sha256(output.read_bytes())
            (output.parent / manifest.name).write_text(encode(metadata) + "\n", encoding="utf-8")
            try:
                output.parent.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
                cached = True
    stored = read_document(manifest)
    digest = sha256(executable.read_bytes())
    if stored.pop("artifact_sha256") != digest or sha256(encode(stored).encode("utf-8")) != key:
        raise ValueError(f"invalid build cache entry: {target}")
    return {"artifact": str(executable), "sha256": digest, "metadata": str(manifest), "cache_hit": cached}
