#pragma once
#include "solo_geometry.hpp"
#include "solo_rules_data.hpp"
#include <array>
#include <cstdint>
#include <map>

namespace solo {
enum class Ability { none, attack, super, gadget, push };
inline constexpr std::array<std::string_view, 5> ability_names{"none", "attack", "super", "gadget", "push"};

struct Action {
    Vec move{}, aim{};
    Ability act = Ability::none;
};

inline bool valid_action(const Action& a) {
    const auto coordinate = [](Vec v) {
        return std::abs(v.x) <= 1e6 && std::abs(v.y) <= 1e6;
    };
    return a.act >= Ability::none && a.act <= Ability::gadget && coordinate(a.move) && coordinate(a.aim);
}

struct LoadoutConfig { int hero = 0, gadget = 1, star = 1; };
enum class MotionKind { dash, hop, flight, strike };
struct MotionState {
    Vec start{}, end{};
    int begin = 0, until = 0, cast = 0;
    MotionKind kind = MotionKind::dash;
    double power = 1;
    bool stopped = false;
    std::vector<std::int64_t> touched;
};

struct HeroState {
    int id = 0;
    LoadoutConfig loadout;
    bool present = true;
    Vec pos{}, vel{};
    double hp = 0, energy = 0;
    int cubes = 0, ammo = 3, progress = 0, full_since = 0;
    int unlock = 0, gadget_ready = 60, passive_ready = 0;
    int primed = 0, haste = 0, slow = 0, shield = 0, reveal = 0, combat = 0;
    Ability action = Ability::none;
    std::optional<int> death;
    std::optional<MotionState> motion;

    const HeroConfig& config() const { return heroes.at(loadout.hero); }
    double max_hp() const { return config().hp * (1 + 0.04 * cubes); }
    bool active() const { return present && !death; }
    bool airborne() const { return motion && (motion->kind == MotionKind::flight || motion->kind == MotionKind::hop); }
    bool flying() const { return motion && motion->kind == MotionKind::flight; }
    int reload_steps() const { return ammo >= 3 ? 0 : std::max(0, config().reload - progress); }
    int lock_steps(int tick) const { return std::max(0, std::max(unlock, motion ? motion->until : 0) - tick); }
    int gadget_steps(int tick) const { return std::max(0, gadget_ready - tick); }
    bool super_charged() const { return energy + epsilon >= config().threshold; }
    bool attack_ready(int tick) const {
        return active() && !motion && tick >= unlock && (ammo > 0 || reload_steps() <= 1);
    }
};

struct Effect {
    std::optional<std::uint32_t> id;
    int source = 0, cast = 0;
    Ability kind = Ability::attack;
    Vec pos{}, direction{};
    double radius = 0, damage = 0, power = 1, push = 0;
    bool breaks = false;
};
struct ProjectileState : Effect {
    double speed = 0, remaining = 0, traveled = 0;
    bool pierce = false;
    std::vector<std::int64_t> touched;
};
struct ExplosionState : Effect {
    int due = 0;
    bool covers(Vec point) const { return distance(point, pos) <= radius; }
};
struct PendingCast {
    int due = 0, source = 0, cast = 0, index = 0;
    Ability kind = Ability::none;
    Vec aim{}, direction{};
    double power = 1;
    bool buff = false, long_strike = false;
};
struct CubeState { std::uint32_t id = 0; Vec pos{}; };
struct CrateState { std::uint32_t id = 0; Vec pos{}; double hp = 2200; };

inline double projectile_step_distance(const ProjectileState& b) {
    return std::min(b.speed * step_seconds, b.remaining);
}
inline Vec projectile_endpoint(const ProjectileState& b) {
    return b.pos + b.direction * projectile_step_distance(b);
}

enum class EventType { cast, shot, throw_, hit, crate_hit, storm, death, pickup };
struct Event {
    EventType type;
    int seat;
    std::int64_t target = -1;
    int cast = 0;
    Ability kind = Ability::none;
    std::optional<std::uint32_t> id;
    double damage = 0;
};

class GameState {
    struct Hit { Effect effect; std::int64_t target; double damage; Vec direction; };
    using Starts = std::array<Vec, 2>;
    using CastTarget = std::pair<int, int>;
    struct VisibilityFrame {
        int tick = -1;
        std::array<std::optional<Vec>, 2> enemy;
    };
    std::array<VisibilityFrame, observation_delay + 1> history{};

    void refill(HeroState& p);
    void reload(HeroState& p, int steps);
    std::optional<Vec> jump_target(const HeroState& p, Vec aim, double reach) const;
    void start_motion(HeroState& p, Vec end, int duration, MotionKind kind, int cast);
    void cast(HeroState& p, const Action& action);
    void emit(const PendingCast& e);
    void bullet(const PendingCast& e, Vec direction, double speed, double reach, double damage,
                double radius = 0.10, bool pierce = false, bool breaks = false, double push = 0);
    void blast(const PendingCast& e, Vec pos, int delay, double radius, double damage,
               bool breaks = false, double push = 0);
    void walk(HeroState& p, const Action& action);
    bool shoot(ProjectileState& b, const Starts& starts, std::vector<Hit>& hits, std::vector<Cell>& breaks);
    void effects(const Starts& starts, std::vector<Hit>& hits, std::vector<Cell>& breaks);
    void resolve(const std::vector<Hit>& hits, std::vector<Cell>& breaks);

public:
    using Actions = std::array<Action, 2>;
    int tick = 0, max_steps = 1100;
    MapState map;
    std::array<HeroState, 2> people{};
    std::vector<ProjectileState> projectiles;
    std::vector<ExplosionState> explosions;
    std::vector<PendingCast> pending;
    std::vector<CrateState> crates;
    std::vector<CubeState> cubes;
    std::vector<Event> events;
    std::map<CastTarget, int> pellet_counts, pushed;
    std::map<int, double> drain;
    std::uint32_t serial = 0;

    GameState() { people[1].id = 1; }
    GameState(MapState terrain, std::array<LoadoutConfig, 2> kits, std::array<Vec, 2> spawns,
              const std::vector<Vec>& boxes = {}) : GameState() {
        if (!terrain.width()) throw std::invalid_argument("hypothesis requires terrain");
        map = std::move(terrain);
        for (int i = 0; i < 2; ++i) {
            if (kits[i].gadget < 1 || kits[i].gadget > 2 || kits[i].star < 1 || kits[i].star > 2)
                throw std::invalid_argument("loadout indices must be 1 or 2");
            people[i].loadout = kits[i];
            people[i].hp = people[i].max_hp();
            people[i].pos = spawns[i];
        }
        for (Vec box : boxes) crates.push_back({new_id(), box});
        capture_visibility();
    }
    GameState clone() const { return *this; }
    std::uint32_t new_id() { return ++serial * std::uint32_t{2654435761u}; }
    bool finished() const { return tick >= max_steps || people[0].death || people[1].death; }
    std::array<int, 2> scores() const {
        const int a = people[0].death.value_or(max_steps + 1), b = people[1].death.value_or(max_steps + 1);
        if (a == b) return {50, 50};
        return a < b ? std::array<int, 2>{0, 100} : std::array<int, 2>{100, 0};
    }
    double ring() const {
        const double fraction = std::clamp((tick - 400) / 500.0, 0.0, 1.0);
        const double outer = length(map.center());
        return outer + (1.0 - outer) * fraction;
    }
    bool outside_ring(Vec p) const { return distance(p, map.center()) > ring(); }
    bool enemy_visible(int seat) const {
        const auto& p = people.at(seat);
        const auto& q = people[1 - seat];
        if (!p.active() || !q.active()) return false;
        const double d = distance(p.pos, q.pos);
        return d <= 12 && !map.obscured(p.pos, q.pos)
            && (!map.grass(cell_of(q.pos)) || q.reveal > tick || d <= 2);
    }
    void set_seen_enemy(int at, int seat, std::optional<Vec> pos) {
        if (at < 0 || at > tick || at < tick - observation_delay)
            throw std::invalid_argument("visibility sample is outside the history window");
        auto& frame = history[at % history.size()];
        if (frame.tick != at) frame = VisibilityFrame{at, {}};
        frame.enemy.at(seat) = pos;
    }
    void capture_visibility() {
        for (int seat = 0; seat < 2; ++seat)
            set_seen_enemy(tick, seat, enemy_visible(seat) ? std::optional<Vec>(people[1 - seat].pos) : std::nullopt);
    }
    std::optional<Vec> delayed_enemy(int seat) const {
        const int at = tick - observation_delay;
        if (at < 0) return {};
        const auto& frame = history[at % history.size()];
        return frame.tick == at ? frame.enemy.at(seat) : std::nullopt;
    }
    const std::vector<Event>& step(const Actions& actions);
    int advance(const Actions& actions, int steps) {
        int taken = 0;
        while (taken < steps && !finished()) {
            step(actions);
            ++taken;
        }
        return taken;
    }
};

inline void GameState::refill(HeroState& p) {
    if (++p.ammo == 3) {
        p.progress = 0;
        p.full_since = tick;
    }
}
inline void GameState::reload(HeroState& p, int steps) {
    if (p.ammo >= 3) return;
    p.progress += steps;
    const int interval = p.config().reload;
    if (p.progress >= interval) {
        p.progress -= interval;
        refill(p);
    }
}
inline std::optional<Vec> GameState::jump_target(const HeroState& p, Vec aim, double reach) const {
    const Vec start = p.pos, end = toward(start, aim, reach);
    const double size = distance(start, end);
    Vec previous = end;
    for (int step = 0; step <= int(std::ceil(size * 128)); ++step) {
        auto point = toward(start, end, std::max(0.0, size - step / 128.0));
        if (map.standable(point)) {
            if (!(point == end)) {
                for (int i = 0; i < 20; ++i) {
                    const auto mid = (point + previous) * 0.5;
                    if (map.standable(mid)) point = mid;
                    else previous = mid;
                }
            }
            if (distance(point, start) > 1e-6) return point;
            return {};
        }
        previous = point;
    }
    return {};
}
inline void GameState::start_motion(HeroState& p, Vec end, int duration, MotionKind kind, int cast_id) {
    p.motion = MotionState{p.pos, end, tick, tick + duration, cast_id, kind, 1, false, {}};
}

inline void GameState::cast(HeroState& p, const Action& action) {
    const auto kind = action.act;
    if (kind == Ability::none || tick < p.unlock || p.motion) return;
    const auto [h, g, s] = p.loadout;
    const auto& hero = p.config();
    const Vec d = unit(action.aim - p.pos);
    const bool directed_gadget = (h == 0 && g == 2) || (h == 1 && g == 1)
        || (h == 3 && g == 2) || (h == 4 && g == 1);
    if (d == Vec{} && (((kind == Ability::attack || kind == Ability::super) && h != 2
        && !(h == 4 && kind == Ability::super)) || (kind == Ability::gadget && directed_gadget))) return;
    PendingCast e;
    e.source = p.id;
    e.cast = tick * 8 + p.id;
    e.kind = kind;
    e.direction = d;
    e.aim = action.aim;
    e.power = 1 + 0.04 * p.cubes;
    if (h == 2 && (kind == Ability::attack || kind == Ability::super))
        e.aim = toward(p.pos, e.aim, kind == Ability::attack ? hero.reach : 7.5);

    if (kind == Ability::attack) {
        if (!p.ammo) return;
        e.buff = p.primed > tick;
        e.long_strike = h == 3 && s == 1 && p.ammo == 3 && tick - p.full_since >= 24;
        p.primed = 0;
        --p.ammo;
        p.unlock = tick + hero.lock;
        if (h == 2 && s == 2 && !p.ammo) p.haste = tick + 20;
        if (h == 4 && s == 2 && p.passive_ready <= tick) {
            const auto seen = delayed_enemy(p.id);
            if (seen && distance(*seen, p.pos) <= 4) {
                p.haste = tick + 16;
                p.passive_ready = tick + 60;
            }
        }
        e.due = tick + hero.wind;
        pending.push_back(e);
    } else if (kind == Ability::super) {
        if (!p.super_charged()) return;
        if (h == 4) {
            const auto landing = jump_target(p, action.aim, 4);
            if (!landing) return;
            e.aim = *landing;
        }
        constexpr int locks[] = {19, 13, 14, 11, 16}, winds[] = {3, 2, 3, 2, 3};
        p.energy = 0;
        p.unlock = tick + locks[h];
        e.due = tick + winds[h];
        pending.push_back(e);
    } else {
        if (tick < p.gadget_ready) return;
        int lock = 3;
        if ((h == 0 || h == 3) && g == 1) {
            if (p.ammo == 3) return;
            if (h == 0) refill(p);
            else reload(p, 16);
        } else if (directed_gadget && h != 4) {
            const double dist = h == 0 ? 1.55 : h == 1 ? 1.65 : 1.35;
            start_motion(p, p.pos + d * dist, h == 3 ? 3 : 4, MotionKind::dash, e.cast);
            lock = h == 1 ? 6 : 5;
        } else if (h == 2 && g == 2) {
            const auto end = jump_target(p, action.aim, 2);
            if (!end) return;
            start_motion(p, *end, 7, MotionKind::hop, e.cast);
            lock = 8;
        } else if (h == 4 && g == 1) {
            e.kind = Ability::push;
            e.due = tick + 2;
            pending.push_back(e);
            lock = 7;
        } else {
            p.primed = tick + 60;
        }
        p.unlock = tick + lock;
        p.gadget_ready = tick + hero.gadget_cd[g - 1];
    }
    p.action = kind;
    p.combat = tick;
    p.reveal = tick + 16;
    events.push_back({EventType::cast, p.id, -1, e.cast, kind});
}

inline void GameState::bullet(const PendingCast& e, Vec direction, double speed, double reach,
                              double damage, double radius, bool pierce, bool breaks, double push) {
    ProjectileState b;
    static_cast<Effect&>(b) = {new_id(), e.source, e.cast, e.kind, people[e.source].pos, direction,
                               radius, damage, e.power, push, breaks};
    b.speed = speed;
    b.remaining = reach;
    b.pierce = pierce;
    events.push_back({EventType::shot, e.source, -1, e.cast, e.kind, b.id});
    projectiles.push_back(std::move(b));
}
inline void GameState::blast(const PendingCast& e, Vec pos, int delay, double radius, double damage,
                             bool breaks, double push) {
    ExplosionState b;
    static_cast<Effect&>(b) = {new_id(), e.source, e.cast, e.kind, pos, e.direction,
                               radius, damage, e.power, push, breaks};
    b.due = tick + delay;
    events.push_back({EventType::throw_, e.source, -1, e.cast, e.kind, b.id});
    explosions.push_back(b);
}
inline void GameState::emit(const PendingCast& e) {
    auto& p = people[e.source];
    if (!p.active()) return;
    const auto h = p.loadout.hero, s = p.loadout.star;
    const Vec d = e.direction;
    const bool normal = e.kind == Ability::attack;
    if (e.kind == Ability::push) {
        bullet(e, d, 13, 3.2, 220, 0.10, false, false, 1.1);
    } else if (h == 0) {
        const int count = normal ? 5 : 8;
        const int speed = normal && (s != 1 || e.index < 2) ? 14 : 16;
        bullet(e, d, speed, normal ? 8 : 9, normal ? 300 : 310, 0.10, !normal, !normal);
        if (e.index + 1 < count) {
            auto next = e;
            next.due = tick + 2;
            ++next.index;
            pending.push_back(next);
        }
    } else if (h == 1) {
        const bool narrow = normal && e.buff;
        const double a = angle(d);
        constexpr double radians = 3.14159265358979323846 / 180.0;
        for (int spread : {-18, -9, 0, 9, 18}) {
            const double theta = a + spread * (narrow ? 0.5 : 1) * radians;
            bullet(e, {std::cos(theta), std::sin(theta)}, normal ? 12 : 14,
                   normal ? (narrow ? 6.6 : 5.8) : 5,
                   normal ? (narrow ? 285 : 330) : 400, 0.10, false, !normal, normal ? 0 : 1.5);
        }
    } else if (h == 2) {
        if (normal) {
            const Vec side = length(d) ? Vec{-d.y, d.x} : Vec{1, 0};
            for (int sign : {-1, 1})
                blast(e, e.aim + side * (0.45 * sign), e.buff ? 8 : 12,
                      s == 1 ? 1.15 : 1, (e.buff ? 610 : 700) * (s == 1 ? 0.92 : 1));
        } else {
            blast(e, e.aim, 17, 1.8, 1750, true, 1.2);
        }
    } else if (h == 3 && normal) {
        const double dist = e.long_strike ? 3.05 : 2.45;
        start_motion(p, p.pos + d * dist, e.long_strike ? 5 : 4, MotionKind::strike, e.cast);
        p.motion->power = e.power;
    } else if (h == 3) {
        bullet(e, d, 12, 7, 1100, 0.50, true);
    } else if (normal) {
        bullet(e, d, e.buff ? 21 : 17, 10, 600);
    } else {
        const auto end = jump_target(p, e.aim, 4);
        if (end) {
            start_motion(p, *end, 11, MotionKind::flight, e.cast);
            blast(e, p.pos, 11, 1.4, 950);
        }
    }
    p.reveal = tick + 16;
}

inline void GameState::walk(HeroState& p, const Action& action) {
    const Vec old = p.pos;
    if (auto& m = p.motion) {
        const Vec delta = (m->end - m->start) * (1.0 / (m->until - m->begin));
        p.pos = p.airborne() ? old + delta : map.move(old, delta);
        if (!p.airborne() && distance(p.pos, old + delta) > epsilon) m->stopped = true;
    } else if (!(action.move == Vec{})) {
        double speed = p.config().speed;
        if (p.slow > tick) speed *= 0.85;
        if (p.haste > tick) speed *= 1.15;
        if (p.loadout.hero == 0 && p.loadout.star == 2 && p.action == Ability::attack && p.unlock > tick)
            speed *= 1.10;
        p.pos = map.move(old, action.move * (speed / (20 * std::max(1.0, length(action.move)))), true);
    }
    p.vel = (p.pos - old) * 20;
}

inline bool GameState::shoot(ProjectileState& b, const Starts& starts, std::vector<Hit>& hits,
                             std::vector<Cell>& breaks) {
    if (b.speed <= 0 || b.remaining <= 0) return false;
    const double dist = projectile_step_distance(b), fraction = dist / (b.speed * step_seconds);
    const Vec delta = b.direction * dist, end = b.pos + delta;
    std::vector<Cell> cells;
    const auto wall = map.wall_hit(b.pos, end, b.radius, b.breaks ? &cells : nullptr);
    using Contact = std::pair<double, std::int64_t>;
    std::vector<Contact> contacts;
    for (const auto& p : people) {
        const int i = p.id;
        if (!p.active() || i == b.source || p.flying()
            || std::find(b.touched.begin(), b.touched.end(), i) != b.touched.end()) continue;
        const Vec relative = delta - (p.pos - starts[i]) * fraction;
        const auto t = segment_circle(b.pos, relative, starts[i], body_radius + b.radius);
        if (t) contacts.push_back({*t, i});
    }
    for (const auto& crate : crates) {
        const auto t = segment_circle(b.pos, delta, crate.pos, 0.40 + b.radius);
        if (t) contacts.push_back({*t, -std::int64_t(crate.id) - 1});
    }
    std::sort(contacts.begin(), contacts.end());
    for (auto first = contacts.begin(); first != contacts.end();) {
        const auto t = first->first;
        if (wall && *wall <= t + epsilon) break;
        auto last = first;
        int crate_count = 0;
        while (last != contacts.end() && std::abs(last->first - t) <= epsilon) {
            if (last->second < 0) ++crate_count;
            ++last;
        }
        const auto loadout = people[b.source].loadout;
        double damage = b.damage;
        if (loadout.hero == 4 && b.kind == Ability::attack) {
            const double travel = b.traveled + t * dist;
            damage += 90 * travel;
            if (loadout.star == 1 && travel >= 7 && !crate_count) damage += 120;
        }
        if (crate_count) damage /= crate_count;
        else if (!b.pierce) damage /= last - first;
        for (; first != last; ++first) {
            if (crate_count && first->second >= 0) continue;
            hits.push_back({b, first->second, damage, b.direction});
            b.touched.push_back(first->second);
        }
        if (crate_count || !b.pierce) return false;
    }
    if (wall) {
        breaks.insert(breaks.end(), cells.begin(), cells.end());
        return false;
    }
    b.pos = end;
    b.remaining -= dist;
    b.traveled += dist;
    return b.remaining > epsilon;
}

inline void GameState::effects(const Starts& starts, std::vector<Hit>& hits, std::vector<Cell>& breaks) {
    auto kept = projectiles.begin();
    for (auto it = projectiles.begin(); it != projectiles.end(); ++it) {
        if (!shoot(*it, starts, hits, breaks)) continue;
        if (kept != it) *kept = std::move(*it);
        ++kept;
    }
    projectiles.erase(kept, projectiles.end());
    for (const auto& b : explosions) {
        if (b.due != tick) continue;
        for (const auto& p : people) {
            if (!p.active() || p.id == b.source || p.flying()) continue;
            const Vec delta = p.pos - b.pos;
            const double d = length(delta);
            if (d <= b.radius) hits.push_back({b, p.id, b.damage, d ? unit(delta) : b.direction});
        }
        for (const auto& crate : crates)
            if (b.covers(crate.pos))
                hits.push_back({b, -std::int64_t(crate.id) - 1, b.damage, {}});
        if (b.breaks) {
            const auto lo = cell_of(b.pos - Vec{b.radius, b.radius});
            const auto hi = cell_of(b.pos + Vec{b.radius, b.radius});
            for (int x = std::max(0, lo.x); x <= std::min(map.width() - 1, hi.x); ++x)
                for (int y = std::max(0, lo.y); y <= std::min(map.height() - 1, hi.y); ++y)
                    if (map.tile({x, y}) == '+' && distance(cell_center({x, y}), b.pos) <= b.radius)
                        breaks.push_back({x, y});
        }
    }
    explosions.erase(std::remove_if(explosions.begin(), explosions.end(),
        [&](const ExplosionState& b) { return b.due <= tick; }), explosions.end());
    for (auto& p : people) {
        auto& m = p.motion;
        if (!p.active() || !m || m->kind != MotionKind::strike) continue;
        const int i = p.id;
        const Vec delta = p.pos - starts[i];
        const auto strike = [&](std::int64_t id, Vec pos, Vec vel, double radius) {
            if (std::find(m->touched.begin(), m->touched.end(), id) != m->touched.end()
                || !segment_circle(starts[i], delta - vel, pos, body_radius + radius)) return;
            Effect e;
            e.source = i;
            e.cast = m->cast;
            e.power = m->power;
            hits.push_back({e, id, 1050, {}});
            m->touched.push_back(id);
        };
        const auto& q = people[1 - i];
        if (q.active() && !q.flying()) strike(q.id, starts[q.id], q.pos - starts[q.id], body_radius);
        for (const auto& crate : crates) strike(-std::int64_t(crate.id) - 1, crate.pos, {}, 0.40);
    }
}

inline void GameState::resolve(const std::vector<Hit>& hits, std::vector<Cell>& breaks) {
    std::array<double, 2> totals{}, heals{};
    std::array<Vec, 2> pushes{};
    std::array<bool, 2> pushed_now{};
    for (const auto& hit : hits) {
        const auto& b = hit.effect;
        if (hit.target < 0) {
            const auto id = std::uint32_t(-hit.target - 1);
            auto crate = std::find_if(crates.begin(), crates.end(), [&](const CrateState& c) { return c.id == id; });
            crate->hp -= hit.damage;
            events.push_back({EventType::crate_hit, b.source, hit.target, b.cast, Ability::none, {}, hit.damage});
            continue;
        }
        const int i = int(hit.target);
        auto& p = people[i];
        const auto& src = people[b.source];
        totals[i] += hit.damage * b.power * (p.shield > tick ? 0.75 : 1);
        const auto key = std::make_pair(b.cast, i);
        if (b.push && pushed.emplace(key, tick).second) {
            pushes[i] = pushes[i] + hit.direction * b.push;
            pushed_now[i] = true;
        }
        if (src.loadout.hero == 1 && src.loadout.star == 1 && b.kind == Ability::attack && ++pellet_counts[key] == 3)
            p.slow = tick + 15;
    }
    for (const auto& hit : hits) {
        if (hit.target < 0) continue;
        const auto& b = hit.effect;
        const int i = int(hit.target);
        auto& src = people[b.source];
        const double damage = hit.damage * b.power * (people[i].shield > tick ? 0.75 : 1);
        const double valid = totals[i] ? damage * std::min(1.0, people[i].hp / totals[i]) : 0;
        events.push_back({EventType::hit, b.source, i, b.cast, b.kind, b.id, valid});
        if (b.kind == Ability::attack) {
            src.energy = std::min(src.config().threshold, src.energy + valid);
            if (src.loadout.hero == 3 && src.loadout.star == 2 && src.passive_ready <= tick) {
                heals[b.source] += 180;
                src.passive_ready = tick + 50;
            }
        } else if (b.kind == Ability::super && src.loadout.hero == 3) {
            double& value = drain[b.cast];
            value += valid * 0.35;
            heals[b.source] += std::min(value, 770.0) - std::min(value - valid * 0.35, 770.0);
        }
    }

    std::vector<Vec> newly;
    for (auto& p : people) {
        if (!p.active()) continue;
        const int i = p.id;
        const double maximum = p.max_hp();
        double damage = totals[i];
        if (damage) p.reveal = tick + 16;
        if (outside_ring(p.pos)) {
            const double storm = maximum * 0.02;
            damage += storm;
            events.push_back({EventType::storm, i, -1, 0, Ability::none, {}, storm});
        }
        if (damage) p.combat = tick;
        const int quiet = tick - p.combat;
        if (quiet >= 60 && (quiet - 60) % 10 == 0) heals[i] += p.config().hp * 0.05;
        p.hp = std::max(0.0, std::min(maximum, p.hp + heals[i]) - damage);
        if (p.hp <= epsilon) {
            p.death = tick;
            p.hp = 0;
            p.motion.reset();
            for (int j = 0; j < p.cubes / 2; ++j) newly.push_back(p.pos);
            events.push_back({EventType::death, i});
        } else if (totals[i] && p.loadout.hero == 1 && p.loadout.star == 2
                   && p.passive_ready <= tick && p.hp <= maximum * 0.35) {
            p.shield = tick + 21;
            p.passive_ready = tick + 240;
        }
    }
    for (auto& p : people) {
        if (pushed_now[p.id] && p.active() && !p.airborne()) {
            const auto end = toward(p.pos, p.pos + pushes[p.id], 1.5);
            p.pos = map.move(p.pos, end - p.pos);
            p.motion.reset();
        }
        if (p.motion && (p.motion->stopped || p.motion->until <= tick + 1)) p.motion.reset();
    }
    std::sort(breaks.begin(), breaks.end());
    for (Cell cell : breaks) map.destroy(cell);
    crates.erase(std::remove_if(crates.begin(), crates.end(), [&](const CrateState& crate) {
        if (crate.hp > 0) return false;
        newly.push_back(crate.pos);
        return true;
    }), crates.end());
    cubes.erase(std::remove_if(cubes.begin(), cubes.end(), [&](const CubeState& cube) {
        std::array<double, 2> distances{1e100, 1e100};
        for (const auto& p : people)
            if (p.active() && p.cubes < 3 && !p.airborne()) distances[p.id] = distance(p.pos, cube.pos);
        const int best = distances[0] <= distances[1] ? 0 : 1;
        if (distances[best] > 0.55 || distances[1 - best] - distances[best] <= epsilon) return false;
        auto& p = people[best];
        ++p.cubes;
        p.hp += p.config().hp * 0.04;
        events.push_back({EventType::pickup, best, -1, 0, Ability::none, cube.id});
        return true;
    }), cubes.end());
    for (Vec pos : newly) cubes.push_back({new_id(), pos});
}

inline const std::vector<Event>& GameState::step(const Actions& actions) {
    if (finished()) throw std::logic_error("game already finished");
    for (const auto& p : people)
        if (p.active() && !valid_action(actions[p.id])) throw std::invalid_argument("invalid action");
    events.clear();
    if (!tick) drain.clear();
    const Starts starts{people[0].pos, people[1].pos};
    for (auto& p : people) {
        if (!p.active()) continue;
        reload(p, 1);
        cast(p, actions[p.id]);
    }
    std::vector<PendingCast> due;
    pending.erase(std::remove_if(pending.begin(), pending.end(), [&](const PendingCast& e) {
        if (e.due > tick) return false;
        due.push_back(e);
        return true;
    }), pending.end());
    for (const auto& e : due) emit(e);
    for (auto& p : people) if (p.active()) walk(p, actions[p.id]);
    std::vector<Hit> hits;
    std::vector<Cell> breaks;
    effects(starts, hits, breaks);
    resolve(hits, breaks);
    ++tick;
    capture_visibility();
    return events;
}
}
