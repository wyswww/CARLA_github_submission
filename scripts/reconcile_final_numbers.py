"""Recompute every headline number from rule_20.json and compare it with the
stored summary, so report and slide figures cannot drift apart again.

Usage:
    python scripts/reconcile_final_numbers.py            # markdown table + check
    python scripts/reconcile_final_numbers.py --json     # canonical JSON on stdout

The canonical dataset is ``data/rule_20.json`` (2026-11-09 rerun, seed 2026,
20 repeats, 11 scenarios).  ``algorithm_20.json``, ``course11_final_20.json``
and the 163/165 numbers quoted in older reports are *different runs*; they must
be labelled as history and never quoted as the result.

Exit code 0 when the recomputation matches ``rule_20_summary.json``, 1 when not.
The script only reads and prints; it never writes, so it works under any
sandbox that allows reading the data directory.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_RUNS = REPO / "data" / "rule_20.json"
DEFAULT_SUMMARY = REPO / "data" / "rule_20_summary.json"


def _rate(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def recompute(doc: dict) -> dict:
    runs = doc["runs"]
    total = len(runs)
    per: "OrderedDict[str, dict]" = OrderedDict()

    for r in runs:
        sid = r["scenario"]
        s = per.setdefault(
            sid,
            {
                "scenario": sid,
                "name": r.get("name"),
                "runs": 0,
                "executed": 0,
                "passed": 0,
                "clean_passes": 0,
                "completed_route": 0,
                "ego_impact_count": 0,
                "ego_collision_runs": 0,
                "collision_runs": 0,
                "collision_count": 0,
                "collisions_by_type": {"pedestrian": 0, "vehicle": 0, "static": 0, "other": 0},
                "red_light_runs": 0,
                "red_light_events": 0,
                "offroad_runs": 0,
                "offroad_frames": 0,
                "speed_runs": 0,
                "speed_frames": 0,
                "wrong_way_runs": 0,
                "wrong_way_frames": 0,
                "lane_departure_runs": 0,
                "lane_departure_frames": 0,
                "takeover_requests": 0,
                "takeover_runs": 0,
                "human_takeovers": 0,
                "mean_ego_speed_mps": 0.0,
                "_speed_sum": 0.0,
                "min_closest_approach_m": None,
                "min_ttc_s": None,
            },
        )
        col = r.get("collisions") or {}
        viol = r.get("violations") or {}
        tk = r.get("takeover") or {}
        ego_imp = int(r.get("ego_impact_count") or 0)
        col_n = int(col.get("count") or 0)
        rl = int((viol.get("red_light") or {}).get("count") or 0)
        off = int((viol.get("off_road") or {}).get("frames") or 0)
        spd = int((viol.get("speed") or {}).get("frames") or 0)
        ww = int((viol.get("wrong_way") or {}).get("frames") or 0)
        ld = int((viol.get("lane_departure") or {}).get("frames") or 0)
        req = int(tk.get("requests") or 0)

        s["runs"] += 1
        s["executed"] += bool(r.get("scenario_executed"))
        s["passed"] += bool(r.get("passed"))
        s["clean_passes"] += bool(r.get("clean_pass"))
        s["completed_route"] += bool(r.get("completed_route"))
        s["ego_impact_count"] += ego_imp
        s["ego_collision_runs"] += ego_imp > 0
        s["collision_runs"] += col_n > 0
        s["collision_count"] += col_n
        for k, v in (r.get("collisions_by_type") or {}).items():
            s["collisions_by_type"][k] = s["collisions_by_type"].get(k, 0) + int(v or 0)
        s["red_light_runs"] += rl > 0
        s["red_light_events"] += rl
        s["offroad_runs"] += off > 0
        s["offroad_frames"] += off
        s["speed_runs"] += spd > 0
        s["speed_frames"] += spd
        s["wrong_way_runs"] += ww > 0
        s["wrong_way_frames"] += ww
        s["lane_departure_runs"] += ld > 0
        s["lane_departure_frames"] += ld
        s["takeover_requests"] += req
        s["takeover_runs"] += req > 0
        s["human_takeovers"] += int(tk.get("human_takeovers") or 0)
        s["_speed_sum"] += float((r.get("ego_speed") or {}).get("mean") or 0.0)

    tot = {
        "executed_runs": 0,
        "actions_fired": 0,
        "actions_expected": 0,
        "passed_runs": 0,
        "clean_pass_runs": 0,
        "completed_route_runs": 0,
        "ego_collision_runs": 0,
        "ego_impact_events": 0,
        "collision_runs": 0,
        "collision_events": 0,
        "red_light_runs": 0,
        "red_light_events": 0,
        "offroad_runs": 0,
        "speed_runs": 0,
        "wrong_way_runs": 0,
        "lane_departure_runs": 0,
        "takeover_requests": 0,
        "takeover_runs": 0,
        "human_takeovers": 0,
    }
    by_type = {"pedestrian": 0, "vehicle": 0, "static": 0, "other": 0}
    for r in runs:
        col = r.get("collisions") or {}
        viol = r.get("violations") or {}
        tk = r.get("takeover") or {}
        tot["executed_runs"] += bool(r.get("scenario_executed"))
        tot["actions_fired"] += int(r.get("actions_fired") or 0)
        tot["actions_expected"] += int(r.get("actions_expected") or 0)
        tot["passed_runs"] += bool(r.get("passed"))
        tot["clean_pass_runs"] += bool(r.get("clean_pass"))
        tot["completed_route_runs"] += bool(r.get("completed_route"))
        tot["ego_collision_runs"] += int(r.get("ego_impact_count") or 0) > 0
        tot["ego_impact_events"] += int(r.get("ego_impact_count") or 0)
        tot["collision_runs"] += int(col.get("count") or 0) > 0
        tot["collision_events"] += int(col.get("count") or 0)
        tot["red_light_runs"] += int((viol.get("red_light") or {}).get("count") or 0) > 0
        tot["red_light_events"] += int((viol.get("red_light") or {}).get("count") or 0)
        tot["offroad_runs"] += int((viol.get("off_road") or {}).get("frames") or 0) > 0
        tot["speed_runs"] += int((viol.get("speed") or {}).get("frames") or 0) > 0
        tot["wrong_way_runs"] += int((viol.get("wrong_way") or {}).get("frames") or 0) > 0
        tot["lane_departure_runs"] += int((viol.get("lane_departure") or {}).get("frames") or 0) > 0
        tot["takeover_requests"] += int(tk.get("requests") or 0)
        tot["takeover_runs"] += int(tk.get("requests") or 0) > 0
        tot["human_takeovers"] += int(tk.get("human_takeovers") or 0)
        for k, v in (r.get("collisions_by_type") or {}).items():
            by_type[k] = by_type.get(k, 0) + int(v or 0)

    scenarios = []
    for s in per.values():
        s["pass_rate"] = _rate(s["passed"], s["runs"])
        s["clean_pass_rate"] = _rate(s["clean_passes"], s["runs"])
        s["collision_rate"] = _rate(s["ego_collision_runs"], s["runs"])
        s["completion_rate"] = _rate(s["completed_route"], s["runs"])
        s["mean_ego_speed_mps"] = round(s["_speed_sum"] / s["runs"], 2) if s["runs"] else 0.0
        s.pop("_speed_sum", None)
        scenarios.append(s)

    return {
        "canonical_source": "data/rule_20.json",
        "source_generated_at": doc.get("generated_at"),
        "map": doc.get("map"),
        "seed": doc.get("seed"),
        "repeats": doc.get("repeats"),
        "randomize": doc.get("randomize"),
        "scenario_count": len(scenarios),
        "scenario_order": [s["scenario"] for s in scenarios],
        "run_count": total,
        **tot,
        "pass_rate": _rate(tot["passed_runs"], total),
        "clean_pass_rate": _rate(tot["clean_pass_runs"], total),
        "ego_collision_rate": _rate(tot["ego_collision_runs"], total),
        "completion_rate": _rate(tot["completed_route_runs"], total),
        "collisions_by_type": by_type,
        "per_scenario": scenarios,
    }


SUMMARY_ALIASES = {
    # summary field -> recomputed field
    "collision_count": "collision_events",
}


def compare(numbers: dict, summary: dict) -> list[str]:
    problems = []
    for key, stored in summary.items():
        if key in ("scenarios", "source", "map", "repeats", "randomize", "seed"):
            continue
        mine = numbers.get(SUMMARY_ALIASES.get(key, key))
        if isinstance(stored, (int, float)) and isinstance(mine, (int, float)):
            if stored != mine:
                problems.append(f"{key}: recomputed={mine} summary={stored}")
    by_id = {s["scenario"]: s for s in numbers["per_scenario"]}
    for s in summary.get("scenarios", []):
        sid = s["scenario"]
        mine = by_id.get(sid)
        if mine is None:
            problems.append(f"{sid}: missing from runs")
            continue
        for key, stored in s.items():
            if key in ("scenario", "name"):
                continue
            mine_v = mine.get(SUMMARY_ALIASES.get(key, key))
            if isinstance(stored, (int, float)) and isinstance(mine_v, (int, float)):
                if stored != mine_v:
                    problems.append(f"{sid}.{key}: recomputed={mine_v} summary={stored}")
    return problems


def markdown(numbers: dict) -> str:
    n = numbers["run_count"]
    out = [
        f"权威数据 {numbers['canonical_source']}（生成于 {numbers['source_generated_at']}），"
        f"{numbers['scenario_count']} 个场景 × {numbers['repeats']} 次，种子 {numbers['seed']}。",
        "",
        "| 场景 | 运行 | 执行 | 安全通过 | 通过率 | 无违规通过 | 自车碰撞运行 | 自车碰撞事件 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in numbers["per_scenario"]:
        out.append(
            f"| `{s['scenario']}` | {s['runs']} | {s['executed']} | {s['passed']} | "
            f"{s['pass_rate']*100:.1f}% | {s['clean_passes']} | {s['ego_collision_runs']} | "
            f"{s['ego_impact_count']} |"
        )
    b = numbers["collisions_by_type"]
    out += [
        "",
        "| 指标 | 结果 |",
        "|---|---:|",
        f"| 动作触发 | {numbers['actions_fired']}/{numbers['actions_expected']} |",
        f"| 安全通过 | {numbers['passed_runs']}/{n}（{numbers['pass_rate']*100:.1f}%） |",
        f"| 无违规通过 | {numbers['clean_pass_runs']}/{n}（{numbers['clean_pass_rate']*100:.1f}%） |",
        f"| 自车碰撞运行 | {numbers['ego_collision_runs']}/{n}"
        f"（{numbers['ego_collision_rate']*100:.1f}%） |",
        f"| 自车碰撞事件 | {numbers['ego_impact_events']} |",
        f"| 碰撞类型 行人/车辆/静态/其他 | {b['pedestrian']}/{b['vehicle']}/{b['static']}/{b['other']} |",
        f"| 闯红灯 运行/事件 | {numbers['red_light_runs']} / {numbers['red_light_events']} |",
        f"| 超速运行 | {numbers['speed_runs']} |",
        f"| 逆行运行 | {numbers['wrong_way_runs']} |",
        f"| 不按车道运行 | {numbers['lane_departure_runs']} |",
        f"| 驶出道路运行 | {numbers['offroad_runs']} |",
        f"| 接管请求 次数/涉及运行 | {numbers['takeover_requests']} / {numbers['takeover_runs']} |",
        f"| 真人接管 | {numbers['human_takeovers']}（无接口） |",
    ]
    return "\n".join(out)


def slim(numbers: dict) -> dict:
    """Only the fields report and slides are allowed to quote.

    Everything else (frames, mean speed, min TTC, route completion) stays
    derivable from rule_20.json and never gets copied by hand.
    """
    keep_totals = (
        "canonical_source",
        "source_generated_at",
        "seed",
        "repeats",
        "randomize",
        "scenario_count",
        "run_count",
        "executed_runs",
        "actions_fired",
        "actions_expected",
        "passed_runs",
        "pass_rate",
        "clean_pass_runs",
        "clean_pass_rate",
        "ego_collision_runs",
        "ego_collision_rate",
        "ego_impact_events",
        "collisions_by_type",
        "red_light_runs",
        "red_light_events",
        "speed_runs",
        "wrong_way_runs",
        "lane_departure_runs",
        "offroad_runs",
        "takeover_requests",
        "takeover_runs",
        "human_takeovers",
    )
    out = {k: numbers[k] for k in keep_totals}
    out["note"] = (
        "Quote only these numbers. Regenerate with "
        "`python scripts/reconcile_final_numbers.py --canonical`."
    )
    out["per_scenario"] = [
        {
            "scenario": s["scenario"],
            "name": s["name"],
            "runs": s["runs"],
            "executed": s["executed"],
            "passed": s["passed"],
            "pass_rate": s["pass_rate"],
            "clean_passes": s["clean_passes"],
            "ego_collision_runs": s["ego_collision_runs"],
            "ego_impact_count": s["ego_impact_count"],
            "collision_count": s["collision_count"],
            "collisions_by_type": s["collisions_by_type"],
        }
        for s in numbers["per_scenario"]
    ]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default=str(DEFAULT_RUNS))
    ap.add_argument("--summary", default=str(DEFAULT_SUMMARY))
    ap.add_argument("--json", action="store_true", help="print the full JSON instead of a table")
    ap.add_argument(
        "--canonical",
        action="store_true",
        help="print the slim JSON that report/PPT may quote (goes to data/final_numbers.json)",
    )
    ap.add_argument("--no-check", action="store_true")
    args = ap.parse_args()

    doc = json.loads(Path(args.runs).read_text(encoding="utf-8"))
    numbers = recompute(doc)

    if args.canonical:
        print(json.dumps(slim(numbers), ensure_ascii=False, indent=2))
        return 0
    if args.json:
        print(json.dumps(numbers, ensure_ascii=False, indent=2))
        return 0

    print(markdown(numbers))
    if args.no_check:
        return 0
    summary_path = Path(args.summary)
    if not summary_path.exists():
        print(f"\n（未找到 {summary_path.name}，跳过对账）")
        return 0
    problems = compare(numbers, json.loads(summary_path.read_text(encoding="utf-8")))
    print()
    if problems:
        print(f"与 {summary_path.name} 不一致的字段：")
        for p in problems:
            print("  -", p)
        return 1
    print(f"与 {summary_path.name} 完全一致。")
    return 0


if __name__ == "__main__":
    sys.exit(main())