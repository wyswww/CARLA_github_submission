"""Statistics for the first-person vs third-person evaluation study.

Reads every session file in ``outputs/efficiency/sessions/`` and reports, per
view: detection rate, false-alarm rate, accuracy, mean confidence and the
reaction time to a correct flag (measured from the hazard onset frame).  The
two views are compared per participant with an exact Wilcoxon signed-rank test
(2^n sign flips for n <= 16, normal approximation above that), with Cohen's dz
and a bootstrap confidence interval for the paired difference.

Usage
-----
  python scripts/efficiency/analyze_efficiency.py
  python scripts/efficiency/analyze_efficiency.py --demo          # validate the chain
  python scripts/efficiency/analyze_efficiency.py --json          # machine-readable
  python scripts/efficiency/analyze_efficiency.py --sessions DIR --out report.md

Only numpy is used: no scipy on this machine, so the rank test is implemented
here.  ``--demo`` fabricates sessions in memory, which keeps the statistics
pipeline testable before any participant is run.
"""

from __future__ import annotations

import argparse
import itertools
import json
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SESSIONS = ROOT / "outputs" / "efficiency" / "sessions"
# Below this many participants the exact two-sided Wilcoxon test cannot reach
# alpha = 0.05 at all: with n pairs its smallest possible p is 2 / 2**n, which
# is 0.0625 at n = 5 and 0.031 at n = 6.  Sessions under this bound are reported
# as a pilot: description, effect size and interval only, no significance claim.
MIN_N_FOR_INFERENCE = 6
METRICS = (
    ("detection_rate", "检出率", "越高越好"),
    ("false_alarm_rate", "误报率", "越低越好"),
    ("accuracy", "总正确率", "越高越好"),
    ("mean_confidence", "平均信心", "越高越好"),
    ("reaction_s", "反应时间 s", "越低越好"),
)


# ---------------------------------------------------------------- statistics
def wilcoxon_exact(diffs: np.ndarray) -> tuple[float, float, float]:
    """Exact two-sided Wilcoxon signed-rank test.

    Returns (W, p, z) where W is min(W+, W-).  Zero differences are dropped
    (Wilcoxon's original treatment).  Falls back to the normal approximation
    with tie and continuity correction for n > 16.
    """
    diffs = np.asarray([d for d in diffs if abs(d) > 1e-12], dtype=float)
    n = len(diffs)
    if n == 0:
        return 0.0, 1.0, 0.0
    ranks = _average_ranks(np.abs(diffs))
    positive = diffs > 0
    w_plus = ranks[positive].sum()
    w_minus = ranks[~positive].sum()
    w_obs = min(w_plus, w_minus)

    if n <= 16:
        count = 0
        hits = 0
        for signs in itertools.product((1, -1), repeat=n):
            mask = np.array(signs) > 0
            wp = ranks[mask].sum()
            wm = ranks.sum() - wp
            count += 1
            if min(wp, wm) <= w_obs + 1e-9:
                hits += 1
        p = hits / count
    else:
        mean = n * (n + 1) / 4.0
        var = n * (n + 1) * (2 * n + 1) / 24.0
        z = (w_obs - mean + 0.5) / np.sqrt(var)
        p = min(1.0, 2 * 0.5 * (1 + _erf(abs(z) / np.sqrt(2))))
    mean = n * (n + 1) / 4.0
    var = n * (n + 1) * (2 * n + 1) / 24.0
    z = (w_obs - mean) / np.sqrt(var)
    return float(w_obs), float(min(1.0, p)), float(z)


def _erf(x: float) -> float:
    # Abramowitz & Stegun 7.1.26, |error| < 1.5e-7
    sign = -1.0 if x < 0 else 1.0
    x = abs(x)
    t = 1.0 / (1.0 + 0.3275911 * x)
    y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t
                - 0.284496736) * t + 0.254829592) * t * np.exp(-x * x)
    return sign * y


def _average_ranks(values: np.ndarray) -> np.ndarray:
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=float)
    i = 0
    while i < len(values):
        j = i
        while j + 1 < len(values) and abs(values[order[j + 1]] - values[order[i]]) < 1e-12:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def bootstrap_ci(diffs: np.ndarray, n_boot: int = 5000, seed: int = 27) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    if len(diffs) < 2:
        return float("nan"), float("nan")
    means = [rng.choice(diffs, size=len(diffs), replace=True).mean() for _ in range(n_boot)]
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def min_two_sided_p(n: int) -> float:
    """Smallest attainable two-sided exact Wilcoxon p for n non-zero pairs."""
    if n <= 0:
        return 1.0
    return min(1.0, 2.0 / (2 ** n))


def paired_report(values_fp: list[float], values_tp: list[float]) -> dict:
    fp = np.asarray(values_fp, dtype=float)
    tp = np.asarray(values_tp, dtype=float)
    mask = ~(np.isnan(fp) | np.isnan(tp))
    fp, tp = fp[mask], tp[mask]
    n = len(fp)
    if n < 2:
        return {"n": n, "note": "样本不足，至少需要 2 名完成全部条件的被试"}
    diffs = fp - tp
    w, p, z = wilcoxon_exact(diffs)
    sd = float(np.std(diffs, ddof=1)) if n > 1 else float("nan")
    lo, hi = bootstrap_ci(diffs)
    return {
        "n": n,
        "fp_mean": float(fp.mean()),
        "tp_mean": float(tp.mean()),
        "diff_mean": float(diffs.mean()),
        "ci95": [lo, hi],
        "W": w,
        "p": p,
        "z": z,
        "dz": float(diffs.mean() / sd) if sd and not np.isnan(sd) else float("nan"),
        "r": float(abs(z) / np.sqrt(n)),
        "min_p": min_two_sided_p(n),
    }


# ---------------------------------------------------------------- data
def load_sessions(path: Path) -> list[dict]:
    sessions = []
    for file in sorted(path.glob("*.json")):
        try:
            payload = json.loads(file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if payload.get("trials") and payload.get("questionnaire") is not None:
            payload["_file"] = file.name
            sessions.append(payload)
    return sessions


def per_participant(session: dict) -> dict:
    buckets = defaultdict(list)
    for trial in session["trials"]:
        buckets[trial["view"]].append(trial)
    out = {}
    for view, trials in buckets.items():
        defective = [t for t in trials if t["defective"]]
        clean = [t for t in trials if not t["defective"]]
        hits = [t for t in defective if t.get("decision")]
        fas = [t for t in clean if t.get("decision")]
        correct = len(hits) + (len(clean) - len(fas))
        latencies = []
        for t in hits:
            if t.get("flagged") and t.get("first_press_s") is not None:
                onset = float(t.get("onset_frame", 0)) / float(t["fps"])
                latencies.append(max(0.0, float(t["first_press_s"]) - onset))
        out[view] = {
            "n_defective": len(defective),
            "n_clean": len(clean),
            "hits": len(hits),
            "false_alarms": len(fas),
            "detection_rate": len(hits) / len(defective) if defective else float("nan"),
            "false_alarm_rate": len(fas) / len(clean) if clean else float("nan"),
            "accuracy": correct / len(trials) if trials else float("nan"),
            "mean_confidence": float(np.mean([t["confidence"] for t in trials])) if trials else float("nan"),
            "reaction_s": float(np.median(latencies)) if latencies else float("nan"),
            "flagged_only": sum(1 for t in trials if t.get("flagged")),
            "spontaneous_rate": (sum(1 for t in trials if t.get("flagged")) / len(trials)) if trials else float("nan"),
        }
    return out


def demo_sessions(n_participants: int = 10, seed: int = 7) -> list[dict]:
    """Fabricate plausible sessions so the statistics path can be tested."""
    rng = np.random.default_rng(seed)
    sessions = []
    for p in range(n_participants):
        trials = []
        # Six defective and six clean, then split by position, so "defective"
        # and "view" are never confounded (each view gets 3 of each).
        flags = [True] * 6 + [False] * 6
        rng.shuffle(flags)
        for index, defective in enumerate(flags):
            trial_no = index + 1
            view = "fp" if (index + p) % 2 == 0 else "tp"
            base = 0.88 if view == "fp" else 0.62
            correct = rng.random() < base
            decision = correct if defective else not correct
            flagged = decision and rng.random() < (0.85 if view == "fp" else 0.7)
            lat = float(rng.normal(1.6 if view == "fp" else 2.5, 0.5)) if flagged else None
            trials.append({
                "trial_no": trial_no, "view": view, "defective": defective,
                "decision": bool(decision), "flagged": bool(flagged),
                "first_press_s": None if lat is None else max(0.2, lat + 3.0),
                "onset_frame": 36, "fps": 12.0,
                "confidence": int(np.clip(rng.normal(4.0 if view == "fp" else 3.2, 0.7), 1, 5)),
            })
        sessions.append({
            "participant": f"p{p + 1:02d}", "trials": trials, "aborted": False,
            "questionnaire": {"presence": 4, "confidence": 3, "fatigue": 3},
            "_file": f"demo_{p + 1:02d}.json",
        })
    return sessions


# ---------------------------------------------------------------- output
def build_report(sessions: list[dict]) -> dict:
    rows = {p["participant"]: per_participant(p) for p in sessions}
    rows = {k: v for k, v in rows.items() if "fp" in v and "tp" in v}
    metrics = {}
    if rows:
        for key, label, direction in METRICS:
            fp = [v["fp"][key] for v in rows.values()]
            tp = [v["tp"][key] for v in rows.values()]
            metrics[key] = dict(label=label, direction=direction, **paired_report(fp, tp))
    questionnaire = defaultdict(dict)
    for session in sessions:
        for key, value in (session.get("questionnaire") or {}).items():
            questionnaire[key][session["participant"]] = value
    per_view = {}
    for view in ("fp", "tp"):
        block = [v[view] for v in rows.values()]
        if not block:
            continue
        per_view[view] = {
            key: float(np.nanmean([b[key] for b in block]))
            for key in ("detection_rate", "false_alarm_rate", "accuracy",
                        "mean_confidence", "reaction_s")
        }
        per_view[view]["participants"] = len(block)
    return {
        "participants_complete": len(rows),
        "min_possible_p": min_two_sided_p(len(rows)),
        "pilot": len(rows) < MIN_N_FOR_INFERENCE,
        "per_view": per_view,
        "comparisons": metrics,
        "questionnaire": {k: dict(v) for k, v in questionnaire.items()},
        "per_participant": {k: v for k, v in rows.items()},
    }


def _fmt(value: float, *, percent: bool = False, digits: int = 2) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "—"
    return f"{value * 100:.1f}%" if percent else f"{value:.{digits}f}"


def markdown(report: dict, pilot: bool | None = None) -> str:
    names = {"fp": "第一人称", "tp": "第三人称"}
    n = report["participants_complete"]
    pilot = report.get("pilot", n < MIN_N_FOR_INFERENCE) if pilot is None else pilot
    lines = [f"完成双视角全部条件被试：{n} 人", ""]
    if not report["per_view"]:
        return "\n".join(lines + ["没有可用会话。"])

    if pilot:
        lines += [
            f"> **预实验口径（n={n}）**：精确 Wilcoxon 双侧检验在 n 人时最小可能 p = "
            f"2/2^{n} = {report['min_possible_p']:.4f}，**无法达到 0.05**。",
            "> 因此下表只报描述统计、效应量与 bootstrap 区间，p 值仅作参考，",
            "> 不写“显著”“提升 X% 且成立”这类结论。要下推断请补人到 6 人以上。",
            "",
        ]

    lines += ["| 视角 | 检出率 | 误报率 | 总正确率 | 平均信心 | 反应时间 s |",
              "|---|---:|---:|---:|---:|---:|"]
    for view, row in report["per_view"].items():
        lines.append(
            "| {name} | {det} | {fa} | {acc} | {conf} | {rt} |".format(
                name=names.get(view, view),
                det=_fmt(row["detection_rate"], percent=True),
                fa=_fmt(row["false_alarm_rate"], percent=True),
                acc=_fmt(row["accuracy"], percent=True),
                conf=_fmt(row["mean_confidence"]),
                rt=_fmt(row["reaction_s"]),
            )
        )

    lines += ["", "| 指标 | 第一人称 | 第三人称 | 差值 | 95% CI | p | dz |",
              "|---|---:|---:|---:|---|---:|---:|"]
    rate_keys = {"detection_rate", "false_alarm_rate", "accuracy"}
    for key, block in report["comparisons"].items():
        if "p" not in block:
            lines.append(f"| {block['label']} | — | — | — | — | — | — |")
            continue
        percent = key in rate_keys
        scale = 100 if percent else 1
        unit = "%" if percent else ""
        lo, hi = block["ci95"]
        lines.append(
            f"| {block['label']} | {block['fp_mean']*scale:.2f}{unit} | "
            f"{block['tp_mean']*scale:.2f}{unit} | {block['diff_mean']*scale:+.2f}{unit} | "
            f"[{lo*scale:+.2f}, {hi*scale:+.2f}]{unit} | {block['p']:.3f} | {block['dz']:+.2f} |"
        )
    lines += ["", "差值 = 第一人称 − 第三人称；p 为精确 Wilcoxon 符号秩检验（双侧）；",
              "dz = 配对差值均值 / 差值标准差；反应时间仅统计正确检出且按过空格的试次。"]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=Path, default=DEFAULT_SESSIONS)
    ap.add_argument("--demo", action="store_true", help="use fabricated sessions")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--pilot", action="store_true",
                    help="force the pilot wording (description + interval, no significance claim)")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    if args.demo:
        sessions = demo_sessions()
        print("（--demo：使用合成会话验证统计链路，数字不代表真实结果）\n")
    else:
        if not args.sessions.exists():
            raise SystemExit(f"missing {args.sessions}; run run_session.py first")
        sessions = load_sessions(args.sessions)
        if not sessions:
            raise SystemExit(f"no complete session files in {args.sessions}")

    report = build_report(sessions)
    text = json.dumps(report, ensure_ascii=False, indent=2) if args.json else markdown(report, pilot=args.pilot or None)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"\n-> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())