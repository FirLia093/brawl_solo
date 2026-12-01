# 接口契约与模块责任

| 唯一维护入口 | 契约与消费方 |
|---|---|
| rules.py、combat.py、geometry.py、engine.py | Python 裁判定义固定步长、碰撞、出招与胜负。sdk_rules.py 读取规则生成 C++ 表与源哈希；SDK 差分以 Python 实际事件、状态和终局为判据。 |
| assets/heroes/catalog.json | 数字 0–4 分别映射 Fable、豆包 Seed、Grok、Sol、Astra。显示名和旧机制名分别维护。比赛身份使用 entrant_id／controller，回放按席映射，禁止通过英雄名称反推控制者。 |
| MAP_MANIFEST.json、maps.py | 六个 ID 为 solo_m01…06，每图 17×15。rows 是地形，spawns 为两个出生格，boxes 为空；静态验收检查六个初态。地图文件重复键或 ID 冲突拒绝加载。 |
| ai_arena/、adapter.py | 随项目固定的通用协议／裁判库，仓库及选手包均使用此副本。INIT 1、TURN、ACTION；20 Hz，自身即时，外部历史视野迟 4 步。Python 引擎仍可复核旧格式，赛事入口只接受镜像 Solo。 |
| sdk/、sdk/API.md | SDK 推演在显式假设下逐步执行，无隐藏状态输入。项目根 API.md 与 SDK 文档同步；打包时两处 API 文件使用同一字节源。 |
| isolated.py、windows_seat.py、cpu_policy.py | Windows AppContainer 和 Job 统一计量，取回复间累计进程周期，按固定物理核心校准换算 CPU。快速练习只作开发反馈。 |
| event_admin/、league.py | 主办事件 v3，排程、收卷、编译、运行、重赛和发布。每换边组两局，积分 v1。league 复用动作带与 SQLite 层；旧入口不再创建或开跑 v2 双模式赛事。 |
| package.py、player_kit/ | 明确的公开文件清单、两类 ZIP、规则哈希预检。赛事冻结比对当前 SDK、裁判和公开素材逐文件字节；未登记的额外条目、重复名或过期 SDK 会被拒绝。 |

**变更协调。** 每次核心变更在 TASKS 中登记唯一负责方及影响接口，其他专项通过样例、补丁或测试用例交付。裁判逻辑先与 SDK 维护方核对，重跑六图差分后才可同步版本；地图与回放先检验旧样例；资源协议变动需在隔离赛席复测。由集成负责人统一打包和刷新哈希。不要将专项私有裁判副本覆盖到主目录。

**版本边界。** RELEASE.json 记录集成版、协议、回放及计分版本。v1 回放绑定规则与地图池指纹，公开包和主办池分开复算。校准绑定机器、操作系统、Python 和可用核心。完整冻结还覆盖赛事清单、程序哈希与构建来源，变更后使用独立事件和数据库。

Git 按 .gitattributes 保留原始文件字节，使 Windows 换行设置不影响封包和裁判指纹。提交前运行 `python -B integration/verify_release.py`，重建两个 ZIP、检验发布材料的文件清单和 SHA-256、重算积分并逐步复核演练回放。
