"""Unit tests for DroneLocalizer dead-reckoning, optical flow damping, and ORB anchors."""

from __future__ import annotations

import numpy as np
import pytest

from src.navigation.localizer import DroneLocalizer


def _textured_frame(shift_x: int = 0) -> np.ndarray:
    """Generate a high-contrast synthetic RGB image with rich ORB/optical-flow corners."""
    rng = np.random.default_rng(123)
    base = rng.integers(30, 225, size=(120, 120), dtype=np.uint8)
    # Add deterministic squares for strong corner features
    for k in range(0, 100, 20):
        x = (k + shift_x) % 90
        base[k : k + 12, x : x + 12] = 250
        base[k + 4 : k + 8, x + 4 : x + 8] = 10
    return np.stack([base, base, base], axis=-1)


def test_dead_reckoning_heading_and_displacement() -> None:
    """Verify North=0 heading moves -y on forward pitch and turns clockwise on +yaw."""
    loc = DroneLocalizer(bounds=(1000.0, 1000.0), cruise_speed_mps=18.0, yaw_rate_dps=75.0)
    loc.reset(500.0, 500.0, 35.0, 0.0)

    pose1 = loc.update(1.0, 0.0, 0.0, 0.0, dt=1.0, frame_rgb=None)
    assert pose1.x == pytest.approx(500.0, abs=1e-4)
    assert pose1.y == pytest.approx(482.0, abs=1e-4)

    pose2 = loc.update(0.0, 0.0, 0.0, 1.0, dt=1.0, frame_rgb=None)
    assert pose2.heading_deg == pytest.approx(75.0, abs=1e-4)


def test_optical_flow_damps_static_frames() -> None:
    """Verify identical consecutive frames damp dead-reckoning displacement."""
    static_img = _textured_frame(shift_x=0)

    loc_static = DroneLocalizer(bounds=(1000.0, 1000.0), cruise_speed_mps=20.0)
    loc_static.reset(500.0, 500.0, 35.0, 0.0)
    loc_static.update(1.0, 0.0, 0.0, 0.0, dt=0.5, frame_rgb=static_img)
    p_static = loc_static.update(1.0, 0.0, 0.0, 0.0, dt=0.5, frame_rgb=static_img)

    loc_moving = DroneLocalizer(bounds=(1000.0, 1000.0), cruise_speed_mps=20.0)
    loc_moving.reset(500.0, 500.0, 35.0, 0.0)
    loc_moving.update(1.0, 0.0, 0.0, 0.0, dt=0.5, frame_rgb=_textured_frame(shift_x=0))
    p_moving = loc_moving.update(1.0, 0.0, 0.0, 0.0, dt=0.5, frame_rgb=_textured_frame(shift_x=18))

    dist_static = 500.0 - p_static.y
    dist_moving = 500.0 - p_moving.y
    assert dist_static < dist_moving


def test_orb_anchor_registration_and_snap_correction() -> None:
    """Verify registered ORB landmark pulls estimated pose toward anchor coordinates."""
    loc = DroneLocalizer(bounds=(1000.0, 1000.0), min_anchor_matches=10)
    anchor_img = _textured_frame(shift_x=0)
    ok = loc.register_anchor("junction_1200", anchor_img, x=500.0, y=240.0, heading_deg=0.0)
    assert ok is True

    loc.set_pose(420.0, 310.0, 35.0, 0.0)
    matched = loc.try_anchor_snap(anchor_img)
    assert matched is not None
    assert matched[0] == "junction_1200"
    assert loc.x > 420.0
    assert loc.y < 310.0
