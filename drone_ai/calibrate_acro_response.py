"""In-game control-response calibration for FPV Kamikaze Drone (system identification from the camera image).

Usage (in a live Kamikaze flight, window focused, flying straight at a safe altitude):
    F7  = run the next test block (pitch -> roll -> yaw), ~7-10 s each
    F8  = finish early and save
    F12 = emergency abort (releases keys, saves what was measured)

During a block: keep holding W as usual for altitude, DO NOT touch the mouse or A/D.
"""

from __future__ import annotations

import argparse
import ctypes
import json
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from src.control.acro_calibration import (
    FrameMotion,
    TrialResult,
    TrialSpec,
    analyze_trial,
    build_flow_mask,
    estimate_frame_motion,
    integrate_motion,
    result_to_dict,
    summarize_calibration,
)
from src.game_controller import _is_game_window_focused, _send_relative_mouse_move
from src.screen_capture import ScreenCapture


VK_CODES = {"f7": 0x76, "f8": 0x77, "f12": 0x7B}
WINDOW_KEYWORDS = ("FPVKamikazeDrone", "FPV Kamikaze")

# Each block alternates an impulse with its opposite so the drone returns to its original attitude.
BLOCKS: Dict[str, List[Tuple[str, float]]] = {
    "pitch": [
        ("mouse_dy", -15), ("mouse_dy", 15),
        ("mouse_dy", -30), ("mouse_dy", 30),
        ("mouse_dy", -50), ("mouse_dy", 50),
    ],
    "roll": [
        ("mouse_dx", 15), ("mouse_dx", -15),
        ("mouse_dx", 30), ("mouse_dx", -30),
        ("mouse_dx", 50), ("mouse_dx", -50),
    ],
    "yaw": [
        ("key_d", 0.08), ("key_a", 0.08),
        ("key_a", 0.16), ("key_d", 0.16),
        ("key_d", 0.25), ("key_a", 0.25),
    ],
}
BLOCK_NAMES_RU = {"pitch": "ТАНГАЖ (мышь вверх/вниз)", "roll": "КРЕН (мышь влево/вправо)", "yaw": "РЫСКАНИЕ (A / D)"}


def _vk_down(name: str) -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(VK_CODES[name]) & 0x8000)
    except Exception:
        return False


def _beep(freq: int, ms: int) -> None:
    try:
        import winsound

        threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()
    except Exception:
        pass


class KeyPulser:
    """Press a key now and release it after an exact duration in a background thread."""

    def __init__(self) -> None:
        import pydirectinput

        pydirectinput.PAUSE = 0.0
        self._pdi = pydirectinput

    def pulse(self, key: str, duration_s: float) -> None:
        self._pdi.keyDown(key)
        t_end = time.perf_counter() + float(duration_s)

        def _release() -> None:
            while True:
                rem = t_end - time.perf_counter()
                if rem <= 0:
                    break
                time.sleep(min(rem, 0.003))
            self._pdi.keyUp(key)

        threading.Thread(target=_release, daemon=True).start()

    def release_all(self) -> None:
        for k in ("a", "d"):
            try:
                self._pdi.keyUp(k)
            except Exception:
                pass


def _send_impulse(spec: TrialSpec, pulser: KeyPulser) -> None:
    if spec.channel == "mouse_dy":
        _send_relative_mouse_move(0, int(spec.magnitude))
    elif spec.channel == "mouse_dx":
        _send_relative_mouse_move(int(spec.magnitude), 0)
    elif spec.channel == "key_d":
        pulser.pulse("d", spec.magnitude)
    elif spec.channel == "key_a":
        pulser.pulse("a", spec.magnitude)


def _save_plot(path: Path, t: np.ndarray, ex: np.ndarray, ey: np.ndarray, roll: np.ndarray, trials: List[TrialSpec]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if len(t) == 0:
        return
    if trials:
        t_min = min(s.t_send for s in trials) - 1.5
        t_max = max(s.t_send for s in trials) + 2.0
        keep = (t >= t_min) & (t <= t_max)
        if keep.sum() >= 4:
            t, ex, ey, roll = t[keep], ex[keep], ey[keep], roll[keep]
    t_rel = t - t[0]
    fig, axes = plt.subplots(3, 1, figsize=(14, 9), sharex=True)
    colors = {"mouse_dy": "tab:blue", "mouse_dx": "tab:green", "key_d": "tab:red", "key_a": "tab:orange"}
    for ax, track, label in ((axes[0], ex, "ex (сдвиг сцены по X)"), (axes[1], ey, "ey (сдвиг сцены по Y)"), (axes[2], roll, "крен камеры, град")):
        ax.plot(t_rel, track, lw=1.2, color="black")
        ax.set_ylabel(label)
        ax.grid(alpha=0.3)
        for s in trials:
            x = s.t_send - t[0]
            ax.axvline(x, color=colors.get(s.channel, "gray"), alpha=0.6, lw=1)
    for s in trials:
        axes[0].annotate(f"{s.channel}\n{s.signed_input:+g}", (s.t_send - t[0], axes[0].get_ylim()[1]), fontsize=7, rotation=90, va="top")
    axes[2].set_xlabel("время, с")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _print_block_results(results: List[TrialResult]) -> None:
    for r in results:
        flag = "OK " if r.valid else "BAD"
        print(
            f"   [{flag}] {r.channel:8s} {r.signed_input:+7.2f} -> "
            f"ex={r.resp_ex:+.3f} ey={r.resp_ey:+.3f} крен={r.resp_roll_deg:+6.2f}° "
            f"задержка={r.delay_s if r.delay_s is not None else '-'} кадров={r.frames_used}",
            flush=True,
        )


def _save_all(
    out_root: Path,
    run_dir: Path,
    times: List[float],
    motions: List[FrameMotion],
    trials: List[TrialSpec],
    meta: Dict[str, object],
    write_plot: bool = True,
) -> Dict[str, object]:
    run_dir.mkdir(parents=True, exist_ok=True)
    t, ex, ey, roll, valid = integrate_motion(times, motions)
    results = [analyze_trial(s, t, ex, ey, roll, valid) for s in trials]
    summary = summarize_calibration(results)
    with (run_dir / "motion.jsonl").open("w", encoding="utf-8") as fh:
        for ti, m in zip(times, motions):
            fh.write(json.dumps({"t": round(ti, 4), **{k: (round(v, 5) if isinstance(v, float) else v) for k, v in m.__dict__.items()}}) + "\n")
    (run_dir / "trials.json").write_text(
        json.dumps([result_to_dict(r) for r in results], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    payload = {"meta": meta, "summary": summary}
    (run_dir / "calibration.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if write_plot:
        try:
            _save_plot(run_dir / "calibration_plot.png", t, ex, ey, roll, trials)
        except Exception as exc:
            print(f"[WARN] График не сохранён: {exc}", flush=True)
    latest = out_root / "latest"
    try:
        if latest.exists():
            shutil.rmtree(latest)
        shutil.copytree(run_dir, latest)
    except Exception:
        pass
    return payload


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="FPV Kamikaze Drone in-game control response calibration.")
    p.add_argument("--size", nargs=2, type=int, default=[640, 360], help="Capture size (W H).")
    p.add_argument("--monitor", type=int, default=1)
    p.add_argument("--spacing", type=float, default=1.1, help="Seconds between impulses.")
    p.add_argument("--blocks", nargs="+", default=["pitch", "roll", "yaw"], choices=list(BLOCKS.keys()))
    p.add_argument("--out", default="data/calibration")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    w, h = int(args.size[0]), int(args.size[1])
    out_root = Path(args.out)
    run_dir = out_root / time.strftime("run_%Y%m%d_%H%M%S")
    mask = build_flow_mask(w, h)
    pulser = KeyPulser()

    print("=" * 72)
    print(" КАЛИБРОВКА УПРАВЛЕНИЯ FPV Kamikaze Drone")
    print("  1. Взлети на камикадзе, набери высоту 60+ м над открытым местом.")
    print("  2. Лети ровно, держи W как обычно. Мышь и A/D НЕ трогай во время блока.")
    print(f"  3. F7 = следующий блок ({' -> '.join(BLOCK_NAMES_RU[b] for b in args.blocks)})")
    print("     Между блоками можно выровняться вручную, потом снова F7.")
    print("  F8 = закончить и сохранить, F12 = аварийная остановка.")
    print("=" * 72, flush=True)

    times: List[float] = []
    motions: List[FrameMotion] = []
    trials: List[TrialSpec] = []
    block_idx = 0
    running = False
    schedule: List[Tuple[float, TrialSpec]] = []
    block_trials: List[TrialSpec] = []
    block_end_t = 0.0
    prev_gray: Optional[np.ndarray] = None
    prev_keys = {"f7": False, "f8": False}
    fps_frames = 0
    fps_t0 = time.perf_counter()
    last_status = 0.0
    meta: Dict[str, object] = {"capture_size": [w, h], "spacing_s": args.spacing, "blocks": args.blocks}

    try:
        with ScreenCapture(
            monitor_index=args.monitor,
            target_size=(w, h),
            auto_detect_window=True,
            preserve_hot_peaks=False,
        ) as cap:
            if cap.window_rect is None:
                print("[WARN] Окно игры не найдено — захватываю весь монитор.", flush=True)
            while True:
                if _vk_down("f12"):
                    print("\n[F12] Аварийная остановка.", flush=True)
                    pulser.release_all()
                    break
                frame = cap.capture()
                now = time.perf_counter()
                gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
                motion = (
                    estimate_frame_motion(prev_gray, gray, mask)
                    if prev_gray is not None
                    else FrameMotion(0.0, 0.0, 0.0, 1.0, 0, False)
                )
                prev_gray = gray
                times.append(now)
                motions.append(motion)
                fps_frames += 1

                keys_now = {k: _vk_down(k) for k in prev_keys}
                pressed = {k: keys_now[k] and not prev_keys[k] for k in prev_keys}
                prev_keys = keys_now
                focused = _is_game_window_focused(WINDOW_KEYWORDS)

                if not running:
                    if pressed["f8"]:
                        print("\n[F8] Завершение.", flush=True)
                        break
                    if pressed["f7"]:
                        if not focused:
                            print("[!] Окно игры не в фокусе — кликни в игру и снова F7.", flush=True)
                        elif block_idx >= len(args.blocks):
                            print("[i] Все блоки пройдены. F8 — сохранить.", flush=True)
                        else:
                            bname = args.blocks[block_idx]
                            t_first = now + 0.6
                            schedule = [
                                (t_first + i * args.spacing, TrialSpec(block=bname, channel=ch, magnitude=float(mag)))
                                for i, (ch, mag) in enumerate(BLOCKS[bname])
                            ]
                            block_trials = []
                            block_end_t = schedule[-1][0] + args.spacing
                            running = True
                            _beep(900, 120)
                            print(f"\n>>> Блок {block_idx + 1}/{len(args.blocks)}: {BLOCK_NAMES_RU[bname]} "
                                  f"(~{block_end_t - now:.0f} с). Руки с мыши!", flush=True)
                    if now - last_status > 3.0:
                        fps = fps_frames / max(1e-3, now - fps_t0)
                        print(f"   ожидание F7 | захват {fps:.0f} FPS | фокус={'да' if focused else 'НЕТ'}", flush=True)
                        last_status = now
                        fps_frames, fps_t0 = 0, now
                else:
                    if not focused:
                        pulser.release_all()
                        running = False
                        trials = [s for s in trials if s not in block_trials]
                        print("[!] Потерян фокус окна — блок отменён. Вернись в игру и F7.", flush=True)
                        continue
                    while schedule and now >= schedule[0][0]:
                        _, spec = schedule.pop(0)
                        spec.t_send = time.perf_counter()
                        _send_impulse(spec, pulser)
                        block_trials.append(spec)
                        trials.append(spec)
                    if not schedule and now >= block_end_t:
                        running = False
                        _beep(600, 180)
                        t, ex, ey, roll, valid = integrate_motion(times, motions)
                        res = [analyze_trial(s, t, ex, ey, roll, valid) for s in block_trials]
                        print(f"<<< Блок «{BLOCK_NAMES_RU[block_trials[0].block]}» завершён:", flush=True)
                        _print_block_results(res)
                        block_idx += 1
                        _save_all(out_root, run_dir, times, motions, trials, meta, write_plot=False)
                        if block_idx >= len(args.blocks):
                            print("\nВсе блоки пройдены — сохраняю результат.", flush=True)
                            break
                        print("Выровняйся, затем F7 — следующий блок (F8 — закончить).", flush=True)
    except Exception as exc:
        print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
    finally:
        pulser.release_all()

    if not trials:
        print("Нет измерений — ничего не сохранено.")
        return 1
    if len(times) > 1:
        meta["capture_fps"] = round((len(times) - 1) / max(1e-3, times[-1] - times[0]), 1)
    payload = _save_all(out_root, run_dir, times, motions, trials, meta)
    print("\n=== ИТОГ КАЛИБРОВКИ ===")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))
    print(f"\nСохранено: {run_dir.resolve()}  (копия: {(out_root / 'latest').resolve()})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
