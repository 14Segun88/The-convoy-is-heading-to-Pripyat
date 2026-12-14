"""Passive Recon/Kamikaze color RGB screenshot capturer (F6=cover, F7=outdoor, F10=stop)."""

from __future__ import annotations

import argparse
from collections import deque
from pathlib import Path
import sys
import threading
import time
from typing import Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from src.detection.kamikaze_dataset import (
    KAMIKAZE_YOLO_CLASSES,
    PORT_DISTRICT_CLASSES,
    crop_kamikaze_4x3,
    is_kamikaze_fpv_frame,
)
from src.detection.thermal_detector import is_thermal_frame
from src.screen_capture import ScreenCapture
from src.utils.recon_feedback import ReconConsoleProgress, SoundNotifier


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for the passive color RGB screenshot capturer."""
    parser = argparse.ArgumentParser(
        description="Passive color RGB capturer: F6 cover, F7 outdoor, F10 stop."
    )
    parser.add_argument(
        "--out",
        type=str,
        default=r"D:\drone_ai_demos\kamikaze_rgb_yolo_batch2",
        help="Output folder for color RGB batch2 images and classes.txt.",
    )
    parser.add_argument("--size", type=int, nargs=2, default=[960, 540], metavar=("W", "H"))
    parser.add_argument("--monitor", type=int, default=1, help="Fallback monitor index.")
    parser.add_argument(
        "--kill-clip-mode",
        action="store_true",
        help="Use F7 to start/reset sortie buffer and C/F8 (port) / F9 (indoor) to save the approach frames before impact.",
    )
    parser.add_argument("--clip-fps", type=float, default=4.0, help="Ring-buffer sampling FPS in --kill-clip-mode (default: 4.0).")
    parser.add_argument("--clip-seconds", type=float, default=5.5, help="Rolling pre-impact clip window in seconds (default: 5.5).")
    parser.add_argument("--trim-end-s", type=float, default=0.25, help="Seconds trimmed from clip end to drop explosion flash (default: 0.25).")
    parser.add_argument("--max-clip-frames", type=int, default=14, help="Max frames saved per confirmed kill clip (default: 14).")
    parser.add_argument("--no-sound", action="store_true", help="Disable audio confirmation beeps.")
    parser.add_argument("--no-progress", action="store_true", help="Disable Rich console progress bar.")
    parser.add_argument("--max-frames", type=int, default=None, help="Optional loop frame cap.")
    parser.add_argument(
        "--classes-preset",
        choices=("combat", "districts"),
        default="combat",
        help="Classes template written to classes.txt if missing (combat or 4 port districts).",
    )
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


def _discover_next_index(out_dir: Path) -> int:
    if not out_dir.exists():
        return 1
    max_idx = 0
    for p in out_dir.iterdir():
        if p.is_file() and p.stem.startswith("rgb_"):
            parts = p.stem.split("_")
            if len(parts) >= 2 and parts[1].isdigit():
                max_idx = max(max_idx, int(parts[1]))
    return max_idx + 1


class KillClipBuffer:
    """In-memory rolling buffer storing pre-impact Kamikaze FPV frames until F8/F9 confirms a kill."""

    def __init__(
        self,
        sample_fps: float = 4.0,
        clip_seconds: float = 5.5,
        trim_end_s: float = 0.25,
        max_save_frames: int = 14,
    ) -> None:
        self.sample_fps = max(0.5, float(sample_fps))
        self.clip_seconds = max(0.5, float(clip_seconds))
        self.trim_end_s = max(0.0, float(trim_end_s))
        self.max_save_frames = max(1, int(max_save_frames))
        self.active: bool = False
        self._last_ts: float = -1e9
        self._buf: Deque[Tuple[float, np.ndarray]] = deque()

    def __len__(self) -> int:
        return len(self._buf)

    def start_sortie(self) -> None:
        """Clear previous failed/old frames and begin buffering a fresh sortie."""
        self._buf.clear()
        self._last_ts = -1e9
        self.active = True

    def push(self, frame_rgb: np.ndarray, ts: float) -> bool:
        """Append cropped RGB frame respecting sample_fps and rolling clip_seconds window."""
        t_val = float(ts)
        if not self.active or (t_val - self._last_ts) < (1.0 / self.sample_fps):
            return False
        cropped = crop_kamikaze_4x3(np.asarray(frame_rgb, dtype=np.uint8)).copy()
        self._buf.append((t_val, cropped))
        self._last_ts = t_val
        cutoff = t_val - self.clip_seconds
        while self._buf and self._buf[0][0] < cutoff:
            self._buf.popleft()
        return True

    def pop_kill_frames(self) -> List[np.ndarray]:
        """Trim terminal explosion flash, cap to max_save_frames, and disarm buffer."""
        entries = list(self._buf)
        self._buf.clear()
        self.active = False
        if not entries:
            return []
        if self.trim_end_s > 0.0:
            cutoff = entries[-1][0] - self.trim_end_s
            trimmed = [f for t, f in entries if t <= cutoff]
            frames = trimmed if len(trimmed) >= 2 else [f for _, f in entries]
        else:
            frames = [f for _, f in entries]
        if len(frames) > self.max_save_frames:
            if self.max_save_frames == 1:
                return [frames[-1]]
            idxs = sorted(
                {
                    int(round(i * (len(frames) - 1) / (self.max_save_frames - 1)))
                    for i in range(self.max_save_frames)
                }
            )
            frames = [frames[idx] for idx in idxs]
        return frames


class _PassiveHotkeyListener:
    """Read-only pynput listener for single-shot (F6/F7) or kill-clip (F7/C/F8/F9) capture and F10 stop."""

    def __init__(self, debounce_s: float = 0.30, kill_clip_mode: bool = False) -> None:
        self.debounce_s = float(debounce_s)
        self.kill_clip_mode = bool(kill_clip_mode)
        self._event_map: Dict[str, str] = (
            {"f7": "start_sortie", "c": "port", "f8": "port", "f9": "indoor"}
            if self.kill_clip_mode
            else {"f6": "cover", "f7": "outdoor"}
        )
        self._lock = threading.Lock()
        self._events: Deque[str] = deque(maxlen=32)
        self._last_ts: dict[str, float] = {}
        self._stop_requested: bool = False
        self._listener = None

    @staticmethod
    def _resolve_key(key: object) -> Optional[str]:
        name = getattr(key, "name", None)
        if name:
            return str(name).lower()
        vk = getattr(key, "vk", None)
        if vk == 0x43:
            return "c"
        ch = getattr(key, "char", None)
        if ch:
            c_low = str(ch).lower()
            if c_low in ("c", "с"):
                return "c"
            return c_low
        return None

    def _handle_key(self, key: object, now: Optional[float] = None) -> None:
        k = self._resolve_key(key)
        if not k:
            return
        t_now = time.monotonic() if now is None else float(now)
        with self._lock:
            if k == "f10":
                self._stop_requested = True
                return
            ev_name = self._event_map.get(k)
            if ev_name is not None:
                if (t_now - self._last_ts.get(ev_name, -1e9)) >= self.debounce_s:
                    self._last_ts[ev_name] = t_now
                    self._events.append(ev_name)

    def start(self) -> None:
        try:
            from pynput import keyboard
        except Exception:
            return

        def _on_press(key: object) -> None:
            self._handle_key(key)

        self._listener = keyboard.Listener(on_press=_on_press)
        self._listener.daemon = True
        self._listener.start()

    @property
    def stop_requested(self) -> bool:
        with self._lock:
            return self._stop_requested

    def pop_events(self, clear: bool = False) -> list[str]:
        with self._lock:
            out = [] if clear else list(self._events)
            self._events.clear()
            return out

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass


def main() -> int:
    """Run passive color RGB screenshot capture loop."""
    args = parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    classes_path = out_dir / "classes.txt"
    if not classes_path.exists():
        preset = PORT_DISTRICT_CLASSES if getattr(args, "classes_preset", "combat") == "districts" else KAMIKAZE_YOLO_CLASSES
        classes_path.write_text("\n".join(preset) + "\n", encoding="utf-8")

    next_idx = _discover_next_index(out_dir)
    cover_count = 0
    outdoor_count = 0
    port_kills = 0
    indoor_kills = 0
    saved_clip_frames = 0
    kill_mode = bool(args.kill_clip_mode)
    clip_buf = KillClipBuffer(
        sample_fps=args.clip_fps,
        clip_seconds=args.clip_seconds,
        trim_end_s=args.trim_end_s,
        max_save_frames=args.max_clip_frames,
    )
    sound = SoundNotifier(enabled=not args.no_sound)
    hotkeys = _PassiveHotkeyListener(kill_clip_mode=kill_mode)
    hotkeys.start()

    if kill_mode:
        print(
            "Режим клипов по килам запущен | F7=Старт/сброс вылета | C (или F8)=Кил в порту (улица) "
            "| F9=Кил в помещении (окно) | F10=Стоп",
            flush=True,
        )
    else:
        print("Сбор RGB-кадров запущен | F6=Укрытие | F7=Без укрытия | F10=Стоп (выключите тепловизор!)")
    frames = 0
    try:
        with ScreenCapture(
            monitor_index=args.monitor,
            target_size=(args.size[0], args.size[1]),
            auto_detect_window=True,
            preserve_hot_peaks=False,
            prefer_dxgi=True,
        ) as cap:
            prev_t = time.perf_counter()
            ema_fps = 0.0
            with ReconConsoleProgress(
                total_targets=None,
                title=("Сбор RGB по килам" if kill_mode else "Сбор RGB batch2"),
                enabled=not args.no_progress,
            ) as progress:
                while not hotkeys.stop_requested:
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

                    if not _is_game_window_focused():
                        hotkeys.pop_events(clear=True)
                        done_cnt = saved_clip_frames if kill_mode else (cover_count + outdoor_count)
                        progress.update(
                            completed=done_cnt,
                            status=(
                                f"ПАУЗА: кликните в игру | Килы П:{port_kills} Д:{indoor_kills} Кадры:{saved_clip_frames}"
                                if kill_mode
                                else f"ПАУЗА: кликните в игру | Укр:{cover_count} Ул:{outdoor_count}"
                            ),
                        )
                        time.sleep(0.10)
                        continue

                    events = hotkeys.pop_events(clear=False)
                    thermal_now = is_thermal_frame(frame_rgb)
                    warn_msg: Optional[str] = None
                    force_prog = False

                    if kill_mode:
                        if clip_buf.active and not thermal_now and is_kamikaze_fpv_frame(frame_rgb):
                            clip_buf.push(frame_rgb, now_perf)

                        for ev in events:
                            if ev == "start_sortie":
                                clip_buf.start_sortie()
                                sound._play_tones(((1000, 80),), skip_if_busy=False)
                                force_prog = True
                                print("\n[F7] Запись вылета начата (буфер сброшен)", flush=True)
                            elif ev in ("port", "indoor"):
                                saved_list = clip_buf.pop_kill_frames()
                                if not saved_list:
                                    sound._play_tones(((420, 140),), skip_if_busy=False)
                                    warn_msg = "Буфер пуст — сначала нажмите F7 перед вылетом на Камикадзе"
                                    force_prog = True
                                    print(f"\n[WARN] {warn_msg}", flush=True)
                                    continue
                                for img_arr in saved_list:
                                    out_name = f"rgb_{next_idx:04d}_{ev}.jpg"
                                    Image.fromarray(img_arr).save(out_dir / out_name, quality=92)
                                    next_idx += 1
                                saved_clip_frames += len(saved_list)
                                if ev == "port":
                                    port_kills += 1
                                    sound._play_tones(((1200, 75), (1500, 95)), skip_if_busy=False)
                                    print(f"\n[C/F8 ПОРТ] Сохранено {len(saved_list)} кадров подлёта -> {out_dir}", flush=True)
                                else:
                                    indoor_kills += 1
                                    sound._play_tones(((1350, 75), (1750, 95)), skip_if_busy=False)
                                    print(f"\n[F9 ОКНО/ДОМ] Сохранено {len(saved_list)} кадров подлёта -> {out_dir}", flush=True)
                                force_prog = True

                        rec_lbl = f"REC({len(clip_buf)})" if clip_buf.active else "IDLE(жми F7)"
                        if warn_msg:
                            status_txt = warn_msg
                        else:
                            status_txt = (
                                f"{rec_lbl} | Килы П(C/F8):{port_kills} Д(F9):{indoor_kills} "
                                f"| Кадры:{saved_clip_frames} | FPS:{ema_fps:.1f}"
                            )
                        progress.update(
                            completed=saved_clip_frames,
                            status=status_txt,
                            force=force_prog,
                        )
                    else:
                        for ev in events:
                            if thermal_now:
                                sound._play_tones(((420, 140),), skip_if_busy=False)
                                warn_msg = "ВЫКЛЮЧИТЕ ТЕПЛОВИЗОР! Нужна цветная RGB-камера"
                                force_prog = True
                                continue
                            cropped = crop_kamikaze_4x3(np.asarray(frame_rgb, dtype=np.uint8))
                            out_name = f"rgb_{next_idx:04d}_{ev}.jpg"
                            Image.fromarray(cropped).save(out_dir / out_name, quality=92)
                            next_idx += 1
                            if ev == "cover":
                                cover_count += 1
                                sound._play_tones(((1200, 85),), skip_if_busy=False)
                            else:
                                outdoor_count += 1
                                sound._play_tones(((1050, 85),), skip_if_busy=False)
                            force_prog = True

                        if warn_msg:
                            status_txt = warn_msg
                        elif thermal_now:
                            status_txt = f"ТЕПЛОВИЗОР ВКЛЮЧЁН — выключите | Укр:{cover_count} Ул:{outdoor_count}"
                        else:
                            status_txt = (
                                f"ЦВЕТНАЯ RGB | Укр(F6):{cover_count} Ул(F7):{outdoor_count} "
                                f"| Всего:{cover_count + outdoor_count} | FPS:{ema_fps:.1f}"
                            )
                        progress.update(
                            completed=cover_count + outdoor_count,
                            status=status_txt,
                            force=force_prog,
                        )

                    frames += 1
                    if args.max_frames is not None and frames >= args.max_frames:
                        break
                    time.sleep(0.008 if (kill_mode and clip_buf.active) else 0.02)
    except KeyboardInterrupt:
        pass
    finally:
        hotkeys.stop()
        sound.play_complete()

    if kill_mode:
        print(
            f"Сбор клипов завершён: Порт(C/F8)={port_kills}, Помещение(F9)={indoor_kills}, "
            f"Кадров={saved_clip_frames} -> {out_dir}"
        )
    else:
        print(
            f"Сбор завершён: Укрытие(F6)={cover_count}, Без укрытия(F7)={outdoor_count}, "
            f"Всего={cover_count + outdoor_count} -> {out_dir}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
