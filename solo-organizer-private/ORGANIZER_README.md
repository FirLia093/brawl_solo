# 第一期 Solo 地图主办方交付

本机主办方目录位于开发仓库外，权限继承已关闭，只为当前 Windows 账户与 SYSTEM 保留访问权限。正式使用时由主办方迁移至比赛机器的受控存储。

- [隐藏配置](maps/solo_hidden.json)含 M04–M06。布局为待冻结候选。
- [M04](previews/solo_m04.png)、[M05](previews/solo_m05.png)、[M06](previews/solo_m06.png)为标注俯视图。
- [六图逐场数据](solo_all_trials.json.gz)含 1,440 场，逐图 SHA-256 收录在 static 对象中。
- [六图裁判副本](judge/arena.py)可直接读取六图。六场已通过检验的回放在 [replays](replays)。
- `.work` 保存迭代过程中的筛查样本。

## 隐藏图设计

### M04 交错峡谷

岩石峡谷主题。错开的墙组将内侧争夺区与外侧绕行区分开，墙端狭口提供短距离交火，外线提供较长射线和可换入口。普通直射需抢角，投掷可预测窄口落点，突进需要提前校准朝向。首版的墙端让特定中间安全半径下的地面需要绕 10 条暴露格心边。调整后，最大值降为 3。更换基准进场方向后，基准 40 局双方均交火。补充变体 5 的四配装换边仍有 8 场寒冰零伤害。

### M05 环形废墟

机械废墟主题。中央设备组截断一部分直射，短线通过内区接到中央交战空地，外圈由数个墙端组成，适合换线或截击。脆墙提供开出新夹角的机会。首版有 16／40 基准局零伤害。调整接近方向后，可由内区进场或沿外侧截击。全量 240 局均有敌伤，未触发绕墙循环候选筛查。

### M06 综合竞技场

未来竞技场主题。开放的中央、贴掩体的近距位、草带和脆墙入口构成数个交战距离。要控制中央，可先借草观察，也可沿明路抢先进入射线；撤退可切换墙端。首版 8 场佐佐木基准局零伤害。调整侧翼墙角后，240 局均有敌伤。开放中央提供平面标识空间，模型材质及灯光不参与碰撞。

| 地图 | 局数 | 平均时长 | 平局 | 首伤均值 | 双方交火均值 | 平均敌伤 | 平均圈伤 | 零伤害 | 圈伤淘汰 | 拆墙 | Navigator A／B 平均分 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M04 | 240 | 11.13 秒 | 51 | 2.53 秒 | 3.11 秒 | 8,488.1 | 428.3 | 8 | 9 | 38 | 38.75／45.00 |
| M05 | 240 | 8.38 秒 | 98 | 2.51 秒 | 3.03 秒 | 9,144.6 | 140.0 | 0 | 4 | 44 | 47.08／45.42 |
| M06 | 240 | 9.11 秒 | 76 | 2.15 秒 | 3.00 秒 | 8,982.4 | 75.0 | 0 | 3 | 31 | 39.17／49.17 |

## 复现

在开发仓库 `D:/AI_vs_AI/brawl_solo` 重跑。输出用新文件名。

```powershell
python -B map_check.py --organizer-maps ../solo-organizer-private/maps/solo_hidden.json --variants 0 1 2 3 4 5 --workers 4 --output ../solo-organizer-private/retest.json.gz
python -B map_preview.py ../solo-organizer-private/maps/solo_hidden.json ../solo-organizer-private/previews/annotations.json ../solo-organizer-private/previews
```

进入本目录下的 `judge`，按以下方式运行裁判或复核回放：

```powershell
python -B arena.py play --map solo_m04 --seed 8 --bot A=practice.py --bot B=practice.py --replay ../replays/solo_m04_retest.json.gz --trusted-local
python -B arena.py replay ../replays/solo_m04.json.gz --verify
python -B view.py ../replays/solo_m04.json.gz ../replays/solo_m04.html
```

主办方冻结时，确认 `judge/maps` 与最终候选一致，并对实际提交的两份 JSON 文件计算 SHA-256。完整配置在可信裁判端加载，选手进程在各局 INIT 收到当局地图。
