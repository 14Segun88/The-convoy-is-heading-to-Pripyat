"""Smart lawnmower-patrol and white-target inspection controller for the Recon drone."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple, Union

import numpy as np


@dataclass(frozen=True)
class ReconStepCommand:
    """Single-step output for SmartReconController mapped to Recon controls.

    Axis convention matches GameController.move(forward, right, up, yaw) and
    KeyboardMouseBackend._KM_KEY_TABLE:
        - ``forward`` -> mouse Y (altitude up/down, kept 0.0 during patrol/inspect)
        - ``right``   -> mouse X (horizontal yaw turn +left / +right)
        - ``up``      -> W/S keys (fly forward > 0.15 / back < -0.15)
        - ``yaw``     -> D/A keys (strafe right / left)
    """

    action: np.ndarray
    state: str
    wheel_notches: int
    key_press: Optional[str]
    key_duration: float
    locked_target: Optional[Dict[str, Any]]
    save_target_snapshot: bool
    leg_index: int
    confirmed_count: int = 0
    target_goal: int = 0
    done: bool = False
    round_index: int = 1
    practice_rounds: int = 1
    aim_error_px: Optional[float] = None
    save_training_sample: bool = False
    sample_stage: str = ""
    sweep_deg: float = 0.0
    heading_deg: float = 0.0

    @property
    def forward(self) -> float:
        return float(self.action[0])

    @property
    def right(self) -> float:
        return float(self.action[1])

    @property
    def up(self) -> float:
        return float(self.action[2])

    @property
    def yaw(self) -> float:
        return float(self.action[3])


def _clamp(val: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, float(val)))


class SmartReconController:
    """Lawnmower map patrol that hovers, gimbal-centers, zooms, and snapshots thermal targets."""

    def __init__(
        self,
        pattern: str = "turret",
        init_tilt_notches: int = 4,
        approach_duration_s: float = 3.5,
        orbit_strafe_d: float = 0.85,
        orbit_turn_left: float = -0.18,
        leg_duration_s: float = 6.0,
        turn_duration_s: float = 1.6,
        shift_duration_s: float = 2.0,
        cruise_w: float = 0.80,
        turn_mouse_rate: float = 0.45,
        scan_wiggle_amp: float = 0.12,
        inspect_lock_timeout_s: float = 1.5,
        inspect_zoom_hold_s: float = 1.4,
        inspect_unzoom_s: float = 0.35,
        inspect_cooldown_s: float = 6.0,
        wheel_interval_s: float = 0.12,
        zoom_in_key: str = "e",
        zoom_out_key: str = "q",
        target_goal: int = 4,
        turret_scan_rate: float = 0.24,
        wheel_down_sign: int = 1,
        auto_calibrate_wheel: bool = True,
        zoom_pulses: int = 3,
        revisit_yaw_tol: float = 0.35,
        revisit_pitch_tol: float = 1.5,
        practice_rounds: int = 1,
        stationary_roi: bool = False,
        mouse_x_gain: float = 0.95,
        turret_aim_timeout_s: float = 2.0,
        zoom_pulse_interval_s: float = 0.12,
        zoom_hold_s: float = 0.25,
        zoom_out_settle_s: float = 0.12,
        mouse_sensitivity_px: float = 110.0,
        sector_sweep: bool = False,
        sector_sweep_half_span: float = 0.85,
        level_circle_px: float = 2400.0,
        level_pan_step_px: float = 42.0,
        level_pan_rate: float = 0.14,
        level_settle_s: float = 0.22,
        level_start_deg: float = 90.0,
        level_tag: str = "floor",
    ) -> None:
        if pattern not in ("turret", "orbit", "snake", "level_360"):
            raise ValueError(f"Unsupported patrol pattern: {pattern!r}")
        self.pattern = pattern
        self.init_tilt_notches = max(0, int(init_tilt_notches))
        self.approach_duration_s = max(0.0, float(approach_duration_s))
        self.orbit_strafe_d = float(orbit_strafe_d)
        self.orbit_turn_left = float(orbit_turn_left)
        self.leg_duration_s = float(leg_duration_s)
        self.turn_duration_s = float(turn_duration_s)
        self.shift_duration_s = float(shift_duration_s)
        self.cruise_w = float(cruise_w)
        self.turn_mouse_rate = float(turn_mouse_rate)
        self.scan_wiggle_amp = float(scan_wiggle_amp)
        self.inspect_lock_timeout_s = float(inspect_lock_timeout_s)
        self.inspect_zoom_hold_s = float(inspect_zoom_hold_s)
        self.inspect_unzoom_s = float(inspect_unzoom_s)
        self.inspect_cooldown_s = float(inspect_cooldown_s)
        self.wheel_interval_s = float(wheel_interval_s)
        self.zoom_in_key = str(zoom_in_key)
        self.zoom_out_key = str(zoom_out_key)
        self.target_goal = max(0, int(target_goal))
        self.turret_scan_rate = float(turret_scan_rate)
        self._initial_wheel_down_sign = 1 if int(wheel_down_sign) >= 0 else -1
        self.wheel_down_sign = self._initial_wheel_down_sign
        self.auto_calibrate_wheel = bool(auto_calibrate_wheel)
        self.zoom_pulses = max(0, int(zoom_pulses))
        self.practice_rounds = max(0, int(practice_rounds))
        self.stationary_roi = bool(stationary_roi)
        yaw_tol = max(0.05, float(revisit_yaw_tol))
        pitch_tol = max(0.2, float(revisit_pitch_tol))
        if self.stationary_roi:
            yaw_tol = min(yaw_tol, 0.18)
            pitch_tol = min(pitch_tol, 0.8)
        self.revisit_yaw_tol = yaw_tol
        self.revisit_pitch_tol = pitch_tol
        self._initial_mouse_x_gain = _clamp(float(mouse_x_gain), 0.35, 2.20)
        self.mouse_x_gain = self._initial_mouse_x_gain
        self.turret_aim_timeout_s = max(0.3, float(turret_aim_timeout_s))
        self.zoom_pulse_interval_s = max(0.04, float(zoom_pulse_interval_s))
        self.zoom_hold_s = max(0.10, float(zoom_hold_s))
        self.zoom_out_settle_s = max(0.05, float(zoom_out_settle_s))
        self.mouse_sensitivity_px = max(1.0, float(mouse_sensitivity_px))
        self.sector_sweep = bool(sector_sweep)
        self.sector_sweep_half_span = max(0.25, float(sector_sweep_half_span))
        self.level_circle_px = max(60.0, float(level_circle_px))
        self.level_pan_step_px = max(5.0, float(level_pan_step_px))
        self.level_pan_rate = _clamp(abs(float(level_pan_rate)), 0.06, 0.60)
        self.level_settle_s = max(0.05, float(level_settle_s))
        self.level_start_deg = float(level_start_deg) % 360.0
        clean_tag = "".join(ch for ch in str(level_tag or "floor") if ch.isalnum() or ch in ("-", "_"))
        self.level_tag = clean_tag or "floor"

        self.reset()

    def _initial_state(self) -> str:
        if self.pattern == "level_360":
            return "level_settle"
        if self.pattern == "turret":
            return "turret_scan"
        if self.pattern == "snake":
            return "patrol_leg"
        if self.init_tilt_notches > 0:
            return "patrol_init"
        if self.approach_duration_s > 0.0:
            return "patrol_approach"
        return "patrol_orbit"

    def _resume_patrol_state(self) -> str:
        return "patrol_orbit" if self.pattern == "orbit" else "patrol_leg"

    def reset(self) -> None:
        """Reset patrol legs, turret angular memory, inspection timers, and target lock state."""
        self._state: str = self._initial_state()
        self._state_elapsed: float = 0.0
        self._leg_index: int = 0
        self._init_notches_sent: int = 0
        self._cooldown_remaining: float = 0.0
        self._wheel_cooldown: float = 0.0
        self._zoom_key_sent: bool = False
        self._unzoom_key_sent: bool = False
        self._snapshot_taken: bool = False
        self._locked_center: Optional[Tuple[float, float]] = None

        self.wheel_down_sign = self._initial_wheel_down_sign
        self.mouse_x_gain = self._initial_mouse_x_gain
        self._yaw_accum: float = 0.0
        self._wheel_pos: int = 0
        self._confirmed_angles: list[Tuple[float, float]] = []
        self._aim_lost_elapsed: float = 0.0
        self._wheel_cal_pending: bool = False
        self._wheel_cal_ref_ey: Optional[float] = None
        self._wheel_cal_ref_ex: Optional[float] = None
        self._wheel_sign_verified_count: int = 0
        self._sky_cal_pending: bool = False
        self._sky_cal_ref_frac: Optional[float] = None
        self._sky_stuck_pulses: int = 0
        self._zoom_pulses_sent: int = 0
        self._zoom_pulse_timer: float = 0.0
        self._hold_elapsed: float = 0.0
        self._last_target_angles: Tuple[float, float] = (0.0, 0.0)
        self._round_index: int = 1
        self._rounds_completed: int = 0
        self._total_confirmations: int = 0
        self._aim_errors_px: list[float] = []
        self._last_aim_error_px: Optional[float] = None
        self._prev_aim_ex: Optional[float] = None
        self._prev_aim_right: float = 0.0
        self._pending_wide_sample: bool = False
        self._scan_time: float = 0.0
        self._stationary_stall_elapsed: float = 0.0
        self._empty_scan_elapsed: float = 0.0
        self._sweep_dir: int = 1
        self._sweep_reversals: int = 0
        self._sweep_pitch_down_next: bool = True
        self._level_pan_px: float = 0.0
        self._level_step_px: float = 0.0
        self._level_step_target_px: float = self.level_pan_step_px
        self._level_settle_elapsed: float = 0.0
        self._level_stops_in_round: int = 0
        self._level_pos_snaps_in_round: int = 0

    def export_calibration(self) -> Dict[str, Any]:
        """Return learned turret mouse gain, wheel polarity, and aiming accuracy metrics."""
        mean_err = (
            round(float(sum(self._aim_errors_px) / len(self._aim_errors_px)), 2)
            if self._aim_errors_px
            else None
        )
        return {
            "mouse_x_gain": round(float(self.mouse_x_gain), 4),
            "mouse_sensitivity_px": round(float(self.mouse_sensitivity_px), 2),
            "wheel_down_sign": int(self.wheel_down_sign),
            "total_confirmations": int(self._total_confirmations),
            "rounds_completed": int(self._rounds_completed),
            "mean_aim_error_px": mean_err,
        }

    def save_calibration(self, path: Union[str, Path]) -> Path:
        """Persist turret aiming calibration to JSON."""
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(self.export_calibration(), indent=2), encoding="utf-8")
        return dest

    def load_calibration(self, path: Union[str, Path]) -> bool:
        """Load saved turret gain and wheel polarity if calibration file matches current sensitivity."""
        src = Path(path)
        if not src.exists():
            return False
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except Exception:
            return False
        if not isinstance(data, Mapping):
            return False
        saved_sens = data.get("mouse_sensitivity_px")
        sens_matches = (
            saved_sens is not None
            and abs(float(saved_sens) - self.mouse_sensitivity_px) <= 5.0
        )
        if sens_matches and "mouse_x_gain" in data:
            gain = _clamp(float(data["mouse_x_gain"]), 0.35, 2.20)
            self._initial_mouse_x_gain = gain
            self.mouse_x_gain = gain
        if "wheel_down_sign" in data:
            sign = 1 if int(data["wheel_down_sign"]) >= 0 else -1
            self._initial_wheel_down_sign = sign
            self.wheel_down_sign = sign
        return True

    @staticmethod
    def _target_norm_offsets(
        target: Mapping[str, Any], frame_w: int, frame_h: int
    ) -> Tuple[float, float]:
        cx, cy = float(target["center"][0]), float(target["center"][1])
        ex = (cx - frame_w * 0.5) / (frame_w * 0.5)
        ey = (cy - frame_h * 0.5) / (frame_h * 0.5)
        return ex, ey

    def _estimate_target_angles(
        self, target: Mapping[str, Any], frame_w: int, frame_h: int
    ) -> Tuple[float, float]:
        ex, ey = self._target_norm_offsets(target, frame_w, frame_h)
        est_yaw = self._yaw_accum + 1.5 * ex
        est_pitch = float(self._wheel_pos) + 3.0 * ey * float(self.wheel_down_sign)
        return est_yaw, est_pitch

    def _is_already_confirmed(
        self, target: Mapping[str, Any], frame_w: int, frame_h: int
    ) -> bool:
        est_yaw, est_pitch = self._estimate_target_angles(target, frame_w, frame_h)
        return any(
            abs(est_yaw - cyaw) <= self.revisit_yaw_tol
            and abs(est_pitch - cpitch) <= self.revisit_pitch_tol
            for cyaw, cpitch in self._confirmed_angles
        )

    def _pick_target(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_w: int,
        frame_h: int,
        ignore_confirmed: bool = False,
        allow_locked_retrack: bool = False,
    ) -> Optional[Dict[str, Any]]:
        def _is_near_locked(det: Mapping[str, Any]) -> bool:
            if not allow_locked_retrack or self._locked_center is None:
                return False
            cx, cy = float(det["center"][0]), float(det["center"][1])
            return math.hypot(cx - self._locked_center[0], cy - self._locked_center[1]) <= 220.0

        candidates = (
            [
                d
                for d in detections
                if _is_near_locked(d) or not self._is_already_confirmed(d, frame_w, frame_h)
            ]
            if ignore_confirmed
            else list(detections)
        )
        if not candidates:
            return None
        diag = max(1.0, math.hypot(frame_w, frame_h))

        def _score(det: Mapping[str, Any]) -> float:
            cx, cy = det["center"]
            conf = float(det.get("confidence", 0.5))
            dist_center = math.hypot(float(cx) - frame_w * 0.5, float(cy) - frame_h * 0.5) / diag
            bonus = 0.0
            if self._locked_center is not None:
                prev_dist = math.hypot(
                    float(cx) - self._locked_center[0],
                    float(cy) - self._locked_center[1],
                )
                if prev_dist <= 95.0:
                    bonus = 0.4
            return conf - 0.5 * dist_center + bonus

        return dict(max(candidates, key=_score))

    def _make_turret_cmd(
        self,
        right: float = 0.0,
        wheel: int = 0,
        key_press: Optional[str] = None,
        key_duration: float = 0.0,
        target: Optional[Dict[str, Any]] = None,
        save_snap: bool = False,
        state_override: Optional[str] = None,
        aim_error_px: Optional[float] = None,
        save_training_sample: bool = False,
        sample_stage: str = "",
    ) -> ReconStepCommand:
        state = state_override if state_override is not None else self._state
        return ReconStepCommand(
            action=np.array([0.0, _clamp(right), 0.0, 0.0], dtype=np.float32),
            state=state,
            wheel_notches=int(wheel),
            key_press=key_press,
            key_duration=float(key_duration),
            locked_target=target,
            save_target_snapshot=bool(save_snap),
            leg_index=self._leg_index,
            confirmed_count=len(self._confirmed_angles),
            target_goal=self.target_goal,
            done=(state == "turret_complete"),
            round_index=self._round_index,
            practice_rounds=self.practice_rounds,
            aim_error_px=aim_error_px,
            save_training_sample=bool(save_training_sample),
            sample_stage=sample_stage if save_training_sample else "",
        )

    def _sky_down_wheel(self, sky_black_frac: Optional[float] = None) -> int:
        if self._wheel_cooldown > 0.0:
            return 0
        wheel = self.wheel_down_sign
        self._wheel_pos += wheel
        self._wheel_cooldown = self.wheel_interval_s
        if sky_black_frac is not None and sky_black_frac >= 0.52:
            self._sky_cal_pending = True
            self._sky_cal_ref_frac = float(sky_black_frac)
            self._sky_stuck_pulses += 1
        return wheel

    def _check_sky_recovery(self, sky_black_frac: float, sky_high: bool) -> None:
        if not sky_high:
            self._sky_cal_pending = False
            self._sky_cal_ref_frac = None
            self._sky_stuck_pulses = 0
            return
        if (
            self._sky_cal_pending
            and self._sky_cal_ref_frac is not None
            and self._wheel_cooldown <= 0.0
        ):
            delta_sky = sky_black_frac - self._sky_cal_ref_frac
            if delta_sky > 0.025 or (sky_black_frac >= 0.85 and self._sky_stuck_pulses >= 2):
                self.wheel_down_sign *= -1
                self._sky_cal_pending = False
                self._sky_cal_ref_frac = None
                self._sky_stuck_pulses = 0
                self._wheel_sign_verified_count = 0
            elif delta_sky < -0.025:
                self._sky_cal_pending = False
                self._sky_cal_ref_frac = None
                self._sky_stuck_pulses = 0
                self._wheel_sign_verified_count += 1

    def _advance_zoom_pulse(self, key: str, step_dt: float) -> Optional[str]:
        if self._zoom_pulses_sent >= self.zoom_pulses:
            return None
        if self._zoom_pulses_sent == 0:
            self._zoom_pulses_sent += 1
            self._zoom_pulse_timer = 0.0
            return key
        self._zoom_pulse_timer += step_dt
        if self._zoom_pulse_timer >= self.zoom_pulse_interval_s - 1e-9:
            self._zoom_pulses_sent += 1
            self._zoom_pulse_timer = 0.0
            return key
        return None

    def _turret_aim_step(
        self,
        target: Optional[Dict[str, Any]],
        frame_w: int,
        frame_h: int,
        step_dt: float,
        sky_high: bool,
        sky_black_frac: float = 0.0,
    ) -> Optional[ReconStepCommand]:
        if sky_high or target is None:
            self._aim_lost_elapsed += step_dt
            self._prev_aim_ex = None
            self._prev_aim_right = 0.0
            wheel = self._sky_down_wheel(sky_black_frac) if sky_high else 0
            if self._aim_lost_elapsed >= 0.6:
                self._state = "turret_scan"
                self._state_elapsed = 0.0
                self._locked_center = None
                self._wheel_cal_pending = False
                self._wheel_cal_ref_ey = None
                self._wheel_cal_ref_ex = None
                self._pending_wide_sample = False
            return self._make_turret_cmd(wheel=wheel)

        self._aim_lost_elapsed = 0.0
        cx, cy = float(target["center"][0]), float(target["center"][1])
        self._locked_center = (cx, cy)
        ex, ey = self._target_norm_offsets(target, frame_w, frame_h)
        self._last_target_angles = self._estimate_target_angles(target, frame_w, frame_h)

        # Online mouse-X gain calibration: damp overshoot, boost sluggish under-response.
        if abs(self._prev_aim_right) >= 0.08 and self._prev_aim_ex is not None:
            if self._prev_aim_ex * ex < 0.0 and abs(ex) > 0.04:
                self.mouse_x_gain = _clamp(self.mouse_x_gain * 0.88, 0.35, 2.20)
            elif (
                self._prev_aim_ex * ex > 0.0
                and abs(ex) > 0.12
                and (abs(self._prev_aim_ex) - abs(ex)) < 0.015
            ):
                self.mouse_x_gain = _clamp(self.mouse_x_gain * 1.08, 0.35, 2.20)

        # Flip gimbal polarity only on the same target (ignore target switches) before polarity is verified.
        if self.auto_calibrate_wheel and self._wheel_cal_pending and self._wheel_cal_ref_ey is not None:
            switched_target = (
                self._wheel_cal_ref_ex is not None
                and abs(ex - self._wheel_cal_ref_ex) >= 0.12
            )
            delta_abs = abs(ey) - self._wheel_cal_ref_ey
            if switched_target:
                self._wheel_cal_pending = False
                self._wheel_cal_ref_ey = None
                self._wheel_cal_ref_ex = None
            elif delta_abs > 0.04:
                if self._wheel_sign_verified_count < 2:
                    self.wheel_down_sign *= -1
                self._wheel_cal_pending = False
                self._wheel_cal_ref_ey = None
                self._wheel_cal_ref_ex = None
            elif delta_abs < -0.04:
                self._wheel_sign_verified_count += 1
                self._wheel_cal_pending = False
                self._wheel_cal_ref_ey = None
                self._wheel_cal_ref_ex = None

        centered = abs(ex) < 0.055 and abs(ey) < 0.075
        if centered or self._state_elapsed >= self.turret_aim_timeout_s:
            err_px = round(float(math.hypot(cx - frame_w * 0.5, cy - frame_h * 0.5)), 2)
            self._last_aim_error_px = err_px
            self._aim_errors_px.append(err_px)
            self._state = "turret_zoom_in"
            self._state_elapsed = 0.0
            self._zoom_pulses_sent = 0
            self._zoom_pulse_timer = 0.0
            self._hold_elapsed = 0.0
            self._snapshot_taken = False
            self._wheel_cal_pending = False
            self._wheel_cal_ref_ey = None
            self._wheel_cal_ref_ex = None
            self._prev_aim_ex = None
            self._prev_aim_right = 0.0
            self._pending_wide_sample = True
            return None

        raw_right = self.mouse_x_gain * ex
        if abs(ex) >= 0.055 and abs(raw_right) < 0.08:
            raw_right = math.copysign(0.08, ex)
        right = _clamp(raw_right, -0.90, 0.90)
        self._prev_aim_ex = ex
        self._prev_aim_right = right
        self._yaw_accum += right * step_dt
        wheel = 0
        if abs(ey) > 0.075 and self._wheel_cooldown <= 0.0:
            wheel = self.wheel_down_sign if ey > 0.075 else -self.wheel_down_sign
            self._wheel_pos += wheel
            self._wheel_cooldown = self.wheel_interval_s
            self._wheel_cal_pending = True
            self._wheel_cal_ref_ey = abs(ey)
            self._wheel_cal_ref_ex = ex

        self._state_elapsed += step_dt
        return self._make_turret_cmd(right=right, wheel=wheel, target=target)

    def _turret_zoom_in_step(
        self,
        target: Optional[Dict[str, Any]],
        frame_w: int,
        frame_h: int,
        step_dt: float,
        sky_high: bool,
    ) -> ReconStepCommand:
        if sky_high:
            self._pending_wide_sample = False
            self._state = "turret_zoom_out"
            self._state_elapsed = 0.0
            self._zoom_pulses_sent = 0
            self._zoom_pulse_timer = 0.0
            self._hold_elapsed = 0.0
            return self._make_turret_cmd()

        save_sample = False
        sample_stage = ""
        if self._pending_wide_sample:
            save_sample = True
            sample_stage = "wide"
            self._pending_wide_sample = False

        key_press = self._advance_zoom_pulse(self.zoom_in_key, step_dt)
        right = 0.0
        if target is not None:
            cx, cy = float(target["center"][0]), float(target["center"][1])
            self._locked_center = (cx, cy)
            ex, _ = self._target_norm_offsets(target, frame_w, frame_h)
            self._last_target_angles = self._estimate_target_angles(target, frame_w, frame_h)
            if abs(ex) >= 0.05:
                right = _clamp(0.30 * ex, -0.25, 0.25)
                self._yaw_accum += right * step_dt

        save_snap = False
        if key_press is None and self._zoom_pulses_sent >= self.zoom_pulses:
            self._hold_elapsed += step_dt
            if not self._snapshot_taken and self._hold_elapsed >= min(0.10, 0.5 * self.zoom_hold_s):
                save_snap = True
                self._snapshot_taken = True
                save_sample = True
                sample_stage = "zoom"
            if self._hold_elapsed >= self.zoom_hold_s - 1e-9:
                if not self._snapshot_taken:
                    save_snap = True
                    self._snapshot_taken = True
                    save_sample = True
                    sample_stage = "zoom"
                self._confirmed_angles.append(self._last_target_angles)
                self._total_confirmations += 1
                self._state = "turret_zoom_out"
                self._state_elapsed = 0.0
                self._zoom_pulses_sent = 0
                self._zoom_pulse_timer = 0.0
                self._hold_elapsed = 0.0
                return self._make_turret_cmd(
                    right=right,
                    target=target,
                    save_snap=save_snap,
                    state_override="turret_zoom_in",
                    aim_error_px=self._last_aim_error_px,
                    save_training_sample=save_sample,
                    sample_stage=sample_stage,
                )

        self._state_elapsed += step_dt
        return self._make_turret_cmd(
            right=right,
            key_press=key_press,
            key_duration=0.06 if key_press else 0.0,
            target=target,
            save_snap=save_snap,
            aim_error_px=self._last_aim_error_px,
            save_training_sample=save_sample,
            sample_stage=sample_stage,
        )

    def _advance_practice_round_or_complete(self) -> None:
        self._rounds_completed += 1
        if self.practice_rounds == 0 or self._round_index < self.practice_rounds:
            self._round_index += 1
            self._confirmed_angles.clear()
            self._sweep_reversals = 0
            self._state = "turret_scan"
        else:
            self._state = "turret_complete"

    def _turret_zoom_out_step(self, step_dt: float) -> ReconStepCommand:
        key_press = self._advance_zoom_pulse(self.zoom_out_key, step_dt)
        if key_press is None and self._zoom_pulses_sent >= self.zoom_pulses:
            self._hold_elapsed += step_dt
            if self._hold_elapsed >= self.zoom_out_settle_s - 1e-9:
                self._locked_center = None
                self._state_elapsed = 0.0
                self._stationary_stall_elapsed = 0.0
                self._empty_scan_elapsed = 0.0
                if self.target_goal > 0 and len(self._confirmed_angles) >= self.target_goal:
                    self._advance_practice_round_or_complete()
                else:
                    self._state = "turret_scan"
                return self._make_turret_cmd(aim_error_px=self._last_aim_error_px)
        self._state_elapsed += step_dt
        return self._make_turret_cmd(
            key_press=key_press,
            key_duration=0.06 if key_press else 0.0,
            aim_error_px=self._last_aim_error_px,
        )

    def _step_turret(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_w: int,
        frame_h: int,
        step_dt: float,
        sky_black_frac: float,
    ) -> ReconStepCommand:
        if self._state == "turret_complete":
            return self._make_turret_cmd(aim_error_px=self._last_aim_error_px)

        sky_high = sky_black_frac >= 0.52
        self._check_sky_recovery(sky_black_frac=sky_black_frac, sky_high=sky_high)
        target = self._pick_target(
            detections,
            frame_w=frame_w,
            frame_h=frame_h,
            ignore_confirmed=True,
            allow_locked_retrack=self._state in ("turret_aim", "turret_zoom_in"),
        )

        if self._state == "turret_scan":
            if not sky_high and target is not None:
                self._stationary_stall_elapsed = 0.0
                self._empty_scan_elapsed = 0.0
                self._state = "turret_aim"
                self._state_elapsed = 0.0
                self._aim_lost_elapsed = 0.0
                self._wheel_cal_pending = False
                self._wheel_cal_ref_ey = None
                self._wheel_cal_ref_ex = None
                self._prev_aim_ex = None
                self._prev_aim_right = 0.0
                self._pending_wide_sample = False
                self._locked_center = (float(target["center"][0]), float(target["center"][1]))
            else:
                if detections:
                    self._empty_scan_elapsed = 0.0
                if self.stationary_roi and not sky_high and detections and self._confirmed_angles:
                    self._stationary_stall_elapsed += step_dt
                    if self._stationary_stall_elapsed >= 1.2:
                        self._stationary_stall_elapsed = 0.0
                        self._advance_practice_round_or_complete()
                        return self._make_turret_cmd(aim_error_px=self._last_aim_error_px)
                else:
                    self._stationary_stall_elapsed = 0.0

                wheel = self._sky_down_wheel(sky_black_frac) if sky_high else 0
                if self.stationary_roi:
                    self._scan_time += step_dt
                    if not detections:
                        self._empty_scan_elapsed += step_dt
                        if self._empty_scan_elapsed >= 0.8:
                            right = 0.22 * math.sin(1.4 * self._scan_time)
                            if not sky_high and self._empty_scan_elapsed < 1.6 and wheel == 0:
                                wheel = self._sky_down_wheel(sky_black_frac)
                        else:
                            right = 0.04 * math.sin(1.2 * self._scan_time)
                    else:
                        right = 0.04 * math.sin(1.2 * self._scan_time)
                elif self.sector_sweep:
                    if sky_high:
                        right = 0.0
                    else:
                        right = float(self._sweep_dir) * self.turret_scan_rate
                        hit_right = self._sweep_dir > 0 and self._yaw_accum >= self.sector_sweep_half_span
                        hit_left = self._sweep_dir < 0 and self._yaw_accum <= -self.sector_sweep_half_span
                        if hit_right or hit_left:
                            self._sweep_dir *= -1
                            self._sweep_reversals += 1
                            right = float(self._sweep_dir) * self.turret_scan_rate
                            if wheel == 0 and self._wheel_cooldown <= 0.0:
                                wheel = (
                                    self.wheel_down_sign
                                    if self._sweep_pitch_down_next
                                    else -self.wheel_down_sign
                                )
                                self._wheel_pos += wheel
                                self._wheel_cooldown = self.wheel_interval_s
                                self._sweep_pitch_down_next = not self._sweep_pitch_down_next
                            if self._sweep_reversals >= 2 and self._confirmed_angles:
                                self._advance_practice_round_or_complete()
                                return self._make_turret_cmd(
                                    wheel=wheel,
                                    aim_error_px=self._last_aim_error_px,
                                )
                else:
                    right = self.turret_scan_rate
                self._yaw_accum += right * step_dt
                return self._make_turret_cmd(right=right, wheel=wheel)

        if self._state == "turret_aim":
            cmd = self._turret_aim_step(
                target=target,
                frame_w=frame_w,
                frame_h=frame_h,
                step_dt=step_dt,
                sky_high=sky_high,
                sky_black_frac=sky_black_frac,
            )
            if cmd is not None:
                return cmd

        if self._state == "turret_zoom_in":
            return self._turret_zoom_in_step(
                target=target,
                frame_w=frame_w,
                frame_h=frame_h,
                step_dt=step_dt,
                sky_high=sky_high,
            )

        if self._state == "turret_zoom_out":
            return self._turret_zoom_out_step(step_dt=step_dt)

        return self._make_turret_cmd()

    def _make_level_cmd(
        self,
        right: float = 0.0,
        target: Optional[Dict[str, Any]] = None,
        save_snap: bool = False,
        state_override: Optional[str] = None,
        save_training_sample: bool = False,
        sample_stage: str = "",
        done: bool = False,
        sweep_deg: float = 0.0,
        heading_deg: float = 0.0,
        round_index_override: Optional[int] = None,
    ) -> ReconStepCommand:
        state = state_override if state_override is not None else self._state
        return ReconStepCommand(
            action=np.array([0.0, _clamp(right, 0.0, 1.0), 0.0, 0.0], dtype=np.float32),
            state=state,
            wheel_notches=0,
            key_press=None,
            key_duration=0.0,
            locked_target=target,
            save_target_snapshot=bool(save_snap),
            leg_index=self._leg_index,
            confirmed_count=int(round(sweep_deg)),
            target_goal=360,
            done=bool(done),
            round_index=(
                round_index_override if round_index_override is not None else self._round_index
            ),
            practice_rounds=self.practice_rounds,
            aim_error_px=None,
            save_training_sample=bool(save_training_sample),
            sample_stage=sample_stage if save_training_sample else "",
            sweep_deg=float(sweep_deg),
            heading_deg=float(heading_deg),
        )

    def _step_level_360(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_w: int,
        frame_h: int,
        step_dt: float,
    ) -> ReconStepCommand:
        sweep_deg = min(360.0, 360.0 * self._level_pan_px / self.level_circle_px)
        heading_deg = (self.level_start_deg + sweep_deg) % 360.0

        if self._state == "level_complete":
            return self._make_level_cmd(
                right=0.0,
                done=True,
                sweep_deg=360.0,
                heading_deg=self.level_start_deg,
            )

        target = self._pick_target(detections, frame_w=frame_w, frame_h=frame_h)

        if self._state == "level_settle":
            self._level_settle_elapsed += step_dt
            if self._level_settle_elapsed < self.level_settle_s - 1e-9:
                return self._make_level_cmd(
                    right=0.0,
                    target=target,
                    sweep_deg=sweep_deg,
                    heading_deg=heading_deg,
                )

            has_dets = len(detections) > 0
            stage = f"{self.level_tag}_pos" if has_dets else f"{self.level_tag}_neg"
            save_snap = has_dets and (
                self._level_pos_snaps_in_round == 0 or self._level_pos_snaps_in_round % 10 == 0
            )
            if has_dets:
                self._level_pos_snaps_in_round += 1
            self._level_stops_in_round += 1
            self._total_confirmations += 1

            if self._level_pan_px >= self.level_circle_px - 1e-6:
                self._rounds_completed += 1
                if self.practice_rounds == 0 or self._round_index < self.practice_rounds:
                    completed_round = self._round_index
                    self._round_index += 1
                    self._level_pan_px = 0.0
                    self._level_step_px = 0.0
                    self._level_settle_elapsed = 0.0
                    self._level_stops_in_round = 0
                    self._level_pos_snaps_in_round = 0
                    self._level_step_target_px = self.level_pan_step_px * (0.6 if has_dets else 1.0)
                    self._state = "level_pan"
                    return self._make_level_cmd(
                        right=0.0,
                        target=target,
                        save_snap=save_snap,
                        save_training_sample=True,
                        sample_stage=stage,
                        state_override="level_settle",
                        sweep_deg=360.0,
                        heading_deg=self.level_start_deg,
                        round_index_override=completed_round,
                    )
                self._state = "level_complete"
                return self._make_level_cmd(
                    right=0.0,
                    target=target,
                    save_snap=save_snap,
                    save_training_sample=True,
                    sample_stage=stage,
                    state_override="level_complete",
                    done=True,
                    sweep_deg=360.0,
                    heading_deg=self.level_start_deg,
                )

            self._level_step_px = 0.0
            self._level_settle_elapsed = 0.0
            self._level_step_target_px = self.level_pan_step_px * (0.6 if has_dets else 1.0)
            self._state = "level_pan"
            return self._make_level_cmd(
                right=0.0,
                target=target,
                save_snap=save_snap,
                save_training_sample=True,
                sample_stage=stage,
                state_override="level_settle",
                sweep_deg=sweep_deg,
                heading_deg=heading_deg,
            )

        right = self.level_pan_rate
        step_px = right * self.mouse_sensitivity_px
        self._level_step_px += step_px
        self._level_pan_px += step_px
        self._yaw_accum += right * step_dt
        sweep_deg = min(360.0, 360.0 * self._level_pan_px / self.level_circle_px)
        heading_deg = (self.level_start_deg + sweep_deg) % 360.0
        if (
            self._level_step_px >= self._level_step_target_px - 1e-6
            or self._level_pan_px >= self.level_circle_px - 1e-6
        ):
            self._state = "level_settle"
            self._level_settle_elapsed = 0.0
        return self._make_level_cmd(
            right=right,
            target=target,
            state_override="level_pan",
            sweep_deg=sweep_deg,
            heading_deg=heading_deg,
        )

    def step(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
        dt: float = 0.05,
        sky_black_frac: float = 0.0,
    ) -> ReconStepCommand:
        """Advance state machine by `dt` seconds and return synchronized drone+camera controls."""
        step_dt = max(1e-3, float(dt))
        frame_w, frame_h = max(1, int(frame_size[0])), max(1, int(frame_size[1]))

        self._wheel_cooldown = max(0.0, self._wheel_cooldown - step_dt)
        if self.pattern == "level_360":
            return self._step_level_360(
                detections=detections,
                frame_w=frame_w,
                frame_h=frame_h,
                step_dt=step_dt,
            )
        if self.pattern == "turret":
            return self._step_turret(
                detections=detections,
                frame_w=frame_w,
                frame_h=frame_h,
                step_dt=step_dt,
                sky_black_frac=float(sky_black_frac),
            )

        if self._state.startswith("patrol_"):
            self._cooldown_remaining = max(0.0, self._cooldown_remaining - step_dt)

        target = self._pick_target(detections, frame_w=frame_w, frame_h=frame_h)

        # Trigger automatic hover + zoom inspection once gimbal init finishes
        if (
            self._state != "patrol_init"
            and self._state.startswith("patrol_")
            and self._cooldown_remaining <= 0.0
            and target is not None
        ):
            self._state = "inspect_lock"
            self._state_elapsed = 0.0
            self._zoom_key_sent = False
            self._unzoom_key_sent = False
            self._snapshot_taken = False
            self._locked_center = (float(target["center"][0]), float(target["center"][1]))

        if self._state == "inspect_lock":
            if target is not None:
                cx, cy = float(target["center"][0]), float(target["center"][1])
                self._locked_center = (cx, cy)
                ex = (cx - frame_w * 0.5) / (frame_w * 0.5)
                ey = (cy - frame_h * 0.5) / (frame_h * 0.5)
            else:
                ex, ey = 0.0, 0.0

            centered = abs(ex) < 0.09 and abs(ey) < 0.14
            if target is not None and (centered or self._state_elapsed >= self.inspect_lock_timeout_s):
                self._state = "inspect_zoom"
                self._state_elapsed = 0.0
            else:
                right = _clamp(0.55 * ex, -0.45, 0.45)
                wheel = 0
                if target is not None and abs(ey) > 0.14 and self._wheel_cooldown <= 0.0:
                    wheel = 1 if ey < -0.14 else -1
                    self._wheel_cooldown = self.wheel_interval_s

                self._state_elapsed += step_dt
                act = np.array([0.0, right, 0.0, 0.0], dtype=np.float32)
                return ReconStepCommand(
                    action=act,
                    state="inspect_lock",
                    wheel_notches=wheel,
                    key_press=None,
                    key_duration=0.2,
                    locked_target=target,
                    save_target_snapshot=False,
                    leg_index=self._leg_index,
                )

        if self._state == "inspect_zoom":
            key_to_press: Optional[str] = None
            if not self._zoom_key_sent:
                key_to_press = self.zoom_in_key
                self._zoom_key_sent = True

            # Trigger target snapshot once after initial zoom settles
            save_snap = False
            if not self._snapshot_taken and self._state_elapsed >= 0.35 * self.inspect_zoom_hold_s:
                save_snap = True
                self._snapshot_taken = True

            right = 0.0
            if target is not None:
                cx = float(target["center"][0])
                self._locked_center = (cx, float(target["center"][1]))
                ex = (cx - frame_w * 0.5) / (frame_w * 0.5)
                if abs(ex) >= 0.05:
                    right = _clamp(0.30 * ex, -0.25, 0.25)

            self._state_elapsed += step_dt
            finished_zoom = self._state_elapsed >= self.inspect_zoom_hold_s
            if finished_zoom:
                if not self._snapshot_taken:
                    save_snap = True
                    self._snapshot_taken = True
                self._state = "inspect_unzoom"
                self._state_elapsed = 0.0

            return ReconStepCommand(
                action=np.array([0.0, right, 0.0, 0.0], dtype=np.float32),
                state="inspect_zoom",
                wheel_notches=0,
                key_press=key_to_press,
                key_duration=0.25,
                locked_target=target,
                save_target_snapshot=save_snap,
                leg_index=self._leg_index,
            )

        if self._state == "inspect_unzoom":
            key_to_press = None
            if not self._unzoom_key_sent:
                key_to_press = self.zoom_out_key
                self._unzoom_key_sent = True

            self._state_elapsed += step_dt
            if self._state_elapsed >= self.inspect_unzoom_s:
                self._state = self._resume_patrol_state()
                self._state_elapsed = 0.0
                self._cooldown_remaining = self.inspect_cooldown_s
                self._locked_center = None

            return ReconStepCommand(
                action=np.array([0.0, 0.0, 0.0, 0.0], dtype=np.float32),
                state="inspect_unzoom",
                wheel_notches=0,
                key_press=key_to_press,
                key_duration=0.25,
                locked_target=None,
                save_target_snapshot=False,
                leg_index=self._leg_index,
            )

        # Patrol modes (orbit around village OR lawnmower snake, always at constant altitude forward=0.0)
        turn_sign = 1.0 if (self._leg_index % 2 == 0) else -1.0
        cur_state = self._state
        wheel = 0
        yaw_cmd = 0.0

        if cur_state == "patrol_init":
            right = 0.0
            up = 0.0
            if self._init_notches_sent < self.init_tilt_notches and self._wheel_cooldown <= 0.0:
                wheel = -1
                self._init_notches_sent += 1
                self._wheel_cooldown = self.wheel_interval_s
            self._state_elapsed += step_dt
            if self._init_notches_sent >= self.init_tilt_notches:
                self._state = "patrol_approach" if self.approach_duration_s > 0.0 else "patrol_orbit"
                self._state_elapsed = 0.0
        elif cur_state == "patrol_approach":
            right = 0.0
            up = self.cruise_w
            self._state_elapsed += step_dt
            if self._state_elapsed >= self.approach_duration_s:
                self._state = "patrol_orbit"
                self._state_elapsed = 0.0
        elif cur_state == "patrol_orbit":
            right = self.orbit_turn_left
            yaw_cmd = self.orbit_strafe_d
            up = 0.20 * math.sin(0.45 * self._state_elapsed)
            self._state_elapsed += step_dt
        elif cur_state == "patrol_leg":
            right = self.scan_wiggle_amp * math.sin(1.6 * self._state_elapsed)
            up = self.cruise_w
            self._state_elapsed += step_dt
            if self._state_elapsed >= self.leg_duration_s:
                self._state = "patrol_turn_1"
                self._state_elapsed = 0.0
        elif cur_state == "patrol_turn_1":
            right = turn_sign * self.turn_mouse_rate
            up = 0.25 * self.cruise_w
            self._state_elapsed += step_dt
            if self._state_elapsed >= self.turn_duration_s:
                self._state = "patrol_shift"
                self._state_elapsed = 0.0
        elif cur_state == "patrol_shift":
            right = 0.0
            up = self.cruise_w
            self._state_elapsed += step_dt
            if self._state_elapsed >= self.shift_duration_s:
                self._state = "patrol_turn_2"
                self._state_elapsed = 0.0
        else:  # patrol_turn_2
            cur_state = "patrol_turn_2"
            right = turn_sign * self.turn_mouse_rate
            up = 0.25 * self.cruise_w
            self._state_elapsed += step_dt
            if self._state_elapsed >= self.turn_duration_s:
                self._leg_index += 1
                self._state = "patrol_leg"
                self._state_elapsed = 0.0

        return ReconStepCommand(
            action=np.array([0.0, _clamp(right), _clamp(up), _clamp(yaw_cmd)], dtype=np.float32),
            state=cur_state,
            wheel_notches=wheel,
            key_press=None,
            key_duration=0.0,
            locked_target=target,
            save_target_snapshot=False,
            leg_index=self._leg_index,
        )
