"""Recon -> Kamikaze 4-district coarse-to-fine transit and YOLO auto-lock strike controller."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple, Union

import numpy as np

from ..detection.kamikaze_dataset import PORT_DISTRICT_CLASSES
from ..navigation.tactical_map import azimuth_deg

SECTOR_BEARING_DEG: Dict[str, float] = {
    "left": -18.0,
    "center": 0.0,
    "right": 18.0,
}

DISTRICT_DEFAULT_BEARING_DEG: Dict[str, float] = {
    "district_1_west_pier": -16.0,
    "district_2_harbor": -4.0,
    "district_3_fuel": 4.0,
    "district_4_village": 18.0,
}

_AUTOLOCK_BONUS: Dict[str, float] = {
    "soldier": 0.28,
    "vehicle": 0.15,
    "window_opening": 0.12,
    "boat": 0.0,
}


@dataclass(frozen=True)
class MissionDirective:
    """Next pending target directive extracted from Recon tactical output."""

    target_id: Optional[int]
    zone: str
    bearing_offset_deg: float
    class_name: str
    source: str = "mission_plan"
    district_name: Optional[str] = None
    rel_xy: Tuple[float, float] = (0.5, 0.5)
    anchor_class: Optional[str] = None


@dataclass(frozen=True)
class TransitStepOutput:
    """Level-flight transit control output while approaching the port before YOLO lock-on."""

    forward: float
    right: float
    up: float
    yaw: float
    phase: str
    elapsed_s: float


def compute_target_district_address(
    target_center_xy: Tuple[float, float],
    district_dets: Sequence[Mapping[str, Any]],
    object_dets: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Map a confirmed Recon target onto a coarse district box, relative (u, v), and nearby anchor object."""
    if not district_dets:
        return None
    tx, ty = float(target_center_xy[0]), float(target_center_xy[1])

    containing: list[Tuple[float, Mapping[str, Any]]] = []
    nearest: list[Tuple[float, Mapping[str, Any]]] = []
    for det in district_dets:
        bbox = det.get("bbox")
        if bbox is None or len(bbox) < 4:
            continue
        x1, y1, x2, y2 = (float(v) for v in bbox[:4])
        dcx, dcy = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
        dist = math.hypot(tx - dcx, ty - dcy)
        if x1 <= tx <= x2 and y1 <= ty <= y2:
            containing.append((dist, det))
        else:
            nearest.append((dist, det))

    chosen = min(containing, key=lambda it: it[0])[1] if containing else (min(nearest, key=lambda it: it[0])[1] if nearest else None)
    if chosen is None:
        return None

    bx1, by1, bx2, by2 = (float(v) for v in chosen["bbox"][:4])
    bw = max(1.0, bx2 - bx1)
    bh = max(1.0, by2 - by1)
    lo, hi = (0.05, 0.95) if containing else (0.20, 0.80)
    u = max(lo, min(hi, (tx - bx1) / bw))
    v = max(lo, min(hi, (ty - by1) / bh))
    cls_name = str(chosen.get("class_name", "")).strip() or PORT_DISTRICT_CLASSES[0]

    anchor_class: Optional[str] = None
    if object_dets:
        best_obj_dist = 120.0
        for od in object_dets:
            ocls = str(od.get("class_name", "")).strip().lower()
            if ocls not in ("vehicle", "window_opening", "boat", "building"):
                continue
            oc = od.get("center")
            if oc is None or len(oc) < 2:
                continue
            odist = math.hypot(float(oc[0]) - tx, float(oc[1]) - ty)
            if odist <= best_obj_dist:
                best_obj_dist = odist
                anchor_class = ocls

    return {
        "district_name": cls_name,
        "district_rel_xy": (round(u, 3), round(v, 3)),
        "anchor_class": anchor_class,
    }


def load_next_mission_directive(
    plan_path: Union[str, Path],
    spawn_point: Tuple[float, float] = (152.0, 593.0),
    spawn_heading_deg: float = 45.0,
) -> Optional[MissionDirective]:
    """Load the highest-priority pending target from recon_targets.json and compute spawn bearing offset."""
    path = Path(plan_path)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None

    queue = list(payload.get("strike_queue") or ())
    if not queue:
        queue = [
            t
            for t in (payload.get("all_targets") or ())
            if bool(t.get("confirmed", False)) and str(t.get("status", "pending")) == "pending"
        ]
        queue.sort(key=lambda t: 0 if str(t.get("zone", "outdoor")) == "outdoor" else 1)
    if not queue:
        return None

    tgt = queue[0]
    try:
        wx = float(tgt["world_x"])
        wy = float(tgt["world_y"])
    except (KeyError, TypeError, ValueError):
        return None

    target_az = azimuth_deg(spawn_point, (wx, wy))
    delta = ((target_az - float(spawn_heading_deg) + 180.0) % 360.0) - 180.0
    clamped_delta = max(-45.0, min(45.0, delta))
    zone = "indoor" if str(tgt.get("zone", "outdoor")).strip().lower() == "indoor" else "outdoor"
    tid_raw = tgt.get("target_id")
    tid = int(tid_raw) if tid_raw is not None else None
    cls_name = str(tgt.get("class_name", "soldier")).strip().lower() or "soldier"

    d_name_raw = tgt.get("district_name")
    d_name = str(d_name_raw).strip() if d_name_raw else None
    rel_raw = tgt.get("district_rel_xy")
    if isinstance(rel_raw, (list, tuple)) and len(rel_raw) >= 2:
        rel_xy = (
            max(0.05, min(0.95, float(rel_raw[0]))),
            max(0.05, min(0.95, float(rel_raw[1]))),
        )
    else:
        rel_xy = (0.5, 0.5)
    anc_raw = tgt.get("anchor_class")
    anchor_class = str(anc_raw).strip().lower() if anc_raw else None

    return MissionDirective(
        target_id=tid,
        zone=zone,
        bearing_offset_deg=round(clamped_delta, 2),
        class_name=cls_name,
        source="mission_plan",
        district_name=d_name,
        rel_xy=rel_xy,
        anchor_class=anchor_class,
    )


def estimate_horizon_y_norm(frame_rgb: np.ndarray) -> Optional[float]:
    """Estimate normalized vertical sky-to-ground horizon position [0.12..0.88] in <0.5 ms."""
    arr = np.asarray(frame_rgb)
    if arr.ndim < 3:
        return None
    h, w = int(arr.shape[0]), int(arr.shape[1])
    if h < 32 or w < 48 or int(arr.shape[2]) < 3:
        return None

    y1 = int(h * 0.12)
    y2 = int(h * 0.88)
    x1 = int(w * 0.18)
    x2 = int(w * 0.82)
    roi = arr[y1:y2:2, x1:x2:2, :3].astype(np.float32)
    if roi.size == 0 or roi.shape[0] < 6:
        return None

    r, g, b = roi[..., 0], roi[..., 1], roi[..., 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    sky = (
        (luma >= 108.0)
        & (r >= 90.0)
        & (g >= 105.0)
        & (b >= 135.0)
        & ((b - r) >= 12.0)
        & ((b - g) >= 5.0)
        & ((b - r) <= 95.0)
    )
    row_sky = sky.mean(axis=1)
    if len(row_sky) < 6:
        return None
    if float(row_sky[: min(5, len(row_sky))].mean()) < 0.35:
        return 0.12

    top_rows = min(6, len(row_sky))
    top_sky_mask = sky[:top_rows]
    if int(np.count_nonzero(top_sky_mask)) >= 8:
        top_r = float(r[:top_rows][top_sky_mask].mean())
        top_luma = float(luma[:top_rows][top_sky_mask].mean())
        # Reject darker cyan/teal sea reflections (e.g. R=103, luma=135) under brighter upper sky (R=160, luma=179).
        sky = sky & (r >= (top_r - 22.0)) & (luma >= (top_luma - 22.0))
        row_sky = sky.mean(axis=1)

    idx = 0
    for i, val in enumerate(row_sky):
        if float(val) >= 0.50:
            idx = i
        elif i >= 3 and float(row_sky[i : i + 4].mean()) < 0.45:
            break
    return round(max(0.12, min(0.88, (y1 + idx * 2) / float(h))), 3)


def estimate_horizon_roll_deg(frame_rgb: np.ndarray) -> Optional[float]:
    """Estimate absolute bank angle in degrees from sky/ground horizon line, ignoring propeller blades.

    Convention matches VisualRollEstimator:
        - negative ``roll_deg``: horizon high on left, low on right (drone rolled LEFT)
        - positive ``roll_deg``: horizon high on right, low on left (drone rolled RIGHT)
    """
    arr = np.asarray(frame_rgb)
    if arr.ndim < 3:
        return None
    h, w = int(arr.shape[0]), int(arr.shape[1])
    if h < 48 or w < 96 or int(arr.shape[2]) < 3:
        return None

    y1 = int(h * 0.08)
    y2 = int(h * 0.88)
    top_roi = arr[int(h * 0.08) : int(h * 0.24) : 2, int(w * 0.22) : int(w * 0.78) : 2, :3].astype(np.float32)
    if top_roi.size == 0:
        return None
    tr, tg, tb = top_roi[..., 0], top_roi[..., 1], top_roi[..., 2]
    tluma = 0.299 * tr + 0.587 * tg + 0.114 * tb
    tsky = (
        (tluma >= 108.0)
        & (tr >= 90.0)
        & (tg >= 105.0)
        & (tb >= 135.0)
        & ((tb - tr) >= 12.0)
        & ((tb - tg) >= 5.0)
        & ((tb - tr) <= 95.0)
    )
    if int(np.count_nonzero(tsky)) < 16:
        return None
    top_r = float(tr[tsky].mean())
    top_luma = float(tluma[tsky].mean())

    x_edges = np.linspace(int(w * 0.20), int(w * 0.80), 8).astype(int)
    xs: list[float] = []
    ys: list[float] = []
    for k in range(7):
        xa, xb = int(x_edges[k]), int(x_edges[k + 1])
        if xb <= xa + 2:
            continue
        roi = arr[y1:y2:2, xa:xb:2, :3].astype(np.float32)
        if roi.size == 0 or roi.shape[0] < 8:
            continue
        r, g, b = roi[..., 0], roi[..., 1], roi[..., 2]
        luma = 0.299 * r + 0.587 * g + 0.114 * b
        is_prop = (luma < 95.0) & (np.abs(b - r) < 28.0)
        sky = (
            (luma >= 108.0)
            & (r >= 90.0)
            & (g >= 105.0)
            & (b >= 135.0)
            & ((b - r) >= 12.0)
            & ((b - g) >= 5.0)
            & ((b - r) <= 95.0)
            & (r >= (top_r - 24.0))
            & (luma >= (top_luma - 24.0))
        )
        row_sky = sky.mean(axis=1)
        if len(row_sky) < 8 or float(row_sky[:4].mean()) < 0.35:
            continue
        row_ground = ((~sky) & (~is_prop)).mean(axis=1)
        idx: Optional[int] = None
        for i in range(4, len(row_ground) - 4):
            if float(row_ground[i : i + 5].mean()) >= 0.65 and float(row_sky[max(0, i - 6) : i].mean()) >= 0.35:
                idx = i
                break
        if idx is None:
            continue
        hy_px = y1 + idx * 2
        if int(h * 0.14) <= hy_px <= int(h * 0.82):
            xs.append(0.5 * (xa + xb))
            ys.append(float(hy_px))

    if len(xs) < 4:
        return None
    xs_a = np.asarray(xs, dtype=np.float64)
    ys_a = np.asarray(ys, dtype=np.float64)
    slopes: list[float] = []
    min_dx = float(w) * 0.12
    for i in range(len(xs_a)):
        for j in range(i + 1, len(xs_a)):
            if abs(xs_a[j] - xs_a[i]) >= min_dx:
                slopes.append(float((ys_a[j] - ys_a[i]) / (xs_a[j] - xs_a[i])))
    if len(slopes) < 3:
        return None
    med_slope = float(np.median(slopes))
    c_med = float(np.median(ys_a - med_slope * xs_a))
    resid = float(np.median(np.abs(ys_a - (med_slope * xs_a + c_med))))
    if resid > max(8.0, 0.03 * float(h)):
        return None
    return round(max(-55.0, min(55.0, -math.degrees(math.atan(med_slope)))), 2)


class AutonomousMissionController:
    """Drives 2-stage District (>=50% switch) -> Detail YOLO navigation and terminal strike."""

    def __init__(
        self,
        bearing_offset_deg: float = 0.0,
        preferred_zone: Optional[str] = None,
        auto_lock_conf: float = 0.35,
        instant_lock_conf: float = 0.42,
        min_confirm_hits: int = 2,
        cruise_throttle: float = 0.80,
        yaw_rate_dps: float = 28.0,
        target_horizon_y: float = 0.60,
        target_district: Optional[str] = None,
        district_rel_xy: Tuple[float, float] = (0.5, 0.5),
        district_switch_frac: float = 0.50,
        max_transit_pitch_down: float = 5.5,
        max_transit_pitch_up: float = 2.5,
        climb_duration_s: float = 0.0,
        target_class: Optional[str] = None,
        min_district_switch_s: float = 0.0,
        detail_handoff_s: float = 0.0,
        hover_loiter_s: float = 0.0,
    ) -> None:
        self.bearing_offset_deg = max(-45.0, min(45.0, float(bearing_offset_deg)))
        self.preferred_zone = preferred_zone if preferred_zone in ("outdoor", "indoor") else None
        self.target_class = str(target_class).strip().lower() if target_class else None
        self.auto_lock_conf = max(0.15, min(0.95, float(auto_lock_conf)))
        self.instant_lock_conf = max(self.auto_lock_conf, min(0.98, float(instant_lock_conf)))
        self.min_confirm_hits = max(1, int(min_confirm_hits))
        self.cruise_throttle = max(0.45, min(0.95, float(cruise_throttle)))
        self.yaw_rate_dps = max(10.0, float(yaw_rate_dps))
        self.target_horizon_y = max(0.30, min(0.70, float(target_horizon_y)))
        self.target_district = str(target_district).strip() if target_district else None
        self.district_rel_xy = (
            max(0.10, min(0.90, float(district_rel_xy[0]))),
            max(0.10, min(0.90, float(district_rel_xy[1]))),
        )
        self.district_switch_frac = max(0.20, min(0.90, float(district_switch_frac)))
        self.max_transit_pitch_down = max(0.05, float(max_transit_pitch_down))
        self.max_transit_pitch_up = max(0.05, float(max_transit_pitch_up))
        self.climb_duration_s = max(0.0, float(climb_duration_s))
        self.min_district_switch_s = max(0.0, float(min_district_switch_s))
        self.detail_handoff_s = max(0.0, float(detail_handoff_s))
        self.hover_loiter_s = max(0.0, float(hover_loiter_s))

        self.turn_duration_s: float = min(2.2, abs(self.bearing_offset_deg) / self.yaw_rate_dps)
        if self.bearing_offset_deg > 2.5:
            self.turn_sign: float = 1.0
        elif self.bearing_offset_deg < -2.5:
            self.turn_sign = -1.0
        else:
            self.turn_sign = 0.0
        if self.target_district is not None and self.climb_duration_s > 0.0:
            self.turn_sign = 0.0
            self.turn_duration_s = 0.0

        self.elapsed_s: float = 0.0
        self.phase: str = (
            "climb" if self.climb_duration_s > 0.0 else ("turn" if self.turn_sign != 0.0 else "cruise")
        )
        self._hit_streak: int = 0
        self._last_cand_center: Optional[Tuple[float, float]] = None
        self._strike_locked: bool = False
        self._district_reached: bool = self.target_district is None
        self._district_switch_streak: int = 0
        self._transit_pitch_accum: float = 0.0
        self._last_district_det: Optional[Dict[str, Any]] = None
        self._last_district_elapsed: float = -1e9
        self._had_direct_district_lock: int = 0
        self._last_direct_district_elapsed: float = -1e9
        self._last_detail_guide: Optional[Dict[str, Any]] = None
        self._last_detail_guide_elapsed: float = -1e9
        self._detail_entered_elapsed: Optional[float] = None
        self._flare_pitch_done: float = 0.0

    @property
    def strike_locked(self) -> bool:
        return bool(self._strike_locked)

    @property
    def district_reached(self) -> bool:
        return bool(self._district_reached)

    @property
    def is_climbing(self) -> bool:
        return bool(
            self.climb_duration_s > 0.0
            and self.elapsed_s < self.climb_duration_s
            and not self._district_reached
            and not self._strike_locked
        )

    @property
    def is_hover_loitering(self) -> bool:
        return bool(
            self.hover_loiter_s > 0.0
            and self._district_reached
            and not self._strike_locked
            and self._detail_entered_elapsed is not None
            and (self.elapsed_s - self._detail_entered_elapsed) < self.hover_loiter_s
        )

    @property
    def stage(self) -> str:
        if self._strike_locked:
            return "strike"
        return "detail" if self._district_reached else "district"

    def reset(self) -> None:
        """Reset transit timers, pitch budget, district gate, and YOLO confirmation streak."""
        self.elapsed_s = 0.0
        self.phase = (
            "climb" if self.climb_duration_s > 0.0 else ("turn" if self.turn_sign != 0.0 else "cruise")
        )
        self._hit_streak = 0
        self._last_cand_center = None
        self._strike_locked = False
        self._district_reached = self.target_district is None
        self._district_switch_streak = 0
        self._transit_pitch_accum = 0.0
        self._last_district_det = None
        self._last_district_elapsed = -1e9
        self._had_direct_district_lock = 0
        self._last_direct_district_elapsed = -1e9
        self._last_detail_guide = None
        self._last_detail_guide_elapsed = -1e9
        self._detail_entered_elapsed = None
        self._flare_pitch_done = 0.0

    def _enter_detail_stage(self) -> None:
        """Transition into detail/hover stage and reset flare/pitch budgets."""
        self._district_reached = True
        self._detail_entered_elapsed = self.elapsed_s
        self._district_switch_streak = 0
        self._transit_pitch_accum = 0.0
        self._flare_pitch_done = 0.0

    def evaluate_district_guidance(
        self,
        district_dets: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
    ) -> Optional[Dict[str, Any]]:
        """Steer toward target district (u, v) until its bounding box covers >= district_switch_frac."""
        if self._district_reached:
            return None

        frame_w = max(1.0, float(frame_size[0]))
        frame_h = max(1.0, float(frame_size[1]))

        climbing_now = self.is_climbing
        min_climb_lock_s = (
            1.40
            if (self.target_district == "district_2_harbor" and self.hover_loiter_s <= 0.0)
            else 0.80
        )
        if climbing_now and self.elapsed_s < min_climb_lock_s:
            return None

        matches: list[Mapping[str, Any]] = []
        seen_any: list[Mapping[str, Any]] = []
        for d in district_dets:
            bbox_d = d.get("bbox")
            bw_frac = 0.0
            bh_frac = 0.0
            if bbox_d is not None and len(bbox_d) >= 4:
                dx1, dy1, dx2, dy2 = (float(v) for v in bbox_d[:4])
                if 0.5 * (dy1 + dy2) > 0.88 * frame_h:
                    continue
                bw_frac = max(0.0, dx2 - dx1) / frame_w
                bh_frac = max(0.0, dy2 - dy1) / frame_h
            cls_name = str(d.get("class_name", "")).strip()
            conf_val = float(d.get("confidence", 0.0))
            if (
                cls_name in PORT_DISTRICT_CLASSES
                and conf_val >= 0.38
                and not (self.elapsed_s < 5.5 and (bw_frac > 0.55 or bh_frac > 0.50))
            ):
                seen_any.append(d)
            if self.target_district is not None:
                if cls_name == self.target_district:
                    if not climbing_now or conf_val >= 0.40:
                        matches.append(d)
            elif cls_name in PORT_DISTRICT_CLASSES:
                if not climbing_now or conf_val >= 0.40:
                    matches.append(d)

        if climbing_now and not matches:
            return None
        if climbing_now and matches:
            self.elapsed_s = max(self.elapsed_s, self.climb_duration_s)

        if not matches:
            direct_hold_s = max(8.5, self.detail_handoff_s)
            recent_direct = bool(
                self._had_direct_district_lock >= 1
                and (self.elapsed_s - self._last_direct_district_elapsed) <= direct_hold_s
            )
            unconditional_handoff = bool(
                self.detail_handoff_s > 0.0
                and self.elapsed_s >= (self.detail_handoff_s + 1.5)
                and self.elapsed_s >= self.min_district_switch_s
            )
            if (
                self.detail_handoff_s > 0.0
                and self.elapsed_s >= self.min_district_switch_s
                and (
                    (recent_direct and self.elapsed_s >= self.detail_handoff_s)
                    or unconditional_handoff
                )
            ):
                self._enter_detail_stage()
                return None
            if (
                self._last_district_det is not None
                and (self.elapsed_s - self._last_district_elapsed) <= 2.5
            ):
                held = dict(self._last_district_det)
                hc = held.get("center") or (0.5 * frame_w, 0.5 * frame_h)
                held_cx = 0.6 * float(hc[0]) + 0.4 * (0.5 * frame_w)
                held["center"] = (held_cx, float(hc[1]))
                return held
            if recent_direct:
                return None
            if self.target_district in PORT_DISTRICT_CLASSES and seen_any:
                ref = max(seen_any, key=lambda d: float(d.get("confidence", 0.0)))
                ref_cls = str(ref.get("class_name", "")).strip()
                ref_bbox = ref.get("bbox")
                if ref_cls in PORT_DISTRICT_CLASSES and ref_bbox is not None and len(ref_bbox) >= 4:
                    tgt_idx = PORT_DISTRICT_CLASSES.index(self.target_district)
                    ref_idx = PORT_DISTRICT_CLASSES.index(ref_cls)
                    rx1, ry1, rx2, ry2 = (float(v) for v in ref_bbox[:4])
                    aim_y = 0.5 * (ry1 + ry2)
                    step = tgt_idx - ref_idx
                    rbw = max(40.0, rx2 - rx1)
                    raw_x = (rx2 + 0.35 * rbw * step) if step > 0 else (rx1 + 0.35 * rbw * step)
                    aim_x = max(frame_w * 0.25, min(frame_w * 0.75, raw_x))
                    return {
                        "bbox": (rx1, ry1, rx2, ry2),
                        "center": (aim_x, aim_y),
                        "confidence": float(ref.get("confidence", 0.5)),
                        "class": int(ref.get("class", ref_idx)),
                        "class_name": f"seek_{self.target_district}",
                        "zone": "outdoor",
                        "zone_source": "kamikaze_district_yolo",
                        "detector_source": "district_yolo",
                        "coverage": 0.0,
                    }
            return None

        best = max(matches, key=lambda d: float(d.get("confidence", 0.0)))
        self._had_direct_district_lock += 1
        self._last_direct_district_elapsed = self.elapsed_s
        bbox = best.get("bbox")
        if bbox is None or len(bbox) < 4:
            return None
        x1, y1, x2, y2 = (float(v) for v in bbox[:4])
        bw = max(1.0, x2 - x1)
        bh = max(1.0, y2 - y1)
        w_frac = bw / frame_w
        h_frac = bh / frame_h
        coverage = max(w_frac, h_frac)
        cy = 0.5 * (y1 + y2)
        conf = float(best.get("confidence", 0.0))
        det_dist_cls = str(best.get("class_name", self.target_district or "")).strip()
        is_pier_district = det_dist_cls in ("district_1_west_pier", "district_2_harbor")
        if self.target_district == "district_2_harbor" and self.hover_loiter_s > 0.0:
            eff_switch_frac = min(self.district_switch_frac, 0.34)
            eff_min_switch_s = max(7.0, self.min_district_switch_s)
        else:
            eff_switch_frac = (
                min(self.district_switch_frac, 0.32)
                if is_pier_district
                else self.district_switch_frac
            )
            if cy >= 0.625 * frame_h and self.elapsed_s >= max(6.0, self.min_district_switch_s):
                eff_switch_frac = min(eff_switch_frac, 0.25)
            eff_min_switch_s = self.min_district_switch_s
        if coverage >= eff_switch_frac and self.elapsed_s >= eff_min_switch_s:
            if cy <= 0.80 * frame_h and conf >= 0.35:
                if conf >= 0.65:
                    self._enter_detail_stage()
                    return None
                self._district_switch_streak += 1
                if self._district_switch_streak >= 2:
                    self._enter_detail_stage()
                    return None
            else:
                self._district_switch_streak = 0
        else:
            if self.detail_handoff_s > 0.0 and (
                self._had_direct_district_lock >= 1
                and self.elapsed_s >= self.detail_handoff_s
                and self.elapsed_s >= self.min_district_switch_s
                and (self.elapsed_s - self._last_direct_district_elapsed) <= max(8.5, self.detail_handoff_s)
            ):
                self._enter_detail_stage()
                return None
            self._district_switch_streak = 0

        aim_x = x1 + self.district_rel_xy[0] * bw
        aim_y = y1 + self.district_rel_xy[1] * bh
        if (
            self.target_district == "district_2_harbor"
            and self.hover_loiter_s <= 0.0
            and self._had_direct_district_lock >= 5
            and self.elapsed_s >= 4.2
            and self._last_district_det is not None
            and (self.elapsed_s - self._last_district_elapsed) <= 0.9
        ):
            prev_bb = self._last_district_det.get("bbox")
            prev_c = self._last_district_det.get("center")
            if prev_c is not None and len(prev_c) >= 2:
                prev_cx = float(prev_c[0])
                prev_bw = (
                    max(1.0, float(prev_bb[2]) - float(prev_bb[0]))
                    if (prev_bb is not None and len(prev_bb) >= 4)
                    else bw
                )
                if bw < 0.78 * prev_bw:
                    aim_x = 0.85 * prev_cx + 0.15 * aim_x
                aim_x = max(prev_cx - 10.0, min(prev_cx + 10.0, aim_x))
        res = {
            "bbox": (x1, y1, x2, y2),
            "center": (aim_x, aim_y),
            "confidence": float(best.get("confidence", 0.5)),
            "class": int(best.get("class", 0)),
            "class_name": str(best.get("class_name", self.target_district or "district")),
            "zone": "outdoor",
            "zone_source": "kamikaze_district_yolo",
            "detector_source": "district_yolo",
            "coverage": round(coverage, 3),
        }
        self._last_district_det = dict(res)
        self._last_district_elapsed = self.elapsed_s
        return res

    def evaluate_detail_building_guide(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
    ) -> Optional[Dict[str, Any]]:
        """Guide descent along nearby buildings during detail stage with spatial hysteresis."""
        if self.stage != "detail":
            return None
        if self.target_district == "district_2_harbor" and self.preferred_zone != "indoor":
            return None
        frame_w = max(1.0, float(frame_size[0]))
        half_w = 0.5 * frame_w
        prev_center: Optional[Tuple[float, float]] = None
        if (
            self._last_detail_guide is not None
            and (self.elapsed_s - self._last_detail_guide_elapsed) <= 1.2
        ):
            pc = self._last_detail_guide.get("center")
            if pc is not None and len(pc) >= 2:
                prev_center = (float(pc[0]), float(pc[1]))

        cands: list[Tuple[float, Mapping[str, Any]]] = []
        for d in (detections or ()):
            cls_name = str(d.get("class_name", "")).strip().lower()
            if cls_name != "building":
                continue
            conf = float(d.get("confidence", 0.0))
            if conf < 0.35:
                continue
            bbox = d.get("bbox")
            center = d.get("center")
            if center is not None and len(center) >= 2:
                cx, cy = float(center[0]), float(center[1])
            elif bbox is not None and len(bbox) >= 4:
                cx = 0.5 * (float(bbox[0]) + float(bbox[2]))
                cy = 0.5 * (float(bbox[1]) + float(bbox[3]))
            else:
                continue
            ex = (cx - half_w) / half_w
            if abs(ex) > 0.80:
                continue
            cont_bonus = 0.0
            if prev_center is not None:
                pdist = math.hypot(cx - prev_center[0], cy - prev_center[1])
                cont_bonus = 0.35 * max(0.0, 1.0 - pdist / 130.0)
            cands.append((conf - 0.35 * abs(ex) + cont_bonus, d))

        if not cands:
            if (
                self._last_detail_guide is not None
                and (self.elapsed_s - self._last_detail_guide_elapsed) <= 0.55
            ):
                return dict(self._last_detail_guide)
            return None
        best = max(cands, key=lambda item: item[0])[1]
        bbox = best.get("bbox")
        if bbox is None or len(bbox) < 4:
            return None
        bx1, by1, bx2, by2 = (float(v) for v in bbox[:4])
        center = best.get("center")
        bcx = float(center[0]) if (center is not None and len(center) >= 2) else 0.5 * (bx1 + bx2)
        bcy = float(center[1]) if (center is not None and len(center) >= 2) else 0.5 * (by1 + by2)
        res = {
            "bbox": (bx1, by1, bx2, by2),
            "center": (bcx, bcy),
            "confidence": float(best.get("confidence", 0.5)),
            "class": int(best.get("class", 0)),
            "class_name": "approach_building",
            "zone": "outdoor",
            "zone_source": "kamikaze_detail_building",
            "detector_source": "detail_building",
        }
        self._last_detail_guide = dict(res)
        self._last_detail_guide_elapsed = self.elapsed_s
        return res

    def evaluate_hover_boat_guide(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
    ) -> Optional[Dict[str, Any]]:
        """Keep hovering nose aligned toward the Zone 2 harbor mouth using non-committing boat cues."""
        if not self.is_hover_loitering:
            return None
        frame_w = max(1.0, float(frame_size[0]))
        frame_h = max(1.0, float(frame_size[1]))
        half_w = 0.5 * frame_w
        half_h = 0.5 * frame_h
        cands: list[Tuple[float, Mapping[str, Any]]] = []
        for d in (detections or ()):
            if str(d.get("class_name", "")).strip().lower() != "boat":
                continue
            conf = float(d.get("confidence", 0.0))
            if conf < 0.35:
                continue
            bb = d.get("bbox")
            if bb is None or len(bb) < 4:
                continue
            bw = max(0.0, float(bb[2]) - float(bb[0]))
            bh = max(0.0, float(bb[3]) - float(bb[1]))
            if bw < 18.0 or bh < 16.0:
                continue
            center = d.get("center")
            cx = float(center[0]) if (center is not None and len(center) >= 2) else 0.5 * (float(bb[0]) + float(bb[2]))
            cy = float(center[1]) if (center is not None and len(center) >= 2) else 0.5 * (float(bb[1]) + float(bb[3]))
            ex = (cx - half_w) / half_w
            ey = (cy - half_h) / half_h
            if ex < -0.14 or ex > 0.12 or ey < -0.25 or ey > 0.65:
                continue
            cands.append((conf - 0.6 * abs(ex), d))
        if not cands:
            return None
        return dict(max(cands, key=lambda item: item[0])[1])

    def evaluate_yolo_autolock(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
    ) -> Optional[Dict[str, Any]]:
        """Evaluate detail YOLO detections inside the forward cone and trigger confirmed strike lock-on."""
        frame_w = max(1.0, float(frame_size[0]))
        frame_h = max(1.0, float(frame_size[1]))
        half_w = 0.5 * frame_w
        half_h = 0.5 * frame_h

        strict_outdoor_soldier = self.target_class == "soldier" and self.preferred_zone == "outdoor"
        detail_age = (
            (self.elapsed_s - self._detail_entered_elapsed)
            if self._detail_entered_elapsed is not None
            else 99.0
        )
        cands: list[Tuple[float, Dict[str, Any]]] = []
        for d in detections:
            cls_name = str(d.get("class_name", "")).strip().lower()
            if cls_name not in _AUTOLOCK_BONUS:
                continue
            if strict_outdoor_soldier and cls_name == "window_opening":
                continue
            center = d.get("center")
            if center is None or len(center) < 2:
                continue
            cx, cy = float(center[0]), float(center[1])
            ex = (cx - half_w) / half_w
            ey = (cy - half_h) / half_h
            if abs(ex) > 0.78 or ey < -0.60 or ey > 0.78:
                continue
            if (
                self.target_district == "district_2_harbor"
                and self.preferred_zone != "indoor"
                and cls_name == "boat"
            ):
                bb_c = d.get("bbox")
                bw_c = max(0.0, float(bb_c[2]) - float(bb_c[0])) if (bb_c is not None and len(bb_c) >= 4) else 0.0
                bh_c = max(0.0, float(bb_c[3]) - float(bb_c[1])) if (bb_c is not None and len(bb_c) >= 4) else 0.0
                if bb_c is not None and len(bb_c) >= 4 and (bh_c < 16.0 or bw_c < 18.0):
                    continue
                if self.hover_loiter_s > 0.0:
                    if ex < -0.16 or ex > 0.12:
                        continue
                    if self.is_hover_loitering:
                        allow_close_fallback = (
                            detail_age >= 3.0
                            and (bw_c >= 45.0 or bh_c >= 24.0)
                            and ey >= -0.08
                        )
                        if not allow_close_fallback:
                            continue
                else:
                    if bb_c is not None and len(bb_c) >= 4 and bw_c < 1.02 * bh_c:
                        continue
                    if detail_age < 5.0 and ey < -0.08:
                        continue
                    if detail_age < 3.5 and (ex < -0.15 or ex > 0.12 or ey < 0.12 or ey > 0.45):
                        continue
            conf = float(d.get("confidence", 0.0))
            if strict_outdoor_soldier and cls_name == "vehicle" and conf < 0.58:
                continue
            if cls_name == "boat" and conf < max(self.auto_lock_conf, 0.42):
                continue
            if self.is_hover_loitering and cls_name == "soldier":
                min_req = min(0.26, max(0.24, self.auto_lock_conf - 0.09))
            elif cls_name == "soldier":
                min_req = max(0.24, self.auto_lock_conf - 0.04)
            else:
                min_req = self.auto_lock_conf
            if conf < min_req:
                continue
            cands.append((math.hypot(ex, ey), dict(d)))

        if not cands:
            self._hit_streak = 0
            self._last_cand_center = None
            return None

        if self.preferred_zone in ("outdoor", "indoor"):
            zone_cands = [
                item for item in cands if str(item[1].get("zone", "outdoor")) == self.preferred_zone
            ]
            if zone_cands:
                cands = zone_cands

        def _rank(item: Tuple[float, Dict[str, Any]]) -> float:
            cdist, det = item
            cname = str(det.get("class_name", "")).strip().lower()
            extra = 0.25 if (strict_outdoor_soldier and cname == "soldier") else 0.0
            bb_d = det.get("bbox")
            bh_d = max(0.0, float(bb_d[3]) - float(bb_d[1])) if (bb_d is not None and len(bb_d) >= 4) else 0.0
            if strict_outdoor_soldier:
                size_bonus = 0.0
            elif cname in ("boat", "vehicle"):
                size_bonus = min(0.10, 0.0015 * bh_d)
            else:
                size_bonus = 0.0
            basin_bonus = 0.0
            if cname == "boat" and self.target_district == "district_2_harbor" and self.target_class is None:
                ex_d = (float(det["center"][0]) - half_w) / half_w
                if -0.16 <= ex_d <= 0.05:
                    basin_bonus = 0.12 + 0.10 * max(0.0, -ex_d)
                elif ex_d > 0.05:
                    basin_bonus = -0.35 * (ex_d - 0.05)
                else:
                    basin_bonus = -0.25 * (-0.16 - ex_d)
            return (
                float(det.get("confidence", 0.0))
                + _AUTOLOCK_BONUS.get(cname, 0.0)
                + extra
                + size_bonus
                + basin_bonus
                - 0.8 * cdist
            )

        best = max(cands, key=_rank)[1]
        best_conf = float(best.get("confidence", 0.0))
        best_cls = str(best.get("class_name", "")).strip().lower()
        bcx, bcy = float(best["center"][0]), float(best["center"][1])
        best_bb = best.get("bbox")
        best_bh = max(0.0, float(best_bb[3]) - float(best_bb[1])) if (best_bb is not None and len(best_bb) >= 4) else 0.0
        best_ex = abs((bcx - half_w) / half_w)
        if (
            best_cls == "boat"
            and self._detail_entered_elapsed is not None
            and (self.elapsed_s - self._detail_entered_elapsed) < 2.2
            and (best_bh < 28.0 or best_ex > 0.30)
        ):
            self._hit_streak = 0
            self._last_cand_center = None
            return None
        if self.is_hover_loitering and best_cls == "soldier":
            instant_thr = min(self.instant_lock_conf, 0.28)
        elif strict_outdoor_soldier and best_cls == "soldier":
            instant_thr = min(self.instant_lock_conf, 0.38)
        elif best_cls == "soldier" and self.target_class in (None, "soldier"):
            instant_thr = min(self.instant_lock_conf, 0.34)
        elif best_cls == "boat":
            instant_thr = max(self.instant_lock_conf, 0.56)
        else:
            instant_thr = self.instant_lock_conf
        if best_conf >= instant_thr:
            self._strike_locked = True
            return best

        if (
            self._last_cand_center is not None
            and math.hypot(bcx - self._last_cand_center[0], bcy - self._last_cand_center[1]) <= 90.0
        ):
            self._hit_streak += 1
        else:
            self._hit_streak = 1
        self._last_cand_center = (bcx, bcy)

        if self._hit_streak >= self.min_confirm_hits:
            self._strike_locked = True
            return best
        return None

    def _compute_horizon_pitch(
        self,
        horizon_y_norm: float,
        safe_dt: float,
        gain: float,
        min_fwd: float,
        max_fwd: float,
        target_hy: Optional[float] = None,
        max_down_override: Optional[float] = None,
        deadband: float = 0.06,
        max_up_override: Optional[float] = None,
    ) -> float:
        """Compute pitch-budgeted level-flight nose pitch toward target_hy (or target_horizon_y)."""
        hy = float(horizon_y_norm)
        ref_hy = self.target_horizon_y if target_hy is None else float(target_hy)
        h_err = hy - ref_hy
        raw_fwd = max(min_fwd, min(max_fwd, -gain * h_err)) if abs(h_err) >= float(deadband) else 0.0
        dt_scale = max(0.10, min(1.0, safe_dt / 0.25))
        max_down = self.max_transit_pitch_down if max_down_override is None else max(0.05, float(max_down_override))
        max_up = self.max_transit_pitch_up if max_up_override is None else max(0.05, float(max_up_override))
        next_acc = max(
            -max_down,
            min(max_up, self._transit_pitch_accum + raw_fwd * dt_scale),
        )
        eff = next_acc - self._transit_pitch_accum
        self._transit_pitch_accum = next_acc
        return max(min_fwd, min(max_fwd, eff / dt_scale)) if abs(eff) > 1e-6 else 0.0

    def compute_transit_action(
        self,
        dt: float,
        roll_deg: Optional[float] = None,
        roll_rate_dps: float = 0.0,
        horizon_y_norm: Optional[float] = None,
        guide_det: Optional[Mapping[str, Any]] = None,
    ) -> TransitStepOutput:
        """Compute horizon-bounded climb/transit control while scanning for district or detail targets."""
        safe_dt = max(1e-3, float(dt))
        climbing_now = self.is_climbing
        self.elapsed_s += safe_dt
        right = 0.0
        if climbing_now:
            right = 0.0
        elif roll_deg is not None:
            if abs(float(roll_deg)) < 3.5 and abs(float(roll_rate_dps)) < 12.0:
                right = 0.0
            else:
                raw_r = -(0.055 * float(roll_deg) + 0.008 * float(roll_rate_dps))
                right = max(-0.45, min(0.45, raw_r))

        if climbing_now:
            self.phase = "climb"
            low_sea_profile = self.hover_loiter_s > 0.0 and self.target_horizon_y < 0.52
            forward = 0.0
            if horizon_y_norm is not None:
                forward = self._compute_horizon_pitch(
                    float(horizon_y_norm),
                    safe_dt,
                    gain=1.40,
                    min_fwd=-0.65,
                    max_fwd=0.45,
                    target_hy=(0.56 if low_sea_profile else 0.62),
                )
            return TransitStepOutput(
                forward=forward,
                right=right,
                up=(max(0.78, self.cruise_throttle) if low_sea_profile else max(0.84, self.cruise_throttle)),
                yaw=0.0,
                phase=self.phase,
                elapsed_s=self.elapsed_s,
            )

        if self._district_reached and self._detail_entered_elapsed is not None:
            detail_age = max(0.0, self.elapsed_s - self._detail_entered_elapsed)
            if self.is_hover_loitering:
                yaw = 0.0
                ey_g: Optional[float] = None
                if guide_det is not None:
                    gc = guide_det.get("center")
                    gb = guide_det.get("bbox")
                    gcx: Optional[float] = None
                    gcy: Optional[float] = None
                    if gc is not None and len(gc) >= 2:
                        gcx, gcy = float(gc[0]), float(gc[1])
                    elif gb is not None and len(gb) >= 4:
                        gcx = 0.5 * (float(gb[0]) + float(gb[2]))
                        gcy = 0.5 * (float(gb[1]) + float(gb[3]))
                    if gcx is not None:
                        ex_g = max(-1.0, min(1.0, (gcx - 320.0) / 320.0))
                        if abs(ex_g) >= 0.08:
                            yaw = 0.20 if ex_g > 0.0 else -0.20
                    if gcy is not None:
                        ey_g = max(-1.0, min(1.0, (gcy - 180.0) / 180.0))
                low_altitude_guard = bool(ey_g is not None and ey_g < -0.05)
                if detail_age < 1.30:
                    self.phase = "flare_brake"
                    yaw = 0.0
                    up = 0.0 if detail_age < 0.75 else 0.62
                    if low_altitude_guard:
                        up = max(up, 0.74)
                    forward = (
                        self._compute_horizon_pitch(
                            float(horizon_y_norm),
                            safe_dt,
                            gain=3.4,
                            min_fwd=-0.35,
                            max_fwd=0.85,
                            target_hy=0.78,
                            max_up_override=4.5,
                            deadband=0.03,
                        )
                        if horizon_y_norm is not None
                        else 0.0
                    )
                else:
                    self.phase = "hover_scan"
                    target_hy = 0.58
                    up = 0.58
                    if low_altitude_guard:
                        target_hy = max(target_hy, 0.72)
                        up = max(up, 0.74)
                    forward = (
                        self._compute_horizon_pitch(
                            float(horizon_y_norm),
                            safe_dt,
                            gain=2.2,
                            min_fwd=-0.50,
                            max_fwd=0.70,
                            target_hy=target_hy,
                            max_down_override=6.0,
                            max_up_override=4.5,
                            deadband=0.03,
                        )
                        if horizon_y_norm is not None
                        else 0.0
                    )
                return TransitStepOutput(
                    forward=forward,
                    right=right,
                    up=up,
                    yaw=yaw,
                    phase=self.phase,
                    elapsed_s=self.elapsed_s,
                )
            forward = (
                self._compute_horizon_pitch(
                    float(horizon_y_norm),
                    safe_dt,
                    gain=1.60,
                    min_fwd=-0.75,
                    max_fwd=0.45,
                    target_hy=0.43,
                )
                if horizon_y_norm is not None
                else 0.0
            )
            up = max(0.64, self.cruise_throttle - 0.14)
            if detail_age <= 6.0:
                self.phase = "detail_approach"
                yaw = 0.0
            else:
                self.phase = "search"
                yaw = 0.20 * math.sin((detail_age - 6.0) * 1.2)
            return TransitStepOutput(
                forward=forward,
                right=right,
                up=up,
                yaw=yaw,
                phase=self.phase,
                elapsed_s=self.elapsed_s,
            )

        forward = 0.0
        up = self.cruise_throttle
        if horizon_y_norm is not None:
            hy = float(horizon_y_norm)
            forward = self._compute_horizon_pitch(hy, safe_dt, gain=1.60, min_fwd=-0.75, max_fwd=0.45)
            if hy > 0.74:
                up = max(0.68, self.cruise_throttle - 0.12)

        if self.turn_sign != 0.0 and self.elapsed_s <= self.turn_duration_s:
            self.phase = "turn"
            yaw = 0.35 * self.turn_sign
        elif (
            self.elapsed_s <= 6.5
            or (self.detail_handoff_s > 0.0 and self.elapsed_s < self.detail_handoff_s)
            or (
                self._had_direct_district_lock >= 1
                and (self.elapsed_s - self._last_direct_district_elapsed) <= max(8.5, self.detail_handoff_s)
            )
        ):
            self.phase = "cruise"
            yaw = 0.0
        else:
            self.phase = "search"
            yaw = 0.22 * math.sin((self.elapsed_s - 6.5) * 1.4)

        return TransitStepOutput(
            forward=forward,
            right=right,
            up=up,
            yaw=yaw,
            phase=self.phase,
            elapsed_s=self.elapsed_s,
        )

    def compute_district_cruise_action(
        self,
        target_det: Mapping[str, Any],
        frame_size: Tuple[int, int],
        dt: float,
        roll_deg: Optional[float] = None,
        roll_rate_dps: float = 0.0,
        horizon_y_norm: Optional[float] = None,
        target_hy: Optional[float] = None,
        cruise_up_override: Optional[float] = None,
    ) -> TransitStepOutput:
        """Fly wings-level cruise toward coarse district or detail building without banking into hills."""
        safe_dt = max(1e-3, float(dt))
        self.elapsed_s += safe_dt
        self.phase = "district"

        frame_w = max(1.0, float(frame_size[0]))
        frame_h = max(1.0, float(frame_size[1]))
        half_w = 0.5 * frame_w
        half_h = 0.5 * frame_h
        center = target_det.get("center")
        bbox = target_det.get("bbox")
        if center is not None and len(center) >= 2:
            cx, cy = float(center[0]), float(center[1])
        elif center is not None and len(center) >= 1:
            cx = float(center[0])
            cy = 0.5 * (float(bbox[1]) + float(bbox[3])) if (bbox is not None and len(bbox) >= 4) else half_h
        elif bbox is not None and len(bbox) >= 4:
            cx = 0.5 * (float(bbox[0]) + float(bbox[2]))
            cy = 0.5 * (float(bbox[1]) + float(bbox[3]))
        else:
            cx, cy = half_w, half_h
        ex = max(-1.0, min(1.0, (cx - half_w) / half_w))
        ey = max(-1.0, min(1.0, (cy - half_h) / half_h))
        ty_n = max(0.05, min(0.95, cy / frame_h))
        det_cls = str(target_det.get("class_name", "")).strip()
        is_direct_district = det_cls in PORT_DISTRICT_CLASSES

        if is_direct_district and self.target_district == "district_2_harbor":
            if abs(ex) >= 0.095:
                yaw_mag = max(0.20, min(0.35, 0.20 + 0.50 * (abs(ex) - 0.095)))
                yaw = yaw_mag if ex > 0.0 else -yaw_mag
            else:
                yaw = 0.0
        else:
            yaw = max(-0.35, min(0.35, 0.65 * ex)) if abs(ex) >= 0.08 else 0.0
        if roll_deg is not None:
            if abs(float(roll_deg)) < 3.5 and abs(float(roll_rate_dps)) < 12.0:
                right = 0.0
            else:
                right = max(-0.35, min(0.35, -(0.055 * float(roll_deg) + 0.008 * float(roll_rate_dps))))
        else:
            right = 0.0

        forward = 0.0
        up = float(cruise_up_override) if cruise_up_override is not None else self.cruise_throttle
        eff_hy: Optional[float] = float(horizon_y_norm) if horizon_y_norm is not None else None
        is_approach_bldg = det_cls == "approach_building"
        low_nose_to_target = bool((is_direct_district and ey < -0.14) or (is_approach_bldg and ey < -0.06))
        if is_approach_bldg and -0.06 <= ey <= 0.08:
            up = max(up, 0.80)
        if low_nose_to_target:
            pier_hy = max(0.20, ty_n + 0.03)
            eff_hy = min(eff_hy, pier_hy) if eff_hy is not None else pier_hy
            if (cruise_up_override is None and ey < -0.18) or (is_approach_bldg and ey < -0.06):
                up = max(up, 0.84)
        eff_target_hy: Optional[float] = target_hy
        if low_nose_to_target:
            base_hy = float(target_hy) if target_hy is not None else self.target_horizon_y
            eff_target_hy = max(0.48, base_hy)
        elif is_approach_bldg and ey > 0.15:
            base_hy = float(target_hy) if target_hy is not None else self.target_horizon_y
            eff_target_hy = max(0.32, min(base_hy, base_hy - 0.18 * ey))
        if eff_hy is not None:
            min_pitch_down = (
                -0.30
                if (self.elapsed_s < 3.2 or (roll_deg is not None and abs(float(roll_deg)) > 7.5))
                else -0.75
            )
            max_down_ovr = (
                self.max_transit_pitch_down + 6.0
                if (is_approach_bldg and ey > 0.20)
                else None
            )
            forward = self._compute_horizon_pitch(
                eff_hy,
                safe_dt,
                gain=1.60,
                min_fwd=min_pitch_down,
                max_fwd=0.45,
                target_hy=eff_target_hy,
                max_down_override=max_down_ovr,
            )
            if is_approach_bldg and ey > 0.22 and eff_hy >= 0.22:
                vis_dive = max(-0.55, -0.85 * (ey - 0.15))
                if forward > vis_dive:
                    forward = vis_dive
                if ey > 0.42:
                    up = min(up, 0.58)
            if cruise_up_override is None and not low_nose_to_target and eff_hy > 0.76:
                up = max(0.70, self.cruise_throttle - 0.08)

        return TransitStepOutput(
            forward=forward,
            right=right,
            up=up,
            yaw=yaw,
            phase=self.phase,
            elapsed_s=self.elapsed_s,
        )
