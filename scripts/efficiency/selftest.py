"""End-to-end self test for the evaluation tooling, without CARLA.

Builds a tiny synthetic ``clips_raw`` tree, runs ``build_trials`` on it, checks
the counterbalancing invariants, fabricates participant responses from the
generated trial lists and runs the statistics on them.  Nothing here produces
real results; it only proves the three scripts agree with each other.

Usage
-----
  python scripts/efficiency/selftest.py --work .\\_eff_selftest
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import analyze_efficiency as analysis  # noqa: E402
import build_trials  # noqa: E402


def make_clip(root: Path, scenario: str, seed: int, defective: bool, fps: float = 12.0) -> dict:
    clip_id = f"{scenario}_s{seed}"
    n_frames = 60
    times = [round(i / fps, 3) for i in range(n_frames)]
    colour = (200, 60, 60) if defective else (60, 120, 200)
    for view in ("fp", "tp"):
        folder = root / clip_id / view
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(n_frames):
            Image.new("RGB", (32, 18), colour).save(folder / f"{i:06d}.jpg")
    return {
        "clip_id": clip_id,
        "scenario": scenario,
        "name": scenario,
        "seed": seed,
        "width": 32,
        "height": 18,
        "fps": fps,
        "frames": n_frames,
        "frame_times": times,
        "duration_s": times[-1],
        "defective": defective,
        "defect_kinds": ["ego_collision"] if defective else [],
        "event_onset_s": 2.5,
        "passed": not defective,
        "ego_impact_count": 1 if defective else 0,
        "completed_route": True,
        "record_seconds": 0.0,
        "run_report": {},
    }


def build_fixtures(raw: Path, scenarios: int = 3) -> list[dict]:
    clips = []
    seed = 100
    for s in range(scenarios):
        name = f"scenario_{s + 1}"
        clips.append(make_clip(raw, name, seed, True))
        clips.append(make_clip(raw, name, seed + 1, False))
        seed += 10
    return clips


def run_build_trials(raw: Path, out: Path, participants: int) -> None:
    argv = sys.argv
    try:
        sys.argv = [
            "build_trials.py",
            "--raw", str(raw),
            "--out", str(out),
            "--participants", str(participants),
            "--before", "2",
            "--after", "2",
        ]
        code = build_trials.main()
    finally:
        sys.argv = argv
    if code != 0:
        raise SystemExit("build_trials failed")


def check_trial_lists(out: Path, participants: int, pairs: int) -> None:
    for p in range(1, participants + 1):
        path = out / f"trials_p{p:02d}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        trials = payload["trials"]
        assert len(trials) == pairs * 2, f"{path.name}: expected {pairs * 2} trials"
        ids = [t["stim_id"] for t in trials]
        assert len(ids) == len(set(ids)), f"{path.name}: a stimulus is shown twice"
        per_view = Counter((t["view"], t["defective"]) for t in trials)
        for view in ("fp", "tp"):
            assert per_view[(view, True)] == pairs // 2, \
                f"{path.name}: {view} has {per_view[(view, True)]} defective trials"
            assert per_view[(view, False)] == pairs // 2, \
                f"{path.name}: {view} has {per_view[(view, False)]} clean trials"
        for trial in trials:
            folder = Path(trial["frames_dir"])
            assert folder.exists(), f"{path.name}: missing {folder}"
            actual = len(list(folder.glob("*.jpg")))
            assert actual == trial["frames"], f"{path.name}: {actual} != {trial['frames']}"


def fake_session(trials: list[dict], participant: str, skill: float, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    records = []
    for trial in trials:
        correct = rng.random() < skill
        decision = correct if trial["defective"] else not correct
        flagged = decision and rng.random() < 0.8
        onset = trial["onset_frame"] / trial["fps"]
        records.append({
            "trial_no": trial["trial_no"],
            "stim_id": trial["stim_id"],
            "pair_id": trial["pair_id"],
            "scenario": trial["scenario"],
            "view": trial["view"],
            "defective": trial["defective"],
            "defect_kinds": trial["defect_kinds"],
            "onset_frame": trial["onset_frame"],
            "fps": trial["fps"],
            "frames": trial["frames"],
            "flagged": flagged,
            "first_press_s": onset + 0.8 if flagged else None,
            "decision": decision,
            "confidence": 3,
        })
    return {"participant": participant, "trials": records, "aborted": False,
            "questionnaire": {"presence": 3, "confidence": 3, "fatigue": 3}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=Path("_eff_selftest"))
    ap.add_argument("--participants", type=int, default=5)
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    work = args.work.resolve()
    if work.exists():
        shutil.rmtree(work)
    raw = work / "clips_raw"
    out = work / "stimuli"
    raw.mkdir(parents=True)

    clips = build_fixtures(raw, scenarios=4)
    (raw / "index.json").write_text(json.dumps(clips, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
    print(f"fixtures: {len(clips)} clips, {[(c['clip_id'], c['defective']) for c in clips]}")

    run_build_trials(raw, out, args.participants)
    check_trial_lists(out, args.participants, pairs=4)
    print(f"build_trials: {args.participants} participant lists validated "
          f"(4 defective + 4 clean overall, 2 + 2 per view, no repeats)")

    sessions = []
    for p in range(1, args.participants + 1):
        trials = json.loads((out / f"trials_p{p:02d}.json").read_text(encoding="utf-8"))["trials"]
        sessions.append(fake_session(trials, f"p{p:02d}", 0.8, seed=p))
    report = analysis.build_report(sessions)
    assert report["participants_complete"] == args.participants
    for key, block in report["comparisons"].items():
        assert "p" in block, f"{key}: comparison did not run"
    text = analysis.markdown(report)
    if args.participants < analysis.MIN_N_FOR_INFERENCE:
        assert "预实验口径" in text, "pilot banner missing for a small sample"
        assert f"{report['min_possible_p']:.4f}" in text, "minimum attainable p not shown"
        print(f"pilot guard: n={args.participants}, min possible p = "
              f"{report['min_possible_p']:.4f}, banner OK")
    print("analysis: " + text.splitlines()[0])
    for line in text.splitlines():
        if line.startswith("| 检出率") or line.startswith("| 误报率"):
            print("  " + line)

    if not args.keep:
        shutil.rmtree(work)
        print(f"cleaned {work}")
    else:
        print(f"kept {work}")
    print("SELFTEST OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())