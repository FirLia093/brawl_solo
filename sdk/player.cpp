#include "solo.hpp"

struct Player {
    solo::GameInfo info;

    void init(const solo::GameInfo& game) { info = game; }

    solo::Action decide(const solo::Observation& obs) {
        // Example input: walk toward the map center. Replace this with your policy.
        return {solo::unit(info.map.center() - obs.me.pos), {}, solo::Ability::none};
    }
};

int main() {
    Player player;
    return solo::run(player);
}
