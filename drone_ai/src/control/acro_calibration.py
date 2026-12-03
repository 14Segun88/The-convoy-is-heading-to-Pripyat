"""System identification of FPV Kamikaze Drone control response from the FPV camera image.

Measures how the camera image reacts to known input impulses (mouse dy / dx, A / D key holds):
  - gain:        image error change per input unit (same normalization as the homing controller:
                 ex = dx_px / (W/2), ey = dy_px / (H/2))
  - deadzone:    smallest input that produces a measurable response
  - delay:       time until 50% of the final response is reached (includes capture latency)
  - persistence: residual turn rate after the impulse (>0 means the game keeps rotating = rate mode)

Sign conventions of the measured image motion (scene points, previous -> current frame):
  - tx > 0: scene moved RIGHT on screen  (a fixed target's ex increases)
  - ty > 0: scene moved DOWN on screen   (a fixed target's ey increases)
  - rot_deg > 0: image rotated CLOCKWISE on screen  => camera rolled LEFT (camera_roll = -rot_deg)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np


@dataclass
class FrameMotion:
    """Global image motion between two consecutive frames."""

    tx: float
    ty: float
    rot_deg: float
    scale: float
    inliers: int
    valid: bool


@dataclass
class TrialSpec:
    """One control impulse sent to the game."""

    block: str
    channel: str  # "mouse_dy" | "mouse_dx" | "key_d" | "key_a"
    magnitude: float  # px for mouse, seconds for keys (always positive)
    t_send: float = 0.0

    @property
    def signed_input(self) -> float:
        """Signed input: mouse px as sent; keys: +duration for D (yaw right), -duration for A."""
        if self.channel == "key_a":
            return -abs(self.magnitude)
        if self.channel == "key_d":
            return abs(self.magnitude)
        return float(self.magnitude)


@dataclass
class TrialResult:
    """Measured image response to one impulse (baseline drift removed)."""

    block: str
    channel: str
    signed_input: float
    t_send: float
    resp_ex: float
    resp_ey: float
    resp_roll_deg: float
    delay_s: Optional[float]
    persist_ex_per_s: float
    persist_ey_per_s: float
    persist_roll_dps: float
    noise_ex: float
    noise_ey: float
    noise_roll_deg: float
    frames_used: int
    valid: bool


def build_flow_mask(width: int, height: int) -> np.ndarray:
    """Mask of usable scene pixels: excludes 4:3 black bars, HUD text, crosshair, and drone props/arms."""
    mask = np.zeros((height, width), dtype=np.uint8)
    x1, x2 = int(0.11 * width), int(0.89 * width)
    y1, y2 = int(0.07 * height), int(0.70 * height)
    mask[y1:y2, x1:x2] = 255
    cx, cy = width // 2, height // 2
    hw, hh = max(10, int(0.035 * width)), max(8, int(0.045 * height))
    mask[cy - hh : cy + hh, cx - hw : cx + hw] = 0
    # Top-right speed readout and top-left status badge
    mask[: int(0.13 * height), int(0.72 * width) :] = 0
    mask[: int(0.12 * height), : int(0.30 * width)] = 0
    return mask


def estimate_frame_motion(
    prev_gray: np.ndarray,
    gray: np.ndarray,
    mask: Optional[np.ndarray] = None,
    min_inliers: int = 12,
) -> FrameMotion:
    """Estimate global similarity motion (translation at image center, rotation, scale) via LK + RANSAC."""
    h, w = int(gray.shape[0]), int(gray.shape[1])
    invalid = FrameMotion(0.0, 0.0, 0.0, 1.0, 0, False)
    pts0 = cv2.goodFeaturesToTrack(
        prev_gray, maxCorners=160, qualityLevel=0.01, minDistance=7, mask=mask, blockSize=7
    )
    if pts0 is None or len(pts0) < min_inliers:
        return invalid
    lk = dict(winSize=(21, 21), maxLevel=4, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    pts1, st1, _ = cv2.calcOpticalFlowPyrLK(prev_gray, gray, pts0, None, **lk)
    if pts1 is None:
        return invalid
    pts0_back, st2, _ = cv2.calcOpticalFlowPyrLK(gray, prev_gray, pts1, None, **lk)
    if pts0_back is None:
        return invalid
    fb_err = np.linalg.norm((pts0 - pts0_back).reshape(-1, 2), axis=1)
    good = (st1.reshape(-1) == 1) & (st2.reshape(-1) == 1) & (fb_err < 1.0)
    if int(good.sum()) < min_inliers:
        return invalid
    p0 = pts0.reshape(-1, 2)[good]
    p1 = pts1.reshape(-1, 2)[good]
    m, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=1.5, maxIters=800)
    if m is None or inl is None or int(inl.sum()) < min_inliers:
        return invalid
    c = np.array([0.5 * w, 0.5 * h], dtype=np.float64)
    c_new = m[:, :2] @ c + m[:, 2]
    shift = c_new - c
    rot = math.degrees(math.atan2(float(m[1, 0]), float(m[0, 0])))
    scale = math.hypot(float(m[0, 0]), float(m[1, 0]))
    return FrameMotion(
        tx=float(shift[0]) / (0.5 * w),
        ty=float(shift[1]) / (0.5 * h),
        rot_deg=rot,
        scale=scale,
        inliers=int(inl.sum()),
        valid=True,
    )


def integrate_motion(
    times: Sequence[float],
    motions: Sequence[FrameMotion],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Integrate per-frame motion into cumulative (ex, ey, camera_roll_deg) tracks; invalid frames add zero."""
    t = np.asarray(times, dtype=np.float64)
    ex = np.cumsum([m.tx if m.valid else 0.0 for m in motions])
    ey = np.cumsum([m.ty if m.valid else 0.0 for m in motions])
    roll = np.cumsum([-m.rot_deg if m.valid else 0.0 for m in motions])
    valid = np.asarray([m.valid for m in motions], dtype=bool)
    return t, ex, ey, roll, valid


def _fit_line(t: np.ndarray, v: np.ndarray) -> Tuple[float, float, float]:
    """Return (slope, intercept, residual_std) of least-squares line; slope=0 if too few points."""
    if len(t) < 3:
        return 0.0, float(v[-1]) if len(v) else 0.0, 0.0
    a = np.vstack([t, np.ones_like(t)]).T
    sol, *_ = np.linalg.lstsq(a, v, rcond=None)
    resid = v - (sol[0] * t + sol[1])
    return float(sol[0]), float(sol[1]), float(np.std(resid))


def analyze_trial(
    spec: TrialSpec,
    t: np.ndarray,
    ex: np.ndarray,
    ey: np.ndarray,
    roll: np.ndarray,
    valid: np.ndarray,
    pre_s: float = 0.40,
    post_s: float = 0.85,
    tail_s: float = 0.30,
) -> TrialResult:
    """Measure drift-corrected response of one impulse from cumulative motion tracks."""
    t0 = float(spec.t_send)
    pre = (t >= t0 - pre_s) & (t < t0)
    post = (t >= t0) & (t <= t0 + post_s)
    frames_used = int(post.sum())
    ok = int(pre.sum()) >= 3 and frames_used >= 4 and float(valid[post].mean() if frames_used else 0.0) >= 0.7

    responses = {}
    noises = {}
    persists = {}
    curves = {}
    for name, track in (("ex", ex), ("ey", ey), ("roll", roll)):
        slope, icpt, noise = _fit_line(t[pre], track[pre]) if int(pre.sum()) >= 3 else (0.0, 0.0, 0.0)
        base_at = (lambda tt, s=slope, b=icpt: s * tt + b) if int(pre.sum()) >= 3 else None
        if base_at is None or frames_used == 0:
            responses[name], noises[name], persists[name] = 0.0, 0.0, 0.0
            curves[name] = (np.zeros(0), np.zeros(0))
            continue
        tp = t[post]
        corrected = track[post] - base_at(tp)
        # Response = mean of the last tail window (robust to single-frame flow noise)
        tail = tp >= (t0 + post_s - tail_s)
        responses[name] = float(np.mean(corrected[tail])) if tail.any() else float(corrected[-1])
        noises[name] = noise
        tail_slope, _, _ = _fit_line(tp[tail], corrected[tail]) if int(tail.sum()) >= 3 else (0.0, 0.0, 0.0)
        persists[name] = tail_slope
        curves[name] = (tp, corrected)

    # Delay: first time the dominant axis reaches 50% of its final response
    dominant = max(("ex", "ey"), key=lambda k: abs(responses[k]))
    if spec.channel == "mouse_dx":
        dominant = "roll"
    delay: Optional[float] = None
    tp, cv = curves[dominant]
    final = responses[dominant]
    if len(tp) and abs(final) > 1e-9:
        reached = np.nonzero(np.abs(cv) >= 0.5 * abs(final))[0]
        if len(reached):
            delay = float(tp[reached[0]] - t0)

    return TrialResult(
        block=spec.block,
        channel=spec.channel,
        signed_input=spec.signed_input,
        t_send=t0,
        resp_ex=round(responses["ex"], 5),
        resp_ey=round(responses["ey"], 5),
        resp_roll_deg=round(responses["roll"], 3),
        delay_s=None if delay is None else round(delay, 3),
        persist_ex_per_s=round(persists["ex"], 5),
        persist_ey_per_s=round(persists["ey"], 5),
        persist_roll_dps=round(persists["roll"], 3),
        noise_ex=round(noises["ex"], 5),
        noise_ey=round(noises["ey"], 5),
        noise_roll_deg=round(noises["roll"], 3),
        frames_used=frames_used,
        valid=bool(ok),
    )


# Primary measured axis per input channel and unit label for the gain
_CHANNEL_AXES: Dict[str, Tuple[str, str]] = {
    "mouse_dy": ("resp_ey", "ey_per_px"),
    "mouse_dx": ("resp_roll_deg", "roll_deg_per_px"),
    "key_d": ("resp_ex", "ex_per_s_hold"),
    "key_a": ("resp_ex", "ex_per_s_hold"),
}


def _significant(r: TrialResult, axis: str) -> bool:
    val = abs(float(getattr(r, axis)))
    if axis == "resp_roll_deg":
        return val >= max(0.6, 4.0 * r.noise_roll_deg)
    noise = r.noise_ey if axis == "resp_ey" else r.noise_ex
    return val >= max(0.012, 4.0 * noise)


def summarize_calibration(results: Sequence[TrialResult]) -> Dict[str, object]:
    """Fit gain / deadzone / delay / persistence per control group from valid trial results."""
    groups = {
        "pitch_mouse_dy": [r for r in results if r.channel == "mouse_dy"],
        "roll_mouse_dx": [r for r in results if r.channel == "mouse_dx"],
        "yaw_keys_ad": [r for r in results if r.channel in ("key_a", "key_d")],
    }
    summary: Dict[str, object] = {}
    for gname, rows in groups.items():
        valid_rows = [r for r in rows if r.valid]
        if not rows:
            continue
        axis, unit = _CHANNEL_AXES[rows[0].channel]
        sig = [r for r in valid_rows if _significant(r, axis)]
        insig = [r for r in valid_rows if not _significant(r, axis)]
        gain = None
        if sig:
            x = np.array([r.signed_input for r in sig], dtype=np.float64)
            y = np.array([float(getattr(r, axis)) for r in sig], dtype=np.float64)
            denom = float(np.sum(x * x))
            gain = float(np.sum(x * y) / denom) if denom > 0 else None
        min_working = min((abs(r.signed_input) for r in sig), default=None)
        max_dead = max((abs(r.signed_input) for r in insig if min_working is None or abs(r.signed_input) < min_working), default=None)
        delays = [r.delay_s for r in sig if r.delay_s is not None]
        entry: Dict[str, object] = {
            "trials": len(rows),
            "valid_trials": len(valid_rows),
            "significant_trials": len(sig),
            "gain": None if gain is None else round(gain, 6),
            "gain_unit": unit,
            "deadzone_below": max_dead,
            "min_working_input": min_working,
            "delay_s_median": round(float(np.median(delays)), 3) if delays else None,
        }
        if gname == "pitch_mouse_dy":
            entry["persist_ey_per_s_median"] = _median_ratio(sig, "persist_ey_per_s", "resp_ey")
            entry["cross_roll_deg_per_px"] = _cross_gain(sig, "resp_roll_deg")
        elif gname == "roll_mouse_dx":
            entry["persist_roll_ratio_median"] = _median_ratio(sig, "persist_roll_dps", "resp_roll_deg")
            entry["cross_ex_per_px"] = _cross_gain(sig, "resp_ex")
        else:
            entry["persist_ex_ratio_median"] = _median_ratio(sig, "persist_ex_per_s", "resp_ex")
            entry["cross_roll_deg_per_s_hold"] = _cross_gain(sig, "resp_roll_deg")
        summary[gname] = entry
    return summary


def _median_ratio(rows: Sequence[TrialResult], num: str, den: str) -> Optional[float]:
    """Median of residual rate / response (1/s). ~0 => attitude step (stops), large => keeps rotating."""
    vals = [
        float(getattr(r, num)) / float(getattr(r, den))
        for r in rows
        if abs(float(getattr(r, den))) > 1e-6
    ]
    return round(float(np.median(vals)), 3) if vals else None


def _cross_gain(rows: Sequence[TrialResult], axis: str) -> Optional[float]:
    if not rows:
        return None
    x = np.array([r.signed_input for r in rows], dtype=np.float64)
    y = np.array([float(getattr(r, axis)) for r in rows], dtype=np.float64)
    denom = float(np.sum(x * x))
    return round(float(np.sum(x * y) / denom), 6) if denom > 0 else None


def result_to_dict(r: TrialResult) -> Dict[str, object]:
    return asdict(r)
