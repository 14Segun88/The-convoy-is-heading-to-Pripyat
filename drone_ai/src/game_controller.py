"""Drone flight control emulation via Virtual Xbox 360 Gamepad, keyboard, or dry-run."""

from __future__ import annotations

from abc import ABC, abstractmethod
import atexit
import ctypes
from ctypes import wintypes
from enum import Enum
import importlib.util
import math
import os
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple
import weakref

from .utils.config import ControllerConfig


class DroneAction(Enum):
    """Discrete and directional drone control actions."""

    FORWARD = "w"
    BACKWARD = "s"
    LEFT = "a"
    RIGHT = "d"
    UP = "space"
    DOWN = "ctrl"
    YAW_LEFT = "q"
    YAW_RIGHT = "e"
    THERMAL_VISION = "t"
    SWITCH_DRONE = "tab"
    DROP_PAYLOAD = "f"
    RESET_MISSION = "r"


class GamepadDriverNotFoundError(RuntimeError):
    """Raised when ViGEmBus kernel driver is missing for virtual Xbox 360 gamepad."""


def find_vigembus_installer() -> Optional[str]:
    """Locate bundled ViGEmBus installer (.msi or .exe, preferring x64) in vgamepad."""
    spec = importlib.util.find_spec("vgamepad")
    if spec is None or not spec.origin:
        return None
    pkg_dir = os.path.dirname(spec.origin)
    matches = []
    for root, _dirs, files in os.walk(pkg_dir):
        for name in sorted(files):
            lower = name.lower()
            if "vigembus" in lower and lower.endswith((".msi", ".exe")):
                matches.append(os.path.join(root, name))
    if not matches:
        return None
    matches.sort(key=lambda p: (0 if "x64" in p.lower() else 1, p.lower()))
    return matches[0]


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    """Clamp scalar value into [low, high]."""
    return max(low, min(high, float(value)))


def _is_game_window_focused(keywords: Sequence[str]) -> bool:
    """Return True if the active foreground window matches any target keyword."""
    if sys.platform != "win32":
        return True
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        title = (win32gui.GetWindowText(hwnd) or "").lower()
        return any(kw.lower() in title for kw in keywords if kw)
    except Exception:
        return False


class BaseControlBackend(ABC):
    """Abstract control backend receiving normalized Mode-2 axes and discrete buttons."""

    @abstractmethod
    def set_axes(
        self,
        forward_pitch: float,
        right_roll: float,
        throttle: float,
        yaw: float,
    ) -> None:
        """Apply continuous stick axes in [-1.0, 1.0]."""

    @abstractmethod
    def press_button(self, button_name: str, duration: float = 0.05) -> None:
        """Press and release a discrete gamepad button or keyboard key."""

    def scroll_wheel(self, notches: int) -> None:
        """Scroll mouse wheel by `notches` detents (+up, -down) if supported."""
        return None

    @abstractmethod
    def reset(self) -> None:
        """Immediately return all sticks, triggers, and buttons to neutral."""

    def close(self) -> None:
        """Reset and release backend resources."""
        self.reset()


class VirtualGamepadBackend(BaseControlBackend):
    """Virtual Xbox 360 gamepad backend using vgamepad (Mode-2 FPV sticks)."""

    def __init__(self, gamepad_factory=None) -> None:
        try:
            import vgamepad as vg

            self._vg = vg
            factory = gamepad_factory or vg.VX360Gamepad
            self.gamepad = factory()
        except ImportError as exc:
            raise ImportError(
                "Пакет 'vgamepad' не установлен. Установите: pip install vgamepad"
            ) from exc
        except Exception as exc:
            installer = find_vigembus_installer()
            installer_hint = (
                f" Установщик найден: {installer}"
                if installer
                else " Скачайте ViGEmBusSetup_x64.msi с github.com/nefarius/ViGEmBus/releases."
            )
            raise GamepadDriverNotFoundError(
                "Драйвер виртуального геймпада ViGEmBus не установлен или не запущен в Windows."
                f"{installer_hint} Исходная ошибка: {exc}"
            ) from exc

        self._pressed_buttons: Set[int] = set()

    def set_axes(
        self,
        forward_pitch: float,
        right_roll: float,
        throttle: float,
        yaw: float,
    ) -> None:
        """Map Mode-2 FPV sticks: left=(yaw, throttle), right=(right_roll, forward_pitch)."""
        self.gamepad.left_joystick_float(
            x_value_float=_clamp(yaw),
            y_value_float=_clamp(throttle),
        )
        self.gamepad.right_joystick_float(
            x_value_float=_clamp(right_roll),
            y_value_float=_clamp(forward_pitch),
        )
        self.gamepad.update()

    def press_button(self, button_name: str, duration: float = 0.05) -> None:
        """Press an XUSB_BUTTON constant or fall back to keyboard via pydirectinput."""
        btn_enum = getattr(self._vg, "XUSB_BUTTON", None)
        btn_code = getattr(btn_enum, button_name, None) if btn_enum is not None else None
        if btn_code is not None:
            self.gamepad.press_button(button=btn_code)
            self._pressed_buttons.add(btn_code)
            self.gamepad.update()
            if duration > 0:
                time.sleep(duration)
            self.gamepad.release_button(button=btn_code)
            self._pressed_buttons.discard(btn_code)
            self.gamepad.update()
            return

        # Fallback to keyboard key if button_name is not an Xbox button constant
        try:
            import pydirectinput

            pydirectinput.PAUSE = 0.0
            pydirectinput.keyDown(button_name)
            if duration > 0:
                time.sleep(duration)
            pydirectinput.keyUp(button_name)
        except Exception:
            pass

    def reset(self) -> None:
        """Center both sticks, zero triggers, and release any held Xbox buttons."""
        self.gamepad.left_joystick_float(x_value_float=0.0, y_value_float=0.0)
        self.gamepad.right_joystick_float(x_value_float=0.0, y_value_float=0.0)
        self.gamepad.left_trigger_float(value_float=0.0)
        self.gamepad.right_trigger_float(value_float=0.0)
        for btn_code in list(self._pressed_buttons):
            try:
                self.gamepad.release_button(button=btn_code)
            except Exception:
                pass
        self._pressed_buttons.clear()
        self.gamepad.update()


def _send_mouse_input(
    dx: int = 0,
    dy: int = 0,
    mouse_data: int = 0,
    flags: int = 0x0001,
) -> None:
    """Send relative mouse motion or wheel event on Windows via Win32 SendInput."""
    if sys.platform != "win32":
        return

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("_iu", _INPUT_UNION)]

    inp = _INPUT(
        type=0,  # INPUT_MOUSE
        _iu=_INPUT_UNION(
            mi=_MOUSEINPUT(
                dx=int(dx),
                dy=int(dy),
                mouseData=ctypes.c_uint32(int(mouse_data)).value,
                dwFlags=int(flags),
                time=0,
                dwExtraInfo=0,
            )
        ),
    )
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _send_relative_mouse_move(dx: int, dy: int) -> None:
    """Send relative hardware mouse delta on Windows using Win32 SendInput."""
    if dx != 0 or dy != 0:
        _send_mouse_input(dx=dx, dy=dy, mouse_data=0, flags=0x0001)


def _send_mouse_wheel(notches: int) -> None:
    """Scroll mouse wheel by signed detent count (+1 up, -1 down) via SendInput."""
    if notches != 0:
        _send_mouse_input(dx=0, dy=0, mouse_data=int(notches) * 120, flags=0x0800)


class KeyboardMouseBackend(BaseControlBackend):
    """Simultaneous keyboard state and optional relative-mouse pitch/roll backend."""

    _AXIS_KEY_TABLE: Tuple[Tuple[str, str, str], ...] = (
        ("forward_pitch", "w", "s"),
        ("right_roll", "d", "a"),
        ("throttle", "space", "ctrl"),
        ("yaw", "e", "q"),
    )

    _KM_KEY_TABLE: Tuple[Tuple[str, str, str], ...] = (
        ("throttle", "w", "s"),
        ("yaw", "d", "a"),
    )

    def __init__(
        self,
        axis_threshold: float = 0.15,
        require_game_focus: bool = False,
        window_title_keywords: Sequence[str] = ("FPVKamikazeDrone", "FPV Kamikaze"),
        use_mouse_for_pitch_roll: bool = False,
        mouse_sensitivity_px: float = 24.0,
        mouse_substeps: int = 1,
        mouse_substep_interval_s: float = 0.014,
        yaw_pulse_max_s: float = 0.0,
        yaw_pulse_min_s: float = 0.0,
        yaw_pulse_cooldown_s: float = 0.0,
        mouse_tick_px: int = 0,
        yaw_roll_ff_px_per_s: float = 0.0,
        throttle_pwm_period_s: float = 0.0,
        throttle_pwm_min_pulse_s: float = 0.025,
        key_reassert_interval_s: float = 0.0,
        mouse_mover: Optional[Callable[[int, int], None]] = None,
        wheel_mover: Optional[Callable[[int], None]] = None,
        pdi_module: Optional[object] = None,
    ) -> None:
        if pdi_module is not None:
            self._pdi = pdi_module
        else:
            try:
                import pydirectinput
            except ImportError as exc:
                raise ImportError(
                    "Пакет 'pydirectinput' не установлен. Установите: pip install pydirectinput"
                ) from exc
            self._pdi = pydirectinput

        self._pdi.PAUSE = 0.0
        self.axis_threshold = axis_threshold
        self.require_game_focus = require_game_focus
        self.window_title_keywords = tuple(window_title_keywords)
        self.use_mouse_for_pitch_roll = bool(use_mouse_for_pitch_roll)
        self.mouse_sensitivity_px = float(mouse_sensitivity_px)
        self.mouse_substeps = max(1, int(mouse_substeps))
        self.mouse_substep_interval_s = max(0.0, float(mouse_substep_interval_s))
        self.yaw_pulse_max_s = max(0.0, float(yaw_pulse_max_s))
        self.yaw_pulse_min_s = max(0.0, float(yaw_pulse_min_s))
        self.yaw_pulse_cooldown_s = max(0.0, float(yaw_pulse_cooldown_s))
        self.mouse_tick_px = max(0, int(mouse_tick_px))
        self.yaw_roll_ff_px_per_s = max(0.0, float(yaw_roll_ff_px_per_s))
        self.throttle_pwm_period_s = max(0.0, float(throttle_pwm_period_s))
        self.throttle_pwm_min_pulse_s = max(0.015, float(throttle_pwm_min_pulse_s))
        self.key_reassert_interval_s = max(0.0, float(key_reassert_interval_s))
        self._last_reassert_ts: float = 0.0
        self._last_w_reassert_ts: float = 0.0
        self._mouse_mover = mouse_mover or _send_relative_mouse_move
        self._wheel_mover = wheel_mover or _send_mouse_wheel
        self._held_keys: Set[str] = set()
        self._key_lock = threading.Lock()
        self._pulse_lock = threading.Lock()
        self._pulsing_key: Optional[str] = None
        self._pulse_gen: int = 0
        self._pwm_lock = threading.Lock()
        self._w_clock_lock = threading.Lock()
        self._pwm_gen: int = 0
        self._pwm_duty: float = 0.0
        self._pwm_thread: Optional[threading.Thread] = None
        self._w_pwm_down: bool = False
        self._w_track_on: bool = False
        self._w_track_ts: Optional[float] = None
        self._w_acc_on_s: float = 0.0
        self._w_acc_total_s: float = 0.0
        self.last_throttle_duty: Optional[float] = None
        self._mouse_gen: int = 0
        self._mouse_rem_x: float = 0.0
        self._mouse_rem_y: float = 0.0
        self._last_cmd_sign_x: int = 0
        self._last_cmd_sign_y: int = 0
        self._last_yaw_pulse_ts: float = -1e9
        self._last_yaw_pulse_sign: int = 0
        self.last_sent_dx: int = 0
        self.last_sent_dy: int = 0
        self.last_emitted_dx: int = 0
        self.last_emitted_dy: int = 0
        self.last_focus_ok: bool = True
        self.last_yaw_key: str = ""
        self.last_yaw_pulse_ms: int = 0

    @property
    def held_keys(self) -> Set[str]:
        """Return a copy of currently held virtual keyboard keys (including active yaw pulse and W PWM)."""
        keys = set(self._held_keys)
        if self._pulsing_key:
            keys.add(self._pulsing_key)
        if self._w_pwm_down:
            keys.add("w")
        return keys

    def _update_w_clock(self, is_on: bool, now: Optional[float] = None) -> None:
        """Accumulate wall-clock ON and total duration of the W throttle key."""
        t_now = time.monotonic() if now is None else float(now)
        with self._w_clock_lock:
            if self._w_track_ts is not None:
                dt = max(0.0, t_now - self._w_track_ts)
                self._w_acc_total_s += dt
                if self._w_track_on:
                    self._w_acc_on_s += dt
            self._w_track_ts = t_now
            self._w_track_on = bool(is_on)

    def reset_w_clock(self) -> None:
        """Reset wall-clock W throttle accumulator cleanly at engagement start."""
        with self._w_clock_lock:
            self._w_track_ts = None
            self._w_track_on = False
            self._w_acc_on_s = 0.0
            self._w_acc_total_s = 0.0

    def get_w_on_fraction(self) -> float:
        """Return measured wall-clock fraction [0.0, 1.0] that W has been held ON."""
        is_on = "w" in self.held_keys
        t_now = time.monotonic()
        with self._w_clock_lock:
            if self._w_track_ts is None:
                return 0.0
            dt = max(0.0, t_now - self._w_track_ts)
            self._w_acc_total_s += dt
            if self._w_track_on:
                self._w_acc_on_s += dt
            self._w_track_ts = t_now
            self._w_track_on = is_on
            if self._w_acc_total_s <= 1e-6:
                return 0.0
            return max(0.0, min(1.0, self._w_acc_on_s / self._w_acc_total_s))

    def _set_w_pwm_key(self, down: bool) -> None:
        """Thread-safely transition physical 'w' key state for PWM and record exact timing."""
        with self._key_lock:
            if down and not self._w_pwm_down:
                self._w_pwm_down = True
                try:
                    self._pdi.keyDown("w")
                except Exception:
                    pass
                self._update_w_clock(True)
            elif not down and self._w_pwm_down:
                self._w_pwm_down = False
                try:
                    self._pdi.keyUp("w")
                except Exception:
                    pass
                self._update_w_clock(False)
            else:
                self._update_w_clock(self._w_pwm_down)

    def _stop_throttle_pwm(self) -> None:
        """Stop any active W-key PWM worker thread and release 'w' immediately."""
        with self._pwm_lock:
            self._pwm_gen += 1
            self._pwm_duty = 0.0
            self._pwm_thread = None
        self._set_w_pwm_key(False)

    def _apply_throttle_pwm(self, throttle: float) -> None:
        """Drive W throttle via time-proportioned PWM duty cycle [0.0, 1.0]."""
        duty = max(0.0, min(1.0, float(throttle))) if throttle > self.axis_threshold else 0.0
        self.last_throttle_duty = round(duty, 4)
        period = max(0.06, float(self.throttle_pwm_period_s))
        min_p = max(0.015, min(0.45 * period, float(self.throttle_pwm_min_pulse_s)))

        if duty <= 0.0 or (period * duty) < min_p:
            self._stop_throttle_pwm()
            return

        if duty >= 0.99 or (period * (1.0 - duty)) < min_p:
            with self._pwm_lock:
                self._pwm_gen += 1
                self._pwm_duty = 1.0
                self._pwm_thread = None
            was_down = self._w_pwm_down
            self._set_w_pwm_key(True)
            now_mono = time.monotonic()
            if was_down and self.key_reassert_interval_s > 0.0:
                if (now_mono - self._last_w_reassert_ts) >= self.key_reassert_interval_s:
                    with self._key_lock:
                        try:
                            self._pdi.keyDown("w")
                        except Exception:
                            pass
                    self._last_w_reassert_ts = now_mono
            elif not was_down:
                self._last_w_reassert_ts = now_mono
            return

        with self._pwm_lock:
            self._pwm_duty = duty
            if self._pwm_thread is not None and self._pwm_thread.is_alive():
                return
            self._pwm_gen += 1
            gen = self._pwm_gen

            def _pwm_worker() -> None:
                try:
                    while True:
                        with self._pwm_lock:
                            if self._pwm_gen != gen:
                                return
                            cur_duty = self._pwm_duty
                        if self.require_game_focus and not _is_game_window_focused(self.window_title_keywords):
                            self._set_w_pwm_key(False)
                            return
                        on_s = period * cur_duty
                        off_s = period - on_s
                        if on_s > 0.0:
                            self._set_w_pwm_key(True)
                            deadline = time.monotonic() + on_s
                            while True:
                                with self._pwm_lock:
                                    if self._pwm_gen != gen:
                                        return
                                rem = deadline - time.monotonic()
                                if rem <= 0.0:
                                    break
                                time.sleep(min(0.008, rem))
                        if off_s > 0.0:
                            self._set_w_pwm_key(False)
                            deadline = time.monotonic() + off_s
                            while True:
                                with self._pwm_lock:
                                    if self._pwm_gen != gen:
                                        return
                                rem = deadline - time.monotonic()
                                if rem <= 0.0:
                                    break
                                time.sleep(min(0.008, rem))
                finally:
                    is_current = False
                    with self._pwm_lock:
                        if self._pwm_gen == gen:
                            is_current = True
                            self._pwm_thread = None
                    if is_current:
                        self._set_w_pwm_key(False)

            th = threading.Thread(target=_pwm_worker, daemon=True, name="w-pwm")
            self._pwm_thread = th
            th.start()

    def _cancel_yaw_pulse(self) -> None:
        with self._pulse_lock:
            self._pulse_gen += 1
            active = self._pulsing_key
            self._pulsing_key = None
        if active is not None:
            with self._key_lock:
                try:
                    self._pdi.keyUp(active)
                except Exception:
                    pass

    def _trigger_yaw_pulse(self, key: str, duration_s: float) -> None:
        """Press a yaw key for a bounded duration in a non-blocking daemon thread."""
        dur = max(0.018, float(duration_s))
        with self._pulse_lock:
            self._pulse_gen += 1
            gen = self._pulse_gen
            prev = self._pulsing_key
            self._pulsing_key = key
        if prev is not None and prev != key:
            with self._key_lock:
                try:
                    self._pdi.keyUp(prev)
                except Exception:
                    pass
        with self._key_lock:
            try:
                self._pdi.keyDown(key)
            except Exception:
                pass

        def _release_later() -> None:
            time.sleep(dur)
            with self._pulse_lock:
                if self._pulse_gen != gen or self._pulsing_key != key:
                    return
                self._pulsing_key = None
            with self._key_lock:
                try:
                    self._pdi.keyUp(key)
                except Exception:
                    pass

        threading.Thread(target=_release_later, daemon=True, name="yaw-pulse-rel").start()

    @staticmethod
    def _quantize_axis_ticks(
        delta: int,
        rem: float,
        last_sign: int,
        tick: int,
    ) -> Tuple[int, int, float, int]:
        """Accumulate sub-tick deltas (sigma-delta) into crisp fixed-size mouse ticks."""
        if delta == 0:
            return 0, 0, 0.0, 0
        cmd_sign = 1 if delta > 0 else -1
        if last_sign != 0 and cmd_sign != last_sign:
            rem = 0.0
        acc = rem + float(delta)
        n_ticks = min(4, int(math.floor(abs(acc) / float(tick) + 0.5)))
        if n_ticks <= 0:
            new_rem = max(-0.5 * float(tick), min(0.5 * float(tick), acc))
            return 0, 0, new_rem, cmd_sign
        out_sign = 1 if acc > 0.0 else (-1 if acc < 0.0 else 0)
        emitted = float(out_sign * n_ticks * tick)
        new_rem = max(-0.5 * float(tick), min(0.5 * float(tick), acc - emitted))
        return n_ticks, out_sign, new_rem, cmd_sign

    def _dispatch_mouse_delta(self, dx: int, dy: int) -> None:
        """Send mouse delta either as sigma-delta quantized ticks, single delta, or micro-substeps."""
        if dx == 0 and dy == 0:
            self.last_emitted_dx = 0
            self.last_emitted_dy = 0
            return
        if self.mouse_tick_px > 0:
            tick = self.mouse_tick_px
            n_x, sx, self._mouse_rem_x, self._last_cmd_sign_x = self._quantize_axis_ticks(
                dx, self._mouse_rem_x, self._last_cmd_sign_x, tick
            )
            n_y, sy, self._mouse_rem_y, self._last_cmd_sign_y = self._quantize_axis_ticks(
                dy, self._mouse_rem_y, self._last_cmd_sign_y, tick
            )
            n_ticks = max(n_x, n_y)
            if n_ticks <= 0:
                self.last_emitted_dx = 0
                self.last_emitted_dy = 0
                return
            chunks = [
                (sx * tick if i < n_x else 0, sy * tick if i < n_y else 0)
                for i in range(n_ticks)
            ]
        else:
            steps = min(self.mouse_substeps, max(abs(dx), abs(dy)))
            if steps <= 1:
                self.last_emitted_dx = int(dx)
                self.last_emitted_dy = int(dy)
                self._mouse_mover(dx, dy)
                return

            # Precompute integer chunks summing to exact (dx, dy)
            chunks = []
            acc_x = 0
            acc_y = 0
            for i in range(1, steps + 1):
                tgt_x = int(round(dx * i / steps))
                tgt_y = int(round(dy * i / steps))
                chunks.append((tgt_x - acc_x, tgt_y - acc_y))
                acc_x = tgt_x
                acc_y = tgt_y

        self.last_emitted_dx = sum(cx for cx, _ in chunks)
        self.last_emitted_dy = sum(cy for _, cy in chunks)

        if len(chunks) <= 1 or self.mouse_substep_interval_s <= 0.0:
            for cx, cy in chunks:
                if cx != 0 or cy != 0:
                    self._mouse_mover(cx, cy)
            return

        self._mouse_gen += 1
        gen = self._mouse_gen
        first_x, first_y = chunks[0]
        if first_x != 0 or first_y != 0:
            self._mouse_mover(first_x, first_y)
        rest = chunks[1:]
        interval = self.mouse_substep_interval_s

        def _stream_rest() -> None:
            for cx, cy in rest:
                time.sleep(interval)
                if self._mouse_gen != gen:
                    return
                if cx != 0 or cy != 0:
                    try:
                        self._mouse_mover(cx, cy)
                    except Exception:
                        return

        threading.Thread(target=_stream_rest, daemon=True, name="mouse-substep").start()

    def _sync_keys(self, desired: Set[str]) -> None:
        """Press newly active keys, release inactive keys, and optionally re-assert held keys."""
        to_release = self._held_keys - desired
        to_press = desired - self._held_keys
        if not to_release and not to_press:
            reassert_due = (
                self.key_reassert_interval_s > 0.0
                and bool(desired)
                and (time.monotonic() - self._last_reassert_ts) >= self.key_reassert_interval_s
            )
            if not reassert_due:
                return
        with self._key_lock:
            for key in to_release:
                self._pdi.keyUp(key)
            for key in to_press:
                self._pdi.keyDown(key)
            already_held = desired & self._held_keys
            if self.key_reassert_interval_s > 0.0 and already_held:
                now = time.monotonic()
                if (now - self._last_reassert_ts) >= self.key_reassert_interval_s:
                    for key in already_held:
                        self._pdi.keyDown(key)
                    self._last_reassert_ts = now
            elif to_press:
                self._last_reassert_ts = time.monotonic()
        self._held_keys = set(desired)

    def set_axes(
        self,
        forward_pitch: float,
        right_roll: float,
        throttle: float,
        yaw: float,
    ) -> None:
        """Update held keyboard keys and optional mouse pitch/roll deltas."""
        if self.require_game_focus and not _is_game_window_focused(self.window_title_keywords):
            self.last_focus_ok = False
            self.last_sent_dx = 0
            self.last_sent_dy = 0
            self.last_emitted_dx = 0
            self.last_emitted_dy = 0
            self.last_yaw_key = ""
            self.last_yaw_pulse_ms = 0
            self.last_throttle_duty = 0.0
            self._mouse_rem_x = 0.0
            self._mouse_rem_y = 0.0
            self._last_cmd_sign_x = 0
            self._last_cmd_sign_y = 0
            self._last_yaw_pulse_sign = 0
            self._cancel_yaw_pulse()
            self._stop_throttle_pwm()
            if self._held_keys:
                self._sync_keys(set())
            return
        self.last_focus_ok = True

        axis_values = {
            "forward_pitch": forward_pitch,
            "right_roll": right_roll,
            "throttle": throttle,
            "yaw": yaw,
        }
        table = self._KM_KEY_TABLE if self.use_mouse_for_pitch_roll else self._AXIS_KEY_TABLE
        desired: Set[str] = set()
        use_yaw_pulse = self.yaw_pulse_max_s > 0.0 and self.use_mouse_for_pitch_roll
        use_throttle_pwm = self.throttle_pwm_period_s > 0.0 and self.use_mouse_for_pitch_roll
        for attr, pos_key, neg_key in table:
            if use_yaw_pulse and attr == "yaw":
                continue
            val = axis_values[attr]
            if use_throttle_pwm and attr == "throttle":
                if val < -self.axis_threshold:
                    desired.add(neg_key)
                continue
            if val > self.axis_threshold:
                desired.add(pos_key)
            elif val < -self.axis_threshold:
                desired.add(neg_key)

        if use_throttle_pwm and throttle <= self.axis_threshold:
            self._stop_throttle_pwm()
        self._sync_keys(desired)
        if use_throttle_pwm:
            if throttle < -self.axis_threshold:
                self._stop_throttle_pwm()
                self.last_throttle_duty = 0.0
            else:
                self._apply_throttle_pwm(throttle)
        else:
            w_now = "w" in self._held_keys
            self._update_w_clock(w_now)
            self.last_throttle_duty = 1.0 if w_now else 0.0

        active_yaw_pulse_s = 0.0
        active_yaw_sign = 0
        if use_yaw_pulse:
            if abs(yaw) > self.axis_threshold:
                y_key = "d" if yaw > 0.0 else "a"
                y_sign = 1 if y_key == "d" else -1
                now_mono = time.monotonic()
                in_cooldown = (
                    self.yaw_pulse_cooldown_s > 0.0
                    and y_sign == self._last_yaw_pulse_sign
                    and (now_mono - self._last_yaw_pulse_ts) < self.yaw_pulse_cooldown_s
                    and abs(yaw) < 0.85
                )
                if in_cooldown:
                    self.last_yaw_key = ""
                    self.last_yaw_pulse_ms = 0
                else:
                    min_pulse = max(0.022, self.yaw_pulse_min_s)
                    pulse_scale = 1.35 if abs(yaw) >= 0.85 else 1.0
                    max_pulse = max(min_pulse, self.yaw_pulse_max_s * pulse_scale)
                    pulse_s = max(
                        min_pulse,
                        min(
                            max_pulse,
                            abs(yaw) * self.yaw_pulse_max_s * pulse_scale,
                        ),
                    )
                    self._last_yaw_pulse_ts = now_mono
                    self._last_yaw_pulse_sign = y_sign
                    active_yaw_pulse_s = pulse_s
                    active_yaw_sign = y_sign
                    self.last_yaw_key = y_key
                    self.last_yaw_pulse_ms = int(round(pulse_s * 1000.0))
                    self._trigger_yaw_pulse(y_key, pulse_s)
            else:
                self._last_yaw_pulse_sign = 0
                self.last_yaw_key = ""
                self.last_yaw_pulse_ms = 0
                self._cancel_yaw_pulse()

        if self.use_mouse_for_pitch_roll:
            dx_ff = (
                int(round(active_yaw_sign * active_yaw_pulse_s * self.yaw_roll_ff_px_per_s))
                if (self.yaw_roll_ff_px_per_s > 0.0 and active_yaw_pulse_s > 0.0)
                else 0
            )
            dx = int(round(_clamp(right_roll) * self.mouse_sensitivity_px)) + dx_ff
            dy = int(round(-_clamp(forward_pitch) * self.mouse_sensitivity_px))
            if dx == 0:
                self._mouse_rem_x = 0.0
                self._last_cmd_sign_x = 0
            if dy == 0:
                self._mouse_rem_y = 0.0
                self._last_cmd_sign_y = 0
            self.last_sent_dx = dx
            self.last_sent_dy = dy
            self.last_emitted_dx = 0
            self.last_emitted_dy = 0
            if dx != 0 or dy != 0:
                self._dispatch_mouse_delta(dx, dy)
        else:
            self.last_sent_dx = 0
            self.last_sent_dy = 0
            self.last_emitted_dx = 0
            self.last_emitted_dy = 0

    def press_button(self, button_name: str, duration: float = 0.05) -> None:
        """Hold and release a keyboard key cleanly."""
        if self.require_game_focus and not _is_game_window_focused(self.window_title_keywords):
            return
        self._pdi.keyDown(button_name)
        if duration > 0:
            time.sleep(duration)
        self._pdi.keyUp(button_name)

    def scroll_wheel(self, notches: int) -> None:
        """Scroll mouse wheel (e.g. camera gimbal tilt) when game window is focused."""
        if notches == 0:
            return
        if self.require_game_focus and not _is_game_window_focused(self.window_title_keywords):
            return
        self._wheel_mover(int(notches))

    def reset(self) -> None:
        """Release all currently held keyboard keys and cancel active pulses/sweeps."""
        self._mouse_gen += 1
        self._cancel_yaw_pulse()
        self._stop_throttle_pwm()
        self._mouse_rem_x = 0.0
        self._mouse_rem_y = 0.0
        self._last_cmd_sign_x = 0
        self._last_cmd_sign_y = 0
        self._last_yaw_pulse_ts = -1e9
        self._last_yaw_pulse_sign = 0
        self.last_sent_dx = 0
        self.last_sent_dy = 0
        self.last_emitted_dx = 0
        self.last_emitted_dy = 0
        self.last_yaw_key = ""
        self.last_yaw_pulse_ms = 0
        self.last_throttle_duty = None
        with self._w_clock_lock:
            self._w_track_ts = None
            self._w_track_on = False
            self._w_acc_on_s = 0.0
            self._w_acc_total_s = 0.0
        if self._held_keys:
            self._sync_keys(set())


class DryRunBackend(BaseControlBackend):
    """In-memory recording backend for unit tests and mock simulation runs."""

    def __init__(self) -> None:
        self.last_axes: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self.history: List[Tuple[float, float, float, float]] = []
        self.pressed_buttons: List[Tuple[str, float]] = []
        self.wheel_history: List[int] = []
        self.reset_count: int = 0

    def set_axes(
        self,
        forward_pitch: float,
        right_roll: float,
        throttle: float,
        yaw: float,
    ) -> None:
        axes = (
            _clamp(forward_pitch),
            _clamp(right_roll),
            _clamp(throttle),
            _clamp(yaw),
        )
        self.last_axes = axes
        self.history.append(axes)

    def press_button(self, button_name: str, duration: float = 0.05) -> None:
        self.pressed_buttons.append((button_name, duration))

    def scroll_wheel(self, notches: int) -> None:
        if notches != 0:
            self.wheel_history.append(int(notches))

    def reset(self) -> None:
        self.last_axes = (0.0, 0.0, 0.0, 0.0)
        self.reset_count += 1


_DIRECTIONAL_VECTORS: Dict[DroneAction, Tuple[float, float, float, float]] = {
    DroneAction.FORWARD: (1.0, 0.0, 0.0, 0.0),
    DroneAction.BACKWARD: (-1.0, 0.0, 0.0, 0.0),
    DroneAction.RIGHT: (0.0, 1.0, 0.0, 0.0),
    DroneAction.LEFT: (0.0, -1.0, 0.0, 0.0),
    DroneAction.UP: (0.0, 0.0, 1.0, 0.0),
    DroneAction.DOWN: (0.0, 0.0, -1.0, 0.0),
    DroneAction.YAW_RIGHT: (0.0, 0.0, 0.0, 1.0),
    DroneAction.YAW_LEFT: (0.0, 0.0, 0.0, -1.0),
}


class GameController:
    """High-level FPV flight controller with smoothing, deadzone, safety stop, and cleanup.

    Axis convention for ``move(forward, right, up, yaw)``:
        - ``forward`` -> right stick Y (pitch forward/back)
        - ``right``   -> right stick X (roll right/left)
        - ``up``      -> left stick Y (throttle up/down)
        - ``yaw``     -> left stick X (yaw right/left)
    """

    def __init__(
        self,
        config: Optional[ControllerConfig] = None,
        backend: Optional[str] = None,
        key_hold_time: Optional[float] = None,
        enable_emergency_stop: Optional[bool] = None,
        window_title_keywords: Sequence[str] = ("FPVKamikazeDrone", "FPV Kamikaze"),
        backend_instance: Optional[BaseControlBackend] = None,
    ) -> None:
        self.config = config or ControllerConfig()
        if backend is not None:
            self.config.backend = backend
        if key_hold_time is not None:
            self.config.key_hold_time = key_hold_time

        self.window_title_keywords = tuple(window_title_keywords)
        self.emergency_stopped: bool = False
        self._smoothed_axes: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._closed: bool = False
        self._listener = None

        if backend_instance is not None:
            self.backend = backend_instance
        else:
            self.backend = self._create_backend(self.config.backend)

        if enable_emergency_stop is None:
            enable_emergency_stop = self.config.backend != "dry_run" and backend_instance is None
        if enable_emergency_stop:
            self._start_emergency_listener()

        self_ref = weakref.ref(self)
        atexit.register(lambda: (obj := self_ref()) is not None and obj.close())

    def _create_backend(self, name: str) -> BaseControlBackend:
        """Instantiate configured control backend by name."""
        key = name.lower()
        if key == "gamepad":
            return VirtualGamepadBackend()
        if key == "keyboard":
            return KeyboardMouseBackend(
                require_game_focus=self.config.require_game_focus,
                window_title_keywords=self.window_title_keywords,
                use_mouse_for_pitch_roll=False,
                key_reassert_interval_s=self.config.key_reassert_interval_s,
            )
        if key == "keyboard_mouse":
            return KeyboardMouseBackend(
                require_game_focus=self.config.require_game_focus,
                window_title_keywords=self.window_title_keywords,
                use_mouse_for_pitch_roll=True,
                mouse_sensitivity_px=self.config.mouse_sensitivity_px,
                mouse_substeps=self.config.mouse_substeps,
                mouse_substep_interval_s=self.config.mouse_substep_interval_s,
                yaw_pulse_max_s=self.config.yaw_pulse_max_s,
                yaw_pulse_min_s=self.config.yaw_pulse_min_s,
                yaw_pulse_cooldown_s=self.config.yaw_pulse_cooldown_s,
                mouse_tick_px=self.config.mouse_tick_px,
                yaw_roll_ff_px_per_s=self.config.yaw_roll_ff_px_per_s,
                throttle_pwm_period_s=self.config.throttle_pwm_period_s,
                throttle_pwm_min_pulse_s=self.config.throttle_pwm_min_pulse_s,
                key_reassert_interval_s=self.config.key_reassert_interval_s,
            )
        if key == "dry_run":
            return DryRunBackend()
        raise ValueError(f"Unknown controller backend: {name!r}")

    def _start_emergency_listener(self) -> None:
        """Start background global hotkey listener for emergency stop (default F12)."""
        try:
            from pynput import keyboard
        except Exception:
            return

        target_name = self.config.emergency_stop_key.lower()

        def _on_press(key: object) -> None:
            key_name = getattr(key, "name", None) or getattr(key, "char", None)
            if key_name and str(key_name).lower() == target_name:
                self.trigger_emergency_stop()

        self._listener = keyboard.Listener(on_press=_on_press)
        self._listener.daemon = True
        self._listener.start()

    def trigger_emergency_stop(self) -> None:
        """Activate emergency stop and reset all controls to neutral immediately."""
        self.emergency_stopped = True
        self.neutral()

    def clear_emergency_stop(self) -> None:
        """Clear emergency stop flag so control commands can resume."""
        self.emergency_stopped = False

    def _process_axis(
        self,
        raw: float,
        scale: float,
        invert: bool,
        bias: float = 0.0,
    ) -> float:
        """Apply deadzone, scale, inversion, optional hover bias, and [-1, 1] clamp."""
        val = _clamp(raw)
        if abs(val) < self.config.deadzone:
            val = 0.0
        val *= scale
        if invert:
            val = -val
        val += bias
        return _clamp(val)

    def move(
        self,
        forward: float,
        right: float,
        up: float,
        yaw: float,
    ) -> Tuple[float, float, float, float]:
        """Smooth and dispatch normalized FPV flight axes in [-1.0, 1.0]."""
        if self.emergency_stopped:
            self.neutral()
            return (0.0, 0.0, 0.0, 0.0)

        targets = (
            self._process_axis(forward, self.config.pitch_scale, self.config.invert_pitch),
            self._process_axis(right, self.config.roll_scale, self.config.invert_roll),
            self._process_axis(
                up,
                self.config.throttle_scale,
                self.config.invert_throttle,
                bias=self.config.throttle_hover_bias,
            ),
            self._process_axis(yaw, self.config.yaw_scale, self.config.invert_yaw),
        )

        alpha = max(0.0, min(1.0, float(self.config.smoothing_alpha)))
        if alpha >= 1.0:
            smoothed = targets
        else:
            smoothed = tuple(
                alpha * t + (1.0 - alpha) * p
                for t, p in zip(targets, self._smoothed_axes)
            )
        self._smoothed_axes = smoothed  # type: ignore[assignment]
        self.backend.set_axes(*self._smoothed_axes)
        return self._smoothed_axes

    def execute_action(
        self,
        action: DroneAction,
        duration: Optional[float] = None,
    ) -> None:
        """Execute a discrete action or short directional pulse."""
        if self.emergency_stopped:
            return
        hold = self.config.key_hold_time if duration is None else duration

        if action in _DIRECTIONAL_VECTORS:
            vec = _DIRECTIONAL_VECTORS[action]
            self.backend.set_axes(*vec)
            if hold > 0:
                time.sleep(hold)
            self.neutral()
            return

        mapped = self.config.button_map.get(action.name, action.value)
        if isinstance(self.backend, KeyboardMouseBackend) and mapped.startswith("XUSB_"):
            mapped = action.value
        self.backend.press_button(mapped, duration=hold)

    def scroll_wheel(self, notches: int) -> None:
        """Scroll mouse wheel by signed detent count unless emergency-stopped."""
        if self.emergency_stopped or notches == 0:
            return
        self.backend.scroll_wheel(int(notches))

    def get_telemetry(self) -> Dict[str, object]:
        """Return actual backend output state (held keys, sent mouse dx/dy, focus) for HUD & black-box."""
        held = sorted(self.backend.held_keys) if hasattr(self.backend, "held_keys") else []
        sent_dx = int(getattr(self.backend, "last_sent_dx", 0))
        sent_dy = int(getattr(self.backend, "last_sent_dy", 0))
        emitted_dx = int(getattr(self.backend, "last_emitted_dx", 0))
        emitted_dy = int(getattr(self.backend, "last_emitted_dy", 0))
        focus_ok = bool(getattr(self.backend, "last_focus_ok", True))
        yaw_pulse_ms = int(getattr(self.backend, "last_yaw_pulse_ms", 0))
        w_held = "w" in held
        w_pwm_duty = getattr(self.backend, "last_throttle_duty", None)
        if hasattr(self.backend, "get_w_on_fraction"):
            w_on_frac_actual = round(float(self.backend.get_w_on_fraction()), 4)
        else:
            w_on_frac_actual = 1.0 if w_held else 0.0
        return {
            "backend": self.config.backend,
            "held_keys": held,
            "w_held": w_held,
            "w_pwm_duty": w_pwm_duty,
            "w_on_frac_actual": w_on_frac_actual,
            "sent_dx": sent_dx,
            "sent_dy": sent_dy,
            "emitted_dx": emitted_dx,
            "emitted_dy": emitted_dy,
            "yaw_pulse_ms": yaw_pulse_ms,
            "focus_ok": focus_ok,
            "smoothed_axes": tuple(round(float(v), 4) for v in self._smoothed_axes),
        }

    def reset_throttle_stats(self) -> None:
        """Reset wall-clock W duty statistics on the active backend, if supported."""
        if hasattr(self.backend, "reset_w_clock"):
            self.backend.reset_w_clock()

    def neutral(self) -> None:
        """Reset smoothed state and center all controls."""
        self._smoothed_axes = (0.0, 0.0, 0.0, 0.0)
        self.backend.reset()

    def stop(self) -> None:
        """Alias for neutral()."""
        self.neutral()

    def close(self) -> None:
        """Neutralize controls, stop hotkey listener, and close backend."""
        if self._closed:
            return
        self._closed = True
        try:
            self.neutral()
        except Exception:
            pass
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
        try:
            self.backend.close()
        except Exception:
            pass

    def __enter__(self) -> "GameController":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
