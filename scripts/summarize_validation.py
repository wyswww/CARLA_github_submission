"""Aggregate repeated randomized scenario runs into per-scenario statistics."""
import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path


def number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def summarize(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    grouped = defaultdict(list)
    for run in data.get("runs", []):
        grouped[run.get("scenario", "?")].append(run)

    rows = []
    for scenario, runs in sorted(grouped.items()):
        executed = [r for r in runs if r.get("scenario_executed") and not r.get("error")]
        passes = sum(bool(r.get("passed")) for r in runs)
        clean_passes = sum(bool(r.get("clean_pass")) for r in runs)
        completed = sum(bool(r.get("completed_route")) for r in runs)
        impacts = sum(int(r.get("ego_impact_count") or 0) for r in runs)
        collision_runs = sum(int(r.get("collisions", {}).get("count") or 0) > 0 for r in runs)
        collision_count = sum(int(r.get("collisions", {}).get("count") or 0) for r in runs)
        collision_types = {"pedestrian": 0, "vehicle": 0, "static": 0, "other": 0}
        for run in runs:
            for key, value in (run.get("collisions_by_type") or {}).items():
                collision_types[key] = collision_types.get(key, 0) + int(value or 0)
        red_events = sum(int(r.get("violations", {}).get("red_light", {}).get("count") or 0)
                         for r in runs)
        red_runs = sum(int(r.get("violations", {}).get("red_light", {}).get("count") or 0) > 0
                       for r in runs)
        offroad_frames = sum(int(r.get("violations", {}).get("off_road", {}).get("frames") or 0)
                             for r in runs)
        speed_frames = sum(int(r.get("violations", {}).get("speed", {}).get("frames") or 0)
                           for r in runs)
        speed_runs = sum(int(r.get("violations", {}).get("speed", {}).get("frames") or 0) > 0
                         for r in runs)
        wrong_way_frames = sum(int(r.get("violations", {}).get("wrong_way", {}).get("frames") or 0)
                               for r in runs)
        wrong_way_runs = sum(int(r.get("violations", {}).get("wrong_way", {}).get("frames") or 0) > 0
                             for r in runs)
        lane_frames = sum(int(r.get("violations", {}).get("lane_departure", {}).get("frames") or 0)
                          for r in runs)
        lane_runs = sum(int(r.get("violations", {}).get("lane_departure", {}).get("frames") or 0) > 0
                        for r in runs)
        takeover_requests = sum(int(r.get("takeover", {}).get("requests") or 0) for r in runs)
        takeover_runs = sum(int(r.get("takeover", {}).get("requests") or 0) > 0 for r in runs)
        closest = []
        ttc = []
        speeds = []
        for run in runs:
            for actor in (run.get("actors") or {}).values():
                if "closest_approach_m" in actor:
                    closest.append(number(actor["closest_approach_m"]))
                if actor.get("min_ttc_s") is not None:
                    ttc.append(number(actor["min_ttc_s"]))
            speed = run.get("ego_speed", {}).get("mean")
            if speed is not None:
                speeds.append(number(speed))
        rows.append({
            "scenario": scenario,
            "name": runs[0].get("name", scenario),
            "runs": len(runs),
            "executed": len(executed),
            "passed": passes,
            "pass_rate": round(passes / len(runs), 3) if runs else 0.0,
            "clean_passes": clean_passes,
            "clean_pass_rate": round(clean_passes / len(runs), 3) if runs else 0.0,
            "completed_route": completed,
            "completion_rate": round(completed / len(runs), 3) if runs else 0.0,
            "ego_impact_count": impacts,
            "collision_runs": collision_runs,
            "collision_count": collision_count,
            "collisions_by_type": collision_types,
            "red_light_runs": red_runs,
            "red_light_events": red_events,
            "offroad_frames": offroad_frames,
            "speed_runs": speed_runs,
            "speed_frames": speed_frames,
            "wrong_way_runs": wrong_way_runs,
            "wrong_way_frames": wrong_way_frames,
            "lane_departure_runs": lane_runs,
            "lane_departure_frames": lane_frames,
            "takeover_requests": takeover_requests,
            "takeover_runs": takeover_runs,
            "human_takeovers": 0,
            "mean_ego_speed_mps": round(statistics.mean(speeds), 2) if speeds else None,
            "min_closest_approach_m": round(min(closest), 2) if closest else None,
            "min_ttc_s": round(min(ttc), 2) if ttc else None,
        })
    return {
        "source": str(path),
        "map": data.get("map"),
        "repeats": data.get("repeats"),
        "randomize": data.get("randomize"),
        "seed": data.get("seed"),
        "scenario_count": len(rows),
        "run_count": sum(row["runs"] for row in rows),
        "passed_runs": sum(row["passed"] for row in rows),
        "clean_pass_runs": sum(row["clean_passes"] for row in rows),
        "collision_count": sum(row["collision_count"] for row in rows),
        "takeover_requests": sum(row["takeover_requests"] for row in rows),
        "human_takeovers": 0,
        "scenarios": rows,
    }


def markdown(summary):
    lines = [
        "# 20 次随机化场景验证汇总",
        "",
        f"- 来源：`{summary['source']}`",
        f"- 地图：`{summary['map']}`",
        f"- 每个场景重复：{summary['repeats']} 次；随机化：{summary['randomize']}；种子：{summary['seed']}",
        f"- 场景数：{summary['scenario_count']}；总运行：{summary['run_count']}；安全通过：{summary['passed_runs']}；无违规通过：{summary['clean_pass_runs']}",
        "",
        "| 场景 | 运行 | 执行 | 通过率 | 无违规通过 | 完成率 | 碰撞(人/车/静/其他) | 闯红灯 | 超速帧 | 逆行帧 | 不按车道帧 | 接管请求 | 最小距离 | 最小 TTC |",
        "|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary["scenarios"]:
        types = row["collisions_by_type"]
        lines.append(
            "| {name} (`{scenario}`) | {runs} | {executed} | {pass_rate:.0%} | "
            "{clean_pass_rate:.0%} | {completion_rate:.0%} | "
            "{pedestrian}/{vehicle}/{static}/{other} | {red_light_events} | "
            "{speed_frames} | {wrong_way_frames} | {lane_departure_frames} | "
            "{takeover_requests} | {min_closest_approach_m} | {min_ttc_s} |".format(
                pedestrian=types.get("pedestrian", 0), vehicle=types.get("vehicle", 0),
                static=types.get("static", 0), other=types.get("other", 0), **row))
    lines += [
        "",
        "说明：`通过率`是原来的安全通过判定；`无违规通过`还要求无红灯、超速、逆行、不按车道和越界。"
        "碰撞计数只计有效冲击。接管请求是危险事件代理，`human_takeovers=0`，"
        "因为当前没有真人驾驶员接管接口。最小距离是参与者中心距，不是车身净空。"
        "该表是一次 20 次随机化样本，不是统计显著性检验。",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--md", type=Path, default=None)
    args = parser.parse_args()
    summary = summarize(args.input)
    json_path = args.json or args.input.with_name(args.input.stem + "_summary.json")
    md_path = args.md or args.input.with_name(args.input.stem + "_summary.md")
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(markdown(summary), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nwrote {json_path}\nwrote {md_path}")


if __name__ == "__main__":
    main()