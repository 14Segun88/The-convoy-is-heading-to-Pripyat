# -*- coding: utf-8 -*-
"""
6-DOF FPV Acro Quadrotor Physics & SO(3) Bearing-Only Vision+IMU Guidance (`fpv_acro_physics.py`):

Ported from Godot `DroneKamikaze` (`drone_kamikaze.gd`) + `ImuAcroGuidance` (`imu_guidance.py`)
into UE4 World Coordinates (`+X` North/Forward at yaw=0, `+Y` Right, `+Z` Up; distances in `cm`,
velocities in `m/s`), pure Python 3.7+ compatible (`math` only, zero external runtime dependencies).
"""

from __future__ import annotations

import math
from typing import Optional, Sequence, Tuple


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else float(val))


def _dot(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    ln = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if ln < 1e-8:
        return (1.0, 0.0, 0.0)
    inv = 1.0 / ln
    return (v[0] * inv, v[1] * inv, v[2] * inv)


def _sub(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Tuple[float, float, float], s: float) -> Tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _rot_axis(
    v: Tuple[float, float, float],
    axis: Tuple[float, float, float],
    angle_rad: float,
) -> Tuple[float, float, float]:
    if abs(angle_rad) < 1e-9:
        return v
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    k = _dot(axis, v) * (1.0 - c)
    cr = _cross(axis, v)
    return (
        v[0] * c + cr[0] * s + axis[0] * k,
        v[1] * c + cr[1] * s + axis[1] * k,
        v[2] * c + cr[2] * s + axis[2] * k,
    )


def basis_from_ue4_rpy(roll_deg: float, pitch_deg: float, yaw_deg: float) -> Tuple[
    Tuple[float, float, float],
    Tuple[float, float, float],
    Tuple[float, float, float],
]:
    """Construct orthonormal `(fwd, right, up)` basis vectors in UE4 world space."""
    cy, sy = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    cp, sp = math.cos(math.radians(pitch_deg)), math.sin(math.radians(pitch_deg))
    cr, sr = math.cos(math.radians(roll_deg)), math.sin(math.radians(roll_deg))

    fwd = (cy * cp, sy * cp, sp)
    right_lvl = (-sy, cy, 0.0)
    up_lvl = (-cy * sp, -sy * sp, cp)
    # Positive roll = right wing down (-up_lvl direction)
    right = _add(_scale(right_lvl, cr), _scale(up_lvl, -sr))
    up = _cross(fwd, right)
    return _norm(fwd), _norm(right), _norm(up)


def basis_to_ue4_rpy(
    fwd: Tuple[float, float, float],
    right: Tuple[float, float, float],
    up: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    """Convert orthonormal `(fwd, right, up)` into `(roll_deg, pitch_deg, yaw_deg)`."""
    fx, fy, fz = fwd
    horiz = math.hypot(fx, fy)
    pitch_deg = math.degrees(math.atan2(fz, max(1e-6, horiz)))
    yaw_deg = math.degrees(math.atan2(fy, fx))
    if horiz > 1e-4:
        right_lvl = (-fy / horiz, fx / horiz, 0.0)
    else:
        right_lvl = (0.0, 1.0, 0.0)
    up_lvl = _cross(fwd, right_lvl)
    roll_deg = math.degrees(math.atan2(-_dot(right, up_lvl), _dot(right, right_lvl)))
    return (roll_deg, pitch_deg, yaw_deg)


class FpvAcroQuadState:
    """True 6-DOF Betaflight-style FPV Acro quadrotor state in UE4 world cm & m/s."""

    def __init__(
        self,
        x_cm: float,
        y_cm: float,
        z_cm: float,
        yaw_deg: float = 0.0,
        pitch_deg: float = -12.0,
        init_speed_mps: float = 16.0,
        cam_tilt_deg: float = 20.0,
    ):
        self.x_cm = float(x_cm)
        self.y_cm = float(y_cm)
        self.z_cm = float(z_cm)

        self.max_thrust_accel = 26.0
        self.gravity_mps2 = 9.81
        self.linear_drag = 0.16
        self.quad_drag = 0.013
        self.max_pitch_dps = 180.0
        self.max_roll_dps = 220.0
        self.max_yaw_dps = 160.0
        self.rate_tau_s = 0.038
        self.cam_tilt_deg = float(cam_tilt_deg)

        self.fwd, self.right, self.up = basis_from_ue4_rpy(0.0, pitch_deg, yaw_deg)
        yr = math.radians(yaw_deg)
        self.vx_mps = math.cos(yr) * init_speed_mps
        self.vy_mps = math.sin(yr) * init_speed_mps
        self.vz_mps = 0.0

        self.pitch_dps = 0.0
        self.roll_dps = 0.0
        self.yaw_dps = 0.0
        self.flight_t = 0.0
        self.last_throttle = 0.46
        self.last_roll_deg = 0.0
        self.last_pitch_deg = float(pitch_deg)

    def speed_mps(self) -> float:
        return math.sqrt(self.vx_mps * self.vx_mps + self.vy_mps * self.vy_mps + self.vz_mps * self.vz_mps)

    def to_ue4_rotator(self) -> Tuple[float, float, float]:
        r, p, y = basis_to_ue4_rpy(self.fwd, self.right, self.up)
        self.last_roll_deg = r
        self.last_pitch_deg = p
        return (r, p, y)

    def camera_pose_cm(self):
        """Return `(cam_pos_cm, cam_rpy_deg, cam_fwd, cam_right, cam_up)` with +cam_tilt_deg nose-up mount."""
        tilt_rad = math.radians(self.cam_tilt_deg)
        c_fwd = _norm(_rot_axis(self.fwd, self.right, -tilt_rad))
        c_up = _norm(_cross(c_fwd, self.right))
        c_right = _norm(_cross(c_up, c_fwd))
        cam_pos = (
            self.x_cm + self.fwd[0] * 18.0 + self.up[0] * 5.0,
            self.y_cm + self.fwd[1] * 18.0 + self.up[1] * 5.0,
            self.z_cm + self.fwd[2] * 18.0 + self.up[2] * 5.0,
        )
        cam_rpy = basis_to_ue4_rpy(c_fwd, c_right, c_up)
        return cam_pos, cam_rpy, c_fwd, c_right, c_up

    def step(
        self,
        dt: float,
        throttle: float,
        pitch_rate: float,
        roll_rate: float,
        yaw_rate: float,
        wind_mps: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        jam_norm: float = 0.0,
    ) -> Tuple[float, float, float]:
        dt = max(0.001, min(0.05, float(dt)))
        self.flight_t += dt
        thr = _clamp(throttle, 0.05, 1.0)
        self.last_throttle = thr

        # Optional EW gyro interference wobble
        jam = _clamp(jam_norm, 0.0, 1.0)
        if jam > 0.12:
            roll_rate = _clamp(roll_rate + jam * 0.42 * math.sin(self.flight_t * 9.5), -1.0, 1.0)
            yaw_rate = _clamp(yaw_rate + jam * 0.35 * math.cos(self.flight_t * 7.2), -1.0, 1.0)

        # First-order Acro angular rate response (Betaflight inner PID loop)
        alpha = _clamp(dt / max(0.005, self.rate_tau_s), 0.0, 1.0)
        self.pitch_dps += (_clamp(pitch_rate, -1.0, 1.0) * self.max_pitch_dps - self.pitch_dps) * alpha
        self.roll_dps += (_clamp(roll_rate, -1.0, 1.0) * self.max_roll_dps - self.roll_dps) * alpha
        self.yaw_dps += (_clamp(yaw_rate, -1.0, 1.0) * self.max_yaw_dps - self.yaw_dps) * alpha

        # Rotate body basis (fwd, right, up):
        # pitch > 0 rotates fwd -> +up (axis = -right)
        # yaw   > 0 rotates fwd -> +right (axis = +up)
        # roll  > 0 rotates right -> -up (axis = -fwd)
        dp = math.radians(self.pitch_dps * dt)
        dy = math.radians(self.yaw_dps * dt)
        dr = math.radians(self.roll_dps * dt)

        fwd, right, up = self.fwd, self.right, self.up
        fwd = _rot_axis(fwd, right, -dp)
        up = _rot_axis(up, right, -dp)

        fwd = _rot_axis(fwd, up, dy)
        right = _rot_axis(right, up, dy)

        right = _rot_axis(right, fwd, -dr)
        up = _rot_axis(up, fwd, -dr)

        # Re-orthonormalize via Gram-Schmidt
        fwd = _norm(fwd)
        up = _norm(_sub(up, _scale(fwd, _dot(up, fwd))))
        right = _norm(_cross(up, fwd))
        up = _norm(_cross(fwd, right))
        self.fwd, self.right, self.up = fwd, right, up

        # Collective thrust along body +up minus gravity + aero drag
        thrust_a = thr * self.max_thrust_accel
        rel_vx = self.vx_mps - wind_mps[0]
        rel_vy = self.vy_mps - wind_mps[1]
        rel_vz = self.vz_mps - wind_mps[2]
        rel_spd = math.sqrt(rel_vx * rel_vx + rel_vy * rel_vy + rel_vz * rel_vz)
        drag_k = self.linear_drag + self.quad_drag * rel_spd

        ax = up[0] * thrust_a - rel_vx * drag_k
        ay = up[1] * thrust_a - rel_vy * drag_k
        az = up[2] * thrust_a - self.gravity_mps2 - rel_vz * drag_k

        self.vx_mps += ax * dt
        self.vy_mps += ay * dt
        self.vz_mps += az * dt

        spd = self.speed_mps()
        if spd > 32.0:
            s_k = 32.0 / spd
            self.vx_mps *= s_k
            self.vy_mps *= s_k
            self.vz_mps *= s_k

        self.x_cm += self.vx_mps * dt * 100.0
        self.y_cm += self.vy_mps * dt * 100.0
        self.z_cm += self.vz_mps * dt * 100.0
        return (self.x_cm, self.y_cm, self.z_cm)


class Ue4ImuAcroGuidance:
    """Closed-loop SO(3) Acro velocity-vector + Proportional Navigation controller."""

    def __init__(self, max_tilt_deg: float = 58.0):
        self.max_tilt_cos = math.cos(math.radians(float(max_tilt_deg)))
        self._prev_los: Optional[Tuple[float, float, float]] = None

    @staticmethod
    def project_world_to_cam(
        pt_cm: Sequence[float],
        cam_pos_cm: Sequence[float],
        cam_fwd: Tuple[float, float, float],
        cam_right: Tuple[float, float, float],
        cam_up: Tuple[float, float, float],
        vfov_deg: float = 78.0,
        aspect: float = 4.0 / 3.0,
    ) -> Optional[Tuple[float, float, float]]:
        rel = (float(pt_cm[0]) - float(cam_pos_cm[0]), float(pt_cm[1]) - float(cam_pos_cm[1]), float(pt_cm[2]) - float(cam_pos_cm[2]))
        zf = _dot(rel, cam_fwd)
        if zf < 15.0:
            return None
        xr = _dot(rel, cam_right)
        yu = _dot(rel, cam_up)
        tan_hv = math.tan(math.radians(0.5 * vfov_deg))
        tan_hh = tan_hv * aspect
        ex = (xr / zf) / max(1e-4, tan_hh)
        ey = -(yu / zf) / max(1e-4, tan_hv)
        if abs(ex) > 1.35 or abs(ey) > 1.35:
            return None
        dist_m = math.sqrt(rel[0] * rel[0] + rel[1] * rel[1] + rel[2] * rel[2]) / 100.0
        return (ex, ey, dist_m)

    @staticmethod
    def ray_from_cam_err(
        ex: float,
        ey: float,
        cam_fwd: Tuple[float, float, float],
        cam_right: Tuple[float, float, float],
        cam_up: Tuple[float, float, float],
        vfov_deg: float = 78.0,
        aspect: float = 4.0 / 3.0,
    ) -> Tuple[float, float, float]:
        tan_hv = math.tan(math.radians(0.5 * vfov_deg))
        tan_hh = tan_hv * aspect
        ray = _add(
            cam_fwd,
            _add(_scale(cam_right, float(ex) * tan_hh), _scale(cam_up, -float(ey) * tan_hv)),
        )
        return _norm(ray)

    def reset_los(self) -> None:
        self._prev_los = None

    def compute_controls(
        self,
        quad: FpvAcroQuadState,
        dt: float,
        target_waypoint_cm: Sequence[float],
        yolo_err_xy: Optional[Tuple[float, float]] = None,
        cruise_mps: float = 21.5,
        terminal: bool = False,
    ) -> Tuple[float, float, float, float]:
        dt = max(0.005, float(dt))
        vel = (quad.vx_mps, quad.vy_mps, quad.vz_mps)

        if yolo_err_xy is not None:
            _, _, c_fwd, c_right, c_up = quad.camera_pose_cm()
            u_los = self.ray_from_cam_err(yolo_err_xy[0], yolo_err_xy[1], c_fwd, c_right, c_up)
            # Estimate angular LOS rate (Proportional Navigation N=3.8)
            a_pn = (0.0, 0.0, 0.0)
            if self._prev_los is not None:
                dlos = _scale(_sub(u_los, self._prev_los), 1.0 / dt)
                omega_los = _cross(u_los, dlos)
                v_c = max(6.0, _dot(vel, u_los))
                a_pn = _scale(_cross(omega_los, u_los), 3.8 * v_c)
            self._prev_los = u_los
            spd_tgt = 25.5 if terminal else float(cruise_mps)
            v_des = _scale(u_los, spd_tgt)
            a_des = _add(_scale(_sub(v_des, vel), 3.1), a_pn)
            aim_dir = u_los
        else:
            self._prev_los = None
            dx = (float(target_waypoint_cm[0]) - quad.x_cm) / 100.0
            dy = (float(target_waypoint_cm[1]) - quad.y_cm) / 100.0
            dz = (float(target_waypoint_cm[2]) - quad.z_cm) / 100.0
            dist_m = max(0.1, math.sqrt(dx * dx + dy * dy + dz * dz))
            u_wp = (dx / dist_m, dy / dist_m, dz / dist_m)
            if terminal:
                spd_tgt = float(cruise_mps) + 2.5
            else:
                spd_tgt = min(float(cruise_mps), max(9.5, dist_m * 1.45)) if dist_m < 14.0 else float(cruise_mps)
            v_des = _scale(u_wp, spd_tgt)
            a_des = _scale(_sub(v_des, vel), 2.6)
            aim_dir = u_wp

        # Compensate gravity -> clamp upward thrust >= 2.0 m/s^2 & max tilt <= 58 deg
        # (So dive deceleration drops throttle cleanly instead of rocketing skyward at thr=1.0!)
        f_des = (a_des[0], a_des[1], a_des[2] + quad.gravity_mps2)
        az_safe = max(2.0, f_des[2])
        h_norm = math.hypot(f_des[0], f_des[1])
        max_h = az_safe * math.tan(math.radians(58.0))
        if h_norm > max_h and h_norm > 1e-6:
            sc = max_h / h_norm
            ax_s, ay_s = f_des[0] * sc, f_des[1] * sc
        else:
            ax_s, ay_s = f_des[0], f_des[1]

        thrust_acc = math.sqrt(ax_s * ax_s + ay_s * ay_s + az_safe * az_safe)
        throttle = _clamp(thrust_acc / max(1e-3, quad.max_thrust_accel), 0.08, 1.0)
        up_des = (ax_s / max(1e-6, thrust_acc), ay_s / max(1e-6, thrust_acc), az_safe / max(1e-6, thrust_acc))

        # Desired forward points toward horizontal aim direction, orthogonalized to up_des
        h_aim = (aim_dir[0], aim_dir[1], 0.0)
        if math.hypot(h_aim[0], h_aim[1]) < 0.05:
            h_aim = (quad.fwd[0], quad.fwd[1], 0.0)
        h_fwd = _norm(h_aim)
        right_des = _norm(_cross(up_des, h_fwd))
        fwd_des = _norm(_cross(right_des, up_des))

        # SO(3) rotation error vector + subtle angular rate damping
        e_rot_world = _scale(
            _add(_cross(quad.fwd, fwd_des), _add(_cross(quad.right, right_des), _cross(quad.up, up_des))),
            0.5,
        )
        des_pitch_dps = math.degrees(-4.6 * _dot(e_rot_world, quad.right)) - 0.08 * quad.pitch_dps
        des_roll_dps = math.degrees(-4.6 * _dot(e_rot_world, quad.fwd)) - 0.08 * quad.roll_dps
        des_yaw_dps = math.degrees(3.6 * _dot(e_rot_world, quad.up)) - 0.08 * quad.yaw_dps
        pitch_rate_cmd = _clamp(des_pitch_dps / quad.max_pitch_dps, -1.0, 1.0)
        roll_rate_cmd = _clamp(des_roll_dps / quad.max_roll_dps, -1.0, 1.0)
        yaw_rate_cmd = _clamp(des_yaw_dps / quad.max_yaw_dps, -1.0, 1.0)

        return (throttle, pitch_rate_cmd, roll_rate_cmd, yaw_rate_cmd)
