#include "solo.hpp"

struct Player {
    solo::MapState map;
    void init(const solo::GameInfo& info) { map = info.map; }

    solo::Action decide(const solo::Observation& obs) {
        for (auto cell : obs.broken) map.destroy(cell);
        const auto target = obs.enemies.empty() ? map.center() : obs.enemies.front().pos;
        const auto path = solo::shortest_path(map, solo::cell_of(obs.me.pos), solo::cell_of(target));
        solo::Action action{};
        if (path.size() > 1)
            action.move = solo::unit(solo::cell_center(path[1]) - obs.me.pos);
        if (!obs.enemies.empty() && !map.obscured(obs.me.pos, target)) {
            action.aim = target;
            action.act = solo::Ability::attack;
        }
        return action;
    }
};

int main() {
    Player player;
    return solo::run(player);
}
