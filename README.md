# AI 乱斗 · 第一期镜像 Solo

每席提交一份 C++17 程序，覆盖五英雄及各四种配装。Python 以 20 Hz 裁决。公开三图供开发，正式三图各用 4 个共同种子、同配置换边计分。当前为开发版本，正式陪练、生产验收和赛事冻结待完成。

本轮交付版本为 `phase1-solo-core-2-cpu4-seeds4`。下载时核对包内 `RELEASE.json` 的 edition 与[本轮验收记录](reports/four-seed-capacity/REPORT.md)中的 SHA-256。开发分支合并到 main 前，从 [refactor/solo-core](https://github.com/FirLia093/brawl_solo/tree/refactor/solo-core/dist) 领取本版。

| 使用者 | 材料 |
|---|---|
| 选手 | [选手开发工具包](dist/AI乱斗_第一期_Solo_选手开发工具包.zip) · [规则](RULES.md) · [SDK](API.md) |
| 陪练开发者 | [正式陪练开发包](dist/AI乱斗_第一期_Solo_正式陪练开发包.zip) · [三档任务](player_kit/PRACTICE_TASK.md) |
| 主办 | [制度](CONDITIONS.md) · [手册](ORGANIZER.md) · [资源](RESOURCE_LIMITS.md) · [交接](HANDOFF.md) |
| 工程 | [架构](ARCHITECTURE.md) · [Solo 2.0 基线](reports/solo-core-v2/acceptance.md) · [CPU 与容量验收](reports/cpu-capacity/REPORT.md) · [主办机复测与原生演练](reports/native-rehearsal/REPORT.md) · [持续负载与事故恢复](reports/sustained-host/REPORT.md) · [后续改善计划](docs/FOLLOWUP_PLAN.md) · [历史开发记录](docs/history/1.1/) |

解压后运行 `python build.py player.cpp`、`python match.py check player.cpp --map all`。主工程使用 `python -B -m unittest discover -v`、`python -B sdk_rules.py --check`、`python -B package.py`、`python -B package.py --sparring` 和 `python -B integration/verify_release.py`。历史演练用 `python -B integration/verify_archive.py`。
