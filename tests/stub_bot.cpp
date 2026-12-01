#include "arena_bot.hpp"

struct FixtureBot {
    void init(int, std::string_view) {}

    std::string decide(int, std::string_view) {
        return "7";
    }
};

int main() {
    FixtureBot bot;
    return arena::run(bot);
}
