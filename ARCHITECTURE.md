# 维护边界

Python 物理、技能、地形与规则由 engine/ 下的 game、combat、geometry、maps、rules 模块维护。adapter.py 向通用 ai_arena 注册引擎指纹。SDK 数据由 sdk_rules.py 生成，C++ 仿真以 Python 差分回归。Game 仍可从 engine 导入。交付包保留相同的 engine 包结构，选手编译与对局入口位于 ZIP 根目录。

event_admin 管理赛前冻结、收卷、编译、换边排程和计分。league.py 提供绑定冻结身份的 SQLite 执行、动作记录和回放重建。正式入口使用 v5 赛程，按选手审计协议席号、出生位和硬件分配的完整换边；v4 读取保留原先的出生位语义；旧版混战工具与练习图服务于历史回归。回放 v2 保存独立的 setup，旧历史材料使用其原版本裁判。Windows 资源计量由 isolated.py、windows_seat.py、cpu_policy.py 共同实现。

package.py 显式选择公开文件，以根目录 RULES、API、HEROES 为源，运行时副本在 ZIP 中生成。公开开发包仅含三张公开图。私有区和当前开发目录分开，开发验证与基于原提交的历史验证独立运行。历史技术报告仅描述对应版本。

原生双席在独立目录中并行建立与关闭，共享的 Windows 进程创建锁仍保护句柄继承。两席各有独立读写线程和限长输出队列。裁判按单席写入开始时刻判墙钟，按整行回复时刻读取累计周期。并发校准同步每档测量，保留全部短窗原始数据。可选的 event_admin/fleet.py 将 v5 的完整换边组离线分派给冻结节点，复用 league 的调度、事故登记和物理回放。合并后的逐局库继续由同一发布和计分程序处理。

主办方的 tools/compare_cpu.py 使用 tests/clock_probe.cpp 测量固定工作量、主动等待与定时窗口。两种算法对同一份全进程周期换算，并单列 Windows 调度切换和线程周期。该工具只读复核私有账单，不产生比赛资格。cpu_calibrate.py 是校准档生成入口，cpu_policy.py 复算门槛并校验时间证据。正式赛的单机及多机冻结均要求新版双轮记录。
