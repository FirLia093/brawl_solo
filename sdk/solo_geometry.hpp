#pragma once
#include <algorithm>
#include <cmath>
#include <functional>
#include <memory>
#include <optional>
#include <queue>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace solo {
inline constexpr double epsilon = 1e-9;
inline constexpr double body_radius = 0.35;
inline constexpr double step_seconds = 0.05;
inline constexpr int observation_delay = 4;

struct Vec { double x = 0, y = 0; };
inline Vec operator+(Vec a, Vec b) { return {a.x + b.x, a.y + b.y}; }
inline Vec operator-(Vec a, Vec b) { return {a.x - b.x, a.y - b.y}; }
inline Vec operator*(Vec v, double n) { return {v.x * n, v.y * n}; }
inline bool operator==(Vec a, Vec b) { return a.x == b.x && a.y == b.y; }
inline double dot(Vec a, Vec b) { return a.x * b.x + a.y * b.y; }
inline double length(Vec v) { return std::hypot(v.x, v.y); }
inline double distance(Vec a, Vec b) { return length(a - b); }
inline double angle(Vec v) { return std::atan2(v.y, v.x); }
inline Vec unit(Vec v) {
    const auto n = length(v);
    return n ? v * (1 / n) : Vec{};
}
inline Vec toward(Vec a, Vec b, double reach) {
    return a + unit(b - a) * std::min(reach, distance(a, b));
}

struct Cell { int x = 0, y = 0; };
inline bool operator==(Cell a, Cell b) { return a.x == b.x && a.y == b.y; }
inline bool operator<(Cell a, Cell b) { return a.x == b.x ? a.y < b.y : a.x < b.x; }
inline Cell cell_of(Vec p) { return {int(std::floor(p.x)), int(std::floor(p.y))}; }
inline Vec cell_center(Cell c) { return {c.x + 0.5, c.y + 0.5}; }
inline bool circles_overlap(Vec a, double ar, Vec b, double br) { return distance(a, b) <= ar + br; }

// Return the first fraction in [0,1] along the supplied segment delta.
inline std::optional<double> segment_circle(Vec origin, Vec delta, Vec center, double radius) {
    const Vec v = origin - center;
    const double c = dot(v, v) - radius * radius;
    if (c <= epsilon) return 0;
    const double a = dot(delta, delta), b = dot(v, delta);
    const double disc = b * b - a * c;
    if (a < epsilon || b >= 0 || disc < 0) return {};
    const double t = (-b - std::sqrt(disc)) / a;
    if (t < 0 || t > 1) return {};
    return t;
}

namespace detail {
inline bool slab_axis(double x, double v, double lo, double hi, double& enter, double& leave) {
    if (std::abs(v) < epsilon) return lo <= x && x <= hi;
    const double a = (lo - x) / v, b = (hi - x) / v;
    enter = std::max(enter, std::min(a, b));
    leave = std::min(leave, std::max(a, b));
    return enter <= leave;
}
inline std::optional<double> slab(Vec origin, Vec delta, Vec lo, Vec hi) {
    double enter = 0, leave = 1;
    if (slab_axis(origin.x, delta.x, lo.x, hi.x, enter, leave)
        && slab_axis(origin.y, delta.y, lo.y, hi.y, enter, leave)) return enter;
    return {};
}
}

class MapState {
    std::shared_ptr<const std::vector<std::string>> layout;
    std::vector<Cell> removed;
public:
    MapState() = default;
    explicit MapState(std::vector<std::string> rows) {
        if (rows.empty() || rows.front().empty()) throw std::invalid_argument("empty map");
        for (const auto& row : rows)
            if (row.size() != rows.front().size() || row.find_first_not_of(".#+~") != std::string::npos)
                throw std::invalid_argument("invalid map row");
        layout = std::make_shared<const std::vector<std::string>>(std::move(rows));
    }
    int width() const { return layout ? int(layout->front().size()) : 0; }
    int height() const { return layout ? int(layout->size()) : 0; }
    Vec center() const { return {width() / 2.0, height() / 2.0}; }
    const std::vector<std::string>& rows() const {
        if (!layout) throw std::logic_error("uninitialized map");
        return *layout;
    }
    bool inside(Cell c) const { return 0 <= c.x && c.x < width() && 0 <= c.y && c.y < height(); }
    const std::vector<Cell>& broken() const { return removed; }
    char tile(Cell c) const {
        if (!inside(c)) return '\0';
        char v = (*layout)[c.y][c.x];
        if (v == '+' && std::find(removed.begin(), removed.end(), c) != removed.end()) return '.';
        return v;
    }
    bool wall(Cell c) const { const char v = tile(c); return v == '#' || v == '+'; }
    bool grass(Cell c) const { return tile(c) == '~'; }
    bool destroy(Cell c) {
        if (tile(c) != '+') return false;
        removed.push_back(c);
        return true;
    }

    // Ties retain the referee's x-then-y iteration order.
    std::optional<double> wall_hit(Vec a, Vec b, double r = 0, std::vector<Cell>* cells = nullptr) const {
        if (cells) cells->clear();
        const Vec d = b - a;
        const double low_x = std::max(0.0, std::floor(std::min(a.x, b.x) - r));
        const double low_y = std::max(0.0, std::floor(std::min(a.y, b.y) - r));
        const double high_x = std::min(double(width() - 1), std::floor(std::max(a.x, b.x) + r));
        const double high_y = std::min(double(height() - 1), std::floor(std::max(a.y, b.y) + r));
        if (low_x > high_x || low_y > high_y) return {};
        std::optional<double> best;
        for (int x = int(low_x); x <= int(high_x); ++x) {
            for (int y = int(low_y); y <= int(high_y); ++y) {
                if (!wall({x, y})) continue;
                auto t = detail::slab(a, d, {x - r, y - r}, {x + 1 + r, y + 1 + r});
                if (!t) continue;
                const Vec p = a + d * *t;
                const Vec closest{std::clamp(p.x, double(x), double(x + 1)),
                                  std::clamp(p.y, double(y), double(y + 1))};
                if (r && distance(p, closest) > r + epsilon) {
                    t.reset();
                    auto consider = [&](std::optional<double> next) {
                        if (next && (!t || *next < *t)) t = next;
                    };
                    for (int i : {x, x + 1})
                        for (int j : {y, y + 1})
                            consider(segment_circle(a, d, {double(i), double(j)}, r));
                    consider(detail::slab(a, d, {x - r, double(y)}, {x + 1 + r, double(y + 1)}));
                    consider(detail::slab(a, d, {double(x), y - r}, {double(x + 1), y + 1 + r}));
                    if (!t) continue;
                }
                if (!best || *t < *best - epsilon) {
                    best = t;
                    if (cells) cells->clear();
                }
                if (cells && std::abs(*t - *best) <= epsilon) cells->push_back({x, y});
            }
        }
        return best;
    }
    bool obscured(Vec a, Vec b) const { return wall_hit(a, b).has_value(); }
    bool standable(Vec p) const {
        return body_radius < p.x && p.x < width() - body_radius
            && body_radius < p.y && p.y < height() - body_radius && !wall_hit(p, p, body_radius);
    }
    bool legal_move(Vec a, Vec b) const {
        return standable(a) && standable(b) && !wall_hit(a, b, body_radius);
    }
    Vec move(Vec p, Vec delta, bool slide = false) const {
        const auto segment = [&](Vec from, Vec d) {
            const auto t = wall_hit(from, from + d, body_radius);
            return t ? from + d * std::max(0.0, *t - 1e-7) : from + d;
        };
        const auto t = wall_hit(p, p + delta, body_radius);
        if (!t) return p + delta;
        Vec result = p + delta * std::max(0.0, *t - 1e-7);
        if (!slide || *t >= 1) return result;
        const Vec left = delta * (1 - *t);
        const Vec x = segment(result, {left.x, 0}), y = segment(result, {0, left.y});
        return distance(y, result) > distance(x, result) ? y : x;
    }
};

// Dijkstra on cell centers. Orthogonal moves cost 10, diagonal moves cost 14.
// The search ends when the destination is settled.
inline std::vector<Cell> shortest_path(const MapState& map, Cell from, Cell goal) {
    const auto open = [&](Cell c) { return map.inside(c) && !map.wall(c); };
    if (!open(from) || !open(goal)) return {};
    const int width = map.width(), size = width * map.height();
    const auto index = [&](Cell c) { return c.y * width + c.x; };
    std::vector<int> dist(size, -1), parent(size, -1);
    using Entry = std::pair<int, int>;
    std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> queue;
    const int start = index(from), end = index(goal);
    dist[start] = 0;
    queue.push({0, start});
    while (!queue.empty()) {
        const auto [cost, cur] = queue.top();
        queue.pop();
        if (cost != dist[cur]) continue;
        if (cur == end) {
            std::vector<Cell> path;
            for (int i = end; i != -1; i = parent[i]) path.push_back({i % width, i / width});
            std::reverse(path.begin(), path.end());
            return path;
        }
        const Cell c{cur % width, cur / width};
        for (int dy : {-1, 0, 1}) for (int dx : {-1, 0, 1}) {
            const Cell next{c.x + dx, c.y + dy};
            if ((!dx && !dy) || !open(next)) continue;
            if (dx && dy && (!open({c.x + dx, c.y}) || !open({c.x, c.y + dy}))) continue;
            const int id = index(next), candidate = cost + (dx && dy ? 14 : 10);
            if (dist[id] >= 0 && dist[id] <= candidate) continue;
            dist[id] = candidate;
            parent[id] = cur;
            queue.push({candidate, id});
        }
    }
    return {};
}
}
