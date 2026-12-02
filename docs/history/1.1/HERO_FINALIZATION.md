# 英雄定稿专项交付记录

## 实际修改

| 条目 | 工作区文件与结果 |
|---|---|
| 英雄身份 | [catalog.json](assets/heroes/catalog.json) 按底层 ID `0–4` 维护五个英雄的名称、职业、武器、美术路径和 30 个技能视觉槽。[hero_catalog.py](hero_catalog.py) 从同一处读取配置。 |
| 回放与成绩展示 | [view.py](view.py) 和 [viewer.html](viewer.html) 从英雄目录渲染名称，单独读取参赛者 ID 和控制者显示名。[scorecard.py](scorecard.py) 用新英雄名显示旧成绩 JSON。[控制者映射样例](host/controllers.example.json) |
| 英雄设定和美术依据 | [五英雄设定](HEROES.md)、[技能与视觉表现](HERO_VISUALS.md)、[资产与许可](assets/heroes/README.md)。归档 Astra、Sol 的原始 PNG 和上游许可，引用工作区三张主办方 JPG。各英雄设有独立目录和待交付路径。 |
| 选手接口和说明 | [选手规则](RULES.md)、[选手题面](TASK.md)、[C++ SDK](sdk/solo.hpp) 以职业和固定 ID 为入口。[项目主页](README.md)更新英雄介绍，[地图文档](MAP_DESIGN.md)更新职业称呼。 |
| 选手包 | [打包脚本](package.py) 生成独立的 [Solo 选手包](dist/AI乱斗_第一期_Solo_选手开发工具包.zip)，含已有三张公开 Solo 地图。旧双模式交付物已移入主办历史备份。 |
| 主办方裁判副本 | 本地六图裁判副本同步了回放导出器、查看器和英雄目录。两处展示文件使用同一版本，私有对局可用该副本重新导出。 |

## 兼容性验证

- `python -B -m unittest -v test_rules test_league test_hero_catalog` 共通过 16 项。新增 [身份回归](test_hero_catalog.py) 覆盖五个 ID × 四套配装 × 两侧出生位、INIT 及 TURN 的数字编号，以及两个不同参赛者同用 Astra 的回放导出。
- 逐个比对修改前后的 SHA-256，`engine.py`、`combat.py`、`rules.py`、`geometry.py`、`maps.py`、`adapter.py`、三份公开仓库地图配置、`practice.py`、`schedule.py`、`league.py` 及旧选手包的文件字节一致。旧名称保留在指纹覆盖的历史裁判元数据和原始报表键中，新增展示层以稳定 ID 取新名称。
- 改动前保存的公开 M01 和主办方 M04 回放复验通过，主办方 M04 可用新名称重新导出。旧双模式赛程清单及既有成绩 JSON 的展示也通过核对。
- 独立解压 Solo 选手包后使用 Windows x64 MSVC 编译 `sdk/player.cpp`，在 `solo_m01` 完成一局长弓手镜像，58 步，双方均无协议故障。回放复验通过，Edge 核对了两位操控者标签、匿名席位、四步观察延迟和终局名单。
- 五张原始参考图的 SHA-256 与 [资产清单](assets/heroes/README.md) 一致。新版 Solo 选手包 SHA-256 为 `39688cb33552d0ad87e955aa851c5279de827b735bc4a7889d7384c9a518c679`。

## 待主办方确认

1. 补齐 `pictures/` 三张 JPG 的原始出处、作者、授权范围及署名。豆包 Seed 需确认官方形象的改编和公开展示范围。
2. 确认五位英雄的职业装备细节及统一画风。五套战斗立绘及头像经主办方确认后，再写入正式路径；模型字段留待后续交付。
3. 核定公开回放的参赛者显示名映射、署名文案和品牌发饰的展示范围。
4. 封版第一期 Solo 的正式赛程及计分入口。当前 `schedule.py` 和 `league.py` 提供的是旧双模式工具。

修改已落在本地 `D:\AI_vs_AI` 工作快照。当前快照没有 Git 元数据，此记录随实际文件交付。
