"""Gymnasium environment wrapper for the Godot 4 FPV Kamikaze Simulator (PPO / SB3 ready)."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

import gymnasium as gym
from gymnasium import spaces
import numpy as np

from .godot_bridge import DEFAULT_BRIDGE_HOST, DEFAULT_BRIDGE_PORT, GodotSimClient


class GodotKamikazeEnv(gym.Env):
    """6-DOF FPV Kamikaze Gymnasium environment backed by Godot 4 SimBridge.

    Observation (16-dim float32 vector):
      [rel_x/150, rel_y/50, rel_z/150, vx/30, vy/30, vz/30,
       pitch/90, roll/180, yaw/180, p_dps/200, r_dps/220, y_dps/180,
       cam_visible, cam_ex, cam_ey, dist/150]
    Action (4-dim float32 vector in [-1, 1]):
      [throttle_norm (-1..1 -> 0..1), pitch_rate, roll_rate, yaw_rate]
    """

    metadata = {"render_modes": ["human"]}

    def __init__(
        self,
        scenario: str = "single_boat",
        host: str = DEFAULT_BRIDGE_HOST,
        port: int = DEFAULT_BRIDGE_PORT,
        ticks_per_step: int = 2,
        client: Optional[GodotSimClient] = None,
    ) -> None:
        super().__init__()
        self.scenario = str(scenario)
        self.ticks_per_step = max(1, int(ticks_per_step))
        self._owns_client = client is None
        self.client = client or GodotSimClient(host=host, port=port)

        self.observation_space = spaces.Box(low=-5.0, high=5.0, shape=(16,), dtype=np.float32)
        self.action_space = spaces.Box(low=-1.0, high=1.0, shape=(4,), dtype=np.float32)

        self._prev_dist: Optional[float] = None
        self._last_state: Dict[str, Any] = {}

    def _pick_primary_target(self, state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        targets = [t for t in state.get("targets", []) if t.get("alive") and t.get("class_name") != "window_opening"]
        if not targets:
            return None
        targets.sort(key=lambda t: float(t.get("dist_from_kamikaze_m", 9999.0)))
        return targets[0]

    def _state_to_obs(self, state: Dict[str, Any]) -> Tuple[np.ndarray, float]:
        k = state.get("units", {}).get("kamikaze_1", {})
        pos = np.asarray(k.get("pos", [0.0, 20.0, 0.0]), dtype=np.float32)
        vel = np.asarray(k.get("vel", [0.0, 0.0, 0.0]), dtype=np.float32)
        rot = np.asarray(k.get("rot_deg", [0.0, 0.0, 0.0]), dtype=np.float32)
        ang = np.asarray(k.get("ang_vel_dps", [0.0, 0.0, 0.0]), dtype=np.float32)

        tgt = self._pick_primary_target(state)
        if tgt is not None:
            tpos = np.asarray(tgt["pos"], dtype=np.float32)
            rel = tpos - pos
            dist = float(np.linalg.norm(rel))
            cam = tgt.get("in_cam_kamikaze", {})
            vis = 1.0 if cam.get("visible") else 0.0
            ex, ey = cam.get("err_xy", [0.0, 0.0]) if vis > 0.5 else (0.0, 0.0)
        else:
            rel = np.zeros(3, dtype=np.float32)
            dist = 0.0
            vis, ex, ey = 0.0, 0.0, 0.0

        obs = np.array(
            [
                float(rel[0]) / 150.0,
                float(rel[1]) / 50.0,
                float(rel[2]) / 150.0,
                float(vel[0]) / 30.0,
                float(vel[1]) / 30.0,
                float(vel[2]) / 30.0,
                float(rot[0]) / 90.0,
                float(rot[1]) / 180.0,
                float(rot[2]) / 180.0,
                float(ang[0]) / 200.0,
                float(ang[1]) / 220.0,
                float(ang[2]) / 180.0,
                float(vis),
                float(ex),
                float(ey),
                float(dist) / 150.0,
            ],
            dtype=np.float32,
        )
        return np.clip(obs, -5.0, 5.0), dist

    def reset(
        self,
        *,
        seed: Optional[int] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        super().reset(seed=seed)
        scen = str((options or {}).get("scenario", self.scenario))
        state = self.client.reset(scenario=scen, seed=int(seed or 0), step_mode=True)
        self._last_state = state
        obs, dist = self._state_to_obs(state)
        self._prev_dist = dist
        return obs, {"state": state}

    def step(
        self,
        action: np.ndarray,
    ) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        act = np.clip(np.asarray(action, dtype=np.float32).reshape(4), -1.0, 1.0)
        throttle = 0.5 * (float(act[0]) + 1.0)
        state = self.client.step(
            units={
                "kamikaze_1": {
                    "throttle": throttle,
                    "pitch_rate": float(act[1]),
                    "roll_rate": float(act[2]),
                    "yaw_rate": float(act[3]),
                }
            },
            n_ticks=self.ticks_per_step,
        )
        self._last_state = state
        obs, dist = self._state_to_obs(state)

        # Dense shaping: reward closing distance + centered camera sight + huge bonus on direct hit
        progress = (self._prev_dist - dist) if self._prev_dist is not None else 0.0
        self._prev_dist = dist
        reward = 0.25 * progress - 0.02
        if obs[12] > 0.5:
            err_mag = float(np.hypot(obs[13], obs[14]))
            reward += 0.05 * max(0.0, 1.0 - err_mag)

        done = bool(state.get("done", False))
        hit = bool(state.get("hit", False))
        terminated = False
        truncated = False
        if done:
            if hit:
                reward += 100.0
                terminated = True
            elif str(state.get("fail_reason", "")) == "timeout":
                reward -= 15.0
                truncated = True
            else:
                reward -= 25.0
                terminated = True

        return obs, float(reward), terminated, truncated, {
            "hit": hit,
            "fail_reason": state.get("fail_reason", ""),
            "min_dist_m": state.get("min_dist_m", dist),
            "state": state,
        }

    def close(self) -> None:
        if self._owns_client:
            self.client.close()
