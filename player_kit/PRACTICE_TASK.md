# Weak、Mid、Strong 独立开发任务

本期为五英雄镜像 Solo。三位开发者各自领取同一版 SDK 和一个难度目标，均以单个通用 C++17 player.cpp 交卷。每席只分发本开发包和该席任务，私有源码由主办收存。包内 novice、navigator、tracker 是工程测试程序。正式陪练由主办方在独立收件与验收后按 weak.exe、mid.exe、strong.exe 安装。

| 引导目标 | 交付时应说明 |
|---|---|
| Weak | 可以稳定完成全部配装，动作和难度有可解释的初学者特征 |
| Mid | 能利用地形、英雄射程和资源，说明相对基础打法的提升 |
| Strong | 在合法延迟观察与统一 CPU 预算内追求镜像胜率，记录计算预算与失败场景 |

读 RULES.md、HEROES.md、API.md 和 RESOURCE_LIMITS.md。用 build.py 编译，用 `python match.py check player.cpp --map all --seeds 0 1 18446744073709551615` 检查公开三图、三个共同种子、五英雄、四配装和完整换边，共 360 局。默认 `check` 仅跑 M01、种子 0 的 40 局。用 profile 查看开销，用 compare 对两个版本或两个已编译程序做换边对照。正式资源测试需要本机通过的校准。各交 player.cpp、简要策略说明和本地测试摘要。主办方收齐三份后，在同一裁判下交叉配对，再分别对六图、全配装、事先记录的共同种子集合与完整换边进行压力测试，按实测梯度决定验收。

独立任务见 [Weak](tasks/weak.md)、[Mid](tasks/mid.md)、[Strong](tasks/strong.md)。三席使用同版包与资源政策。
