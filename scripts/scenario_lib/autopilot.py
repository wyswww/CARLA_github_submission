"""Rule-based autonomous driving baseline for the Weigongcun scenarios.

The module is deliberately split into perception, planning and control so the
test report can describe an actual driving program rather than only a steering
stand-in. It consumes CARLA ground truth (actors and signal states), not camera
images; that limitation is recorded in the report.

Perception:
    nearby vehicles, pedestrians, static obstacles, traffic-light stop lines.

Planning:
    route progress, own-approach red/yellow stop, construction stop, lead-vehicle
    following, pedestrian yielding, and a conservative intersection entry hold.

Control:
    pure-pursuit steering plus proportional speed control.
"""
import math

import carla


class RuleBasedAgent:
    def __init__(self, vehicle, route, world, spec, traffic_lights,
                 target_speed=8.0, goal=None, lookahead=7.0):
        self.vehicle = vehicle
        self.route = route
        self.world = world
        self.spec = spec
        self.traffic_lights = list(traffic_lights or [])
        self.target_speed = float(target_speed)
        self.goal = goal
        self.lookahead = float(lookahead)
        self.index = 0
        self.finished = False
        self.last_decision = "follow"
        self.perception_counts = {"vehicles": 0, "walkers": 0, "static": 0}
        self.decisions = []

    def done(self):
        return self.finished

    def _nearest_index(self, location):
        best = self.index
        best_distance = float("inf")
        limit = min(len(self.route), self.index + 45)
        for i in range(self.index, limit):
            point = self.route[i].location
            distance = math.hypot(point.x - location.x, point.y - location.y)
            if distance < best_distance:
                best_distance = distance
                best = i
        return best, best_distance

    def _perceive(self):
        position = self.vehicle.get_location()
        yaw = math.radians(self.vehicle.get_transform().rotation.yaw)
        forward = (math.cos(yaw), math.sin(yaw))
        vehicles, walkers, static = [], [], []
        for actor in self.world.get_actors():
            if actor.id == self.vehicle.id:
                continue
            type_id = actor.type_id
            try:
                location = actor.get_location()
            except RuntimeError:
                continue
            dx, dy = location.x - position.x, location.y - position.y
            distance = math.hypot(dx, dy)
            if distance > 45.0 or distance < 1e-3:
                continue
            along = (dx * forward[0] + dy * forward[1]) / distance
            lateral = abs(-dx * forward[1] + dy * forward[0])
            item = (distance, lateral, along, actor)
            if type_id.startswith("vehicle."):
                vehicles.append(item)
            elif type_id.startswith("walker."):
                walkers.append(item)
            elif type_id.startswith("static.prop.") or type_id.startswith("static."):
                static.append(item)
        self.perception_counts = {
            "vehicles": len(vehicles), "walkers": len(walkers), "static": len(static)
        }
        return vehicles, walkers, static

    def _red_light_stop(self, location):
        ego_yaw = math.radians(self.vehicle.get_transform().rotation.yaw)
        for light in self.traffic_lights:
            try:
                if light.get_state() not in (carla.TrafficLightState.Red,
                                             carla.TrafficLightState.Yellow):
                    continue
                stop_waypoints = light.get_stop_waypoints()
            except Exception:
                continue
            for stop_waypoint in stop_waypoints:
                stop = stop_waypoint.transform.location
                stop_yaw = math.radians(stop_waypoint.transform.rotation.yaw)
                delta_yaw = abs((ego_yaw - stop_yaw + math.pi) % (2.0 * math.pi) - math.pi)
                if delta_yaw > math.pi / 2.0:
                    continue
                stop_index = None
                for i in range(self.index, len(self.route)):
                    point = self.route[i].location
                    if math.hypot(point.x - stop.x, point.y - stop.y) < 4.0:
                        stop_index = i
                        break
                if stop_index is None:
                    continue
                distance = math.hypot(stop.x - location.x, stop.y - location.y)
                if self.index < stop_index and distance < 22.0:
                    return True
        return False

    def _plan(self, location, distance_to_route):
        vehicles, walkers, static = self._perceive()
        # 1. Construction / static obstacle directly ahead.
        for distance, lateral, along, _ in static:
            if along > 0.75 and lateral < 2.4 and distance < 12.0:
                self.last_decision = "static_stop"
                return 0.0, "static_stop"
        # 2. Pedestrian in or near the ego lane.
        for distance, lateral, along, _ in walkers:
            if along > 0.2 and lateral < 4.0 and distance < 18.0:
                self.last_decision = "pedestrian_yield"
                return 0.0, "pedestrian_yield"
        # 3. Lead vehicle in the same lane.
        for distance, lateral, along, actor in vehicles:
            if along > 0.85 and lateral < 2.2 and distance < 24.0:
                velocity = actor.get_velocity()
                ego_velocity = self.vehicle.get_velocity()
                lead_along = (velocity.x * math.cos(math.radians(
                    self.vehicle.get_transform().rotation.yaw))
                    + velocity.y * math.sin(math.radians(
                        self.vehicle.get_transform().rotation.yaw)))
                closing = max(0.0, math.hypot(ego_velocity.x, ego_velocity.y) - lead_along)
                if closing > 1.0 and distance < 18.0:
                    self.last_decision = "lead_brake"
                    return 0.0, "lead_brake"
        # 4. Red/yellow signal on the ego approach.
        if self.spec["ego"].get("obey_signals", True) and self._red_light_stop(location):
            self.last_decision = "red_light_stop"
            return 0.0, "red_light_stop"
        # 5. Do not enter the junction if a vehicle is already inside and close.
        junction = self.spec.get("junction_centre") or [300.226, -299.539]
        ego_distance = math.hypot(location.x - junction[0], location.y - junction[1])
        if ego_distance > 10.0 and ego_distance < 35.0:
            for distance, lateral, along, actor in vehicles:
                other = actor.get_location()
                other_distance = math.hypot(other.x - junction[0], other.y - junction[1])
                if other_distance < 12.0 and along > 0.5 and distance < 25.0:
                    self.last_decision = "intersection_yield"
                    return 0.0, "intersection_yield"
        self.last_decision = "follow"
        return self.target_speed, "follow"

    def run_step(self):
        location = self.vehicle.get_location()
        index, distance_to_route = self._nearest_index(location)
        self.index = index
        end = self.route[-1].location
        if self.goal is not None:
            end = self.goal
        if math.hypot(end.x - location.x, end.y - location.y) < 8.0:
            self.finished = True
            return carla.VehicleControl(throttle=0.0, brake=1.0)

        speed_limit, decision = self._plan(location, distance_to_route)
        if speed_limit <= 0.0:
            return carla.VehicleControl(throttle=0.0, brake=1.0)

        target = end
        for i in range(index, len(self.route)):
            point = self.route[i].location
            if math.hypot(point.x - location.x, point.y - location.y) >= self.lookahead:
                target = point
                break
        yaw = math.radians(self.vehicle.get_transform().rotation.yaw)
        angle = math.atan2(target.y - location.y, target.x - location.x) - yaw
        angle = (angle + math.pi) % (2.0 * math.pi) - math.pi
        steer = max(-1.0, min(1.0, 1.6 * angle))

        velocity = self.vehicle.get_velocity()
        speed = math.hypot(velocity.x, velocity.y)
        error = speed_limit - speed
        if error > 0:
            throttle = min(0.85, 0.15 + 0.18 * error)
            return carla.VehicleControl(throttle=throttle, steer=steer, brake=0.0)
        return carla.VehicleControl(throttle=0.0, steer=steer,
                                    brake=min(1.0, -error * 0.5))