"""Win32 AppContainer and Job Object primitives for the native referee."""

from contextlib import ExitStack, contextmanager
import ctypes as C
from ctypes import wintypes as W
import msvcrt
import os
import threading

K = C.WinDLL("kernel32", use_last_error=True)
A = C.WinDLL("advapi32", use_last_error=True)
U = C.WinDLL("userenv", use_last_error=True)
P = C.c_void_p
SIZE = C.c_size_t
U64 = C.c_ulonglong
SPAWN_LOCK = threading.Lock()


def api(lib, name, result, *types):
    fn = getattr(lib, name)
    fn.argtypes = list(types)
    fn.restype = result
    return fn


def check(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


close_handle = api(K, "CloseHandle", W.BOOL, P)
query_cycles = api(K, "QueryProcessCycleTime", W.BOOL, P, P)
query_times = api(K, "GetProcessTimes", W.BOOL, P, P, P, P, P)
query_job = api(K, "QueryInformationJobObject", W.BOOL, P, C.c_int, P, W.DWORD, P)
wait_process = api(K, "WaitForSingleObject", W.DWORD, P, W.DWORD)
terminate_job = api(K, "TerminateJobObject", W.BOOL, P, W.UINT)
resume_thread = api(K, "ResumeThread", W.DWORD, P)


class Startup(C.Structure):
    _fields_ = [
        ("cb", W.DWORD), ("reserved", P), ("desktop", P), ("title", P),
        *((name, W.DWORD) for name in ("x", "y", "cx", "cy", "charsX", "charsY", "fill", "flags")),
        ("show", W.WORD), ("reservedN", W.WORD), ("reservedData", P),
        ("stdin", P), ("stdout", P), ("stderr", P),
    ]


class ExtendedStartup(C.Structure):
    _fields_ = [("base", Startup), ("attrs", P)]


class Process(C.Structure):
    _fields_ = [("process", P), ("thread", P), ("pid", W.DWORD), ("tid", W.DWORD)]


class Caps(C.Structure):
    _fields_ = [("sid", P), ("capabilities", P), ("count", W.DWORD), ("reserved", W.DWORD)]


class BasicLimits(C.Structure):
    _fields_ = [
        ("processTime", C.c_longlong), ("jobTime", C.c_longlong), ("flags", W.DWORD),
        ("minWs", SIZE), ("maxWs", SIZE), ("processes", W.DWORD), ("affinity", SIZE),
        ("priority", W.DWORD), ("scheduling", W.DWORD),
    ]


class ExtendedLimits(C.Structure):
    _fields_ = [
        ("basic", BasicLimits), ("io", U64 * 6), ("processMem", SIZE), ("jobMem", SIZE),
        ("peakProcess", SIZE), ("peakJob", SIZE),
    ]


class Trustee(C.Structure):
    _fields_ = [("next", P), ("multiple", C.c_int), ("form", C.c_int), ("kind", C.c_int), ("name", P)]


class Access(C.Structure):
    _fields_ = [("mask", W.DWORD), ("mode", C.c_int), ("inherit", W.DWORD), ("trustee", Trustee)]


class InvalidExecutable(Exception):
    pass


@contextmanager
def appcontainer(name):
    create = api(U, "CreateAppContainerProfile", C.c_long, W.LPCWSTR, W.LPCWSTR,
                 W.LPCWSTR, P, W.DWORD, P)
    delete = api(U, "DeleteAppContainerProfile", C.c_long, W.LPCWSTR)
    sid = P()
    result = create(name, name, "Temporary Brawl Solo seat", None, 0, C.byref(sid))
    if result < 0:
        raise OSError(f"CreateAppContainerProfile failed: 0x{result & 0xffffffff:08x}")
    try:
        yield sid
    finally:
        api(A, "FreeSid", P, P)(sid)
        result = delete(name)
        if result < 0:
            raise OSError(f"DeleteAppContainerProfile failed: 0x{result & 0xffffffff:08x}")


def grant_read_execute(path, sid):
    get = api(A, "GetNamedSecurityInfoW", W.DWORD, W.LPWSTR, C.c_int, W.DWORD, P, P, P, P, P)
    set_entries = api(A, "SetEntriesInAclW", W.DWORD, W.ULONG, P, P, P)
    put = api(A, "SetNamedSecurityInfoW", W.DWORD, W.LPWSTR, C.c_int, W.DWORD, P, P, P, P)
    free = api(K, "LocalFree", P, P)
    descriptor, old, new = P(), P(), P()
    entry = Access(0x1200A9, 1, 0, Trustee(None, 0, 0, 0, sid))
    error = get(str(path), 1, 4, None, None, C.byref(old), None, C.byref(descriptor))
    if error:
        raise C.WinError(error)
    try:
        error = set_entries(1, C.byref(entry), old, C.byref(new))
        if not error:
            error = put(str(path), 1, 4, None, None, new, None)
        if error:
            raise C.WinError(error)
    finally:
        if new:
            free(new)
        free(descriptor)


def clean_environment():
    # Lowbox initialization uses host profile paths. Contestant processes inherit only this allowlist.
    allowed = {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
        "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "ALLUSERSPROFILE", "PUBLIC",
        "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN", "TEMP", "TMP",
    }
    token, env = P(), P()
    with ExitStack() as stack:
        check(api(A, "OpenProcessToken", W.BOOL, P, W.DWORD, P)(P(-1), 0x000A, C.byref(token)))
        stack.callback(close_handle, token)
        check(api(U, "CreateEnvironmentBlock", W.BOOL, P, P, W.BOOL)(C.byref(env), token, False))
        stack.callback(api(U, "DestroyEnvironmentBlock", W.BOOL, P), env)
        pointer = env.value
        paths = []
        while entry := C.wstring_at(pointer):
            if entry.partition("=")[0].upper() in allowed:
                paths.append(entry)
            pointer += len(entry.encode("utf-16-le")) + 2
        return C.create_unicode_buffer("\0".join(paths) + "\0\0")


class NativeProcess:
    def __init__(self, binary, sid, core, memory_bytes):
        self.resources = ExitStack()
        try:
            self._start(binary, sid, core, memory_bytes)
        except BaseException:
            self.resources.close()
            raise

    def _start(self, binary, sid, core, memory_bytes):
        grant_read_execute(binary, sid)
        grant_read_execute(binary.parent, sid)
        job = check(api(K, "CreateJobObjectW", P, P, W.LPCWSTR)(None, None))
        self.job = job
        self.resources.callback(close_handle, job)
        limits = ExtendedLimits()
        # Kill on close, process and job commit limits, one active process and one logical CPU.
        limits.basic.flags = 0x2000 | 0x100 | 0x200 | 0x8 | 0x10 | 0x400
        limits.basic.affinity = 1 << core
        limits.basic.processes = 1
        limits.processMem = limits.jobMem = memory_bytes
        check(api(K, "SetInformationJobObject", W.BOOL, P, C.c_int, P, W.DWORD)(
            job, 9, C.byref(limits), C.sizeof(limits)
        ))
        with ExitStack() as setup:
            child_fds = []
            for name, parent_reads in (("stdin", False), ("stdout", True), ("stderr", True)):
                read, write = os.pipe()
                parent_fd, child_fd = (read, write) if parent_reads else (write, read)
                setup.callback(os.close, child_fd)
                child_fds.append(child_fd)
                stream = self.resources.enter_context(os.fdopen(parent_fd, "rb" if parent_reads else "wb"))
                setattr(self, name, stream)
            proc = self._spawn(binary, sid, job, child_fds)
            self.handle, self.thread, self.pid = proc.process, proc.thread, proc.pid
            self.resources.callback(close_handle, self.handle)
            self.resources.callback(close_handle, self.thread)
            # If token validation or pipe setup fails, wait for Windows to release the image.
            self.resources.callback(self._shutdown)
            token = P()
            check(api(A, "OpenProcessToken", W.BOOL, P, W.DWORD, P)(self.handle, 8, C.byref(token)))
            setup.callback(close_handle, token)
            get_token = api(A, "GetTokenInformation", W.BOOL, P, C.c_int, P, W.DWORD, P)
            in_container, size = W.DWORD(), W.DWORD()
            check(get_token(token, 29, C.byref(in_container), 4, C.byref(size)))
            if in_container.value != 1:
                raise RuntimeError("Windows did not issue an AppContainer token")
            actual, system = SIZE(), SIZE()
            check(api(K, "GetProcessAffinityMask", W.BOOL, P, P, P)(
                self.handle, C.byref(actual), C.byref(system)
            ))
            if actual.value != 1 << core:
                raise RuntimeError(f"contestant effective affinity is {actual.value:#x}, wanted CPU {core}")

    @staticmethod
    def _spawn(binary, sid, job, child_fds):
        spawn = api(K, "CreateProcessW", W.BOOL, W.LPCWSTR, W.LPWSTR, P, P, W.BOOL,
                    W.DWORD, P, W.LPCWSTR, P, P)
        init = api(K, "InitializeProcThreadAttributeList", W.BOOL, P, W.DWORD, W.DWORD, P)
        update = api(K, "UpdateProcThreadAttribute", W.BOOL, P, W.DWORD, SIZE, P, SIZE, P, P)
        delete = api(K, "DeleteProcThreadAttributeList", None, P)
        handles = (P * 3)(*(msvcrt.get_osfhandle(fd) for fd in child_fds))
        caps = Caps(sid, None, 0, 0)
        attrs = ((0x00020009, caps), (0x00020002, handles),
                 (0x0002000D, (P * 1)(job)), (0x0002000E, W.DWORD(1)))
        size = SIZE()
        init(None, len(attrs), 0, C.byref(size))
        storage = C.create_string_buffer(size.value)
        check(init(storage, len(attrs), 0, C.byref(size)))
        try:
            for attr, value in attrs:
                check(update(storage, 0, attr, C.byref(value), C.sizeof(value), None, None))
            si = ExtendedStartup()
            si.attrs = C.cast(storage, P)
            si.base.cb = C.sizeof(si)
            si.base.flags = 0x100
            si.base.stdin, si.base.stdout, si.base.stderr = handles
            proc = Process()
            command = C.create_unicode_buffer('"' + str(binary) + '"')
            with SPAWN_LOCK:
                try:
                    for fd in child_fds:
                        os.set_inheritable(fd, True)
                    # Detached console binaries can use the explicit pipes without starting conhost.
                    ok = spawn(str(binary), command, None, None, True, 0x80000 | 0x400 | 8 | 4,
                               clean_environment(), str(binary.parent), C.byref(si), C.byref(proc))
                    error = C.get_last_error()
                finally:
                    for fd in child_fds:
                        os.set_inheritable(fd, False)
            if not ok:
                if error in (193, 216, 577):
                    raise InvalidExecutable(f"CreateProcessW Win32 error {error}")
                raise C.WinError(error)
            return proc
        finally:
            delete(storage)

    def resume(self):
        if resume_thread(self.thread) != 1:
            raise RuntimeError("failed to resume the suspended contestant process")

    def poll(self):
        state = wait_process(self.handle, 0)
        if state == 258:
            return None
        if state != 0:
            raise C.WinError(C.get_last_error())
        code = W.DWORD()
        check(api(K, "GetExitCodeProcess", W.BOOL, P, P)(self.handle, C.byref(code)))
        return code.value

    def kill(self):
        check(terminate_job(self.job, 1))

    def wait(self):
        result = wait_process(self.handle, 5000)
        if result != 0:
            raise RuntimeError(f"contestant cleanup wait returned {result}")
        return self.poll()

    def _shutdown(self):
        if self.poll() is None:
            self.kill()
        self.wait()

    def close(self):
        self.resources.close()

    def peak_commit(self):
        limits = ExtendedLimits()
        check(query_job(self.job, 9, C.byref(limits), C.sizeof(limits), None))
        return limits.peakJob


def cycles(handle):
    result = U64()
    check(query_cycles(handle, C.byref(result)))
    return result.value


def cpu_ms(handle):
    times = [U64() for _ in range(4)]
    check(query_times(handle, *(C.byref(t) for t in times)))
    return (times[2].value + times[3].value) / 10000
