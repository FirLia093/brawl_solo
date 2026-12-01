// Legal engineering load fixture. Identical movement at each work level.
#include "solo.hpp"
#include <cstdint>
#ifndef SOLO_WORK
#define SOLO_WORK 0
#endif
struct ProfileBot {
    solo::GameInfo info;
    volatile std::uint32_t retained = 1;
    void init(const solo::GameInfo& game) { info = game; }
    solo::Action decide(const solo::Observation& obs) {
        std::uint32_t state = retained;
        for (int i = 0; i < SOLO_WORK; ++i) {
            state = state * 1664525u + 1013904223u;
            state ^= state >> 11;
        }
        retained = state;
        return {solo::unit(info.map.center() - obs.me.pos), {}, solo::Ability::none};
    }
};
int main() { ProfileBot bot; return solo::run(bot); }
