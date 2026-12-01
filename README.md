# AI 乱斗 · 第一期镜像 Solo

**项目状态为“等待正式陪练及最终冻结”。** 每位选手交一份 C++17 程序，两席使用相同英雄与配装对抗，并交换出生位。五名英雄、每人四套配装、六张 17×15 地图。赛事胜／平／负积 2／1／0 分。当前发布的是开发候选版，参赛模型尚未评测。

| 使用者 | 交付物 |
|---|---|
| 选手 | [选手开发 ZIP](dist/AI乱斗_第一期_Solo_选手开发工具包.zip) · [题面](player_kit/prompt.md) · [规则](RULES.md) · [英雄](HEROES.md) · [API](API.md) |
| 正式陪练开发者 | [独立开发 ZIP](dist/AI乱斗_第一期_Solo_正式陪练开发包.zip) · [Weak、Mid、Strong 任务](player_kit/PRACTICE_TASK.md) |
| 主办 | [操作手册](ORGANIZER.md) · [事故与交卷](CONDITIONS.md) · [安全验收](SECURITY.md) · [交接和开赛清单](HANDOFF.md) |
| 验收与解说 | [测试报告](TEST_REPORT.md) · [性能与规模对照](PERFORMANCE.md) · [模拟赛积分榜](reports/mock-solo/published/standings.csv) · [813 步演练回放](reports/mock-solo/mirror.html) |

Windows x64、Python 3.10+、MSVC x64 14.44.35207。选手解压 ZIP 后运行 `python clock.py`、`python build.py player.cpp`、`python match.py check player.cpp --map all`。正式资源模式另需通过当前设备的 CPU 校准。只向选手发开发 ZIP。

主工程可以单独提交本目录。框架已纳入 `ai_arena/`；主办专用的三张地图随项目加密交接。密钥、生产凭证、真实作品和运行数据库应在仓库外单独保管。[目录与接口边界](ARCHITECTURE.md)

```powershell
python -B sdk_rules.py --check
python -B -m unittest discover -v
python -B package.py
python -B package.py --sparring
python -B integration/verify_release.py
```

[项目范围](PROJECT.md) · [决策记录](DECISIONS.md) · [进度](PROGRESS.md) · [待办](TASKS.md) · [路线图](ROADMAP.md) · [已知问题](KNOWN_ISSUES.md)
