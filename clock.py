"""Display the organizer's clock.json without modifying it."""

import argparse
from datetime import datetime, timezone
import json
from math import isfinite
from pathlib import Path
import sys


def timestamp(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("时间应为带时区的 ISO 8601 字符串")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("时间必须包含时区")
    return parsed


def seconds(state, key):
    value = state[key]
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError(f"{key} 应为非负秒数")
    return value


def snapshot(state, now):
    stage, status = state["stage"], state["status"]
    if type(state["version"]) is not int or state["version"] != 1:
        raise ValueError("不支持的计时状态版本")
    if not isinstance(stage, str) or not stage.strip():
        raise ValueError("缺少比赛阶段")
    if status not in ("waiting", "running", "paused", "finished"):
        raise ValueError("无效的比赛状态")
    start, deadline = timestamp(state["start"]), timestamp(state["deadline"])
    pause, ended = timestamp(state["paused_at"]), timestamp(state["ended_at"])
    paused = seconds(state, "paused_seconds")
    extra = seconds(state, "extra_seconds")
    if (start is None) != (deadline is None) or (start and start >= deadline):
        raise ValueError("起止时间不完整或顺序错误")
    if status != "waiting" and start is None:
        raise ValueError("已开赛状态须有起止时间")
    if ((status == "paused") != (pause is not None) or (status == "finished") != (ended is not None)
            or (pause and not start <= pause <= deadline) or (ended and ended < start)):
        raise ValueError("暂停或结束时间与状态不匹配")
    used = remaining = None
    if start is not None:
        active_at = start if status == "waiting" else pause or ended or now
        used = 0 if status == "waiting" else max(0, (min(active_at, deadline) - start).total_seconds() - paused)
        remaining = (0 if status == "finished" else
                     max(0, (deadline - max(start, active_at)).total_seconds()))
    return dict(stage=stage, status=status, start=state["start"], deadline=state["deadline"],
                used_seconds=used, remaining_seconds=remaining, paused=status == "paused",
                paused_seconds=paused, extra_seconds=extra)


def duration(value):
    if value is None:
        return "待主办方发布"
    minutes, sec = divmod(int(value), 60)
    return f"{minutes} 分 {sec:02d} 秒"


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--state", type=Path, default=Path(__file__).with_name("clock.json"))
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args()
    try:
        state = snapshot(json.loads(args.state.read_text(encoding="utf-8-sig")), datetime.now(timezone.utc))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        cli.exit(2, f"无法读取主办方计时状态 · {exc}\n")
    if args.json:
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0
    states = dict(waiting="待开赛", running="进行中", paused="暂停中", finished="已结束")
    print(f"{state['stage']} · {states[state['status']]}")
    print("开始 " + (state["start"] or "待主办方发布"))
    print("截止 " + (state["deadline"] or "待主办方发布") + ("（待恢复时重新下发）" if state["paused"] else ""))
    print(f"已用 {duration(state['used_seconds'])} · 剩余 {duration(state['remaining_seconds'])}")
    print(f"暂停 {'是' if state['paused'] else '否'} · 已补时 {duration(state['extra_seconds'])}")
    print("时间以主办方计时和收卷记录为准。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
