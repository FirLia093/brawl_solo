#include "solo.hpp"
#include <iostream>

int main() {
    solo::ObservedEnemy enemy{};
    enemy.pos = {2, 3};
    enemy.vel = {1, 0}; // Tiles per second in the delayed sample.
    int tick = 10, seen_tick = 6;
    auto estimate = enemy.pos + enemy.vel * ((tick - seen_tick) * solo::step_seconds);
    // A turn, wall or ability between the two ticks can invalidate this assumption.
    std::cout << estimate.x << ' ' << estimate.y << '\n';
}
