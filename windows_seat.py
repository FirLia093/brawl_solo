"""Trusted Windows broker embedded alongside each frozen native submission.

The referee starts this script as its local session. Only the child receives the
contestant executable. The Job Object dies with this broker, including on timeout.
"""

import ctypes as C
from ctypes import wintypes as W
import msvcrt
import os
from pathlib import Path
import sys

K = C.WinDLL("kernel32", use_last_error=True)
A = C.WinDLL("advapi32", use_last_error=True)
U = C.WinDLL("userenv", use_last_error=True)
P = C.c_void_p
SIZE = C.c_size_t
UPTR = C.c_size_t


def api(lib, name, result, *types):
    fn = getattr(lib, name)
    fn.argtypes = list(types)
    fn.restype = result
    return fn


def check(value):
    if not value:
        code = C.get_last_error()
        caller = sys._getframe(1)
        raise OSError(f"Win32 {code} in {caller.f_code.co_name} at broker line {caller.f_lineno}")
    return value


class Startup(C.Structure):
    _fields_ = [
        ("cb", W.DWORD),
        ("reserved", P),
        ("desktop", P),
        ("title", P),
        *((x, W.DWORD) for x in ("x", "y", "cx", "cy", "charsX", "charsY", "fill", "flags")),
        ("show", W.WORD),
        ("reservedN", W.WORD),
        ("reservedData", P),
        ("stdin", P),
        ("stdout", P),
        ("stderr", P),
    ]


class ExtendedStartup(C.Structure):
    _fields_ = [("base", Startup), ("attrs", P)]


class Process(C.Structure):
    _fields_ = [("process", P), ("thread", P), ("pid", W.DWORD), ("tid", W.DWORD)]


class Caps(C.Structure):
    _fields_ = [("sid", P), ("capabilities", P), ("count", W.DWORD), ("reserved", W.DWORD)]


class BasicLimits(C.Structure):
    _fields_ = [
        ("processTime", C.c_longlong),
        ("jobTime", C.c_longlong),
        ("flags", W.DWORD),
        ("minWs", SIZE),
        ("maxWs", SIZE),
        ("processes", W.DWORD),
        ("affinity", UPTR),
        ("priority", W.DWORD),
        ("scheduling", W.DWORD),
    ]


class ExtendedLimits(C.Structure):
    _fields_ = [
        ("basic", BasicLimits),
        ("io", C.c_ulonglong * 6),
        ("processMem", SIZE),
        ("jobMem", SIZE),
        ("peakProcess", SIZE),
        ("peakJob", SIZE),
    ]


class Trustee(C.Structure):
    _fields_ = [("next", P), ("multiple", C.c_int), ("form", C.c_int), ("kind", C.c_int), ("name", P)]


class Access(C.Structure):
    _fields_ = [("mask", W.DWORD), ("mode", C.c_int), ("inherit", W.DWORD), ("trustee", Trustee)]


def grant_read_execute(path, sid):
    get = api(A, "GetNamedSecurityInfoW", W.DWORD, W.LPWSTR, C.c_int, W.DWORD, P, P, P, P, P)
    set_entries = api(A, "SetEntriesInAclW", W.DWORD, W.ULONG, P, P, P)
    put = api(A, "SetNamedSecurityInfoW", W.DWORD, W.LPWSTR, C.c_int, W.DWORD, P, P, P, P)
    descriptor, old, new = P(), P(), P()
    entry = Access(0x1200A9, 1, 0, Trustee(None, 0, 0, 0, sid))
    for error in [get(str(path), 1, 4, None, None, C.byref(old), None, C.byref(descriptor))]:
        if error:
            raise C.WinError(error)
    try:
        error = set_entries(1, C.byref(entry), old, C.byref(new))
        if not error:
            error = put(str(path), 1, 4, None, None, new, None)
        if error:
            raise C.WinError(error)
    finally:
        free = api(K, "LocalFree", P, P)
        if new:
            free(new)
        free(descriptor)


def start(binary, child_in, child_out, child_err):
    close = api(K, "CloseHandle", W.BOOL, P)
    sid = P()
    derive = api(U, "DeriveAppContainerSidFromAppContainerName", C.c_long, W.LPCWSTR, P)
    hr = derive(PROFILE, C.byref(sid))
    if hr < 0:
        raise OSError(f"derive AppContainer SID: {hr:#x}")
    caps = Caps(sid, None, 0, 0)
    grant_read_execute(binary, sid)
    grant_read_execute(binary.parent, sid)
    handles = (P * 3)(child_in, child_out, child_err)
    init = api(K, "InitializeProcThreadAttributeList", W.BOOL, P, W.DWORD, W.DWORD, P)
    update = api(K, "UpdateProcThreadAttribute", W.BOOL, P, W.DWORD, SIZE, P, SIZE, P, P)
    size = SIZE()
    init(None, 2, 0, C.byref(size))
    attributes = C.create_string_buffer(size.value)
    check(init(attributes, 2, 0, C.byref(size)))
    for attr, field in ((0x00020009, caps), (0x00020002, handles)):
        check(update(attributes, 0, attr, C.byref(field), C.sizeof(field), None, None))
    si = ExtendedStartup()
    si.attrs = C.cast(attributes, P)
    si.base.cb = C.sizeof(si)
    si.base.flags = 0x100
    si.base.stdin, si.base.stdout, si.base.stderr = handles
    job = check(api(K, "CreateJobObjectW", P, P, W.LPCWSTR)(None, None))
    limits = ExtendedLimits()
    affinity, system = UPTR(), UPTR()
    check(api(K, "GetProcessAffinityMask", W.BOOL, P, P, P)(P(-1), C.byref(affinity), C.byref(system)))
    cores = [1 << n for n in range(C.sizeof(UPTR) * 8) if affinity.value & (1 << n)]
    limits.basic.affinity = cores[os.getpid() % len(cores)]
    limits.basic.flags = (
        0x2000 | 0x100 | 0x8 | 0x10
    )  # kill-on-close, process memory, process count, affinity
    limits.basic.processes = 1
    limits.processMem = 256 * 1024 * 1024
    check(
        api(K, "SetInformationJobObject", W.BOOL, P, C.c_int, P, W.DWORD)(
            job, 9, C.byref(limits), C.sizeof(limits)
        )
    )
    proc = Process()
    spawn = api(
        K, "CreateProcessW", W.BOOL, W.LPCWSTR, W.LPWSTR, P, P, W.BOOL, W.DWORD, P, W.LPCWSTR, P, P
    )
    command = C.create_unicode_buffer('"' + str(binary) + '"')
    # The OS needs profile paths to initialize the lowbox. Keep only its paths.
    token = P()
    check(api(A, "OpenProcessToken", W.BOOL, P, W.DWORD, P)(P(-1), 0x000A, C.byref(token)))
    env = P()
    check(api(U, "CreateEnvironmentBlock", W.BOOL, P, P, W.BOOL)(C.byref(env), token, False))
    close(token)
    allowed = {
        "systemroot",
        "windir",
        "systemdrive",
        "userprofile",
        "localappdata",
        "appdata",
        "programdata",
        "programfiles",
        "programfiles(x86)",
        "allusersprofile",
        "public",
        "temp",
        "tmp",
        "homedrive",
        "homepath",
        "username",
        "userdomain",
    }
    ptr = env.value
    paths = []
    while entry := C.wstring_at(ptr):
        if entry.partition("=")[0].lower() in allowed:
            paths.append(entry)
        ptr += len(entry.encode("utf-16-le")) + 2
    api(U, "DestroyEnvironmentBlock", W.BOOL, P)(env)
    clean = C.create_unicode_buffer("\0".join(paths) + "\0\0")
    check(
        spawn(
            str(binary),
            command,
            None,
            None,
            True,
            0x80000 | 0x08000000 | 0x400 | 4,
            clean,
            str(binary.parent),
            C.byref(si),
            C.byref(proc),
        )
    )
    try:
        child_token = P()
        check(api(A, "OpenProcessToken", W.BOOL, P, W.DWORD, P)(proc.process, 8, C.byref(child_token)))
        get_token = api(A, "GetTokenInformation", W.BOOL, P, C.c_int, P, W.DWORD, P)
        in_container, size = W.DWORD(), W.DWORD()
        check(get_token(child_token, 29, C.byref(in_container), 4, C.byref(size)))
        close(child_token)
        if in_container.value != 1:
            raise RuntimeError("Windows did not issue an AppContainer token")
        check(api(K, "AssignProcessToJobObject", W.BOOL, P, P)(job, proc.process))
        if api(K, "ResumeThread", W.DWORD, P)(proc.thread) == 0xFFFFFFFF:
            raise C.WinError(C.get_last_error())
    except BaseException:
        api(K, "TerminateProcess", W.BOOL, P, W.UINT)(proc.process, 1)
        raise
    finally:
        close(proc.thread)
        api(K, "DeleteProcThreadAttributeList", None, P)(attributes)
        api(A, "FreeSid", P, P)(sid)
    return job, proc.process


def cpu_ms(handle):
    times = [C.c_ulonglong() for _ in range(4)]
    check(api(K, "GetProcessTimes", W.BOOL, P, P, P, P, P)(handle, *(C.byref(t) for t in times)))
    return (times[2].value + times[3].value) / 10000


def serve(binary):
    read_in, write_in = os.pipe()
    read_out, write_out = os.pipe()
    err = os.open(os.devnull, os.O_WRONLY)
    for fd in (read_in, write_out, err):
        os.set_inheritable(fd, True)
    job, child = start(binary, *(msvcrt.get_osfhandle(fd) for fd in (read_in, write_out, err)))
    for fd in (read_in, write_out, err):
        os.close(fd)
    previous = 0.0
    debt = 0.0
    try:
        with os.fdopen(write_in, "wb", buffering=0) as writer, os.fdopen(read_out, "rb") as reader:
            for line in sys.stdin.buffer:
                writer.write(line)
                reply = reader.readline(65537)
                if not reply or len(reply) > 65536 or not reply.endswith(b"\n"):
                    return
                current = cpu_ms(child)
                # Windows reports charged CPU in scheduler quanta. Carry excess
                # forward so a single quantized update does not punish a fast Bot.
                init = line.startswith(b"INIT ")
                debt = max(0.0, debt + current - previous - (2000 if init else 10))
                if debt > 16:
                    print("BRAWL_CPU_LIMIT", file=sys.stderr, flush=True)
                    return
                previous = current
                sys.stdout.buffer.write(reply)
                sys.stdout.buffer.flush()
    finally:
        close = api(K, "CloseHandle", W.BOOL, P)
        close(job)
        close(child)
