"""Record manual UE5 keyboard + raw mouse flight inputs paired with visual horizon/roll telemetry."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np

from src.control.autonomous_mission import estimate_horizon_roll_deg, estimate_horizon_y_norm
from src.data_collection.flight_recorder import KeyboardStateTracker, RawMouseTracker
from src.detection.kamikaze_dataset import crop_kamikaze_4x3
from src.game_controller import _is_game_window_focused
from src.screen_capture import ScreenCapture
from src.utils.config import PROJECT_ROOT

TRACKED_FLIGHT_KEYS: Tuple[str, ...] = (
    "w",
    "s",
    "a",
    "d",
    "q",
    "e",
    "r",
    "f",
    "c",
    "x",
    "z",
    "g",
    "v",
    "b",
    "space",
    "ctrl",
    "shift",
    "alt",
    "tab",
    "up",
    "down",
    "left",
    "right",
    "lmb",
    "rmb",
    "mmb",
)

HOTKEYS: Tuple[str, ...] = ("f7", "f8", "f12")


def _beep(freq: int, dur_ms: int) -> None:
    """Emit a short non-blocking system beep on Windows if available."""
    if sys.platform != "win32":
        return

    def _run() -> None:
        try:
            import winsound

            winsound.Beep(int(freq), int(dur_ms))
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def _write_jpg(path: Path, img_bgr: np.ndarray, quality: int = 90) -> None:
    """Write JPEG via cv2.imencode + Path.write_bytes to stay safe with Unicode paths on Windows."""
    ok, buf = cv2.imencode(".jpg", img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise RuntimeError(f"Failed to encode JPEG for {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.tobytes())


class ManualFlightSession:
    """Collect 30 Hz manual inputs, horizon/roll visual state, 0.5s keyframes, strip, and summary."""

    def __init__(self, keyframe_interval_s: float = 0.5) -> None:
        self.keyframe_interval_s = max(0.1, float(keyframe_interval_s))
        self.records: List[Dict[str, Any]] = []
        self._keyframes: List[Tuple[np.ndarray, Dict[str, Any]]] = []
        self._cum_dx: int = 0
        self._cum_dy: int = 0
        self._next_kf_t: float = 0.0
        self._last_frame_rgb: Optional[np.ndarray] = None
        self._last_record: Optional[Dict[str, Any]] = None

    def step(
        self,
        t_s: float,
        dt_s: float,
        keys: Sequence[str],
        dx: int,
        dy: int,
        wheel: int,
        frame_rgb: Optional[np.ndarray],
        marker: bool = False,
    ) -> Dict[str, Any]:
        """Record one timestep of inputs, estimate visual horizon/roll, and store periodic keyframes."""
        t_val = max(0.0, float(t_s))
        dt_val = max(0.0, float(dt_s))
        idx = len(self.records)
        dx_i = int(dx)
        dy_i = int(dy)
        wheel_i = int(wheel)
        self._cum_dx += dx_i
        self._cum_dy += dy_i

        held = tuple(sorted({str(k).lower() for k in keys if str(k).lower() not in HOTKEYS}))

        hz: Optional[float] = None
        roll_deg: Optional[float] = None
        if frame_rgb is not None and frame_rgb.size > 0:
            proc = crop_kamikaze_4x3(frame_rgb)
            hz_raw = estimate_horizon_y_norm(proc)
            roll_raw = estimate_horizon_roll_deg(proc)
            hz = round(float(hz_raw), 4) if hz_raw is not None else None
            roll_deg = round(float(roll_raw), 2) if roll_raw is not None else None

        rec: Dict[str, Any] = {
            "idx": idx,
            "t": round(t_val, 4),
            "dt": round(dt_val, 4),
            "keys": list(held),
            "dx": dx_i,
            "dy": dy_i,
            "wheel": wheel_i,
            "cum_dx": self._cum_dx,
            "cum_dy": self._cum_dy,
            "hz": hz,
            "roll_deg": roll_deg,
            "marker": bool(marker),
        }
        self.records.append(rec)

        if frame_rgb is not None and frame_rgb.size > 0:
            self._last_frame_rgb = np.array(frame_rgb, dtype=np.uint8, copy=True)
            self._last_record = dict(rec)
            if idx == 0 or bool(marker) or t_val + 1e-6 >= self._next_kf_t:
                self._keyframes.append((self._last_frame_rgb, dict(rec)))
                while self._next_kf_t <= t_val + 1e-6:
                    self._next_kf_t += self.keyframe_interval_s

        return rec

    def _build_summary(self) -> Dict[str, Any]:
        n = len(self.records)
        if n == 0:
            return {
                "duration_s": 0.0,
                "total_frames": 0,
                "avg_fps": 0.0,
                "total_dx": 0,
                "total_dy": 0,
                "total_wheel": 0,
                "markers": [],
                "key_duty": {},
                "key_events": [],
                "timeline_05s": [],
            }

        duration_s = float(self.records[-1]["t"])
        avg_fps = float(n) / max(1e-3, duration_s) if duration_s > 0.0 else float(n)
        total_dx = sum(int(r["dx"]) for r in self.records)
        total_dy = sum(int(r["dy"]) for r in self.records)
        total_wheel = sum(int(r["wheel"]) for r in self.records)
        markers = [float(r["t"]) for r in self.records if r.get("marker")]

        key_counts: Dict[str, int] = defaultdict(int)
        active_intervals: Dict[str, float] = {}
        key_events: List[Dict[str, Any]] = []

        for r in self.records:
            t = float(r["t"])
            cur_keys = set(r["keys"])
            for k in cur_keys:
                key_counts[k] += 1
                if k not in active_intervals:
                    active_intervals[k] = t
            ended = [k for k in list(active_intervals.keys()) if k not in cur_keys]
            for k in sorted(ended):
                t_start = active_intervals.pop(k)
                key_events.append(
                    {
                        "key": k,
                        "t_start": round(t_start, 3),
                        "t_end": round(t, 3),
                        "dur_s": round(max(0.0, t - t_start), 3),
                    }
                )

        last_t = duration_s + (float(self.records[-1]["dt"]) if self.records[-1]["dt"] > 0 else 0.0)
        for k in sorted(active_intervals.keys()):
            t_start = active_intervals[k]
            key_events.append(
                {
                    "key": k,
                    "t_start": round(t_start, 3),
                    "t_end": round(last_t, 3),
                    "dur_s": round(max(0.0, last_t - t_start), 3),
                }
            )
        key_events.sort(key=lambda e: (e["t_start"], e["key"]))
        key_duty = {k: round(cnt / float(n), 4) for k, cnt in sorted(key_counts.items())}

        buckets: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        for r in self.records:
            b_idx = int(float(r["t"]) / 0.5 + 1e-9)
            buckets[b_idx].append(r)

        timeline_05s: List[Dict[str, Any]] = []
        for b_idx in sorted(buckets.keys()):
            rows = buckets[b_idx]
            bn = float(len(rows))
            hz_vals = [float(r["hz"]) for r in rows if r["hz"] is not None]
            roll_vals = [float(r["roll_deg"]) for r in rows if r["roll_deg"] is not None]
            b_keys: Dict[str, int] = defaultdict(int)
            for r in rows:
                for k in r["keys"]:
                    b_keys[k] += 1
            timeline_05s.append(
                {
                    "t_start": round(b_idx * 0.5, 2),
                    "t_end": round((b_idx + 1) * 0.5, 2),
                    "frames": len(rows),
                    "sum_dx": sum(int(r["dx"]) for r in rows),
                    "sum_dy": sum(int(r["dy"]) for r in rows),
                    "sum_wheel": sum(int(r["wheel"]) for r in rows),
                    "hz_mean": round(sum(hz_vals) / len(hz_vals), 4) if hz_vals else None,
                    "roll_mean": round(sum(roll_vals) / len(roll_vals), 2) if roll_vals else None,
                    "keys_duty": {k: round(cnt / bn, 3) for k, cnt in sorted(b_keys.items())},
                }
            )

        return {
            "duration_s": round(duration_s, 3),
            "total_frames": n,
            "avg_fps": round(avg_fps, 2),
            "total_dx": total_dx,
            "total_dy": total_dy,
            "total_wheel": total_wheel,
            "markers": markers,
            "key_duty": key_duty,
            "key_events": key_events,
            "timeline_05s": timeline_05s,
        }

    def _render_flight_strip(
        self,
        keyframes: Sequence[Tuple[np.ndarray, Dict[str, Any]]],
    ) -> Optional[np.ndarray]:
        if not keyframes:
            return None

        if len(keyframes) <= 16:
            chosen = list(keyframes)
        else:
            indices = [int(round(i * (len(keyframes) - 1) / 15.0)) for i in range(16)]
            # Preserve strictly increasing selection if rounding duplicates indices
            seen = set()
            chosen = []
            for idx in indices:
                if idx not in seen:
                    seen.add(idx)
                    chosen.append(keyframes[idx])

        cell_w, cell_h = 640, 360
        cols = 4
        rows = max(1, (len(chosen) + cols - 1) // cols)
        canvas = np.zeros((rows * cell_h, cols * cell_w, 3), dtype=np.uint8)

        for slot, (frame_rgb, rec) in enumerate(chosen):
            r_idx, c_idx = divmod(slot, cols)
            bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
            if bgr.shape[1] != cell_w or bgr.shape[0] != cell_h:
                bgr = cv2.resize(bgr, (cell_w, cell_h), interpolation=cv2.INTER_AREA)

            cv2.rectangle(bgr, (0, 0), (cell_w, 24), (15, 18, 24), -1)
            cv2.rectangle(bgr, (0, cell_h - 24), (cell_w, cell_h), (15, 18, 24), -1)

            keys_str = "+".join(k.upper() for k in rec.get("keys", [])) or "-"
            hz_str = f"{rec['hz']:.2f}" if rec.get("hz") is not None else "--"
            roll_str = f"{rec['roll_deg']:+.1f}" if rec.get("roll_deg") is not None else "--"
            top_txt = f"t={rec['t']:5.2f}s | KEYS:{keys_str}"
            bot_txt = (
                f"dy={rec['dy']:+4d} dx={rec['dx']:+4d} cum_dy={rec['cum_dy']:+5d} "
                f"| hz={hz_str} roll={roll_str}deg"
            )
            cv2.putText(bgr, top_txt, (8, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (230, 240, 255), 1, cv2.LINE_AA)
            cv2.putText(bgr, bot_txt, (8, cell_h - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (165, 245, 185), 1, cv2.LINE_AA)
            if rec.get("marker"):
                cv2.rectangle(bgr, (cell_w - 96, 3), (cell_w - 4, 21), (0, 140, 255), -1)
                cv2.putText(bgr, "[MARKER]", (cell_w - 92, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)

            y0, x0 = r_idx * cell_h, c_idx * cell_w
            canvas[y0 : y0 + cell_h, x0 : x0 + cell_w] = bgr

        return canvas

    def finalize(self, out_root: Union[str, Path], session_name: Optional[str] = None) -> Path:
        """Persist trace.jsonl, summary.json, keyframes, and flight_strip.jpg into session dir."""
        if (
            self._last_frame_rgb is not None
            and self._last_record is not None
            and (not self._keyframes or self._keyframes[-1][1]["idx"] != self._last_record["idx"])
        ):
            self._keyframes.append((self._last_frame_rgb, dict(self._last_record)))

        stamp = session_name or f"flight_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        out_dir = Path(out_root) / stamp
        out_dir.mkdir(parents=True, exist_ok=True)
        frames_dir = out_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)

        trace_lines = [json.dumps(r, ensure_ascii=False) for r in self.records]
        (out_dir / "trace.jsonl").write_text("\n".join(trace_lines) + ("\n" if trace_lines else ""), encoding="utf-8")

        summary = self._build_summary()
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

        for k_idx, (frame_rgb, rec) in enumerate(self._keyframes):
            bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
            kf_path = frames_dir / f"kf_{k_idx:03d}_t{rec['t']:05.2f}.jpg"
            _write_jpg(kf_path, bgr, quality=90)

        strip_bgr = self._render_flight_strip(self._keyframes)
        if strip_bgr is not None:
            _write_jpg(out_dir / "flight_strip.jpg", strip_bgr, quality=90)

        return out_dir


def should_auto_start(
    recording: bool,
    auto_start: bool,
    game_focused: bool,
    w_pressed: bool,
) -> bool:
    """Return True when armed recorder should auto-start sortie upon pressing W inside UE5."""
    return bool((not recording) and auto_start and game_focused and w_pressed)


def parse_args() -> argparse.Namespace:
    """Parse CLI options for manual flight input & horizon recorder."""
    parser = argparse.ArgumentParser(
        description="Record UE5 manual keyboard/mouse flight inputs + visual horizon/roll telemetry (auto-start on W or F7, F8/C marker, F12 quit)."
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "demos" / "manual_flights"),
        help="Root directory for saved manual flight sessions.",
    )
    parser.add_argument("--fps", type=float, default=30.0, help="Sampling rate in Hz (default: 30.0).")
    parser.add_argument(
        "--keyframe-interval",
        type=float,
        default=0.5,
        help="Keyframe interval in seconds (default: 0.5).",
    )
    parser.add_argument("--monitor", type=int, default=1, help="Fallback monitor index.")
    parser.add_argument("--no-dxgi", action="store_true", help="Disable DXGI desktop duplication and force MSS.")
    parser.add_argument(
        "--no-auto-start",
        action="store_true",
        help="Require explicit F7 press before starting each sortie.",
    )
    return parser.parse_args()


def _grab_rgb_frame(cap: ScreenCapture) -> Optional[np.ndarray]:
    """Capture a preprocessed (H, W, 3) uint8 RGB frame from ScreenCapture."""
    frame = cap.capture()
    if frame is None:
        return None
    arr = np.asarray(frame, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3 or arr.size == 0:
        return None
    return np.ascontiguousarray(arr[..., :3])


def _save_and_report(session: ManualFlightSession, out_root: Path) -> Path:
    out_dir = session.finalize(out_root)
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    duty_str = ", ".join(f"{k.upper()}:{v*100:.0f}%" for k, v in summary.get("key_duty", {}).items()) or "-"
    print(
        f"[MANUAL-REC] SAVED {out_dir.name} | dur={summary['duration_s']:.2f}s | "
        f"frames={summary['total_frames']} ({summary['avg_fps']:.1f} FPS) | "
        f"dx={summary['total_dx']:+d} dy={summary['total_dy']:+d} wheel={summary['total_wheel']:+d} | "
        f"keys=[{duty_str}]",
        flush=True,
    )
    return out_dir


def main() -> int:
    """Run interactive F7/F8/F12 manual flight telemetry recorder."""
    args = parse_args()
    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    target_dt = 1.0 / max(5.0, float(args.fps))

    kb_tracker = KeyboardStateTracker(keys=TRACKED_FLIGHT_KEYS + HOTKEYS)
    mouse_tracker = RawMouseTracker()
    raw_ok = mouse_tracker.start()
    auto_start = not bool(getattr(args, "no_auto_start", False))
    print(
        f"[MANUAL-REC] Ready | RawMouse={'OK' if raw_ok else 'UNAVAILABLE'} | "
        f"fps={args.fps:.1f} | out={out_root}",
        flush=True,
    )
    print(
        "[MANUAL-REC] ARMED (auto-start on W in game, or F7) | F8/C = MARKER | F7 = split sortie | F12 = SAVE & EXIT",
        flush=True,
    )

    recording = False
    session: Optional[ManualFlightSession] = None
    start_ts = 0.0
    prev_ts = 0.0
    last_hotkey_ts: Dict[str, float] = {}
    last_status_ts = 0.0
    cap_warned = False

    try:
        with ScreenCapture(
            monitor_index=args.monitor,
            target_size=(640, 360),
            auto_detect_window=True,
            prefer_dxgi=not bool(args.no_dxgi),
            dxgi_target_fps=max(30, int(round(args.fps))),
        ) as cap:
            src_desc = f"window '{cap.window_rect.title}'" if cap.window_rect else f"monitor[{args.monitor}]"
            print(f"[MANUAL-REC] Video source: {src_desc} (backend={cap.capture_backend})", flush=True)

            while True:
                loop_start = time.perf_counter()
                kb_tracker.poll()
                dx, dy = mouse_tracker.consume_deltas()
                wheel = mouse_tracker.consume_wheel()

                if kb_tracker.was_just_pressed("f12") and (loop_start - last_hotkey_ts.get("f12", -99.0)) >= 0.35:
                    last_hotkey_ts["f12"] = loop_start
                    _beep(440, 140)
                    if recording and session is not None and session.records:
                        _save_and_report(session, out_root)
                    print("[MANUAL-REC] F12 pressed -> exiting.", flush=True)
                    break

                if (not recording) and should_auto_start(
                    recording=recording,
                    auto_start=auto_start,
                    game_focused=_is_game_window_focused(("FPVKamikazeDrone", "FPV Kamikaze")),
                    w_pressed=kb_tracker.is_pressed("w"),
                ):
                    recording = True
                    session = ManualFlightSession(keyframe_interval_s=args.keyframe_interval)
                    start_ts = loop_start
                    prev_ts = loop_start
                    last_status_ts = loop_start
                    dx, dy, wheel = 0, 0, 0
                    _beep(1100, 120)
                    print("[MANUAL-REC] >>> AUTO-STARTED on W (fly manually, F8/C=marker, F7=split, F12=save&exit) <<<", flush=True)

                if kb_tracker.was_just_pressed("f7") and (loop_start - last_hotkey_ts.get("f7", -99.0)) >= 0.35:
                    last_hotkey_ts["f7"] = loop_start
                    if not recording:
                        recording = True
                        session = ManualFlightSession(keyframe_interval_s=args.keyframe_interval)
                        start_ts = loop_start
                        prev_ts = loop_start
                        last_status_ts = loop_start
                        # Discard deltas accumulated before sortie start
                        dx, dy, wheel = 0, 0, 0
                        _beep(1100, 120)
                        print("[MANUAL-REC] >>> RECORDING STARTED (fly manually, F8/C=marker, F7=split, F12=save&exit) <<<", flush=True)
                    else:
                        recording = False
                        _beep(520, 140)
                        if session is not None and session.records:
                            _save_and_report(session, out_root)
                        session = None
                        print("[MANUAL-REC] ARMED for next sortie (press W in game or F7 to start, F12 to exit).", flush=True)

                marker_hit = False
                if recording:
                    for mk in ("f8", "c"):
                        if kb_tracker.was_just_pressed(mk) and (loop_start - last_hotkey_ts.get("marker", -99.0)) >= 0.35:
                            last_hotkey_ts["marker"] = loop_start
                            marker_hit = True
                            _beep(1480, 60)
                            break

                if recording and session is not None:
                    frame_rgb: Optional[np.ndarray]
                    try:
                        frame_rgb = _grab_rgb_frame(cap)
                    except Exception as exc:
                        frame_rgb = None
                        if not cap_warned:
                            cap_warned = True
                            print(f"[MANUAL-REC] Capture warning: {type(exc).__name__}: {exc}", flush=True)
                    dt_s = max(1e-3, loop_start - prev_ts)
                    t_s = max(0.0, loop_start - start_ts)
                    prev_ts = loop_start
                    held_all = tuple(k for k in TRACKED_FLIGHT_KEYS if kb_tracker.is_pressed(k))
                    rec = session.step(
                        t_s=t_s,
                        dt_s=dt_s,
                        keys=held_all,
                        dx=dx,
                        dy=dy,
                        wheel=wheel,
                        frame_rgb=frame_rgb,
                        marker=marker_hit,
                    )
                    if marker_hit or (loop_start - last_status_ts) >= 1.0:
                        last_status_ts = loop_start
                        keys_lbl = "".join(k.upper() for k in rec["keys"]) or "-"
                        hz_lbl = f"{rec['hz']:.2f}" if rec["hz"] is not None else "--"
                        m_lbl = " [MARKER]" if marker_hit else ""
                        print(
                            f"[REC] t={rec['t']:5.1f}s | keys={keys_lbl:8s} | "
                            f"dy={rec['dy']:+4d} (cum={rec['cum_dy']:+5d}) dx={rec['dx']:+4d} | hz={hz_lbl}{m_lbl}",
                            flush=True,
                        )

                elapsed = time.perf_counter() - loop_start
                sleep_s = target_dt - elapsed
                if sleep_s > 0.001:
                    time.sleep(sleep_s)
    except KeyboardInterrupt:
        if recording and session is not None and session.records:
            _save_and_report(session, out_root)
        print("[MANUAL-REC] Interrupted -> exiting cleanly.", flush=True)
    finally:
        mouse_tracker.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
