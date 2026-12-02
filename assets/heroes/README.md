# 角色资产清单与许可

[catalog.json](catalog.json) 是回放、人物展示和后续美术接入的英雄身份配置。路径以 `brawl_solo/` 为起点。`../pictures/` 指主办方本地工作区提供的原图目录。

| 目录 | 原始参考 | 原图状态 | 战斗立绘 | 头像 | 模型 |
|---|---|---|---|---|---|
| [fable/](fable/) | `../pictures/fable.jpg` | 主办方已提供，发布许可待确认 | 待确认 | 待补 | 预留 |
| [doubao/](doubao/) | `../pictures/seed.jpg` | 主办方已提供，权利方与发布许可待确认 | 待确认 | 待补 | 预留 |
| [grok/](grok/) | `../pictures/grok.jpg` | 主办方已提供，发布许可待确认 | 待确认 | 待补 | 预留 |
| [sol/](sol/) | [reference.png](sol/reference.png) | 已归档上游 MIT 原图 | 待确认 | 待补 | 预留 |
| [astra/](astra/) | [reference.png](astra/reference.png) | 已归档上游 MIT 原图 | 待确认 | 待补 | 预留 |

各目录预留 `portrait.png`、`avatar.png`、`models/character.glb`。审批后按交付文件名填入 `portrait_path`、`avatar_path`、`character_asset`，空位当前为 `null`。PNG 原始参考和 JPG 原始参考各自保留来源格式。护具与武器规格见[角色设定](../../docs/history/1.1/HERO_PRESENTATION.md)，动作和技能槽见[视觉对照](../../docs/history/1.1/HERO_VISUALS.md)。

## 来源核对

**Astra、Sol。** 使用上游第 10 集公开的 GPT 大姐和 GPT 小妹立绘，第 11 集起仍沿用这两张。归档文件与固定提交 `759a87a4063d9083db5babad387f8774cfac4244` 的 Git blob 校验一致。上游按 MIT 发布这套立绘，使用时随附[版权及许可](LICENSE.meow-ai-arena.txt)及署名。角色形象设计参考为小叶子XIYZ（B 站），美术和制作为喵了个猫了个咪了个猫。[上游仓库](https://github.com/chen-006/meow-ai-arena) · [美术与署名说明](https://github.com/chen-006/meow-ai-arena/blob/759a87a4063d9083db5babad387f8774cfac4244/art/README.md) · [后续版本沿用说明](https://github.com/chen-006/meow-ai-arena/blob/759a87a4063d9083db5babad387f8774cfac4244/art/v2/README.md)

| 原图 | 固定来源 | SHA-256 |
|---|---|---|
| Astra | [GPT_大_Astra.png](https://github.com/chen-006/meow-ai-arena/blob/759a87a4063d9083db5babad387f8774cfac4244/art/portraits/GPT_%E5%A4%A7_Astra.png) | `b090ebf45e2c700d7a88fbe5c5c3a6428af93b3d91c3a0cf66d1ade6e8068449` |
| Sol | [GPT_小_Sol.png](https://github.com/chen-006/meow-ai-arena/blob/759a87a4063d9083db5babad387f8774cfac4244/art/portraits/GPT_%E5%B0%8F_Sol.png) | `3ba7090d726e3c8d6a13f9bebb68f1c7e0ebb1ed9621348416250ee0bd803369` |
| Fable | 主办方提供的 `pictures/fable.jpg` | `ff9fb35f8d50b3542f4f8647b97344e4eba5a5a133a36ae9e1aa86f927e0d0b9` |
| 豆包 Seed | 主办方提供的 `pictures/seed.jpg` | `acc0bd60ad29072191116d4a28cc981d0184e02c61d4e048317903603944e349` |
| Grok | 主办方提供的 `pictures/grok.jpg` | `28e6ac2a0e9da5287ec106dbbba76208b3b7e807d8915e80f630407954e1dcf5` |

**三张本地 JPG。** 以主办方提供的确切文件为准，原件留在工作区 `pictures/`。请主办方记录各图作者、原始文件链接、许可和署名，并明确可以修改及再发布的范围。上游 v2 有独立发布的 Fable 和 Grok。上游注明豆包沿用官方形象。当前三张 JPG 的文件来源由主办方确认。[上游 v2 美术说明](https://github.com/chen-006/meow-ai-arena/blob/759a87a4063d9083db5babad387f8774cfac4244/art/v2/README.md)

**早期头像。** 上游第 1–9 集 `renderer/assets/avatars/` 的旧头像适用各目录的 `NOTICE.md`。该说明明确排除了仓库的 MIT 授权，其中包含原作者对外部使用和商业推广的限制。当前归档的两张 PNG 取自公开美术目录 `art/portraits/`。[开源范围](https://github.com/chen-006/meow-ai-arena/blob/main/docs/open-source-scope.md#怎么署名) · [早期头像 NOTICE 示例](https://github.com/chen-006/meow-ai-arena/blob/main/tank/renderer/assets/avatars/NOTICE.md)

上游也区分了美术许可和角色发饰中的品牌元素。公开展示按主办方核定的品牌标识及署名文案执行。[上游美术说明](https://github.com/chen-006/meow-ai-arena/blob/main/art/README.md)
