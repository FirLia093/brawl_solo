#include "solo.hpp"
#include <iostream>

int main() {
    solo::MapState map({"#####", "#.#.#", "#...#", "#####"});
    auto path = solo::shortest_path(map, {1, 1}, {3, 1});
    for (auto cell : path) std::cout << cell.x << ' ' << cell.y << '\n';
}
