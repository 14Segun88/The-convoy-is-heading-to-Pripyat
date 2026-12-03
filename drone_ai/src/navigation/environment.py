"""Gymnasium navigation environment and synthetic FPV flight simulator for Stage 1."""

from __future__ import annotations

import math
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import gymnasium as gym
from gymnasium import spaces
import numpy as np

from ..game_controller import GameController
from ..screen_capture import ScreenCapture
from ..utils.config import CaptureConfig, ControllerConfig, EnvConfig
from .localizer import DroneLocalizer
from .tactical_map import TacticalMap, TacticalTelemetry


class MockFlightSimulator:
    """Lightweight deterministic-seedable 3D synthetic FPV drone simulator."""

    def __init__(
        self,
        width: int = 84,
        height: int = 84,
        tactical_map: Optional[TacticalMap] = None,
    ) -> None:
        self.width = int(width)
        self.height = int(height)
        self.tactical_map = tactical_map
        self._rng = np.random.default_rng(0)
        self.obstacles: List[Tuple[float, float, float, float]] = []

        self.x = 0.0
        self.y = 0.0
        self.z = 35.0
        self.heading_deg = 0.0
        self.pitch = 0.0
        self.roll = 0.0
        self.min_x = -100.0
        self.max_x = 100.0
        self.min_y = -100.0
        self.max_y = 100.0
        self.max_z = 120.0

    def reset(self, seed: Optional[int] = None) -> np.ndarray:
        """Reset drone pose to map spawn and regenerate obstacle pillars clear of roads."""
        self._rng = np.random.default_rng(seed)

        if self.tactical_map is not None:
            self.min_x, self.max_x = 0.0, self.tactical_map.width_m
            self.min_y, self.max_y = 0.0, self.tactical_map.height_m
            self.max_z = 150.0
            self.x, self.y = self.tactical_map.spawn_point
            self.z = self.tactical_map.spawn_altitude_m
            self.heading_deg = self.tactical_map.spawn_heading_deg
        else:
            self.min_x, self.max_x = -100.0, 100.0
            self.min_y, self.max_y = -100.0, 100.0
            self.max_z = 100.0
            self.x, self.y, self.z = 0.0, 0.0, 15.0
            self.heading_deg = 0.0

        self.pitch = 0.0
        self.roll = 0.0

        self.obstacles = []
        attempts = 0
        while len(self.obstacles) < 12 and attempts < 400:
            attempts += 1
            ox = float(self._rng.uniform(self.min_x + 40.0, self.max_x - 40.0))
            oy = float(self._rng.uniform(self.min_y + 40.0, self.max_y - 40.0))
            if math.hypot(ox - self.x, oy - self.y) < 35.0:
                continue
            if self.tactical_map is not None:
                _, r_dist, on_road = self.tactical_map.nearest_road_info(ox, oy)
                if on_road or r_dist < 30.0:
                    continue
            rad = float(self._rng.uniform(8.0, 16.0)) if self.tactical_map else float(self._rng.uniform(2.5, 5.5))
            height = float(self._rng.uniform(35.0, 75.0))
            self.obstacles.append((ox, oy, rad, height))

        return self.render(damaged=False, crashed=False)

    def step(
        self,
        forward_pitch: float,
        right_roll: float,
        throttle: float,
        yaw_rate: float,
        dt: float = 0.05,
    ) -> Tuple[np.ndarray, float, bool, bool]:
        """Advance synthetic drone kinematics and render the resulting FPV observation."""
        self.heading_deg = (self.heading_deg + float(yaw_rate) * 75.0 * dt) % 360.0
        self.pitch = float(forward_pitch) * 0.4
        self.roll = float(right_roll) * 0.4

        fwd_speed = 18.0 * float(forward_pitch)
        lat_speed = 9.0 * float(right_roll)
        vert_speed = 6.0 * float(throttle)

        # Heading 0 deg = North (dy = -1), 90 deg = East (dx = +1)
        rad = math.radians(self.heading_deg)
        fwd_x = math.sin(rad)
        fwd_y = -math.cos(rad)
        right_x = math.cos(rad)
        right_y = math.sin(rad)

        dx = (fwd_speed * fwd_x + lat_speed * right_x) * dt
        dy = (fwd_speed * fwd_y + lat_speed * right_y) * dt
        dz = vert_speed * dt

        self.x += dx
        self.y += dy
        self.z += dz

        progress = (dx * fwd_x + dy * fwd_y) / max(18.0 * dt, 1e-6)
        crashed, min_clearance = self._check_collisions()
        damaged = (not crashed) and (min_clearance < 4.0)
        frame = self.render(damaged=damaged, crashed=crashed)
        return frame, float(progress), damaged, crashed

    def _check_collisions(self) -> Tuple[bool, float]:
        """Check map boundaries, ground/ceiling, and obstacle pillar collisions."""
        margin = 1.0
        min_clearance = min(
            self.z - 0.5,
            self.max_z - self.z,
            self.x - (self.min_x + margin),
            (self.max_x - margin) - self.x,
            self.y - (self.min_y + margin),
            (self.max_y - margin) - self.y,
        )
        if min_clearance <= 0.0:
            return True, 0.0

        for ox, oy, rad, height in self.obstacles:
            if self.z <= height:
                clearance = math.hypot(self.x - ox, self.y - oy) - rad
                min_clearance = min(min_clearance, clearance)
                if clearance <= 0.0:
                    return True, 0.0

        return False, float(min_clearance)

    def render(self, damaged: bool = False, crashed: bool = False) -> np.ndarray:
        """Render a synthetic snowy RGB uint8 first-person frame reflecting pose and obstacles."""
        if crashed:
            frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
            frame[:, :, 0] = 235
            frame[:, :, 1] = 20
            frame[:, :, 2] = 20
            return frame

        h, w = self.height, self.width
        u = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
        v = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]

        horizon_y = 0.48 + 0.30 * self.pitch + 0.22 * self.roll * u
        sky_mask = v < horizon_y

        # Overcast snowy coastal sky (R <= 175 so red crash detector never false-triggers)
        sky_r = np.clip(140.0 + 30.0 * (1.0 - v), 115, 175)
        sky_g = np.clip(152.0 + 30.0 * (1.0 - v), 125, 185)
        sky_b = np.clip(170.0 + 30.0 * (1.0 - v), 145, 205)

        # Snowy terrain + subtle road/water tonal variation for CNN motion cues
        stripe = 0.5 + 0.5 * np.sin((self.x * 0.18 + self.y * 0.18) + v * 16.0 + u * 6.0)
        on_road = False
        if self.tactical_map is not None:
            _, _, on_road = self.tactical_map.nearest_road_info(self.x, self.y)
        if on_road:
            gnd_r = 120.0 + 25.0 * stripe
            gnd_g = 122.0 + 24.0 * stripe
            gnd_b = 126.0 + 24.0 * stripe
        elif self.tactical_map is not None and self.x < 230.0:
            # Western coastal water tint
            gnd_r = 72.0 + 18.0 * stripe
            gnd_g = 112.0 + 22.0 * stripe
            gnd_b = 148.0 + 26.0 * stripe
        else:
            gnd_r = 148.0 + 22.0 * stripe
            gnd_g = 152.0 + 22.0 * stripe
            gnd_b = 158.0 + 22.0 * stripe

        frame_f = np.empty((h, w, 3), dtype=np.float32)
        frame_f[:, :, 0] = np.where(sky_mask, sky_r, gnd_r)
        frame_f[:, :, 1] = np.where(sky_mask, sky_g, gnd_g)
        frame_f[:, :, 2] = np.where(sky_mask, sky_b, gnd_b)

        # Project nearby obstacles into camera view using North=0 clockwise azimuth
        fov_half = 0.85
        heading_rad = math.radians(self.heading_deg)
        for ox, oy, rad, height in self.obstacles:
            dx = ox - self.x
            dy = oy - self.y
            dist = math.hypot(dx, dy)
            if dist < 1.0 or dist > 160.0:
                continue
            target_rad = math.atan2(dx, -dy)
            angle = (target_rad - heading_rad + math.pi) % (2.0 * math.pi) - math.pi
            if abs(angle) > fov_half:
                continue

            cx = int(((angle / fov_half) * 0.5 + 0.5) * w)
            half_px = max(2, int((rad / dist) * w * 0.6))
            x0 = max(0, cx - half_px)
            x1 = min(w, cx + half_px)
            top_rel = 0.48 - ((height - self.z) / max(dist * 1.4, 1.0))
            bot_rel = 0.48 + (self.z / max(dist * 1.4, 1.0))
            y0 = max(0, min(h - 1, int(top_rel * h)))
            y1 = max(y0 + 1, min(h, int(bot_rel * h)))
            shade = max(40, min(110, int(45 + dist * 0.35)))
            frame_f[y0:y1, x0:x1, 0] = shade
            frame_f[y0:y1, x0:x1, 1] = shade + 10
            frame_f[y0:y1, x0:x1, 2] = shade + 22

        if damaged:
            border = max(4, min(h, w) // 8)
            edge_mask = np.zeros((h, w), dtype=bool)
            edge_mask[:border, :] = True
            edge_mask[-border:, :] = True
            edge_mask[:, :border] = True
            edge_mask[:, -border:] = True
            frame_f[edge_mask, 0] = 225.0
            frame_f[edge_mask, 1] = 25.0
            frame_f[edge_mask, 2] = 25.0

        return np.clip(frame_f, 0, 255).astype(np.uint8)


class DroneNavigationEnv(gym.Env):
    """Gymnasium environment for Stage 1 autonomous drone navigation with tactical orientation."""

    metadata = {"render_modes": ["rgb_array"], "render_fps": 20}

    def __init__(
        self,
        env_config: Optional[EnvConfig] = None,
        capture_config: Optional[CaptureConfig] = None,
        controller_config: Optional[ControllerConfig] = None,
        mode: Optional[str] = None,
        render_mode: Optional[str] = None,
        screen_capture: Optional[ScreenCapture] = None,
        controller: Optional[GameController] = None,
        tactical_map: Optional[TacticalMap] = None,
    ) -> None:
        super().__init__()
        self.env_config = env_config or EnvConfig()
        self.capture_config = capture_config or CaptureConfig()
        self.controller_config = controller_config or ControllerConfig()
        self.mode = (mode or self.env_config.mode).lower()
        if self.mode not in ("live", "mock"):
            raise ValueError(f"Unsupported env mode: {self.mode!r}")

        self.render_mode = render_mode
        obs_h = int(self.env_config.obs_height)
        obs_w = int(self.env_config.obs_width)

        self.observation_space = spaces.Box(
            low=0,
            high=255,
            shape=(obs_h, obs_w, 3),
            dtype=np.uint8,
        )
        self.action_space = spaces.Box(
            low=-1.0,
            high=1.0,
            shape=(4,),
            dtype=np.float32,
        )

        if tactical_map is not None:
            self.tactical_map = tactical_map
        elif self.env_config.map_config_path and Path(self.env_config.map_config_path).exists():
            self.tactical_map = TacticalMap.from_yaml(self.env_config.map_config_path)
        else:
            self.tactical_map = TacticalMap.default_coastal_village()

        self.localizer = DroneLocalizer(
            bounds=(self.tactical_map.width_m, self.tactical_map.height_m),
            cruise_speed_mps=self.env_config.cruise_speed_mps,
            strafe_speed_mps=self.env_config.strafe_speed_mps,
            vertical_speed_mps=self.env_config.vertical_speed_mps,
            yaw_rate_dps=self.env_config.yaw_rate_dps,
        )

        self.simulator: Optional[MockFlightSimulator] = None
        self.screen_capture: Optional[ScreenCapture] = None

        if self.mode == "mock":
            self.simulator = MockFlightSimulator(
                width=obs_w,
                height=obs_h,
                tactical_map=self.tactical_map,
            )
            if controller is not None:
                self.controller = controller
            else:
                dry_cfg = ControllerConfig(
                    backend="dry_run",
                    smoothing_alpha=self.controller_config.smoothing_alpha,
                    deadzone=self.controller_config.deadzone,
                )
                self.controller = GameController(
                    config=dry_cfg,
                    enable_emergency_stop=False,
                )
        else:
            if screen_capture is not None:
                self.screen_capture = screen_capture
            else:
                self.screen_capture = ScreenCapture(
                    monitor_index=self.capture_config.monitor_index,
                    target_size=(obs_w, obs_h),
                    window_title_keywords=self.capture_config.window_title_keywords,
                    auto_detect_window=self.capture_config.auto_detect_window,
                    grayscale=False,
                    normalize=False,
                    roi=self.capture_config.roi,
                )
            self.controller = controller or GameController(
                config=self.controller_config,
                window_title_keywords=self.capture_config.window_title_keywords,
            )

        self.episode_step: int = 0
        self._prev_action: np.ndarray = np.zeros(4, dtype=np.float32)
        self._prev_frame: Optional[np.ndarray] = None
        self._last_frame: np.ndarray = np.zeros((obs_h, obs_w, 3), dtype=np.uint8)
        self._crash_streak: int = 0
        self._frozen_streak: int = 0
        self._last_telemetry: Optional[TacticalTelemetry] = None

    def compute_red_ratio(self, frame: np.ndarray) -> float:
        """Compute fraction of true-red pixels (excludes white/bright neutral skies)."""
        red_mask = (
            (frame[:, :, 0] > 180)
            & (frame[:, :, 1] < 80)
            & (frame[:, :, 2] < 80)
        )
        return float(np.mean(red_mask))

    def is_black_screen(self, frame: np.ndarray) -> bool:
        """Return True if mean frame brightness drops below black-screen threshold."""
        return float(np.mean(frame)) < self.env_config.black_brightness_threshold

    def is_static_noise(self, frame: np.ndarray) -> bool:
        """Return True if frame exhibits high spatial noise with very low color saturation."""
        gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
        hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
        gray_std = float(np.std(gray))
        sat_mean = float(np.mean(hsv[:, :, 1]))
        return (
            gray_std > self.env_config.static_noise_std_threshold
            and sat_mean < self.env_config.static_saturation_threshold
        )

    @staticmethod
    def compute_frame_diff(
        frame: np.ndarray,
        prev_frame: Optional[np.ndarray],
    ) -> float:
        """Return mean absolute pixel difference in [0, 255] against previous frame."""
        if prev_frame is None:
            return 0.0
        diff = np.abs(frame.astype(np.float32) - prev_frame.astype(np.float32))
        return float(np.mean(diff))

    @staticmethod
    def _telemetry_to_info(telemetry: Optional[TacticalTelemetry]) -> Dict[str, Any]:
        """Flatten TacticalTelemetry fields into step/reset info dictionary."""
        if telemetry is None:
            return {}
        return {
            "pos_xy": (telemetry.x, telemetry.y),
            "altitude_m": telemetry.z,
            "heading_deg": telemetry.heading_deg,
            "grid_cell": telemetry.grid_cell,
            "clock_str": telemetry.clock_str,
            "clock_angle_deg": telemetry.clock_angle_deg,
            "target_clock_str": telemetry.target_clock_str,
            "target_distance_m": telemetry.target_distance_m,
            "nearest_road": telemetry.nearest_road,
            "road_distance_m": telemetry.road_distance_m,
            "on_road": telemetry.on_road,
            "visited_cells": telemetry.visited_cells,
            "total_cells": telemetry.total_cells,
            "coverage_pct": telemetry.coverage_pct,
            "waypoints_reached": telemetry.waypoints_reached,
            "total_waypoints": telemetry.total_waypoints,
        }

    def get_tactical_snapshot(self) -> Optional[Tuple[TacticalMap, TacticalTelemetry]]:
        """Return current (TacticalMap, TacticalTelemetry) pair for live HUD rendering."""
        if self._last_telemetry is None:
            return None
        return self.tactical_map, self._last_telemetry

    def _run_auto_reset_sequence(self) -> None:
        """Execute optional configured reset keys between live episodes."""
        if not self.env_config.auto_reset_sequence:
            return
        for key in self.env_config.auto_reset_sequence:
            if self.controller.emergency_stopped:
                break
            self.controller.backend.press_button(
                key,
                duration=self.controller_config.key_hold_time,
            )
            time.sleep(0.15)

    def reset(
        self,
        *,
        seed: Optional[int] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        """Reset episode state, tactical map coverage, localizer, and controls."""
        super().reset(seed=seed)
        self.episode_step = 0
        self._prev_action = np.zeros(4, dtype=np.float32)
        self._prev_frame = None
        self._crash_streak = 0
        self._frozen_streak = 0
        self.controller.neutral()

        self.tactical_map.reset_session()
        sx, sy = self.tactical_map.spawn_point
        sz = self.tactical_map.spawn_altitude_m
        shdg = self.tactical_map.spawn_heading_deg
        pose = self.localizer.reset(sx, sy, sz, shdg)

        if self.mode == "mock":
            assert self.simulator is not None
            obs = self.simulator.reset(seed=seed)
            pose = self.localizer.set_pose(
                self.simulator.x,
                self.simulator.y,
                self.simulator.z,
                self.simulator.heading_deg,
            )
        else:
            self._run_auto_reset_sequence()
            if self.env_config.reset_wait_s > 0:
                time.sleep(self.env_config.reset_wait_s)
            assert self.screen_capture is not None
            obs = self.screen_capture.capture()

        telemetry, _, _ = self.tactical_map.update_pose(
            pose.x,
            pose.y,
            pose.z,
            pose.heading_deg,
        )
        self._last_telemetry = telemetry
        self._prev_frame = obs
        self._last_frame = obs

        info: Dict[str, Any] = {
            "mode": self.mode,
            "episode_step": 0,
            **self._telemetry_to_info(telemetry),
        }
        return obs, info

    def step(
        self,
        action: np.ndarray,
    ) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        """Apply flight action, update tactical pose, compute reward and termination."""
        if self.controller.emergency_stopped:
            self.controller.neutral()
            return (
                self._last_frame.copy(),
                0.0,
                False,
                True,
                {
                    "episode_step": self.episode_step,
                    "crashed": False,
                    "emergency_stopped": True,
                    **self._telemetry_to_info(self._last_telemetry),
                },
            )

        act = np.clip(np.asarray(action, dtype=np.float32), -1.0, 1.0)
        forward, right, up, yaw = (float(act[0]), float(act[1]), float(act[2]), float(act[3]))
        self.controller.move(forward, right, up, yaw)

        sim_damaged = False
        sim_crashed = False
        sim_progress = 0.0

        if self.mode == "mock":
            assert self.simulator is not None
            obs, sim_progress, sim_damaged, sim_crashed = self.simulator.step(
                forward,
                right,
                up,
                yaw,
                dt=self.env_config.step_interval_s,
            )
            pose = self.localizer.set_pose(
                self.simulator.x,
                self.simulator.y,
                self.simulator.z,
                self.simulator.heading_deg,
            )
        else:
            if self.env_config.step_interval_s > 0:
                time.sleep(self.env_config.step_interval_s)
            assert self.screen_capture is not None
            obs = self.screen_capture.capture()
            pose = self.localizer.update(
                forward,
                right,
                up,
                yaw,
                dt=max(self.env_config.step_interval_s, 0.05),
                frame_rgb=obs,
            )

        red_ratio = self.compute_red_ratio(obs)
        black = self.is_black_screen(obs)
        static = self.is_static_noise(obs)
        frame_diff = self.compute_frame_diff(obs, self._prev_frame)

        telemetry, is_new_cell, reached_wp = self.tactical_map.update_pose(
            pose.x,
            pose.y,
            pose.z,
            pose.heading_deg,
        )
        self._last_telemetry = telemetry

        visual_crash_frame = (
            red_ratio >= self.env_config.red_crash_threshold or black or static
        )
        self._crash_streak = self._crash_streak + 1 if visual_crash_frame else 0

        if self.mode == "live" and frame_diff < self.env_config.frozen_diff_threshold:
            self._frozen_streak += 1
        else:
            self._frozen_streak = 0

        self.episode_step += 1

        visual_crashed = self._crash_streak >= self.env_config.crash_consecutive_frames
        terminated = bool(sim_crashed or visual_crashed)
        frozen_truncated = (
            self.mode == "live"
            and self._frozen_streak >= self.env_config.frozen_consecutive_frames
        )
        truncated = bool(
            (self.episode_step >= self.env_config.max_steps) or frozen_truncated
        )

        # Reward shaping + tactical grid & road exploration bonuses
        reward = self.env_config.survival_reward - self.env_config.time_penalty
        if self.mode == "mock":
            reward += self.env_config.motion_reward_weight * sim_progress
            is_moving = sim_progress > 0.05
        else:
            reward += self.env_config.motion_reward_weight * min(frame_diff / 20.0, 1.0)
            is_moving = frame_diff >= self.env_config.frozen_diff_threshold

        if is_new_cell:
            reward += self.env_config.new_cell_reward
        if telemetry.on_road and is_moving:
            reward += self.env_config.road_corridor_reward
        if reached_wp is not None:
            reward += self.env_config.road_waypoint_reward

        smooth_pen = self.env_config.smoothness_penalty_weight * float(
            np.sum((act - self._prev_action) ** 2)
        )
        reward -= smooth_pen

        damaged = sim_damaged or (red_ratio >= self.env_config.red_damage_threshold)
        if damaged:
            reward -= self.env_config.damage_penalty
        if terminated:
            reward -= self.env_config.crash_penalty

        self._prev_action = act
        self._prev_frame = obs
        self._last_frame = obs

        info: Dict[str, Any] = {
            "episode_step": self.episode_step,
            "crashed": terminated,
            "damaged": bool(damaged),
            "frozen_truncated": bool(frozen_truncated),
            "emergency_stopped": False,
            "red_ratio": red_ratio,
            "frame_diff": frame_diff,
            "is_black": black,
            "is_static": static,
            "is_new_cell": is_new_cell,
            "reached_waypoint": reached_wp,
            **self._telemetry_to_info(telemetry),
        }
        return obs, float(reward), terminated, truncated, info

    def render(self) -> Optional[np.ndarray]:
        """Return last RGB observation when render_mode == 'rgb_array'."""
        if self.render_mode == "rgb_array":
            return self._last_frame.copy()
        return None

    def close(self) -> None:
        """Neutralize controller and release screen capture resources."""
        if getattr(self, "controller", None) is not None:
            self.controller.close()
        if getattr(self, "screen_capture", None) is not None:
            self.screen_capture.close()
