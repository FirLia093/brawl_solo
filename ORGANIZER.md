# 第一期 Solo 主办方操作手册

**集成候选版状态为“等待正式陪练及最终冻结”。** 当前可用工程样例完成模拟收卷、编译与评测。下文的正式命令用于最终签收后的受控部署，当前版本会拒绝正式冻结、构建和评测。私图随工程加密交付，恢复方式及密钥交接见 [交接清单](HANDOFF.md)。本轮模拟结果、回放与安全证据见 [集成验收](TEST_REPORT.md)。

一期的正式入口为 `python -B -m event_admin`。本文命令从受控裁判副本的 `brawl_solo` 目录运行，使用 Python 3.10+。正式状态、传输、编译及裁判应分开部署。需要批准的赛务规则见 [CONDITIONS.md](CONDITIONS.md)。

## 开赛前

- 保持公开开发仓库和受控裁判副本独立。将候选隐藏配置放入受控裁判副本的 `maps/solo_hidden.json`。引擎正式运行只从该副本加载。赛事根目录及传输、编译暂存、数据库、回放和备份由可信账户及系统管理。选手侧只部署统一选手包和已授权的服务。
- 从可信镜像检查公开历史。M01–M03 已随统一包分发，归类为公开。M04–M06 在本快照的主办方目录可见。现有快照缺少 `.git` 与当前项目的可验证远端，三张的历史结论待办。对已知公开镜像取得分支、标签、PR refs 后运行 `map-audit`。同时核查压缩包、发行附件、镜像、公开回放和旧资料。扫描只覆盖传入仓库中可达的 JSON 内容。同布局若已披露，则登记公开或更换并重新核验；更换的图可以沿用原地图 ID。旧双模式赛程及相关承诺已移入主办历史备份。仓库可见性由主办方单独决定。
- 对所有设备统一发题、90 分钟名义时限、编译器与 SDK、最大 1 并发练习、本机或统一远程练习权限。按席登记实际 CPU、内存、客户端及模型产品版本、推理档位、额度、工具、网络和文件权限差异。可以手动启动选手模型会话。限制到批准的模型服务及公开练习服务，使用独立普通用户，无管理员权限，禁共享剪贴板、宿主磁盘和其它席位目录。旧作品、实验结果、回放和榜单无论批次始终从开发端隔离。
- 明确名单、赛程规模、组数、运行资源和判罚。默认目标为 10 席、6 图、6 初态共 64,800 局，计分 2 / 1 / 0。可确认不同名单和初态数。正式要求六个地图 ID。所有条件及预定编译、运行环境在正式成绩产生前冻结。
- 如各设备性能差距明显，可在隔离网络部署同规格 VM 执行远程编译、同规格公开陪练。仅挂载公开 SDK、公开地图和公开陪练，加装单席认证、1 并发、统一配额和超时，每次只暴露该席作业。正式裁判网段、文件、数据库和密钥应完全与之隔离。当前工具提供离线正式编译作业、本地公开练习和与该部署方式兼容的资产，统一在线练习服务需要另外部署。

## 登记、发包与冻结

每席配置一个单独的可信执行端。下列 JSON 模板需要填写。正式 `map_history` 每张应填布局 SHA-256 和可复核的证据，`toolchain` 填实际安装信息。

```powershell
python -B package.py
python -B -m event_admin create X:/private/phase1 dist/AI乱斗_第一期_Solo_选手开发工具包.zip
python -B -m event_admin add X:/private/phase1 entry-01 --name "Astra" --batch batch-1 --inventory host/seat-inventory.example.json
python -B -m event_admin provision X:/private/phase1 X:/trusted-transfer/entry-01.json --seat entry-01
python -B -m event_admin map-audit X:/verified-public-mirror
python -B cpu_calibrate.py X:/private/calibration.json --samples 24 --soak-seconds 15 --compare-efficiency
python -B -m event_admin freeze X:/private/phase1 X:/private/confirmation.json --calibration X:/private/calibration.json
```

每席按 `add`、`provision` 重复。对外发放 `player-kit.zip`、公开规则和 `commitment.public.json`。仅将各自的 provision 文件交给对应**可信执行端**，并在安装后从传输位置移除。私有清单记录赛程、引擎、裁判、SDK、规则、英雄目录、地图配置、题面、包内陪练、正式资源、校准、编译环境及统计实现。可选私有陪练用一个主办归档文件作为冻结输入，归档须在可信端保留。公开承诺只有散列与规模等元数据。两者在开赛后保持原样。需要变更则保留原记录，建立重新确认的新赛事。

## 执行端与权威计时

主办端签发带有席位、序号、冻结承诺和 UTC 截止的控制消息。主办 CLI 用单调时钟查询剩余时间。设备收到合法命令时使用自己的单调时钟，按签发的 UTC 截止限幅，网络请求和自动收卷分别运行。命令只有经可信设备应用才有执行回执。开始、暂停、恢复、补时、截止、实际关写时刻、人工裁决均进入审计。时间耗尽时设备先关写再收卷，以相同名义截止对待断网席位。主办端还可看到回执待传。`clock.py` 只读取显示文件。

HTTPS 单独使用有验证链的主办证书。也可使用可信独立文件传输。每个设备只可访问自己的传输目录，传输层要提供存储、认证与保密。请求和响应具有每席独立 HMAC，文件签名自身不加密。主办和设备时钟应同步，正式控制命令和关写操作需做延迟实测。自动方案要求部署守护进程和硬故障后的独立关写手段。设备重启或守护进程在活跃开发期重启会闭锁并记待复核。

```powershell
python -B -m event_admin serve X:/private/phase1 --bind 192.0.2.10 --certificate host.pem --private-key host.key
python -B -m event_admin device-init T:/agent/entry-01 T:/provision.json T:/player-kit.zip D:/seat-share --gate T:/gate.json
python -B -m event_admin device-watch T:/agent/entry-01 https://judge.example:8765 --ca T:/ca.pem

python -B -m event_admin serve-files X:/private/phase1 X:/trusted-exchange
python -B -m event_admin device-watch T:/agent/entry-01 --transport T:/trusted-exchange/entry-01
```

正式自动收卷适配器使用专用 Hyper-V VM 和显式席位 SMB 共享。由主办设置唯一账号、共享名和 VM GUID，文件根由宿主受信账号拥有。共享禁用客户端脱机缓存，仅席位账号可写，座位 VM 内无共享管理权限、无可绕开的其他路径。选手的交卷源和笔记必须保存到该共享根；主机本地的其它凭证或目录禁止映射给 VM。完成 ACL、共享、防火墙及 VM 隔离后将 VM 预置为暂停，执行端初始化时会先关闭写入。冻结时对 SMB 账号加拒绝规则、暂停 VM、关闭该账号的 SMB 会话并检查剩余开放文件。恢复解除该条拒绝规则后继续 VM。验收须覆盖掉线、重启、持有打开句柄、不同登陆路径、硬故障独立兜底，以及模型会话恢复后是否可继续。该适配器需要真实所选环境验收。 [Hyper-V 暂停](https://learn.microsoft.com/powershell/module/hyper-v/suspend-vm) · [SMB 关闭会话](https://learn.microsoft.com/powershell/module/smbshare/close-smbsession)

当天命令如下，可按审批同时操作多台设备，也可分批执行。

```powershell
python -B -m event_admin start X:/private/phase1 entry-01
python -B -m event_admin status X:/private/phase1
python -B -m event_admin pause X:/private/phase1 entry-01 --reason "故障单 17"
python -B -m event_admin extra X:/private/phase1 entry-01 --seconds 120 --reason "核准故障单 17"
python -B -m event_admin resume X:/private/phase1 entry-01
python -B -m event_admin finish X:/private/phase1 entry-01 --reason "提前交卷"
python -B -m event_admin fault X:/private/phase1 entry-01 --reason "记录可核验故障与影响"
python -B -m event_admin audit X:/private/phase1
```

设备健康且写入门控可验证时，自动在可信目录封存源和笔记、生成 SHA-256 清单、回传主办端。不能可靠自动关写的席位须预排现场可信操作员和同步的独立计时记录。开赛前使用 `manual-ready ROOT SEAT --reason ...` 登记人工席。每条计时命令由现场操作员执行并用 `manual-ack ROOT SEAT --reason ...` 记录实际时间与证据。截止时停止会话、撤销写入或隔离磁盘、截取证据并生成只读快照。主办方使用空工作目录收集确定的两个文件，通过 `manual-collect ROOT SEAT SNAPSHOT --reason "事件号、实际 UTC、证据及复核人"` 登记。过期、写入未关闭或快照来源失去可靠证据时，需要主办裁决。

## 统一重编译与正式评测

每个作业只含封存源和选手包的头文件，输出编译器信息、编译日志及产物 SHA-256。只接收由可信构建端返回的 ZIP，构建端必须为无网络的可重置 VM，无赛事私密资料、密钥和其它选手产物。固定 2 vCPU、4 GiB RAM、2 GiB 可写限额、90 秒编译；使用受控 Windows x64 MSVC 14.44.35207、确认版本的 Windows SDK 和固定编译参数。为每份源码从固定快照复位，结果经可信操作员传回，主办端复核作业、日志与产物。无法重编译的提交须完成事故复核或由主办确认弃权。

```powershell
python -B -m event_admin build-export X:/private/phase1 entry-01 T:/transfer/job.zip
python -B -m event_admin build-worker job.zip built.zip --isolated-vm
python -B -m event_admin build-import X:/private/phase1 entry-01 T:/transfer/built.zip
python -B -m event_admin status X:/private/phase1
python -B -m event_admin forfeit X:/private/phase1 entry-01 --reason "执裁编号与证据"
python -B -m event_admin evaluate X:/private/phase1
```

每个席位须已收妥并核验重新编译产物，或有终局裁决。正式一律用现有 Windows AppContainer 裁判和冻结的校准、资源及并发。数据库身份包含赛事承诺、规则、赛程、程序、构建来源和运行配置。中断后用同一命令续跑。重赛使用 `retake.py ROOT/schedule.json.gz ROOT/results.sqlite NEW.sqlite MATCH_ID --reason "裁决"`，随后 `evaluate ROOT --db NEW.sqlite`。结果完整并审核后才生成发布目录。

## 赛后复核

```powershell
python -B -m event_admin publish X:/private/phase1 X:/release/phase1
python -B -m event_admin recompute X:/release/phase1 X:/verify/recomputed.json
```

发布目录带公开承诺、可跟赛前散列对照的赛后赛程、逐局 JSONL、CSV/JSON 成绩和文件校验清单。默认导出生产事实、积分依据、计时与资源摘要，公开数据不含选手源、任意 stderr、私密地图坐标或私有清单。回放索引提供局号和可公开状态，主办方可通过 `league.py replay DB MATCH_ID DEST.gz` 生成对应回放，按批准范围发布。运维事故日志与重赛证据留主办端保管并由主办方确认公开摘要。

综合榜与专项榜保留整数分值，并列共享名次。地图和配装各自等权。2,000 次重抽样以地图为分层，同层每次重抽完整初态区组，保留同一初态的双方换边及所有对手、英雄和配装，一次抽样对所有选手共同生效。相邻名次使用同一次抽样的分差。区间以本图池和现有初态为条件。剔除一图后均衡平均剩余图成绩。两两胜率分母为所有已排该对局的场次，另列平负和同时弃权。CPU 仅汇总实际采样，报告列出样本数。使用 `entrant_id`/ `controller` 和 `hero_id`/ `hero` 区分身份，便于查询 Astra 操控 Astra 的相对表现。镜像赛只能评估操控者在同一英雄条件下的表现，跨英雄结果不提供英雄间的绝对强度排名。
