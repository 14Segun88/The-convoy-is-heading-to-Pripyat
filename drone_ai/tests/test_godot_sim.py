"""Unit tests for Godot 4 bridge client, Gymnasium env, and SO(3) IMU-Acro guidance."""

from __future__ import annotations

import base64
import io
import math

import numpy as np
from PIL import Image

from src.sim.godot_bridge import decode_jpeg_b64
from src.sim.godot_env import GodotKamikazeEnv
from src.sim.imu_guidance import ImuAcroGuidance, compute_camera_ray_world, imu_euler_to_basis


def _step_mock_quad(
    pos: np.ndarray,
    vel: np.ndarray,
    basis: np.ndarray,
    ang_vel_dps: np.ndarray,
    throttle: float,
    pitch_rate: float,
    roll_rate: float,
    yaw_rate: float,
    dt: float = 1.0 / 60.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Exact Python mirror of Godot DroneKamikaze 6-DOF physics for deterministic unit testing."""
    alpha = min(1.0, dt / 0.035)
    target_w = np.array([pitch_rate * 180.0, roll_rate * 220.0, yaw_rate * 160.0], dtype=np.float64)
    ang_vel_dps = ang_vel_dps + alpha * (target_w - ang_vel_dps)

    # Apply local body rotations (+pitch around +X, -yaw around +Y, -roll around +Z)
    def _axis_angle(axis: np.ndarray, rad: float) -> np.ndarray:
        a = axis / max(1e-9, float(np.linalg.norm(axis)))
        c, s = math.cos(rad), math.sin(rad)
        ux, uy, uz = a
        k = np.array([[0.0, -uz, uy], [uz, 0.0, -ux], [-uy, ux, 0.0]], dtype=np.float64)
        return np.eye(3) * c + s * k + (1.0 - c) * np.outer(a, a)

    b = basis.copy()
    b = _axis_angle(b[:, 0], math.radians(ang_vel_dps[0] * dt)) @ b
    b = _axis_angle(b[:, 1], -math.radians(ang_vel_dps[2] * dt)) @ b
    b = _axis_angle(b[:, 2], -math.radians(ang_vel_dps[1] * dt)) @ b
    # Orthonormalize
    u, _, vt = np.linalg.svd(b)
    b = u @ vt

    thrust_acc = b[:, 1] * (throttle * 24.0)
    grav = np.array([0.0, -9.81, 0.0], dtype=np.float64)
    spd = float(np.linalg.norm(vel))
    drag = -vel * (0.16 + 0.014 * spd)
    vel = vel + (thrust_acc + grav + drag) * dt
    pos = pos + vel * dt
    return pos, vel, b, ang_vel_dps


def _basis_to_euler_deg(b: np.ndarray) -> list[float]:
    fwd = -b[:, 2]
    rgt = b[:, 0]
    upv = b[:, 1]
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, float(fwd[1])))))
    yaw = math.degrees(math.atan2(float(fwd[0]), float(-fwd[2])))
    roll = math.degrees(math.atan2(float(-rgt[1]), float(upv[1])))
    return [pitch, roll, yaw]


def test_camera_ray_world_and_euler_roundtrip() -> None:
    """Verify IMU Euler->basis roundtrip and bearing ray projection with +20 deg uptilt."""
    b = imu_euler_to_basis(pitch_deg=-20.0, roll_deg=0.0, yaw_deg=0.0)
    # Drone pitched nose-down -20 deg + camera tilted up +20 deg => crosshair looks dead level along -Z!
    ray = compute_camera_ray_world((0.0, 0.0), (-20.0, 0.0, 0.0), cam_tilt_deg=20.0)
    assert abs(float(ray[0])) < 1e-6
    assert abs(float(ray[1])) < 1e-6
    assert float(ray[2]) < -0.999

    # Target right of crosshair (ex > 0) produces ray pointing +X; below crosshair (ey > 0) points -Y
    ray_rb = compute_camera_ray_world((0.4, 0.4), (-20.0, 0.0, 0.0), cam_tilt_deg=20.0)
    assert float(ray_rb[0]) > 0.25
    assert float(ray_rb[1]) < -0.20

    # Roundtrip Euler consistency
    b2 = imu_euler_to_basis(pitch_deg=-15.0, roll_deg=22.0, yaw_deg=35.0)
    e2 = _basis_to_euler_deg(b2)
    assert abs(e2[0] - (-15.0)) < 1e-3
    assert abs(e2[1] - 22.0) < 1e-3
    assert abs(e2[2] - 35.0) < 1e-3


def test_imu_acro_guidance_hits_moving_boat_in_3d_and_bearing_only() -> None:
    """Verify both 3D PN and bearing-only Vision+IMU PN achieve direct hits (< 2m) on moving ships."""
    guidance = ImuAcroGuidance()

    for mode in ("3d", "bearing"):
        guidance.reset()
        pos = np.array([0.0, 26.0, 0.0], dtype=np.float64)
        vel = np.array([0.0, 0.0, -14.0], dtype=np.float64)
        basis = imu_euler_to_basis(-16.0, 0.0, 0.0)
        ang_vel = np.zeros(3, dtype=np.float64)
        boat_pos = np.array([22.0, 2.0, -105.0], dtype=np.float64)
        boat_vel = np.array([-2.5, 0.0, 0.5], dtype=np.float64)

        min_dist = 999.0
        for _step in range(480):
            boat_pos = boat_pos + boat_vel * (1.0 / 60.0)
            dist = float(np.linalg.norm(boat_pos - pos))
            min_dist = min(min_dist, dist)
            if dist <= 2.2:
                break
            tel = {
                "pos": pos.tolist(),
                "vel": vel.tolist(),
                "rot_deg": _basis_to_euler_deg(basis),
                "ang_vel_dps": ang_vel.tolist(),
                "cam_tilt_deg": 20.0,
            }
            if mode == "3d":
                cmd = guidance.compute_3d_strike(tel, boat_pos.tolist(), boat_vel.tolist())
            else:
                # Project boat into drone camera frame to get pure 2D (ex, ey)
                rel_body = basis.T @ (boat_pos - pos)
                c, s = math.cos(math.radians(-20.0)), math.sin(math.radians(-20.0))
                rc = np.array([rel_body[0], c * rel_body[1] - s * rel_body[2], s * rel_body[1] + c * rel_body[2]])
                tan_v = math.tan(math.radians(39.0))
                tan_h = tan_v * (4.0 / 3.0)
                ex = float(rc[0] / (max(0.5, -rc[2]) * tan_h))
                ey = float(-rc[1] / (max(0.5, -rc[2]) * tan_v))
                cmd = guidance.compute_bearing_strike(tel, (ex, ey), dt=1.0 / 60.0)

            pos, vel, basis, ang_vel = _step_mock_quad(
                pos, vel, basis, ang_vel, cmd.throttle, cmd.pitch_rate, cmd.roll_rate, cmd.yaw_rate
            )
        assert min_dist <= 2.2, f"mode={mode} failed to intercept moving boat (min_dist={min_dist:.2f}m)"


def test_godot_env_and_jpeg_decoder_with_mock_client() -> None:
    """Verify Gymnasium obs/reward shaping and JPEG frame decoding without launching Godot."""
    img = Image.fromarray(np.full((24, 32, 3), (20, 140, 220), dtype=np.uint8))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    decoded = decode_jpeg_b64(base64.b64encode(buf.getvalue()).decode("ascii"))
    assert decoded is not None and decoded.shape == (24, 32, 3)

    class _FakeClient:
        def __init__(self) -> None:
            self.n = 0

        def reset(self, **_kw):
            self.n = 0
            return self._make_state(dist=100.0, done=False, hit=False)

        def step(self, **_kw):
            self.n += 1
            if self.n >= 2:
                return self._make_state(dist=0.5, done=True, hit=True)
            return self._make_state(dist=85.0, done=False, hit=False)

        def close(self) -> None:
            pass

        def _make_state(self, dist: float, done: bool, hit: bool):
            return {
                "done": done,
                "hit": hit,
                "fail_reason": "hit" if hit else "",
                "min_dist_m": dist,
                "units": {
                    "kamikaze_1": {
                        "pos": [0.0, 20.0, 0.0],
                        "vel": [0.0, 0.0, -15.0],
                        "rot_deg": [-15.0, 0.0, 0.0],
                        "ang_vel_dps": [0.0, 0.0, 0.0],
                    }
                },
                "targets": [
                    {
                        "id": "boat_1",
                        "class_name": "boat",
                        "zone": "outdoor",
                        "alive": not hit,
                        "pos": [0.0, 2.0, -dist],
                        "dist_from_kamikaze_m": dist,
                        "in_cam_kamikaze": {"visible": True, "err_xy": [0.05, -0.02]},
                    }
                ],
            }

    env = GodotKamikazeEnv(client=_FakeClient())  # type: ignore[arg-type]
    obs, _ = env.reset(seed=7)
    assert obs.shape == (16,) and obs.dtype == np.float32
    obs1, r1, term1, trunc1, _ = env.step(np.array([0.2, 0.0, 0.0, 0.0], dtype=np.float32))
    assert obs1.shape == (16,) and r1 > 2.0 and not term1 and not trunc1
    _, r2, term2, _, info2 = env.step(np.array([0.2, 0.0, 0.0, 0.0], dtype=np.float32))
    assert term2 is True and info2["hit"] is True and r2 > 100.0
