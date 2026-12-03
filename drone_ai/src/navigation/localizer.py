"""Hybrid drone pose estimation combining dead-reckoning, optical flow, and ORB anchors."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, Optional, Tuple

import cv2
import numpy as np


@dataclass
class VisualAnchor:
    """Registered visual landmark frame with known map coordinates."""

    name: str
    x: float
    y: float
    heading_deg: float
    descriptors: np.ndarray


@dataclass(frozen=True)
class DronePose:
    """Estimated 3D drone pose and horizontal speed in map coordinates."""

    x: float
    y: float
    z: float
    heading_deg: float
    speed_mps: float
    confidence: float


class DroneLocalizer:
    """Estimate drone map coordinates when the game exposes no direct telemetry API."""

    def __init__(
        self,
        bounds: Tuple[float, float] = (1000.0, 1000.0),
        cruise_speed_mps: float = 18.0,
        strafe_speed_mps: float = 9.0,
        vertical_speed_mps: float = 6.0,
        yaw_rate_dps: float = 75.0,
        min_anchor_matches: int = 12,
        orb_ratio: float = 0.75,
    ) -> None:
        self.bounds = (float(bounds[0]), float(bounds[1]))
        self.cruise_speed_mps = float(cruise_speed_mps)
        self.strafe_speed_mps = float(strafe_speed_mps)
        self.vertical_speed_mps = float(vertical_speed_mps)
        self.yaw_rate_dps = float(yaw_rate_dps)
        self.min_anchor_matches = int(min_anchor_matches)
        self.orb_ratio = float(orb_ratio)

        self.x: float = 0.0
        self.y: float = 0.0
        self.z: float = 35.0
        self.heading_deg: float = 0.0
        self.speed_mps: float = 0.0
        self.confidence: float = 1.0

        self._prev_gray: Optional[np.ndarray] = None
        self.anchors: Dict[str, VisualAnchor] = {}
        self._orb = None
        self._matcher = None

    def reset(
        self,
        x: float,
        y: float,
        z: float = 35.0,
        heading_deg: float = 0.0,
    ) -> DronePose:
        """Reset pose to known spawn coordinates and clear optical flow history."""
        self._prev_gray = None
        return self.set_pose(x, y, z, heading_deg, speed_mps=0.0, confidence=1.0)

    def set_pose(
        self,
        x: float,
        y: float,
        z: float,
        heading_deg: float,
        speed_mps: float = 0.0,
        confidence: float = 1.0,
    ) -> DronePose:
        """Directly synchronize pose from exact simulator or external anchor state."""
        self.x = max(0.0, min(self.bounds[0], float(x)))
        self.y = max(0.0, min(self.bounds[1], float(y)))
        self.z = max(0.5, min(150.0, float(z)))
        self.heading_deg = float(heading_deg) % 360.0
        self.speed_mps = float(speed_mps)
        self.confidence = float(confidence)
        return self.get_pose()

    def get_pose(self) -> DronePose:
        """Return current DronePose snapshot."""
        return DronePose(
            x=self.x,
            y=self.y,
            z=self.z,
            heading_deg=self.heading_deg,
            speed_mps=self.speed_mps,
            confidence=self.confidence,
        )

    def _ensure_orb(self) -> None:
        """Lazily initialize ORB detector and Hamming matcher only when anchors are used."""
        if self._orb is None:
            self._orb = cv2.ORB_create(nfeatures=250)
            self._matcher = cv2.BFMatcher(cv2.NORM_HAMMING)

    def register_anchor(
        self,
        name: str,
        image_rgb: np.ndarray,
        x: float,
        y: float,
        heading_deg: float = 0.0,
    ) -> bool:
        """Extract ORB descriptors from a reference screenshot for visual re-localization."""
        self._ensure_orb()
        gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
        _kps, desc = self._orb.detectAndCompute(gray, None)
        if desc is None or len(desc) < 2:
            return False
        self.anchors[name] = VisualAnchor(
            name=name,
            x=float(x),
            y=float(y),
            heading_deg=float(heading_deg) % 360.0,
            descriptors=desc,
        )
        return True

    def try_anchor_snap(self, frame_rgb: np.ndarray) -> Optional[Tuple[str, int]]:
        """Match current frame against registered ORB landmarks and gently correct pose."""
        if not self.anchors:
            return None
        self._ensure_orb()
        gray = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY)
        _kps, desc = self._orb.detectAndCompute(gray, None)
        if desc is None or len(desc) < 2:
            return None

        best_anchor: Optional[VisualAnchor] = None
        best_count = 0
        for anchor in self.anchors.values():
            matches = self._matcher.knnMatch(desc, anchor.descriptors, k=2)
            good = sum(
                1
                for pair in matches
                if len(pair) == 2 and pair[0].distance < self.orb_ratio * pair[1].distance
            )
            if good > best_count:
                best_count = good
                best_anchor = anchor

        if best_anchor is None or best_count < self.min_anchor_matches:
            return None

        # Blend estimated position smoothly toward matched visual landmark
        blend = 0.35
        self.x = max(0.0, min(self.bounds[0], (1.0 - blend) * self.x + blend * best_anchor.x))
        self.y = max(0.0, min(self.bounds[1], (1.0 - blend) * self.y + blend * best_anchor.y))
        self.confidence = min(1.0, 0.7 + 0.01 * best_count)
        return best_anchor.name, best_count

    def _estimate_optical_flow(self, frame_rgb: np.ndarray) -> Optional[Tuple[float, float]]:
        """Compute Farneback optical flow (magnitude, mean horizontal flow) at 64x64."""
        small = cv2.resize(frame_rgb, (64, 64), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        if self._prev_gray is None:
            self._prev_gray = gray
            return None

        flow = cv2.calcOpticalFlowFarneback(
            self._prev_gray,
            gray,
            None,
            pyr_scale=0.5,
            levels=2,
            winsize=11,
            iterations=2,
            poly_n=5,
            poly_sigma=1.1,
            flags=0,
        )
        self._prev_gray = gray
        mag = float(np.mean(np.hypot(flow[..., 0], flow[..., 1])))
        mean_dx = float(np.mean(flow[..., 0]))
        return mag, mean_dx

    def update(
        self,
        forward_pitch: float,
        right_roll: float,
        throttle: float,
        yaw_cmd: float,
        dt: float,
        frame_rgb: Optional[np.ndarray] = None,
    ) -> DronePose:
        """Integrate control commands, damped by optical flow and corrected by ORB anchors."""
        dt = max(0.0, float(dt))
        motion_gain = 1.0
        visual_yaw_delta = 0.0

        if frame_rgb is not None:
            flow_stats = self._estimate_optical_flow(frame_rgb)
            if flow_stats is not None:
                flow_mag, mean_dx = flow_stats
                if flow_mag < 0.08:
                    motion_gain = 0.15
                    self.confidence = max(0.3, self.confidence * 0.98)
                else:
                    motion_gain = min(1.3, 0.5 + flow_mag * 0.35)
                    self.confidence = min(0.95, max(0.5, self.confidence + 0.02))
                    visual_yaw_delta = max(-8.0, min(8.0, -mean_dx * 3.0))

        cmd_yaw_delta = float(yaw_cmd) * self.yaw_rate_dps * dt
        yaw_delta = (
            0.8 * cmd_yaw_delta + 0.2 * visual_yaw_delta
            if frame_rgb is not None
            else cmd_yaw_delta
        )
        self.heading_deg = (self.heading_deg + yaw_delta) % 360.0

        # Heading 0 deg = North (dy = -1), 90 deg = East (dx = +1)
        rad = math.radians(self.heading_deg)
        fwd_x = math.sin(rad)
        fwd_y = -math.cos(rad)
        right_x = math.cos(rad)
        right_y = math.sin(rad)

        vx = (
            float(forward_pitch) * self.cruise_speed_mps * fwd_x
            + float(right_roll) * self.strafe_speed_mps * right_x
        ) * motion_gain
        vy = (
            float(forward_pitch) * self.cruise_speed_mps * fwd_y
            + float(right_roll) * self.strafe_speed_mps * right_y
        ) * motion_gain
        vz = float(throttle) * self.vertical_speed_mps

        self.x = max(0.0, min(self.bounds[0], self.x + vx * dt))
        self.y = max(0.0, min(self.bounds[1], self.y + vy * dt))
        self.z = max(0.5, min(150.0, self.z + vz * dt))
        self.speed_mps = math.hypot(vx, vy)

        if frame_rgb is not None and self.anchors:
            self.try_anchor_snap(frame_rgb)

        return self.get_pose()
