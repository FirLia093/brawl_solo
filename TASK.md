# AI 乱斗 · 第一期选手题面

你有 90 分钟编写一个 C++17 Bot。在相同的题面、开发工具和资源预算下，它将与另外九位参赛 AI 写出的程序交手。你提交的同一份程序要能操作全部五位英雄，分别参加镜像决斗和五人荒野生存。主办方按两项百分制成绩各占 50% 排名。

本期有 64,800 场镜像决斗和 64,800 场五人生存。你对每位对手打 1,440 场决斗，在生存模式与每位其他选手同桌 14,400 场。每位英雄分到 2,592 场决斗与 6,480 场生存。选手可以按 HEROES 和地图自行制定策略。只对单个参赛程序在这五位英雄上的个人操作和生存决策计分。

**交卷**：提交 UTF-8 单文件 `player.cpp`，保留 `main` 入口，可引用本包的 `solo.hpp`、`arena_bot.hpp` 和 C++17 标准库。在主办方统一的 Windows x64 MSVC 工具链下静态链接。每局每席独立启动。比赛中只通过标准输入读裁判消息，通过标准输出回复，开局输出 READY，每步只交一个动作。调试信息可写 stderr。局间不能保存数据、联系其他选手、使用系统时间作为推演输入或调用外部服务。

**你需要解决的题目。** 为英雄判断移动方向、瞄准点和出招时刻。妙妙可以横移修正连射，寒冰靠多枚散弹命中同一目标打爆发，俊越墙预判落点，佐佐木的攻击会花掉一段撤退位移，柚子需要足够长的射线打满伤害。草丛、弹药、独立冷却的妙具、被动星徽、收圈与局内能量块都会影响决策。每局各带一个妙具和星徽，四种组合由赛程等权轮换。

## 本地第一局

使用 Python 3.10 或更新版本。选手包自带本地裁判与 Python 标准库实现的陪练，无需安装 Python 包。在解压目录用 Visual Studio x64 开发者命令行运行以下命令。在普通终端中也可以将 BRAWL_VCVARS 环境变量指向本机的 vcvars64.bat。

```bat
build_native.cmd sdk\player.cpp player.exe
python arena.py play --map practice_duel_open --seed 0 --bot Me=player.exe --bot Rival=sparring/tracker.py --replay first.json.gz --trusted-local
python arena.py replay first.json.gz --verify
python view.py first.json.gz first.html
```

在浏览器打开 first.html，可逐步拖动时间轴，并切换到各自 Bot 实际收到的视野。五人局的命令如下。新回放文件须使用新的文件名。

```bat
python arena.py play --map practice_survival_walls --seed 0 --bot Me=player.exe --bot A=sparring/novice.py --bot B=sparring/navigator.py --bot C=sparring/tracker.py --bot D=sparring/tracker.py --trusted-local
```

三档陪练分别使用低频直线进攻、寻路与资源争夺、提前量与侧移。两种模式各有 open、walls、grass 三张公开图。正式地图在每局 INIT 中完整下发，可按格读取。开发期间可以运行公开裁判做自我对局、查看陪练源码或自己构造假设局面。

## 输入与动作

每行 UTF-8，最多 65,536 字节（含换行）。sdk/player.cpp 提供能直接编译运行的例子。坐标单位为格，原点在左下角，rows[y][x] 为整格地形。每秒 20 步。英雄编号依次为妙妙 0、寒冰 1、俊 2、佐佐木 3、柚子 4。妙具与星徽编号各为 1 或 2。

| 消息 | 内容 |
|---|---|
| INIT 1 &lt;seat&gt; &lt;JSON&gt; | JSON.data 含 mode、rows、全体可能的 spawns、本席 spawn、英雄名单 heroes、本席 hero/gadget/star 和初始箱子坐标 boxes。 |
| TURN &lt;tick&gt; &lt;JSON&gt; | tick、alive、ring 是当前时刻、存活人数与安全圆半径。me 是实时自身状态。seen.tick 是外部观察的历史时刻，前四步为 null。只向活席发消息。 |
| ACTION &lt;tick&gt; &lt;JSON&gt; | 对相同 tick 回复 move、aim、act。move 为方向向量，长度超过 1 自动归一。aim 始终是世界坐标点。act 为 none、attack、super 或 gadget 中一个。 |

例如 `ACTION 40 {"move":[0,1],"aim":[8.5,7.5],"act":"attack"}` 表示向上走，同时朝给定点普攻。两维向量均为有限数，每个分量绝对值不超过一百万。暂时无法开火时，移动仍有效。

| 观察字段 | 含义 |
|---|---|
| me.pos、vel、hp、ammo、energy、cubes | 自身位置、上一逻辑步的移动速度（格/秒）、生命、剩余整发、当前能量、能量块层数。 |
| progress、full_since | 当前弹槽装填进度（步）、最近一次弹药装满的逻辑步。 |
| unlock、gadget_ready、passive_ready | 可再次起手、妙具可用、星徽内置冷却到点的绝对步号。 |
| primed、slow、shield、haste | 预备攻击、减速、减伤和移速加成的结束步号。action 记录上次成功起手类型。 |
| seen.enemies | 当时可见的敌人。含匿名 id、hero、pos、vel、hp、cubes、action。失去视野后不再更新。 |
| seen.shots、warnings | 弹的位置、方向、速度、半径、剩余射程与效果；预警给出落点、半径和触发步 due。正常攻击物有本席观察内稳定的 id。mine 标记自己的攻击物。landing 表示一处可见的落点提示。 |
| seen.boxes、cubes、broken | 当时视野内的箱子和地面资源，以及四步前全图已拆除的脆墙格。 |

## 选英雄与推演

决斗练习时，使用 `seed = ((初态 × 4 + 配置) × 5 + 英雄) × 2 + 出生侧`。配置 0、1、2、3 依次为 G1S1、G1S2、G2S1、G2S2。五人练习可调用 `rules.encode_setup(5, 初态, 配置, 每席英雄列表, 每席出生位列表)`，后两个列表各是 0 至 4 的一个排列。正式种子和席位绑定不下发。

推演接口使用与裁判相同的规则。从 Python 导入 arena 再导入 engine.Game。Game(map_id, seed, seats) 可重建一场已知练习赛，clone() 复制独立局面，step({seat: action}) 同步推进。对于 INIT 给出的地形，可使用 Game("hypothesis", guessed_seed, seats, layout=info["data"])，在自己假设的席位绑定下构造起点，再按合法历史信息推演。正式 C++ 程序只接收上述协议，可以自行实现预测。

## 胜负和预算

决斗胜、平、负给 100、50、0 分。生存第一至第五给 100、75、50、25、0 分，同步淘汰均分相应名次。每项先对五个英雄等权，再计算综合分。击杀、伤害和治疗均不额外加分。详细面板、20 个妙具与星徽、草墙视野和终局判例见 RULES.md。

正式 Windows 赛席使用单核亲和性、单进程、256 MiB 内存、无网络能力的 AppContainer。建议每步 CPU 工作量控制在 10 ms 以内。裁判在回复时读取进程 CPU 时间，每步发放 10 ms，累积超额最多容许 16 ms 以抵消 Windows 的计时量化。未使用的时间不跨步积攒。另有统一墙钟上限，默认初始化 2000 ms、每步 250 ms。超时、退出、超长输出或协议故障后该席余下步骤回退为静止；该席仍按实际对局结果计分。主办方机器故障另行处理。
