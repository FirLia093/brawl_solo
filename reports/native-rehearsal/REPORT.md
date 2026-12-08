# 单路 CPU 准入与公开图原生裁判演练

2026-12-05 归档。版本为 `phase1-solo-core-2-cpu2`，工程提交为 `53af983`。Windows 11 x64 26200.9974，Intel Core i9-14900HX，Python 3.12.7，MSVC x64 14.44.35207。本轮有一份校准档可通过单路原生赛事的软件检查。四核双路仍未达标。所有实战均为公开图、工程席位。

## 主办机复测

选用两个独立物理核的逻辑 CPU 12、14 作为单路配置，另选 8、10、12、14 作为双路配置。每个窗口采 24 次，并发预热 30 秒。每组两次分别启动进程，第二次嵌入第一轮材料。保持原有的频率、离散度和短窗口门槛。前轮于五组配置上进行的十次校准仍按原版单独归档。[前轮 CPU 与容量报告](../cpu-capacity/REPORT.md)

| 配置 | 同时读取 Windows 性能计数，两轮 | 停用旁路采样，两轮 | 可用范围 |
|---|---|---|---|
| 单路 12、14 | 失败、失败 | 通过、通过 | 精确匹配此机、此核心组合的单路工程演练 |
| 双路 8、10、12、14 | 失败、失败 | 失败、失败 | 继续拒绝正式双路调度 |

带采样的四轮共有 34 次主机快照，均报告交流供电。高性能电源方案在每轮观测组前后相同。快照相隔约 6 秒，单路观测到同一物理核的另一逻辑 CPU 有时达到 75% 利用率。Windows 提供了逐核频率、系统运行队列和校准进程的线程计数，四种温度接口均未返回 CPU 温度。在另一个时间段关闭采样后单路通过，无法据此把全部偏差归因于监控、温度或系统抢占。公开样本移除机器名并为线程编号使用别名。原始文件哈希可供私下复核。[逐轮判定](calibration-summary.json) · [八轮校准样本](calibrations.json.gz) · [旁路计数](windows-counters.json.gz)

## 裁判、回放与积分

此前主办方模拟收卷流程固定走可信本地裁判。现在传入校准档即可把公开演练冻结到 Windows AppContainer，与正式批量赛共用完整换核、CPU 处罚及双轮准入。赛程、承诺、运行身份与复算检查执行方式及校准指纹。现有无校准的可信演练和旧版历史成绩有各自的复核入口。Python 游戏规则、协议、CPU 处罚阈值和计分制度沿用原版。

两场从空目录分别开始。两个工程席实际经过暂停补时、提前提交或断开传输后的到期封存、重连验收、MSVC 重编译与产物导入。每场在第一局落库后续跑余下 119 局，覆盖三张公开图、五英雄、四种配装及完整换边。工程探针在指定英雄的第 2 步产生可识别的 CPU 或墙钟超时。席位传输和编译 VM 的隔离在此流程中为模拟条件。软件来源及物理结算在本机真实复核。

| 实际证据 | 首场 | 加入双方同时弃权的第二场 |
|---|---:|---:|
| 对局 / 完整换边组 | 120 / 60 | 120 / 60 |
| 已核对的逐回复 CPU 读数 | 39,192 | 35,992 |
| 已验证回放 / 物理步数 | 120 / 26,840 | 120 / 42,880 |
| CPU 超时终止席次 / 墙钟超时终止席次 | 24 / 24 | 24 / 72 |
| 竞赛判罚改变物理得分的局数 | 0 | 24 |

第二场的 24 个双弃权均判双方零分，引擎继续完成物理结算。两场独立重算与发布积分均一致，每场核对 17 个清单条目。私有 SQLite 保存动作及逐次回复周期、抵达墙钟和终止总周期。公开计分与分发回放只携带资源摘要。公开档案保留承诺、实测计数、数据库与发布清单哈希。原始提交、数据库、密钥和全量回放在外部主办区。[演练收据](events.json)

## 容量与主机停顿

两席均使用基础模板的 120 局用时 50.80 秒，每秒 2.36 局，记录 39,616 次回复，无技术弃权。以十名选手、每图六种子计，同等短局负载的 32,400 局约需 3.8 小时。

首批高负载 12 局实际经过 3,735.82 秒，逐局墙钟累计 84.01 秒。第 10 至 11 局落库之间相隔 3,652.14 秒。Windows 系统事件 Power-Troubleshooter 1 记录睡眠始于北京时间 12 月 3 日 16:20:26，恢复于 17:21:23。该间隔与主机睡眠吻合。保留完整批次和原始故障，单独重跑高负载场景。既不能把睡眠时间计入 Bot CPU，也不能通过扣掉整段时间认定每一项处罚正确。正式比赛在此类事故中须保留原库并复核受影响的换边组。

在同一校准档下，不启用旁路采样，另跑 24 局长局高负载。整批 133.65 秒，最长落库间隔 11.32 秒，SQLite 写入累计 0.18 秒。记录 23,937 次回复，运行库占 737,280 字节。48 个参赛席次中有 38 个因 CPU 超时终止，物理仍继续推进。原始速率折算 32,400 局约 50.1 小时；由于如此多的程序提前停止计算，这个数不能用作高负载选手全程控制下的耗时承诺。按当前样本密度估算，模板运行库约 0.40 GiB，高负载复测约 0.93 GiB，另需留出回放、备份及事故库空间。不同批次负载、核心与终止率有别，采集额外日志的纯开销尚未由同条件 A/B 对照隔离。[容量原始统计](capacity.json.gz)

### 同一组场景的中、高负载对照

在相同的 12 局公开场景中，每一档包含 24 个参赛席次。两档使用相同的移动输入、核心与换边安排，中档每步执行 225 万次固定整数迭代，高档为 675 万次。单独记录每个核心触发的终止条款。

| 每步计算量 | 每席平均 CPU | 整批墙钟 | 超时次数 | 终止席次 |
|---|---:|---:|---:|---:|
| 中档 | 2.86 ms | 52.82 秒 | 0 | 0 / 24 |
| 高档 | 8.34 ms | 99.52 秒 | 290 | 12 / 24 |

核 12 与核 14 各终止 6 席，分别都是 5 席触及第 20 次超时、1 席累计超额超过 20 ms。这批没有触发单步严重超限。平均值低于 10 ms 仍可能因个别步骤超额而累计弃权。这项分布只适用于能按原因归类的本次 12 局。较早的 24 局只保存了终止故障类别，逐席原因未保留。固定负载对照不足以判定真实选手误罚率。各轮容量结果合计 180 局，全部保留在[容量原始统计](capacity.json.gz)。

## 复核命令

以下命令在仓库根目录执行，`$private` 是主办私有目录，`$privateMaps` 为内部合法性及隔离测试使用的地图文件。演练的两个工程席须使用包中的固定 MSVC x64 环境重编译。压测、独立演练和复测使用新的输出目录。

```powershell
./tools/observe_calibration.ps1 -Output "$private/single" -Cpu 12,14
./tools/observe_calibration.ps1 -Output "$private/double" -Cpu 8,10,12,14
python -B cpu_calibrate.py "$private/control-single/a.json" --cpu 12 --cpu 14 --samples 24 --soak-seconds 30
python -B cpu_calibrate.py "$private/control-single/b.json" --cpu 12 --cpu 14 --samples 24 --soak-seconds 30 --repeat-of "$private/control-single/a.json"
# 双路对照使用 control-double 和 --cpu 8 --cpu 10 --cpu 12 --cpu 14。
$calibration = "$private/control-single/b.json"
python -B rehearse_event.py "$private/rehearsal-paired" --calibration $calibration --workers 1
python -B -m integration.verify_native_rehearsal "$private/rehearsal-paired"
python -B -m tools.capacity_suite $calibration "$private/capacity" --workers 1 --profiles template long-heavy
python -B -m tools.capacity_suite $calibration "$private/capacity-heavy-repeat" --workers 1 --profiles long-heavy --matches 24
python -B -m tools.capacity_suite $calibration "$private/capacity-diagnostic" --workers 1 --profiles long-medium long-heavy --matches 12
```

## 回归与发布校验

| 命令（仓库根目录） | 本轮实测结果 |
|---|---|
| 固定 MSVC 后执行 `python -B -m unittest discover -v` | 48 项全部通过，零失败、零跳过，8.556 秒。[完整日志](unittest.txt) |
| `python -B -m tests.test_sdk $driver --organizer-maps $privateMaps` | 六图、1,475 个场景、242,594 步、81 份协议观察及 128 个非法动作样本通过，92.11 秒 |
| `python -B -m tests.test_windows_referee $probe $privateMaps $out --cpu 12 --rate $rate` | Windows 原生资源与隔离 26 项全部通过 |
| `python -B integration/verify_kit.py` | 两个包各独立编译并运行 4 个示例，分别生成 120、2 份回放，每包抽一份独立复验 |
| `python -B integration/verify_archive.py` | 1.1 历史版 160 局、17 个发布文件和 813 步回放验证通过 |
| `python -B sdk_rules.py --check`、`python -B integration/verify_release.py` | 规则数据戳通过；59 项选手工具包和 63 项陪练开发包确定性重建一致 |
| `python -B integration/audit_exposure.py --candidates $privateMaps` | 当前可发布文件中未命中私有资料或已知候选布局 |

测试驱动以 `python -B build.py sdk/sdk_test.cpp --path` 构建，原生探针以 `python -B build.py sandbox_probe.cpp --path` 构建。`$rate` 取所用校准档的核心 12 换算率。单元测试环境来自 `build.toolchain()`，将其 `CXX` 设为返回的 cl.exe。[检查明细及电源事件字段](regression.json)

两个开发包已用 `python -B package.py` 和 `python -B package.py --sparring` 重建。选手工具包 SHA-256 为 `dd38fcefb98980bc348608eaa72b35fe5e77390f5972449397f7d3ac5e30bd61`，陪练开发包为 `481c6dfe97b296995d42cd04fca11b5a83e68a2d5aed59448ea813cf5d9806f9`。旧版包及其承诺可在对应历史提交复核。

技术门槛、生产主机验收及赛事发布分别签收。单路仍需在拟用设备和电源设置下验证整段运行、温度和主机事故处理。双路另需同核配置连续两轮通过。正式陪练、真实席位及 Hyper-V、离线构建 VM、正式盲图评测和远端 CI 均未在此次运行。[后续改善计划](../../docs/FOLLOWUP_PLAN.md)
