# 交接与正式开赛清单

**当前状态为“等待正式陪练及最终冻结”。** 提交本目录即可取得主程序、框架、SDK、公开图、加密私图、开发 ZIP、模拟成绩与验证报告。比赛密钥应通过主办渠道另行交接。仓库内容与选手发放内容的权限不同。

### 取件与复现

- 给选手发 [开发 ZIP](dist/AI乱斗_第一期_Solo_选手开发工具包.zip)。SHA-256 为 `0c883550f1e337856ecfeb63fc873a8ce4fa7f318c634fae7042363b7bbad889`。
- 给三位独立开发者分别发 [陪练开发 ZIP](dist/AI乱斗_第一期_Solo_正式陪练开发包.zip)。SHA-256 为 `f5f998c50a586fb3145a23eade22a796bbf53db0630ad4b31aa1d6d0f2fea868`。两个 ZIP 共用规则与 SDK。
- 主办保管地图密钥 `integration-solo.key`，本机位于工作区的受保护 `solo-organizer-private` 目录。把本目录作为只读发布源，另做受控裁判副本。在发布源运行下方恢复命令，将输出放入该副本的 maps 目录。解密工具额外依赖 Python cryptography；选手端只用标准库。请独立备份密钥。
- 复核模拟成绩时使用已提交的 published 目录。出席者限定为两个工程样例，赛后发布清单可用于逐文件哈希校验。复现新演练请使用全新的外部输出目录。运行 integration/run_mock.cmd 前加载指定 MSVC x64 工具链，或设置 BRAWL_VCVARS。

```powershell
python -B integration/private_maps.py restore X:/secrets/integration-solo.key X:/judge-copy/maps/solo_hidden.json
python -B -m event_admin recompute reports/mock-solo/published X:/scratch/recomputed.json
python -B arena.py replay reports/mock-solo/mirror.json.gz --verify
integration\run_mock.cmd X:/mock/new-run
python -B integration/finish_mock.py X:/mock/new-run X:/mock/public-results
```

安装隐藏图后规则指纹会变化；请在**未安装隐藏图的当前提交副本**复算所附公开模拟回放。真实赛事的动作带、版本和私图由受控裁判副本复核。finish_mock 只接收已收卷编译的演练事件，支持从已有局号续跑。

### 正式开赛前

- [ ] 验收三份正式陪练，重跑六图 × 五英雄 × 四配装 × 六初态 × 两侧，裁决已知异常。
- [ ] 核实 M04–M06 公开史、选手身份与工具权限，批准名单、时限、额度、选手协议和判罚。
- [ ] 在实际机器验证开发 VM 与每席共享权限、断线关写、重启和持有打开句柄的情况。
- [ ] 断网构建 VM 做硬限额与跨作业隔离测试；核对镜像、编译器、Windows SDK 与复位证据。
- [ ] 通过生产 CPU 拓扑校准，在选定并发下复跑沙箱负向与持续压力，确定正式场次和机器时窗。
- [ ] 主办方与集成负责人签收，更新发布版本与正式门控，在新目录重新封存。保留模拟库和所有同版证据。
