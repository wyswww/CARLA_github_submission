"""Route following without CARLA's global planner.

The global route planner builds a graph from the OpenDRIVE topology, and at this
junction that graph is disconnected (the carriageways come from separate road
records), so `BasicAgent.set_destination` raises NetworkXNoPath.  Instead we
walk the lane chain with waypoint.next() and steer along it with pure pursuit.

This is a stand-in for the algorithm under test, not a production controller:
it follows a prepared route at a target speed, stops for red/yellow signals when
`obey_traffic_lights` is enabled, stops before static construction obstacles
placed in its lane, and does not otherwise negotiate traffic.
"""
import math

import carla


def build_route(map_inst, start_waypoint, goal_location, step=2.0, max_steps=400):
    """Walk successor waypoints, preferring to continue straight."""
    route = [start_waypoint.transform]
    waypoint = start_waypoint
    previous_yaw = start_waypoint.transform.rotation.yaw
    for _ in range(max_steps):
        successors = waypoint.next(step)
        if not successors:
            break
        best = None
        for candidate in successors:
            delta = abs((candidate.transform.rotation.yaw - previous_yaw + 180) % 360 - 180)
            if best is None or delta < best[0]:
                best = (delta, candidate)
        waypoint = best[1]
        route.append(waypoint.transform)
        if waypoint.transform.location.distance(goal_location) < 4.0:
            break
        previous_yaw = waypoint.transform.rotation.yaw
    return route


class PurePursuit:
    """Steer at a look-ahead point on a fixed route; hold a target speed."""

    def __init__(self, vehicle, route, target_speed=8.0, lookahead=7.0,
                 stop_radius=8.0, kp_speed=0.35, steer_gain=1.6, goal=None,
                 traffic_lights=None, obey_traffic_lights=True,
                 static_obstacles=None):
        self.vehicle = vehicle
        self.route = route
        self.traffic_lights = list(traffic_lights or [])
        self.obey_traffic_lights = bool(obey_traffic_lights)
        self.static_obstacles = list(static_obstacles or [])
        self.target_speed = float(target_speed)
        self.lookahead = float(lookahead)
        self.stop_radius = float(stop_radius)
        self.kp_speed = float(kp_speed)
        self.steer_gain = float(steer_gain)
        self.goal = goal
        self.index = 0
        self.finished = False

    def done(self):
        return self.finished

    def _nearest_index(self, location):
        best = self.index
        best_distance = float("inf")
        limit = min(len(self.route), self.index + 40)
        for i in range(self.index, limit):
            point = self.route[i].location
            distance = math.hypot(point.x - location.x, point.y - location.y)
            if distance < best_distance:
                best_distance = distance
                best = i
        return best, best_distance

    def _red_light_stop(self, location):
        """Return True while a red/yellow signal applies to this route."""
        if not self.obey_traffic_lights:
            return False
        for light in self.traffic_lights:
            try:
                if light.get_state() not in (carla.TrafficLightState.Red,
                                             carla.TrafficLightState.Yellow):
                    continue
                stop_waypoints = light.get_stop_waypoints()
            except Exception:
                continue
            ego_yaw = math.radians(self.vehicle.get_transform().rotation.yaw)
            for stop_waypoint in stop_waypoints:
                stop = stop_waypoint.transform.location
                stop_yaw = math.radians(stop_waypoint.transform.rotation.yaw)
                delta_yaw = abs((ego_yaw - stop_yaw + math.pi) %
                                (2.0 * math.pi) - math.pi)
                # A stop line for the opposite approach is not ours.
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

    def _static_obstacle_stop(self, location):
        """Stop before a construction cone/barrier that is in this lane."""
        transform = self.vehicle.get_transform()
        yaw = math.radians(transform.rotation.yaw)
        for obstacle in self.static_obstacles:
            dx = obstacle.x - location.x
            dy = obstacle.y - location.y
            forward = dx * math.cos(yaw) + dy * math.sin(yaw)
            lateral = -dx * math.sin(yaw) + dy * math.cos(yaw)
            if 0.0 < forward < 8.0 and abs(lateral) < 2.2:
                return True
        return False

    def run_step(self):
        location = self.vehicle.get_location()
        index, distance_to_route = self._nearest_index(location)
        self.index = index
        end = self.route[-1].location
        if self.goal is not None:
            end = self.goal
        if math.hypot(end.x - location.x, end.y - location.y) < self.stop_radius:
            self.finished = True
            return carla.VehicleControl(throttle=0.0, brake=1.0)
        if self._red_light_stop(location):
            return carla.VehicleControl(throttle=0.0, brake=1.0)
        if self._static_obstacle_stop(location):
            return carla.VehicleControl(throttle=0.0, brake=1.0)

        # look-ahead point: first route point at least `lookahead` away
        target = None
        for i in range(index, len(self.route)):
            point = self.route[i].location
            if math.hypot(point.x - location.x, point.y - location.y) >= self.lookahead:
                target = point
                break
        if target is None:
            target = end

        yaw = math.radians(self.vehicle.get_transform().rotation.yaw)
        dx, dy = target.x - location.x, target.y - location.y
        angle = math.atan2(dy, dx) - yaw
        angle = (angle + math.pi) % (2 * math.pi) - math.pi
        steer = max(-1.0, min(1.0, self.steer_gain * angle))

        velocity = self.vehicle.get_velocity()
        speed = math.hypot(velocity.x, velocity.y)
        error = self.target_speed - speed
        if error > 0:
            control = carla.VehicleControl(throttle=min(1.0, self.kp_speed * error + 0.15),
                                           steer=steer, brake=0.0)
        else:
            control = carla.VehicleControl(throttle=0.0, steer=steer,
                                           brake=min(1.0, -self.kp_speed * error * 0.5))
        return control