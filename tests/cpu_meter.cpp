// Measure the same fixed work with both SDK clocks inside a real referee seat.
#include "solo_cpu.hpp"
#include <cstdint>
#include <iostream>
#include <string>

int main() {
    std::string message;
    if (!std::getline(std::cin, message)) return 1;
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
