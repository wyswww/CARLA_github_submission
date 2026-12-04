"""Participant-facing session app for the first-person vs third-person study.

One participant, one sitting, no experimenter input beyond starting the app.

Per trial
  1. a fixation screen: 按空格开始;
  2. the clip plays once, no pause, no replay;
  3. during playback SPACE marks "我发现了问题"; the frame index at the press is
     the reaction time (frame / fps), so it does not depend on wall-clock jitter;
  4. after playback the participant answers 有问题 Y / 没问题 N;
  5. then rates confidence 1-5.

Output: sessions/<participant>_<timestamp>.json with one record per trial plus
the closing questionnaire (临场感 / 判断信心 / 疲劳, 1-5, per view).

Usage
-----
  python scripts/efficiency/run_session.py --participant p01
  python scripts/efficiency/run_session.py --participant p01 \\
      --trials outputs/efficiency/stimuli/trials_p01.json
  python scripts/efficiency/run_session.py --participant p01 --windowed
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pygame

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TRIALS = ROOT / "outputs" / "efficiency" / "stimuli"
DEFAULT_SESSIONS = ROOT / "outputs" / "efficiency" / "sessions"

BG = (18, 18, 20)
FG = (236, 236, 236)
ACCENT = (90, 200, 160)
WARN = (230, 120, 100)

QUESTIONNAIRE = [
    ("presence", "这个视角让你觉得自己在车里/路边吗？（1 完全不像 - 5 非常像）"),
    ("confidence", "这个视角下你对自己判断的把握有多大？（1 很低 - 5 很高）"),
    ("fatigue", "这个视角下连续看片段有多累？（1 很轻松 - 5 很累）"),
]


def draw_text(screen, font, lines, y=120, color=FG, gap=14):
    for line in lines:
        surface = font.render(line, True, color)
        rect = surface.get_rect(center=(screen.get_width() // 2, y))
        screen.blit(surface, rect)
        y += surface.get_height() + gap
    return y


def wait_for(screen, clock, keys: set[int]) -> int | None:
    """Block until one of ``keys`` is pressed; None on window close / Esc."""
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return None
                if event.key in keys:
                    return event.key
        clock.tick(30)


def play_clip(screen, clock, font, trial, show_progress=False):
    """Play the clip; return (first_press_s or None, aborted)."""
    frames_dir = Path(trial["frames_dir"])
    names = sorted(p.name for p in frames_dir.glob("*.jpg"))
    if not names:
        return None, True
    fps = float(trial["fps"])
    interval = 1.0 / fps
    first_press = None
    started = time.monotonic()
    aborted = False
    for index, name in enumerate(names):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return first_press, True
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return first_press, True
                if event.key == pygame.K_SPACE and first_press is None:
                    first_press = round(index / fps, 3)
        image = pygame.image.load(str(frames_dir / name))
        screen.fill(BG)
        screen.blit(image, image.get_rect(center=(screen.get_width() // 2,
                                                  screen.get_height() // 2)))
        if show_progress:
            bar = int(screen.get_width() * index / len(names))
            pygame.draw.rect(screen, ACCENT, (0, screen.get_height() - 6,
                                              bar, 6))
        pygame.display.flip()
        target = started + (index + 1) * interval
        remaining_ms = int((target - time.monotonic()) * 1000)
        if remaining_ms > 0:
            pygame.time.wait(remaining_ms)
    return first_press, aborted


def run(screen, clock, font, small, participant: str, trials: list[dict]) -> dict:
    records = []
    total = len(trials)
    for trial in trials:
        screen.fill(BG)
        draw_text(screen, font, [
            f"{trial['trial_no']} / {total}",
            "",
            "片段即将播放。发现问题时按 空格。",
            "",
            "按 空格 开始",
        ], y=150)
        pygame.display.flip()
        if wait_for(screen, clock, {pygame.K_SPACE}) is None:
            return {"participant": participant, "aborted": True, "trials": records}

        press, aborted = play_clip(screen, clock, font, trial)
        if aborted:
            return {"participant": participant, "aborted": True, "trials": records}

        screen.fill(BG)
        pre = "你已按过空格。" if press is not None else ""
        draw_text(screen, font, [
            "这个片段里有没有安全问题（碰撞、违规、危险接近）？",
            "",
            "Y = 有问题　　N = 没问题",
            "",
            pre,
        ], y=150, color=WARN if pre else FG)
        pygame.display.flip()
        answer = wait_for(screen, clock, {pygame.K_y, pygame.K_n})
        if answer is None:
            return {"participant": participant, "aborted": True, "trials": records}

        screen.fill(BG)
        draw_text(screen, font, ["你对这个判断有多确定？", "", "1 很不确定 … 5 很确定"],
                  y=170)
        pygame.display.flip()
        confidence = wait_for(screen, clock,
                              {pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5})
        if confidence is None:
            return {"participant": participant, "aborted": True, "trials": records}

        records.append({
            "trial_no": trial["trial_no"],
            "stim_id": trial["stim_id"],
            "pair_id": trial["pair_id"],
            "scenario": trial["scenario"],
            "view": trial["view"],
            "defective": bool(trial["defective"]),
            "defect_kinds": trial.get("defect_kinds", []),
            "onset_frame": trial.get("onset_frame", 0),
            "fps": trial["fps"],
            "frames": trial.get("frames"),
            "flagged": press is not None,
            "first_press_s": press,
            "decision": answer == pygame.K_y,
            "confidence": confidence - pygame.K_1 + 1,
        })
    return {"participant": participant, "aborted": False, "trials": records}


def questionnaire(screen, clock, font) -> dict:
    answers = {}
    for key, question in QUESTIONNAIRE:
        screen.fill(BG)
        draw_text(screen, font, [question, "", "1　2　3　4　5"], y=170)
        pygame.display.flip()
        answer = wait_for(screen, clock,
                          {pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5})
        if answer is None:
            break
        answers[key] = answer - pygame.K_1 + 1
    return answers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--participant", required=True)
    ap.add_argument("--trials", type=Path, default=None)
    ap.add_argument("--sessions", type=Path, default=DEFAULT_SESSIONS)
    ap.add_argument("--windowed", action="store_true", help="use a resizable window instead of 960x540")
    args = ap.parse_args()

    trials_path = args.trials or DEFAULT_TRIALS / f"trials_{args.participant}.json"
    if not trials_path.exists():
        raise SystemExit(f"missing trial list {trials_path}; run build_trials.py first")
    payload = json.loads(trials_path.read_text(encoding="utf-8"))
    trials = payload["trials"]
    missing = [t["stim_id"] for t in trials if not Path(t["frames_dir"]).exists()]
    if missing:
        raise SystemExit("missing stimulus folders: " + ", ".join(missing[:3]))

    pygame.init()
    pygame.display.set_caption(f"视角对照评估 - {args.participant}")
    flags = pygame.RESIZABLE if args.windowed else 0
    screen = pygame.display.set_mode((960, 540), flags)
    clock = pygame.time.Clock()
    font = pygame.font.SysFont("microsoftyahei,simhei,arial", 24)
    small = pygame.font.SysFont("microsoftyahei,simhei,arial", 18)

    screen.fill(BG)
    draw_text(screen, font, [
        "接下来会播放若干段驾驶片段。",
        "",
        "· 每段只看一次，不能暂停或回放；",
        "· 发现问题（碰撞、闯红灯、压线、危险接近）时立刻按 空格；",
        "· 片段结束后回答有无问题，并给判断的确定程度打分。",
        "",
        f"共 {len(trials)} 段，约 {len(trials) * 14 // 60 + 1} 分钟。",
        "",
        "准备好了按 空格 开始。",
    ], y=100)
    pygame.display.flip()
    if wait_for(screen, clock, {pygame.K_SPACE}) is None:
        pygame.quit()
        return 1

    result = run(screen, clock, font, small, args.participant, trials)
    result["questionnaire"] = questionnaire(screen, clock, font)
    result["trials_file"] = str(trials_path)
    result["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    args.sessions.mkdir(parents=True, exist_ok=True)
    out = args.sessions / f"{args.participant}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pygame.quit()

    done = len(result["trials"])
    print(f"{done}/{len(trials)} trials recorded -> {out}")
    if result.get("aborted"):
        print("session aborted early; the file keeps what was completed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())