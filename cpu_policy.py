"""Host-bound CPU calibration policy shared by tournament and local formal mode."""

import ctypes as C
from contextlib import contextmanager
from functools import lru_cache
import json
from math import isfinite
import os
from pathlib import Path
import platform
import sys


@lru_cache(maxsize=1)
def host():
    if os.name != "nt":
        raise ValueError("formal mode requires Windows")
    import winreg
    from ctypes import wintypes as W
    from windows_seat import K, P, SIZE, api, check

    availability, system = SIZE(), SIZE()
    check(api(K, "GetProcessAffinityMask", W.BOOL, P, P, P)(
        P(-1), C.byref(availability), C.byref(system)
    ))
    if api(K, "GetActiveProcessorGroupCount", W.WORD)() != 1:
        raise ValueError("formal mode currently supports one Windows processor group")
    read_sets = api(K, "GetSystemCpuSetInformation", W.BOOL, P, W.ULONG, P, P, W.ULONG)
    size = W.ULONG()
    read_sets(None, 0, C.byref(size), P(-1), 0)
    buf = C.create_string_buffer(size.value)
    check(read_sets(buf, len(buf), C.byref(size), P(-1), 0))
    cpu_sets = []
    offset = 0
    while offset < size.value:
        length = int.from_bytes(buf[offset:offset + 4], "little")
        if length < 8 or offset + length > size.value:
            raise ValueError("invalid Windows CPU-set record")
        if buf[offset + 4:offset + 8] == bytes(4) and length >= 32:
            logical, physical, _, _, performance, flags = buf[offset + 14:offset + 20]
            if availability.value & (1 << logical) and (not flags & 2 or flags & 4):
                cpu_sets.append(dict(cpu=logical, core=physical, efficiency_class=performance))
        offset += length
    if not cpu_sets:
        raise ValueError("no usable CPU sets")
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu_name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
        revision, _ = winreg.QueryValueEx(key, "UBR")
    return dict(machine=platform.node(), cpu=cpu_name.strip(), windows=list(sys.getwindowsversion()[:3]) + [revision],
                python=platform.python_version(), topology=sorted(cpu_sets, key=lambda x: x["cpu"]))


def primary_cores(machine):
    by_core = {}
    top_class = max(row["efficiency_class"] for row in machine["topology"])
    reserved = referee_mask(machine)
    for row in machine["topology"]:
        if row["efficiency_class"] == top_class and not reserved & (1 << row["cpu"]):
            by_core.setdefault(row["core"], row["cpu"])
    return list(by_core.values())


def referee_mask(machine):
    topology = machine["topology"]
    top_class = max(row["efficiency_class"] for row in topology)
    reserve = [row for row in topology if row["efficiency_class"] < top_class]
    if not reserve:
        reserve = [row for row in topology if row["core"] == topology[-1]["core"]]
    return sum(1 << row["cpu"] for row in reserve)


@contextmanager
def thread_affinity(mask):
    from windows_seat import K, P, SIZE, api, check

    set_affinity = api(K, "SetThreadAffinityMask", SIZE, P, SIZE)
    previous = check(set_affinity(P(-2), mask))
    try:
        yield
    finally:
        check(set_affinity(P(-2), previous))


class Calibration:
    def __init__(self, path: Path):
        self.document = json.loads(path.read_text(encoding="utf-8-sig"))
        self.machine = host()
        if self.document["version"] != 1 or self.document["host"] != self.machine:
            raise ValueError("CPU calibration is for a different host, OS, Python or available CPU topology")
        self.rates = {int(k): v for k, v in self.document["cycles_per_ms"].items()}
        eligible = set(primary_cores(self.machine))
        if not self.rates or not self.rates.keys() <= eligible or not all(
            type(x) in (int, float) and isfinite(x) and x > 0 for x in self.rates.values()
        ):
            raise ValueError("invalid rates or CPU assignment in calibration")
        if not self.document.get("passed"):
            raise ValueError("CPU calibration did not pass the timing checks")

    def slots(self, seats, workers):
        cpus = list(self.rates)
        if len(cpus) < seats * workers:
            raise ValueError(f"need {seats * workers} calibrated physical cores, found {len(cpus)}")
        return [tuple((cpu, self.rates[cpu]) for cpu in cpus[i:i + seats])
                for i in range(0, seats * workers, seats)]
