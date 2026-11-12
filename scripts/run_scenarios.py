"""Run scenario specs from the library against a CARLA server.

Usage
-----
  python scripts/run_scenarios.py --scenarios ped_cutin,lead_brake
  python scripts/run_scenarios.py --all --repeat 2

Results are written to outputs/scenarios/<timestamp>.json plus a per-scenario
file, and the process exit code is 0 only if every run completed its route
without an ego impact.

The server must already be running (scripts/run_scenarios.ps1 starts one).
"""
import argparse
import copy
import json
import random
import sys
import time
from pathlib import Path

import carla

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from scenario_lib import spec as spec_mod          # noqa: E402
from scenario_lib.engine import ScenarioRun        # noqa: E402

SPEC_DIR = ROOT / "scenarios" / "weigongcun"
OUT_DIR = ROOT / "outputs" / "scenarios"


def connect(port=2010, timeout_s=900):
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            client = carla.Client("127.0.0.1", port)
            client.set_timeout(5)
            return client, client.get_world()
        except (RuntimeError, UnicodeError):
            if time.monotonic() > deadline:
                raise
            time.sleep(5)


def load_specs(names, spec_dir=SPEC_DIR):
    specs = []
    for path in sorted(spec_dir.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if names is None or raw.get("id") in names:
            raw.setdefault("id", path.stem)
            specs.append(spec_mod.load(raw))
    missing = (names or set()) - {s["id"] for s in specs}
    if missing:
        raise SystemExit("unknown scenario(s): " + ", ".join(sorted(missing)))
    if not specs:
        raise SystemExit("no scenarios found in " + str(spec_dir))
    return specs


def _sample(rng, value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return rng.uniform(float(value[0]), float(value[1]))
    return value


def _apply_category_parameters(out, rng, values):
    """Apply the category-specific ranges declared in the scenario JSON."""
    params = out.get("parameters") or {}

    for key, spec in (params.get("weather") or {}).items():
        out.setdefault("weather", {})[key] = round(_sample(rng, spec), 3)
        values["weather_" + key] = out["weather"][key]

    for key, spec in (params.get("camera") or {}).items():
        out.setdefault("camera", {})[key] = round(_sample(rng, spec), 3)
        values["camera_" + key] = out["camera"][key]

    pedestrian = params.get("pedestrian")
    if pedestrian:
        role = pedestrian.get("role", "pedestrian")
        for actor in out.get("actors", []):
            if actor.get("role") != role:
                continue
            for key in ("x", "y"):
                if key + "_range" in pedestrian:
                    actor["spawn"][key] = round(
                        _sample(rng, pedestrian[key + "_range"]), 3)
                    values[f"pedestrian_{key}"] = actor["spawn"][key]
            for behavior in actor.get("behaviors", []):
                trigger = behavior.get("trigger", {})
                if trigger.get("type") == "ego_within" and "distance_m" in pedestrian:
                    trigger["distance_m"] = round(
                        _sample(rng, pedestrian["distance_m"]), 3)
                    values["pedestrian_trigger_distance_m"] = trigger["distance_m"]
                action = behavior.get("action", {})
                if action.get("type") == "walk_to" and "speed" in pedestrian:
                    action["speed"] = round(_sample(rng, pedestrian["speed"]), 3)
                    values["pedestrian_speed"] = action["speed"]

    occluder = params.get("occluder")
    if occluder:
        for actor in out.get("actors", []):
            if actor.get("role") == occluder.get("role", "occluder"):
                for key in ("x", "y"):
                    if key + "_range" in occluder:
                        actor["spawn"][key] = round(
                            _sample(rng, occluder[key + "_range"]), 3)
                        values[f"occluder_{key}"] = actor["spawn"][key]

    lead = params.get("lead_brake")
    if lead:
        for actor in out.get("actors", []):
            if actor.get("role") != lead.get("role", "lead"):
                continue
            if "gap_m" in lead:
                gap = _sample(rng, lead["gap_m"])
                actor["spawn"]["y"] = round(-248.0 - gap, 3)
                values["lead_gap_m"] = round(gap, 3)
            behaviors = actor.get("behaviors", [])
            for index, behavior in enumerate(behaviors):
                action = behavior.get("action", {})
                if action.get("type") != "vehicle_control":
                    continue
                if index == 0 and "throttle" in lead:
                    action["throttle"] = round(_sample(rng, lead["throttle"]), 3)
                    values["lead_throttle"] = action["throttle"]
                    if "target_speed_mps" in lead:
                        action["target_speed_mps"] = round(
                            _sample(rng, lead["target_speed_mps"]), 3)
                        values["lead_target_speed_mps"] = action["target_speed_mps"]
                elif index == 1:
                    if "deceleration_mps2" in lead:
                        action["deceleration_mps2"] = round(
                            _sample(rng, lead["deceleration_mps2"]), 3)
                        values["lead_deceleration_mps2"] = action["deceleration_mps2"]
                    if "brake" in lead:
                        action["brake"] = round(_sample(rng, lead["brake"]), 3)
                        values["lead_brake"] = action["brake"]
                    if "brake_delay" in lead:
                        behavior["trigger"]["t"] = round(
                            max(0.1, behavior["trigger"]["t"]
                                + _sample(rng, lead["brake_delay"])), 3)
                        values["lead_brake_t"] = behavior["trigger"]["t"]
                elif index == 2 and "restart_throttle" in lead:
                    action["throttle"] = round(
                        _sample(rng, lead["restart_throttle"]), 3)
                    values["lead_restart_throttle"] = action["throttle"]
                    if "target_speed_mps" in lead:
                        action["target_speed_mps"] = round(
                            _sample(rng, lead["target_speed_mps"]), 3)
                        values["lead_restart_speed_mps"] = action["target_speed_mps"]

    oncoming = params.get("oncoming")
    if oncoming:
        for actor in out.get("actors", []):
            if actor.get("role") != oncoming.get("role", "oncoming"):
                continue
            if "y_range" in oncoming:
                actor["spawn"]["y"] = round(_sample(rng, oncoming["y_range"]), 3)
                values["oncoming_y"] = actor["spawn"]["y"]
            if "intrusion_m" in oncoming:
                actor["spawn"]["x"] = round(
                    300.0 + _sample(rng, oncoming["intrusion_m"]), 3)
                values["oncoming_intrusion_m"] = round(
                    actor["spawn"]["x"] - 300.0, 3)
            for index, behavior in enumerate(actor.get("behaviors", [])):
                action = behavior.get("action", {})
                if action.get("type") != "vehicle_control":
                    continue
                if index == 0:
                    if "throttle" in oncoming:
                        action["throttle"] = round(_sample(rng, oncoming["throttle"]), 3)
                        values["oncoming_throttle"] = action["throttle"]
                    if "steer" in oncoming:
                        action["steer"] = round(_sample(rng, oncoming["steer"]), 3)
                        values["oncoming_steer"] = action["steer"]
                    if "intrusion_m" in oncoming:
                        action["intrusion_m"] = values["oncoming_intrusion_m"]
                elif index == 1 and "recover_steer" in oncoming:
                    action["steer"] = round(_sample(rng, oncoming["recover_steer"]), 3)
                    values["oncoming_recover_steer"] = action["steer"]
                elif index == 2 and "duration_s" in oncoming:
                    duration = _sample(rng, oncoming["duration_s"])
                    behavior["trigger"]["t"] = round(1.0 + duration, 3)
                    values["oncoming_duration_s"] = round(duration, 3)
                elif index == 2 and "brake_t" in oncoming:
                    behavior["trigger"]["t"] = round(
                        _sample(rng, oncoming["brake_t"]), 3)
                    values["oncoming_brake_t"] = behavior["trigger"]["t"]

    worksite = out.get("worksite")
    worksite_params = params.get("worksite") or {}
    if worksite:
        if "closed_lanes" in worksite_params:
            worksite["closed_lanes"] = int(round(
                _sample(rng, worksite_params["closed_lanes"])))
            values["closed_lanes"] = worksite["closed_lanes"]
        if "zone_length_m" in worksite_params:
            worksite["zone_length_m"] = round(
                _sample(rng, worksite_params["zone_length_m"]), 2)
            values["zone_length_m"] = worksite["zone_length_m"]

    if "ego_turn_delay_s" in params:
        out["ego"]["turn_delay_s"] = round(
            _sample(rng, params["ego_turn_delay_s"]), 3)
        values["ego_turn_delay_s"] = out["ego"]["turn_delay_s"]

    traffic_throttle = params.get("traffic_throttle")
    if traffic_throttle:
        for approach in out.get("traffic", {}).get("approaches", []):
            if "throttle" in traffic_throttle and "throttle" in approach:
                approach["throttle"] = round(
                    _sample(rng, traffic_throttle["throttle"]), 3)
                values["traffic_throttle"] = approach["throttle"]


def randomize_spec(spec, rng):
    """Apply small, reproducible perturbations to one loaded scenario."""
    out = copy.deepcopy(spec)
    values = {
        "ego_speed_factor": round(rng.uniform(0.90, 1.10), 3),
        "event_delay": round(rng.uniform(-0.5, 0.5), 3),
        "pedestrian_speed_factor": round(rng.uniform(0.90, 1.15), 3),
        "vehicle_throttle_factor": round(rng.uniform(0.90, 1.10), 3),
    }
    out["ego"]["target_speed"] = round(
        max(1.0, out["ego"]["target_speed"] * values["ego_speed_factor"]), 3)
    # Slower randomized target speeds need proportionally more simulated time;
    # otherwise a safety-passing run is mislabelled as an incomplete route.
    out["duration_s"] = round(
        max(float(out.get("duration_s", 25.0)),
            float(out.get("duration_s", 25.0)) / max(0.85, values["ego_speed_factor"]) + 3.0), 2)
    values["duration_s"] = out["duration_s"]
    for actor in out.get("actors", []):
        for behavior in actor.get("behaviors", []):
            trigger = behavior.get("trigger", {})
            if trigger.get("type") == "time" and trigger.get("t", 0) > 0:
                trigger["t"] = round(max(0.0, trigger["t"] + values["event_delay"]), 3)
            elif trigger.get("type") == "ego_within" and "distance_m" in trigger:
                trigger["distance_m"] = round(
                    max(5.0, trigger["distance_m"] * rng.uniform(0.90, 1.10)), 3)
            action = behavior.get("action", {})
            if action.get("type") == "walk_to" and "speed" in action:
                action["speed"] = round(
                    max(0.2, action["speed"] * values["pedestrian_speed_factor"]), 3)
            if action.get("type") == "vehicle_control" and action.get("throttle", 0) > 0:
                action["throttle"] = round(
                    min(1.0, action["throttle"] * values["vehicle_throttle_factor"]), 3)
    traffic = out.get("traffic")
    if traffic:
        count_range = traffic.get("vehicle_count_range") or [2, 4]
        approaches = traffic.get("approaches") or []
        limit = max(1, min(int(count_range[1]), 4))
        count = int(round(rng.uniform(int(count_range[0]), limit)))
        count = max(1, min(count, limit))
        gap_range = traffic.get("arrival_gap_range") or [0.2, 1.6]
        gap = round(rng.uniform(float(gap_range[0]), float(gap_range[1])), 3)
        traffic["vehicle_count"] = count
        traffic["arrival_gap_s"] = gap
        values["traffic_vehicle_count"] = count
        values["arrival_gap_s"] = gap
    _apply_category_parameters(out, rng, values)
    out["scenic_sample"] = values
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenarios", default=None,
                        help="comma separated ids; omit with --all")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--extreme", action="store_true",
                        help="run the 11 extreme scenarios, excluding smoke_ego")
    parser.add_argument("--require-execution", action="store_true",
                        help="exit successfully when every scenario ran and all actions fired; safety remains reported separately")
    parser.add_argument("--watch", action="store_true", help="open a real-time following camera window for one scenario")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--randomize", action="store_true",
                        help="perturb target speed, event time, pedestrian speed and throttle per repeat")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--port", type=int, default=2010)
    parser.add_argument("--out", default=None)
    parser.add_argument("--spec-dir", type=Path, default=SPEC_DIR,
                        help="directory containing the selected scenario JSON files")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.extreme and (args.all or args.scenarios):
        parser.error("--extreme cannot be combined with --all or --scenarios")

    names = None if args.all or not args.scenarios else set(args.scenarios.split(","))
    specs = load_specs(names, args.spec_dir)
    if args.extreme:
        specs = [spec for spec in specs if spec["id"] != "smoke_ego"]
        if len(specs) != 11:
            raise SystemExit(f"expected 11 extreme scenarios, found {len(specs)}")
    if args.watch and (len(specs) != 1 or args.repeat != 1):
        parser.error("--watch requires exactly one scenario and --repeat 1")

    client, world = connect(port=args.port)
    client.set_timeout(120)
    map_name = world.get_map().name
    previous = world.get_settings()
    settings = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = 0.05
    world.apply_settings(settings)

    runs = []
    try:
        for spec in specs:
            if spec["map"] not in map_name:
                runs.append({"scenario": spec["id"], "error":
                             f"map mismatch: server is {map_name}, spec wants {spec['map']}"})
                continue
            for repeat in range(args.repeat):
                run_spec = (randomize_spec(spec, random.Random(args.seed + repeat))
                            if args.randomize else spec)
                run = ScenarioRun(world, run_spec, seed=repeat)
                viewer = None
                try:
                    run.setup()
                    if args.watch:
                        from scenario_lib.viewer import ScenarioViewer
                        viewer = ScenarioViewer(world, run.ego, spec['id'], spec.get('weather'),
                                                camera=spec.get('camera'))
                    report = run.run(viewer=viewer)
                    if viewer:
                        report['camera_frames_displayed'] = viewer.frames_displayed
                        report['depth_fog_frames_displayed'] = viewer.fogged_frames
                        if not viewer.frames_displayed:
                            report['scenario_executed'] = False
                            report['error'] = 'No RGB frames reached the viewing window'
                        elif viewer.depth_camera and not viewer.fogged_frames:
                            report['scenario_executed'] = False
                            report['error'] = 'No synchronized RGB and depth frames reached the viewing window'
                except Exception as exc:
                    import traceback
                    report = {"scenario": spec["id"], "error": traceback.format_exc()}
                finally:
                    if viewer:
                        viewer.close()
                    run.cleanup()
                    for _ in range(5):
                        world.tick()
                report["repeat"] = repeat
                runs.append(report)
                print(json.dumps({k: report.get(k) for k in
                                  ("scenario", "passed", "completed_route",
                                   "ego_impact_count", "error")},
                                 ensure_ascii=False), flush=True)
    finally:
        world.apply_settings(previous)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    executed = [r for r in runs if r.get("scenario_executed") and not r.get("error")]
    payload = {"map": map_name, "repeats": args.repeat,
               "randomize": bool(args.randomize), "seed": args.seed,
               "execution_count": len(executed), "safety_pass_count": sum(bool(r.get("passed")) for r in runs),
               "generated_at": stamp, "runs": runs}
    target = Path(args.out) if args.out else OUT_DIR / f"runs_{stamp}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    ok = [r for r in runs if r.get("passed")]
    print(f"\n{len(ok)}/{len(runs)} runs passed -> {target}", flush=True)
    print(f"{len(executed)}/{len(runs)} scenarios executed with every scripted action fired", flush=True)
    if args.watch and len(runs) == 1 and runs[0].get('viewer_closed'):
        print('Viewing stopped by user; this run is incomplete.', flush=True)
        return 0
    return 0 if len(executed if args.require_execution else ok) == len(runs) else 1


if __name__ == "__main__":
    sys.exit(main())
