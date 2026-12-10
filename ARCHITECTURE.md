# 维护边界

Python 物理、技能、地形与规则由 engine/ 下的 game、combat、geometry、maps、rules 模块维护。adapter.py 向通用 ai_arena 注册引擎指纹。SDK 数据由 sdk_rules.py 生成，C++ 仿真以 Python 差分回归。Game 仍可从 engine 导入。交付包保留相同的 engine 包结构，选手编译与对局入口位于 ZIP 根目录。

event_admin 管理赛前冻结、收卷、编译、换边排程和计分。league.py 提供绑定冻结身份的 SQLite 执行、动作记录和回放重建。正式入口使用 v5 赛程，按选手审计协议席号、出生位和硬件分配的完整换边；v4 读取保留原先的出生位语义；旧版混战工具与练习图服务于历史回归。回放 v2 保存独立的 setup，旧历史材料使用其原版本裁判。Windows 资源计量由 isolated.py、windows_seat.py、cpu_policy.py 共同实现。

package.py 显式选择公开文件，以根目录 RULES、API、HEROES 为源，运行时副本在 ZIP 中生成。公开开发包仅含三张公开图。私有区和当前开发目录分开，开发验证与基于原提交的历史验证独立运行。历史技术报告仅描述对应版本。
