"""Closed-loop SO(3) Geometric & Bearing-Only Vision+IMU Acro Guidance for 6-DOF FPV Kamikaze."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Optional, Sequence, Tuple

import numpy as np


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, float(val)))


def _normalize(v: np.ndarray, eps: float = 1e-8) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n < eps:
        return np.array([0.0, 0.0, -1.0], dtype=np.float64)
    return v / n


def _rot_x(rad: float) -> np.ndarray:
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=np.float64)


def _rot_y(rad: float) -> np.ndarray:
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)


def _rot_z(rad: float) -> np.ndarray:
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def imu_euler_to_basis(pitch_deg: float, roll_deg: float, yaw_deg: float) -> np.ndarray:
    """Reconstruct Godot body-to-world 3x3 basis [right, up, back] from IMU Euler degrees.

    Conventions matching DroneKamikaze:
      - yaw_deg:   0 = North (-Z), +90 = East (+X)  -> rot_y(-yaw)
      - pitch_deg: + = nose UP                      -> rot_x(+pitch)
      - roll_deg:  + = right wing DOWN              -> rot_z(-roll)
    """
    return _rot_y(-math.radians(yaw_deg)) @ _rot_x(math.radians(pitch_deg)) @ _rot_z(-math.radians(roll_deg))


def compute_camera_ray_world(
    err_xy: Tuple[float, float],
    imu_rot_deg: Sequence[float],
    cam_tilt_deg: float = 20.0,
    vfov_deg: float = 78.0,
    aspect: float = 4.0 / 3.0,
) -> np.ndarray:
    """Convert normalized 2D image error (ex, ey) in [-1, 1] + IMU attitude into 3D world LOS unit ray.

    Requires ZERO target ground-truth 3D coordinates — pure bearing-only camera + IMU!
    """
    ex, ey = float(err_xy[0]), float(err_xy[1])
    tan_half_v = math.tan(math.radians(0.5 * float(vfov_deg)))
    tan_half_h = tan_half_v * float(aspect)
    # Camera frame in Godot: +X right, +Y up, -Z forward. Screen ey > 0 is DOWN (-Y in camera).
    ray_cam = _normalize(np.array([ex * tan_half_h, -ey * tan_half_v, -1.0], dtype=np.float64))
    # Camera is mounted tilted UP by +cam_tilt_deg around drone body +X
    ray_body = _rot_x(math.radians(float(cam_tilt_deg))) @ ray_cam
    r_body = imu_euler_to_basis(
        pitch_deg=float(imu_rot_deg[0]),
        roll_deg=float(imu_rot_deg[1]),
        yaw_deg=float(imu_rot_deg[2]),
    )
    return _normalize(r_body @ ray_body)


@dataclass
class AcroCommand:
    """Analog 4-axis FPV Acro control output for Godot DroneKamikaze."""

    throttle: float
    pitch_rate: float
    roll_rate: float
    yaw_rate: float
    mode: str = "pn_dive"
    dist_m: float = 0.0

    def to_bridge_dict(self) -> dict[str, float]:
        return {
            "throttle": round(float(self.throttle), 4),
            "pitch_rate": round(float(self.pitch_rate), 4),
            "roll_rate": round(float(self.roll_rate), 4),
            "yaw_rate": round(float(self.yaw_rate), 4),
        }


class ImuAcroGuidance:
    """Geometric SE(3)/SO(3) Acro velocity-vector + Proportional Navigation strike controller.

    Supports both:
      - `compute_3d_strike`: full 3D target position/velocity + IMU (ideal for oracle checks,
        swarm waypoint handoff from Princess, and two-stage window entry!).
      - `compute_bearing_strike`: bearing-only 2D camera bbox `(ex, ey)` + drone IMU (zero cheat!).
    """

    def __init__(
        self,
        max_thrust_accel: float = 24.0,
        gravity_mps2: float = 9.81,
        max_pitch_dps: float = 180.0,
        max_roll_dps: float = 220.0,
        max_yaw_dps: float = 160.0,
        cruise_speed_mps: float = 22.0,
        vel_gain: float = 2.6,
        att_gain: float = 4.6,
        yaw_gain: float = 3.2,
    ) -> None:
        self.max_thrust_accel = float(max_thrust_accel)
        self.gravity_mps2 = float(gravity_mps2)
        self.max_pitch_dps = float(max_pitch_dps)
        self.max_roll_dps = float(max_roll_dps)
        self.max_yaw_dps = float(max_yaw_dps)
        self.cruise_speed_mps = float(cruise_speed_mps)
        self.vel_gain = float(vel_gain)
        self.att_gain = float(att_gain)
        self.yaw_gain = float(yaw_gain)
        self._prev_los: Optional[np.ndarray] = None

    def reset(self) -> None:
        self._prev_los = None

    def _accel_and_yaw_to_acro(
        self,
        a_cmd: np.ndarray,
        desired_yaw_rad: float,
        imu_rot_deg: Sequence[float],
        ang_vel_dps: Optional[Sequence[float]] = None,
    ) -> Tuple[float, float, float, float]:
        """Map desired 3D thrust acceleration + heading yaw to normalized Acro rates via SO(3) error."""
        # Keep upward thrust component positive so quadrotor stays upright and controllable
        a_safe = a_cmd.copy()
        a_safe[1] = max(2.0, float(a_safe[1]))
        horiz_norm = math.hypot(float(a_safe[0]), float(a_safe[2]))
        # Cap total tilt angle to ~58 deg so drone never flips upside down during sharp dives
        max_horiz = float(a_safe[1]) * math.tan(math.radians(58.0))
        if horiz_norm > max_horiz and horiz_norm > 1e-6:
            scale = max_horiz / horiz_norm
            a_safe[0] *= scale
            a_safe[2] *= scale

        thrust_acc = float(np.linalg.norm(a_safe))
        throttle = _clamp(thrust_acc / max(1e-3, self.max_thrust_accel), 0.08, 1.0)
        b_y = a_safe / max(1e-6, thrust_acc)

        h_fwd = np.array([math.sin(desired_yaw_rad), 0.0, -math.cos(desired_yaw_rad)], dtype=np.float64)
        b_x = np.cross(h_fwd, b_y)
        if float(np.linalg.norm(b_x)) < 1e-4:
            b_x = np.array([math.cos(desired_yaw_rad), 0.0, math.sin(desired_yaw_rad)], dtype=np.float64)
        else:
            b_x = _normalize(b_x)
        b_z = _normalize(np.cross(b_x, b_y))
        r_des = np.column_stack((b_x, b_y, b_z))

        r_cur = imu_euler_to_basis(
            pitch_deg=float(imu_rot_deg[0]),
            roll_deg=float(imu_rot_deg[1]),
            yaw_deg=float(imu_rot_deg[2]),
        )
        r_err = r_cur.T @ r_des
        cos_ang = _clamp(0.5 * (float(np.trace(r_err)) - 1.0), -1.0, 1.0)
        angle = math.acos(cos_ang)
        if angle < 1e-5:
            theta_body = np.zeros(3, dtype=np.float64)
        elif abs(math.pi - angle) < 1e-3:
            theta_body = np.array([0.0, 0.0, angle], dtype=np.float64)
        else:
            vee = np.array(
                [
                    r_err[2, 1] - r_err[1, 2],
                    r_err[0, 2] - r_err[2, 0],
                    r_err[1, 0] - r_err[0, 1],
                ],
                dtype=np.float64,
            )
            theta_body = vee * (angle / (2.0 * math.sin(angle)))

        # Convert body-frame angle error (rad) to angular rate commands (deg/s) matching Godot signs:
        # +pitch_rate => +rot_x, +yaw_rate => -rot_y, +roll_rate => -rot_z
        des_pitch_dps = math.degrees(self.att_gain * float(theta_body[0]))
        des_yaw_dps = -math.degrees(self.yaw_gain * float(theta_body[1]))
        des_roll_dps = -math.degrees(self.att_gain * float(theta_body[2]))

        if ang_vel_dps is not None and len(ang_vel_dps) >= 3:
            # Subtle rate damping for rock-steady lock (ang_vel_dps = [pitch, roll, yaw])
            des_pitch_dps -= 0.08 * float(ang_vel_dps[0])
            des_roll_dps -= 0.08 * float(ang_vel_dps[1])
            des_yaw_dps -= 0.08 * float(ang_vel_dps[2])

        pitch_rate = _clamp(des_pitch_dps / self.max_pitch_dps, -1.0, 1.0)
        roll_rate = _clamp(des_roll_dps / self.max_roll_dps, -1.0, 1.0)
        yaw_rate = _clamp(des_yaw_dps / self.max_yaw_dps, -1.0, 1.0)
        return throttle, pitch_rate, roll_rate, yaw_rate

    def compute_3d_strike(
        self,
        drone_tel: Mapping[str, object],
        target_pos: Sequence[float],
        target_vel: Sequence[float] = (0.0, 0.0, 0.0),
        window_gate_pos: Optional[Sequence[float]] = None,
        speed_override_mps: Optional[float] = None,
    ) -> AcroCommand:
        """Compute exact 6-DOF Acro controls to intercept a 3D target (or pass through a window gate first)."""
        pos = np.asarray(drone_tel["pos"], dtype=np.float64)
        vel = np.asarray(drone_tel["vel"], dtype=np.float64)
        rot_deg = drone_tel["rot_deg"]
        ang_vel = drone_tel.get("ang_vel_dps")

        t_pos = np.asarray(target_pos, dtype=np.float64)
        t_vel = np.asarray(target_vel, dtype=np.float64)

        aim_pos = t_pos
        mode = "pn_3d_dive"
        des_speed = float(speed_override_mps) if speed_override_mps is not None else self.cruise_speed_mps

        # Two-stage corridor for indoor targets behind a building window (+Z approach)
        if window_gate_pos is not None:
            gate = np.asarray(window_gate_pos, dtype=np.float64)
            approach_pt = gate + np.array([0.0, 0.0, 12.0], dtype=np.float64)
            dz_to_gate = float(pos[2] - gate[2])
            lat_err = math.hypot(float(pos[0] - gate[0]), float(pos[1] - gate[1]))
            if dz_to_gate > 14.0 and lat_err > 1.8:
                aim_pos = approach_pt
                des_speed = min(des_speed, 14.0)
                mode = "window_align"
            elif dz_to_gate > 0.6:
                aim_pos = gate
                des_speed = min(des_speed, 13.0)
                mode = "window_entry"
            else:
                aim_pos = t_pos
                des_speed = min(des_speed, 12.0)
                mode = "indoor_strike"

        rel = aim_pos - pos
        dist = float(np.linalg.norm(rel))
        los = _normalize(rel)

        # Predictive lead for moving boats (bounded intercept time)
        closing = max(6.0, des_speed)
        t_go = min(3.5, dist / closing)
        lead_pos = aim_pos + t_vel * t_go
        lead_rel = lead_pos - pos
        lead_los = _normalize(lead_rel)

        # Keep slight altitude floor (> 2.2 m) while far out over water so dives never clip waves early
        v_des = lead_los * des_speed
        if mode == "pn_3d_dive" and dist > 28.0 and pos[1] < 4.5 and v_des[1] < 0.0:
            v_des[1] = max(v_des[1], 0.5)

        spd = float(np.linalg.norm(vel))
        drag_comp = vel * (0.16 + 0.014 * spd)
        a_cmd = self.vel_gain * (v_des - vel) + np.array([0.0, self.gravity_mps2, 0.0]) + drag_comp

        # Point nose along lead line-of-sight so FPV camera stays locked on target
        horiz_r = math.hypot(float(lead_rel[0]), float(lead_rel[2]))
        if horiz_r > 1.0:
            des_yaw = math.atan2(float(lead_rel[0]), -float(lead_rel[2]))
        else:
            des_yaw = math.radians(float(rot_deg[2]))  # type: ignore[index]

        thr, pr, rr, yr = self._accel_and_yaw_to_acro(
            a_cmd=a_cmd,
            desired_yaw_rad=des_yaw,
            imu_rot_deg=rot_deg,  # type: ignore[arg-type]
            ang_vel_dps=ang_vel,  # type: ignore[arg-type]
        )
        return AcroCommand(
            throttle=thr,
            pitch_rate=pr,
            roll_rate=rr,
            yaw_rate=yr,
            mode=mode,
            dist_m=round(dist, 2),
        )

    def compute_bearing_strike(
        self,
        drone_tel: Mapping[str, object],
        err_xy: Tuple[float, float],
        dt: float = 1.0 / 30.0,
        vfov_deg: float = 78.0,
        aspect: float = 4.0 / 3.0,
        speed_mps: Optional[float] = None,
    ) -> AcroCommand:
        """Pure Vision + IMU Proportional Navigation using ONLY 2D camera bbox center (ex, ey) and IMU!"""
        vel = np.asarray(drone_tel["vel"], dtype=np.float64)
        rot_deg = drone_tel["rot_deg"]
        ang_vel = drone_tel.get("ang_vel_dps")
        cam_tilt = float(drone_tel.get("cam_tilt_deg", 20.0))

        los = compute_camera_ray_world(
            err_xy=err_xy,
            imu_rot_deg=rot_deg,  # type: ignore[arg-type]
            cam_tilt_deg=cam_tilt,
            vfov_deg=vfov_deg,
            aspect=aspect,
        )

        # True 3D Proportional Navigation term (N=3.5) cancels moving-boat / crosswind LOS rotation!
        safe_dt = max(1e-3, float(dt))
        pn_acc = np.zeros(3, dtype=np.float64)
        if self._prev_los is not None:
            los_dot = (los - self._prev_los) / safe_dt
            # Limit noise spikes on LOS derivative
            los_dot_n = float(np.linalg.norm(los_dot))
            if los_dot_n > 1.8:
                los_dot = los_dot * (1.8 / los_dot_n)
            v_c = max(10.0, float(np.dot(vel, los)))
            pn_acc = 3.5 * v_c * los_dot
        self._prev_los = los.copy()

        des_speed = float(speed_mps) if speed_mps is not None else self.cruise_speed_mps
        v_des = los * des_speed
        spd = float(np.linalg.norm(vel))
        drag_comp = vel * (0.16 + 0.014 * spd)
        a_cmd = self.vel_gain * (v_des - vel) + pn_acc + np.array([0.0, self.gravity_mps2, 0.0]) + drag_comp

        horiz = math.hypot(float(los[0]), float(los[2]))
        if horiz > 0.12:
            des_yaw = math.atan2(float(los[0]), -float(los[2]))
        else:
            des_yaw = math.radians(float(rot_deg[2]))  # type: ignore[index]

        thr, pr, rr, yr = self._accel_and_yaw_to_acro(
            a_cmd=a_cmd,
            desired_yaw_rad=des_yaw,
            imu_rot_deg=rot_deg,  # type: ignore[arg-type]
            ang_vel_dps=ang_vel,  # type: ignore[arg-type]
        )
        return AcroCommand(
            throttle=thr,
            pitch_rate=pr,
            roll_rate=rr,
            yaw_rate=yr,
            mode="vision_imu_pn",
            dist_m=0.0,
        )
