"""Paired comparison of two programs run on the same 220 (scenario, repeat) cells.

Both datasets are keyed by ``(scenario, repeat)``, so the two runs of a cell are
paired: same scenario, same randomisation seed, only the driving program differs.
That makes McNemar's test the right test for "did the new program pass more
runs?", instead of comparing two marginal percentages that ignore the pairing.

Usage
-----
  python scripts/compare_programs.py
  python scripts/compare_programs.py --a data/algorithm_20.json --b data/rule_20.json --json
  python scripts/compare_programs.py --metric ego_collision   # compare collision runs instead

``--metric passed`` (default) compares safety pass; ``--metric ego_collision``
compares the runs that produced an ego impact, where "better" means fewer.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_A = ROOT / "data" / "algorithm_20.json"
DEFAULT_B = ROOT / "data" / "rule_20.json"


def load(path: Path, metric: str) -> dict[tuple, bool]:
    runs = json.loads(path.read_text(encoding="utf-8"))["runs"]
    out = {}
    for run in runs:
        key = (run["scenario"], run.get("repeat", 0))
        if metric == "passed":
            out[key] = bool(run.get("passed"))
        elif metric == "ego_collision":
            out[key] = int(run.get("ego_impact_count") or 0) > 0
        else:
            raise SystemExit(f"unknown metric {metric}")
    return out


def mcnemar_exact(b: int, c: int) -> float:
    """Exact two-sided binomial test on the discordant pairs."""
    m = b + c
    if m == 0:
        return 1.0
    tail = sum(math.comb(m, i) for i in range(0, min(b, c) + 1)) / (2 ** m)
    return min(1.0, 2 * tail)


def compare(a: dict, b: dict, better: str = "higher") -> dict:
    if set(a) != set(b):
        missing = set(a) ^ set(b)
        raise SystemExit(f"datasets are not paired; {len(missing)} keys differ, e.g. {sorted(missing)[:3]}")
    keys = sorted(a)
    both = sum(1 for k in keys if a[k] and b[k])
    only_a = sum(1 for k in keys if a[k] and not b[k])
    only_b = sum(1 for k in keys if b[k] and not a[k])
    neither = sum(1 for k in keys if not a[k] and not b[k])
    p = mcnemar_exact(only_a, only_b)
    # "gain" is always expressed as B improving over A
    gain = (only_b - only_a) if better == "higher" else (only_a - only_b)
    per_scenario = defaultdict(lambda: {"a": 0, "b": 0, "n": 0})
    for k in keys:
        cell = per_scenario[k[0]]
        cell["n"] += 1
        cell["a"] += int(a[k])
        cell["b"] += int(b[k])
    return {
        "n": len(keys),
        "both": both,
        "only_a": only_a,
        "only_b": only_b,
        "neither": neither,
        "p_mcnemar": p,
        "net_gain_runs": gain,
        "net_gain_pp": round(gain / len(keys) * 100, 1),
        "rate_a": round(sum(a.values()) / len(keys), 4),
        "rate_b": round(sum(b.values()) / len(keys), 4),
        "per_scenario": dict(per_scenario),
    }


def markdown(result: dict, metric: str, label_a: str, label_b: str) -> str:
    unit = "通过" if metric == "passed" else "发生自车碰撞"
    lines = [
        f"配对单元：{result['n']} 个（场景 × 重复次数），只有被测程序不同。",
        "",
        "| | 计数 |",
        "|---|---:|",
        f"| 两者都{unit} | {result['both']} |",
        f"| 仅 {label_a} {unit} | {result['only_a']} |",
        f"| 仅 {label_b} {unit} | {result['only_b']} |",
        f"| 两者都未{unit} | {result['neither']} |",
        "",
        f"| 指标 | {label_a} | {label_b} |",
        "|---|---:|---:|",
        f"| 比例 | {result['rate_a']*100:.1f}% | {result['rate_b']*100:.1f}% |",
        f"| 净变化 | — | {result['net_gain_runs']:+d} 次（{result['net_gain_pp']:+.1f} pp） |",
        f"| McNemar 精确 p | — | {result['p_mcnemar']:.4f} |",
        "",
        "| 场景 | " + label_a + " | " + label_b + " | 差 |",
        "|---|---:|---:|---:|",
    ]
    for scenario, cell in sorted(result["per_scenario"].items()):
        lines.append(f"| `{scenario}` | {cell['a']}/{cell['n']} | {cell['b']}/{cell['n']} | "
                     f"{cell['b'] - cell['a']:+d} |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", type=Path, default=DEFAULT_A, help="baseline dataset")
    ap.add_argument("--b", type=Path, default=DEFAULT_B, help="candidate dataset")
    ap.add_argument("--label-a", default="纯追踪基线")
    ap.add_argument("--label-b", default="规则式程序")
    ap.add_argument("--metric", choices=("passed", "ego_collision"), default="passed")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    a = load(args.a, args.metric)
    b = load(args.b, args.metric)
    better = "higher" if args.metric == "passed" else "lower"
    result = compare(a, b, better=better)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(markdown(result, args.metric, args.label_a, args.label_b))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())