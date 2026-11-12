"""Check manually recorded Plan A sessions for basic usability."""
import csv
import glob
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMOS = ROOT / "outputs" / "demonstrations"
if not DEMOS.exists():
    DEMOS = ROOT / "data" / "human_demos"


def evaluate(folder):
    metadata_path = folder / "metadata.json"
    csv_path = folder / "trajectory.csv"
    if not metadata_path.exists() or not csv_path.exists():
        return None
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8-sig")))
    speeds = [float(row["speed_kmh"]) for row in rows if row.get("speed_kmh")]
    distance = 0.0
    previous = None
    for row in rows:
        point = (float(row["x"]), float(row["y"]))
        if previous is not None:
            distance += math.dist(previous, point)
        previous = point
    controls = int(metadata.get("control_events") or 0)
    collisions = int((metadata.get("collisions") or {}).get("count") or 0)
    duration = float(metadata.get("duration_simulation_s") or 0.0)
    valid = (metadata.get("source") == "human_screen"
             and metadata.get("human_driven") is True
             and controls >= 50 and distance >= 15.0 and duration >= 8.0)
    return {
        "folder": folder.name,
        "scenario": metadata.get("scenario_id"),
        "source": metadata.get("source"),
        "human_driven": metadata.get("human_driven"),
        "operator": metadata.get("operator"),
        "duration_s": round(duration, 2),
        "distance_m": round(distance, 2),
        "control_events": controls,
        "max_speed_kmh": round(max(speeds), 2) if speeds else 0.0,
        "collisions": collisions,
        "valid": bool(valid),
    }


def main():
    rows = []
    for path in sorted(DEMOS.glob("*"), key=os.path.getmtime, reverse=True):
        if path.is_dir():
            item = evaluate(path)
            if item:
                rows.append(item)
    for row in rows:
        flag = "OK" if row["valid"] else "REJECT"
        print(f"{flag:6} {row['folder']:48} {row['distance_m']:7.1f} m "
              f"{row['control_events']:4} inputs {row['max_speed_kmh']:5.1f} km/h")
    out = ROOT / "outputs" / "validation" / "manual_data_check.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()