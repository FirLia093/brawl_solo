#include "arena_bot.hpp"

struct Bot {
    void init(int seat, std::string_view game_info_json) {
        // Decode and retain the setup fields your episode defines.
    }

    std::string decide(int tick, std::string_view observation_json) {
        // Decode this step's observation and return a legal JSON action.
        return "null";
    }
};

int main() {
    Bot bot;
    return arena::run(bot);
}
