"""Construct the trusted broker artifact. Competition binaries are never host children directly."""

from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic, sleep
import uuid
from ai_arena.runner import Artifact
from ai_arena.data import sha256

SOURCE = Path(__file__).with_name("windows_seat.py")


@contextmanager
def wrap(artifact):
    if os.name != "nt":
        raise ValueError("isolated-windows requires a Windows 10/11 or Server host")
    if artifact.kind != "native" or not artifact.content.startswith(b"MZ"):
        raise ValueError("isolated-windows accepts compiled native Windows entries only")
    import ctypes as C
    from ctypes import wintypes as W

    userenv = C.WinDLL("userenv")
    create = userenv.CreateAppContainerProfile
    create.argtypes = [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p, W.DWORD, C.c_void_p]
    delete = userenv.DeleteAppContainerProfile
    delete.argtypes = [W.LPCWSTR]
    name = "Brawl.Solo." + uuid.uuid4().hex
    sid = C.c_void_p()
    hr = create(name, name, "Temporary competition seat", None, 0, C.byref(sid))
    if hr < 0:
        raise OSError(f"CreateAppContainerProfile failed: {hr:#x}")
    C.windll.advapi32.FreeSid(sid)
    env = {
        k: os.environ[k]
        for k in (
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "ProgramData",
            "ProgramFiles",
            "ProgramFiles(x86)",
            "SystemDrive",
            "ALLUSERSPROFILE",
            "PUBLIC",
        )
        if k in os.environ
    }
    try:
        directory = Path(mkdtemp(prefix="brawl-seat-"))
        binary = directory / "entry.exe"
        try:
            binary.write_bytes(artifact.content)
            code = SOURCE.read_bytes() + (
                f"\nPROFILE={name!r}\nos.environ.update({ascii(env)})\n"
                f"try:\n    serve(Path({ascii(str(binary))}))\n"
                "except (BrokenPipeError, ConnectionResetError):\n    pass\n"
                "except Exception as e:\n    print('BRAWL_HOST_FAILURE', repr(e), file=sys.stderr, flush=True)\n"
            ).encode("ascii")
            yield Artifact("python", code, sha256(code))
        finally:
            # Kill-on-close can release a native executable just after its broker exits.
            # Keep it outside the referee's per-process directory until that release.
            deadline = monotonic() + 5
            while True:
                try:
                    binary.unlink(missing_ok=True)
                    directory.rmdir()
                    break
                except PermissionError:
                    if monotonic() >= deadline:
                        raise
                    sleep(0.025)
    finally:
        hr = delete(name)
        if hr < 0:
            raise OSError(f"DeleteAppContainerProfile failed for {name}: {hr:#x}")
