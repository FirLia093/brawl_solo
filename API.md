# C++17 Solo SDK

把 `#include "solo.hpp"` 放在选手源文件顶部。从解压目录执行以下命令。

```powershell
python build.py player.cpp
python match.py play player.cpp template --out sample
python match.py replay sample/local-00000.json.gz --verify-only
& (python build.py examples/simulate_branch.cpp --path)
```

`player.cpp` 是可提交的最小模板。`examples/simulate_branch.cpp` 是离线示例，在同一起点分别模拟等待与一次攻击，并打印两条分支的剩余生命。

## 开局能知道什么

Solo 的 INIT 同时给出双方实际出生点列表与自己的出生点。对手的出生位置可以由另一点确定。TURN 0、1、2、3 各自给出本步己方状态，`seen.tick` 为 null；TURN 4 才交付步 0 的外部观察。此后的敌人坐标仍取决于历史时刻的可见范围、墙和草丛。已知出生位置不能据以确定对手之后的移动。

## 输入和动作

| 接口 | 含义 |
|---|---|
| `solo::run(bot)` | 接管 INIT、READY、TURN 与 ACTION 协议。调用 `void init(const GameInfo&)` 和 `Action decide(const Observation&)`。日志写 stderr。 |
| `GameInfo` | 本席 `seat`、游戏和版本、模式、地图 `map`、本席出生点 `spawn`、公开出生点集合 `spawns`、公开英雄列表 `hero_ids`、本席 `loadout`、初始箱子和步长。 |
| `Observation` | `tick`、`alive`、`ring`、实时自身 `me`，以及历史的 `seen_tick`、`enemies`、`shots`、`warnings`、`boxes`、`cubes`、`broken`。 |
| `Action{move, aim, act}` | `move` 是方向向量，超过单位长度时按规则归一化。`aim` 是世界坐标。`act` 可选 `none`、`attack`、`super`、`gadget`。默认静止，坐标分量须有限且绝对值不超过 10⁶。 |
| `HeroConfig`、`LoadoutConfig` | `heroes[id]` 提供公开基础面板。`loadout` 保存英雄、妙具和星徽编号。英雄编号 0–4，对应 `HeroId`。妙具与星徽各为 1–2。`name` 来自规则表，正式展示名称以赛题为准。 |

坐标以格为单位，索引为 `rows[y][x]`。速度单位是格/秒，角度用弧度，1 步为 0.05 秒。技能及状态计时器为绝对步号。可用 `valid_action(a)` 判断输入格式。冷却、空弹槽或无效方向导致起手失败时，本步移动照常执行。低层 `arena::run`、`Reader` 和原有字符串版 `action` 接口继续可用。

## 构造和推进

```cpp
// info 与 obs 来自 init 和 decide。这里用两条指定动作示范推进。
auto base = solo::make_hypothesis(info, obs);
auto& enemy = base.people[1 - info.seat];
if (!enemy.present && info.spawns.size() == 2) {
    enemy.present = true;
    enemy.pos = info.spawns[0] == info.spawn ? info.spawns[1] : info.spawns[0];
    // 将未观测对手放在对侧出生点，是此分支显式采用的假设。
}
solo::GameState::Actions actions{};
actions[info.seat].move = {1, 0};
actions[1 - info.seat].move = {0, 1};
auto a = base.clone();
a.step(actions);
auto b = base.clone();
b.advance({}, 4);
// a.people、b.people 和 events 可交给自己的评价函数。
```

- `make_hypothesis(info, obs)` 从实时 `me` 起算。敌人可见时使用原样的历史位置、速度与公开状态，缺席时 `present == false`。缺席者暂不移动、起手、受击或产生新视野。可显式填写其状态并设为 `present = true`。构造函数也接受任意合法的两席配装、位置和地图，便于离线实验。
- `seen_tick` 在前四个 TURN 为 `nullopt`，之后等于 `tick - 4`。敌人、弹体、预警、箱子与资源来自该历史步的合法视野，拆墙来自历史步的全图公开列表。可见敌人的最近合法位置会填入本席的历史样本。可用 `set_seen_enemy(tick, seat, pos)` 为五步窗口补充假设的历史视野。
- 对手弹药、能量、冷却等采用默认假设。自身与对手未公开的脱战和显形计时，从假设起点起算。协议提供自身的公开锁定步、历史弹体及预警。要重建已经起手的攻击、正在进行的位移或在场攻击物，可在分支填入 `pending`、`motion`、`projectiles` 或 `explosions`，自行假设方向、伤害、已飞距离、伤害倍率和击退等缺失值。可用 `mine` 区分历史弹道或爆区的来源席，`landing()` 识别只表示着地点的提示。
- `GameState::step({a0, a1})` 以绝对席位顺序同时输入动作，先装填与受理起手，再发射、移动、检测碰撞，同步结算伤害、治疗、死亡、击退、拆墙及资源，最后记录该假设步的视野。事件保存在 `events` 中，下一步会覆盖。活动席收到非法动作时抛出 `std::invalid_argument`，调用者如需复现裁判回退，可先替换为默认 `Action{}`。终局后 `step` 抛出 `std::logic_error`。`advance(actions, n)` 重复输入，到终局即停，返回推进步数。
- `clone()` 复制动态状态，分支共享只读地图行，独立保存拆墙、英雄、技能、弹体、事件与历史。可直接编辑假设数据。保持 `people[i].id == i`，`source` 指向 0 或 1，坐标有限，位移 `until > begin`，活动弹体速度和剩余射程为正。假设对象 ID 与起手编号应保持唯一，观察的 `track` 仅在本席观察中稳定。
- 终局用 `finished()` 检查，再读 `scores()`，结果按绝对席位给出 100／50／0。未知对手缺席本身不会触发胜负。

## 地形、计时和危险区查询

| 接口 | 含义 |
|---|---|
| `Vec`、`dot`、`length`、`distance`、`angle`、`unit`、`toward` | 二维向量、距离、方向角和截断向量。 |
| `cell_of`、`cell_center`、`MapState::tile/wall/grass` | 世界坐标与地图格转换，查询当前分支地形，地图边界外的 `tile` 返回空字符。 |
| `wall_hit(a,b,r)`、`obscured(a,b)`、`legal_move(a,b)`、`move(p,delta,slide)` | 墙体首次碰撞比例、视线遮挡、半径 0.35 的直线通行测试与实际移动。传入额外的 `vector<Cell>*` 可枚举同时接触的墙格。 |
| `segment_circle(origin,delta,center,r)`、`circles_overlap` | 线段与圆的首次相交比例和圆形重叠。线段终点是 `origin + delta`。 |
| `shortest_path(map, from, goal)` | 含首尾格的网格最短路径。正交权重 10，斜向权重 14，禁止斜跨墙角。不可达时返回空向量。路径只处理地形格。 |
| `HeroState::reload_steps/attack_ready/lock_steps/gadget_steps/super_charged` | 装填、起手窗口和技能资源查询。`attack_ready` 计入本步会发生的装填，实际起手还要检查方向。 |
| `ProjectileState`、`projectile_step_distance`、`projectile_endpoint` | 一步弹道距离和无碰撞终点。碰撞、伤害、穿透和拆墙由 `GameState::step` 结算。 |
| `GameState::outside_ring`、`ExplosionState::covers`、`ObservedWarning::covers` | 查询圈外和爆区覆盖。爆区几何查询需结合 `due` 使用。着地点提示不表示爆区。 |

## CPU 预算

`cpu_time_ns()` 读当前线程累计 CPU 时间。`cpu_time_ns(true)` 读整个进程。`CpuTimer timer(true)` 可用 `timer.elapsed_ms()` 读取自构造以来的进程 CPU 毫秒数。计时不可用时返回 `-1`。Windows 的计量单位为 100 ns，记账可能成批更新，短间隔可能读到零。Windows 上也可用 `cpu_cycles()` 或 `cpu_cycles(true)` 获取更细粒度的工作量计数，返回 `optional<uint64_t>`，单位是周期。按实测限制每批分支数量，配合单调墙钟保守退出，并为协议处理预留时间。裁判按相邻回复间全进程累计周期计费，包括回复后的后台计算；单次函数内读数只覆盖该函数。[Microsoft CPU 时间](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes) · [Microsoft 线程周期计数](https://learn.microsoft.com/en-us/windows/win32/api/realtimeapiset/nf-realtimeapiset-querythreadcycletime)

正式裁判按进程记账，每步 10 ms，另有墙钟上限和 Windows 记账量化宽限。只在 `decide` 内计时会略去本步的解析与写出，线程计时还会略去其他线程的工作。`turn_cpu_budget_ms` 是公开预算常量。CPU 读数只用于限制计算量。

examples/delay_compensation.cpp 演示按可见样本时刻外推。examples/pathfinding.cpp 读取格点路径。examples/cpu_budget.cpp 演示带上限的 CPU 检查。解压后用 python build.py examples/pathfinding.cpp --path 获得可执行文件。INIT 中的出生坐标已经过裁判合法性检查，可直接用于 SDK 假设状态。
