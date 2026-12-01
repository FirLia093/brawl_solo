"""Render the capacity comparison from the actual legal-bot benchmark outputs."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COSTS = (0, 150_000, 650_000, 4_000_000)


def render():
    lines = [
        "# 第一期镜像 Solo 性能报告", "",
        "在 Intel Core i9-14900HX、Windows x64、MSVC 14.44 上运行相同移动策略，改变每步确定性整数计算量。"
        "四档分别用单路和双路跑 6 局，共 48 局。三张公开图均轮到，每组有 6,026 个逻辑步。"
        "完整运行含每席启动、CPU 记账、裁判推进、动作压缩和 SQLite 提交。", "",
        "| 每步循环数 | 并行局数 | Bot CPU ms/步 | 引擎 μs/步 | 单局墙钟 s | 建席＋清席 s/局 | 吞吐 局/s | 单席峰值提交 KiB | 六局数据库 KiB | 首局压缩回放 KiB | 故障数 |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    rates = {}
    for cost in COSTS:
        for mode in ("single","double"):
            path = ROOT / f"reports/integration/cost-{cost}-{mode}.json"
            r, = json.loads(path.read_text("utf8"))["runs"]
            p = r["summed_match_phase_seconds"]
            rates[cost,mode] = r["matches_per_second"]
            lines.append(f"| {cost:,} | {r['workers']} | {r['bot_mean_step_ms']:.3f} | "
                         f"{r['engine_us_per_step']:.1f} | {r['matches_mean_wall_s']:.2f} | "
                         f"{(p['seat_startup']+p['seat_cleanup'])/r['matches']:.2f} | {rates[cost,mode]:.3f} | "
                         f"{r['bot_peak_commit_bytes']/1024:.0f} | {r['sqlite_bytes']/1024:.0f} | "
                         f"{r['first_replay_bytes']/1024:.1f} | {sum(r['faults'].values())} |")
    lines += ["", "Bot CPU 按所有回复样本加权。引擎列只计战斗推进。建席与清席列包括进程和隔离身份的启动／释放；"
              "管道等待、观察序列化、CPU 读取、提交和压缩另列于原始记录。单局墙钟含等待，双路并行时不能取其倒数当吞吐。"
              "内存为 Bot 峰值提交内存；数据库含建表固定成本，回放大小取各批首局。", "",
              "## 十位选手的场次预算", "",
              "45 对 × 6 图 × 5 英雄 × 4 配装 × 2 边，每个完整初态为 10,800 局。换边组始终完整。"
              "下表按场次除以对应实测吞吐换算小时，保留一次较轻负载与一次较重负载的对比。", "",
              "| 场次 | 每图初态 | 15 万循环／单路 h | 400 万循环／单路 h | 400 万循环／双路 h |",
              "|---:|---:|---:|---:|---:|"]
    for n in (10800,21600,32400,64800):
        hours = [n/rates[key]/3600 for key in ((150000,"single"),(4000000,"single"),(4000000,"double"))]
        lines.append(f"| {n:,} | {n//10800} | " + " | ".join(f"{h:.1f}" for h in hours) + " |")
    lines += ["", "单路使用本机已通过的双核校准。双路为 measurement-only 的四核容量测量，尚无该并发的生产资格。"
              "固定计算步数便于归因，但六局一组无法覆盖真实程序的搜索峰值、地图时长分布、持续温控和故障重试。"
              "正式场次、并发与完赛时间仍待确认。", "",
              "原始 JSON 按 cost-循环数-single/double 命名，保留计量读取、峰值和各阶段累计秒数。"
              "[原始测量](reports/integration/) · [负载源码](integration/workload.cpp) · [基准程序](bench_referee.py)", "",
              "复现时以 /DSOLO_WORK 指定一档循环数，使用 build_native.cmd 的 --formal 编译，"
              "再执行下方命令。双路仅在已有足够合格物理核心时可使用合格模式。", "",
              "```powershell", "python -B bench_referee.py BOT.exe CALIBRATION.json OUTPUT.json --matches 6 --public-pool --configuration process:1:2",
              "```", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    (ROOT/"PERFORMANCE.md").write_text(render(), encoding="utf8")
