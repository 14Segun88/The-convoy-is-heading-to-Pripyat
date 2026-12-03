"""Unit tests for FPV Kamikaze Drone in-game Acro control-response calibration."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from src.control.acro_calibration import (
    FrameMotion,
    TrialSpec,
    analyze_trial,
    build_flow_mask,
    estimate_frame_motion,
    integrate_motion,
    summarize_calibration,
)


def test_estimate_frame_motion_translation_and_rotation_signs() -> None:
    """Verify LK+RANSAC motion estimation recovers exact normalized shift and CW rotation sign."""
    rng = np.random.default_rng(42)
    w, h = 640, 360
    img0 = rng.integers(35, 130, size=(h, w), dtype=np.uint8)
    for y in range(40, 240, 28):
        for x in range(90, 550, 36):
            cv2.rectangle(img0, (x, y), (x + 12, y + 10), 215, -1)
    mask = build_flow_mask(w, h)

    # Pure translation: scene shifts right +16 px (tx = +16/320 = +0.05) and down +9 px (ty = +9/180 = +0.05)
    m_shift = np.float32([[1.0, 0.0, 16.0], [0.0, 1.0, 9.0]])
    img_shifted = cv2.warpAffine(img0, m_shift, (w, h), borderMode=cv2.BORDER_REFLECT)
    mot = estimate_frame_motion(img0, img_shifted, mask=mask)
    assert mot.valid is True
    assert abs(mot.tx - 0.05) < 0.008
    assert abs(mot.ty - 0.05) < 0.008
    assert abs(mot.rot_deg) < 0.5

    # Pure CW rotation by +6 deg in image coords (getRotationMatrix2D uses +CCW -> -6 deg)
    # Camera rolled LEFT => integrate_motion records camera_roll = -rot_deg ≈ -6 deg
    m_rot = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), -6.0, 1.0)
    img_rot = cv2.warpAffine(img0, m_rot, (w, h), borderMode=cv2.BORDER_REFLECT)
    mot_r = estimate_frame_motion(img0, img_rot, mask=mask)
    assert mot_r.valid is True
    assert 4.8 <= mot_r.rot_deg <= 7.2


def test_analyze_trial_and_summarize_calibration_gain_deadzone_delay_and_coupling() -> None:
    """Verify drift removal, gain fitting, deadzone detection, delay, and yaw->roll coupling."""
    dt = 0.05  # 20 FPS capture
    times = np.arange(0.0, 14.0, dt, dtype=np.float64)
    n = len(times)

    # Constant background drift: ex drifts +0.02/s, ey drifts -0.01/s, roll drifts +0.5 deg/s
    d_ex = np.full(n, 0.02 * dt, dtype=np.float64)
    d_ey = np.full(n, -0.01 * dt, dtype=np.float64)
    d_rot = np.full(n, -0.5 * dt, dtype=np.float64)  # camera_roll = -rot

    # Define synthetic trials with known physics:
    # - mouse_dy: deadzone at <=6 px, gain = -0.005 ey/px (dy=+24 => ey=-0.12), delay=0.10s
    # - mouse_dx: gain = +0.25 roll_deg/px, delay=0.10s
    # - key_d / key_a: gain = -1.2 ex/s_hold, cross-coupling = -40 deg/s_hold (D rolls camera LEFT!)
    trials = [
        TrialSpec(block="pitch", channel="mouse_dy", magnitude=6.0, t_send=1.0),
        TrialSpec(block="pitch", channel="mouse_dy", magnitude=24.0, t_send=2.6),
        TrialSpec(block="pitch", channel="mouse_dy", magnitude=-24.0, t_send=4.2),
        TrialSpec(block="roll", channel="mouse_dx", magnitude=20.0, t_send=6.0),
        TrialSpec(block="roll", channel="mouse_dx", magnitude=-20.0, t_send=7.6),
        TrialSpec(block="yaw", channel="key_d", magnitude=0.20, t_send=9.4),
        TrialSpec(block="yaw", channel="key_a", magnitude=0.20, t_send=11.0),
    ]

    def _inject_step(arr: np.ndarray, t0: float, total_delta: float, delay: float = 0.10, dur: float = 0.15) -> None:
        idx = np.nonzero((times >= t0 + delay) & (times < t0 + delay + dur))[0]
        if len(idx):
            arr[idx] += total_delta / len(idx)

    # Inject responses (mouse_dy=6 is intentionally deadzoned -> 0 response)
    _inject_step(d_ey, 2.6, -0.005 * 24.0)
    _inject_step(d_ey, 4.2, -0.005 * (-24.0))
    _inject_step(d_rot, 6.0, -(0.25 * 20.0))     # camera_roll = +5.0 deg => image rot = -5.0 deg
    _inject_step(d_rot, 7.6, -(0.25 * (-20.0)))  # camera_roll = -5.0 deg
    _inject_step(d_ex, 9.4, -1.2 * 0.20)
    _inject_step(d_rot, 9.4, -(-40.0 * 0.20))    # D rolls camera LEFT (-8 deg) => image rot = +8 deg
    _inject_step(d_ex, 11.0, -1.2 * (-0.20))
    _inject_step(d_rot, 11.0, -(-40.0 * (-0.20)))

    motions = [
        FrameMotion(tx=float(d_ex[i]), ty=float(d_ey[i]), rot_deg=float(d_rot[i]), scale=1.0, inliers=40, valid=True)
        for i in range(n)
    ]
    t, ex, ey, roll, valid = integrate_motion(times, motions)
    results = [analyze_trial(s, t, ex, ey, roll, valid) for s in trials]
    summary = summarize_calibration(results)

    pitch = summary["pitch_mouse_dy"]
    assert pitch["valid_trials"] == 3
    assert pitch["significant_trials"] == 2
    assert pitch["deadzone_below"] == 6.0
    assert pitch["min_working_input"] == 24.0
    assert abs(float(pitch["gain"]) - (-0.005)) < 1e-4
    assert 0.08 <= float(pitch["delay_s_median"]) <= 0.25

    roll_s = summary["roll_mouse_dx"]
    assert abs(float(roll_s["gain"]) - 0.25) < 1e-2

    yaw_s = summary["yaw_keys_ad"]
    assert abs(float(yaw_s["gain"]) - (-1.2)) < 0.05
    assert abs(float(yaw_s["cross_roll_deg_per_s_hold"]) - (-40.0)) < 1.5


def test_calibrate_acro_cli_help() -> None:
    """Verify calibrate_acro_response.py --help executes cleanly."""
    script = Path(__file__).resolve().parents[1] / "calibrate_acro_response.py"
    proc = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0
    assert "--blocks" in proc.stdout
    assert "--spacing" in proc.stdout
