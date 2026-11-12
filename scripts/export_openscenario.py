"""Export the project's JSON scenarios to approximate OpenSCENARIO 1.2 XML.

This is a portability/manifest export, not a certified ASAM conversion. The
project executor remains the runtime; dynamic traffic/worksite blocks are
expanded using their default values in the static XML.
"""
import argparse
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scenarios" / "course11_candidate"
OUTPUT = SOURCE / "openscenario"


def tag(parent, tag_name, **attrs):
    return ET.SubElement(parent, tag_name, {k: str(v) for k, v in attrs.items() if v is not None})


def add_world_position(parent, x, y, z=0.0, h=0.0):
    position = tag(parent, "Position")
    world = tag(position, "WorldPosition", x=round(float(x), 3), y=round(float(y), 3),
                z=round(float(z), 3), h=round(float(h), 3))


def add_scenario_object(entities, name, kind, blueprint):
    obj = tag(entities, "ScenarioObject", name=name)
    if kind == "walker":
        pedestrian = tag(obj, "Pedestrian", model=blueprint, mass="70")
        tag(pedestrian, "BoundingBox", dimX="0.6", dimY="0.6", dimZ="1.8")
    elif kind == "static":
        misc = tag(obj, "MiscObject", miscObjectCategory="obstacle", model=blueprint)
        tag(misc, "BoundingBox", dimX="0.6", dimY="0.6", dimZ="0.7")
    else:
        vehicle = tag(obj, "Vehicle", vehicleCategory="car", model=blueprint)
        tag(vehicle, "BoundingBox", dimX="4.5", dimY="1.9", dimZ="1.5")
        tag(vehicle, "Axles", frontAxle="1.5", rearAxle="1.4",
            maxSteering="0.5", wheelDiameter="0.6", trackWidth="1.6")


def add_init_action(init_actions, name, x, y, z, yaw):
    private = tag(init_actions, "Private", entityRef=name)
    action = tag(private, "PrivateAction")
    teleport = tag(action, "TeleportAction")
    add_world_position(teleport, x, y, z, yaw)


def add_time_event(event_parent, name, time_s, action_xml):
    event = tag(event_parent, "Event", name=name, priority="overwrite")
    tag(event, "Action", name=name + "_action")
    condition_group = tag(event, "StartTrigger")
    condition = tag(condition_group, "ConditionGroup")
    cond = tag(condition, "Condition", name=name + "_time", delay="0", conditionEdge="rising")
    by_value = tag(cond, "ByValueCondition")
    tag(by_value, "SimulationTimeCondition", value=round(float(time_s), 3),
        rule="greaterThan")
    # action_xml is a builder callback taking the Event/Action element
    action = event.find("Action")
    action_xml(action)


def add_custom_action(action, tag_name, value):
    custom = tag(action, "UserDefinedAction")
    tag(custom, "CustomCommandAction", type=tag_name).text = str(value)


def add_speed_action(action, speed):
    longitudinal = tag(action, "LongitudinalAction")
    speed_action = tag(longitudinal, "SpeedAction")
    dynamics = tag(speed_action, "SpeedActionDynamics", dynamicsShape="step",
                   value=str(round(float(speed), 3)))
    tag(dynamics, "Dimensions", width="0", length="0", height="0")
    target = tag(speed_action, "SpeedActionTarget")
    tag(target, "AbsoluteTargetSpeed", value=str(round(float(speed), 3)))


def export(path):
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    root = ET.Element("OpenSCENARIO")
    tag(root, "FileHeader", revMajor="1", revMinor="2", date="2026-11-06",
        description=spec.get("description", spec.get("name", path.stem)),
        author="Weigongcun scenario library")
    params = tag(root, "ParameterDeclarations")
    for group in (spec.get("parameters") or {}).values():
        if not isinstance(group, dict):
            continue
        for key, value in group.items():
            if isinstance(value, list) and len(value) == 2:
                name = re.sub(r"[^A-Za-z0-9_]", "_", key)
                tag(params, "ParameterDeclaration", name=name, parameterType="double",
                    value=str(value[0]))
    catalog = tag(root, "CatalogLocations")
    tag(catalog, "VehicleCatalog")
    road = tag(root, "RoadNetwork")
    tag(road, "LogicFile", filepath=spec.get("map", ""))
    entities = tag(root, "Entities")
    add_scenario_object(entities, "Ego", "vehicle", spec["ego"].get("blueprint", "vehicle.lincoln.mkz*"))
    actors = list(spec.get("actors") or [])
    traffic = spec.get("traffic")
    if traffic:
        approaches = traffic.get("approaches") or []
        for index in range(int(traffic.get("vehicle_count", 1))):
            approach = approaches[index % len(approaches)]
            actors.append({
                "role": "traffic_%d" % (index + 1),
                "kind": "vehicle",
                "blueprint": traffic.get("blueprint", "vehicle.lincoln.mkz*"),
                "spawn": {"x": approach["x"], "y": approach["y"],
                          "z": approach.get("z", 0.3), "yaw": approach.get("yaw", 0)},
                "behaviors": [{"trigger": {"type": "time",
                                           "t": float(traffic.get("base_delay_s", 1.5)) + index * float(traffic.get("arrival_gap_s", 0.8))},
                                "action": {"type": "vehicle_control", "throttle": approach.get("throttle", 0.6),
                                           "steer": 0}}],
            })
    for actor in actors:
        add_scenario_object(entities, actor["role"], actor["kind"], actor.get("blueprint", ""))
    storyboard = tag(root, "Storyboard")
    init = tag(storyboard, "Init")
    init_actions = tag(init, "Actions")
    ego = spec["ego"]
    ego_spawn = ego.get("spawn") or {}
    near = ego_spawn.get("near") or [0, 0]
    add_init_action(init_actions, "Ego", near[0], near[1], 1.0, -96.8)
    for actor in actors:
        spawn = actor.get("spawn") or {}
        if "x" in spawn and "y" in spawn:
            add_init_action(init_actions, actor["role"], spawn["x"], spawn["y"],
                            spawn.get("z", 0.3), spawn.get("yaw", 0))
    act = tag(storyboard, "Act", name="Scenario")
    group = tag(act, "ManeuverGroup", maximumExecutionCount="1", name="Actors")
    tag(group, "Actors", selectTriggeringEntities="false")
    maneuver = tag(group, "Maneuver", name="Maneuver")
    for actor in actors:
        for index, behavior in enumerate(actor.get("behaviors") or []):
            trigger = behavior.get("trigger") or {}
            if trigger.get("type") != "time":
                continue
            action = behavior.get("action") or {}
            event_parent = tag(maneuver, "Event", name=f"{actor['role']}_{index}",
                               priority="overwrite")
            action_el = tag(event_parent, "Action", name=f"{actor['role']}_{index}_action")

            def build(action_el, action=action):
                kind = action.get("type")
                if kind == "vehicle_control":
                    speed = action.get("target_speed_mps")
                    if speed is None:
                        speed = max(0.0, float(action.get("throttle", 0.0)) * 10.0)
                    add_speed_action(action_el, speed)
                elif kind == "walk_to":
                    target = action.get("target") or [0, 0]
                    private = tag(action_el, "PrivateAction")
                    teleport = tag(private, "TeleportAction")
                    add_world_position(teleport, target[0], target[1], 0.3)
                else:
                    add_custom_action(action_el, kind, json.dumps(action, ensure_ascii=False))

            add_time_event(maneuver, f"{actor['role']}_{index}", float(trigger.get("t", 0)), build)
    tag(storyboard, "StopTrigger")
    ET.indent(root, space="  ")
    return root


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUTPUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    count = 0
    for path in sorted(SOURCE.glob("*.json")):
        root = export(path)
        target = args.out / (path.stem + ".xosc")
        target.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        count += 1
        print(target)
    print(f"exported {count} scenarios")


if __name__ == "__main__":
    main()