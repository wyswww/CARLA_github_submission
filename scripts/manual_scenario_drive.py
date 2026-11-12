"""Drive one scenario manually from a first-person desktop camera.

This is the Plan A expert-data path: a human drives with the keyboard, while the
scenario executor still spawns the scenario actors/triggers and records the
vehicle state and applied controls. No VR headset, wheel or pedals are used.
"""
import argparse
import csv
import json
import math
import sys
import time
from pathlib import Path

import carla

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from scenario_lib.engine import ScenarioRun          # noqa: E402
from scenario_lib.viewer import ScenarioViewer      # noqa: E402
from run_scenarios import load_specs                # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario-id", default="ped_cutin")
    parser.add_argument("--spec-dir", type=Path,
                        default=ROOT / "scenarios" / "course11_candidate")
    parser.add_argument("--port", type=int, default=2000)
    parser.add_argument("--operator", default="unknown")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    specs = load_specs({args.scenario_id}, args.spec_dir)
    if len(specs) != 1:
        raise SystemExit("scenario not found: " + args.scenario_id)
    spec = specs[0]
    client = carla.Client("127.0.0.1", args.port)
    client.set_timeout(120)
    world = client.get_world()
    run = ScenarioRun(world, spec, seed=0)
    viewer = None
    try:
        run.setup()
        viewer = ScenarioViewer(world, run.ego, spec["id"], spec.get("weather"),
                                camera=spec.get("camera"), first_person=True)
        print("Drive with WASD/arrow keys. Esc stops. Scenario:", spec["id"], flush=True)
        report = run.run(viewer=viewer, manual_control=viewer.manual_control)
    finally:
        if viewer is not None:
            viewer.close()
        run.cleanup()

    out_dir = args.out or (ROOT / "outputs" / "demonstrations" /
                           (spec["id"] + "_" + time.strftime("%Y%m%d_%H%M%S")))
    out_dir.mkdir(parents=True, exist_ok=True)
    metadata = {
        "source": "human_screen",
        "human_driven": True,
        "vr_supported": False,
        "simulation_mode": "desktop",
        "input_mode": "keyboard",
        "view_mode": "first_person_hood",
        "operator": args.operator,
        "scenario_id": spec["id"],
        "map": world.get_map().name,
        "duration_simulation_s": report.get("duration_used_s"),
        "completed_route": report.get("completed_route"),
        "collisions": report.get("collisions"),
        "violations": report.get("violations"),
        "takeover": report.get("takeover"),
    }
    (out_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Join per-tick poses with the applied keyboard controls.
    ego = run.tracks.get("ego", [])
    controls = run.manual_controls
    control_events = sum(
        1 for item in controls
        if abs(item.get("throttle", 0.0)) > 0.01
        or abs(item.get("brake", 0.0)) > 0.01
        or abs(item.get("steer", 0.0)) > 0.01
    )
    human_driven = control_events > 0
    source = "human_screen" if human_driven else "no_input_test"
    metadata["source"] = source
    metadata["human_driven"] = human_driven
    metadata["control_events"] = control_events
    (out_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (out_dir / "trajectory.csv").open("w", newline="", encoding="utf-8") as fh:
        fields = ["frame", "simulation_time", "x", "y", "z", "yaw",
                  "speed_mps", "speed_kmh", "throttle", "brake", "steer"]
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for index, pose in enumerate(ego):
            control = controls[index] if index < len(controls) else {}
            velocity = pose.get("vel") or [0, 0, 0]
            speed = (velocity[0] ** 2 + velocity[1] ** 2 + velocity[2] ** 2) ** 0.5
            writer.writerow({
                "frame": index,
                "simulation_time": round(index * run.dt, 3),
                "x": round(pose["pos"][0], 3),
                "y": round(pose["pos"][1], 3),
                "z": round(pose["pos"][2], 3),
                "yaw": round(math.degrees(math.atan2(velocity[1], velocity[0])), 3) if velocity[0] or velocity[1] else 0.0,
                "speed_mps": round(speed, 3),
                "speed_kmh": round(speed * 3.6, 3),
                "throttle": control.get("throttle", ""),
                "brake": control.get("brake", ""),
                "steer": control.get("steer", ""),
            })
    print("Saved:", out_dir, flush=True)
    print(json.dumps({"samples": len(ego), "controls": len(controls),
                      "completed_route": report.get("completed_route")},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()