"""Passive human-in-the-loop coach recorder for cover targets, kills, and Kamikaze RGB sorties."""

from __future__ import annotations

import argparse
from collections import deque
import sys
import threading
import time
from typing import Deque, Optional, Sequence, Set, Tuple

from src.detection.coach_capture import CoachSessionManager
from src.screen_capture import ScreenCapture
from src.utils.recon_feedback import ReconConsoleProgress, SoundNotifier

_TRACKED_KEYS = {"w", "a", "s", "d", "q", "e", "r", "f", "space", "ctrl", "shift"}


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for the passive manual-flight coach recorder."""
    parser = argparse.ArgumentParser(
        description="Passive coach recorder: F6 cover, F7 outdoor, F8 eliminated, R switch, F10 stop."
    )
    parser.add_argument(
        "--cover-dataset",
        type=str,
        default=r"D:\drone_ai_demos\thermal_floor4_cover",
        help="YOLO dataset directory for Floor 4 cover/outdoor thermal frames.",
    )
    parser.add_argument(
        "--kamikaze-dir",
        type=str,
        default=r"D:\drone_ai_demos\kamikaze_rgb_demos",
        help="Output directory for compressed color Kamikaze RGB sorties and input logs.",
    )
    parser.add_argument(
        "--session-dir",
        type=str,
        default=r"D:\drone_ai_demos\coach_session",
        help="Session directory for kill_log.jsonl, after_kill frames, and labeled preview snapshots.",
    )
    parser.add_argument("--size", type=int, nargs=2, default=[960, 540], metavar=("W", "H"))
    parser.add_argument("--monitor", type=int, default=1, help="Fallback monitor index.")
    parser.add_argument("--kamikaze-fps", type=float, default=4.0, help="Color RGB capture FPS (default: 4.0).")
    parser.add_argument("--jpeg-quality", type=int, default=82, help="JPEG quality 40..95 (default: 82).")
    parser.add_argument(
        "--min-free-gb",
        type=float,
        default=2.5,
        help="Minimum free GB on target drive before pausing RGB writes (default: 2.5).",
    )
    parser.add_argument("--no-sound", action="store_true", help="Disable confirmation beeps.")
    parser.add_argument("--no-progress", action="store_true", help="Disable Rich console progress line.")
    parser.add_argument("--max-frames", type=int, default=None, help="Optional loop frame cap.")
    return parser.parse_args()


def _is_game_window_focused(keywords: Sequence[str] = ("FPVKamikazeDrone", "FPV Kamikaze")) -> bool:
    if sys.platform != "win32":
        return True
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        title = (win32gui.GetWindowText(hwnd) or "").lower()
        return any(kw.lower() in title for kw in keywords if kw)
    except Exception:
        return False


def _normalize_key_name(key: object) -> Optional[str]:
    name = getattr(key, "name", None)
    if name:
        low = str(name).lower()
        if low in ("ctrl_l", "ctrl_r"):
            return "ctrl"
        if low in ("shift_l", "shift_r"):
            return "shift"
        return low
    ch = getattr(key, "char", None)
    if ch:
        return str(ch).lower()
    return None


class _PassiveInputMonitor:
    """Read-only pynput keyboard and mouse listener tracking hotkeys and pilot axes."""

    def __init__(self, debounce_s: float = 0.35) -> None:
        self.debounce_s = float(debounce_s)
        self._lock = threading.Lock()
        self._held: Set[str] = set()
        self._events: Deque[str] = deque(maxlen=32)
        self._last_hotkey_ts: dict[str, float] = {}
        self._stop_requested: bool = False
        self._switch_pressed: bool = False
        self._last_mouse: Optional[Tuple[int, int]] = None
        self._dx: int = 0
        self._dy: int = 0
        self._kb_listener = None
        self._mouse_listener = None

    def start(self) -> None:
        try:
            from pynput import keyboard, mouse
        except Exception:
            return

        def _on_press(key: object) -> None:
            kname = _normalize_key_name(key)
            if not kname:
                return
            now = time.monotonic()
            with self._lock:
                if kname == "f10":
                    self._stop_requested = True
                    return
                if kname in ("f6", "f7", "f8"):
                    prev = self._last_hotkey_ts.get(kname, -1e9)
                    if (now - prev) >= self.debounce_s:
                        self._last_hotkey_ts[kname] = now
                        action = {"f6": "cover", "f7": "outdoor", "f8": "eliminated"}[kname]
                        self._events.append(action)
                    return
                if kname == "r" and kname not in self._held:
                    self._switch_pressed = True
                if kname in _TRACKED_KEYS:
                    self._held.add(kname)

        def _on_release(key: object) -> None:
            kname = _normalize_key_name(key)
            if not kname:
                return
            with self._lock:
                self._held.discard(kname)

        def _on_move(x: int, y: int) -> None:
            with self._lock:
                if self._last_mouse is not None:
                    self._dx += int(x) - self._last_mouse[0]
                    self._dy += int(y) - self._last_mouse[1]
                self._last_mouse = (int(x), int(y))

        self._kb_listener = keyboard.Listener(on_press=_on_press, on_release=_on_release)
        self._mouse_listener = mouse.Listener(on_move=_on_move)
        self._kb_listener.daemon = True
        self._mouse_listener.daemon = True
        self._kb_listener.start()
        self._mouse_listener.start()

    @property
    def stop_requested(self) -> bool:
        with self._lock:
            return self._stop_requested

    def pop_state(self, clear_events: bool = False) -> Tuple[list[str], Set[str], Tuple[int, int], bool]:
        with self._lock:
            events = [] if clear_events else list(self._events)
            self._events.clear()
            held = set(self._held)
            delta = (self._dx, self._dy)
            self._dx = 0
            self._dy = 0
            switched = False if clear_events else self._switch_pressed
            self._switch_pressed = False
            return events, held, delta, switched

    def stop(self) -> None:
        for lst in (self._kb_listener, self._mouse_listener):
            if lst is not None:
                try:
                    lst.stop()
                except Exception:
                    pass


def main() -> int:
    """Run passive manual-flight coach recorder loop."""
    args = parse_args()
    manager = CoachSessionManager(
        cover_dataset_dir=args.cover_dataset,
        kamikaze_dir=args.kamikaze_dir,
        session_dir=args.session_dir,
        kamikaze_fps=args.kamikaze_fps,
        jpeg_quality=args.jpeg_quality,
        min_free_gb=args.min_free_gb,
    )
    sound = SoundNotifier(enabled=not args.no_sound)
    inputs = _PassiveInputMonitor()
    inputs.start()

    print(
        "Запись-наставник запущена | F6=Укрытие | F7=Улица | F8=Ликвидирован | R=Смена дрона | F10=Стоп"
    )
    frames = 0
    try:
        with ScreenCapture(
            monitor_index=args.monitor,
            target_size=(args.size[0], args.size[1]),
            auto_detect_window=True,
            preserve_hot_peaks=False,
        ) as cap:
            prev_t = time.perf_counter()
            ema_fps = 0.0
            with ReconConsoleProgress(
                total_targets=None,
                title="Запись-наставник",
                enabled=not args.no_progress,
            ) as progress:
                while not inputs.stop_requested:
                    try:
                        frame_rgb = cap.capture()
                    except Exception:
                        time.sleep(0.25)
                        cap.refresh_window()
                        continue

                    now_perf = time.perf_counter()
                    dt = max(1e-3, now_perf - prev_t)
                    prev_t = now_perf
                    ema_fps = (1.0 / dt) if ema_fps == 0.0 else (0.8 * ema_fps + 0.2 * (1.0 / dt))
                    now_wall = time.time()

                    if not _is_game_window_focused():
                        inputs.pop_state(clear_events=True)
                        manager.close_active_sortie(now=now_wall)
                        s = manager.summary()
                        progress.update(
                            completed=s["cover_count"] + s["outdoor_count"] + s["eliminated_count"],
                            status=f"ПАУЗА: кликните в игру | F6:{s['cover_count']} F7:{s['outdoor_count']} F8:{s['eliminated_count']}",
                        )
                        time.sleep(0.10)
                        continue

                    events, held_keys, (mdx, mdy), switched = inputs.pop_state(clear_events=False)
                    if switched:
                        manager.record_drone_switch(now=now_wall)

                    mode = manager.step_frame(
                        frame_rgb=frame_rgb,
                        held_keys=sorted(held_keys),
                        mouse_dx=mdx,
                        mouse_dy=mdy,
                        now=now_wall,
                    )

                    force_prog = False
                    for ev in events:
                        if ev == "cover":
                            res = manager.mark_recon_target(frame_rgb, zone="indoor", now=now_wall)
                            if res is not None:
                                sound._play_tones(((1200, 85),), skip_if_busy=False)
                                force_prog = True
                        elif ev == "outdoor":
                            res = manager.mark_recon_target(frame_rgb, zone="outdoor", now=now_wall)
                            if res is not None:
                                sound._play_tones(((1050, 85),), skip_if_busy=False)
                                force_prog = True
                        elif ev == "eliminated":
                            res = manager.mark_eliminated(frame_rgb, now=now_wall)
                            if res is not None:
                                sound.play_target_confirmed()
                                force_prog = True

                    s = manager.summary()
                    mode_ru = (
                        "КАМИКАДЗЕ (ДИСК < 2.5 ГБ — ПАУЗА RGB)"
                        if mode == "kamikaze_rgb_disk_paused"
                        else ("КАМИКАДЗЕ" if mode == "kamikaze_rgb" else "РАЗВЕДЧИК")
                    )
                    progress.update(
                        completed=s["cover_count"] + s["outdoor_count"] + s["eliminated_count"],
                        status=(
                            f"{mode_ru} | Укр(F6):{s['cover_count']} Ул(F7):{s['outdoor_count']} "
                            f"Ликв(F8):{s['eliminated_count']} | Выл:{s['sortie_count']} RGB:{s['rgb_frames_saved']} "
                            f"| D:{s['free_gb']:.1f}ГБ | FPS:{ema_fps:.1f}"
                        ),
                        force=force_prog,
                    )

                    frames += 1
                    if args.max_frames is not None and frames >= args.max_frames:
                        break
                    time.sleep(0.02)
    except KeyboardInterrupt:
        pass
    finally:
        inputs.stop()
        manager.close()
        sound.play_complete()

    s = manager.summary()
    print(
        f"Запись завершена: Укрытие(F6)={s['cover_count']}, Улица(F7)={s['outdoor_count']}, "
        f"Ликвидировано(F8)={s['eliminated_count']} | Вылетов Камикадзе={s['sortie_count']}, "
        f"RGB кадров={s['rgb_frames_saved']} | Свободно D:={s['free_gb']:.2f} ГБ"
    )
    print(f"Floor 4 датасет -> {manager.cover_dataset_dir}")
    print(f"Журнал ликвидаций -> {manager.kill_log_path}")
    print(f"Вылеты Камикадзе -> {manager.kamikaze_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
