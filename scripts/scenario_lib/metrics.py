"""Measurement helpers for scenario runs.

Everything here works on plain numbers so it can be unit-tested without CARLA.
Time-to-collision uses the classic line-of-sight form: closing speed along the
relative position vector, ignoring curvature.  It is a screening metric, not a
certified safety surrogate.
"""
import math

COLLISION_IMPULSE_FLOOR = 1.0     # below this a contact is treated as a scrape
CLOSING_FLOOR = 0.2               # m/s, below this TTC is undefined


def relative_state(ego_pos, ego_vel, other_pos, other_vel):
    """Relative position and velocity of `other` seen from the ego frame."""
    rx = other_pos[0] - ego_pos[0]
    ry = other_pos[1] - ego_pos[1]
    vx = other_vel[0] - ego_vel[0]
    vy = other_vel[1] - ego_vel[1]
    return rx, ry, vx, vy


def time_to_collision(ego_pos, ego_vel, other_pos, other_vel):
    """Seconds until contact if both keep their velocity, else None."""
    rx, ry, vx, vy = relative_state(ego_pos, ego_vel, other_pos, other_vel)
    distance = math.hypot(rx, ry)
    if distance < 1e-3:
        return 0.0
    closing = -(rx * vx + ry * vy) / distance
    if closing < CLOSING_FLOOR:
        return None
    return distance / closing


def min_time_to_collision(samples, other_samples, min_distance=15.0):
    """Smallest TTC over aligned samples, ignoring far-apart pairs.

    Only pairs closer than `min_distance` metres are considered: beyond that the
    straight-line extrapolation says more about geometry than about risk.
    """
    best = None
    for ego, other in zip(samples, other_samples):
        if ego is None or other is None:
            continue
        distance = math.hypot(other["pos"][0] - ego["pos"][0],
                              other["pos"][1] - ego["pos"][1])
        if distance > min_distance:
            continue
        ttc = time_to_collision(ego["pos"], ego["vel"], other["pos"], other["vel"])
        if ttc is None:
            continue
        if best is None or ttc < best:
            best = ttc
    return best


def closest_approach(samples, other_samples):
    """Smallest centre-to-centre distance between the two tracks."""
    best = None
    for ego, other in zip(samples, other_samples):
        if ego is None or other is None:
            continue
        distance = math.hypot(other["pos"][0] - ego["pos"][0],
                              other["pos"][1] - ego["pos"][1])
        if best is None or distance < best:
            best = distance
    return best


def summarise_collisions(events):
    """Split contacts into meaningful impacts and scrapes."""
    impacts = [e for e in events if e.get("impulse", 0.0) >= COLLISION_IMPULSE_FLOOR]
    return {
        "count": len(impacts),
        "impact_count": len(impacts),
        "all_contacts": len(events),
        "max_impulse": max((e.get("impulse", 0.0) for e in events), default=0.0),
        "events": impacts[:20],
    }