// Test driver for test_sdk.py. Uses a test-only stream of full hypothetical states.
#include "solo.hpp"
#include <iomanip>
#include <limits>

using namespace solo;
using std::cout;

template <class T> void value(T v) { cout << v; }
template <class T> void value(const std::optional<T>& v) { if (v) value(*v); else cout << "null"; }
void value(Vec v) { cout << '[' << v.x << ',' << v.y << ']'; }
void value(const std::optional<Vec>& v) { if (v) value(*v); else cout << "null"; }
void value(Cell c) { cout << '[' << c.x << ',' << c.y << ']'; }
void value(bool b) { cout << (b ? "true" : "false"); }
void value(Ability a) { cout << '"' << ability_names[int(a)] << '"'; }

template <class First, class... Rest> void row(First first, Rest... rest) {
    cout << '[';
    value(first);
    ((cout << ',', value(rest)), ...);
    cout << ']';
}
template <class T, class Write> void list(const T& xs, Write write) {
    cout << '[';
    bool comma = false;
    for (const auto& x : xs) {
        if (comma) cout << ',';
        write(x);
        comma = true;
    }
    cout << ']';
}
void motion(const std::optional<MotionState>& m) {
    constexpr const char* names[]{"dash", "hop", "flight", "strike"};
    if (!m) { cout << "null"; return; }
    cout << '[';
    row(m->start, m->end, m->begin, m->until, m->cast, names[int(m->kind)] == std::string_view("strike") ? m->power : 1, m->stopped);
    cout << ",\"" << names[int(m->kind)] << "\",";
    list(m->touched, [](auto id) { value(id); });
    cout << ']';
}
void snapshot(const GameState& g) {
    cout << '[';
    row(g.tick, g.ring(), g.finished(), g.scores()[0], g.scores()[1],
        g.delayed_enemy(0), g.delayed_enemy(1), g.serial);
    cout << ',';
    list(g.people, [](const HeroState& p) {
        cout << '[';
        row(p.id, p.loadout.hero, p.loadout.gadget, p.loadout.star, p.pos, p.vel, p.hp, p.ammo,
            p.progress, p.energy, p.cubes, p.death, p.gadget_ready, p.passive_ready, p.unlock,
            p.full_since, p.primed, p.haste, p.slow, p.shield, p.reveal, p.action, p.combat);
        cout << ',';
        motion(p.motion);
        cout << ']';
    });
    cout << ',';
    list(g.projectiles, [](const ProjectileState& b) {
        cout << '[';
        row(b.id, b.source, b.cast, b.kind, b.pos, b.direction, b.speed, b.remaining, b.traveled,
            b.damage, b.radius, b.pierce, b.breaks, b.push, b.power);
        cout << ',';
        list(b.touched, [](auto id) { value(id); });
        cout << ']';
    });
    cout << ',';
    list(g.explosions, [](const ExplosionState& b) {
        row(b.id, b.source, b.cast, b.kind, b.pos, b.due, b.radius, b.damage, b.breaks, b.push, b.direction, b.power);
    });
    cout << ',';
    list(g.pending, [](const PendingCast& e) {
        row(e.due, e.source, e.kind, e.direction, e.cast, e.aim, e.power, e.buff, e.long_strike, e.index);
    });
    cout << ',';
    list(g.crates, [](const CrateState& b) { row(b.id, b.pos, b.hp); });
    cout << ',';
    list(g.cubes, [](const CubeState& b) { row(b.id, b.pos); });
    cout << ',';
    list(g.map.broken(), [](Cell c) { value(c); });
    cout << ',';
    constexpr const char* names[]{"cast", "shot", "throw", "hit", "crate_hit", "storm", "death", "pickup"};
    list(g.events, [&](const Event& e) {
        cout << "[\"" << names[int(e.type)] << "\",";
        row(e.seat, e.target, e.cast, e.kind, e.id, e.damage);
        cout << ']';
    });
    cout << ']';
}

std::optional<Action> decode(const Json& j, Vec pos) {
    if (j.type != Json::Type::object) return {};
    Action a;
    for (const auto& item : j.object) {
        const auto& [k, v] = item;
        if (k == "act") {
            if (v.type != Json::Type::string) return {};
            try { a.act = ability(v.text); } catch (const std::invalid_argument&) { return {}; }
        } else if (k == "aim" || k == "move") {
            if (v.array.size() != 2 || v[0].type != Json::Type::number || v[1].type != Json::Type::number) return {};
            (k == "aim" ? a.aim : a.move) = point(v);
        } else return {};
    }
    if (a.act != Ability::none && !j.object.count("aim")) a.aim = pos;
    if (valid_action(a)) return a;
    return {};
}

GameState start(const Json& j) {
    std::vector<std::string> rows;
    std::vector<Vec> crates;
    std::array<Vec, 2> pos;
    std::array<LoadoutConfig, 2> kits;
    for (const auto& r : j["rows"].array) rows.push_back(r.text);
    for (const auto& b : j["boxes"].array) crates.push_back(point(b));
    for (int i = 0; i < 2; ++i) {
        const auto& p = j["people"][i];
        pos[i] = point(p["pos"]);
        kits[i] = {int(p["hero"].number), int(p["gadget"].number), int(p["star"].number)};
    }
    GameState g(MapState(std::move(rows)), kits, pos, crates);
    g.tick = int(j["tick"].number);
    g.max_steps = int(j["max_steps"].number);
    for (int i = 0; i < 2; ++i) {
        const auto& p = j["people"][i];
        auto& out = g.people[i];
        out.hp = p["hp"].number;
        out.energy = p["energy"].number;
        out.ammo = int(p["ammo"].number);
        out.cubes = int(p["cubes"].number);
        out.progress = int(p["progress"].number);
        out.gadget_ready = int(p["gadget_ready"].number);
        out.reveal = int(p["reveal"].number);
        out.primed = int(p["primed"].number);
    }
    g.capture_visibility();
    return g;
}

void expect(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(what);
}

void observation(const Json& j) {
    const auto info = parse_game_info(int(j["seat"].number), j["info"].text);
    const auto o = parse_observation(j["observation"].text);
    auto g = make_hypothesis(info, o);
    auto branch = g.clone();
    const auto enemy = 1 - info.seat;
    expect(g.people[info.seat].pos == o.me.pos, "self position lost");
    expect(g.people[enemy].present == !o.enemies.empty(), "unknown enemy promoted");
    expect(g.map.broken() == o.broken, "historical terrain changed");
    expect(g.explosions.empty() && g.projectiles.empty() && g.pending.empty(), "unknown attack state promoted");
    if (g.people[enemy].present) {
        expect(g.people[enemy].pos == o.enemies.front().pos, "enemy position rewritten");
        expect(g.delayed_enemy(info.seat) == std::optional<Vec>(o.enemies.front().pos), "historical visibility lost");
    } else expect(!g.delayed_enemy(info.seat), "unobserved enemy leaked");
    expect(!g.delayed_enemy(enemy), "enemy history invented");
    auto emit_shot = [](const ObservedProjectile& b) {
        row(b.track, b.mine, b.pos, b.direction, b.speed, b.radius, b.remaining, b.kind, b.pierce, b.breaks);
    };
    expect(branch.advance({}, 1) == 1 && g.tick == o.tick && branch.tick == o.tick + 1, "branch aliased");
    cout << '[';
    row(o.tick, o.seen_tick, o.alive, o.ring, g.people[enemy].present, g.delayed_enemy(info.seat));
    cout << ',';
    list(o.shots, emit_shot);
    cout << ',';
    list(o.warnings, [](const ObservedWarning& b) { row(b.track, b.mine, b.pos, b.due, b.radius, b.landing()); });
    cout << ',';
    list(g.map.broken(), [](Cell c) { value(c); });
    cout << ']';
}

void helpers() {
    const MapState blocked({"#####", "#.+.#", "##..#", "#...#", "#####"});
    expect(blocked.obscured({1.5, 1.5}, {3.5, 1.5}), "ray crosses wall");
    expect(!blocked.legal_move({1.5, 1.5}, {3.5, 1.5}), "move crosses wall");
    expect(shortest_path(blocked, {1, 1}, {3, 1}).empty(), "path cuts corner");
    auto open = blocked;
    expect(open.destroy({2, 1}) && !open.obscured({1.5, 1.5}, {3.5, 1.5}), "destroyed wall blocks ray");
    expect(shortest_path(open, {1, 1}, {3, 1}).size() == 3 && blocked.wall({2, 1}), "map copy leaked");
    expect(segment_circle({1, 1}, {4, 0}, {3, 1}, 1).value() == 0.25, "circle contact time");
    expect(circles_overlap({1, 1}, 1, {3, 1}, 1), "touching circles");
    expect(!valid_action({{std::numeric_limits<double>::quiet_NaN(), 0}, {}, Ability::none}), "NaN action");
    const auto a = Reader(action({{1e-14, -1e6}, {0.1234567890123456, 0}, Ability::attack})).value();
    expect(point(a["move"]).x == 1e-14 && point(a["aim"]).x == 0.1234567890123456, "action precision");
    CpuTimer timer;
    expect(timer.elapsed_ms() >= 0 && cpu_time_ns(true) >= 0, "CPU clock unavailable");
#ifdef _WIN32
    const auto cycles = cpu_cycles();
    expect(cycles && cpu_cycles() >= cycles && cpu_cycles(true), "CPU cycle count unavailable");
#endif
}

int main() {
    std::ios::sync_with_stdio(false);
    cout << std::setprecision(17);
    try {
        helpers();
        GameState g;
        for (std::string line; std::getline(std::cin, line);) {
            const auto j = Reader(std::string_view(line).substr(2)).value();
            if (line[0] == 'I') {
                g = start(j);
                snapshot(g);
            } else if (line[0] == 'O') {
                observation(j);
            } else {
                const auto a = decode(j[0], g.people[0].pos), b = decode(j[1], g.people[1].pos);
                g.step({a.value_or(Action{}), b.value_or(Action{})});
                cout << '[';
                row(bool(a), bool(b));
                cout << ',';
                snapshot(g);
                cout << ']';
            }
            cout << '\n' << std::flush;
        }
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
