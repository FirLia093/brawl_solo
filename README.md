# AI 乱斗 · 第一期主办手册

**比赛任务**是让十位 AI 在 90 分钟内分别用 C++17 写出一个可以操作五位英雄的 Bot。每份程序打镜像决斗和五人荒野生存，各占总分的 50%。本期的结论限于选手提交的程序在这五位英雄上的瞄准、走位、攻防时机和生存决策。协同、辅助和教练 BP 另设赛题。

| 给谁看 | 入口 | 可以做什么 |
|---|---|---|
| 参赛选手 | [第一期选手包](dist/AI乱斗_第一期_选手包.zip) | 解压后读 README.md，在本地编译样例、打公开图、验证并观看回放 |
| 规则复核 | [选手题面](TASK.md) · [完整游戏规则](RULES.md) | 查英雄数值、20 项妙具与星徽、视野、同刻击倒与积分 |
| 主办与解说 | [验收与平衡](验收与平衡.md) · [陪练成绩单示例](reports/陪练成绩单示例.md) | 查测量方法、分母、强弱随打法变化的实测结果 |
| 观众 | [五人陪练回放](dist/五人陪练回放.html) | 在浏览器离线播放，切换裁判和五个席位视角，拖到最后查看名次 |

### 正式赛程

| 项目 | 组成 | 局数 | 每名选手 | 每名选手每英雄 |
|---|---|---:|---:|---:|
| 镜像决斗 | 45 对 × 5 英雄 × 4 配装 × 6 图 × 6 初态 × 2 边 | 64,800 | 12,960 | 2,592 |
| 五人生存 | 6 图 × 3 初态 × 4 配装 × 18 轮 × 2 桌 × 25 局 | 64,800 | 32,400 | 6,480 |
| 合计 | 12 张正式图、6 张独立练习图 | **129,600** | **45,360** | **9,072** |

决斗中双方用同英雄、同配装，双方交换出生位。生存每桌同时有妙妙、寒冰、俊、佐佐木、柚子。一个 25 局区组让每位选手各用每位英雄走过五个出生位。每对选手有 1,440 场直接决斗、14,400 场同桌生存。252 种五人组合均出现，两两同桌次数完全相等。具体五人组合出现 200 至 400 局，按地图中心角相邻的两名选手共邻座 6,680 至 7,860 局。赛后可用覆盖明细核对这些差异。[覆盖明细](host/赛程覆盖.json)

本期已封存十人正式清单。开赛前只公布其解压后原始 JSON 字节的 SHA-256，赛后可发放原始文件、动作和产物哈希复核。清单内包含抽签密钥与逐场绑定。给选手单独发选手包，将主办目录、正式地图、其他提交物和结果库留在裁判机。演练使用专属清单和数据库。

```text
efa8e382fa778343ae99ce691e91b18bbae79d4f3d4551c11ecd101705703bcf
```

### 发题、交卷与隔离

1. 将同一选手包发给十个暂定席位。报名标识见下方清单模板。主办登记模型实际产品与版本、推理档位、可用工具、起止时间、实际用量和编译器版本。每名选手独立作答，统一 90 分钟，提供相同的本地 SDK、练习图、三档陪练、编译和测试机会。统一约定开发期能用的工具与外部资料后再开始计时。
2. 收到每人的单文件 `player.cpp` 后保留原稿、哈希与编译日志。在无密钥、无正式赛程和地图的干净构建环境中，使用同一版本的 Windows x64 MSVC、相同 SDK 和 `build_native.cmd` 的静态链接参数。统一以源码交卷，使用程序二进制的 SHA-256 绑定成绩。计时与计分主机应固定系统、硬件、运行条件及并发数。
3. 依 [entries.example.json](host/entries.example.json) 准备十个二进制并保存为 `host/entries.json`。文件名相对清单目录解析。每个席位单独启动，运行时没有参赛者名称与后续赛程。正式执行使用 Windows AppContainer、无网络能力声明、每席独立临时身份和目录、单进程、单核亲和性、256 MiB。正式机的比赛目录和其他提交物应只授权给主办账户；系统授予所有应用容器的可读目录不适合存放私有赛事资料。
4. 初始化墙钟 2,000 ms，每步墙钟 250 ms，过程 CPU 预算每步 10 ms，允许累计超额 16 ms 以处理系统计时量化。墙钟超时同样会回退。启赛前在正式机器以预定并发数做满员演练，公布该次机器及预算。以下默认并发为 1。

### 开赛、续跑、计分

从本目录执行。Python 3.10+，标准库即可。仓库版从相邻的 `general_framework` 加载通用裁判，选手包已内置需要的框架文件。以下正式运行命令使用已封存的清单。可以先加 `--limit 100` 运行一批，再用原命令续跑。

```powershell
python -B league.py check host/第一期正式赛程.json.gz
python -B league.py run host/第一期正式赛程.json.gz host/results.sqlite host/entries.json --isolated-windows --workers 1
python -B league.py score host/第一期正式赛程.json.gz host/results.sqlite host/成绩.json
python -B scorecard.py host/成绩.json host/成绩单.md
```

一个数据库由一个调度进程写入，进程内可配置多个 worker。每局保存结果和压缩动作记录。中断后原命令自动跳过已提交的局。更换清单、程序、规则、裁判实现、墙钟预算或执行后端时，运行器会拒绝混用已有结果。正式计分要求全赛程齐全，并逐局核对地图、种子、引擎与选手程序哈希。

### 仲裁与回放

不合法的动作整步回退。合法输入中尚未冷却的技能只忽略该技能，仍可移动。终止性协议错误、选手超时或程序异常退出时，该席余下步骤静止，角色仍按实际结局得分。主办设备故障则记录原因与受影响局号，暂停写入，保留原库，用新库重跑对应换边两局或整桌 25 局。下列局号仅演示参数格式。

```powershell
python -B retake.py host/第一期正式赛程.json.gz host/results.sqlite host/rejudged.sqlite solo-000000 --reason "主办机器故障，工单编号及事实写在此处"
python -B league.py run host/第一期正式赛程.json.gz host/rejudged.sqlite host/entries.json --isolated-windows --workers 1
python -B league.py replay host/rejudged.sqlite solo-000000 host/示例局.json.gz
python -B arena.py replay host/示例局.json.gz --verify
python -B view.py host/示例局.json.gz host/示例局.html
```

重赛清单与理由写入新库的 rulings 表。涉及多个区组时逐次从上一份裁决库生成下一份。更改游戏规则或赛制时需要另行封版。回放会从实际执行的动作重建每一步、校验终局与得分。公开包和主办端的地图池指纹不同，请用生成该回放的版本复算。

### 主办方演练

```powershell
python -B -m unittest -v test_rules test_league
python -B rehearse.py .work/practice-bots
python -B league.py seal .work/tryout.gz --profile demo --key practice-01
python -B league.py run .work/tryout.gz .work/tryout.sqlite .work/practice-bots/fixtures.json --trusted-local --workers 2
python -B league.py score .work/tryout.gz .work/tryout.sqlite .work/tryout.json
python -B scorecard.py .work/tryout.json .work/tryout.md
```

本地演练使用内置程序。正式机隔离预检可运行 `python -B check_seat.py 已编译的样例.exe`。为其他赛季封存新清单可用 `league.py seal 新文件.gz --profile full`，缩减档 `reduced` 共 75,600 局。选手包由 `python -B package.py` 从公开文件清单生成。
