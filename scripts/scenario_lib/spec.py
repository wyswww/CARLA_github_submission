"""Scenario description format for the Weigongcun junction library.

A scenario is plain JSON so the runner has no YAML dependency.  The vocabulary
deliberately mirrors the OpenSCENARIO ideas that matter here - an ego entity, a
list of actors, timed or distance-triggered actions, weather, and a measurement
block - without claiming conformance to the standard.

Top level
---------
id            stable identifier, also the file name stem
name          human-readable Chinese name
description   what makes the case extreme
map            required map substring, guards against running on the wrong level
duration_s     simulation time budget
weather        optional, subset of carla.WeatherParameters field names
ego            {spawn: {near: [x, y], toward_junction: bool, distance_m}, goal: [x, y],
                target_speed, obey_signals}
actors         list of {role, kind, spawn, behaviors}
metrics        list of metric names to collect

Actor kinds
-----------
vehicle   blueprint filter, e.g. "vehicle.audi.*"
walker    pedestrian; walk_to uses CARLA's controller.ai.walker
static    prop vehicle parked in place (occluder)

Traffic block (optional)
------------------------
Instead of listing each traffic car under `actors`, a scenario may declare:

    "traffic": {
      "blueprint": "vehicle.lincoln.mkz*",
      "vehicle_count": 3,
      "vehicle_count_range": [2, 4],
      "arrival_gap_s": 0.8,
      "arrival_gap_range": [0.2, 1.6],
      "base_delay_s": 1.5,
      "approaches": [{"name": "east", "x": 345, "y": -300, "yaw": 180, "throttle": 0.65}]
    }

The executor expands it into `traffic_1..N` vehicle actors. `vehicle_count` counts
the other vehicles, not the ego. `arrival_gap_s` is the time offset between their
throttle actions. `run_scenarios.py --randomize` samples count and gap from the
ranges; the selected values are stored in `scenic_sample` and `traffic_config`.
`spawn_stagger_m` queues additional cars behind an approach instead of overlapping
their spawn transforms.

Worksite block (optional)
-------------------------
A construction scene can generate cones from a zone instead of listing them:

    "worksite": {
      "lane_center": [311, -266],
      "closed_lanes": 1,
      "closed_lanes_range": [1, 2],
      "zone_length_m": 6.0,
      "zone_length_range": [4, 12],
      "lane_width_m": 3.5,
      "worker": true
    }

`run_scenarios.py --randomize` samples the lane count and zone length; the
executor creates cones along the zone and a worker near its edge.

Camera block (optional)
-----------------------
`camera.noise_stddev` and `camera.contrast` are applied by the RGB preview in
`viewer.py`; they simulate sensor degradation for low-visibility scenes. They do
not change the headless metrics run.

Triggers
--------
{"type": "time", "t": 3.0}
{"type": "ego_within", "point": [x, y], "distance_m": 20}
{"type": "ego_speed_below", "speed": 2.0}

Actions
-------
{"type": "walk_to", "target": [x, y], "speed": 1.6, "exit_distance_m": 8.0}
{"type": "vehicle_control", "throttle": 1.0, "steer": 0.0, "brake": 0.0}
{"type": "set_signals", "state": "off"}   # all traffic lights in the map

`walk_to` is executed by CARLA's `controller.ai.walker`, which walks the
skeleton and follows the pedestrian navmesh shipped with the level.  The level
must provide `Content/<Map>/Maps/Nav/<Map>.bin`; if it does not, the executor
falls back to transform movement (no walk animation).  After reaching `target`,
the pedestrian continues `exit_distance_m` metres in the same direction (default
8) so it leaves the traffic lane instead of stopping in front of the ego.

Units are CARLA world metres, seconds, m/s and [-1, 1] for controls.
"""

SCHEMA_VERSION = 1

DEFAULTS = {
    "duration_s": 25.0,
    "metrics": ["collision", "min_distance", "min_ttc", "completion"],
    "ego": {
        "spawn": {"distance_m": 45.0, "toward_junction": True},
        "target_speed": 8.0,
        "obey_signals": True,
    },
}


def load(spec):
    """Fill defaults into a raw spec dict and do the cheap validation we need."""
    out = dict(DEFAULTS)
    out.update(spec)
    ego = dict(DEFAULTS["ego"])
    ego.update(spec.get("ego") or {})
    spawn = dict(DEFAULTS["ego"]["spawn"])
    spawn.update(ego.get("spawn") or {})
    ego["spawn"] = spawn
    out["ego"] = ego

    for key in ("id", "map", "ego"):
        if key not in out:
            raise ValueError("scenario missing required field: " + key)
    if not out["ego"].get("goal"):
        raise ValueError("scenario ego needs a goal")

    roles = set()
    for index, actor in enumerate(out.get("actors") or []):
        if "kind" not in actor or "spawn" not in actor:
            raise ValueError(f"actor {index} needs kind and spawn")
        actor.setdefault("role", f"actor{index}")
        actor.setdefault("behaviors", [])
        if actor["role"] in roles:
            raise ValueError("duplicate actor role: " + actor["role"])
        roles.add(actor["role"])
    out.setdefault("actors", [])
    if float(out["duration_s"]) <= 0:
        raise ValueError("duration_s must be positive")
    for actor in out["actors"]:
        for behavior in actor["behaviors"]:
            _validate_behavior(behavior, actor["role"])
    for behavior in out.get("behaviors_global") or []:
        _validate_behavior(behavior, None)
    out["schema_version"] = SCHEMA_VERSION
    return out


def _validate_behavior(behavior, role):
    trigger = behavior.get("trigger") or {"type": "time", "t": 0}
    action = behavior.get("action") or {}
    trigger_fields = {"time": ("t",), "ego_within": ("point", "distance_m"),
                      "ego_speed_below": ("speed",)}
    action_fields = {"walk_to": ("target",), "vehicle_control": (),
                     "set_signals": ("state",)}
    for name, entry, allowed in (("trigger", trigger, trigger_fields),
                                 ("action", action, action_fields)):
        kind = entry.get("type")
        if kind not in allowed:
            raise ValueError(f"unsupported {name}: {kind}")
        missing = [key for key in allowed[kind] if key not in entry]
        if missing:
            raise ValueError(f"{kind} missing {', '.join(missing)}")
    if role is None and action["type"] != "set_signals":
        raise ValueError("global actions must control signals")
    if role is not None and action["type"] == "set_signals":
        raise ValueError("set_signals must be a global action")

