#pragma once
#include <cstdint>
#include <optional>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <time.h>
#endif

namespace solo {
inline constexpr double turn_cpu_budget_ms = 10;

// CPU accounting time in nanoseconds. The OS decides the accounting granularity.
inline std::int64_t cpu_time_ns(bool process = false) {
#ifdef _WIN32
    FILETIME created, exited, kernel, user;
    const bool ok = process
        ? GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user) != 0
        : GetThreadTimes(GetCurrentThread(), &created, &exited, &kernel, &user) != 0;
    if (!ok) return -1;
    const auto units = [](FILETIME t) {
        return (std::uint64_t(t.dwHighDateTime) << 32) | t.dwLowDateTime;
    };
    return std::int64_t((units(kernel) + units(user)) * 100);
#elif defined(CLOCK_THREAD_CPUTIME_ID) && defined(CLOCK_PROCESS_CPUTIME_ID)
    timespec ts{};
    const auto clock = process ? CLOCK_PROCESS_CPUTIME_ID : CLOCK_THREAD_CPUTIME_ID;
    if (clock_gettime(clock, &ts)) return -1;
    return std::int64_t(ts.tv_sec) * 1000000000 + ts.tv_nsec;
#else
    (void)process;
    return -1;
#endif
}

// Finer-grained Windows work counter. Cycles are not elapsed nanoseconds.
inline std::optional<std::uint64_t> cpu_cycles(bool process = false) {
#ifdef _WIN32
    ULONG64 cycles = 0;
    const bool ok = process
        ? QueryProcessCycleTime(GetCurrentProcess(), &cycles) != 0
        : QueryThreadCycleTime(GetCurrentThread(), &cycles) != 0;
    if (ok) return std::uint64_t(cycles);
#else
    (void)process;
#endif
    return {};
}

class CpuTimer {
    bool process;
    std::int64_t start;
public:
    explicit CpuTimer(bool whole_process = false) : process(whole_process), start(cpu_time_ns(process)) {}
    double elapsed_ms() const {
        const auto now = cpu_time_ns(process);
        return start < 0 || now < start ? -1.0 : (now - start) / 1e6;
    }
};
}
