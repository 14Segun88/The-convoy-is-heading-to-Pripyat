"""Fast CPU visual target tracker (multi-scale NCC + Point-and-Lock), FOE/roll estimator, and async YOLO worker."""

from __future__ import annotations

from dataclasses import dataclass
import math
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

import cv2
import numpy as np


@dataclass(frozen=True)
class RollMotionEstimate:
    """Per-frame optical-flow ego-motion, transient bank angle, expansion scale, and FOE."""

    roll_deg: float
    roll_rate_dps: float
    bg_shift_xy: Tuple[float, float]
    inliers: int
    valid: bool
    scene_scale: float = 1.0
    foe_norm: Optional[Tuple[float, float]] = None
    tti_s: Optional[float] = None


def _crop_active_4x3_inner(frame_rgb: np.ndarray) -> Tuple[np.ndarray, int, int, float, float]:
    """Crop central 4:3 region excluding top HUD banner and bottom propeller/HUD zone."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    h, w = int(arr.shape[0]), int(arr.shape[1])
    margin_x = w // 12 if (float(w) / max(1.0, float(h))) >= 1.55 else 0
    x1 = margin_x + int(round(w * 0.04))
    x2 = w - margin_x - int(round(w * 0.04))
    y1 = int(round(h * 0.14))
    y2 = int(round(h * 0.72))
    if x2 <= x1 + 16 or y2 <= y1 + 16:
        return arr, 0, 0, float(max(1, w)), float(max(1, h))
    roi = arr[y1:y2, x1:x2]
    return roi, x1, y1, float(x2 - x1), float(y2 - y1)


class VisualRollEstimator:
    """Fast (~3-5 ms) optical-flow transient bank arrestor, camera ego-motion, and FOE impact estimator.

    Convention (matches Acro camera optics):
        - ``roll_deg > 0``: drone rolled RIGHT (horizon high on right, low on left).
        - ``roll_deg < 0``: drone rolled LEFT  (horizon high on left, low on right).
        - ``bg_shift_xy = (tx, ty)``: estimated full-frame pixel shift of background features.
        - ``foe_norm = (foe_nx, foe_ny)``: smoothed Focus of Expansion in normalized full-frame coords
          ``[-1..1]``, approximating the drone's true flight-path impact point during forward expansion.
    """

    def __init__(
        self,
        work_w: int = 160,
        max_corners: int = 72,
        leak_tau_s: float = 2.0,
        min_inliers: int = 7,
        foe_min_inliers: int = 9,
        foe_min_expansion_rate: float = 0.25,
        foe_min_scale: float = 1.035,
        foe_min_consecutive: int = 1,
    ) -> None:
        self.work_w = max(64, int(work_w))
        self.max_corners = max(16, int(max_corners))
        self.leak_tau_s = max(0.5, float(leak_tau_s))
        self.min_inliers = max(4, int(min_inliers))
        self.foe_min_inliers = max(8, int(foe_min_inliers))
        self.foe_min_expansion_rate = max(0.05, float(foe_min_expansion_rate))
        self.foe_min_scale = max(1.005, float(foe_min_scale))
        self.foe_min_consecutive = max(1, int(foe_min_consecutive))

        self._prev_gray: Optional[np.ndarray] = None
        self.roll_deg: float = 0.0
        self.roll_rate_dps: float = 0.0
        self.last_valid: bool = False
        self.last_inliers: int = 0
        self.last_bg_shift_xy: Tuple[float, float] = (0.0, 0.0)
        self.last_scene_scale: float = 1.0
        self._foe_ema: Optional[Tuple[float, float]] = None
        self._foe_age_s: float = 1e9
        self._foe_streak: int = 0

    def reset(self) -> None:
        """Reset transient bank angle, FOE estimate, and optical-flow reference frame."""
        self._prev_gray = None
        self.roll_deg = 0.0
        self.roll_rate_dps = 0.0
        self.last_valid = False
        self.last_inliers = 0
        self.last_bg_shift_xy = (0.0, 0.0)
        self.last_scene_scale = 1.0
        self._foe_ema = None
        self._foe_age_s = 1e9
        self._foe_streak = 0

    def update(
        self,
        frame_rgb: np.ndarray,
        dt: float,
        allow_foe_update: bool = True,
    ) -> RollMotionEstimate:
        """Update transient bank angle, background shift, expansion scale, and FOE."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0:
            self.last_valid = False
            self.last_inliers = 0
            self.last_bg_shift_xy = (0.0, 0.0)
            self.last_scene_scale = 1.0
            return RollMotionEstimate(self.roll_deg, 0.0, (0.0, 0.0), 0, False)

        full_h, full_w = int(arr.shape[0]), int(arr.shape[1])
        roi, off_x, off_y, roi_w, roi_h = _crop_active_4x3_inner(arr)
        work_h = max(32, int(round(roi_h * self.work_w / max(1.0, roi_w))))
        small = cv2.resize(roi, (self.work_w, work_h), interpolation=cv2.INTER_AREA)
        gray = small if small.ndim == 2 else cv2.cvtColor(small[..., :3], cv2.COLOR_RGB2GRAY)

        if self._prev_gray is None or self._prev_gray.shape != gray.shape:
            self._prev_gray = gray
            self.roll_rate_dps = 0.0
            self.last_valid = False
            self.last_inliers = 0
            self.last_bg_shift_xy = (0.0, 0.0)
            self.last_scene_scale = 1.0
            return RollMotionEstimate(self.roll_deg, 0.0, (0.0, 0.0), 0, False)

        pts1 = cv2.goodFeaturesToTrack(
            self._prev_gray,
            maxCorners=self.max_corners,
            qualityLevel=0.025,
            minDistance=10,
        )
        safe_dt = max(1e-3, float(dt))
        d_roll = 0.0
        bg_tx = 0.0
        bg_ty = 0.0
        scene_scale = 1.0
        inlier_cnt = 0
        valid = False
        tti_s: Optional[float] = None

        if pts1 is not None and len(pts1) >= max(8, self.min_inliers):
            pts2, status, _ = cv2.calcOpticalFlowPyrLK(
                self._prev_gray,
                gray,
                pts1,
                None,
                winSize=(17, 17),
                maxLevel=2,
            )
            if pts2 is not None and status is not None:
                ok = status.ravel() == 1
                p1 = pts1[ok]
                p2 = pts2[ok]
                if len(p1) >= max(8, self.min_inliers):
                    M, inl = cv2.estimateAffinePartial2D(
                        p1,
                        p2,
                        method=cv2.RANSAC,
                        ransacReprojThreshold=2.5,
                    )
                    if M is not None and inl is not None:
                        inlier_cnt = int(inl.sum())
                        if inlier_cnt >= self.min_inliers:
                            # Positive image CW rotation => drone rolled LEFT (-roll_deg)
                            img_rot_deg = math.degrees(math.atan2(float(M[1, 0]), float(M[0, 0])))
                            raw_scale = math.hypot(float(M[0, 0]), float(M[1, 0]))
                            if abs(img_rot_deg) <= 25.0 and 0.80 <= raw_scale <= 1.35:
                                d_roll = -img_rot_deg
                                scene_scale = raw_scale
                                cx_s, cy_s = self.work_w * 0.5, work_h * 0.5
                                nx_s = float(M[0, 0]) * cx_s + float(M[0, 1]) * cy_s + float(M[0, 2])
                                ny_s = float(M[1, 0]) * cx_s + float(M[1, 1]) * cy_s + float(M[1, 2])
                                sx = roi_w / max(1.0, float(self.work_w))
                                sy = roi_h / max(1.0, float(work_h))
                                bg_tx = (nx_s - cx_s) * sx
                                bg_ty = (ny_s - cy_s) * sy
                                valid = True

                                exp_rate = (scene_scale - 1.0) / safe_dt
                                if exp_rate >= 0.08:
                                    tti_s = round(min(20.0, 1.0 / exp_rate), 2)

                                # Estimate Focus of Expansion only on clean, sustained forward expansion with low twist
                                inl_mask = inl.ravel() > 0
                                inl_ys = p1[inl_mask].reshape(-1, 2)[:, 1]
                                has_vert_spread = (
                                    int(np.count_nonzero(inl_ys < work_h * 0.48)) >= 3
                                    and int(np.count_nonzero(inl_ys > work_h * 0.52)) >= 3
                                )
                                foe_cond = (
                                    allow_foe_update
                                    and inlier_cnt >= self.foe_min_inliers
                                    and scene_scale >= self.foe_min_scale
                                    and exp_rate >= self.foe_min_expansion_rate
                                    and abs(img_rot_deg) <= 2.2
                                    and has_vert_spread
                                )
                                if foe_cond:
                                    self._foe_streak += 1
                                    if self._foe_streak >= self.foe_min_consecutive:
                                        A = M[:, :2].astype(np.float64)
                                        t_vec = M[:, 2].astype(np.float64)
                                        I_minus_A = np.eye(2) - A
                                        det = float(np.linalg.det(I_minus_A))
                                        if abs(det) > 1e-5:
                                            fp = np.linalg.solve(I_minus_A, t_vec)
                                            fx = float(off_x) + float(fp[0]) * sx
                                            fy = float(off_y) + float(fp[1]) * sy
                                            foe_nx = (fx - full_w * 0.5) / max(1.0, full_w * 0.5)
                                            foe_ny = (fy - full_h * 0.5) / max(1.0, full_h * 0.5)
                                            if abs(foe_nx) <= 0.55 and abs(foe_ny) <= 0.55:
                                                clamped_x = max(-0.24, min(0.24, foe_nx))
                                                clamped_y = max(-0.24, min(0.24, foe_ny))
                                                if self._foe_ema is None:
                                                    self._foe_ema = (clamped_x, clamped_y)
                                                else:
                                                    self._foe_ema = (
                                                        0.72 * self._foe_ema[0] + 0.28 * clamped_x,
                                                        0.72 * self._foe_ema[1] + 0.28 * clamped_y,
                                                    )
                                                self._foe_age_s = 0.0
                                else:
                                    self._foe_streak = 0
                            else:
                                self._foe_streak = 0
                        else:
                            self._foe_streak = 0
                    else:
                        self._foe_streak = 0
                else:
                    self._foe_streak = 0
            else:
                self._foe_streak = 0
        else:
            self._foe_streak = 0

        self._prev_gray = gray
        # Fast leak (2.0s) prevents long-term roll zero-drift while still arresting sudden bank kicks
        leak = math.exp(-safe_dt / self.leak_tau_s)
        self.roll_deg = max(-60.0, min(60.0, self.roll_deg * leak + d_roll))
        inst_rate = d_roll / safe_dt
        self.roll_rate_dps = (
            0.5 * self.roll_rate_dps + 0.5 * inst_rate if valid else 0.7 * self.roll_rate_dps
        )
        self.last_valid = valid
        self.last_inliers = inlier_cnt
        self.last_bg_shift_xy = (round(bg_tx, 2), round(bg_ty, 2))
        self.last_scene_scale = round(scene_scale, 4)

        self._foe_age_s += safe_dt
        foe_out: Optional[Tuple[float, float]] = None
        if self._foe_ema is not None:
            if self._foe_age_s <= 1.5:
                # Decay FOE smoothly toward screen center when not recently refreshed
                f_decay = math.exp(-safe_dt / 2.5) if self._foe_age_s > 0.25 else 1.0
                self._foe_ema = (self._foe_ema[0] * f_decay, self._foe_ema[1] * f_decay)
                foe_out = (round(self._foe_ema[0], 3), round(self._foe_ema[1], 3))
            else:
                self._foe_ema = None

        return RollMotionEstimate(
            roll_deg=round(self.roll_deg, 2),
            roll_rate_dps=round(self.roll_rate_dps, 2),
            bg_shift_xy=self.last_bg_shift_xy,
            inliers=inlier_cnt,
            valid=valid,
            scene_scale=self.last_scene_scale,
            foe_norm=foe_out,
            tti_s=tti_s,
        )


class VisualTargetTracker:
    """Fast (~3-6 ms) multi-scale NCC tracker supporting YOLO re-anchoring and Point-and-Lock."""

    def __init__(
        self,
        min_score: float = 0.56,
        max_unanchored_s: float = 1.50,
        template_blend: float = 0.14,
        point_lock_template_blend: float = 0.08,
        search_pad_px: int = 56,
        max_template_side: int = 96,
    ) -> None:
        self.min_score = float(min_score)
        self.max_unanchored_s = max(0.20, float(max_unanchored_s))
        self.template_blend = max(0.0, min(0.5, float(template_blend)))
        self.point_lock_template_blend = max(0.0, min(0.5, float(point_lock_template_blend)))
        self.search_pad_px = max(16, int(search_pad_px))
        self.max_template_side = max(24, int(max_template_side))

        self._active: bool = False
        self._is_point_lock: bool = False
        self._template: Optional[np.ndarray] = None
        self._tpl_scale: float = 1.0
        self._bbox: Optional[Tuple[float, float, float, float]] = None
        self._vel_xy: Tuple[float, float] = (0.0, 0.0)
        self._meta: Dict[str, Any] = {}
        self._unanchored_s: float = 0.0
        self._last_score: float = 0.0
        self._anchor_mean_gray: Optional[float] = None
        self._anchor_p10_gray: Optional[float] = None
        self._anchor_bw: float = 0.0
        self._anchor_bh: float = 0.0
        self._anchor_bbox: Optional[Tuple[float, float, float, float]] = None
        self._consecutive_miss: int = 0

    @property
    def is_active(self) -> bool:
        return self._active and self._template is not None and self._bbox is not None

    @property
    def is_point_lock(self) -> bool:
        return self._active and self._is_point_lock

    @property
    def current_bbox(self) -> Optional[Tuple[float, float, float, float]]:
        return self._bbox

    @property
    def current_center(self) -> Optional[Tuple[float, float]]:
        if self._bbox is None:
            return None
        return (0.5 * (self._bbox[0] + self._bbox[2]), 0.5 * (self._bbox[1] + self._bbox[3]))

    @property
    def last_score(self) -> float:
        return float(self._last_score)

    @property
    def unanchored_s(self) -> float:
        return float(self._unanchored_s)

    @property
    def anchor_bbox(self) -> Optional[Tuple[float, float, float, float]]:
        return self._anchor_bbox

    def reset(self) -> None:
        """Clear active template and motion state."""
        self._active = False
        self._is_point_lock = False
        self._template = None
        self._tpl_scale = 1.0
        self._bbox = None
        self._vel_xy = (0.0, 0.0)
        self._meta = {}
        self._unanchored_s = 0.0
        self._last_score = 0.0
        self._anchor_mean_gray = None
        self._anchor_p10_gray = None
        self._anchor_bw = 0.0
        self._anchor_bh = 0.0
        self._anchor_bbox = None
        self._consecutive_miss = 0

    @staticmethod
    def _suppress_center_crosshair(
        gray: np.ndarray,
        arr_src: Optional[np.ndarray] = None,
        origin_xy: Tuple[int, int] = (0, 0),
        full_size: Optional[Tuple[int, int]] = None,
    ) -> None:
        """Erase static center HUD crosshair using outer-border row medians (<0.2 ms, horizon-safe)."""
        gh, gw = int(gray.shape[0]), int(gray.shape[1])
        fw, fh = full_size if full_size is not None else (gw, gh)
        if fh < 120 or fw < 160:
            return
        ox, oy = int(origin_xy[0]), int(origin_xy[1])
        cx, cy = (fw // 2) - ox, (fh // 2) - oy
        rx = max(16, int(round(fw * 0.038)))
        ry = max(12, int(round(fh * 0.045)))
        x1, x2 = max(0, cx - rx), min(gw, cx + rx + 1)
        y1, y2 = max(0, cy - ry), min(gh, cy + ry + 1)
        if (x2 - x1) < 14 or (y2 - y1) < 5:
            return
        sub = gray[y1:y2, x1:x2]
        b = max(3, (x2 - x1) // 6)
        border = np.concatenate([sub[:, :b], sub[:, -b:]], axis=1)
        row_bg = np.median(border, axis=1, keepdims=True).astype(np.uint8)
        diff = sub.astype(np.int16) - row_bg.astype(np.int16)
        if arr_src is not None and arr_src.ndim == 3 and arr_src.shape[2] >= 3:
            rgb_roi = arr_src[y1:y2, x1:x2, :3]
            low_sat = (
                rgb_roi.max(axis=2).astype(np.int16) - rgb_roi.min(axis=2).astype(np.int16)
            ) <= 30
            cross_mask = low_sat & (((sub >= 165) & (diff >= 10)) | ((sub >= 195) & (diff >= 5)))
        else:
            cross_mask = (sub >= 165) & (diff >= 10)
        if np.any(cross_mask):
            m_u8 = cross_mask.astype(np.uint8)
            k5 = np.ones((5, 5), dtype=np.uint8)
            solid = cv2.dilate(cv2.erode(m_u8, k5), k5) > 0
            thin = cross_mask & (~solid)
            if np.any(thin):
                mask_d = cv2.dilate(thin.astype(np.uint8), np.ones((3, 3), dtype=np.uint8), iterations=1) > 0
                sub[mask_d] = np.broadcast_to(row_bg, sub.shape)[mask_d]

    @staticmethod
    def _to_gray(frame_rgb: np.ndarray) -> np.ndarray:
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim == 2:
            gray = arr.copy()
        else:
            gray = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2GRAY)
        VisualTargetTracker._suppress_center_crosshair(gray, arr)
        return gray

    @staticmethod
    def _to_feature_map(
        gray: np.ndarray,
        detrend_horizon: bool,
        full_width: Optional[int] = None,
    ) -> np.ndarray:
        """VHS-denoised signed horizontal contrast for Point-and-Lock (blocks horizon AND bright clouds)."""
        if not detrend_horizon:
            return gray
        w = int(full_width) if full_width is not None else int(gray.shape[1])
        k_w = max(35, int(round(w * 0.12)) | 1)
        smooth = cv2.GaussianBlur(gray.astype(np.float32), (5, 5), 0)
        horiz_bg = cv2.blur(smooth, (k_w, 1))
        delta = smooth - horiz_bg
        hp = 128.0 + np.where(delta < 0.0, 1.4 * delta, 0.35 * delta)
        return np.clip(hp, 0.0, 255.0).astype(np.uint8)

    @staticmethod
    def _find_isolated_dark_blob(
        work_feat: np.ndarray,
        pred_local_xy: Tuple[float, float],
        gate_rxy: Tuple[int, int],
        wx1: int,
        wy1: int,
        img_size: Tuple[int, int],
    ) -> Optional[Tuple[float, float, float, float, int]]:
        """Fallback for tiny distant ships drowned by VHS grain: find compact isolated dark peak, rejecting frame-edge propellers."""
        wh, ww = int(work_feat.shape[0]), int(work_feat.shape[1])
        img_w, img_h = int(img_size[0]), int(img_size[1])
        if wh < 10 or ww < 10 or img_w < 64 or img_h < 48:
            return None
        margin_x = img_w // 12 if (float(img_w) / max(1.0, float(img_h))) >= 1.55 else 0
        act_x1, act_x2 = margin_x, img_w - margin_x

        dark = np.maximum(0, 128 - work_feat.astype(np.int16))
        gx1 = max(0, int(round(pred_local_xy[0])) - int(gate_rxy[0]))
        gx2 = min(ww, int(round(pred_local_xy[0])) + int(gate_rxy[0]) + 1)
        gy1 = max(0, int(round(pred_local_xy[1])) - int(gate_rxy[1]))
        gy2 = min(wh, int(round(pred_local_xy[1])) + int(gate_rxy[1]) + 1)
        # Never pick peaks near left/right 4:3 border where drone propellers enter the lens
        gx1 = max(gx1, (act_x1 + 12) - int(wx1))
        gx2 = min(gx2, (act_x2 - 12) - int(wx1))
        if gx2 <= gx1 + 2 or gy2 <= gy1 + 2:
            return None

        sub_gate = dark[gy1:gy2, gx1:gx2]
        peak = int(sub_gate.max())
        if peak < 16:
            return None
        py_rel, px_rel = np.unravel_index(int(np.argmax(sub_gate)), sub_gate.shape)
        py_w, px_w = gy1 + int(py_rel), gx1 + int(px_rel)

        thresh = max(10, int(round(0.42 * peak)))
        mask = (dark >= thresh).astype(np.uint8)
        n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n_lbl <= 1:
            return None
        lbl = int(labels[py_w, px_w])
        if lbl <= 0:
            return None
        cx0 = int(stats[lbl, cv2.CC_STAT_LEFT])
        cy0 = int(stats[lbl, cv2.CC_STAT_TOP])
        cw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        ch = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        # Reject blades/edges touching active frame border or oversized cloud/terrain masses
        if (
            (int(wx1) + cx0) <= (act_x1 + 10)
            or (int(wx1) + cx0 + cw) >= (act_x2 - 10)
            or cw > int(img_w * 0.40)
            or ch > int(img_h * 0.35)
            or area < 6
        ):
            return None

        comp_w = np.where(labels[cy0 : cy0 + ch, cx0 : cx0 + cw] == lbl, dark[cy0 : cy0 + ch, cx0 : cx0 + cw], 0).astype(np.float32)
        w_sum = float(comp_w.sum())
        if w_sum <= 1e-3:
            return None
        ys, xs = np.mgrid[cy0 : cy0 + ch, cx0 : cx0 + cw]
        bcx = float((comp_w * xs).sum() / w_sum)
        bcy = float((comp_w * ys).sum() / w_sum)
        return float(wx1) + bcx, float(wy1) + bcy, float(cw), float(ch), peak

    def _extract_template(
        self,
        gray: np.ndarray,
        bbox: Tuple[float, float, float, float],
        min_std: float = 4.0,
    ) -> Tuple[Optional[np.ndarray], float]:
        h, w = int(gray.shape[0]), int(gray.shape[1])
        x1 = max(0, min(w - 2, int(round(bbox[0]))))
        y1 = max(0, min(h - 2, int(round(bbox[1]))))
        x2 = max(x1 + 2, min(w, int(round(bbox[2]))))
        y2 = max(y1 + 2, min(h, int(round(bbox[3]))))
        bw, bh = x2 - x1, y2 - y1
        if bw < 8 or bh < 8:
            return None, 1.0
        patch = gray[y1:y2, x1:x2]
        if float(patch.std()) < float(min_std):
            return None, 1.0
        max_side = max(bw, bh)
        scale = 1.0
        if max_side > self.max_template_side:
            scale = float(self.max_template_side) / float(max_side)
            tw = max(8, int(round(bw * scale)))
            th = max(8, int(round(bh * scale)))
            patch = cv2.resize(patch, (tw, th), interpolation=cv2.INTER_AREA)
        return np.ascontiguousarray(patch, dtype=np.uint8), scale

    def anchor(
        self,
        frame_rgb: np.ndarray,
        target: Mapping[str, Any],
        dt: float = 0.05,
        point_lock: bool = False,
    ) -> bool:
        """Anchor (or re-anchor) visual template onto a YOLO detection or crosshair box."""
        gray = self._to_gray(frame_rgb)
        feat = self._to_feature_map(gray, detrend_horizon=bool(point_lock))
        bbox_raw = target.get("bbox")
        if bbox_raw is None:
            return False
        bx1, by1, bx2, by2 = (float(v) for v in bbox_raw[:4])
        cls_l = str(target.get("class_name", "")).strip().lower()
        if cls_l == "soldier" and ((bx2 - bx1) < 12.0 or (by2 - by1) < 12.0):
            img_h_a, img_w_a = int(feat.shape[0]), int(feat.shape[1])
            cx_a = 0.5 * (bx1 + bx2)
            cy_a = 0.5 * (by1 + by2)
            nw = max(12.0, bx2 - bx1)
            nh = max(12.0, by2 - by1)
            bx1 = max(0.0, min(float(img_w_a) - nw, cx_a - 0.5 * nw))
            by1 = max(0.0, min(float(img_h_a) - nh, cy_a - 0.5 * nh))
            bx2 = min(float(img_w_a), bx1 + nw)
            by2 = min(float(img_h_a), by1 + nh)
        tpl, scale = self._extract_template(
            feat,
            (bx1, by1, bx2, by2),
            min_std=(2.0 if cls_l == "soldier" else (2.5 if point_lock else 4.0)),
        )
        if tpl is None:
            return False

        new_cx, new_cy = 0.5 * (bx1 + bx2), 0.5 * (by1 + by2)
        if self._bbox is not None:
            old_cx = 0.5 * (self._bbox[0] + self._bbox[2])
            old_cy = 0.5 * (self._bbox[1] + self._bbox[3])
            safe_dt = max(0.02, float(dt))
            inst_vx = (new_cx - old_cx) / safe_dt
            inst_vy = (new_cy - old_cy) / safe_dt
            self._vel_xy = (
                0.5 * self._vel_xy[0] + 0.5 * max(-600.0, min(600.0, inst_vx)),
                0.5 * self._vel_xy[1] + 0.5 * max(-600.0, min(600.0, inst_vy)),
            )
        else:
            self._vel_xy = (0.0, 0.0)

        self._template = tpl
        self._tpl_scale = scale
        self._bbox = (bx1, by1, bx2, by2)
        self._anchor_bw = max(8.0, bx2 - bx1)
        self._anchor_bh = max(8.0, by2 - by1)
        self._anchor_bbox = (bx1, by1, bx2, by2)
        self._is_point_lock = bool(point_lock)
        self._meta = {
            "class": int(target.get("class", 0)),
            "class_name": str(target.get("class_name", "point_target" if point_lock else "target")),
            "confidence": float(target.get("confidence", 0.75 if point_lock else 0.5)),
            "zone": str(target.get("zone", "outdoor")),
            "zone_source": str(
                target.get("zone_source", "kamikaze_rgb_pointlock" if point_lock else "kamikaze_rgb_tracker")
            ),
        }
        self._unanchored_s = 0.0
        self._last_score = 1.0
        self._active = True
        self._consecutive_miss = 0
        ah, aw = int(gray.shape[0]), int(gray.shape[1])
        ax1 = max(0, min(aw - 1, int(round(bx1))))
        ay1 = max(0, min(ah - 1, int(round(by1))))
        ax2 = max(ax1 + 1, min(aw, int(round(bx2))))
        ay2 = max(ay1 + 1, min(ah, int(round(by2))))
        a_patch = gray[ay1:ay2, ax1:ax2]
        if a_patch.size > 0:
            self._anchor_mean_gray = float(a_patch.mean())
            self._anchor_p10_gray = float(np.percentile(a_patch, 10))
        else:
            self._anchor_mean_gray = None
            self._anchor_p10_gray = None
        return True

    def anchor_crosshair(
        self,
        frame_rgb: np.ndarray,
        box_size: Optional[Tuple[int, int]] = None,
        zone: str = "outdoor",
        snap_to_target: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Point-and-Lock: anchor tracker directly onto the target near the center crosshair."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0:
            return None
        h, w = int(arr.shape[0]), int(arr.shape[1])
        is_indoor_zone = str(zone).strip().lower() == "indoor"
        if box_size is None:
            if is_indoor_zone:
                bw = max(24, min(52, int(round(w * 0.056))))
                bh = max(20, min(40, int(round(h * 0.068))))
            else:
                bw = max(28, min(64, int(round(w * 0.068))))
                bh = max(22, min(46, int(round(h * 0.078))))
        else:
            bw = max(24, min(w // 3, int(box_size[0])))
            bh = max(20, min(h // 3, int(box_size[1])))
        cx, cy = 0.5 * w, 0.5 * h
        if snap_to_target and (not is_indoor_zone) and box_size is None and h >= 64 and w >= 64:
            gray = self._to_gray(arr)
            rx = min(24, w // 12)
            ry = min(16, h // 10)
            max_snap_x, max_snap_y = 20.0, 14.0
            sx1 = max(0, int(round(cx)) - rx)
            sx2 = min(w, int(round(cx)) + rx + 1)
            sy1 = max(0, int(round(cy)) - ry)
            sy2 = min(h, int(round(cy)) + ry + 1)
            roi_f = gray[sy1:sy2, sx1:sx2].astype(np.float32)
            if roi_f.size > 0:
                row_med = np.median(roi_f, axis=1, keepdims=True)
                sobel_x = np.abs(cv2.Sobel(roi_f, cv2.CV_32F, 1, 0, ksize=3))
                salience = np.maximum(0.0, row_med - roi_f) + 0.35 * sobel_x
                salience = cv2.GaussianBlur(salience, (5, 5), 0)
                max_sal = float(salience.max())
                if max_sal >= 18.0:
                    weights = np.where(salience >= 0.60 * max_sal, salience, 0.0)
                    w_sum = float(weights.sum())
                    if w_sum > 1e-3:
                        ys, xs = np.mgrid[sy1:sy2, sx1:sx2]
                        snap_cx = float((weights * xs).sum() / w_sum)
                        snap_cy = float((weights * ys).sum() / w_sum)
                        cx = max(cx - max_snap_x, min(cx + max_snap_x, snap_cx))
                        cy = max(cy - max_snap_y, min(cy + max_snap_y, snap_cy))
        bbox = (cx - 0.5 * bw, cy - 0.5 * bh, cx + 0.5 * bw, cy + 0.5 * bh)
        det = {
            "bbox": bbox,
            "center": (cx, cy),
            "confidence": 0.80,
            "class": 0,
            "class_name": "point_lock",
            "thermal_peak": 0.0,
            "local_contrast": 0.0,
            "zone": zone,
            "zone_source": "kamikaze_rgb_pointlock",
            "detector_source": "kamikaze_rgb_tracker",
        }
        if not self.anchor(arr, det, dt=0.05, point_lock=True):
            return None
        return det

    def update(
        self,
        frame_rgb: np.ndarray,
        dt: float = 0.05,
        bg_shift_xy: Tuple[float, float] = (0.0, 0.0),
        scene_scale: float = 1.0,
    ) -> Optional[Dict[str, Any]]:
        """Track anchored target onto current frame with ego-motion prediction and scale growth."""
        if not self.is_active or self._template is None or self._bbox is None:
            return None

        safe_dt = max(1e-3, float(dt))
        self._unanchored_s += safe_dt
        # Point-lock stays alive up to 45s (covers long-range Point-and-Lock strikes without YOLO);
        # high-confidence YOLO tracks stay alive 1.8x longer during terminal close-up when YOLO blinds.
        if self._is_point_lock:
            allowed_unanchored = max(self.max_unanchored_s * 1.8, 45.0)
        elif (
            max(float(self._bbox[2] - self._bbox[0]), float(self._bbox[3] - self._bbox[1])) >= 75.0
            or self._last_score >= 0.72
        ):
            allowed_unanchored = self.max_unanchored_s * 2.2
        else:
            allowed_unanchored = self.max_unanchored_s
        if self._unanchored_s > allowed_unanchored:
            self.reset()
            return None

        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0:
            self.reset()
            return None
        img_h, img_w = int(arr.shape[0]), int(arr.shape[1])
        bx1, by1, bx2, by2 = self._bbox
        bw = max(8.0, bx2 - bx1)
        bh = max(8.0, by2 - by1)

        pred_dx = float(bg_shift_xy[0]) + 0.35 * self._vel_xy[0] * min(0.20, safe_dt)
        pred_dy = float(bg_shift_xy[1]) + 0.35 * self._vel_xy[1] * min(0.20, safe_dt)
        pred_cx = 0.5 * (bx1 + bx2) + pred_dx
        pred_cy = 0.5 * (by1 + by2) + pred_dy

        cls_l = str(self._meta.get("class_name", "")).strip().lower()
        if (not self._is_point_lock) and cls_l == "soldier" and max(bw, bh) < 32.0:
            pad_x = max(18, int(round(1.10 * bw)))
            pad_y = max(18, int(round(1.10 * bh)))
            pad_y_up = pad_y
        else:
            pad_x = max(self.search_pad_px, int(round(0.65 * bw)))
            pad_y = max(self.search_pad_px, int(round(0.65 * bh)))
            if self._is_point_lock and str(self._meta.get("zone", "")).strip().lower() == "indoor":
                pad_y_up = min(pad_y, max(14, int(round(0.55 * bh))))
            elif self._is_point_lock and bh <= 48.0:
                pad_y_up = min(pad_y, max(20, int(round(0.85 * bh))))
            elif bh <= 48.0:
                pad_y_up = min(pad_y, max(22, int(round(0.90 * bh))))
            else:
                pad_y_up = pad_y
        sx1 = max(0, int(round(pred_cx - 0.5 * bw - pad_x)))
        sy1 = max(0, int(round(pred_cy - 0.5 * bh - pad_y_up)))
        sx2 = min(img_w, int(round(pred_cx + 0.5 * bw + pad_x)))
        sy2 = min(img_h, int(round(pred_cy + 0.5 * bh + pad_y)))
        if (sx2 - sx1) <= int(round(bw)) + 2 or (sy2 - sy1) <= int(round(bh)) + 2:
            self.reset()
            return None

        # Work ONLY on a compact padded local ROI instead of processing the entire frame (6x faster!)
        wx1 = max(0, sx1 - 24)
        wy1 = max(0, sy1 - 12)
        wx2 = min(img_w, sx2 + 24)
        wy2 = min(img_h, sy2 + 12)
        work_src = arr[wy1:wy2, wx1:wx2]
        work_gray = work_src.copy() if work_src.ndim == 2 else cv2.cvtColor(work_src[..., :3], cv2.COLOR_RGB2GRAY)
        self._suppress_center_crosshair(
            work_gray,
            arr_src=work_src,
            origin_xy=(wx1, wy1),
            full_size=(img_w, img_h),
        )
        work_feat = self._to_feature_map(work_gray, detrend_horizon=self._is_point_lock, full_width=img_w)
        search_roi = work_feat[sy1 - wy1 : sy2 - wy1, sx1 - wx1 : sx2 - wx1]
        scale = self._tpl_scale
        if scale < 0.999:
            sw = max(self._template.shape[1] + 2, int(round(search_roi.shape[1] * scale)))
            sh = max(self._template.shape[0] + 2, int(round(search_roi.shape[0] * scale)))
            search_scaled = cv2.resize(search_roi, (sw, sh), interpolation=cv2.INTER_AREA)
        else:
            search_scaled = search_roi

        if (
            search_scaled.shape[0] <= self._template.shape[0]
            or search_scaled.shape[1] <= self._template.shape[1]
        ):
            self.reset()
            return None

        res0 = cv2.matchTemplate(search_scaled, self._template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res0)
        best_score = float(max_val)
        best_loc = max_loc
        best_scale = 1.0
        best_tw = int(self._template.shape[1])
        best_th = int(self._template.shape[0])

        # Probe 0.95x / 1.07x (and 1.12x only on small/mid close-up expansion) with strict +0.030 gain for growth
        if math.isfinite(best_score) and best_score < 0.74:
            if (
                not self._is_point_lock
                and best_score < 0.68
                and self._template.shape[1] >= 28
                and bh < 110.0
            ):
                scale_cands: Tuple[float, ...] = (0.95, 1.07, 1.12)
            else:
                scale_cands = (0.95, 1.07)
            for s_cand in scale_cands:
                tw_s = max(8, int(round(self._template.shape[1] * s_cand)))
                th_s = max(8, int(round(self._template.shape[0] * s_cand)))
                if (
                    tw_s < search_scaled.shape[1]
                    and th_s < search_scaled.shape[0]
                    and (tw_s != self._template.shape[1] or th_s != self._template.shape[0])
                ):
                    interp_s = cv2.INTER_AREA if s_cand < 1.0 else cv2.INTER_LINEAR
                    tpl_s = cv2.resize(self._template, (tw_s, th_s), interpolation=interp_s)
                    res_s = cv2.matchTemplate(search_scaled, tpl_s, cv2.TM_CCOEFF_NORMED)
                    _, val_s, _, loc_s = cv2.minMaxLoc(res_s)
                    req_gain = 0.030 if s_cand > 1.0 else 0.015
                    if math.isfinite(float(val_s)) and float(val_s) >= best_score + req_gain:
                        best_score = float(val_s)
                        best_loc = loc_s
                        best_scale = s_cand
                        best_tw = tw_s
                        best_th = th_s

        score = best_score
        used_blob_fallback = False
        coast_hold = False
        if self._is_point_lock:
            max_bw = float(img_w) * 0.14
            max_bh = float(img_h) * 0.18
        else:
            base_w = self._anchor_bw if self._anchor_bw > 0.0 else bw
            base_h = self._anchor_bh if self._anchor_bh > 0.0 else bh
            max_bw = min(float(img_w) * 0.72, max(float(img_w) * 0.28, base_w * 1.45))
            max_bh = min(float(img_h) * 0.72, max(float(img_h) * 0.28, base_h * 1.45))
        if not math.isfinite(score) or score < self.min_score:
            if not self._is_point_lock:
                min_hold_score = (
                    max(0.40, self.min_score - 0.15)
                    if cls_l == "soldier"
                    else max(0.42, self.min_score - 0.13)
                )
                if (
                    math.isfinite(score)
                    and score >= min_hold_score
                    and self._consecutive_miss < 2
                    and (max(bw, bh) >= 50.0 or cls_l == "soldier")
                ):
                    coast_hold = True
                    self._consecutive_miss += 1
                    raw_cx, raw_cy = pred_cx, pred_cy
                    grow = max(0.99, min(1.08, float(scene_scale))) if float(scene_scale) > 1.005 else 1.0
                    new_bw = min(max_bw, max(12.0, bw * grow))
                    new_bh = min(max_bh, max(10.0, bh * grow))
                else:
                    self._last_score = score
                    self._consecutive_miss += 1
                    return None
            else:
                gate_rx = min(36, max(24, int(round(bw * 0.9))))
                gate_ry = min(26, max(18, int(round(bh * 0.9))))
                blob = self._find_isolated_dark_blob(
                    work_feat,
                    (pred_cx - wx1, pred_cy - wy1),
                    (gate_rx, gate_ry),
                    wx1,
                    wy1,
                    (img_w, img_h),
                )
                if blob is None:
                    self._last_score = score
                    self._consecutive_miss += 1
                    return None
                raw_cx, raw_cy, blob_w, blob_h, peak = blob
                score = max(0.58, min(0.76, 0.50 + float(peak) / 160.0))
                used_blob_fallback = True
                target_bw = max(26.0, min(max_bw, blob_w + 18.0))
                target_bh = max(20.0, min(max_bh, blob_h + 14.0))
                new_bw = 0.65 * bw + 0.35 * target_bw
                new_bh = 0.65 * bh + 0.35 * target_bh
                grow = new_bw / max(8.0, bw)
        else:
            inv_scale = 1.0 / max(1e-6, scale)
            raw_cx = float(sx1) + (float(best_loc[0]) + 0.5 * float(best_tw)) * inv_scale
            raw_cy = float(sy1) + (float(best_loc[1]) + 0.5 * float(best_th)) * inv_scale
            if best_scale != 1.0:
                grow = best_scale
            else:
                grow = max(0.98, min(1.10, float(scene_scale))) if float(scene_scale) > 1.005 else 1.0
            new_bw = min(max_bw, max(12.0, bw * grow))
            new_bh = min(max_bh, max(10.0, bh * grow))
        self._last_score = score

        nx1 = max(0.0, min(float(img_w) - 2.0, raw_cx - 0.5 * new_bw))
        ny1 = max(0.0, min(float(img_h) - 2.0, raw_cy - 0.5 * new_bh))
        nx2 = max(nx1 + 2.0, min(float(img_w), nx1 + new_bw))
        ny2 = max(ny1 + 2.0, min(float(img_h), ny1 + new_bh))

        if (
            self._is_point_lock
            and self._anchor_mean_gray is not None
            and self._anchor_mean_gray <= 155.0
            and raw_cy < 0.48 * float(img_h)
        ):
            gy1_c = max(0, min(work_gray.shape[0] - 1, int(round(ny1 - wy1))))
            gy2_c = max(gy1_c + 1, min(work_gray.shape[0], int(round(ny2 - wy1))))
            gx1_c = max(0, min(work_gray.shape[1] - 1, int(round(nx1 - wx1))))
            gx2_c = max(gx1_c + 1, min(work_gray.shape[1], int(round(nx2 - wx1))))
            cand_gray = work_gray[gy1_c:gy2_c, gx1_c:gx2_c]
            if cand_gray.size > 0:
                cand_mean = float(cand_gray.mean())
                cand_p10 = float(np.percentile(cand_gray, 10))
                p10_ref = self._anchor_p10_gray if self._anchor_p10_gray is not None else 110.0
                # Reject bright-sky / cloud pocket hijacks that lack the anchored target's dark silhouette
                if cand_mean >= self._anchor_mean_gray + 30.0 and cand_p10 >= max(145.0, p10_ref + 30.0):
                    self._consecutive_miss += 1
                    return None
                if (
                    raw_cy < pred_cy - max(16.0, 0.55 * bh)
                    and (used_blob_fallback or score < 0.72)
                    and cand_mean >= self._anchor_mean_gray + 15.0
                ):
                    self._consecutive_miss += 1
                    return None

        if not coast_hold:
            self._consecutive_miss = 0

        old_cx, old_cy = 0.5 * (bx1 + bx2), 0.5 * (by1 + by2)
        new_cx, new_cy = 0.5 * (nx1 + nx2), 0.5 * (ny1 + ny2)
        inst_vx = max(-600.0, min(600.0, (new_cx - old_cx) / safe_dt))
        inst_vy = max(-600.0, min(600.0, (new_cy - old_cy) / safe_dt))
        self._vel_xy = (
            0.55 * self._vel_xy[0] + 0.45 * inst_vx,
            0.55 * self._vel_xy[1] + 0.45 * inst_vy,
        )
        self._bbox = (nx1, ny1, nx2, ny2)

        # Refresh template smoothly so growing ship does not decay under 0.56 on final approach
        blend = 0.22 if used_blob_fallback else (self.point_lock_template_blend if self._is_point_lock else self.template_blend)
        if (not self._is_point_lock) and max(new_bw, new_bh) >= 100.0:
            blend = min(blend, 0.05)
        blend_min_score = 0.62 if self._is_point_lock else 0.74
        if (not coast_hold) and (used_blob_fallback or score >= blend_min_score) and blend > 0.0:
            local_bbox = (nx1 - wx1, ny1 - wy1, nx2 - wx1, ny2 - wy1)
            fresh_tpl, fresh_scale = self._extract_template(
                work_feat, local_bbox, min_std=(2.5 if self._is_point_lock else 4.0)
            )
            if fresh_tpl is not None:
                if fresh_tpl.shape == self._template.shape:
                    blended = (
                        (1.0 - blend) * self._template.astype(np.float32)
                        + blend * fresh_tpl.astype(np.float32)
                    )
                    self._template = np.clip(blended, 0.0, 255.0).astype(np.uint8)
                elif used_blob_fallback or abs(grow - 1.0) >= 0.01:
                    resized_old = cv2.resize(
                        self._template,
                        (fresh_tpl.shape[1], fresh_tpl.shape[0]),
                        interpolation=cv2.INTER_LINEAR,
                    )
                    blended = (
                        (1.0 - blend) * resized_old.astype(np.float32)
                        + blend * fresh_tpl.astype(np.float32)
                    )
                    self._template = np.clip(blended, 0.0, 255.0).astype(np.uint8)
                    self._tpl_scale = fresh_scale

        eff_conf = max(0.25, min(0.95, float(self._meta.get("confidence", 0.5)) * score))
        return {
            "bbox": (nx1, ny1, nx2, ny2),
            "center": (new_cx, new_cy),
            "confidence": round(eff_conf, 4),
            "class": int(self._meta.get("class", 0)),
            "class_name": str(self._meta.get("class_name", "target")),
            "thermal_peak": 0.0,
            "local_contrast": 0.0,
            "zone": str(self._meta.get("zone", "outdoor")),
            "zone_source": str(self._meta.get("zone_source", "kamikaze_rgb_tracker")),
            "detector_source": "kamikaze_rgb_tracker",
            "track_score": round(score, 3),
            "point_lock": self._is_point_lock,
        }


@dataclass(frozen=True)
class AsyncYoloResult:
    """Latest completed detection packet emitted by AsyncYoloWorker."""

    seq: int
    frame_rgb: np.ndarray
    detections: List[Dict[str, Any]]
    capture_ts: float
    done_ts: float
    infer_ms: float


class AsyncYoloWorker:
    """Latest-frame-only background thread running YOLO without stalling the control loop."""

    def __init__(
        self,
        detect_fn: Callable[[np.ndarray], List[Dict[str, Any]]],
        min_interval_s: float = 0.0,
    ) -> None:
        self._detect_fn = detect_fn
        self.min_interval_s = max(0.0, float(min_interval_s))
        self._last_infer_start: float = -1e9
        self._cond = threading.Condition()
        self._stop = False
        self._pending_frame: Optional[np.ndarray] = None
        self._pending_ts: float = 0.0
        self._latest_result: Optional[AsyncYoloResult] = None
        self._last_consumed_seq: int = 0
        self._seq: int = 0
        self._thread = threading.Thread(
            target=self._worker_loop,
            daemon=True,
            name="async-kamikaze-yolo",
        )
        self._thread.start()

    def submit(self, frame_rgb: np.ndarray, capture_ts: Optional[float] = None) -> None:
        """Overwrite the single pending slot with the freshest frame (never queues stale frames)."""
        ts = time.perf_counter() if capture_ts is None else float(capture_ts)
        frame_copy = np.ascontiguousarray(frame_rgb)
        with self._cond:
            if self._stop:
                return
            self._pending_frame = frame_copy
            self._pending_ts = ts
            self._cond.notify()

    def poll_latest(self) -> Optional[AsyncYoloResult]:
        """Return the newest completed result if not yet consumed, else None."""
        with self._cond:
            res = self._latest_result
            if res is None or res.seq <= self._last_consumed_seq:
                return None
            self._last_consumed_seq = res.seq
            return res

    def peek_latest(self) -> Optional[AsyncYoloResult]:
        """Inspect most recent completed result without advancing consumption cursor."""
        with self._cond:
            return self._latest_result

    def clear(self) -> None:
        """Drop any queued frame and mark current results stale (e.g. on pause/drone switch)."""
        with self._cond:
            self._pending_frame = None
            self._latest_result = None
            self._last_consumed_seq = self._seq
            self._last_infer_start = -1e9

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._stop:
                    if self._pending_frame is None:
                        self._cond.wait(timeout=0.2)
                        continue
                    if self.min_interval_s > 0.0:
                        rem = self.min_interval_s - (time.perf_counter() - self._last_infer_start)
                        if rem > 0.0:
                            self._cond.wait(timeout=min(0.2, rem))
                            continue
                    break
                if self._stop:
                    return
                frame = self._pending_frame
                cap_ts = self._pending_ts
                self._pending_frame = None

            if frame is None:
                continue
            t0 = time.perf_counter()
            self._last_infer_start = t0
            try:
                dets = self._detect_fn(frame)
            except Exception:
                dets = []
            done_ts = time.perf_counter()
            infer_ms = (done_ts - t0) * 1000.0
            with self._cond:
                if self._stop:
                    return
                self._seq += 1
                self._latest_result = AsyncYoloResult(
                    seq=self._seq,
                    frame_rgb=frame,
                    detections=list(dets),
                    capture_ts=cap_ts,
                    done_ts=done_ts,
                    infer_ms=infer_ms,
                )

    def close(self) -> None:
        """Signal worker stop and wait briefly for clean thread shutdown."""
        with self._cond:
            self._stop = True
            self._pending_frame = None
            self._cond.notify_all()
        self._thread.join(timeout=1.5)
