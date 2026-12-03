#include "solo.hpp"
#include <iostream>
#include <chrono>

int main() {
    using Clock = std::chrono::steady_clock;
    const auto start = Clock::now();
    solo::CpuTimer timer(true);
    double total = 0;
    for (int batch = 0; batch < 32; ++batch) {
        const double used = timer.elapsed_ms();
        const auto wall = std::chrono::duration<double, std::milli>(Clock::now() - start);
        // Stop conservatively even when the Windows process timer has not advanced.
        if (used < 0 || used >= solo::turn_cpu_budget_ms / 2 ||
            wall.count() >= solo::turn_cpu_budget_ms / 2) break;
        for (int i = 1; i <= 1000; ++i) total += 1.0 / (batch * 1000 + i);
    }
    // The bounded loop also limits work when OS accounting updates in coarse ticks.
    std::cout << total << '\n';
}
