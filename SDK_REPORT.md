# Solo C++17 SDK 兼容与验收报告

此页保留专项交付时的版本、测量条件和结果。当前集成版及发布哈希见[主工程验收报告](TEST_REPORT.md)。

## 裁判和推演

采用方案 B。Python 裁判的 `engine.Game` 负责 20 Hz 同步结算、历史合法视野与快照。`Combat` 处理起手、段数与英雄效果，`geometry.py` 处理连续碰撞，`rules.py` 定义基础面板，协议与回放由 `ai_arena` 执行。新增 C++ 头文件提供同样的 Solo 推进顺序。Python 裁判程序、规则文件、六图布局和回放格式沿用现有版本。

| 方案 | 收益 | 本次处理 |
|---|---|---|
| A · C++ 成为唯一规则源 | 裁判与 SDK 共用推进代码，减少逐条维护规则的成本。 | 须验证 Python 适配、合法视野、浮点边界、历史回放和正式进程计时。生产裁判切换留待单独验证。 |
| B · Python 裁判与 C++ 推演 | Bot 进程内可高频推进，生产裁判沿用现有数据和路径。 | 基础面板从 Python 生成，通过规则文件哈希和逐步差分发现漂移。规则变更时需同步审查 C++ 技能与物理常量。 |

参考仓库第十一期的 `dart.hpp` 展示了类型化的开局信息、历史观察与动作、从观察构造可复制状态、网格最短路和线程 CPU 查询。其整数物理与 Solo 的浮点连续碰撞各有自己的规则。选手入口借鉴了第十一期模板的回调形式，沿用本项目 INIT/TURN 协议。[第十一期 dart.hpp](https://raw.githubusercontent.com/chen-006/meow-ai-arena/main/boomerang/workspace/dart.hpp) · [第十一期选手模板](https://raw.githubusercontent.com/chen-006/meow-ai-arena/main/boomerang/workspace/template.cpp)

## 差分与公平性

Windows x64 MSVC 编译，固定随机种子 `240625`。六张现有地图，每图测试 20 配装 × 2 出生侧 × 6 偏移，共 1,440 条组合轨迹。每个地图、配装和出生侧组合的偏移 0 走到规则终局。另有聚焦轨迹覆盖五英雄技能、冷却边界、射距临界、墙体、收圈、回血、同步击倒、道具和超时。

每步比较席位状态、动作接受或回退、弹体、爆区、待发技能、地面状态、延迟可见位置、事件顺序及胜负。整数、标志、技能、目标、事件种类和时序完全一致，浮点用绝对误差 `1e-8` 与相对误差 `1e-12` 中较大者。容差只用于结果比对，事件增减、接触造成的状态分歧、拆墙时序与终局差异均会失败。

六图共通过 1,475 个场景与 247,789 个逻辑步，包含 81 份合法观察、128 次非法动作回退、410 格拆墙、257 个有胜者的终局和 72 个平局。原有规则、联赛和英雄目录共 16 项测试通过。六份已有的主办方回放均用原裁判复核成功。独立选手包共 39 个条目，解压后成功编译模板、完成公开图对局并校验新回放。

专门用合法 INIT/TURN 测试遮挡、草丛、攻击显形和到期、拆墙及四步延迟。另一组测试用不同的隐藏位置与隐藏弹体生成相同的合法观察，并验证 C++ 也从观察得出相同的状态。SDK 仅从本席协议和显式假设构造推演，没有访问裁判状态或对手身份的通道。未公开的地图文件不在选手包清单中。

### 复现

在仓库的 `brawl_solo` 目录执行。主办方地图参数可省略，此时只跑三张公开 Solo 地图。

```powershell
New-Item -ItemType Directory -Force .work | Out-Null
python -B sdk_rules.py --check
.\build_native.cmd sdk\sdk_test.cpp .work\sdk-test.exe
python -B test_sdk.py .work/sdk-test.exe --organizer-maps ../solo-organizer-private/maps/solo_hidden.json
python -B -m unittest test_rules test_league test_hero_catalog
python -B package.py
```

更新 Python 规则后先检查对应的 C++ 规则，执行 `python -B sdk_rules.py` 重新生成面板和规则哈希，再运行六图差分。分发脚本会检查规则哈希。现有五人生存仅用于历史兼容，C++ 推演和本报告面向镜像 Solo。

## 性能实测

测于 Windows 11 26200、Intel Core i9-14900HX、MSVC 14.44 x64、`/O2 /MT`、Python 3.12.7。C++ 微基准为单线程，使用测试自带的 17 × 15 格场景。复制和“复制＋推进”的 CPU 均值由至少 350 ms 的循环计数测得。纯推进使用每批 16,384 个预先复制的独立状态，累计至少 500 ms 墙钟。最后一列是五次独立 10 ms 墙钟实测的中位数。

| C++ 场景 | 复制 CPU ns | 纯推进墙钟 ns | 复制并推进 CPU ns | 按 CPU 均值折合 10 ms 次数 | 10 ms 墙钟实测次数 |
|---|---:|---:|---:|---:|---:|
| 静止与视野 | 95.07 | 187.30 | 291.91 | 34,257 | 33,038 |
| 抵墙滑移 | 106.44 | 260.67 | 365.96 | 27,326 | 27,161 |
| 八发在途弹体 | 153.78 | 545.71 | 634.88 | 15,751 | 15,515 |
| 四个到期爆区与拆墙 | 137.69 | 591.84 | 793.11 | 12,609 | 12,661 |
| 刺客突进命中 | 104.54 | 174.31 | 346.19 | 28,886 | 29,895 |

每次对应一次复制加一步推进。上述吞吐只测推演，实际 Bot 还要花时间解析、生成候选、评价和回复。MSVC 构建下 `sizeof(GameState)` 为 992 字节，另有动态容器和共享地图的内存。微基准进程持有 16,384 个分支时，整体峰值工作集为 43,548,672 字节，约 41.5 MiB。

Python 用 4,096 个独立副本为一批，取五批墙钟中位数。静止状态的 `deepcopy` 与一步 `Game.step` 各为 129.75 μs 和 23.93 μs。连射产生三发在途弹体后的状态各为 489.64 μs 和 66.33 μs。Python 步进包含所有席位的可序列化历史快照，C++ 只更新推演所需的历史可见位置。两组测量使用各自的固定场景。

批量测试每张现有地图打两个出生侧，双方均使用最小 C++ 模板。计时覆盖创建和清理 Windows AppContainer、正式赛席 broker、协议交换、合法观察和 Python 裁判推进。该基准使用固定对阵，未写入赛事 SQLite 或回放。

| 裁判并发 | 局数 | 逻辑步 | 批次墙钟秒 | 局/秒 | 单局墙钟中位数 | 赛席故障 |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 12 | 12,052 | 6.042 | 1.986 | 0.497 s | 0 |
| 4 | 12 | 12,052 | 3.282 | 3.656 | 1.034 s | 0 |

```powershell
.\build_native.cmd sdk\sdk_bench.cpp .work\sdk-bench.exe
.\.work\sdk-bench.exe
.\build_native.cmd sdk\player.cpp .work\sdk-player.exe
python -B bench_sdk.py .work/sdk-player.exe --organizer-maps ../solo-organizer-private/maps/solo_hidden.json --isolated-windows --calibration host/calibration.json --workers 1
python -B bench_sdk.py .work/sdk-player.exe --organizer-maps ../solo-organizer-private/maps/solo_hidden.json --isolated-windows --calibration host/calibration.json --workers 4
```

## 已知问题

- 合法观察无法唯一恢复当前对局。历史位置迟四步，自身未公开的前摇与位移数据、历史弹体的伤害与已飞距离等需要由 Bot 补充。模拟结果取决于所选假设。
- 跨平台数学库的浮点边界需要在换编译器时复测。本次验证覆盖 Windows x64 MSVC。仲裁与历史回放继续使用 Python。
- Windows 的进程 CPU 时间存在量化，单个 10 ms 窗口的实测吞吐会波动。周期计数可用于细粒度分批，实际进程预算以裁判记账为准。
- 现有 `league.py` 和旧版完整赛程属双模式存档。此次批量基准使用 Solo 六图、正式隔离赛席和裁判入口，第一期 Solo 正式赛程封版仍在 SDK 范围之外。
