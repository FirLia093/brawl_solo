"""Render a human-readable leaderboard and hero cards from league.py score JSON."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from legacy.diagnostics import indicators
from hero_catalog import HERO_CATALOG


def render(report):
    rows = report["standings"]
    demo = report["profile"] == "demo"
    solo = report["profile"] == "solo"
    labels = {p: f"演练席 {i+1:02}" if demo else p for i, p in enumerate(sorted(r["name"] for r in rows))}
    format_note = "六张镜像决斗图与五位英雄等权。" if solo else "镜像决斗与荒野生存各占 50%，每个项目内五位英雄等权。"
    lines = ["# AI 乱斗 · " + ("陪练成绩单示例" if demo else "第一期个人成绩单"), "",
             f"有效场次 {report['games']:,}。{format_note}", ""]
    if demo:
        lines += ["本表使用代号展示小规模演练。每项只取一张练习图和一套配装，所有成绩均来自陪练程序。", ""]
    survival_header = "" if solo else " 生存 |"
    survival_rule = "" if solo else "---:|"
    lines += [f"| 名次 | 选手 | 决斗 |{survival_header} 综合 | 故障记录 |",
              f"|---:|---|---:|{survival_rule}---:|---:|"]
    for r in rows:
        survival = "" if solo else f" {r['survival']:.2f} |"
        lines.append(f"| {r['rank']} | {labels[r['name']]} | {r['duel']:.2f} |{survival} {r['total']:.2f} | {r['faults']} |")
    if report.get("adjacent"):
        lines += ["", "## 相邻名次的差距", "",
                  "| 选手 | 领先分 | 按地图重抽样的 95% 区间 | 逐张去图后的分差范围 |", "|---|---:|---|---|"]
        for entry in report["adjacent"]:
            a, b = entry["pair"]
            gaps = [s["totals"][a]-s["totals"][b] for s in report["leave_one_map_out"]]
            lo, hi = entry["map_bootstrap95"]
            lines.append(f"| {a} / {b} | {entry['difference']:.2f} | {lo:.2f} 至 {hi:.2f} | {min(gaps):.2f} 至 {max(gaps):.2f} |")
    counters = defaultdict(Counter)
    for entry in report["performance"]:
        counters[entry["player"], entry["hero"]].update(entry["counters"])

    def rate(metric, percent=False):
        v, den = metric["value"], metric["denominator"]
        if v is None:
            return "无样本"
        return (f"{v:.1%}" if percent else f"{v:.1f}") + f"（{den:g}）"

    for r in rows:
        lines += ["", "## " + labels[r["name"]], "",
                  "操作指标括号内依次为普攻次数、交火步数、预测到的可见来袭次数。", "",
                  f"| 英雄 | 决斗 / 局数 |{'' if solo else ' 生存 / 局数 |'} 综合 | 地图区间 | 每发有效伤害 | 交火空弹率 | 可见来袭受击率 |",
                  f"|---|---:|{survival_rule}---:|---|---:|---:|---:|"]
        for i, card in enumerate(r["heroes"]):
            stats = indicators(counters[r["name"], card["hero"]], 2, i, 0)
            h = HERO_CATALOG[i]["hero_name"]
            ci = card.get("map_bootstrap95")
            interval = f"{ci[0]:.2f} 至 {ci[1]:.2f}" if ci else "练习图样本不足"
            survival = "" if solo else f" {card['survival']:.2f} / {card['games']['5']} |"
            lines.append(f"| {h} | {card['duel']:.2f} / {card['games']['2']} |{survival} {card['total']:.2f} | {interval} | {rate(stats['damage_per_attack'])} | {rate(stats['empty_ammo_in_combat'],True)} | {rate(stats['visible_threat_hit_rate'],True)} |")
    lines += ["", "## 镜像交手记录", "", "| 选手 | 对手 | 胜 | 平 | 负 |", "|---|---|---:|---:|---:|"]
    for d in sorted(report["duel_head_to_head"], key=lambda e: (e["player"],e["opponent"])):
        a,b = d["player"],d["opponent"]
        if a < b:
            counts = Counter({float(k):v for k,v in d["counts"].items()})
            lines.append(f"| {labels[a]} | {labels[b]} | {counts[100]} | {counts[50]} | {counts[0]} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    with args.output.open("x", encoding="utf-8") as out:
        out.write(render(json.loads(args.report.read_text(encoding="utf-8"))))
