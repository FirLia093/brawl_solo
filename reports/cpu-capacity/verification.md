# 复核入口与命令

Windows x64 构建 26200.9974，Core i9-14900HX，Python 3.12.7，MSVC x64 工具集 14.44.35207。以下路径相对于仓库根目录。正式门控在本轮预期拒绝。保存失败样本和它的校准进程退出码 1 是正常的测量流程。私有路径用 `$privateMaps` 表示。

## 校准、独立复测与 SDK 读数

使用 `python -B cpu_calibrate.py 输出文件 --cpu 核号 ... --samples 24 --soak-seconds 秒数`。下表每格是一轮实测。第一轮的初始拟合使用独立核心，第二阶段由进程池在指定核同时施加负载。编号为逻辑 CPU，选择时排除了同一物理核的 SMT 兄弟。

| 输出前缀 | 核心 | a / b 并发热机秒数 |
|---|---|---|
| .work/capacity-2 | 12、14 | 20 / 30 |
| .work/capacity-4 | 8、10、12、14 | 30 / 30 |
| .work/capacity-alt2 | 4、6 | 30 / 30 |
| .work/capacity-alt4 | 4、6、10、12 | 30 / 30 |
| .work/capacity-hold2 | 10、12 | 30 / 30 |

每个前缀分别加 `-a.json` 和 `-b.json`。留验的 b 轮另传 `--repeat-of .work/capacity-hold2-a.json`。通过 `Calibration(...).slots(2, 1, exact=True, require_repeat=True)` 复核留验档，返回正式赛事需要同配置独立复测成功的错误。公开原始样本可解压，逐份传给 `cpu_policy.calibration_failures(document)` 核对失败项。删除机器名后的档案不用于正式执行。

```powershell
powercfg /getactivescheme
python -B -m tools.measure_sdk_cpu .work/capacity-alt4-b.json .work/capacity-sdk-meter.json
```

## 公开图容量

各负载顺序执行，每席独立 Windows AppContainer。首轮在 `capacity-2-b/4-b` 的核心上用原始抽样顺序测量。均衡轮使用如下命令。输出目录必须为新目录，以保留上次测量。

```powershell
python -B -m tools.capacity_suite .work/capacity-alt2-b.json .work/capacity-balanced-single --workers 1 --measurement-only
python -B -m tools.capacity_suite .work/capacity-alt4-b.json .work/capacity-balanced-double --workers 2 --measurement-only
python -B -m tools.capacity_suite .work/capacity-alt2-b.json .work/capacity-soak-single --workers 1 --measurement-only --profiles long-heavy --matches 120
python -B -m tools.capacity_suite .work/capacity-alt4-b.json .work/capacity-soak-double --workers 2 --measurement-only --profiles long-heavy --matches 120
```

固定工作量程序按每步 0、225 万及 675 万次整数迭代编译，移动输入相同。混合组由模板对高负载程序。慢回复程序额外在初始化等待 500 ms，每 64 步等待 80 ms。Bot 代码、编译选项与每组实际二进制 SHA-256 可在工具和读数中复核。数据库写入、对局耗时分位数、换核计数、故障和回放验证时间随报告归档。多路墙钟由整批计时，不能把每局的分位数取倒数充当吞吐。

## 半组续跑与独立计分

```powershell
$bot = python -B build.py sdk/player.cpp --path
python -B -m tools.bench_referee $bot .work/capacity-2-a.json .work/capacity-half-pair.json --public-pool --matches 4 --resume-after 1 --verify-all-replays --configuration process:1:2
```

计分探针直接调用 `event_admin.results.recompute` 对 `reports/solo-core-v2/mock/published` 复算，断言输出与归档 JSON 相同。随后调用 `event_admin.solo.draw_solo`，使用十席、公开三图、六种子及键 `capacity-score-only`，每行输入双方得分 50、无故障、100 步，在 `event_admin.scoring.summarize` 外用 `perf_counter` 计时。包含赛程审计、统计及配对重抽样；32,400 行数据由程序合成。[机器读数](checks.json)

## 回归与交付

| 实际执行 | 结果 |
|---|---|
| 指定 MSVC 的 Python 单元套件 | 45/45 通过，无跳过，含 32,400 局分配审计以及校准原始样本复核。[日志](unittest.txt) |
| 最终六图 Python/C++ 差分 | 1,475 场景，242,594 步通过，含 81 次真实协议观察和 128 个非法动作样本 |
| Windows 原生隔离与处罚 | 26/26 通过。包括多线程、后台 CPU、严重超限、双弃权、空动作、尾段与已起手弹体 |
| 选手端资源模式 | 公开图两局，实际 A 依次占核 14、12，B 依次占核 12、14，无故障 |
| 独立解压交付 | 两个包各编译并运行四个示例；陪练开发包 120 局、选手工具包 2 局通过 |
| 历史 1.1 | 在原承诺下复算 160 局、17 个发布文件及 813 步回放 |
| 当前发布 | 确定性重建两份 ZIP，检查当前树、SDK 规则戳与隐藏资料审计 |

单元套件第一次由通用框架自动选择 g++.exe，编译缓存用例失败，其余 44 项通过。使用项目指定的 cl.exe 重跑完整套件后全部通过，未改动原测试标准。原生差分和隔离实测使用主机模式。SDK 对账使用当前四核档的独立测量接口。[检查清单及选手端实测](checks.json)

```powershell
python -B -c "import build,sys,subprocess; c,e,_=build.toolchain(); sys.exit(subprocess.run([sys.executable,'-B','-m','unittest','discover','-v'],env=dict(e,CXX=str(c.path))).returncode)"
python -B sdk_rules.py --check
$driver = python -B build.py sdk/sdk_test.cpp --path
python -B -m tests.test_sdk $driver --organizer-maps $privateMaps
$probe = python -B build.py sandbox_probe.cpp --path
$rate = (Get-Content .work/capacity-hold2-b.json -Raw | ConvertFrom-Json).cycles_per_ms.'12'
python -B -m tests.test_windows_referee $probe $privateMaps .work/capacity-native.json --cpu 12 --rate $rate
python -B match.py duel sdk/player.cpp template --mode formal --calibration .work/capacity-2-a.json --map solo_m01 --seed 7001 --out .work/capacity-local-mirror
python -B package.py
python -B package.py --sparring
python -B integration/verify_kit.py
python -B integration/verify_release.py
python -B integration/verify_archive.py
python -B integration/audit_exposure.py --candidates $privateMaps
```

最终版重跑 45 项单元测试全部通过，耗时 5.528 秒。对当前 262 份可发布文件进行候选布局及私有资料扫描，命中数为零。

当前选手工具包含 59 个条目，SHA-256 为 `c33be7bfecca053873a9c0e47b285d26cefd794ad18af7e222c3e9dfca24a867`。陪练开发包含 63 个条目，SHA-256 为 `7098bec929e256b116cbc74a25d224d938c9138a91d6e3ac3a5760f1d91dbc02`。正式选手、正式三档陪练、隐藏图正式负载、Hyper-V 收卷和远端 CI 未在本轮运行。原版 2.0 验收报告及当时的包哈希按原提交保留。
