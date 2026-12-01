#include "solo.hpp"
#include <chrono>
#include <iomanip>
#ifdef _WIN32
#include <psapi.h>
#else
#include <sys/resource.h>
#endif

using namespace solo;
using Clock = std::chrono::steady_clock;

volatile double result_sink = 0;

struct Scene {
    const char* name;
    GameState state;
    GameState::Actions actions;
};

Scene make_scene(int index) {
    std::vector<std::string> rows(15, "#...............#");
    rows.front() = rows.back() = "#################";
    rows[7][6] = '+';
    rows[8][6] = '#';
    constexpr const char* names[]{"idle", "wall-slide", "burst", "explosions", "strike"};
    LoadoutConfig kit{index == 3 ? 2 : index == 4 ? 3 : 0, 1, 1};
    Vec p = index == 1 ? Vec{5.64, 7.5} : Vec{3.5, 7.5};
    GameState g(MapState(rows), {kit, kit}, {p, Vec{9.0, 7.5}});
    GameState::Actions actions{};
    if (index == 1) actions[0].move = {1, 1};
    if (index == 2) {
        for (int i = 0; i < 8; ++i) {
            ProjectileState b;
            b.id = g.new_id();
            b.source = i % 2;
            b.pos = {b.source ? 12.5 : 4.0, 5.5 + 0.15 * i};
            b.direction = {b.source ? -1.0 : 1.0, 0};
            b.speed = 16;
            b.remaining = 8;
            b.radius = 0.10;
            b.damage = 310;
            b.breaks = b.pierce = true;
            g.projectiles.push_back(b);
        }
    } else if (index == 3) {
        for (int i = 0; i < 4; ++i) {
            ExplosionState b;
            b.id = g.new_id();
            b.source = i % 2;
            b.cast = i;
            b.kind = Ability::super;
            b.pos = {6.5 + i, 7.5};
            b.due = g.tick;
            b.radius = 1.8;
            b.damage = 725;
            b.breaks = true;
            b.push = 1.2;
            g.explosions.push_back(b);
        }
    } else if (index == 4) {
        g.people[0].pos = {7.5, 7.5};
        g.people[1].pos = {8.75, 7.5};
        g.people[0].motion = MotionState{{7.5, 7.5}, {9.95, 7.5}, 0, 4, 0, MotionKind::strike, 1, false, {}};
    }
    return {names[index], std::move(g), actions};
}

struct Measurement { double wall_ns, cpu_ns; std::size_t count; };

template <class Run>
Measurement continuous(Run run) {
    const auto start = Clock::now();
    const auto begin_cpu = cpu_time_ns();
    std::size_t count = 0;
    do {
        run();
        count += 256;
    } while (Clock::now() - start < std::chrono::milliseconds(350));
    const auto cpu = cpu_time_ns();
    return {std::chrono::duration<double, std::nano>(Clock::now() - start).count(),
            cpu < 0 || begin_cpu < 0 ? -1.0 : double(cpu - begin_cpu), count};
}

Measurement step_only(const Scene& scene) {
    // Prepare clones outside each window, then report the mean measured wall time of step().
    constexpr std::size_t batch = 16384;
    std::vector<GameState> states;
    states.reserve(batch);
    Measurement result{};
    do {
        states.assign(batch, scene.state);
        const auto start = Clock::now();
        for (auto& g : states) g.step(scene.actions);
        result.wall_ns += std::chrono::duration<double, std::nano>(Clock::now() - start).count();
        result.count += states.size();
        result_sink = states.back().people[1].hp;
    } while (result.wall_ns < 500e6);
    return result;
}

std::size_t wall_sample(const Scene& scene) {
    const auto deadline = Clock::now() + std::chrono::milliseconds(10);
    std::size_t count = 0;
    while (Clock::now() < deadline) {
        auto g = scene.state.clone();
        g.step(scene.actions);
        result_sink = g.people[1].hp;
        ++count;
    }
    return count;
}

std::uint64_t peak_rss() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS m{};
    if (K32GetProcessMemoryInfo(GetCurrentProcess(), &m, sizeof(m))) return m.PeakWorkingSetSize;
#else
    rusage ru{};
    if (getrusage(RUSAGE_SELF, &ru) == 0) {
#ifdef __APPLE__
        return ru.ru_maxrss;
#else
        return std::uint64_t(ru.ru_maxrss) * 1024;
#endif
    }
#endif
    return 0;
}

int main() {
    std::cout << std::fixed << std::setprecision(2);
    std::cout << "scene,copy_cpu_ns,step_wall_ns,copy_step_cpu_ns,copy_steps_per_10ms_cpu,median_copy_steps_10ms_wall\n";
    for (int i = 0; i < 5; ++i) {
        const Scene scene = make_scene(i);
        const auto copy = continuous([&] {
            for (int j = 0; j < 256; ++j) {
                const auto g = scene.state.clone();
                result_sink = g.people[1].hp + g.projectiles.size() + g.explosions.size();
            }
        });
        const auto step = step_only(scene);
        const auto combined = continuous([&] {
            for (int j = 0; j < 256; ++j) {
                auto g = scene.state.clone();
                g.step(scene.actions);
                result_sink = g.people[1].hp;
            }
        });
        std::array<std::size_t, 5> wall;
        for (auto& w : wall) w = wall_sample(scene);
        std::sort(wall.begin(), wall.end());
        if (copy.cpu_ns <= 0 || combined.cpu_ns <= 0) return 1;
        std::cout << scene.name << ',' << copy.cpu_ns / copy.count << ',' << step.wall_ns / step.count << ','
                  << combined.cpu_ns / combined.count << ',' << 1e7 * combined.count / combined.cpu_ns
                  << ',' << wall[wall.size() / 2] << '\n';
    }
    std::cout << "sizeof_state_bytes," << sizeof(GameState) << "\npeak_rss_bytes," << peak_rss() << '\n';
}
