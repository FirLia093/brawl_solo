# Solo 2.0 验收命令

运行目录为正式 Git 仓库根目录。以下使用 PowerShell。`$env:PRIVATE` 代表外部主办目录；主办机原始校准、试打和负向探针数据中的敏感路径只在私有区保留。本轮实际使用的校准逻辑核心为 12/14、10/12。重新执行时给事件、发布目录、密钥与恢复文件分配新路径。

## 基线与历史

```powershell
git status --short --branch
git remote -v
git log -4 --oneline
git ls-remote origin
git switch -c refactor/solo-core
python -B integration/verify_archive.py
python -B integration/audit_exposure.py --history --candidates "$env:PRIVATE/maps/solo_hidden.json"
python -B integration/audit_exposure.py --candidates "$env:PRIVATE/maps/solo_hidden.json"
```

归档工具从 e270b24 导出原始源码和包，在临时目录加载当时的裁判与计分程序。旧成绩不需要当前开发包哈希。

## 单元、差分与地图

```powershell
python -B sdk_rules.py --check
python -B -c "import build,subprocess,sys; sys.exit(subprocess.run([sys.executable,'-B','-m','unittest','discover','-v'],env=build.toolchain()[1]).returncode)"
$driver = python -B build.py sdk/sdk_test.cpp --path
python -B -m tests.test_sdk $driver --organizer-maps "$env:PRIVATE/maps/solo_hidden.json"
python -B map_check.py --organizer-maps "$env:PRIVATE/maps/solo_hidden.json" --variants 0 1 2 3 4 5 --workers 6 --output "$env:PRIVATE/events/reviewed-trials.json.gz"
python -B integration/private_maps.py pack "$env:PRIVATE/keys/maps.key" "$env:PRIVATE/maps/solo_hidden.json" "$env:PRIVATE/maps/handoff.fernet"
python -B integration/private_maps.py restore "$env:PRIVATE/keys/maps.key" "$env:PRIVATE/maps/restored-test.json" "$env:PRIVATE/maps/handoff.fernet"
```

对恢复文件和原始布局逐字节比对。最终试打逐条核对完整的地图、种子、英雄、配装及出生侧笛卡尔积，共 1,440 个场景。公开报告仅保存聚合数据。

## Windows 资源与隔离

```powershell
New-Item -ItemType Directory -Force .work | Out-Null
python -B cpu_calibrate.py .work/core-v2-calibration.json --cpu 12 --cpu 14 --samples 24 --soak-seconds 15
python -B cpu_calibrate.py .work/core-v2-calibration-idle.json --cpu 12 --cpu 14 --samples 24 --soak-seconds 15
python -B cpu_calibrate.py .work/core-v2-calibration-10-12.json --cpu 10 --cpu 12 --samples 24 --soak-seconds 15
$probe = python -B build.py sandbox_probe.cpp --path
python -B -m tests.test_windows_referee $probe "$env:PRIVATE/maps/solo_hidden.json" .work/core-v2-native-reviewed.json --cpu 12 --rate 2416816.1303302865
$player = python -B build.py sdk/player.cpp --path
python -B -m tools.bench_referee $player .work/core-v2-calibration-idle.json .work/core-v2-perf-final.json --matches 6 --public-pool --measurement-only --configuration process:1:2
```

速率为本机该次核心 12 的实测值，仅用于复核探针。其他设备须实测自身速率。三轮主机校准均未通过，原生负向与 measurement-only 结果不能用于签收正式并发或吞吐。

## 包、模拟赛事及成绩复算

```powershell
python -B package.py
python -B package.py --sparring
python -B integration/verify_release.py
python -B integration/verify_kit.py
integration\run_mock.cmd "$env:PRIVATE/events/mock-acceptance"
python -B integration/finish_mock.py "$env:PRIVATE/events/mock-acceptance" reports/solo-core-v2/mock
```

模拟使用公开图、工程样例、两个独立席位进程及 MSVC x64 14.44.35207。直接复核现有发布材料可执行以下命令，成绩输出指向新的临时文件。

```powershell
python -B arena.py replay reports/solo-core-v2/mock/mirror.json.gz --verify
python -B -m event_admin recompute reports/solo-core-v2/mock/published .work/recomputed-acceptance.json
```
