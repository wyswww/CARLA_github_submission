"""Record paired dual-view clips of one scenario run for the evaluation study.

Each run is rendered twice at the same simulated instant:
  fp  第一人称车头视角 (x=+2.8 m, z=1.6 m, pitch -6 deg)
  tp  第三人称跟随视角 (x=-6.5 m, z=3.2 m, pitch -12 deg)

The CARLA server must already be running on the custom map, exactly like
``scripts/run_scenarios.ps1`` does it.  This script only records; trimming,
pairing and counterbalancing happen in ``build_trials.py``.

Usage
-----
  # one scenario, one seed
  python scripts/efficiency/record_clips.py --scenario ped_cutin --seed 11

  # a batch, four seeds per scenario
  python scripts/efficiency/record_clips.py --scenario multi_vehicle_interaction,signals_off \
      --seeds 11,12,13,14 --out outputs/efficiency/clips_raw

Output layout
-------------
  <out>/<scenario>_s<seed>/clip.json
  <out>/<scenario>_s<seed>/fp/000000.jpg ...
  <out>/<scenario>_s<seed>/tp/000000.jpg ...

``clip.json`` keeps the ground truth the study needs: whether the run was
defective (ego impact, red-light crossing, off-road, wrong way, lane departure)
and the simulated time at which the scenario action fired, which is the
"event onset" the participant reaction time is measured from.

Storage: 640x360, 10 fps, JPEG q=80 -> roughly 1 MB per second of simulation
for both views together.  A 25 s run is about 30 MB.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "efficiency"))

import carla  # noqa: E402

from run_scenarios import connect, load_specs, randomize_spec  # noqa: E402
from scenario_lib.engine import ScenarioRun  # noqa: E402

VIEWS = {
    "fp": carla.Transform(carla.Location(x=2.8, z=1.6), carla.Rotation(pitch=-6)),
    "tp": carla.Transform(carla.Location(x=-6.5, z=3.2), carla.Rotation(pitch=-12)),
}

DEFECT_RULES = (
    ("ego_collision", lambda r: r["ego_impact_count"] > 0),
    ("red_light", lambda r: r["violations"]["red_light"]["count"] > 0),
    ("off_road", lambda r: r["violations"]["off_road"]["frames"] > 0),
    ("wrong_way", lambda r: r["violations"]["wrong_way"]["frames"] > 0),
    ("lane_departure", lambda r: r["violations"]["lane_departure"]["frames"] > 0),
)


class DualViewRecorder:
    """Minimal ``viewer`` object: engine calls ``render(elapsed)`` once per tick."""

    def __init__(self, world, vehicle, out_dir: Path, width: int, height: int,
                 fps: float, dt: float, quality: int):
        self.out_dir = out_dir
        # The simulator advances in dt steps, so the requested rate is rounded to
        # a whole number of ticks and the achieved rate is recorded instead of the
        # requested one.  Reaction times are later derived from this value.
        self.period = max(1, int(round((1.0 / fps) / dt)))
        self.fps = round(1.0 / (self.period * dt), 3)
        self.quality = quality
        self.tick = 0
        self.saved = 0
        self.latest = {"fp": None, "tp": None}
        self.cameras = {}
        self.times = []
        for key in VIEWS:
            self._ensure_dir(key)

        blueprint = world.get_blueprint_library().find("sensor.camera.rgb")
        for attr, value in (("image_size_x", str(width)), ("image_size_y", str(height)),
                            ("fov", "90")):
            blueprint.set_attribute(attr, value)
        for key, transform in VIEWS.items():
            camera = world.spawn_actor(blueprint, transform, attach_to=vehicle)
            camera.listen(self._make_callback(key))
            self.cameras[key] = camera

    def _ensure_dir(self, key: str) -> None:
        (self.out_dir / key).mkdir(parents=True, exist_ok=True)

    def _make_callback(self, key: str):
        slot = self.latest

        def _on_image(image) -> None:
            slot[key] = image

        return _on_image

    def _save(self, key: str, image) -> None:
        array = np.frombuffer(image.raw_data, dtype=np.uint8).reshape(
            (image.height, image.width, 4))[:, :, :3][:, :, ::-1]
        name = f"{self.saved:06d}.jpg"
        Image.fromarray(array).save(self.out_dir / key / name, quality=self.quality)

    def render(self, elapsed: float) -> bool:
        if self.tick % self.period == 0:
            ready = all(self.latest[k] is not None for k in VIEWS)
            if ready:
                for key in VIEWS:
                    self._save(key, self.latest[key])
                self.times.append(round(elapsed, 3))
                self.saved += 1
        self.tick += 1
        return True

    def close(self) -> None:
        for camera in self.cameras.values():
            try:
                camera.stop()
            finally:
                camera.destroy()
        self.cameras = {}


def defect_of(report: dict) -> tuple[bool, list[str]]:
    kinds = [name for name, rule in DEFECT_RULES if rule(report)]
    return bool(kinds), kinds


def event_onset(report: dict) -> float | None:
    """Simulated time of the first scripted action, i.e. when the hazard starts."""
    times = [e["t"] for e in report.get("events") or []
             if e.get("event") == "action" and e.get("t") is not None]
    return min(times) if times else None


def record_one(world, spec, seed: int, args, out_root: Path) -> dict:
    run = ScenarioRun(world, spec, seed=seed)
    clip_id = f"{spec['id']}_s{seed}"
    out_dir = out_root / clip_id
    out_dir.mkdir(parents=True, exist_ok=True)
    recorder = None
    started = time.monotonic()
    try:
        run.setup()
        recorder = DualViewRecorder(world, run.ego, out_dir, args.width, args.height,
                                    args.fps, run.dt, args.quality)
        report = run.run(viewer=recorder)
    finally:
        if recorder is not None:
            recorder.close()
        run.cleanup()

    defective, kinds = defect_of(report)
    onset = event_onset(report)
    manifest = {
        "clip_id": clip_id,
        "scenario": spec["id"],
        "name": spec.get("name"),
        "seed": seed,
        "width": args.width,
        "height": args.height,
        "fps": recorder.fps if recorder else args.fps,
        "frames": recorder.saved if recorder else 0,
        "frame_times": recorder.times if recorder else [],
        "duration_s": report.get("duration_used_s"),
        "defective": defective,
        "defect_kinds": kinds,
        "event_onset_s": onset,
        "passed": report.get("passed"),
        "ego_impact_count": report.get("ego_impact_count"),
        "completed_route": report.get("completed_route"),
        "record_seconds": round(time.monotonic() - started, 1),
        "run_report": {
            key: report.get(key)
            for key in ("passed", "clean_pass", "completed_route", "ego_impact_count",
                        "collisions", "collisions_by_type", "violations",
                        "scenario_executed", "actions_fired", "actions_expected")
        },
    }
    (out_dir / "clip.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", required=True, help="comma separated scenario ids")
    parser.add_argument("--seeds", default="11", help="comma separated seeds")
    parser.add_argument("--spec-dir", type=Path,
                        default=ROOT / "scenarios" / "course11_candidate")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "efficiency" / "clips_raw")
    parser.add_argument("--port", type=int, default=2010)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=360)
    parser.add_argument("--fps", type=float, default=10.0,
                        help="requested frame rate; the achieved rate is rounded to a whole "
                             "number of 0.05 s ticks and recorded in clip.json")
    parser.add_argument("--quality", type=int, default=80)
    parser.add_argument("--randomize", action="store_true", default=True)
    parser.add_argument("--no-randomize", dest="randomize", action="store_false")
    args = parser.parse_args()

    names = set(args.scenario.split(","))
    seeds = [int(s) for s in args.seeds.split(",")]
    specs = {s["id"]: s for s in load_specs(names, args.spec_dir)}

    client, world = connect(port=args.port)
    client.set_timeout(180)
    previous = world.get_settings()
    settings = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = 0.05
    world.apply_settings(settings)

    args.out.mkdir(parents=True, exist_ok=True)
    manifests = []
    try:
        for scenario in names:
            spec = specs[scenario]
            for seed in seeds:
                run_spec = (randomize_spec(spec, random.Random(seed))
                            if args.randomize else spec)
                manifest = record_one(world, run_spec, seed, args, args.out)
                manifests.append(manifest)
                flag = "DEFECT" if manifest["defective"] else "clean "
                print(f"{flag} {manifest['clip_id']:<40} frames={manifest['frames']:4d} "
                      f"fps={manifest['fps']:.2f} onset={manifest['event_onset_s']} "
                      f"kinds={manifest['defect_kinds']}")
    finally:
        world.apply_settings(previous)

    index = args.out / "index.json"
    index.write_text(json.dumps(manifests, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    print(f"\n{len(manifests)} clips -> {args.out}  (index: {index})")
    return 0


if __name__ == "__main__":
    sys.exit(main())