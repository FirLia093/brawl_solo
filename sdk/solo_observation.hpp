#pragma once

// Protocol types and typed entry point, included by solo.hpp.
namespace solo {
struct GameInfo {
    int seat = 0, seats = 2;
    std::string game, rules, mode;
    MapState map;
    Vec spawn;
    std::vector<Vec> spawns, boxes;
    std::vector<int> hero_ids;
    LoadoutConfig loadout;
    double seconds_per_step = step_seconds;
};
struct ObservedEnemy {
    int id = 0, hero = 0, cubes = 0;
    Vec pos, vel;
    double hp = 0;
    Ability action = Ability::none;
};
struct ObservedProjectile {
    std::uint32_t track = 0;
    bool mine = false, pierce = false, breaks = false;
    Vec pos, direction;
    double speed = 0, remaining = 0, radius = 0;
    Ability kind = Ability::none;
};
struct ObservedWarning {
    std::optional<std::uint32_t> track;
    bool mine = false;
    Vec pos;
    int due = 0;
    double radius = 0;
    bool landing() const { return !track; }
    bool covers(Vec point) const { return !landing() && distance(point, pos) <= radius; }
};
struct Observation {
    int tick = 0, alive = 0;
    double ring = 0;
    HeroState me;
    std::optional<int> seen_tick;
    std::vector<ObservedEnemy> enemies;
    std::vector<ObservedProjectile> shots;
    std::vector<ObservedWarning> warnings;
    std::vector<CrateState> boxes;
    std::vector<CubeState> cubes;
    std::vector<Cell> broken;
};

inline GameInfo parse_game_info(int seat, std::string_view raw) {
    const auto root = Reader(raw).value();
    const auto& data = root["data"];
    GameInfo info;
    info.seat = seat;
    info.seats = int(root["seats"].number);
    info.game = root["game"].text;
    info.rules = root["rules"].text;
    info.mode = data["mode"].text;
    info.spawn = point(data["spawn"]);
    info.seconds_per_step = data["step_seconds"].number;
    info.loadout = {int(data["hero"].number), int(data["gadget"].number), int(data["star"].number)};
    for (const auto& v : data["spawns"].array) info.spawns.push_back(point(v));
    for (const auto& v : data["boxes"].array) info.boxes.push_back(point(v));
    for (const auto& v : data["heroes"].array) info.hero_ids.push_back(int(v.number));
    std::vector<std::string> rows;
    for (const auto& v : data["rows"].array) rows.push_back(v.text);
    info.map = MapState(std::move(rows));
    return info;
}

namespace detail {
inline HeroState public_self(const Json& q, int tick) {
    HeroState p;
    p.id = int(q["id"].number);
    p.loadout = {int(q["hero"].number), int(q["gadget"].number), int(q["star"].number)};
    p.pos = point(q["pos"]);
    p.vel = point(q["vel"]);
    p.hp = q["hp"].number;
    p.energy = q["energy"].number;
    p.cubes = int(q["cubes"].number);
    p.ammo = int(q["ammo"].number);
    p.progress = int(q["progress"].number);
    p.full_since = int(q["full_since"].number);
    p.unlock = int(q["unlock"].number);
    p.gadget_ready = int(q["gadget_ready"].number);
    p.passive_ready = int(q["passive_ready"].number);
    p.primed = int(q["primed"].number);
    p.haste = int(q["haste"].number);
    p.slow = int(q["slow"].number);
    p.shield = int(q["shield"].number);
    p.action = ability(q["action"].text);
    // The wire has no combat or reveal timer. Use the snapshot tick as a hypothesis.
    p.combat = p.reveal = tick;
    return p;
}
}

inline Observation parse_observation(std::string_view raw) {
    const auto root = Reader(raw).value();
    Observation o;
    o.tick = int(root["tick"].number);
    o.alive = int(root["alive"].number);
    o.ring = root["ring"].number;
    o.me = detail::public_self(root["me"], o.tick);
    const auto& seen = root["seen"];
    if (seen["tick"].type != Json::Type::null) o.seen_tick = int(seen["tick"].number);
    for (const auto& e : seen["enemies"].array)
        o.enemies.push_back({int(e["id"].number), int(e["hero"].number), int(e["cubes"].number),
                             point(e["pos"]), point(e["vel"]), e["hp"].number, ability(e["action"].text)});
    for (const auto& b : seen["shots"].array)
        o.shots.push_back({std::uint32_t(b["id"].number), bool(b["mine"].number), bool(b["pierce"].number),
                           bool(b["breaks"].number), point(b["pos"]), point(b["direction"]),
                           b["speed"].number, b["remaining"].number, b["radius"].number, ability(b["kind"].text)});
    for (const auto& b : seen["warnings"].array) {
        ObservedWarning w;
        if (b["id"].type == Json::Type::number) {
            w.track = std::uint32_t(b["id"].number);
            w.mine = bool(b["mine"].number);
        }
        w.pos = point(b["pos"]);
        w.due = int(b["due"].number);
        w.radius = b["radius"].number;
        o.warnings.push_back(w);
    }
    for (const auto& b : seen["boxes"].array)
        o.boxes.push_back({std::uint32_t(b["id"].number), point(b["pos"]), b["hp"].number});
    for (const auto& b : seen["cubes"].array)
        o.cubes.push_back({std::uint32_t(b["id"].number), point(b["pos"])});
    for (const auto& c : seen["broken"].array) o.broken.push_back({int(c[0].number), int(c[1].number)});
    return o;
}

// Promote only public or explicitly assumed fields. The external snapshot is historical.
inline GameState make_hypothesis(const GameInfo& info, const Observation& o) {
    if (info.mode != "duel" || info.seats != 2 || info.seat < 0 || info.seat >= 2 || o.me.id != info.seat)
        throw std::invalid_argument("hypothesis requires a matching Solo seat");
    GameState g;
    g.map = info.map;
    g.tick = o.tick;
    g.people[info.seat] = o.me;
    auto& rival = g.people[1 - info.seat];
    rival.loadout = info.loadout;
    rival.hp = rival.max_hp();
    rival.present = false;
    rival.combat = rival.reveal = rival.full_since = o.tick;
    if (o.seen_tick) {
        for (const auto& enemy : o.enemies) {
            if (enemy.id != rival.id) continue;
            rival.present = true;
            rival.loadout.hero = enemy.hero;
            rival.pos = enemy.pos;
            rival.vel = enemy.vel;
            rival.hp = enemy.hp;
            rival.cubes = enemy.cubes;
            rival.action = enemy.action;
            g.set_seen_enemy(*o.seen_tick, info.seat, enemy.pos);
            break;
        }
        for (Cell c : o.broken) g.map.destroy(c);
        g.crates = o.boxes;
        g.cubes = o.cubes;
    } else if (o.tick == 0) {
        for (Vec box : info.boxes) g.crates.push_back({g.new_id(), box});
    }
    return g;
}

template <class Bot>
int run(Bot& bot) {
    struct Bridge {
        Bot& bot;
        GameInfo info;
        void init(int seat, std::string_view raw) {
            info = parse_game_info(seat, raw);
            bot.init(info);
        }
        std::string decide(int tick, std::string_view raw) {
            const auto o = parse_observation(raw);
            if (o.tick != tick) throw std::runtime_error("observation tick does not match TURN");
            return solo::action(bot.decide(o));
        }
    } bridge{bot, {}};
    return arena::run(bridge);
}
}
