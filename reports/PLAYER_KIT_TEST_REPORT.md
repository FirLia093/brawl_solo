# 第一期 Solo 选手开发工具包验收

此页保留专项交付时的版本、测量条件和结果。当前集成版及发布哈希见[主工程验收报告](../TEST_REPORT.md)。

2026-11-30，Windows 11 x64 10.0.26200.9974，Intel Core i9-14900HX，Python 3.12.7，MSVC x64 工具集 14.44.35207、编译器 19.44.35221.0，Microsoft Edge 158.0.4370.45。测试从最终 ZIP 新解压到独立目录，使用包内裁判、SDK、模板和公开地图，以及系统已安装的 Python、编译器和浏览器。模拟主办方收卷使用第二份干净解压目录。

[最终 ZIP](../dist/AI乱斗_第一期_Solo_选手开发工具包.zip) 共 53 项、105,725 字节，两次打包逐字节一致。唯一的地图文件是 `maps/solo_public.json`，含三张公开 Solo 图。清单核验确认无隐藏地图、正式赛程、其他选手程序或正式陪练源码。

```text
ZIP SHA-256  8e8eff537b434784a6d8d70f3e7d5ff1286588f7e25764659fe501129b22801f
```

## 完整开发流程

| 步骤 | 实测结果 |
|---|---|
| 阅读规则 | 包含开赛题面、Solo 规则、五英雄和 20 配装对照、C++17 API 与正式资源说明 |
| 编译模板 | 首次生成 EXE，重编同源码命中缓存。更改模板移动后，源码和产物哈希均改变，再编命中缓存。`--path` 返回可用绝对路径，离线推演示例编译并运行 |
| 编译错误 | 语法错误显示 MSVC 原始诊断，返回 2 |
| 查询时间 | 默认显示待开赛。暂停样例显示已用 15 分钟、剩余 80 分钟、补时 5 分钟，读取前后计时文件一致 |
| 全配装检查 | FAST 三图 120 局，涵盖每图 20 配装和两侧。42,216 步，双方零故障，120 个回放全部复算。FORMAL 一图 40 局，44,000 步，双方零故障，40 个回放全部复算 |
| 批量对战 | 模板对现有 `mid`，2 并发，40 局、4,292 步，双方零故障 |
| 版本比较 | 用原模板和停步变体跑三图 120 局。60 对逐一断言地图、种子、初态、英雄和配装完全一致且 A 出生侧相反。82,400 步，双方零故障，每局写回放 |
| CPU 与内存 | `profile` 输出双方初始化、单步和总 CPU、峰值提交内存。正式全配装模板 A 平均总 CPU 为 62.30 ms/局，实测最大单步 0.362 ms，最高提交内存 564 KiB |
| 回放 | Edge 实测时间轴、上一步、下一步、播放、暂停和视角切换。两席前四步没有外部观察，第 4 步显示外部步号 0。裁判视角显示起手及伤害，席位视角未显示裁判事件日志 |
| 正式记录校验 | 正式回放按独立结果 JSON、发布文件哈希及完整模拟复算验证。错误哈希被拒绝，篡改第 0 步状态也被拒绝 |
| 替换陪练 | 将测试模板 EXE 临时放入 `bots/weak.exe`，`weak` 自动运行原生替换件。移除后继续使用仓库已有的 Python 工程陪练 |
| 模拟交卷 | 快照只移交 `player.cpp`，第二份解压目录执行 `build.py player.cpp --fresh --json`，源码哈希与交卷前一致，重新生成原生 EXE |

版本比较的停步变体 A 对原模板 B 为 0 胜、0 平、120 负，平均积分 0 对 100。该对照专用于验证新旧版本切换和换边统计。

## 故障分级

| 验收输入 | 实际记录 |
|---|---|
| 初始化前退出，退出码 7 | `crash`，INIT 失败，终局和回放仍生成 |
| READY 后每步提供非法动作 | 693 次 `illegal_action`，逐步回退，完成对局 |
| FAST 提交约 224.24 MiB 内存 | 资源警告，零协议或运行故障 |
| FORMAL 首步实际计量约 40.05 ms CPU | `cpu_timeout`，第 0 步技术弃权，积分 0 对 100 |
| FORMAL 首步等待 400 ms | `wall_timeout`，第 0 步技术弃权，积分 0 对 100 |
| Windows 受限宿主拒绝创建 AppContainer | `CreateAppContainerProfile 0x80070057`，报告标为尚未覆盖 |

正式测试在正常 Windows 用户权限下执行，共用主办裁判的 AppContainer、Job、周期计量和弃权代码。新生成的本机校准在多次实测中未通过阈值，例如最后一次复测在逻辑 CPU 14 的空载 10 ms 窗口测得 7.09 ms 的 P95 误差。上述正式对局使用同一主机、系统、Python 和 CPU 拓扑上此前通过的 12/14 双核校准。该文件的 10 ms P95 误差为 0.24–0.32 ms。新设备须各自校准，达不到正式模式要求时可由主办方在合规 Windows 机上运行同一入口。非 Windows 快速兼容路径未实测，按设计不提供 CPU 和内存计量。

## 复现入口

在解压包目录执行。`calibration.json` 应当是当前设备预检通过的校准文件。

```powershell
python clock.py
python build.py player.cpp --json
python match.py check player.cpp --map all --workers 4 --out check-all
python match.py duel player.cpp mid --hero all --games 40 --workers 2 --out duel
python match.py compare v2.cpp v1.cpp --map all --workers 3 --out comparison
python match.py check player.cpp --mode formal --calibration calibration.json --out formal-check
python match.py replay check-all/local-00000.json.gz
python build.py player.cpp --fresh --json
```

通用裁判 7 项回归测试和 Solo 18 项回归测试全部通过，共 25 项。通用测试增加了 READY 前退出仍能保存对局及回放的用例。

专项运行目录已由主办存档。本次独立重测见[干净包结果](integration/clean-kit.json)。

工具入口参考第十一期的缓存编译、换边批量对战、只读计时和开赛说明，Solo 的规则、协议和资源执行由本项目裁判负责。[参考选手包](https://github.com/chen-006/meow-ai-arena/blob/main/boomerang/workspace/README.md) · [编译](https://raw.githubusercontent.com/chen-006/meow-ai-arena/main/boomerang/workspace/build.py) · [对战](https://raw.githubusercontent.com/chen-006/meow-ai-arena/main/boomerang/workspace/match.py) · [计时](https://raw.githubusercontent.com/chen-006/meow-ai-arena/main/boomerang/workspace/clock.py) · [开赛题面](https://raw.githubusercontent.com/chen-006/meow-ai-arena/main/boomerang/prompt.md)
