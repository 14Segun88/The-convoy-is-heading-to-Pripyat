"""Synchronized Keyboard + Windows Raw Mouse flight demonstration recorder."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

import numpy as np
from PIL import Image
from rich.console import Console, Group
from rich.live import Live
from rich.table import Table

from ..navigation.localizer import DroneLocalizer
from ..navigation.tactical_hud import TacticalHUDDisplay
from ..navigation.tactical_map import TacticalMap, TacticalTelemetry
from ..screen_capture import ScreenCapture

_VK_CODES: Dict[str, int] = {
    "w": 0x57,
    "s": 0x53,
    "a": 0x41,
    "d": 0x44,
    "q": 0x51,
    "e": 0x45,
    "t": 0x54,
    "f": 0x46,
    "r": 0x52,
    "c": 0x43,
    "x": 0x58,
    "z": 0x5A,
    "g": 0x47,
    "v": 0x56,
    "b": 0x42,
    "space": 0x20,
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "tab": 0x09,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "lmb": 0x01,
    "rmb": 0x02,
    "mmb": 0x04,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f12": 0x7B,
}


@dataclass(frozen=True)
class InputSnapshot:
    """Single-step keyboard + mouse delta sample and normalized action vector."""

    keys: Tuple[str, ...]
    mouse_dx: int
    mouse_dy: int
    action: Tuple[float, float, float, float]


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def inputs_to_action(
    keys: Sequence[str],
    mouse_dx: int,
    mouse_dy: int,
    mouse_scale: float = 40.0,
    scheme: str = "keyboard_mouse",
) -> Tuple[float, float, float, float]:
    """Map keyboard keys and raw mouse deltas into (forward_pitch, right_roll, throttle, yaw)."""
    pressed = {str(k).lower() for k in keys}
    scale = max(1.0, float(mouse_scale))

    if scheme == "keyboard_mouse":
        # Mouse Y up (negative dy in Windows) -> positive forward_pitch
        forward_pitch = _clamp(-float(mouse_dy) / scale)
        right_roll = _clamp(float(mouse_dx) / scale)

        throttle = 0.0
        if "w" in pressed or "space" in pressed:
            throttle += 1.0
        if "s" in pressed or "ctrl" in pressed:
            throttle -= 1.0

        yaw = 0.0
        if "d" in pressed:
            yaw += 1.0
        if "a" in pressed:
            yaw -= 1.0
        return (forward_pitch, right_roll, _clamp(throttle), _clamp(yaw))

    if scheme == "keyboard":
        forward_pitch = (1.0 if "w" in pressed else 0.0) - (1.0 if "s" in pressed else 0.0)
        right_roll = (1.0 if "d" in pressed else 0.0) - (1.0 if "a" in pressed else 0.0)
        throttle = (1.0 if "space" in pressed else 0.0) - (1.0 if "ctrl" in pressed else 0.0)
        yaw = (1.0 if "e" in pressed else 0.0) - (1.0 if "q" in pressed else 0.0)
        return (forward_pitch, right_roll, throttle, yaw)

    raise ValueError(f"Unsupported input scheme: {scheme!r}")


class KeyboardStateTracker:
    """Non-blocking Windows virtual-key poller with rising-edge detection."""

    def __init__(self, keys: Optional[Sequence[str]] = None) -> None:
        if keys is None:
            self.keys = tuple(_VK_CODES.keys())
        else:
            self.keys = tuple(str(k).lower() for k in keys if str(k).lower() in _VK_CODES)
        self._current: Set[str] = set()
        self._previous: Set[str] = set()

    @staticmethod
    def _is_vk_down(vk: int) -> bool:
        if sys.platform != "win32":
            return False
        try:
            return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
        except Exception:
            return False

    def poll(self) -> Tuple[str, ...]:
        """Sample all tracked keys and return sorted tuple of currently held key names."""
        self._previous = self._current
        active = {k for k in self.keys if self._is_vk_down(_VK_CODES[k])}
        self._current = active
        return tuple(sorted(active))

    def is_pressed(self, key: str) -> bool:
        """Return True if key was down on the most recent poll."""
        return key.lower() in self._current

    def was_just_pressed(self, key: str) -> bool:
        """Return True on the rising edge when key transitions from up to down."""
        k = key.lower()
        return (k in self._current) and (k not in self._previous)


# 64-bit safe Windows Raw Input structures
_LRESULT = ctypes.c_ssize_t
_WNDPROC = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM) if sys.platform == "win32" else None


class _RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class _RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class _RAWMOUSE_BUTTONS(ctypes.Structure):
    _fields_ = [
        ("usButtonFlags", wintypes.USHORT),
        ("usButtonData", wintypes.USHORT),
    ]


class _RAWMOUSE_UNION(ctypes.Union):
    _fields_ = [
        ("ulButtons", wintypes.ULONG),
        ("_buttons", _RAWMOUSE_BUTTONS),
    ]


class _RAWMOUSE(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [
        ("usFlags", wintypes.USHORT),
        ("_u", _RAWMOUSE_UNION),
        ("ulRawButtons", wintypes.ULONG),
        ("lLastX", wintypes.LONG),
        ("lLastY", wintypes.LONG),
        ("ulExtraInformation", wintypes.ULONG),
    ]


class _RAWINPUT(ctypes.Structure):
    _fields_ = [
        ("header", _RAWINPUTHEADER),
        ("mouse", _RAWMOUSE),
    ]


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class RawMouseTracker:
    """Read hardware relative mouse deltas via Windows WM_INPUT even when cursor is locked."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._dx: int = 0
        self._dy: int = 0
        self._wheel: int = 0
        self._thread: Optional[threading.Thread] = None
        self._thread_id: int = 0
        self._hwnd: Optional[int] = None
        self._ready = threading.Event()
        self._running = False
        self._wndproc_ref = None

    def start(self) -> bool:
        """Start background message-only window listening for raw relative mouse motion."""
        if sys.platform != "win32" or self._running:
            return False
        self._ready.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="RawMouseTracker", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return self._hwnd is not None

    def _run_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = _LRESULT
        user32.GetRawInputData.argtypes = [
            wintypes.HANDLE,
            wintypes.UINT,
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.UINT),
            wintypes.UINT,
        ]
        user32.GetRawInputData.restype = wintypes.UINT
        user32.RegisterRawInputDevices.argtypes = [
            ctypes.POINTER(_RAWINPUTDEVICE),
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.RegisterRawInputDevices.restype = wintypes.BOOL

        self._thread_id = kernel32.GetCurrentThreadId()
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"DroneAiRawMouse_{self._thread_id}"

        def _wnd_proc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == 0x00FF:  # WM_INPUT
                size = wintypes.UINT(0)
                hdr_sz = ctypes.sizeof(_RAWINPUTHEADER)
                user32.GetRawInputData(lparam, 0x10000003, None, ctypes.byref(size), hdr_sz)
                if size.value >= ctypes.sizeof(_RAWINPUT):
                    buf = (ctypes.c_ubyte * size.value)()
                    copied = user32.GetRawInputData(
                        lparam, 0x10000003, buf, ctypes.byref(size), hdr_sz
                    )
                    if copied >= ctypes.sizeof(_RAWINPUT):
                        raw = _RAWINPUT.from_buffer(buf)
                        if raw.header.dwType == 0:
                            is_rel = (raw.mouse.usFlags & 0x01) == 0
                            has_wheel = (raw.mouse._buttons.usButtonFlags & 0x0400) != 0
                            if is_rel or has_wheel:
                                with self._lock:
                                    if is_rel:
                                        self._dx += int(raw.mouse.lLastX)
                                        self._dy += int(raw.mouse.lLastY)
                                    if has_wheel:
                                        self._wheel += int(ctypes.c_short(raw.mouse._buttons.usButtonData).value)
                return 0
            if msg == 0x0002:  # WM_DESTROY
                user32.PostQuitMessage(0)
                return 0
            return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

        self._wndproc_ref = _WNDPROC(_wnd_proc)
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = ctypes.cast(self._wndproc_ref, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = class_name

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready.set()
            return

        hwnd_message = wintypes.HWND(-3)
        hwnd = user32.CreateWindowExW(
            0, class_name, "RawMouseSink", 0, 0, 0, 0, 0, hwnd_message, None, hinst, None
        )
        if not hwnd:
            user32.UnregisterClassW(class_name, hinst)
            self._ready.set()
            return

        rid = _RAWINPUTDEVICE(
            usUsagePage=0x01,
            usUsage=0x02,
            dwFlags=0x00000100,  # RIDEV_INPUTSINK
            hwndTarget=hwnd,
        )
        if not user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(_RAWINPUTDEVICE)):
            user32.DestroyWindow(hwnd)
            user32.UnregisterClassW(class_name, hinst)
            self._ready.set()
            return

        self._hwnd = int(hwnd)
        self._ready.set()

        msg = wintypes.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(class_name, hinst)
        self._hwnd = None

    def consume_deltas(self) -> Tuple[int, int]:
        """Atomically return accumulated (dx, dy) hardware mouse counts since last call."""
        with self._lock:
            dx, dy = self._dx, self._dy
            self._dx = 0
            self._dy = 0
        return dx, dy

    def consume_wheel(self) -> int:
        """Atomically return accumulated mouse wheel delta since last call."""
        with self._lock:
            wheel = self._wheel
            self._wheel = 0
        return wheel

    def stop(self) -> None:
        """Stop background Raw Input window loop cleanly."""
        self._running = False
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None


class FlightDemoRecorder:
    """Record synchronized (frame, action) demonstrations for map building and BC training."""

    def __init__(
        self,
        tactical_map: TacticalMap,
        output_root: Union[str, Path],
        screen_capture: Optional[ScreenCapture] = None,
        localizer: Optional[DroneLocalizer] = None,
        fps: float = 20.0,
        mouse_scale: float = 40.0,
        scheme: str = "keyboard_mouse",
        input_source: Optional[Callable[[], InputSnapshot]] = None,
        hud_display: Optional[TacticalHUDDisplay] = None,
    ) -> None:
        self.tactical_map = tactical_map
        self.output_root = Path(output_root)
        self.fps = max(1.0, float(fps))
        self.mouse_scale = float(mouse_scale)
        self.scheme = scheme
        self.input_source = input_source
        self.hud_display = hud_display

        self.screen_capture = screen_capture or ScreenCapture(
            target_size=(84, 84),
            auto_detect_window=True,
        )
        self.localizer = localizer or DroneLocalizer(
            bounds=(tactical_map.width_m, tactical_map.height_m)
        )
        sx, sy = tactical_map.spawn_point
        self.localizer.reset(sx, sy, tactical_map.spawn_altitude_m, tactical_map.spawn_heading_deg)
        self.tactical_map.reset_session()

        ts_label = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.session_dir = self.output_root / tactical_map.map_id / f"demo_{ts_label}"

        self._frames: List[np.ndarray] = []
        self._actions: List[Tuple[float, float, float, float]] = []
        self._raw_log: List[Dict[str, Any]] = []
        self._anchors: List[Dict[str, Any]] = []
        self._last_step_ts: Optional[float] = None
        self._last_telemetry: Optional[TacticalTelemetry] = None

        self._kb_tracker = KeyboardStateTracker()
        self._mouse_tracker = RawMouseTracker()

    def _poll_live_input(self) -> InputSnapshot:
        """Read current Windows keyboard and raw mouse inputs into an InputSnapshot."""
        keys = self._kb_tracker.poll()
        mdx, mdy = self._mouse_tracker.consume_deltas()
        act = inputs_to_action(
            keys,
            mdx,
            mdy,
            mouse_scale=self.mouse_scale,
            scheme=self.scheme,
        )
        return InputSnapshot(keys=keys, mouse_dx=mdx, mouse_dy=mdy, action=act)

    def record_step(self, tag: str = "") -> Dict[str, Any]:
        """Capture one frame + input action, update map telemetry, and store in session."""
        now = time.perf_counter()
        dt = (
            1.0 / self.fps
            if self._last_step_ts is None
            else max(0.005, min(0.25, now - self._last_step_ts))
        )
        self._last_step_ts = now

        frame = self.screen_capture.capture()
        snapshot = self.input_source() if self.input_source is not None else self._poll_live_input()

        pose = self.localizer.update(*snapshot.action, dt=dt, frame_rgb=frame)
        telemetry, _is_new, _wp = self.tactical_map.update_pose(
            pose.x,
            pose.y,
            pose.z,
            pose.heading_deg,
        )
        self._last_telemetry = telemetry

        step_idx = len(self._frames)
        self._frames.append(np.asarray(frame, dtype=np.uint8))
        self._actions.append(tuple(float(v) for v in snapshot.action))  # type: ignore[arg-type]

        if tag:
            kf_dir = self.session_dir / "keyframes"
            kf_dir.mkdir(parents=True, exist_ok=True)
            kf_name = f"{tag}_{step_idx:05d}.png"
            Image.fromarray(frame).save(kf_dir / kf_name)
            self._anchors.append(
                {
                    "name": f"{tag}_{step_idx}",
                    "file": f"keyframes/{kf_name}",
                    "x": round(pose.x, 2),
                    "y": round(pose.y, 2),
                    "heading_deg": round(pose.heading_deg, 1),
                    "grid_cell": telemetry.grid_cell,
                }
            )

        record = {
            "step": step_idx,
            "ts": round(time.time(), 4),
            "dt": round(dt, 4),
            "keys": list(snapshot.keys),
            "mouse_dx": int(snapshot.mouse_dx),
            "mouse_dy": int(snapshot.mouse_dy),
            "action": [round(float(v), 4) for v in snapshot.action],
            "x": round(pose.x, 2),
            "y": round(pose.y, 2),
            "z": round(pose.z, 2),
            "heading_deg": round(pose.heading_deg, 2),
            "grid_cell": telemetry.grid_cell,
            "clock_str": telemetry.clock_str,
            "tag": tag,
        }
        self._raw_log.append(record)

        if self.hud_display is not None:
            self.hud_display.update(self.tactical_map, telemetry)

        return record

    def save_session(self) -> Path:
        """Persist recorded frames, actions, raw inputs, and summary metadata to disk."""
        self.session_dir.mkdir(parents=True, exist_ok=True)
        if self._frames:
            frames_arr = np.stack(self._frames, axis=0).astype(np.uint8)
            actions_arr = np.asarray(self._actions, dtype=np.float32)
        else:
            frames_arr = np.zeros((0, 84, 84, 3), dtype=np.uint8)
            actions_arr = np.zeros((0, 4), dtype=np.float32)

        np.save(self.session_dir / "frames.npy", frames_arr)
        np.save(self.session_dir / "actions.npy", actions_arr)

        with (self.session_dir / "raw_inputs.jsonl").open("w", encoding="utf-8") as fh:
            for item in self._raw_log:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

        tel = self._last_telemetry
        summary = {
            "map_id": self.tactical_map.map_id,
            "map_name": self.tactical_map.name,
            "scheme": self.scheme,
            "fps": self.fps,
            "mouse_scale": self.mouse_scale,
            "total_frames": int(frames_arr.shape[0]),
            "visited_cells": tel.visited_cells if tel else 0,
            "coverage_pct": round(tel.coverage_pct, 2) if tel else 0.0,
            "anchors": self._anchors,
        }
        with (self.session_dir / "summary.json").open("w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)

        return self.session_dir

    def run_interactive(self, max_seconds: Optional[float] = None) -> Path:
        """Run interactive keyboard+mouse recording loop (F7 REC/PAUSE, F6 tag, F12 finish)."""
        self._mouse_tracker.start()
        recording = False
        step_period = 1.0 / self.fps
        start_wall = time.perf_counter()
        console = Console()

        def _render_status() -> Table:
            tbl = Table(show_header=True, header_style="bold cyan")
            for h in ("Статус", "Кадры", "Время (с)", "Квадрат", "Часы", "Зелёных кв.", "Клавиши"):
                tbl.add_column(h, justify="center")
            tel = self._last_telemetry
            state = "[bold red]REC[/]" if recording else "[yellow]ПАУЗА (нажмите F7)[/]"
            elapsed = time.perf_counter() - start_wall
            tbl.add_row(
                state,
                str(len(self._frames)),
                f"{elapsed:.1f}",
                tel.grid_cell if tel else "-",
                tel.clock_str if tel else "-",
                f"{tel.visited_cells}/{tel.total_cells}" if tel else "0/100",
                "F7: старт/пауза | F6: метка | F12: сохранить",
            )
            return tbl

        try:
            with Live(_render_status(), console=console, auto_refresh=False) as live:
                live.refresh()
                while True:
                    loop_t0 = time.perf_counter()
                    if max_seconds is not None and (loop_t0 - start_wall) >= max_seconds:
                        break

                    keys = self._kb_tracker.poll()
                    _ = keys
                    if self._kb_tracker.was_just_pressed("f12"):
                        break
                    if self._kb_tracker.was_just_pressed("f7"):
                        recording = not recording
                        self._mouse_tracker.consume_deltas()
                        self._last_step_ts = None

                    tag = "landmark" if (recording and self._kb_tracker.was_just_pressed("f6")) else ""
                    if recording:
                        self.record_step(tag=tag)
                    else:
                        self._mouse_tracker.consume_deltas()

                    if len(self._frames) % 5 == 0 or not recording:
                        live.update(Group(_render_status()), refresh=True)

                    sleep_left = step_period - (time.perf_counter() - loop_t0)
                    if sleep_left > 0:
                        time.sleep(sleep_left)
        finally:
            self._mouse_tracker.stop()
            if self.hud_display is not None:
                self.hud_display.close()

        return self.save_session()


def rebuild_actions_from_raw_log(
    demo_dir: Union[str, Path],
    scheme: str = "keyboard_mouse",
    mouse_scale: Optional[float] = None,
) -> int:
    """Recompute actions.npy from raw_inputs.jsonl after key-mapping updates."""
    root = Path(demo_dir)
    raw_path = root / "raw_inputs.jsonl"
    if not raw_path.exists():
        raise FileNotFoundError(f"raw_inputs.jsonl not found in {root}")

    eff_scale = mouse_scale
    if eff_scale is None:
        summary_path = root / "summary.json"
        if summary_path.exists():
            try:
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
                eff_scale = float(summary.get("mouse_scale", 40.0))
            except Exception:
                eff_scale = 40.0
        else:
            eff_scale = 40.0

    rebuilt: List[Tuple[float, float, float, float]] = []
    for line in raw_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        act = inputs_to_action(
            keys=rec.get("keys", ()),
            mouse_dx=int(rec.get("mouse_dx", 0)),
            mouse_dy=int(rec.get("mouse_dy", 0)),
            mouse_scale=float(eff_scale),
            scheme=scheme,
        )
        rebuilt.append(act)

    actions_arr = np.asarray(rebuilt, dtype=np.float32)
    np.save(root / "actions.npy", actions_arr)
    return int(actions_arr.shape[0])
