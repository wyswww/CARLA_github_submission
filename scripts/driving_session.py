"""Record keyboard driving using the bundled, version-matched CARLA client."""
import argparse
import csv
from datetime import datetime
import importlib.util
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ["run_id", "frame", "simulation_time", "actor_id", "control_mode",
          "camera_view", "x", "y", "z", "yaw", "speed_mps", "speed_kmh",
          "throttle", "brake", "steer", "hand_brake", "reverse", "gear"]


def summarize(path):
    count = 0
    distance = 0.0
    previous = None
    maximum = 0.0
    modes = set()
    views = set()
    first_time = last_time = None
    with Path(path).open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            stamp = float(row["simulation_time"])
            point = tuple(float(row[k]) for k in ("x", "y", "z"))
            if previous and previous[0] == row["actor_id"]:
                distance += math.dist(previous[1], point)
            previous = (row["actor_id"], point)
            first_time = stamp if first_time is None else first_time
            last_time = stamp
            maximum = max(maximum, float(row["speed_kmh"]))
            modes.add(row["control_mode"])
            views.add(row["camera_view"])
            count += 1
    return {"samples": count, "duration_simulation_s":
            0 if count == 0 else round(last_time - first_time, 3),
            "distance_m": round(distance, 3), "max_speed_kmh": round(maximum, 3),
            "control_modes": sorted(modes), "camera_views": sorted(views)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validation", action="store_true",
                        help="Run five seconds of scripted input; not human demonstration data")
    parser.add_argument("--scenario-id", default="free_drive",
                        help="Scenario identifier stored in the recording metadata")
    options = parser.parse_args()
    examples = list((ROOT / "runtime/carla").rglob("manual_control.py"))
    if len(examples) != 1:
        raise RuntimeError("Expected one official manual_control.py in runtime/carla")
    spec = importlib.util.spec_from_file_location("carla_manual", examples[0])
    manual = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(manual)
    preflight = manual.carla.Client("127.0.0.1", 2000)
    preflight.set_timeout(5)
    server_version = None
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            server_version = preflight.get_server_version()
            preflight.get_world()
            break
        except (RuntimeError, UnicodeError):
            time.sleep(3)
    if server_version is None:
        raise RuntimeError("CARLA is not ready on port 2000. Start it and wait for the map.")
    manual.random.seed(27)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    category = "validation" if options.validation else "demonstrations"
    output = ROOT / "outputs" / category / run_id
    output.mkdir(parents=True)
    metadata = {"run_id": run_id, "data_kind": category,
                "server_version": server_version,
                "started_at": datetime.now().astimezone().isoformat(),
                "synchronous_mode": True, "fixed_delta_seconds": 0.05,
                "spawn_seed": 27,
                "scenario_id": options.scenario_id,
                "simulation_mode": "desktop",
                "input_mode": "keyboard",
                "view_mode": "first_person",
                "vr_supported": False,
                "hardware": "no VR headset, no steering wheel or pedals",
                "control_alignment": "Controls are the latest server-reported applied controls, "
                "sampled alongside each snapshot; not the next keyboard command.",
                "steer_units": "normalized [-1, 1], not physical steering wheel angle"}
    metadata_path = output / "metadata.json"
    csv_path = output / "trajectory.csv"
    source = csv_path.open("w", newline="", encoding="utf-8")
    writer = csv.DictWriter(source, fieldnames=FIELDS)
    writer.writeheader()
    recording = {"last_frame": None, "start_time": None, "world": None,
                 "controller": None, "rows": 0}
    original_world = manual.World
    original_keyboard = manual.KeyboardControl
    original_camera = manual.CameraManager

    class SessionCamera(original_camera):
        def __init__(self, *args):
            super().__init__(*args)
            self._camera_transforms = [self._camera_transforms[1], self._camera_transforms[0]]
            self.transform_index = 0

    class SessionWorld(original_world):
        def __init__(self, *args):
            super().__init__(*args)
            recording["world"] = self.world
            weather = self.world.get_weather()
            metadata.update(map=self.map.name, vehicle=self.player.type_id,
                            client_version=manual.carla.Client("127.0.0.1", 2000).get_client_version(),
                            weather={key: getattr(weather, key) for key in (
                                "cloudiness", "precipitation", "fog_density", "sun_altitude_angle")})
            metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

        def tick(self, clock):
            super().tick(clock)
            snapshot = self.world.get_snapshot()
            if snapshot.frame == recording["last_frame"]:
                return
            actor = snapshot.find(self.player.id)
            if actor is None:
                return
            transform, velocity = actor.get_transform(), actor.get_velocity()
            control = self.player.get_control()
            speed = math.sqrt(velocity.x ** 2 + velocity.y ** 2 + velocity.z ** 2)
            controller = recording["controller"]
            mode = "validation" if options.validation else (
                "autopilot" if controller._autopilot_enabled else "manual")
            writer.writerow(dict(zip(FIELDS, [run_id, snapshot.frame,
                snapshot.timestamp.elapsed_seconds, self.player.id, mode,
                "first_person" if self.camera_manager.transform_index == 0 else "third_person",
                transform.location.x, transform.location.y, transform.location.z,
                transform.rotation.yaw, speed, speed * 3.6, control.throttle,
                control.brake, control.steer, int(control.hand_brake),
                int(control.reverse), control.gear])))
            recording["rows"] += 1
            if recording["rows"] % 20 == 0:
                source.flush()
            recording["last_frame"] = snapshot.frame
            if recording["start_time"] is None:
                recording["start_time"] = snapshot.timestamp.elapsed_seconds
            elapsed = snapshot.timestamp.elapsed_seconds - recording["start_time"]
            if options.validation and elapsed >= 5:
                manual.pygame.event.post(manual.pygame.event.Event(manual.pygame.QUIT))

    class SessionKeyboard(original_keyboard):
        def __init__(self, world, autopilot):
            super().__init__(world, autopilot)
            recording["controller"] = self
            manual.pygame.display.set_caption("Group 27 - Driving Recorder")

        def parse_events(self, client, world, clock, sync_mode):
            quit_requested = super().parse_events(client, world, clock, sync_mode)
            if options.validation and not quit_requested:
                world.player.apply_control(manual.carla.VehicleControl(throttle=0.35))
                start = recording["start_time"]
                if (start is not None and world.world.get_snapshot().timestamp.elapsed_seconds
                        - start >= 2.5 and world.camera_manager.transform_index == 0):
                    world.camera_manager.toggle_camera()
            return quit_requested

    manual.World, manual.KeyboardControl, manual.CameraManager = (
        SessionWorld, SessionKeyboard, SessionCamera)
    sys.argv = [str(examples[0]), "--res", "960x540", "--sync",
                "--filter", "vehicle.lincoln.mkz"]
    print("Recording directory:", output, flush=True)
    try:
        manual.main()
    finally:
        source.close()
        world = recording["world"]
        if world is not None:
            # The official client restores world settings, but not Traffic Manager's mode.
            client = manual.carla.Client("127.0.0.1", 2000)
            client.set_timeout(5)
            try:
                client.get_trafficmanager().set_synchronous_mode(False)
            except (RuntimeError, UnicodeError, OSError) as error:
                print("Traffic Manager cleanup:", error)
        summary = summarize(csv_path)
        (output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
