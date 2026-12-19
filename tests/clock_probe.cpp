// Trusted, single-threaded host diagnostic only. Never linked into a player or a judge.
#include "solo_cpu.hpp"
#include <intrin.h>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>

using u64 = std::uint64_t;
static u64 frequency;

static u64 stamp() {
    LARGE_INTEGER t;
    if (!QueryPerformanceCounter(&t)) throw std::runtime_error("QPC");
    return t.QuadPart;
}

static u64 reference_rate() {
    int r[4]{};
    __cpuid(r, 0);
    if (r[0] < 0x15) return 0;
    __cpuid(r, 0x15);
    const unsigned den = r[0], num = r[1], crystal = r[2];
    if (!den || !num || !crystal) return 0;
    u64 hz = u64(crystal) * num / den;
    return hz > 100000000 ? hz / 1000 : 0;
}

static u64 measured_rate() {
    const u64 start = stamp();
    _mm_lfence();
    const u64 a = __rdtsc();
    u64 end;
    do end = stamp(); while ((end - start) * 4 < frequency);
    _mm_lfence();
    const auto delta = __rdtsc() - a;
    return 100 * std::llround(double(delta) * frequency / (end - start) / 100000.);
}

class Profile {
    HANDLE handle = nullptr;
public:
    Profile() {
        if (EnableThreadProfiling(GetCurrentThread(), THREAD_PROFILING_FLAG_DISPATCH, 0, &handle))
            throw std::runtime_error("EnableThreadProfiling");
    }
    ~Profile() { DisableThreadProfiling(handle); }
    PERFORMANCE_DATA read() {
        PERFORMANCE_DATA data{};
        data.Size = sizeof(data);
        data.Version = PERFORMANCE_DATA_VERSION;
        if (ReadThreadProfilingData(handle, READ_THREAD_PROFILING_FLAG_DISPATCHING, &data))
            throw std::runtime_error("ReadThreadProfilingData");
        return data;
    }
};

static void trial(Profile& profile, int loops, int wall_ms, bool pause) {
    std::uint32_t state = 1;
    const auto a = profile.read();
    const auto start = stamp();
    const auto c0 = solo::cpu_cycles(true).value();
    const auto inner_start = stamp();
    if (pause) Sleep(8);
    do {
        for (int i = 0; i < loops; ++i) {
            state = state * 1664525u + 1013904223u;
            state ^= state >> 11;
        }
    } while (wall_ms && (stamp() - inner_start) * 1000 < frequency * wall_ms);
    const auto inner_end = stamp();
    const auto c1 = solo::cpu_cycles(true).value();
    const auto end = stamp();
    const auto b = profile.read();
    if (c1 < c0 || b.CycleTime < a.CycleTime || end <= start)
        throw std::runtime_error("counter regression");
    std::cout << loops << ' ' << wall_ms << ' ' << pause << ' ' << state << ' '
              << c1-c0 << ' ' << (inner_end-inner_start) << ' ' << (end-start) << ' ' << b.CycleTime-a.CycleTime << ' '
              << b.ContextSwitchCount-a.ContextSwitchCount << '\n';
}

int main(int argc, char** argv) try {
    if (argc != 2) return 2;
    const auto cpu = std::stoul(argv[1]);
    LARGE_INTEGER freq;
    if (cpu >= sizeof(DWORD_PTR)*8 || !SetThreadAffinityMask(GetCurrentThread(), DWORD_PTR(1)<<cpu)
        || !QueryPerformanceFrequency(&freq)) return 3;
    frequency = freq.QuadPart;
    const auto cpuid = reference_rate();
    Profile profile;
    std::cout << frequency << ' ' << cpuid;
    for (int i = 0; i < 3; ++i) std::cout << ' ' << measured_rate();
    std::cout << std::endl;
    // The coordinator starts each batch only when all pinned workers are ready.
    int batches;
    if (!(std::cin >> batches) || batches < 1) return 4;
    for (int i = 0; i < batches; ++i) {
        for (int n : {2250000, 5500000, 6750000, 8250000, 13500000}) trial(profile, n, 0, false);
        trial(profile, 2250000, 0, true);
        for (int ms : {8, 10, 12, 18, 20, 22}) trial(profile, 4096, ms, false);
    }
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 5;
}
