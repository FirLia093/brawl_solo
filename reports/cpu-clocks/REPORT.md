# 第一期 Solo 时钟对照和调度验收

2026-12-12，`phase1-solo-core-2-cpu4-seeds4-r3`，i9-14900HX、Windows 26200.9974、Python 3.12.7、MSVC x64。[测量汇总与原始档指纹](summary.json)

**决定保留全进程逐核账单，TSC 用于独立对照。** 参考频率在本机未记录到切换的短窗中表现更稳，但它也无法从一段墙钟时间直接推断程序实际获得的 CPU 时间。当前主机没有任何一档并发在两轮实测中取得正式资格。比赛继续关闭。没有改变 CPU 处罚、选手协议、英雄规则、赛程或计分。

## 修复

- 原先拟合时，周期计数覆盖了读取墙钟之外的部分操作。现在用 QPC 包围起止两次读取，取两个读取区间中点之差为拟合时长。将 GetProcessTimes 粗计量移到短窗全进程周期读数之外。保留原有拟合方法、窗口、样本数及门槛。
- 用 Windows 线程调度观测记录每个拟合和短窗样本的切换次数、线程周期和高精度内外时长。加载时从周期和原始时间重算。不丢弃切换过的样本，也不按切换次数退还 CPU 预算。
- 原先复测命令可能在第一轮失败、第二轮成功时返回成功。现在带 `--repeat-of` 的退出状态取两轮综合结论。正式冻结的单机和多机入口均要求两轮 `qpc-dispatch-v1` 调度证据。已有旧档可用于公开演练、历史验证，无法代替本期生产校准。
- 新增 `tools/compare_cpu.py` 和只观测自身的 C++17 测试程序 `tests/clock_probe.cpp`。保持同一次执行、同一份全进程周期读数，分别按逐核和统一 TSC 频率换算。可只读重算既有比赛账单，不能签发校准资格。

## 三种证据

参考[第十一期](https://github.com/chen-006/meow-ai-arena/blob/90d26ce8e710f27e0d7b200172630c8a41722c7b/boomerang/workspace/arena.cpp#L245)和[第十二期](https://github.com/chen-006/meow-ai-arena/blob/90d26ce8e710f27e0d7b200172630c8a41722c7b/boomerang-team/engine/arena.cpp#L237)从 CPUID 0x15 读取频率，另在每个所选逻辑核做三次 250 ms 的 QPC/RDTSC 对照。缺失 CPUID 结果时使用实测中位数。参考结果为每毫秒 2,419,200 周期，三种配置的实测均在取整到百周期后与之相同。这只说明本机 TSC 参考值稳定。

成绩使用 [QueryProcessCycleTime](https://learn.microsoft.com/en-us/windows/win32/api/realtimeapiset/nf-realtimeapiset-queryprocesscycletime) 的全线程累计周期。微软对[线程周期](https://learn.microsoft.com/en-us/windows/win32/api/realtimeapiset/nf-realtimeapiset-querythreadcycletime)的说明提示不同处理器实现存在差异。独立采集的 [ContextSwitchCount 和 CycleTime](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-performance_data) 用于检查调度。线程周期与进程周期可能共享底层计数源，切换次数也不能还原精确停跑时长。以下偏差、分歧均不能直接当作裁判误判率。

## 同机测量

每种配置进行两轮校准，每轮对每个核心分别测单独和同步运行两种环境，每档 24 个样本，满载热机 30 秒。全部 6 轮均返回不合格。每项失败都保留在汇总中。

| 同时对局 | 逻辑核 | 首轮失败项 | 复测失败项 | 固定工作量下两算法在 10 ms 分界的分歧 |
|---|---|---:|---:|---:|
| 1 | 12、14 | 2 | 2 | 0 / 640 |
| 2 | 8、10、12、14 | 10 | 6 | 76 / 1,280 |
| 4 | 1、3、5、7、9、11、13、15 | 27 | 27 | 169 / 2,560 |

固定工作量对照使用每档第二轮的逐核拟合值。每核 64 组，每组包含 5 个固定工作量、1 个主动等待和 6 个定时窗口，共 10,752 个独立采集的窗口。固定工作量校验结束状态。单路和四路使用同一份二进制，双路由同一份源代码另行编译，哈希不同。两算法只在相同原始周期上比较。初测使用上一版未合格的四路档得到 108 / 2,560，改用本轮第二份四路档重算同一份周期，结果变为 169 / 2,560。两者不能叠加。汇总中 baseline 与 new 共用同一份原始记录，重读时无新编译物。

下表另取六轮校准的原始窗口，按是否观测到线程切换分组。10 和 20 ms 的统计为偏离标称时长至少 1 ms 的样本数，12 ms 的统计为换算后不超过 10 ms 的样本数。20 ms 仅供诊断。

| 窗口 | 调度观测 | 样本 | 逐核 | 参考 TSC |
|---|---|---:|---:|---:|
| 10 ms | 无切换 | 659 | 20 | 0 |
| 10 ms | 有切换 | 685 | 90 | 106 |
| 12 ms | 无切换 | 576 | 0 | 0 |
| 12 ms | 有切换 | 768 | 52 | 64 |
| 20 ms | 无切换 | 358 | 13 | 0 |
| 20 ms | 有切换 | 986 | 212 | 264 |

例如四路第一轮逻辑核 5 的单独拟合速率为每毫秒约 2,226,707 周期。用这份拟合值计算并发时未观测到切换的 20 个 10 ms 样本，中位数 11.037 ms。按 TSC 重算为 10.159 ms。原有速率和短窗门槛都已拒绝这条记录。另一类现象是主动等待样本的墙钟增长远大于计入的进程时间。既不能把所有偏差归因于计时器，也不能仅凭发生切换确定主机事故。

## 历史账单与回归

按当时保存的原始周期逐步复算初始化、普通超时、严重超限、累计次数和累计超额，另用参考频率重算同一记录。120 局公开原生演练含 33,504 次回复，24 个 CPU 终止席次均为预设故障。24 局长局含 48,256 次回复、6 次 CPU 超时、零 CPU 终止。两种算法在已记录的 288 个席次中没有出现 CPU 判罚差异。没有重跑选手程序或修改历史成绩。已有记录无法推断另一条决策路径上的后续行为。

| 复测入口 | 结果 |
|---|---|
| `python -B cpu_calibrate.py OUT --samples 24 --soak-seconds 30 --cpu CPU ...`，第二轮加 `--repeat-of FIRST` | 单、双、四路各 2 轮。0 轮合格，6 轮不合格 |
| `python -B -m tools.compare_cpu CAL NEW --samples 64`，复算加 `--raw RAW`、只读账单加 `--ledger DB` | 对照结果见上表，输出仅作诊断 |
| `python -B -m unittest discover -v` | 83 通过，0 失败，0 跳过 |
| `python -B -m tests.test_windows_referee EXE MAPS OUT --cpu 12 --rate RATE --resources-only` | 17 项通过，沿用以前合格档，仅验资源功能 |
| `python -B sdk_rules.py --check`、`python -B -m tests.test_sdk EXE --organizer-maps MAPS` | 六图 1,485 场景、242,632 步通过 |
| `python -B integration/verify_archive.py` | 160 局原始归档、813 个回放步及 17 份发布件通过 |
| `python -B package.py`、`python -B package.py --sparring`、`python -B integration/verify_release.py` | 两包可逐字节重建 |
| `python -B integration/verify_kit.py` | 每包 4 个示例，陪练包 360 局、选手包 2 局，全部通过 |

选手开发工具包 SHA-256 为 `c69a572db352726eee1fbb5131cc3ddf3cc7049721558a5e37a877db72b47219`。正式陪练开发包为 `eb0366b8e46c64642907191983c579572efc50e4b86083f760e92249183137ab`。

本轮未重新执行整机网络、跨物理机、Hyper-V、生产收卷和正式选手负载验收。已有隔离与演练记录见[上一版报告](../parallel-r2/REPORT.md)。生产机还需按相同条件连续通过两轮完整校准和持续负载测试。
