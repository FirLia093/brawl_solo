#ifndef AI_ARENA_BOT_HPP
#define AI_ARENA_BOT_HPP

#include <charconv>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>

namespace arena {

inline constexpr int wire_version = 1;

inline int read_integer(std::string_view& fields) {
    const auto separator = fields.find(' ');
    if (separator == std::string_view::npos) {
        throw std::runtime_error("expected integer followed by a payload");
    }
    int value = 0;
    const char* end = fields.data() + separator;
    const auto parsed = std::from_chars(fields.data(), end, value);
    if (parsed.ec != std::errc{} || parsed.ptr != end || value < 0) {
        throw std::runtime_error("invalid integer in message header");
    }
    fields.remove_prefix(separator + 1);
    return value;
}

// Agent::init receives the seat and a JSON object. Agent::decide receives a
// step number and game-specific JSON, and returns a single JSON action value.
template <typename Agent>
int run(Agent& agent) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    try {
        std::string line;
        if (!std::getline(std::cin, line)) {
            return 0;
        }
        std::string_view fields(line);
        if (fields.substr(0, 5) != "INIT ") {
            throw std::runtime_error("expected INIT");
        }
        fields.remove_prefix(5);
        if (read_integer(fields) != wire_version) {
            throw std::runtime_error("unsupported arena wire version");
        }
        const int seat = read_integer(fields);
        agent.init(seat, fields);
        std::cout << "READY\n" << std::flush;

        while (std::getline(std::cin, line)) {
            fields = line;
            if (fields.substr(0, 5) != "TURN ") {
                throw std::runtime_error("expected TURN");
            }
            fields.remove_prefix(5);
            const int tick = read_integer(fields);
            const std::string action = agent.decide(tick, fields);
            if (action.empty() || action.find_first_of("\r\n") != std::string::npos) {
                throw std::runtime_error("action must fit on one line");
            }
            std::cout << "ACTION " << tick << ' ' << action << '\n' << std::flush;
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}

}  // namespace arena

#endif
