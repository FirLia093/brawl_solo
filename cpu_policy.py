"""Host-bound CPU calibration policy shared by tournament and local formal mode."""

import ctypes as C
from contextlib import contextmanager
from functools import lru_cache
import json
from math import isfinite
from statistics import median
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


def valid_core_set(machine, cpus):
    """Either SMT sibling may be selected, but never both on the same physical core."""
    cpus = list(cpus)
    reserved = referee_mask(machine)
    highest = max(row["efficiency_class"] for row in machine["topology"])
    by_cpu = {row["cpu"]: row["core"] for row in machine["topology"]
              if row["efficiency_class"] == highest and not reserved & (1 << row["cpu"])}
    return (bool(cpus) and all(type(c) is int and c in by_cpu for c in cpus)
            and len({by_cpu[c] for c in cpus}) == len(cpus))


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


TIMING = "qpc-dispatch-v1"


def valid_evidence(rows, n, ms):
    return (isinstance(rows, list) and len(rows) == n and all(
        isinstance(row, dict) and all(type(row.get(k)) is int for k in
            ("inner_ns", "outer_ns", "cycles", "dispatch_cycles", "switches"))
        and row["outer_ns"] >= row["inner_ns"] >= ms * 1_000_000
        and row["cycles"] > 0 and row["dispatch_cycles"] > 0 and row["switches"] >= 0
        for row in rows))


def calibration_failures(doc):
    """Recompute admission from measurements; never trust the stored verdict alone."""
    failures = []

    def positive(value):
        return type(value) in (int, float) and isfinite(value) and value > 0

    timed = doc.get("timing") == TIMING
    if "timing" in doc and (not timed or doc.get("load_sync") != "barrier-v1"):
        return ["unknown timing method"]
    samples = doc["samples"]
    if type(samples) is not int or samples < 8:
        return ["insufficient samples"]
    rates = doc["cycles_per_ms"]
    if doc.get("load_sync") not in (None, "barrier-v1"):
        return ["unknown simultaneous load measurement"]
    if not rates or any(set(doc[k]) != set(rates) for k in ("isolated_windows", "concurrent_measurements")):
        return ["incomplete core measurements"]
    for cpu, rate in rates.items():
        if not positive(rate):
            return ["invalid cycle rate"]
        for mode in ("isolated_windows", "concurrent_measurements"):
            measurement = doc[mode][cpu]
            tag = f"{mode}/CPU{cpu}"
            if not timed and ("fit" in measurement or any("evidence" in v for v in measurement["windows"].values())):
                failures.append(tag + " missing timing method")
            if mode == "concurrent_measurements" and doc.get("load_sync"):
                if measurement.get("participants") != len(rates):
                    failures.append(tag + " incomplete simultaneous load")
            fitted = measurement["rate"]
            if not positive(fitted):
                failures.append(tag + " invalid rate")
                continue
            if (mode == "isolated_windows" and fitted != rate) or abs(fitted/rate - 1) >= .03:
                failures.append(tag + " rate")
            ratios = measurement["ratio_samples"]
            if len(ratios) != samples or not all(map(positive, ratios)):
                failures.append(tag + " missing fit samples")
                continue
            if timed:
                fit = measurement.get("fit")
                if not valid_evidence(fit, samples, 35) or ratios != [
                        2_000_000 * s["cycles"] / (s["inner_ns"] + s["outer_ns"]) for s in fit]:
                    failures.append(tag + " fit evidence")
            if fitted != median(sorted(ratios)[samples//2:]) or (max(ratios)-min(ratios))/fitted >= .12:
                failures.append(tag + " spread")
            for target in (2, 8, 10, 12, 18, 20, 22, 30):
                window = measurement["windows"][str(target)]
                values = window["process_ms_samples"]
                if timed:
                    evidence = window.get("evidence")
                    if (not valid_evidence(evidence, samples, target)
                            or values != [r["cycles"] / rate for r in evidence]):
                        failures.append(f"{tag} {target} ms evidence")
                if len(values) != samples or any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in values):
                    failures.append(f"{tag} {target} ms missing samples")
                    continue
                if ((target == 8 and max(values) > 10) or (target == 12 and min(values) <= 10)
                        or (target == 10 and sorted(abs(x-10) for x in values)[(95*samples+99)//100-1] >= 1)):
                    failures.append(f"{tag} {target} ms")
    return failures


def repeat_passed(doc):
    """Formal jobs need two distinct complete passing measurements on the frozen core set."""
    prior = doc.get("previous_run")
    if not prior or prior.get("passed") is not True or doc.get("passed") is not True:
        return False
    if any(prior.get(key) != doc.get(key) for key in ("version", "host", "samples", "soak_seconds", "load_sync", "timing")):
        return False
    if list(prior["cycles_per_ms"]) != list(doc["cycles_per_ms"]):
        return False
    for mode in ("isolated_windows", "concurrent_measurements"):
        if any(prior[mode][cpu]["ratio_samples"] == doc[mode][cpu]["ratio_samples"]
               for cpu in doc["cycles_per_ms"]):
            return False
    return not calibration_failures(prior) and not calibration_failures(doc)


def require_current_timing(document):
    """Old meters are for historical review and public developer rehearsals only."""
    if document.get("timing") != TIMING or not repeat_passed(document):
        raise ValueError("formal freeze requires two current measurements with dispatch evidence")


def checked_rates(document, machine):
    """Check recorded data offline. The executing judge must also match the live host."""
    if document.get("version") != 2:
        raise ValueError("current judge requires a version 2 calibration with raw samples")
    if document["host"] != machine:
        raise ValueError("CPU calibration is for a different host, OS, Python or available CPU topology")
    rates = {int(k): v for k, v in document["cycles_per_ms"].items()}
    if (list(map(str, rates)) != list(document["cycles_per_ms"])
            or not valid_core_set(machine, rates)
            or not all(type(x) in (int, float) and isfinite(x) and x > 0 for x in rates.values())):
        raise ValueError("invalid rates or CPU assignment in calibration")
    if document.get("passed") is not True or calibration_failures(document):
        raise ValueError("CPU calibration did not pass the timing checks")
    return rates


class Calibration:
    def __init__(self, path: Path):
        self.document = json.loads(path.read_text(encoding="utf-8-sig"))
        self.machine = host()
        self.rates = checked_rates(self.document, self.machine)

    def slots(self, seats, workers, *, exact=False, require_repeat=False):
        if require_repeat and not repeat_passed(self.document):
            raise ValueError("formal competition requires a distinct passing repeat on the same machine and cores")
        cpus = list(self.rates)
        if exact and len(cpus) != seats * workers:
            raise ValueError("calibrate the exact core set for the frozen concurrency")
        if len(cpus) < seats * workers:
            raise ValueError(f"need {seats * workers} calibrated physical cores, found {len(cpus)}")
        return [tuple((cpu, self.rates[cpu]) for cpu in cpus[i:i + seats])
                for i in range(0, seats * workers, seats)]
