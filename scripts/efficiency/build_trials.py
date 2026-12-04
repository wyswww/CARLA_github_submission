"""Turn raw dual-view recordings into the trial list used by the evaluation study.

Steps
1. read ``clips_raw/index.json``;
2. group clips by scenario and pair one defective run with one clean run;
3. cut every recording to a common window around the hazard onset
   (default 3 s before, 5 s after) and copy the frames into ``stimuli/``;
4. for each participant, split every pair across the two views in alternating
   order, so no participant sees the same recording twice but every participant
   sees both views with the same number of defective and clean clips;
5. write ``stimuli/trials_<participant>.json``, shuffled with a fixed seed.

Usage
-----
  python scripts/efficiency/build_trials.py --participants 12
  python scripts/efficiency/build_trials.py --before 3 --after 5 --seed 27
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RAW = ROOT / "outputs" / "efficiency" / "clips_raw"


def cut_window(frame_times, onset, before, after):
    """Frame indices covering [onset-before, onset+after]."""
    if not frame_times:
        return 0, 0
    start_t = max(0.0, (onset if onset is not None else frame_times[0] + before) - before)
    end_t = start_t + before + after
    idx = [i for i, t in enumerate(frame_times) if start_t <= t <= end_t]
    if not idx:
        return 0, min(len(frame_times), int(round((before + after) * 12)))
    return idx[0], idx[-1] + 1


def materialise(clip, view, lo, hi, out_root: Path) -> tuple[Path, int]:
    src = Path(clip["_dir"]) / view
    dst = out_root / clip["clip_id"] / view
    dst.mkdir(parents=True, exist_ok=True)
    names = sorted(p.name for p in src.glob("*.jpg"))
    kept = names[lo:hi]
    for new_idx, name in enumerate(kept):
        shutil.copyfile(src / name, dst / f"{new_idx:06d}.jpg")
    return dst, len(kept)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    ap.add_argument("--out", type=Path, default=ROOT / "outputs" / "efficiency" / "stimuli")
    ap.add_argument("--participants", type=int, default=12)
    ap.add_argument("--before", type=float, default=3.0)
    ap.add_argument("--after", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=27)
    args = ap.parse_args()

    index_path = args.raw / "index.json"
    if not index_path.exists():
        raise SystemExit(f"missing {index_path}; run record_clips.py first")
    clips = json.loads(index_path.read_text(encoding="utf-8"))
    for clip in clips:
        clip["_dir"] = str(args.raw / clip["clip_id"])

    by_scenario = defaultdict(lambda: {"defective": [], "clean": []})
    for clip in clips:
        by_scenario[clip["scenario"]]["defective" if clip["defective"] else "clean"].append(clip)

    pairs = []
    for scenario, bucket in sorted(by_scenario.items()):
        n = min(len(bucket["defective"]), len(bucket["clean"]))
        if n == 0:
            print(f"[skip] {scenario}: need at least one defective and one clean run")
            continue
        for i in range(n):
            pairs.append({
                "pair_id": f"{scenario}_{i + 1}",
                "scenario": scenario,
                "defective": bucket["defective"][i],
                "clean": bucket["clean"][i],
            })
    if not pairs:
        raise SystemExit("no usable pair: every scenario needs both a defective and a clean run")
    if len(pairs) % 2:
        print(f"[warn] {len(pairs)} pairs is odd: the two views cannot hold the same "
              f"number of defective clips. Add one more pair (record one more scenario) "
              f"for a balanced design.")

    # Cut both members of a pair to the same window length so trials are comparable.
    stimuli = []
    for pair in pairs:
        windows = {}
        for role in ("defective", "clean"):
            clip = pair[role]
            lo, hi = cut_window(clip["frame_times"], clip.get("event_onset_s"),
                                args.before, args.after)
            windows[role] = (lo, hi, clip)
        length = min(windows["defective"][1] - windows["defective"][0],
                     windows["clean"][1] - windows["clean"][0])
        if length <= 0:
            print(f"[skip] {pair['pair_id']}: empty window")
            continue
        for role in ("defective", "clean"):
            lo, hi, clip = windows[role]
            onset = clip.get("event_onset_s")
            onset_frame = 0
            if onset is not None and clip["frame_times"]:
                onset_frame = max(0, min(length - 1,
                                         int(round((onset - clip["frame_times"][lo])
                                                   * clip["fps"]))))
            for view in ("fp", "tp"):
                dst, frames = materialise(clip, view, lo, lo + length, args.out)
                if frames != length:
                    print(f"[warn] {clip['clip_id']}/{view}: {frames} frames, expected {length}")
                stimuli.append({
                    "stim_id": f"{clip['clip_id']}_{view}",
                    "pair_id": pair["pair_id"],
                    "scenario": pair["scenario"],
                    "clip_id": clip["clip_id"],
                    "view": view,
                    "defective": bool(clip["defective"]),
                    "defect_kinds": clip["defect_kinds"],
                    "frames_dir": str(dst),
                    "frames": frames,
                    "fps": clip["fps"],
                    "onset_frame": onset_frame,
                })

    by_pair = defaultdict(dict)
    for stim in stimuli:
        by_pair[stim["pair_id"]][stim["view"], stim["defective"]] = stim

    manifest = {
        "before_s": args.before,
        "after_s": args.after,
        "fps": stimuli[0]["fps"] if stimuli else 12,
        "pairs": [p["pair_id"] for p in pairs],
        "stimuli": stimuli,
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rng_master = random.Random(args.seed)
    written = 0
    for participant in range(1, args.participants + 1):
        rng = random.Random(rng_master.randrange(1 << 30))
        trials = []
        for pair in pairs:
            if pair["pair_id"] not in by_pair:
                continue
            flip = (participant + pairs.index(pair)) % 2 == 0
            # defective goes to fp when flip, otherwise to tp
            d_view, c_view = ("fp", "tp") if flip else ("tp", "fp")
            for role, view in (("defective", d_view), ("clean", c_view)):
                stim = by_pair[pair["pair_id"]].get((view, role == "defective"))
                if stim:
                    trials.append(dict(stim, practice=False))
        if not trials:
            continue
        rng.shuffle(trials)
        for i, trial in enumerate(trials):
            trial["trial_no"] = i + 1
        path = args.out / f"trials_p{participant:02d}.json"
        path.write_text(json.dumps({"participant": f"p{participant:02d}",
                                    "trials": trials}, ensure_ascii=False, indent=2)
                        + "\n", encoding="utf-8")
        written += 1
        n_def = sum(t["defective"] for t in trials)
        views = defaultdict(lambda: [0, 0])
        for t in trials:
            views[t["view"]][0 if t["defective"] else 1] += 1
        print(f"{path.name}: {len(trials)} trials, defective={n_def}, "
              f"fp={views['fp'][0]}D/{views['fp'][1]}C tp={views['tp'][0]}D/{views['tp'][1]}C")

    print(f"\n{len(stimuli)} stimuli, {written} participant lists -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())