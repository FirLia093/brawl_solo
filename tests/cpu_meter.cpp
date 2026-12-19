// Measure the same fixed work with both SDK clocks inside a real referee seat.
#include "solo_cpu.hpp"
#include <chrono>
#include <cstdint>
#include <iostream>
#include <string>

#ifdef _WIN32
// Self-profile only the engineering thread during a fixed work interval.
bool dispatch_work(HANDLE profile) {
    std::string message;
    std::uint32_t state = 1;
    std::cout << "READY" << std::endl;
    for (int tick = 0; std::getline(std::cin, message); ++tick) {
        PERFORMANCE_DATA a{}, b{};
        a.Size = b.Size = sizeof(PERFORMANCE_DATA);
        a.Version = b.Version = PERFORMANCE_DATA_VERSION;
        if (ReadThreadProfilingData(profile, READ_THREAD_PROFILING_FLAG_DISPATCHING, &a)) return false;
        const auto start = std::chrono::steady_clock::now();
        const auto before = solo::cpu_cycles(true);
        for (int i = 0; i < 6750000; ++i) {
            state = state * 1664525u + 1013904223u;
            state ^= state >> 11;
        }
        const auto after = solo::cpu_cycles(true);
        const auto elapsed = std::chrono::steady_clock::now() - start;
        if (ReadThreadProfilingData(profile, READ_THREAD_PROFILING_FLAG_DISPATCHING, &b) || !before || !after)
            return false;
        std::cout << "ACTION " << tick << " {\"cycles\":" << *after - *before
                  << ",\"switches\":" << b.ContextSwitchCount - a.ContextSwitchCount
                  << ",\"dispatch_cycles\":" << b.CycleTime - a.CycleTime
                  << ",\"wall_us\":" << std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count()
                  << ",\"state\":" << state << "}" << std::endl;
    }
    return true;
}
#endif

int main() {
    std::string message;
    if (!std::getline(std::cin, message)) return 1;
#ifdef _WIN32
    if (message == "INIT 1 0 dispatch") {
        HANDLE profile = nullptr;
        const auto rc = EnableThreadProfiling(GetCurrentThread(), THREAD_PROFILING_FLAG_DISPATCH, 0, &profile);
        if (rc != ERROR_SUCCESS) {
            std::cerr << "EnableThreadProfiling: " << rc << std::endl;
            return 3;
        }
        const bool ok = dispatch_work(profile);
        DisableThreadProfiling(profile);
        return ok ? 0 : 4;
    }
#endif
    std::cout << "READY" << std::endl;
    volatile std::uint32_t state = 1;
    for (int tick = 0; std::getline(std::cin, message); ++tick) {
        solo::CpuTimer timer(true);
        auto before = solo::cpu_cycles(true);
        for (int i = 0; i < 1800000; ++i) {
            std::uint32_t next = state * 1664525u + 1013904223u;
            state = next ^ (next >> 11);
        }
        auto after = solo::cpu_cycles(true);
        if (!before || !after || *after < *before) return 2;
        const auto elapsed = timer.elapsed_ms();
        std::cout << "ACTION " << tick << " {\"cycles\":" << (*after - *before)
                  << ",\"coarse_ms\":" << elapsed << "}" << std::endl;
    }
}
