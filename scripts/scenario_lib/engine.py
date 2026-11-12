"""Execute one scenario against a running CARLA server and collect metrics.

The ego uses a simple pure-pursuit and distance-based stand-in controller.
It does not obey traffic lights or consume camera images.

Everything is deterministic given the same seed and server: fixed time step,
fixed spawn order, no random blueprints.
"""
import math
import sys
import time
from pathlib import Path

import carla

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "runtime/carla/Carla-0.10.0-Win64-Shipping/PythonAPI/carla"))

from . import metrics as M                                  # noqa: E402
from . import route as R                                    # noqa: E402
from . import autopilot as A                                # noqa: E402

DT = 0.05

# Candidate offsets tried when a spawn point sits inside geometry.  Metres, in
# world axes; the first entry is always the requested point.
WALKER_OFFSETS = ((0.0, 0.0), (0.0, 2.0), (0.0, -2.0), (2.0, 0.0), (-2.0, 0.0),
                  (2.0, 2.0), (2.0, -2.0), (-2.0, 2.0), (-2.0, -2.0),
                  (0.0, 4.0), (0.0, -4.0))
VEHICLE_OFFSETS = ((0.0, 0.0), (-2.0, 0.0), (2.0, 0.0), (0.0, 2.0), (0.0, -2.0),
                   (-4.0, 0.0), (4.0, 0.0))


class ScenarioRun:
    def __init__(self, world, spec, seed=0):
        self.world = world
        self.spec = spec
        self.map = world.get_map()
        self.dt = DT
        self.seed = seed
        self.actors = []          # every actor we spawned, for cleanup
        self.tracks = {}          # role -> list of {pos, vel} samples
        self.collisions = []
        self._contact_debounce = {}
        self.lights = []              # stop-line entries, see _init_lights
        self._prev_s = {}
        self.red_light_events = []
        self.off_road_frames = 0
        self.speed_frames = 0
        self.speed_max_kmh = 0.0
        self.wrong_way_frames = 0
        self.lane_departure_frames = 0
        self._off_road = False
        self.events = []
        self.ego = None
        self.agent = None
        self.walkers = {}         # role -> AI walker state (controller, target)
        self.role_actors = {}     # role -> spawned actor
        self.behaviors = []       # pending behaviors
        self.fired = set()
        self.walk_scripts = []    # legacy transform-driven fallback
        self.decel_states = {}    # role -> target speed for deceleration actions
        self.traffic_orders = {}  # role -> arrival order for negotiation
        self.yield_events = []
        self.negotiation_deadlock = False
        self.manual_controls = []
        self._walker_ai_ready = False
        try:
            # Let every pedestrian use the road-crossing filter; otherwise
            # half of them are restricted to the sidewalk layer.
            self.world.set_pedestrians_cross_factor(1.0)
            self._walker_ai_ready = True
        except Exception:
            self._walker_ai_ready = False
        self.frame = 0
        self.started_at = None
        self.original_weather = None
        self.original_lights = []

    # ---------------- setup ----------------
    def _blueprint(self, pattern):
        """Resolve a blueprint from one pattern or a list of fallbacks."""
        patterns = pattern if isinstance(pattern, (list, tuple)) else [pattern]
        for candidate in patterns:
            found = self.world.get_blueprint_library().filter(candidate)
            if found:
                return found[0]
        raise RuntimeError("no blueprint matches " + str(patterns))

    def _spawn_checked(self, blueprint, transform, label, attempts=3, offsets=None):
        """Spawn and verify the actor really ended up where we asked.

        try_spawn_actor occasionally returns an actor whose physics state is
        invalid: it reports the world origin and is launched at hundreds of
        m/s.  It also fails outright when the point sits inside a building or
        kerb.  Both cases are handled the same way: tick, compare positions,
        and retry - first at the requested point, then at small offsets.
        """
        if offsets is None:
            offsets = ((0.0, 0.0),)
        for dx, dy in offsets:
            location = carla.Location(x=transform.location.x + dx,
                                      y=transform.location.y + dy,
                                      z=transform.location.z)
            candidate_transform = carla.Transform(location, transform.rotation)
            for _ in range(attempts):
                candidate = self.world.try_spawn_actor(blueprint, candidate_transform)
                if not candidate:
                    continue
                for _ in range(8):
                    self.world.tick()
                if candidate.get_location().distance(candidate_transform.location) < 8.0:
                    self.actors.append(candidate)
                    if dx or dy:
                        self.events.append({"t": -2.0, "event": "spawn_offset",
                                            "role": label, "offset": [dx, dy]})
                    return candidate
                candidate.destroy()
                self.world.tick()
        raise RuntimeError(f"{label} spawn never settled near the requested transform")

    def _green_ego_approach(self):
        """Give the ego's own approach a green light for non-signal scenarios."""
        if not bool(self.spec["ego"].get("obey_signals", True)):
            return
        location = self.ego.get_location()
        ego_yaw = math.radians(self.ego.get_transform().rotation.yaw)
        candidates = []
        for light in self.world.get_actors().filter("traffic.traffic_light*"):
            try:
                stop_waypoints = light.get_stop_waypoints()
            except Exception:
                continue
            for stop_waypoint in stop_waypoints:
                stop = stop_waypoint.transform.location
                distance = math.hypot(stop.x - location.x, stop.y - location.y)
                stop_yaw = math.radians(stop_waypoint.transform.rotation.yaw)
                delta_yaw = abs((ego_yaw - stop_yaw + math.pi) %
                                (2.0 * math.pi) - math.pi)
                if 4.0 < distance < 80.0 and delta_yaw < math.pi / 2.0:
                    candidates.append((distance, light))
        if not candidates:
            return
        _, light = min(candidates, key=lambda item: item[0])
        try:
            light.set_state(carla.TrafficLightState.Green)
            light.freeze(True)
        except Exception:
            pass

    def _enable_night_lights(self, vehicle):
        """Turn on road lights when the scene sun is below the horizon."""
        try:
            if self.world.get_weather().sun_altitude_angle < 0.0:
                vehicle.set_light_state(
                    carla.VehicleLightState.Position |
                    carla.VehicleLightState.LowBeam)
        except Exception:
            # Older CARLA builds/blueprints may not expose a light state.
            pass

    def _spawn_ego(self):
        spawn = self.spec["ego"]["spawn"]
        target = spawn.get("near")
        if not target:
            raise RuntimeError("ego.spawn.near is required")
        location = carla.Location(x=target[0], y=target[1], z=0.0)
        if not hasattr(self, "_waypoints"):
            self._waypoints = self.map.generate_waypoints(2.0)
        centre = self.spec.get("junction_centre")
        toward_junction = bool(spawn.get("toward_junction", True))
        want = 1.0 if toward_junction else -1.0
        best = None
        for waypoint in self._waypoints:
            if waypoint.is_junction:
                continue
            position = waypoint.transform.location
            distance = position.distance(location)
            if distance > 25.0:
                continue
            dot = None
            if centre:
                toward = (centre[0] - position.x, centre[1] - position.y)
                norm = math.hypot(*toward)
                if norm > 1e-3:
                    yaw = math.radians(waypoint.transform.rotation.yaw)
                    dot = (math.cos(yaw) * toward[0] + math.sin(yaw) * toward[1]) / norm
            if dot is not None and dot * want < 0.85:
                continue
            score = distance + (0.0 if dot is None else (1.0 - dot * want) * 50.0)
            if best is None or score < best[0]:
                best = (score, waypoint)
        if best is None:
            raise RuntimeError("no lane near " + str(target) + " points at the junction")
        transform = best[1].transform
        transform.location.z = 1.0
        blueprint = self._blueprint(self.spec["ego"].get("blueprint", "vehicle.lincoln.mkz*"))
        self.ego = self._spawn_checked(blueprint, transform, "ego")
        self._green_ego_approach()
        self._enable_night_lights(self.ego)
        goal = self.spec["ego"]["goal"]
        goal_location = carla.Location(x=goal[0], y=goal[1], z=0.0)
        obey_traffic_lights = bool(self.spec["ego"].get("obey_signals", True))
        traffic_lights = list(self.world.get_actors().filter('traffic.traffic_light*'))
        static_obstacles = [
            carla.Location(x=actor["spawn"]["x"], y=actor["spawn"]["y"], z=0.0)
            for actor in self.spec.get("actors", [])
            if actor.get("kind") == "static"
            and "x" in actor.get("spawn", {})
            and "y" in actor.get("spawn", {})
        ]
        if self.spec['ego'].get('controller') == 'basic_agent':
            from agents.navigation.basic_agent import BasicAgent
            self.agent = BasicAgent(self.ego, target_speed=self.spec['ego']['target_speed'] * 3.6,
                                    opt_dict={'ignore_traffic_lights': not obey_traffic_lights,
                                              'ignore_vehicles': True},
                                    map_inst=self.map)
            self.agent.set_destination(goal_location)
        else:
            route = R.build_route(self.map, best[1], goal_location)
            if self.spec["ego"].get("controller") == "rule_based":
                self.agent = A.RuleBasedAgent(
                    self.ego, route, self.world, self.spec, traffic_lights,
                    target_speed=self.spec["ego"]["target_speed"],
                    goal=goal_location)
            else:
                self.agent = R.PurePursuit(self.ego, route,
                                           target_speed=self.spec["ego"]["target_speed"],
                                           goal=goal_location,
                                           traffic_lights=traffic_lights,
                                           obey_traffic_lights=obey_traffic_lights,
                                           static_obstacles=static_obstacles)
        self.events.append({"t": 0.0, "event": "ego_spawn",
                            "pos": [round(transform.location.x, 2),
                                    round(transform.location.y, 2)],
                            "yaw": round(transform.rotation.yaw, 1)})
        return self.ego

    def _actor_transform(self, actor):
        spawn = actor["spawn"]
        if "x" in spawn and "y" in spawn:
            location = carla.Location(x=spawn["x"], y=spawn["y"], z=spawn.get("z", 0.3))
            waypoint = self.map.get_waypoint(location, project_to_road=True)
            transform = waypoint.transform
            transform.location.x = spawn["x"]
            transform.location.y = spawn["y"]
            transform.location.z = spawn.get("z", 0.3)
            transform.rotation.yaw = spawn.get("yaw", waypoint.transform.rotation.yaw)
            return transform
        raise RuntimeError("actor spawn needs x and y")

    def _spawn_actor(self, actor):
        kind = actor["kind"]
        if kind == "walker":
            blueprint = self._blueprint(actor.get("blueprint", "walker.pedestrian.*"))
            transform = self._actor_transform(actor)
            walker = self._spawn_checked(blueprint, transform, "walker " + actor["role"],
                                         offsets=WALKER_OFFSETS)
            return walker
        pattern = actor.get("blueprint", "vehicle.*")
        blueprint = self._blueprint(pattern)
        if blueprint.has_attribute("role_name"):
            blueprint.set_attribute("role_name", actor["role"])
        if blueprint.has_attribute("color") and actor.get("color"):
            blueprint.set_attribute("color", actor["color"])
        transform = self._actor_transform(actor)
        vehicle = self._spawn_checked(blueprint, transform, "vehicle " + actor["role"],
                                      offsets=VEHICLE_OFFSETS)
        self._enable_night_lights(vehicle)
        if actor.get("autopilot_goal"):
            goal = actor["autopilot_goal"]
            start_waypoint = self.map.get_waypoint(transform.location,
                                                   project_to_road=True)
            route = R.build_route(self.map, start_waypoint,
                                  carla.Location(x=goal[0], y=goal[1], z=0.0))
            self.agent_actors = getattr(self, "agent_actors", {})
            self.agent_actors[actor["role"]] = R.PurePursuit(
                vehicle, route, target_speed=actor.get("target_speed", 8.0))
        return vehicle

    def _attach_collision_sensor(self, actor, role):
        sensor_bp = self.world.get_blueprint_library().find("sensor.other.collision")
        sensor = self.world.spawn_actor(sensor_bp, carla.Transform(), attach_to=actor)
        self.actors.append(sensor)

        def handler(event):
            impulse = event.normal_impulse
            magnitude = math.sqrt(impulse.x ** 2 + impulse.y ** 2 + impulse.z ** 2)
            other = event.other_actor.type_id if event.other_actor else None
            now = self.elapsed()
            other_id = event.other_actor.id if event.other_actor else None
            last = self._contact_debounce.get((role, other_id))
            self._contact_debounce[(role, other_id)] = now
            if last is not None and now - last < 1.0:
                return                      # one crash, not six hundred contacts
            self.collisions.append({
                "t": round(now, 2),
                "role": role,
                "other": other,
                "impulse": round(magnitude, 1),
            })

        sensor.listen(handler)
        return sensor

    def _expand_traffic(self):
        """Turn the parameterised traffic block into ordinary vehicle actors."""
        traffic = self.spec.get("traffic")
        if not traffic or getattr(self, "_traffic_expanded", False):
            return
        approaches = list(traffic.get("approaches") or [])
        if not approaches:
            return
        count = int(traffic.get("vehicle_count", len(approaches)))
        count = max(1, min(count, 4))
        gap = float(traffic.get("arrival_gap_s", 0.8))
        base = float(traffic.get("base_delay_s", 1.5))
        stagger = float(traffic.get("spawn_stagger_m", 0.0))
        blueprint = traffic.get("blueprint", "vehicle.lincoln.mkz*")
        for index in range(count):
            approach = approaches[index % len(approaches)]
            role = f"traffic_{index + 1}"
            self.traffic_orders[role] = index
            yaw = float(approach.get("yaw", 0.0))
            forward_x = math.cos(math.radians(yaw))
            forward_y = math.sin(math.radians(yaw))
            offset = stagger * (index // len(approaches))
            self.spec["actors"].append({
                "role": role,
                "kind": "vehicle",
                "blueprint": blueprint,
                "spawn": {
                    "x": float(approach["x"]) - forward_x * offset,
                    "y": float(approach["y"]) - forward_y * offset,
                    "z": float(approach.get("z", 0.3)),
                    "yaw": yaw,
                },
                "behaviors": [{
                    "trigger": {
                        "type": "time",
                        "t": round(base + index * gap, 3),
                    },
                    "action": {
                        "type": "vehicle_control",
                        "throttle": float(approach.get("throttle", 0.6)),
                        "steer": 0.0,
                    },
                }],
            })
        self._traffic_expanded = True
        self.events.append({
            "t": 0.0,
            "event": "traffic_config",
            "vehicle_count": count,
            "arrival_gap_s": round(gap, 3),
            "base_delay_s": round(base, 3),
        })

    def _expand_worksite(self):
        """Turn a parameterised worksite block into cones and a worker."""
        worksite = self.spec.get("worksite")
        if not worksite or getattr(self, "_worksite_expanded", False):
            return
        center_x, center_y = worksite.get("lane_center", [311.0, -266.0])
        closed_lanes = max(1, min(int(worksite.get("closed_lanes", 1)), 2))
        zone_length = max(3.0, float(worksite.get("zone_length_m", 6.0)))
        lane_width = float(worksite.get("lane_width_m", 3.5))
        cone_blueprint = worksite.get("cone_blueprint", "static.prop.trafficcone01")
        cone_count = max(2, int(round(zone_length / 2.0)) + 1)
        for lane in range(closed_lanes):
            offset = (lane - (closed_lanes - 1) / 2.0) * lane_width
            for index in range(cone_count):
                y = center_y - zone_length / 2.0 + index * zone_length / (cone_count - 1)
                role = f"worksite_cone_{lane + 1}_{index + 1}"
                self.spec["actors"].append({
                    "role": role,
                    "kind": "static",
                    "blueprint": cone_blueprint,
                    "spawn": {"x": center_x + offset, "y": y, "z": 0.1},
                    "behaviors": [],
                })
        if worksite.get("worker", True):
            worker_x = center_x + closed_lanes * lane_width / 2.0 + 0.8
            self.spec["actors"].append({
                "role": "worksite_worker",
                "kind": "walker",
                "blueprint": "walker.pedestrian.*",
                "spawn": {"x": worker_x, "y": center_y, "z": 0.3},
                "behaviors": [{
                    "trigger": {"type": "time", "t": float(worksite.get("worker_delay_s", 2.0))},
                    "action": {
                        "type": "walk_to",
                        "target": [center_x + 0.3, center_y],
                        "speed": float(worksite.get("worker_speed", 0.5)),
                    },
                }],
            })
        self._worksite_expanded = True
        self.events.append({
            "t": 0.0,
            "event": "worksite_config",
            "closed_lanes": closed_lanes,
            "zone_length_m": round(zone_length, 2),
        })

    def setup(self):
        self.original_weather = self.world.get_weather()
        self.original_lights = [(light, light.get_state(), light.is_frozen())
                                for light in self.world.get_actors().filter('traffic.traffic_light*')]
        weather = self.spec.get("weather")
        if weather:
            params = self.world.get_weather()
            for key, value in weather.items():
                if not hasattr(params, key):
                    raise ValueError('unknown weather parameter: ' + key)
                setattr(params, key, value)
            self.world.set_weather(params)
        self._expand_traffic()
        self._expand_worksite()
        self._spawn_ego()
        self._attach_collision_sensor(self.ego, "ego")
        # settle the ego first: spawning other actors while it is still being
        # initialised leaves its physics state invalid in this build
        for _ in range(30):
            self.world.tick()

        for actor in self.spec["actors"]:
            spawned = self._spawn_actor(actor)
            self.role_actors[actor["role"]] = spawned
            self.events.append({"t": -2.0, "event": "after_actor_spawn",
                                "role": actor["role"],
                                "actor": _loc(spawned), "ego": _loc(self.ego)})
            self._attach_collision_sensor(spawned, actor["role"])
            for behavior in actor.get("behaviors", []):
                self.behaviors.append({"role": actor["role"], "behavior": behavior,
                                       "actor": spawned})
        for behavior in self.spec.get("behaviors_global") or []:
            self.behaviors.append({"role": None, "behavior": behavior, "actor": None})
        # second settle so the new actors reach rest before the clock starts
        for _ in range(10):
            self.world.tick()
        self.frame = 0
        self._init_lights()

    # ---------------- run ----------------
    def elapsed(self):
        return self.frame * self.dt

    def _pose(self, actor):
        transform = actor.get_transform()
        velocity = actor.get_velocity()
        return {"pos": [transform.location.x, transform.location.y, transform.location.z],
                "vel": [velocity.x, velocity.y, velocity.z]}

    def _trigger_met(self, trigger):
        kind = trigger.get("type")
        if kind == "time":
            return self.elapsed() >= float(trigger["t"])
        if kind == "ego_within":
            pose = self._pose(self.ego)
            point = trigger["point"]
            return math.hypot(pose["pos"][0] - point[0],
                              pose["pos"][1] - point[1]) <= float(trigger["distance_m"])
        if kind == "ego_speed_below":
            velocity = self.ego.get_velocity()
            return math.sqrt(velocity.x ** 2 + velocity.y ** 2) < float(trigger["speed"])
        return False

    def _apply(self, entry):
        behavior = entry["behavior"]
        action = behavior.get("action") or {}
        kind = action.get("type")
        role = entry["role"]
        self.events.append({"t": round(self.elapsed(), 2), "event": "action",
                            "role": role, "action": kind})
        if kind == "walk_to":
            walker = self.role_actors.get(role)
            if walker is None:
                return
            target = action["target"]
            current = walker.get_location()
            target = carla.Location(x=target[0], y=target[1],
                                    z=target[2] if len(target) > 2 else current.z)
            speed = float(action.get("speed", 1.4))
            exit_distance = float(action.get("exit_distance_m", 8.0))
            self._start_walker_ai(role, walker, target, speed, exit_distance)
            return
        if kind == "vehicle_control":
            control = {"throttle": float(action.get("throttle", 0.0)),
                       "steer": float(action.get("steer", 0.0)),
                       "brake": float(action.get("brake", 0.0))}
            for key in ("target_speed_mps", "deceleration_mps2"):
                if key in action:
                    control[key] = float(action[key])
            entry["control"] = control
            return
        if kind == "set_signals":
            state = action.get("state", "off")
            mapping = {"off": carla.TrafficLightState.Off,
                       "red": carla.TrafficLightState.Red,
                       "green": carla.TrafficLightState.Green}
            if state not in mapping:
                raise ValueError('unsupported signal state: ' + str(state))
            lights = self.world.get_actors().filter("traffic.traffic_light*")
            if not lights:
                raise RuntimeError('signal action requested but no traffic lights exist')
            for light in lights:
                light.set_state(mapping[state])
                light.freeze(True)
            return
        raise ValueError('unsupported scenario action: ' + str(kind))

    def _scripted_control(self, role, values):
        """Apply fixed controls or a target-speed / deceleration controller."""
        actor = self._actor_by_role(role)
        if actor is None:
            return None
        velocity = actor.get_velocity()
        speed = math.hypot(velocity.x, velocity.y)
        target = values.get("target_speed_mps")
        decel = values.get("deceleration_mps2")
        if target is not None or decel is not None:
            state = self.decel_states.get(role)
            if state is None:
                state = speed
            if decel is not None:
                state = max(0.0, state - float(decel) * self.dt)
            elif target is not None:
                state = max(0.0, float(target))
            self.decel_states[role] = state
            error = state - speed
            if error > 0.25:
                return carla.VehicleControl(throttle=min(0.8, 0.25 + error * 0.15),
                                            steer=values.get("steer", 0.0), brake=0.0)
            if error < -0.25:
                return carla.VehicleControl(throttle=0.0,
                                            steer=values.get("steer", 0.0),
                                            brake=min(1.0, -error * 0.45))
            return carla.VehicleControl(throttle=0.12,
                                        steer=values.get("steer", 0.0), brake=0.0)
        return carla.VehicleControl(
            throttle=values.get("throttle", 0.0),
            steer=values.get("steer", 0.0),
            brake=values.get("brake", 0.0))

    def _negotiation_control(self, role, control):
        """A deliberately simple first-arrival yield policy for traffic actors."""
        config = self.spec.get("negotiation") or {}
        if not config.get("enabled") or role not in self.traffic_orders:
            return control
        order = self.traffic_orders[role]
        junction = self.spec.get("junction_centre") or [300.226, -299.539]
        radius = float(config.get("conflict_radius_m", 18.0))
        for other_role, other_order in self.traffic_orders.items():
            if other_order >= order:
                continue
            other = self._actor_by_role(other_role)
            if other is None:
                continue
            location = other.get_location()
            if math.hypot(location.x - junction[0], location.y - junction[1]) > radius:
                continue
            velocity = other.get_velocity()
            if math.hypot(velocity.x, velocity.y) < 0.2:
                continue
            self.yield_events.append({"t": round(self.elapsed(), 2),
                                      "role": role, "yield_to": other_role})
            return carla.VehicleControl(throttle=0.0,
                                        steer=control.steer, brake=1.0)
        return control

    def _update_negotiation_state(self):
        config = self.spec.get("negotiation") or {}
        if not config.get("enabled") or self.elapsed() < 3.0:
            return
        speeds = []
        for role in self.traffic_orders:
            actor = self._actor_by_role(role)
            if actor is None:
                continue
            velocity = actor.get_velocity()
            speeds.append(math.hypot(velocity.x, velocity.y))
        if not speeds or min(speeds) > 0.3:
            self._deadlock_frames = 0
            return
        self._deadlock_frames = getattr(self, "_deadlock_frames", 0) + 1
        if self._deadlock_frames * self.dt > 5.0:
            self.negotiation_deadlock = True

    def run(self, viewer=None, manual_control=None):
        duration = float(self.spec["duration_s"])
        ticks = int(round(duration / self.dt))
        roles = [a["role"] for a in self.spec["actors"]]
        self.tracks = {"ego": []}
        for role in roles:
            self.tracks[role] = []
        control_entries = {}
        reached_goal = False
        self.viewer_closed = False
        for _ in range(ticks):
            # triggers
            for entry in self.behaviors:
                key = id(entry["behavior"])
                if key in self.fired:
                    continue
                if self._trigger_met(entry["behavior"].get("trigger") or {"type": "time", "t": 0}):
                    self.fired.add(key)
                    self._apply(entry)
                if entry.get("control"):
                    control_entries[entry["role"]] = entry["control"]

            if manual_control is not None:
                control = manual_control()
                self.manual_controls.append({
                    "t": round(self.elapsed(), 3),
                    "throttle": round(control.throttle, 3),
                    "brake": round(control.brake, 3),
                    "steer": round(control.steer, 3),
                })
                goal = self.spec["ego"].get("goal")
                if goal is not None:
                    location = self.ego.get_location()
                    if math.hypot(goal[0] - location.x, goal[1] - location.y) < 8.0:
                        reached_goal = True
            elif self.agent.done():
                reached_goal = True
                control = carla.VehicleControl(throttle=0.0, brake=1.0)
            elif self.elapsed() < float(self.spec["ego"].get("turn_delay_s", 0.0)):
                control = carla.VehicleControl(throttle=0.0, brake=1.0)
            else:
                control = self.agent.run_step()
            if manual_control is None:
                control = self._limit_for_traffic(control)
            self.ego.apply_control(control)

            # scripted vehicle controls
            for role, values in control_entries.items():
                target = self._actor_by_role(role)
                if target is not None:
                    control = self._scripted_control(role, values)
                    if control is not None:
                        target.apply_control(self._negotiation_control(role, control))
            # autopilot actors
            for role, agent in getattr(self, "agent_actors", {}).items():
                actor = self._actor_by_role(role)
                if actor is not None:
                    actor.apply_control(agent.run_step())

            self.world.tick()
            self.frame += 1
            self._update_negotiation_state()
            self._advance_walkers()
            self._check_violations()

            self.tracks["ego"].append(self._pose(self.ego))
            for role in roles:
                actor = self._actor_by_role(role)
                self.tracks[role].append(self._pose(actor) if actor is not None else None)
            if viewer is not None and not viewer.render(self.elapsed()):
                self.viewer_closed = True
                break
            if reached_goal:
                break
        self.reached_goal = reached_goal
        self.duration_used = self.elapsed()
        return self.report()

    def _init_lights(self):
        """Build a stop-line table from each light's stop waypoints.

        get_affected_lane_waypoints() returns nothing in this level, and a
        waypoint's `s` is not comparable across lanes of the same road, so the
        stop line is stored as a point plus a forward direction and crossings
        are decided geometrically.
        """
        self.lights = []
        for light in self.world.get_actors().filter("traffic.traffic_light*"):
            try:
                stops = light.get_stop_waypoints()
            except Exception:
                stops = []
            for waypoint in stops:
                transform = waypoint.transform
                yaw = math.radians(transform.rotation.yaw)
                self.lights.append({
                    "id": light.id,
                    "point": (transform.location.x, transform.location.y),
                    "forward": (math.cos(yaw), math.sin(yaw)),
                    "light": light,
                    "seeded": False,
                    "engaged": False,
                })

    def _check_violations(self):
        """Per-tick lane discipline and stop-line checks."""
        location = self.ego.get_location()
        waypoint = self.map.get_waypoint(location, project_to_road=False)

        if waypoint is None or waypoint.lane_type != carla.LaneType.Driving:
            if not self._off_road:
                self._off_road = True
                self.events.append({"t": round(self.elapsed(), 2),
                                    "event": "off_road_start"})
            self.off_road_frames += 1
        elif self._off_road:
            self._off_road = False
            self.events.append({"t": round(self.elapsed(), 2),
                                "event": "off_road_end"})

        velocity = self.ego.get_velocity()
        speed_mps = math.hypot(velocity.x, velocity.y)
        speed_kmh = speed_mps * 3.6
        self.speed_max_kmh = max(self.speed_max_kmh, speed_kmh)
        limit_kmh = float(self.spec["ego"].get("speed_limit_kmh", 30.0))
        tolerance_kmh = float(self.spec["ego"].get("speed_tolerance_kmh", 5.0))
        if speed_kmh > limit_kmh + tolerance_kmh:
            self.speed_frames += 1

        lane_waypoint = self.map.get_waypoint(location, project_to_road=True)
        if lane_waypoint is not None and lane_waypoint.lane_type == carla.LaneType.Driving:
            lane_yaw = math.radians(lane_waypoint.transform.rotation.yaw)
            ego_yaw = math.radians(self.ego.get_transform().rotation.yaw)
            heading_dot = math.cos(ego_yaw - lane_yaw)
            if speed_mps > 1.0 and heading_dot < -0.5:
                self.wrong_way_frames += 1
            lane_location = lane_waypoint.transform.location
            right_x, right_y = -math.sin(lane_yaw), math.cos(lane_yaw)
            dx = location.x - lane_location.x
            dy = location.y - lane_location.y
            lateral = abs(dx * right_x + dy * right_y)
            half_width = max(1.2, float(getattr(lane_waypoint, "lane_width", 3.5)) / 2.0 - 0.5)
            if speed_mps > 1.0 and lateral > half_width:
                self.lane_departure_frames += 1

        for index, entry in enumerate(self.lights):
            px, py = entry["point"]
            fx, fy = entry["forward"]
            dx, dy = location.x - px, location.y - py
            ahead = dx * fx + dy * fy                 # + once past the line
            lateral = abs(-dx * fy + dy * fx)         # distance from the line's axis
            if lateral > 6.0 or abs(ahead) > 30.0:
                # far from this stop line: do not accumulate history, otherwise
                # a crossing far away would be invisible or misfiled
                continue
            previous = self._prev_s.get(index)
            self._prev_s[index] = ahead
            entry["engaged"] = True
            if previous is None or previous >= 0.0 or ahead < 0.0:
                continue
            state = str(entry["light"].get_state())
            if state in ("Red", "Yellow"):
                event = {"t": round(self.elapsed(), 2), "light_id": entry["id"],
                         "state": state, "lateral_offset_m": round(lateral, 1)}
                self.red_light_events.append(event)
                self.events.append(dict(event, event="red_light"))

    def _start_walker_ai(self, role, walker, target, speed, exit_distance=8.0):
        """Send a pedestrian to a point using CARLA's AI walker controller.

        The AI is client-side: the crowd is stepped inside ``world.tick()`` and
        the resulting transforms carry the UE walking animation.  If the
        controller or the pedestrian navmesh is unavailable we fall back to the
        old transform-driven walk so a scenario still produces data.
        """
        if not self._walker_ai_ready:
            self._walk_fallback(role, walker, target, speed, "ai unavailable")
            return
        state = self.walkers.get(role)
        if state is not None:
            state["target"] = target
            state["speed"] = speed
            state["exit_distance_m"] = exit_distance
            state["done"] = False
            try:
                state["controller"].set_max_speed(speed)
                state["controller"].go_to_location(target)
            except Exception as exc:
                self.events.append({"t": round(self.elapsed(), 2),
                                    "event": "walker_ai_retarget_failed",
                                    "role": role, "error": repr(exc)})
            return
        try:
            blueprint = self._blueprint("controller.ai.walker")
            controller = self.world.spawn_actor(blueprint, carla.Transform(), walker)
            controller.start()
            controller.set_max_speed(speed)
            controller.go_to_location(target)
        except Exception as exc:
            self.events.append({"t": round(self.elapsed(), 2),
                                "event": "walker_ai_failed",
                                "role": role, "error": repr(exc)})
            self._walk_fallback(role, walker, target, speed, "controller failed")
            return
        self.walkers[role] = {"walker": walker, "controller": controller,
                              "target": target, "speed": speed, "done": False,
                              "exit_distance_m": exit_distance,
                              "spawn": walker.get_location()}
        self.actors.append(controller)
        self.events.append({"t": round(self.elapsed(), 2),
                            "event": "walker_ai_started", "role": role,
                            "target": [round(target.x, 2), round(target.y, 2)],
                            "speed": speed})

    def _walk_fallback(self, role, walker, target, speed, reason):
        for script in self.walk_scripts:
            if script["role"] == role:
                script["target"] = target
                script["speed"] = speed
                return
        self.walk_scripts.append({"role": role, "walker": walker,
                                  "target": target, "speed": speed})
        self.events.append({"t": round(self.elapsed(), 2),
                            "event": "walker_transform_fallback",
                            "role": role, "reason": reason})

    def _advance_walkers(self):
        """Track AI pedestrians; the crowd itself is stepped by ``world.tick``.

        The AI controller drives the walker through the UE character movement
        component, so the skeleton plays the walk cycle.  All that is left here
        is to stop a pedestrian once it has reached its target, and to keep the
        old transform-driven path as a fallback.
        """
        for state in self.walkers.values():
            if state.get("done"):
                continue
            location = state["walker"].get_location()
            target = state["target"]
            if math.hypot(target.x - location.x, target.y - location.y) <= 0.8:
                state["done"] = True
                # Do not stop in the traffic lane: continue a few metres in the
                # same direction so the pedestrian clears the ego's path.
                spawn = state.get("spawn")
                dx = target.x - spawn.x if spawn else 0.0
                dy = target.y - spawn.y if spawn else 0.0
                norm = math.hypot(dx, dy)
                exit_distance = float(state.get("exit_distance_m", 8.0))
                if norm > 0.1 and exit_distance > 0.0:
                    exit_target = carla.Location(
                        x=target.x + dx / norm * exit_distance,
                        y=target.y + dy / norm * exit_distance,
                        z=target.z)
                    try:
                        state["controller"].go_to_location(exit_target)
                        state["exit"] = exit_target
                    except Exception:
                        try:
                            state["controller"].stop()
                        except Exception:
                            pass
                else:
                    try:
                        state["controller"].stop()
                    except Exception:
                        pass
        for script in self.walk_scripts:
            walker = script["walker"]
            location = walker.get_location()
            target = script["target"]
            dx, dy = target.x - location.x, target.y - location.y
            distance = math.hypot(dx, dy)
            if distance < 0.25:
                continue
            step = min(distance, script["speed"] * self.dt)
            yaw = math.degrees(math.atan2(dy, dx))
            walker.set_transform(carla.Transform(
                carla.Location(x=location.x + dx / distance * step,
                               y=location.y + dy / distance * step,
                               z=location.z),
                carla.Rotation(yaw=yaw)))

    def _limit_for_traffic(self, control):
        """Cap the ego speed by the gap to the nearest actor ahead.

        A fixed-speed follower rams everything in front of it; this keeps the
        stand-in policy plausible enough that a scenario failure means the
        scenario was hard, not that the ego was blind.  Rule of thumb: allow
        the speed from which 3 m/s^2 brings the car to rest in the free gap.
        """
        transform = self.ego.get_transform()
        yaw = math.radians(transform.rotation.yaw)
        forward = (math.cos(yaw), math.sin(yaw))
        position = transform.location
        velocity = self.ego.get_velocity()
        speed = math.hypot(velocity.x, velocity.y)
        gap_ahead = None
        closing = 0.0
        selected_margin = 5.0
        for actor in self.role_actors.values():
            other = actor.get_location()
            dx, dy = other.x - position.x, other.y - position.y
            distance = math.hypot(dx, dy)
            if distance < 1e-3 or distance > 45.0:
                continue
            if (dx * forward[0] + dy * forward[1]) / distance < 0.85:
                continue
            pedestrian = actor.type_id.startswith('walker.')
            margin = float(self.spec['ego'].get('pedestrian_stop_margin_m', 5.0)) if pedestrian else 5.0
            gap = distance - (2.5 if pedestrian and 'pedestrian_stop_margin_m' in self.spec['ego'] else 4.6)
            if gap_ahead is None or gap < gap_ahead:
                gap_ahead = gap
                selected_margin = margin
                other_velocity = actor.get_velocity()
                lead_speed = (other_velocity.x * forward[0]
                              + other_velocity.y * forward[1])
                closing = max(0.0, speed - lead_speed)
        if gap_ahead is None:
            return control
        # Not approaching anything and not already too close: go.  Without this
        # the ego deadlocks whenever a stopped actor sits ~9 m ahead, because the
        # "distance needed to shed closing speed" stays 5 m even at rest.
        if closing < 0.3 and gap_ahead > 3.0:
            return control
        # distance needed to shed the closing speed at 4 m/s^2, plus a margin
        needed = closing * closing / (2.0 * 4.0) + selected_margin
        if gap_ahead >= needed:
            return control
        brake = min(1.0, 0.6 + (needed - gap_ahead) / max(1.0, needed))
        return carla.VehicleControl(throttle=0.0, steer=control.steer, brake=brake)

    def _actor_by_role(self, role):
        return self.role_actors.get(role)

    # ---------------- results ----------------
    def report(self):
        pendulum = self.tracks["ego"]
        speeds = [math.sqrt(v["vel"][0] ** 2 + v["vel"][1] ** 2) for v in pendulum]
        actors = {}
        for actor_spec in self.spec["actors"]:
            role = actor_spec["role"]
            track = self.tracks.get(role) or []
            actors[role] = {
                "kind": actor_spec["kind"],
                "closest_approach_m": _round(M.closest_approach(pendulum, track)),
                "min_ttc_s": _round(M.min_time_to_collision(pendulum, track)),
                "displacement_m": _round(math.hypot(track[-1]['pos'][0] - track[0]['pos'][0],
                                                    track[-1]['pos'][1] - track[0]['pos'][1])) if track else None,
            }
        collisions = M.summarise_collisions(self.collisions)
        ego_collisions = [c for c in self.collisions if c["role"] == "ego"]
        impact = [c for c in ego_collisions if c["impulse"] >= M.COLLISION_IMPULSE_FLOOR]

        def collision_type(event):
            other = str(event.get("other") or "")
            if other.startswith("walker."):
                return "pedestrian"
            if other.startswith("vehicle."):
                return "vehicle"
            if other.startswith("static."):
                return "static"
            return "other"

        by_type = {"pedestrian": 0, "vehicle": 0, "static": 0, "other": 0}
        for event in impact:
            by_type[collision_type(event)] += 1
        passed = bool(not impact and getattr(self, "reached_goal", False)
                      and not self.red_light_events)
        violations = {
            "red_light": {"count": len(self.red_light_events),
                          "events": self.red_light_events[:10]},
            "off_road": {"frames": self.off_road_frames,
                         "seconds": round(self.off_road_frames * self.dt, 2)},
            "speed": {"limit_kmh": float(self.spec["ego"].get("speed_limit_kmh", 30.0)),
                      "tolerance_kmh": float(self.spec["ego"].get("speed_tolerance_kmh", 5.0)),
                      "frames": self.speed_frames,
                      "max_kmh": _round(self.speed_max_kmh)},
            "wrong_way": {"frames": self.wrong_way_frames,
                          "seconds": round(self.wrong_way_frames * self.dt, 2)},
            "lane_departure": {"frames": self.lane_departure_frames,
                               "seconds": round(self.lane_departure_frames * self.dt, 2)},
            "speed_limit": "scenario ego.speed_limit_kmh, not OpenDRIVE",
            "lights_tracked": len(self.lights),
            "lane_matched_any_light": any(e["engaged"] for e in self.lights),
        }
        takeover_requests = (len(self.red_light_events) + len(impact)
                             + (1 if self.off_road_frames else 0)
                             + (1 if self.wrong_way_frames else 0)
                             + (1 if self.lane_departure_frames else 0))
        return {
            "scenario": self.spec["id"],
            "name": self.spec.get("name"),
            "seed": self.seed,
            "scenic_sample": self.spec.get("scenic_sample"),
            "traffic_config": self.spec.get("traffic"),
            "worksite_config": self.spec.get("worksite"),
            "controller": {
                "type": self.spec["ego"].get("controller", "pure_pursuit"),
                "last_decision": getattr(self.agent, "last_decision", None),
                "perception": getattr(self.agent, "perception_counts", None),
            },
            "manual_controls": len(self.manual_controls),
            "negotiation": {
                "enabled": bool((self.spec.get("negotiation") or {}).get("enabled")),
                "policy": (self.spec.get("negotiation") or {}).get("policy", "first_arrival"),
                "yield_events": len(self.yield_events),
                "deadlock": bool(self.negotiation_deadlock),
                "traffic_order": dict(self.traffic_orders),
            },
            "completed_route": bool(getattr(self, "reached_goal", False)),
            "duration_used_s": round(getattr(self, "duration_used", 0.0), 2),
            "ego_speed": {"min": _round(min(speeds) if speeds else None),
                          "mean": _round(sum(speeds) / len(speeds) if speeds else None),
                          "max": _round(max(speeds) if speeds else None)},
            "collisions": collisions,
            "collisions_by_type": by_type,
            "ego_impact_count": len(impact),
            "takeover": {
                "requests": takeover_requests,
                "human_takeovers": 0,
                "available": False,
                "proxy": "critical_event_proxy",
            },
            "actors": actors,
            "violations": violations,
            "events": self.events[:40],
            "scenario_executed": not getattr(self, 'viewer_closed', False) and all(
                id(entry["behavior"]) in self.fired for entry in self.behaviors),
            "viewer_closed": getattr(self, 'viewer_closed', False),
            "actions_fired": len(self.fired),
            "actions_expected": len(self.behaviors),
            "trajectory": _downsample(self.tracks, every=20),
            "passed": passed,
            "clean_pass": bool(passed and not self.red_light_events
                               and self.speed_frames == 0
                               and self.wrong_way_frames == 0
                               and self.lane_departure_frames == 0
                               and self.off_road_frames == 0),
        }

    def cleanup(self):
        for state in self.walkers.values():
            try:
                state["controller"].stop()
            except Exception:
                pass
        self.walkers.clear()
        for actor in reversed(self.actors):
            try:
                actor.destroy()
            except Exception:
                pass
        self.actors = []
        for light, state, frozen in self.original_lights:
            light.set_state(state)
            light.freeze(frozen)
        if self.original_weather is not None:
            self.world.set_weather(self.original_weather)


def _loc(actor):
    if actor is None:
        return None
    location = actor.get_location()
    return [round(location.x, 2), round(location.y, 2), round(location.z, 2)]


def _round(value, digits=2):
    return None if value is None else round(float(value), digits)


def _downsample(tracks, every=20):
    """Keep a coarse trajectory for diagnosis; full tracks stay out of the JSON."""
    out = {}
    for role, track in tracks.items():
        rows = []
        for index in range(0, len(track), every):
            pose = track[index]
            if pose is None:
                continue
            rows.append([round(index * DT, 1),
                         round(pose["pos"][0], 1), round(pose["pos"][1], 1),
                         round(math.hypot(pose["vel"][0], pose["vel"][1]), 2)])
        out[role] = rows
    return out

