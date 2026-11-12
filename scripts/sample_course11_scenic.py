"""Sample Scenic parameters into an isolated 11-scenario JSON suite.

Scenic describes the distributions; the project's CARLA runner supplies the
dynamic actors, triggers and metrics. This is not Scenic's CARLA simulator.
"""
import argparse
import copy
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime' / 'scenic_deps'))
import scenic  # noqa: E402


def sample_spec(original, values):
    spec = copy.deepcopy(original)
    spec['ego']['target_speed'] = round(spec['ego']['target_speed'] * values['ego_speed_factor'], 4)
    if spec.get('weather') and spec['id'] in ('fog_cutin', 'night_cutin', 'rain_pedestrian'):
        strength = values['weather_strength']
        if spec['id'] == 'fog_cutin':
            spec['weather']['fog_density'] = round(40.0 + 60.0 * strength, 2)
        elif spec['id'] == 'night_cutin':
            spec['weather']['sun_altitude_angle'] = round(-15.0 + 13.0 * strength, 2)
        else:
            spec['weather']['precipitation'] = round(30.0 + 70.0 * strength, 2)
            spec['weather']['wetness'] = round(30.0 + 70.0 * strength, 2)
    spec.setdefault('camera', {})['noise_stddev'] = round(values['camera_noise'], 3)
    for actor in spec.get('actors', []):
        if actor.get('role') == 'pedestrian':
            actor['spawn']['x'] = round(actor['spawn']['x'] + values['pedestrian_x_shift'], 3)
        for behavior in actor.get('behaviors', []):
            trigger = behavior.get('trigger', {})
            if trigger.get('type') == 'time' and trigger.get('t', 0) > 0:
                trigger['t'] = round(max(0.0, trigger['t'] + values['event_delay']), 4)
            action = behavior.get('action', {})
            if action.get('type') == 'walk_to' and 'speed' in action:
                action['speed'] = round(action['speed'] * values['pedestrian_speed_factor'], 4)
            if action.get('type') == 'vehicle_control' and action.get('throttle', 0) > 0:
                action['throttle'] = round(min(1.0, action['throttle'] * values['vehicle_throttle_factor']), 4)
    lead = next((a for a in spec.get('actors', []) if a.get('role') == 'lead'), None)
    if lead:
        lead['spawn']['y'] = round(-248.0 - values['lead_gap'], 3)
    oncoming = next((a for a in spec.get('actors', []) if a.get('role') == 'oncoming'), None)
    if oncoming:
        oncoming['behaviors'][0]['action']['steer'] = round(-values['oncoming_intrusion'], 3)
    if spec.get('worksite'):
        spec['worksite']['zone_length_m'] = round(values['worksite_zone'], 2)
    if spec.get('traffic'):
        count = int(round(values['traffic_count']))
        if spec.get('id') == 'multi_vehicle_interaction':
            count = max(2, min(4, count))
        else:
            count = max(1, min(3, count))
        spec['traffic']['vehicle_count'] = count
        spec['traffic']['arrival_gap_s'] = round(values['traffic_gap'], 3)
    spec['scenic_sample'] = values
    return spec


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    source = ROOT / 'scenarios' / 'course11_candidate'
    paths = sorted(source.glob('*.json'))
    if len(paths) != 11:
        raise SystemExit(f'expected 11 source scenarios, found {len(paths)}')
    if args.out.exists() and any(args.out.iterdir()):
        raise SystemExit('output directory is not empty; choose a new directory')
    scenario = scenic.scenarioFromFile(str(source / 'variations.scenic'), mode2D=True)
    random.seed(args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    names = []
    for path in paths:
        scene, _ = scenario.generate(maxIterations=100)
        values = {name: float(scene.params[name]) for name in
                  ('ego_speed_factor', 'event_delay', 'pedestrian_speed_factor',
                   'vehicle_throttle_factor', 'weather_strength', 'camera_noise',
                   'pedestrian_x_shift', 'lead_gap', 'oncoming_intrusion',
                   'worksite_zone', 'traffic_count', 'traffic_gap')}
        values['seed'] = args.seed
        spec = sample_spec(json.loads(path.read_text(encoding='utf8')), values)
        (args.out / path.name).write_text(json.dumps(spec, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
        names.append(spec['id'])
    print(json.dumps({'seed': args.seed, 'count': len(names), 'ids': names}, ensure_ascii=False))


if __name__ == '__main__':
    main()
