"""Visual PD homing controller for outdoor dive and indoor window/doorway precision strikes."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np


@dataclass(frozen=True)
class HomingProfile:
    """Closed-loop PD gain and speed envelope for Kamikaze approach."""

    name: str
    kp_yaw: float
    kd_yaw: float
    kp_pitch: float
    kd_pitch: float
    base_forward: float
    max_speed: float
    deadband: float
    coord_roll_gain: float = 0.22


OUTDOOR_PROFILE = HomingProfile(
    name="outdoor",
    kp_yaw=0.85,
    kd_yaw=0.18,
    kp_pitch=0.70,
    kd_pitch=0.14,
    base_forward=0.65,
    max_speed=0.90,
    deadband=0.04,
    coord_roll_gain=0.25,
)

INDOOR_PROFILE = HomingProfile(
    name="indoor",
    kp_yaw=0.65,
    kd_yaw=0.22,
    kp_pitch=0.50,
    kd_pitch=0.18,
    base_forward=0.35,
    max_speed=0.50,
    deadband=0.03,
    coord_roll_gain=0.15,
)


@dataclass(frozen=True)
class HomingOutput:
    """Steering command matching GameController/DroneNavigationEnv [forward, right, up, yaw]."""

    action: np.ndarray
    state: str
    target: Optional[Dict[str, Any]]
    error_xy: Tuple[float, float]
    profile: str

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


def _bbox_iou(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(0.0, (b[2] - b[0]) * (b[3] - b[1]))
    denom = area_a + area_b - inter
    return inter / denom if denom > 0.0 else 0.0


class KamikazeHomingController:
    """Selects and steers toward thermal/YOLO targets with outdoor vs indoor profiles."""

    def __init__(
        self,
        outdoor_profile: HomingProfile = OUTDOOR_PROFILE,
        indoor_profile: HomingProfile = INDOOR_PROFILE,
        max_lost_frames: int = 8,
        lock_stickiness_px: float = 90.0,
        max_lost_s: float = 0.85,
        boat_aim_rel_xy: Tuple[float, float] = (0.50, 0.28),
    ) -> None:
        self.outdoor_profile = outdoor_profile
        self.indoor_profile = indoor_profile
        self.max_lost_frames = int(max_lost_frames)
        self.lock_stickiness_px = float(lock_stickiness_px)
        self.max_lost_s = max(0.15, float(max_lost_s))
        self.boat_aim_rel_xy: Tuple[float, float] = (
            _clamp(float(boat_aim_rel_xy[0]), 0.10, 0.90),
            _clamp(float(boat_aim_rel_xy[1]), 0.10, 0.90),
        )

        self._prev_error: Tuple[float, float] = (0.0, 0.0)
        self._has_prev_error: bool = False
        self._prev_action: np.ndarray = np.zeros(4, dtype=np.float32)
        self._lost_frames: int = max_lost_frames + 1
        self._lost_s: float = self.max_lost_s + 1.0
        self._locked_center: Optional[Tuple[float, float]] = None
        self._locked_bbox: Optional[Tuple[float, float, float, float]] = None
        self._locked_class: Optional[str] = None
        self._locked_vel_px: Tuple[float, float] = (0.0, 0.0)
        self._acro_pitch_accum: float = 0.0
        self._acro_max_pitch_accum: float = 14.0
        self._acro_yaw_phase: float = 0.0
        self._acro_yaw_int: float = 0.0
        self._high_ey_s: float = 0.0
        self._glide_rem_s: float = 0.0
        self._last_error_vel: Tuple[float, float] = (0.0, 0.0)
        self._prev_raw_target_xy: Tuple[float, float] = (0.0, 0.0)
        self._smooth_foe_ref: Tuple[float, float] = (0.0, 0.0)
        self._sim_time_s: float = 0.0
        self._inflight_pitch: List[Tuple[float, float]] = []
        self._last_tti_s: Optional[float] = None

    @property
    def last_error_vel(self) -> Tuple[float, float]:
        """Return latest estimated normalized error velocity (dex, dey) in 1/s."""
        return self._last_error_vel

    @property
    def acro_pitch_accum(self) -> float:
        """Return current cumulative Acro pitch impulse."""
        return float(self._acro_pitch_accum)

    @property
    def acro_yaw_int(self) -> float:
        """Return current lateral drift integrator state."""
        return float(self._acro_yaw_int)

    @property
    def acro_pitch_budget_ratio(self) -> float:
        """Return normalized cumulative Acro pitch budget usage in [-1.0, 1.0]."""
        denom = max(1e-6, float(self._acro_max_pitch_accum))
        return _clamp(self._acro_pitch_accum / denom, -1.0, 1.0)

    def reset(self) -> None:
        """Reset lock tracking, derivative history, integrators, and coasting counters."""
        self._prev_error = (0.0, 0.0)
        self._has_prev_error = False
        self._prev_action = np.zeros(4, dtype=np.float32)
        self._lost_frames = self.max_lost_frames + 1
        self._lost_s = self.max_lost_s + 1.0
        self._locked_center = None
        self._locked_bbox = None
        self._locked_class = None
        self._locked_vel_px = (0.0, 0.0)
        self._acro_pitch_accum = 0.0
        self._acro_yaw_phase = 0.0
        self._acro_yaw_int = 0.0
        self._high_ey_s = 0.0
        self._glide_rem_s = 0.0
        self._last_error_vel = (0.0, 0.0)
        self._prev_raw_target_xy = (0.0, 0.0)
        self._smooth_foe_ref = (0.0, 0.0)
        self._sim_time_s = 0.0
        self._inflight_pitch = []
        self._last_tti_s = None

    def notify_target_switch(self, new_class: Optional[str] = None) -> None:
        """Reset derivative/integrator state for a bumpless target upgrade (e.g. boat -> soldier)."""
        self._locked_class = str(new_class).strip().lower() if new_class else None
        self._locked_center = None
        self._locked_bbox = None
        self._locked_vel_px = (0.0, 0.0)
        self._has_prev_error = False
        self._last_error_vel = (0.0, 0.0)
        self._acro_yaw_int = 0.0
        self._smooth_foe_ref = (0.0, 0.0)
        self._inflight_pitch = []

    def record_sent_mouse_pitch(
        self,
        emitted_dy_px: int,
        ey_per_px: float = -0.000692,
    ) -> None:
        """Register emitted mouse dy pixels in Smith predictor queue to absorb game actuator delay."""
        if emitted_dy_px == 0:
            return
        d_ey = max(-0.08, min(0.08, float(emitted_dy_px) * float(ey_per_px)))
        self._inflight_pitch.append((self._sim_time_s, d_ey))

    def select_target(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
        preferred_zone: Optional[str] = None,
        center_priority: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Pick the highest-priority target balancing zone match, center alignment, and gated lock continuity."""
        if not detections:
            return None

        frame_w, frame_h = max(1, int(frame_size[0])), max(1, int(frame_size[1]))
        diag = math.hypot(frame_w, frame_h)
        candidates = list(detections)

        if preferred_zone in ("outdoor", "indoor"):
            zone_matches = [d for d in candidates if str(d.get("zone", "outdoor")) == preferred_zone]
            if zone_matches:
                candidates = zone_matches

        if center_priority and self._locked_center is not None:
            # Single tracker-verified detection already passed NCC correlation gating: accept directly
            # so background-shift + tracker propagation never trigger false coasting dropouts.
            if (
                len(candidates) == 1
                and str(candidates[0].get("detector_source", "")).strip().lower() == "kamikaze_rgb_tracker"
            ):
                return dict(candidates[0])

            # Gated nearest-neighbor association with time-expanded radius during brief dropouts.
            locked_diag = 60.0
            if self._locked_bbox is not None:
                locked_diag = math.hypot(
                    max(1.0, self._locked_bbox[2] - self._locked_bbox[0]),
                    max(1.0, self._locked_bbox[3] - self._locked_bbox[1]),
                )
            base_gate = max(75.0, min(160.0, 1.35 * locked_diag))
            lost_boost = 1.0 + 0.45 * min(1.0, max(0.0, self._lost_s))
            gate_px = min(215.0, base_gate * lost_boost)
            gated: List[Tuple[float, Mapping[str, Any]]] = []
            for d in candidates:
                dcx, dcy = float(d["center"][0]), float(d["center"][1])
                pdist = math.hypot(dcx - self._locked_center[0], dcy - self._locked_center[1])
                iou = 0.0
                if self._locked_bbox is not None and d.get("bbox") is not None:
                    db = tuple(float(v) for v in d["bbox"])
                    iou = _bbox_iou((db[0], db[1], db[2], db[3]), self._locked_bbox)
                if pdist <= gate_px or iou >= 0.10:
                    cls_match = (
                        0.40
                        if (
                            self._locked_class
                            and str(d.get("class_name", "")).strip().lower() == self._locked_class
                        )
                        else 0.0
                    )
                    conf = float(d.get("confidence", 0.5))
                    score = cls_match + 1.5 * iou - 2.5 * (pdist / gate_px) + 0.15 * conf
                    gated.append((score, d))
            if not gated:
                return None
            best = max(gated, key=lambda item: item[0])[1]
            return dict(best)

        if center_priority and self._locked_center is None:
            half_w = max(1.0, frame_w * 0.5)
            half_h = max(1.0, frame_h * 0.5)
            cone = [
                d
                for d in candidates
                if math.hypot((float(d["center"][0]) - half_w) / half_w, (float(d["center"][1]) - half_h) / half_h)
                <= 0.55
            ]
            if cone:
                candidates = cone
            else:
                wide = [d for d in candidates if abs((float(d["center"][0]) - half_w) / half_w) <= 0.70]
                if wide:
                    candidates = wide

        def _score(det: Mapping[str, Any]) -> float:
            cx, cy = det["center"]
            conf = float(det.get("confidence", 0.5))
            center_dist = math.hypot(float(cx) - frame_w * 0.5, float(cy) - frame_h * 0.5) / diag
            if center_priority:
                return -2.2 * center_dist + 0.25 * conf
            lock_bonus = 0.0
            if self._locked_center is not None:
                prev_dist = math.hypot(
                    float(cx) - self._locked_center[0],
                    float(cy) - self._locked_center[1],
                )
                if prev_dist <= self.lock_stickiness_px:
                    lock_bonus = 0.35
            return conf - 0.6 * center_dist + lock_bonus

        best = max(candidates, key=_score)
        return dict(best)

    def compute_action(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
        preferred_zone: Optional[str] = None,
        dt: float = 0.05,
    ) -> HomingOutput:
        """Compute [forward, right, up, yaw] control action in [-1, 1] for current frame."""
        frame_w, frame_h = max(1, int(frame_size[0])), max(1, int(frame_size[1]))
        target = self.select_target(detections, frame_size=(frame_w, frame_h), preferred_zone=preferred_zone)

        if target is None:
            self._lost_frames += 1
            self._has_prev_error = False
            self._last_error_vel = (0.0, 0.0)
            zone_name = preferred_zone if preferred_zone == "indoor" else "outdoor"
            if self._lost_frames <= self.max_lost_frames:
                coasted = np.clip(self._prev_action * 0.75, -1.0, 1.0).astype(np.float32)
                self._prev_action = coasted
                return HomingOutput(
                    action=coasted,
                    state="coasting",
                    target=None,
                    error_xy=self._prev_error,
                    profile=zone_name,
                )

            self._locked_center = None
            search_act = np.array([0.0, 0.0, 0.05, 0.20], dtype=np.float32)
            self._prev_action = search_act
            return HomingOutput(
                action=search_act,
                state="searching",
                target=None,
                error_xy=(0.0, 0.0),
                profile=zone_name,
            )

        zone = "indoor" if str(target.get("zone", "outdoor")) == "indoor" else "outdoor"
        if preferred_zone == "indoor":
            zone = "indoor"
        profile = self.indoor_profile if zone == "indoor" else self.outdoor_profile

        cx, cy = (float(target["center"][0]), float(target["center"][1]))
        self._locked_center = (cx, cy)
        self._lost_frames = 0

        ex = (cx - frame_w * 0.5) / max(1.0, frame_w * 0.5)
        ey = (cy - frame_h * 0.5) / max(1.0, frame_h * 0.5)

        safe_dt = max(1e-3, float(dt))
        if self._has_prev_error:
            dex = _clamp((ex - self._prev_error[0]) / safe_dt, -4.0, 4.0)
            dey = _clamp((ey - self._prev_error[1]) / safe_dt, -4.0, 4.0)
        else:
            dex = 0.0
            dey = 0.0
            self._has_prev_error = True
        self._prev_error = (ex, ey)
        self._last_error_vel = (round(dex, 4), round(dey, 4))

        ex_eff = 0.0 if abs(ex) < profile.deadband else ex
        ey_eff = 0.0 if abs(ey) < profile.deadband else ey

        yaw = _clamp(profile.kp_yaw * ex_eff + profile.kd_yaw * dex)
        right = _clamp(profile.coord_roll_gain * ex_eff)
        # Positive ey (target lower on screen) -> descend (negative up) and dive forward
        up = _clamp(-(profile.kp_pitch * ey_eff + profile.kd_pitch * dey))

        x1, y1, x2, y2 = (float(v) for v in target["bbox"])
        area_ratio = max(0.0, (x2 - x1) * (y2 - y1)) / float(frame_w * frame_h)
        align_factor = max(0.25, 1.0 - 0.7 * abs(ex_eff))
        dive_boost = 0.25 * max(0.0, min(1.0, area_ratio / 0.02)) if zone == "outdoor" else 0.08 * max(0.0, min(1.0, area_ratio / 0.04))
        dive_pitch = 0.12 * max(0.0, ey_eff) if zone == "outdoor" else 0.05 * max(0.0, ey_eff)

        forward = _clamp(
            min(profile.max_speed, (profile.base_forward + dive_boost + dive_pitch) * align_factor),
            0.0,
            profile.max_speed,
        )

        act = np.array([forward, right, up, yaw], dtype=np.float32)
        self._prev_action = act
        return HomingOutput(
            action=act,
            state="locked",
            target=target,
            error_xy=(round(ex, 4), round(ey, 4)),
            profile=profile.name,
        )

    @staticmethod
    def _compute_roll_stabilizer(
        roll_deg: Optional[float],
        roll_rate_dps: float,
        target_roll_deg: float = 0.0,
    ) -> float:
        """Compute drift-free closed-loop roll arrestor with level deadband or tight bank tracking."""
        if roll_deg is None:
            return 0.0
        err_deg = float(target_roll_deg) - float(roll_deg)
        if abs(target_roll_deg) <= 0.5:
            if abs(err_deg) < 5.0 and abs(roll_rate_dps) < 8.0:
                return 0.0
            # Soft-threshold error so small optical-flow bias inside ±5 deg never emits constant dx drift
            eff_err = (err_deg - math.copysign(4.0, err_deg)) if abs(err_deg) > 4.0 else 0.0
            cmd = 0.028 * eff_err - 0.010 * float(roll_rate_dps)
            return _clamp(cmd, -0.32, 0.32)
        if abs(err_deg) < 1.2 and abs(roll_rate_dps) < 6.0:
            return 0.0
        cmd = 0.055 * err_deg - 0.012 * float(roll_rate_dps)
        return _clamp(cmd, -0.48, 0.48)

    def compute_acro_action(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
        preferred_zone: Optional[str] = None,
        dt: float = 0.05,
        roll_deg: Optional[float] = None,
        roll_rate_dps: float = 0.0,
        bg_shift_xy: Tuple[float, float] = (0.0, 0.0),
        foe_norm: Optional[Tuple[float, float]] = None,
        tti_s: Optional[float] = None,
        scene_scale: float = 1.0,
        lead_s: float = 0.0,
        smith_delay_s: float = 0.0,
        base_ref_y: float = 0.0,
    ) -> HomingOutput:
        """Compute FOE-guided Proportional-Navigation Acro action [pitch->-dy, roll->dx, throttle(W), yaw(D/A)]."""
        frame_w, frame_h = max(1, int(frame_size[0])), max(1, int(frame_size[1]))
        safe_dt = max(1e-3, float(dt))
        self._sim_time_s += safe_dt
        delay_w = max(0.0, float(smith_delay_s))
        if delay_w > 0.0:
            self._inflight_pitch = [
                (ts, d) for ts, d in self._inflight_pitch if (self._sim_time_s - ts) <= delay_w
            ]
        elif self._inflight_pitch:
            self._inflight_pitch = []

        # Shift gated reference center by background optical flow before associating new detections
        if self._locked_center is not None and (bg_shift_xy[0] != 0.0 or bg_shift_xy[1] != 0.0):
            shift_x = float(bg_shift_xy[0])
            shift_y = float(bg_shift_xy[1])
            self._locked_center = (
                max(0.0, min(float(frame_w), self._locked_center[0] + shift_x)),
                max(0.0, min(float(frame_h), self._locked_center[1] + shift_y)),
            )
            if self._locked_bbox is not None:
                bx1, by1, bx2, by2 = self._locked_bbox
                self._locked_bbox = (bx1 + shift_x, by1 + shift_y, bx2 + shift_x, by2 + shift_y)

        target = self.select_target(
            detections,
            frame_size=(frame_w, frame_h),
            preferred_zone=preferred_zone,
            center_priority=True,
        )

        if target is None:
            self._lost_frames += 1
            self._lost_s += safe_dt
            self._has_prev_error = False
            self._last_error_vel = (0.0, 0.0)
            self._prev_raw_target_xy = (0.0, 0.0)
            f_leak = math.exp(-safe_dt / 0.5)
            self._smooth_foe_ref = (self._smooth_foe_ref[0] * f_leak, self._smooth_foe_ref[1] * f_leak)
            self._high_ey_s = 0.0
            self._glide_rem_s = 0.0
            self._acro_yaw_int *= math.exp(-safe_dt / 0.6)
            zone_name = preferred_zone if preferred_zone == "indoor" else "outdoor"
            roll_lvl = self._compute_roll_stabilizer(roll_deg, roll_rate_dps, target_roll_deg=0.0)
            if self._lost_frames <= self.max_lost_frames and self._lost_s <= self.max_lost_s:
                if self._locked_center is not None:
                    vx, vy = self._locked_vel_px
                    step_t = min(0.15, safe_dt)
                    self._locked_center = (
                        max(0.0, min(float(frame_w), self._locked_center[0] + 0.35 * vx * step_t)),
                        max(0.0, min(float(frame_h), self._locked_center[1] + 0.35 * vy * step_t)),
                    )
                if self._last_tti_s is not None and self._last_tti_s <= 1.8 and self._lost_s <= 0.28:
                    coast_fwd = float(self._prev_action[0]) * 0.45
                    coast_up = 0.78
                else:
                    coast_fwd = 0.0
                    coast_up = 0.72
                coasted = np.array([coast_fwd, roll_lvl, coast_up, 0.0], dtype=np.float32)
                self._prev_action = coasted
                return HomingOutput(
                    action=coasted,
                    state="coasting",
                    target=None,
                    error_xy=self._prev_error,
                    profile=f"acro_{zone_name}",
                )

            self._locked_center = None
            self._locked_bbox = None
            self._locked_class = None
            self._locked_vel_px = (0.0, 0.0)
            self._acro_yaw_phase = 0.0
            self._acro_yaw_int = 0.0
            self._smooth_foe_ref = (0.0, 0.0)
            self._last_tti_s = None
            self._inflight_pitch = []
            cruise_act = np.array([0.0, roll_lvl, 0.72, 0.0], dtype=np.float32)
            self._prev_action = cruise_act
            return HomingOutput(
                action=cruise_act,
                state="searching",
                target=None,
                error_xy=(0.0, 0.0),
                profile=f"acro_{zone_name}",
            )

        zone = "indoor" if str(target.get("zone", "outdoor")) == "indoor" else "outdoor"
        if preferred_zone == "indoor":
            zone = "indoor"

        cx, cy = (float(target["center"][0]), float(target["center"][1]))
        bbox_raw = target.get("bbox")
        aim_x = cx
        aim_y = cy
        tgt_h_norm = 0.0
        if bbox_raw is not None:
            bx1, by1, bx2, by2 = (float(v) for v in bbox_raw)
            self._locked_bbox = (bx1, by1, bx2, by2)
            # Aim at configurable boat deck point (default bow-center, stern for Zone 2) or geometric center
            if zone == "outdoor":
                cls_l = str(target.get("class_name", "")).strip().lower()
                if cls_l == "boat":
                    if abs(self.boat_aim_rel_xy[0] - 0.50) > 1e-6:
                        aim_x = bx1 + self.boat_aim_rel_xy[0] * max(0.0, bx2 - bx1)
                    aim_y = by1 + self.boat_aim_rel_xy[1] * max(0.0, by2 - by1)
                elif cls_l == "soldier":
                    aim_y = by1 + 0.65 * max(0.0, by2 - by1)
                else:
                    aim_y = by1 + 0.50 * max(0.0, by2 - by1)
            tgt_w_norm = max(0.0, (bx2 - bx1) / float(frame_w))
            tgt_h_norm = max(0.0, (by2 - by1) / float(frame_h))
            yaw_deadband = _clamp(0.28 * tgt_w_norm, 0.014, 0.036)
            pitch_deadband = _clamp(0.28 * tgt_h_norm, 0.014, 0.030)
        else:
            self._locked_bbox = None
            yaw_deadband = 0.024
            pitch_deadband = 0.024

        new_cls = str(target.get("class_name", "")).strip().lower() or None
        cls_switched = bool(
            self._locked_class is not None and new_cls is not None and new_cls != self._locked_class
        )
        if cls_switched:
            self._has_prev_error = False
            self._last_error_vel = (0.0, 0.0)
            self._locked_vel_px = (0.0, 0.0)
            self._acro_yaw_int = 0.0
            self._smooth_foe_ref = (0.0, 0.0)
            self._inflight_pitch = []

        if (not cls_switched) and self._locked_center is not None and self._lost_frames == 0:
            vx = _clamp((cx - self._locked_center[0]) / safe_dt, -500.0, 500.0)
            vy = _clamp((cy - self._locked_center[1]) / safe_dt, -500.0, 500.0)
            self._locked_vel_px = (
                0.55 * self._locked_vel_px[0] + 0.45 * vx,
                0.55 * self._locked_vel_px[1] + 0.45 * vy,
            )
        else:
            self._locked_vel_px = (0.0, 0.0)

        self._locked_center = (cx, cy)
        self._locked_class = new_cls
        self._lost_frames = 0
        self._lost_s = 0.0

        # Aim error measured from FOE impact point (when valid) or range-adaptive FPV uptilt offset:
        # slight upward crosshair offset at horizon cruise converges cleanly onto hull center at close range.
        # Compute derivatives from raw target motion so FOE toggling never injects derivative spikes.
        approach_fade = _clamp(1.0 - max(0.0, tgt_h_norm - 0.09) / 0.11, 0.25, 1.0)
        close_fade = _clamp(1.0 - max(0.0, tgt_h_norm - 0.22) / 0.18, 0.0, 1.0)
        uptilt_y = (
            _clamp(float(base_ref_y) * approach_fade, -0.15, 0.10)
            if (zone == "outdoor" and base_ref_y != 0.0 and new_cls != "soldier")
            else 0.0
        )
        raw_ref_x = _clamp(0.50 * float(foe_norm[0]), -0.15, 0.15) if foe_norm is not None else 0.0
        raw_ref_y = (
            _clamp(0.70 * float(foe_norm[1]), -0.16, 0.16)
            if foe_norm is not None
            else uptilt_y
        ) * close_fade
        if self._has_prev_error:
            ref_alpha = min(1.0, safe_dt / 0.25) * 0.35
            ref_x = (1.0 - ref_alpha) * self._smooth_foe_ref[0] + ref_alpha * raw_ref_x
            ref_y = (1.0 - ref_alpha) * self._smooth_foe_ref[1] + ref_alpha * raw_ref_y
        else:
            ref_x = raw_ref_x
            ref_y = raw_ref_y
        self._smooth_foe_ref = (ref_x, ref_y)

        tx_n = (aim_x - frame_w * 0.5) / max(1.0, frame_w * 0.5)
        ty_n = (aim_y - frame_h * 0.5) / max(1.0, frame_h * 0.5)
        ex = tx_n - ref_x
        ey = ty_n - ref_y

        if self._has_prev_error:
            raw_dex = _clamp((tx_n - self._prev_raw_target_xy[0]) / safe_dt, -3.0, 3.0)
            raw_dey = _clamp((ty_n - self._prev_raw_target_xy[1]) / safe_dt, -3.0, 3.0)
            dex = 0.50 * raw_dex + 0.50 * self._last_error_vel[0]
            dey = 0.50 * raw_dey + 0.50 * self._last_error_vel[1]
        else:
            dex = 0.0
            dey = 0.0
            self._has_prev_error = True
        self._prev_raw_target_xy = (tx_n, ty_n)
        self._prev_error = (ex, ey)
        self._last_error_vel = (round(dex, 4), round(dey, 4))

        # Apply Lead forecast + Smith predictor queue of in-flight mouse pitch ticks
        inflight_ey = sum(d for _, d in self._inflight_pitch) if smith_delay_s > 0.0 else 0.0
        lead_t = _clamp(lead_s, 0.0, 0.16)
        ex_pred = ex + lead_t * _clamp(dex, -1.5, 1.5)
        ey_pred = ey + inflight_ey + lead_t * _clamp(dey, -1.5, 1.5)

        # Horizontal PN + bounded drift integrator; when roll_deg is active, fine track with coordinated roll
        if abs(ex_pred) < yaw_deadband:
            self._acro_yaw_int *= 0.55
        else:
            if self._acro_yaw_int != 0.0 and (ex_pred * self._acro_yaw_int) < 0.0:
                self._acro_yaw_int = 0.0
            self._acro_yaw_int = _clamp(self._acro_yaw_int + ex_pred * min(0.20, safe_dt), -0.25, 0.25)

        is_outdoor_soldier = bool(zone == "outdoor" and new_cls == "soldier")
        fine_bank_only = bool(roll_deg is not None and zone == "outdoor" and abs(ex_pred) < 0.045)
        if fine_bank_only or (abs(ex_pred) < yaw_deadband and abs(dex) < 0.30):
            yaw = 0.0
            self._acro_yaw_phase = 0.0
        else:
            u_yaw = (
                (1.15 * ex_pred + 0.18 * dex + 0.20 * self._acro_yaw_int)
                if is_outdoor_soldier
                else (1.45 * ex_pred + 0.28 * dex + 0.30 * self._acro_yaw_int)
            )
            yaw_cap = 0.55 if is_outdoor_soldier else 0.85
            if abs(ex_pred) >= yaw_deadband and (ex_pred * u_yaw) <= 0.0:
                yaw = 0.0
            elif abs(u_yaw) < 0.08:
                yaw = 0.0
            else:
                mag = _clamp(max(0.18, abs(u_yaw)), 0.18, yaw_cap)
                yaw = mag if u_yaw > 0.0 else -mag

        # Coordinated bank-to-turn roll for smooth lateral alignment + drift-free level arrestor
        if roll_deg is not None:
            roll_db = 0.5 * yaw_deadband
            if zone == "outdoor" and abs(ex_pred) > roll_db:
                target_roll = (
                    _clamp(55.0 * ex_pred + 6.0 * dex, -5.0, 5.0)
                    if is_outdoor_soldier
                    else _clamp(110.0 * ex_pred + 12.0 * dex, -14.0, 14.0)
                )
            else:
                target_roll = 0.0
            right = self._compute_roll_stabilizer(roll_deg, roll_rate_dps, target_roll_deg=target_roll)
            bank_attenuation = max(0.35, math.cos(math.radians(min(60.0, abs(roll_deg)))))
        else:
            right = 0.0
            bank_attenuation = 1.0

        # Vertical Proportional Navigation: Smith-predicted pitch with jitter damping on aligned close-ups
        if tti_s is not None and float(tti_s) > 0.0:
            self._last_tti_s = float(tti_s)
        term_gain = (
            _clamp(0.70 + 0.30 * (float(tti_s) / 1.5), 0.70, 1.0)
            if (tti_s is not None and 0.0 < float(tti_s) < 1.5 and abs(ey_pred) < 0.14)
            else 1.0
        )
        if abs(ey_pred) < pitch_deadband and abs(dey) < 0.20:
            forward = 0.0
        else:
            kp_pitch = 3.40 if (is_outdoor_soldier and ey_pred > 0.0) else 3.00
            raw_fwd = _clamp(-(kp_pitch * ey_pred + 0.55 * dey) * bank_attenuation * term_gain, -1.0, 1.0)
            if abs(ey_pred) >= pitch_deadband and (ey_pred * raw_fwd) > 0.0:
                raw_fwd = 0.0
            if is_outdoor_soldier and ey >= -0.015 and raw_fwd > 0.0:
                raw_fwd = 0.0
            dt_scale = max(0.10, min(1.0, safe_dt / 0.25))
            max_pitch_accum = self._acro_max_pitch_accum
            delta_p = raw_fwd * dt_scale
            next_accum = _clamp(self._acro_pitch_accum + delta_p, -max_pitch_accum, max_pitch_accum)
            effective_delta = next_accum - self._acro_pitch_accum
            self._acro_pitch_accum = next_accum
            forward = _clamp(effective_delta / dt_scale, -1.0, 1.0) if abs(effective_delta) > 1e-6 else 0.0

        # Smart terminal throttle glide: if flying persistently OVER an outdoor target (ey > 0.20 for >= 0.25s
        # without closing vertically), emit a brief ~0.14s throttle cut so gravity drops flight path onto target.
        up = 0.65 if zone == "indoor" else 0.80
        if self._glide_rem_s > 0.0:
            self._glide_rem_s = max(0.0, self._glide_rem_s - safe_dt)
            if ey > 0.08:
                up = 0.0
            else:
                self._glide_rem_s = 0.0
        elif zone == "outdoor" and ey > 0.20 and dey >= -0.05:
            self._high_ey_s += safe_dt
            if self._high_ey_s >= 0.25:
                self._high_ey_s = 0.0
                self._glide_rem_s = 0.14
                up = 0.0
        else:
            self._high_ey_s = max(0.0, self._high_ey_s - 0.5 * safe_dt)

        act = np.array([forward, right, up, yaw], dtype=np.float32)
        self._prev_action = act
        return HomingOutput(
            action=act,
            state="locked",
            target=target,
            error_xy=(round(ex, 4), round(ey, 4)),
            profile=f"acro_{zone}",
        )

    @staticmethod
    def compute_w_pwm_duty(
        ey: float,
        dey: float = 0.0,
        base_duty: float = 0.85,
        min_duty: float = 0.60,
        max_duty: float = 1.00,
        kp: float = 0.70,
        kd: float = 0.12,
        deadband: float = 0.025,
        steep_dive_min_duty: Optional[float] = None,
        steep_dive_ey: float = 0.20,
    ) -> float:
        """Compute proportional W-key PWM duty around empirically validated base_duty.

        Sign empirically validated in game: ey > 0 (target below crosshair / flying too high)
        lowers W duty toward min_duty to sink path onto target; ey < 0 raises W toward max_duty.
        When steep_dive_min_duty is provided and ey > steep_dive_ey (close-ground overshoot), extra cut drops
        duty below the cruise floor so gravity pulls the flight path down onto the target.
        """
        if abs(float(ey)) < float(deadband) and abs(float(dey)) < 0.12:
            return _clamp(base_duty, min_duty, max_duty)
        d_clamped = _clamp(float(dey), -1.5, 1.5)
        raw = float(base_duty) - float(kp) * float(ey) - float(kd) * d_clamped
        if steep_dive_min_duty is not None and float(ey) > float(steep_dive_ey):
            extra_cut = 1.25 * (float(ey) - float(steep_dive_ey)) + 0.18 * max(0.0, d_clamped)
            raw -= extra_cut
            eff_min = max(0.0, min(float(min_duty), float(steep_dive_min_duty)))
        else:
            eff_min = float(min_duty)
        return _clamp(raw, eff_min, max_duty)
