#include "solo.hpp"
#include <iostream>

int main() {
    using namespace solo;
    MapState map({"#######", "#.....#", "#.....#", "#.....#", "#######"});
    const GameState baseline(map, {LoadoutConfig{}, LoadoutConfig{}}, {Vec{2.5, 2.5}, Vec{4.5, 2.5}});
    auto wait = baseline.clone();
    auto attack = baseline.clone();
    GameState::Actions actions{};
    actions[0] = {{}, baseline.people[1].pos, Ability::attack};
    wait.advance({}, 16);
    attack.advance(actions, 1);
    attack.advance({}, 15);
    std::cout << "Seat 1 HP after idle: " << wait.people[1].hp << '\n'
              << "Seat 1 HP after attack: " << attack.people[1].hp << '\n';
}
