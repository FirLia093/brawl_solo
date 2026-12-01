# AI 乱斗 · 第一期 Solo 选手包

先读 [开赛题面](prompt.md)、[规则](RULES.md)、[英雄配装](HEROES.md) 与 [C++17 API](API.md)。从根目录的 `player.cpp` 开始写。下列命令均从解压目录运行。

## 快速上手

准备 Windows x64、Python 3.10+、Windows SDK 和 Visual Studio Build Tools 的 MSVC x64 **14.44.35207**。工具使用 Python 标准库和离线浏览器。普通终端通过 Visual Studio Installer 查找编译器。若安装未注册，把 `BRAWL_VCVARS` 设为对应的 `vcvars64.bat`，或从已载入该版本的 x64 Developer Command Prompt 执行。

```powershell
python clock.py
python build.py --show
python build.py player.cpp
python match.py check player.cpp
python match.py play player.cpp weak --out first-match
python match.py replay first-match/local-00000.json.gz
python match.py duel player.cpp mid --hero all --games 40 --workers 2
```

打开命令打印的 HTML。用时间轴或上一步、下一步定位，切换裁判或席位视角。裁判角度显示起手、发射、伤害和拆墙。席位角度重建实际 TURN，包括即时自身、公开圈线和四步延迟的外部观察。

## 编译与版本

`build.py` 在 Windows 固定使用 MSVC C++17、`/O2 /EHsc /MT /utf-8`。源码、SDK 头文件、工具链与编译环境进入缓存键。修改源码后会按需重新编译，原有缓存可继续使用。缓存校验产物哈希。编译错误显示原始诊断并返回非零退出码。

```powershell
python build.py player.cpp --path
python build.py player.cpp --json
python build.py player.cpp --fresh --json
Copy-Item player.cpp v1.cpp
# 编辑 player.cpp 后运行配对比较
python match.py compare player.cpp v1.cpp --map all --workers 2 --out comparison
```

版本比较以 A 为第一个参数，B 为第二个参数。每对使用同地图、同英雄、同配装、同初态及同裁判种子，第二局交换 A/B 席位。一张图全配装默认 40 局。报告含双方胜平负、双弃权、平均积分、每英雄、每配装和地图分项、CPU、故障、逐局回放及哈希。积分使用 100 / 50 / 0，单方技术弃权给对手 100，双弃权双方 0。

## 对局与检查

- `check` 在一张图跑全 20 配装和两个出生侧，共 40 局，逐局保存并复算回放。加 `--map all` 检查三张公开图。结果区分正常、资源警告、非法动作或协议错误、退出或崩溃、超时及尚未覆盖。引擎可用空动作继续，因此完整局长和 Bot 无故障完成分别记录。
- `play` 单局，默认保存回放。`profile` 单局，在 JSON 中查看双方的详细资源。`duel` 默认换边，加 `--replays` 保存回放。`compare` 默认覆盖全英雄、全配装，成对生成回放。
- 地图为 `solo_m01`、`solo_m02`、`solo_m03`。例如 `python match.py play player.cpp weak --map solo_m02 --hero 2 --gadget 2 --star 1 --initial 3 --side 1`。批量能使用 `all` 的字段见子命令 `--help`。只给 `--hero all` 时，`duel` 默认遍历四种配装。
- `--seed N` 接受非负裁判种子，按 `((初态 × 4 + 配装索引) × 5 + 英雄ID) × 2 + 出生侧` 解码。配装索引 0–3 依次为 G1S1、G1S2、G2S1、G2S2。显式选项覆盖对应字段，镜像规则确定性运行，种子高位不改变局面。批量额外轮次在未指定种子或初态时按六种初态轮转。`--games` 是总局数，须覆盖所选场景，并在换边时为偶数。三张图六初态全配装共 720 局。
- 结果目录有 `report.json` 和所选回放，回放路径相对结果目录。`--workers N` 控制并行局数。返回码 0 表示两席无动作或运行故障，1 表示至少一席或一局故障，2 表示构建、配置或入口失败。

## 快速与正式限制

**FAST** 是可信程序的默认调试模式。使用相同的游戏、协议和墙钟时限，Windows 下用粗粒度进程时间及峰值提交内存作诊断。CPU 与内存诊断用于提示。其他平台可用 GCC C++17 跑快速测试，资源字段显示未测。

**FORMAL** 使用与正式比赛相同的 Windows AppContainer、单进程、单逻辑核、校准周期计量、10 ms 每步 CPU、256 MiB 提交内存和 2,000 / 250 ms 初始化及单步墙钟。正式模式需要本机校准通过，每并行局需两颗合规物理核心。

```powershell
python cpu_calibrate.py calibration.json --samples 24 --soak-seconds 15
python match.py play player.cpp template --mode formal --calibration calibration.json --out formal-match
python match.py profile player.cpp --mode formal --calibration calibration.json
python match.py check player.cpp --mode formal --calibration calibration.json
```

校准不过时可在空闲状态重跑，或重复使用 `--cpu` 指定两颗及以上合规核心。正式模式遇到限制会报错。非 Windows、AppContainer 不可用或无法通过校准的设备可做快速测试。需要正式结果时，由主办方在合规 Windows x64 机上使用同版选手包，从 `build.py --fresh` 到 `match.py check --mode formal` 重跑源码，返回报告和回放。不同机器的 CPU 测量会受硬件及负载影响。详见 [正式资源限制](RESOURCE_LIMITS.md)。

## 陪练与回放核对

`weak`、`mid`、`strong` 默认指向现有工程的三个 Python 测试档。主办方可把原生替换件分别放入 `bots/weak.exe`、`bots/mid.exe`、`bots/strong.exe`。同名 EXE 自动优先。正式模式可选原生 `template`，也可直接指定 C++ 源码或 EXE。快速模式也支持可信 Python 对手。

```powershell
python match.py replay first-match/local-00000.json.gz --verify-only
python match.py replay formal-match/local-00000.json.gz --verify-only --sha256 主办方发布的SHA256 --result 主办方结果.json
```

默认复算每步、地图、终局与积分。可再与主办方独立发布的结果 JSON 或回放文件 SHA-256 核对来源。主办裁判的规则指纹包含完整地图池，其回放须由对应主办环境复算。

## 交卷与主办方计时

提交 UTF-8 单文件 `player.cpp`，可另附 `notes.md`。到主办方截止时刻，由主办方对选手目录取快照。赛后从干净目录用同版 SDK 和固定工具链新编译，并保留源码及产物 SHA-256。可在交卷前用 `python build.py player.cpp --json` 核对源码哈希。

`clock.json` 随包处于待开赛。主办方发布时替换该文件。时间字段使用带时区 ISO 8601。状态为 `waiting`、`running`、`paused` 或 `finished`，`paused_at` 和 `ended_at` 只在对应状态填写。暂停时已用和剩余冻结。恢复时，主办方同时推进 `deadline` 并累加 `paused_seconds`。另行补时累加 `extra_seconds` 并移后 `deadline`。本地只读显示，以主办方记录为准。
