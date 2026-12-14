"""Unified CLI for Thermal Recon -> Target Queue (Outdoor/Indoor) -> Kamikaze Homing."""

from __future__ import annotations

import argparse
from collections import deque
import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import sys
import threading
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import cv2
import numpy as np
from PIL import Image
from rich.console import Console
from rich.table import Table

from src.control.autonomous_mission import (
    DISTRICT_DEFAULT_BEARING_DEG,
    SECTOR_BEARING_DEG,
    AutonomousMissionController,
    compute_target_district_address,
    estimate_horizon_roll_deg,
    estimate_horizon_y_norm,
    load_next_mission_directive,
)
from src.control.recon_patrol import SmartReconController
from src.control.visual_homing import KamikazeHomingController
from src.control.visual_tracker import (
    AsyncYoloWorker,
    RollMotionEstimate,
    VisualRollEstimator,
    VisualTargetTracker,
)
from src.detection.clock_sectors import ClockSectorReport, analyze_clock_sectors
from src.detection.kamikaze_dataset import (
    PORT_DISTRICT_CLASSES,
    crop_kamikaze_4x3,
    is_kamikaze_fpv_frame,
    kamikaze_fpv_stats,
)
from src.detection.thermal_dataset_collector import ThermalSampleCollector
from src.detection.thermal_detector import (
    ThermalTargetDetector,
    ThermalTemporalFilter,
    _roi_pixel_bounds,
    is_thermal_frame,
    render_thermal_recon_hud,
)
from src.detection.yolo_trainer import TargetDetector
from src.game_controller import GameController, _is_game_window_focused
from src.navigation.tactical_map import TacticalMap
from src.screen_capture import ScreenCapture
from src.swarm.mission_coordinator import ReconKamikazeCoordinator
from src.utils.config import PROJECT_ROOT, ControllerConfig
from src.utils.flight_blackbox import KamikazeFlightBlackBox
from src.utils.recon_feedback import ReconConsoleProgress, SoundNotifier


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for thermal image test, live recon, or Kamikaze homing."""
    parser = argparse.ArgumentParser(
        description="Thermal Recon (Outdoor/Indoor) and Kamikaze Visual Homing CLI."
    )
    parser.add_argument(
        "--mode",
        choices=("image", "recon", "kamikaze"),
        default="image",
        help="Execution mode: single thermal image test, live recon, or Kamikaze homing.",
    )
    parser.add_argument("--image", type=str, default=None, help="Input image path for --mode image.")
    parser.add_argument(
        "--weights",
        type=str,
        default=None,
        help="Optional YOLO .pt weights to detect soldiers and/or buildings.",
    )
    parser.add_argument(
        "--yolo-conf",
        type=float,
        default=0.35,
        help="Confidence threshold for YOLO --weights detections (default: 0.35).",
    )
    parser.add_argument(
        "--yolo-imgsz",
        type=int,
        default=416,
        help="YOLO inference image size in --kamikaze-rgb mode (default: 416).",
    )
    parser.add_argument(
        "--yolo-max-hz",
        type=float,
        default=4.5,
        help="Maximum AsyncYoloWorker inference rate in Hz in --kamikaze-rgb mode (0 disables throttling, default: 4.5).",
    )
    parser.add_argument(
        "--sync-yolo",
        action="store_true",
        help="Run YOLO synchronously in --kamikaze-rgb instead of async background worker + visual tracker.",
    )
    parser.add_argument(
        "--no-roll-stabilize",
        action="store_true",
        help="Disable optical-flow closed-loop wings-level roll stabilization in --kamikaze-rgb mode.",
    )
    parser.add_argument(
        "--no-point-lock",
        action="store_true",
        help="Disable crosshair Point-and-Lock fallback when pressing --engage-key in --kamikaze-rgb mode.",
    )
    parser.add_argument(
        "--yolo-only",
        action="store_true",
        help="Use only trained YOLO soldier detections without thermal fallback (requires --weights).",
    )
    parser.add_argument(
        "--policy",
        type=str,
        default=None,
        help="Optional SB3 BC/PPO .zip policy for autonomous flight in --mode recon or --mode kamikaze.",
    )
    parser.add_argument(
        "--kamikaze-rgb",
        action="store_true",
        help="Color RGB FPV camera mode for Kamikaze drone (pauses on thermal Recon view).",
    )
    parser.add_argument(
        "--patrol",
        action="store_true",
        help="Enable smart patrol + white-target hover/zoom inspection in --mode recon.",
    )
    parser.add_argument(
        "--patrol-pattern",
        choices=("turret", "orbit", "snake", "level_360"),
        default="turret",
        help="Patrol geometry: hover-scan turret ('секундная стрелка'), horizontal 360 ('level_360'), village orbit, or wide snake (default: turret).",
    )
    parser.add_argument(
        "--target-goal",
        type=int,
        default=4,
        help="Target confirmation goal for turret mode before stopping cleanly (default: 4).",
    )
    parser.add_argument(
        "--wheel-down-sign",
        type=int,
        choices=(-1, 1),
        default=1,
        help="Mouse wheel notch sign that tilts gimbal down (+1 or -1; auto-calibrated on first lock, default: 1).",
    )
    parser.add_argument(
        "--roi",
        nargs=4,
        type=float,
        default=None,
        metavar=("X1", "Y1", "X2", "Y2"),
        help="Optional normalized detection ROI [0..1] focusing practice/recon on a sub-region (e.g. 0.15 0.12 0.78 0.82).",
    )
    parser.add_argument(
        "--practice-rounds",
        type=int,
        default=1,
        help="Practice rounds in turret mode (0 = loop until F12/Q, default: 1).",
    )
    parser.add_argument(
        "--stationary-roi",
        action="store_true",
        help="Keep turret facing the current ROI sector between confirmations instead of spinning 360 deg.",
    )
    parser.add_argument(
        "--calibration-path",
        type=str,
        default=str(PROJECT_ROOT / "data" / "models" / "turret_calibration.json"),
        help="JSON path for saving/loading learned mouse-X gain and wheel polarity.",
    )
    parser.add_argument(
        "--collect-dataset",
        type=str,
        default=None,
        help="Optional directory to save self-labeled raw wide/zoom YOLO thermal frames during practice.",
    )
    parser.add_argument(
        "--no-sound",
        action="store_true",
        help="Disable audio alert beeps when targets are detected or confirmed.",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Disable Rich live console progress bar.",
    )
    parser.add_argument(
        "--sector-sweep",
        action="store_true",
        help="Sweep front hemisphere (9h <-> 12h <-> 2h + 6h vertical nod) instead of full 360 spin.",
    )
    parser.add_argument(
        "--long-range",
        action="store_true",
        help="Enable higher thermal sensitivity for distant targets (overview/window shots).",
    )
    parser.add_argument(
        "--circle-px",
        type=float,
        default=2400.0,
        help="Total horizontal mouse X pixels for one 360-deg sweep in level_360 mode (default: 2400.0).",
    )
    parser.add_argument(
        "--pan-step-px",
        type=float,
        default=42.0,
        help="Horizontal pan step pixels between settle stops in level_360 mode (default: 42.0).",
    )
    parser.add_argument(
        "--pan-rate",
        type=float,
        default=0.14,
        help="Normalized mouse-X pan speed in level_360 mode (default: 0.14).",
    )
    parser.add_argument(
        "--settle-seconds",
        type=float,
        default=0.22,
        help="Still capture pause per stop in level_360 mode (default: 0.22).",
    )
    parser.add_argument(
        "--start-deg",
        type=float,
        default=90.0,
        help="Reference start heading in degrees for level_360 sweep (default: 90.0).",
    )
    parser.add_argument(
        "--floor-tag",
        type=str,
        default="floor",
        help="Dataset label tag for level_360 captures (e.g. f2_mid, f3_far).",
    )
    parser.add_argument(
        "--approach-seconds",
        type=float,
        default=3.5,
        help="Initial forward W approach duration before orbiting village (default: 3.5).",
    )
    parser.add_argument(
        "--orbit-turn",
        type=float,
        default=-0.18,
        help="Inward mouse turn rate during village orbit (default: -0.18).",
    )
    parser.add_argument(
        "--leg-seconds",
        type=float,
        default=6.0,
        help="Forward cruise duration per lawnmower patrol leg in seconds (default: 6.0).",
    )
    parser.add_argument(
        "--zoom-in-key",
        type=str,
        default="e",
        help="Key for optical zoom-in during target inspection (default: e).",
    )
    parser.add_argument(
        "--zoom-out-key",
        type=str,
        default="q",
        help="Key for optical zoom-out after target inspection (default: q).",
    )
    parser.add_argument(
        "--allow-non-thermal",
        action="store_true",
        help="Allow detection even when captured frame is not monochrome thermal.",
    )
    parser.add_argument(
        "--map",
        type=str,
        default=str(PROJECT_ROOT / "configs" / "maps" / "coastal_village.yaml"),
        help="TacticalMap YAML config for --mode recon.",
    )
    parser.add_argument(
        "--zone",
        choices=("all", "outdoor", "indoor"),
        default="all",
        help="Preferred target zone filter in --mode kamikaze (default: all).",
    )
    parser.add_argument(
        "--backend",
        choices=("keyboard_mouse", "gamepad", "dry_run"),
        default="keyboard_mouse",
        help="Control backend when --live-control is active (default: keyboard_mouse).",
    )
    parser.add_argument(
        "--live-control",
        action="store_true",
        help="Enable real flight control output in --mode kamikaze (otherwise safe dry-run).",
    )
    parser.add_argument(
        "--mouse-sens",
        type=float,
        default=110.0,
        help="Relative mouse delta scale per unit action in keyboard_mouse backend (default: 110.0).",
    )
    parser.add_argument("--size", type=int, nargs=2, default=[960, 540], metavar=("W", "H"))
    parser.add_argument("--monitor", type=int, default=1, help="Fallback monitor index.")
    parser.add_argument("--max-frames", type=int, default=None, help="Optional frame limit.")
    parser.add_argument("--no-window", action="store_true", help="Disable OpenCV preview window.")
    parser.add_argument(
        "--hud-topmost",
        action="store_true",
        help="Keep the OpenCV HUD preview window always on top (excluded from capture).",
    )
    parser.add_argument(
        "--hud-size",
        type=int,
        nargs=2,
        default=None,
        metavar=("W", "H"),
        help="Optional initial resizable HUD window dimensions in pixels (e.g. 640 360).",
    )
    parser.add_argument(
        "--hud-pos",
        type=int,
        nargs=2,
        default=None,
        metavar=("X", "Y"),
        help="Optional initial HUD window screen coordinates (X Y).",
    )
    parser.add_argument(
        "--hud-click-through",
        action="store_true",
        help="Make HUD window mouse click-through (enabled automatically with --live-control --hud-topmost).",
    )
    parser.add_argument(
        "--bc-fps",
        type=float,
        default=4.0,
        help="Sampling cadence in Hz for --policy BC inference in --kamikaze-rgb mode (default: 4.0).",
    )
    parser.add_argument(
        "--engage-key",
        type=str,
        default=None,
        help="Optional toggle hotkey (e.g. f6) starting live Kamikaze control in standby until pressed.",
    )
    parser.add_argument(
        "--w-pwm-duty",
        type=float,
        default=None,
        help="Optional fixed W-key throttle PWM duty [0.0..1.0] for controlled vertical experiments (default: None/disabled).",
    )
    parser.add_argument(
        "--w-pwm-period",
        type=float,
        default=0.20,
        help="PWM cycle period in seconds when --w-pwm-duty or --w-pwm-auto is set (clamped to [0.08, 0.50], default: 0.20).",
    )
    parser.add_argument(
        "--w-pwm-auto",
        action="store_true",
        help="Enable closed-loop proportional W-key PWM throttle around --w-pwm-base [0.60..1.00] in --kamikaze-rgb keyboard_mouse mode.",
    )
    parser.add_argument(
        "--w-pwm-base",
        type=float,
        default=0.85,
        help="Baseline W-key PWM duty when --w-pwm-auto is enabled (clamped to [0.60, 0.98], default: 0.85).",
    )
    parser.add_argument(
        "--w-pwm-indoor-base",
        type=float,
        default=0.72,
        help="Baseline W-key PWM duty for indoor/window targets when --w-pwm-auto is enabled (clamped to [0.55, 0.90], default: 0.72).",
    )
    parser.add_argument(
        "--ignore-boats",
        action="store_true",
        help="Ignore YOLO boat detections in --kamikaze-rgb mode to prioritize soldiers, vehicles, and window openings.",
    )
    parser.add_argument(
        "--max-engage-seconds",
        type=float,
        default=0.0,
        help="Optional automatic safety disengage timeout per engagement in seconds (0.0 disables).",
    )
    parser.add_argument(
        "--experiment-tag",
        type=str,
        default="",
        help="Optional experiment tag recorded into black-box summary metadata.",
    )
    parser.add_argument(
        "--auto-mission",
        action="store_true",
        help="Autonomous spawn-to-port transit + YOLO auto-lock strike in --kamikaze-rgb mode.",
    )
    parser.add_argument(
        "--mission-plan",
        type=str,
        default=None,
        help="Optional path to recon_targets.json for bearing & zone in --auto-mission mode.",
    )
    parser.add_argument(
        "--sector",
        choices=("left", "center", "right"),
        default=None,
        help="Optional manual port transit sector override (left/center/right).",
    )
    parser.add_argument(
        "--auto-lock-conf",
        type=float,
        default=0.35,
        help="Min YOLO confidence for autonomous lock-on in --auto-mission mode (default: 0.35).",
    )
    parser.add_argument(
        "--district-weights",
        type=str,
        default=None,
        help="Optional YOLO weights for 4-district coarse port navigation.",
    )
    parser.add_argument(
        "--target-district",
        type=str,
        default=None,
        help="Optional explicit district class name to approach before detail YOLO.",
    )
    parser.add_argument(
        "--district-switch-frac",
        type=float,
        default=0.50,
        help="Switch from district YOLO to detail YOLO when district box covers this frame fraction (default: 0.50).",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "logs"),
        help="Directory for thermal_preview.png, recon_targets.json, and snapshots.",
    )
    return parser.parse_args()


class PolicyFrameStacker:
    """Build stacked CHW observations matching SB3 VecFrameStack + VecTransposeImage."""

    def __init__(self, obs_shape: Tuple[int, ...], crop_4x3: bool = False) -> None:
        self.crop_4x3 = bool(crop_4x3)
        if len(obs_shape) == 3 and obs_shape[0] % 3 == 0 and obs_shape[0] >= 3 and obs_shape[2] != 3:
            self.channels_first = True
            self.n_stack = max(1, int(obs_shape[0]) // 3)
            self.obs_h = int(obs_shape[1])
            self.obs_w = int(obs_shape[2])
        else:
            self.channels_first = False
            self.n_stack = 1
            self.obs_h = int(obs_shape[0]) if obs_shape else 84
            self.obs_w = int(obs_shape[1]) if len(obs_shape) > 1 else 84

        self._buf: deque[np.ndarray] = deque(maxlen=self.n_stack)
        self.reset()

    def reset(self) -> None:
        """Clear frame history buffer on pause or drone switch."""
        self._buf.clear()
        if self.channels_first:
            for _ in range(self.n_stack):
                self._buf.append(np.zeros((3, self.obs_h, self.obs_w), dtype=np.uint8))

    def push_and_build(self, frame_rgb: np.ndarray) -> np.ndarray:
        """Optionally crop 4:3 pillarbox, resize RGB frame, update FIFO stack, and return SB3 observation."""
        src = crop_kamikaze_4x3(frame_rgb) if self.crop_4x3 else frame_rgb
        resized = cv2.resize(src, (self.obs_w, self.obs_h), interpolation=cv2.INTER_AREA)
        if not self.channels_first:
            return resized
        chw = np.transpose(resized, (2, 0, 1)).astype(np.uint8, copy=False)
        self._buf.append(chw)
        return np.ascontiguousarray(np.concatenate(list(self._buf), axis=0))


def should_process_thermal_frame(
    frame_rgb: np.ndarray,
    require_game_focus: bool = True,
    require_thermal: bool = True,
    window_keywords: Sequence[str] = ("FPVKamikazeDrone", "FPV Kamikaze"),
) -> Tuple[bool, str]:
    """Ensure detection and control only run when the game is focused and thermal vision is active."""
    if require_game_focus and not _is_game_window_focused(window_keywords):
        return False, "ПАУЗА: кликните в игру"
    if require_thermal and not is_thermal_frame(frame_rgb):
        return False, "ПАУЗА: включите тепловизор"
    return True, ""


def should_process_kamikaze_rgb_frame(
    frame_rgb: np.ndarray,
    require_game_focus: bool = True,
    window_keywords: Sequence[str] = ("FPVKamikazeDrone", "FPV Kamikaze"),
) -> Tuple[bool, str]:
    """Ensure RGB Kamikaze mode only runs when game is focused and Kamikaze 4:3 FPV view is active."""
    if require_game_focus and not _is_game_window_focused(window_keywords):
        return False, "ПАУЗА: кликните в игру"
    if not is_kamikaze_fpv_frame(frame_rgb):
        return False, "ПАУЗА: переключитесь на Камикадзе (R)"
    return True, ""


def _exclude_window_from_capture(win_name: str, click_through: bool = False) -> bool:
    """Apply Windows WDA_EXCLUDEFROMCAPTURE (and optional click-through) so HUD never interferes with capture or mouse."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
        user32.FindWindowW.restype = wintypes.HWND
        user32.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
        hwnd = user32.FindWindowW(None, win_name)
        if not hwnd:
            return False
        try:
            gwl_exstyle = -20
            ws_ex_noactivate = 0x08000000
            extra_flags = ws_ex_noactivate
            if click_through:
                ws_ex_transparent = 0x00000020
                ws_ex_toolwindow = 0x00000080
                ws_ex_layered = 0x00080000
                extra_flags |= ws_ex_layered | ws_ex_transparent | ws_ex_toolwindow
            ex_style = int(user32.GetWindowLongW(hwnd, gwl_exstyle))
            if (ex_style & extra_flags) != extra_flags:
                user32.SetWindowLongW(hwnd, gwl_exstyle, ex_style | extra_flags)
            if click_through:
                user32.SetLayeredWindowAttributes.argtypes = (
                    wintypes.HWND,
                    wintypes.COLORREF,
                    wintypes.BYTE,
                    wintypes.DWORD,
                )
                user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
                user32.SetLayeredWindowAttributes(hwnd, 0, 255, 0x00000002)
        except Exception:
            pass
        return bool(user32.SetWindowDisplayAffinity(hwnd, 0x00000011))
    except Exception:
        return False


def _box_iou(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    ax1, ay1, ax2, ay2 = (float(v) for v in box_a[:4])
    bx1, by1, bx2, by2 = (float(v) for v in box_b[:4])
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = area_a + area_b - inter
    return inter / denom if denom > 0.0 else 0.0


def _filter_yolo_reanchor_candidates(
    raw_targets: Sequence[Mapping[str, Any]],
    tracker_bbox: Optional[Tuple[float, float, float, float]],
    is_point_lock: bool,
) -> List[Dict[str, Any]]:
    """Protect active visual tracks from jumping off close targets onto tiny distant decoys."""
    if tracker_bbox is None:
        return [dict(d) for d in raw_targets]
    tx1, ty1, tx2, ty2 = (float(v) for v in tracker_bbox[:4])
    tcx, tcy = 0.5 * (tx1 + tx2), 0.5 * (ty1 + ty2)
    tw = max(1.0, tx2 - tx1)
    th = max(1.0, ty2 - ty1)
    t_area = tw * th
    keep: List[Dict[str, Any]] = []
    for d in raw_targets:
        bbox = d.get("bbox")
        if bbox is None or len(bbox) < 4:
            continue
        dx1, dy1, dx2, dy2 = (float(v) for v in bbox[:4])
        center = d.get("center")
        dcx = float(center[0]) if center is not None else 0.5 * (dx1 + dx2)
        dcy = float(center[1]) if center is not None else 0.5 * (dy1 + dy2)
        pdist = math.hypot(dcx - tcx, dcy - tcy)
        iou_v = _box_iou((dx1, dy1, dx2, dy2), (tx1, ty1, tx2, ty2))
        cls_name = str(d.get("class_name", "")).strip().lower()
        conf = float(d.get("confidence", 0.0))
        if is_point_lock:
            if conf >= 0.55 and pdist <= 24.0:
                keep.append(dict(d))
            continue
        is_terminal = max(tw, th) >= 120.0
        is_closeup = max(tw, th) >= 85.0
        max_jump = 48.0 if is_terminal else (46.0 if is_closeup else min(48.0, max(32.0, 0.75 * max(tw, th))))
        min_iou = 0.35 if is_terminal else (0.28 if is_closeup else 0.16)
        if cls_name not in ("soldier", "window_opening"):
            dw = max(0.0, dx2 - dx1)
            dh = max(0.0, dy2 - dy1)
            d_area = max(1.0, dw * dh)
            if cls_name == "boat":
                if pdist > max(28.0, min(46.0, 0.80 * max(tw, th))):
                    continue
                if tw >= 1.15 * th and dw < 0.92 * dh:
                    continue
                if iou_v < 0.15 and dcy > tcy + max(22.0, 0.80 * th):
                    continue
            if is_closeup:
                if iou_v < min_iou or pdist > max_jump:
                    continue
            elif iou_v < min_iou and pdist > max_jump:
                continue
            if iou_v < 0.05 and (pdist > min(24.0, 0.70 * max(tw, th)) or dcy < tcy - 14.0):
                continue
            if t_area >= 400.0 and d_area > 2.6 * t_area and iou_v < 0.25:
                continue
            if iou_v < 0.15 and dcy < tcy - max(28.0, 0.75 * th):
                continue
            centered_retighten = bool(
                is_closeup
                and conf >= 0.48
                and pdist <= 32.0
                and iou_v >= 0.30
                and max(dw, dh) >= 50.0
                and d_area >= 0.25 * t_area
            )
            min_area_frac = 0.58 if is_closeup else 0.42
            if t_area >= 400.0 and d_area < min_area_frac * t_area and not centered_retighten:
                continue
        elif iou_v < min_iou and pdist > max_jump and not (is_terminal and cls_name == "soldier" and pdist <= 95.0):
            continue
        keep.append(dict(d))
    return keep


def _find_soldier_upgrade_candidate(
    raw_targets: Sequence[Mapping[str, Any]],
    ref_bbox: Optional[Tuple[float, float, float, float]],
    frame_size: Tuple[int, int],
    min_conf: float = 0.28,
    max_dist_px: float = 150.0,
) -> Optional[Dict[str, Any]]:
    """Upgrade a locked boat onto a visible soldier inside or near the same boat."""
    if ref_bbox is None:
        return None
    fw = max(1.0, float(frame_size[0]))
    fh = max(1.0, float(frame_size[1]))
    half_w, half_h = 0.5 * fw, 0.5 * fh
    rx1, ry1, rx2, ry2 = (float(v) for v in ref_bbox[:4])
    tw = max(1.0, rx2 - rx1)
    th = max(1.0, ry2 - ry1)
    if max(tw, th) >= 280.0:
        return None
    rcx, rcy = 0.5 * (rx1 + rx2), 0.5 * (ry1 + ry2)
    eff_max_dist = max(float(max_dist_px), 0.90 * max(tw, th))
    cands: List[Tuple[float, Mapping[str, Any]]] = []
    for d in raw_targets:
        if str(d.get("class_name", "")).strip().lower() != "soldier":
            continue
        conf = float(d.get("confidence", 0.0))
        center = d.get("center")
        bbox = d.get("bbox")
        if center is not None and len(center) >= 2:
            cx, cy = float(center[0]), float(center[1])
        elif bbox is not None and len(bbox) >= 4:
            cx = 0.5 * (float(bbox[0]) + float(bbox[2]))
            cy = 0.5 * (float(bbox[1]) + float(bbox[3]))
        else:
            continue
        if bbox is not None and len(bbox) >= 4:
            sbw = max(0.0, float(bbox[2]) - float(bbox[0]))
            sbh = max(0.0, float(bbox[3]) - float(bbox[1]))
            if (sbw < 10.0 or sbh < 10.0) and conf < 0.36:
                continue
        on_deck = (
            (rx1 - 0.08 * tw) <= cx <= (rx2 + 0.12 * tw)
            and (ry1 - 0.35 * th) <= cy <= (ry2 + 0.15 * th)
        )
        eff_min_conf = min(float(min_conf), 0.25) if on_deck else float(min_conf)
        if conf < eff_min_conf:
            continue
        ex = (cx - half_w) / half_w
        ey = (cy - half_h) / half_h
        if abs(ex) > 0.45 or ey < -0.35 or ey > 0.55:
            continue
        if math.hypot(cx - rcx, cy - rcy) > eff_max_dist:
            continue
        cands.append((conf - 0.5 * math.hypot(ex, ey), d))
    if not cands:
        return None
    return dict(max(cands, key=lambda item: item[0])[1])


def _is_in_hud_corner(cx: float, cy: float, img_w: int, img_h: int) -> bool:
    """Return True if a detection center falls inside known game HUD corner overlays."""
    if img_w <= 0 or img_h <= 0:
        return False
    # Bottom-left counter (Soldat N / vehicle counts)
    if cy >= 0.72 * img_h and cx <= 0.22 * img_w:
        return True
    # Bottom-center drone role label ("Разведчик")
    if cy >= 0.92 * img_h and 0.36 * img_w <= cx <= 0.64 * img_w:
        return True
    # Top-right battery icon / killfeed overlay
    if cy <= 0.14 * img_h and cx >= 0.76 * img_w:
        return True
    return False


_KAMIKAZE_RGB_CLASS_MAP: Dict[str, Tuple[str, float]] = {
    "soldier": ("outdoor", 0.30),
    "window_opening": ("indoor", 0.25),
    "boat": ("outdoor", 0.05),
    "vehicle": ("outdoor", 0.05),
}
_KAMIKAZE_RGB_ID_FALLBACK: Dict[int, str] = {
    0: "soldier",
    1: "window_opening",
    2: "boat",
    3: "building",
    4: "vehicle",
}


def _crop_kamikaze_4x3_with_offset(frame_rgb: np.ndarray) -> Tuple[np.ndarray, int]:
    """Crop 4:3 pillarbox sidebars from a Kamikaze frame and return (cropped, x_offset)."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    cropped = crop_kamikaze_4x3(arr)
    if arr.ndim >= 2 and cropped.ndim >= 2 and int(cropped.shape[1]) < int(arr.shape[1]):
        return cropped, (int(arr.shape[1]) - int(cropped.shape[1])) // 2
    return cropped, 0


def _is_in_kamikaze_rgb_hud(cx: float, cy: float, img_w: int, img_h: int) -> bool:
    """Return True if a center point lies inside Kamikaze RGB HUD corner overlays."""
    if img_w <= 0 or img_h <= 0:
        return False
    if cy <= 0.12 * img_h and (cx <= 0.22 * img_w or cx >= 0.78 * img_w):
        return True
    if cy >= 0.86 * img_h and (cx <= 0.28 * img_w or cx >= 0.78 * img_w):
        return True
    return False


def _select_kamikaze_rgb_homing_targets(
    detections: Sequence[Mapping[str, Any]],
    img_w: int,
    img_h: int,
    has_policy: bool,
) -> List[Dict[str, Any]]:
    """Filter RGB YOLO detections eligible for terminal Acro lock-on vs BC cruise approach."""
    detections = [d for d in detections if str(d.get("class_name", "")).strip().lower() != "building"]
    if not has_policy:
        return [dict(d) for d in detections]
    area_denom = max(1.0, float(img_w * img_h))
    half_w = max(1.0, 0.5 * float(img_w))
    eligible: List[Dict[str, Any]] = []
    for det in detections:
        cls_name = str(det.get("class_name", "")).strip().lower()
        if cls_name in ("soldier", "window_opening"):
            eligible.append(dict(det))
            continue
        x1, y1, x2, y2 = (float(v) for v in det["bbox"])
        area_ratio = max(0.0, (x2 - x1) * (y2 - y1)) / area_denom
        cx = float(det["center"][0]) if det.get("center") is not None else 0.5 * (x1 + x2)
        ex = (cx - half_w) / half_w
        if area_ratio >= 0.015 and abs(ex) <= 0.65:
            eligible.append(dict(det))
    return eligible


def _merge_overlapping_kamikaze_boxes(
    detections: List[Dict[str, Any]],
    merge_classes: Sequence[str] = ("boat", "vehicle"),
    margin_px: float = 0.0,
) -> List[Dict[str, Any]]:
    """Merge overlapping/adjacent fragmented boxes of the same boat/vehicle into one unified hull box."""
    merge_set = {c.lower() for c in merge_classes}
    keep: List[Dict[str, Any]] = []
    clusters: List[Dict[str, Any]] = []

    for det in detections:
        cls_name = str(det.get("class_name", "")).strip().lower()
        if cls_name not in merge_set:
            keep.append(det)
        else:
            clusters.append(dict(det))

    changed = True
    while changed and len(clusters) > 1:
        changed = False
        next_clusters: List[Dict[str, Any]] = []
        used = [False] * len(clusters)
        for i in range(len(clusters)):
            if used[i]:
                continue
            cur = dict(clusters[i])
            cls_i = str(cur.get("class_name", "")).strip().lower()
            cx1, cy1, cx2, cy2 = (float(v) for v in cur["bbox"])
            for j in range(i + 1, len(clusters)):
                if used[j]:
                    continue
                if str(clusters[j].get("class_name", "")).strip().lower() != cls_i:
                    continue
                x1, y1, x2, y2 = (float(v) for v in clusters[j]["bbox"])
                if (
                    max(cx2 - cx1, cy2 - cy1) >= 48.0
                    and max(x2 - x1, y2 - y1) >= 48.0
                    and x1 <= cx2 + margin_px
                    and x2 >= cx1 - margin_px
                    and y1 <= cy2 + margin_px
                    and y2 >= cy1 - margin_px
                ):
                    cx1 = min(cx1, x1)
                    cy1 = min(cy1, y1)
                    cx2 = max(cx2, x2)
                    cy2 = max(cy2, y2)
                    cur["bbox"] = (cx1, cy1, cx2, cy2)
                    cur["center"] = (0.5 * (cx1 + cx2), 0.5 * (cy1 + cy2))
                    cur["confidence"] = round(
                        max(float(cur["confidence"]), float(clusters[j]["confidence"])), 4
                    )
                    used[j] = True
                    changed = True
            next_clusters.append(cur)
        clusters = next_clusters

    out = keep + clusters
    out.sort(
        key=lambda d: float(d.get("confidence", 0.0))
        + _KAMIKAZE_RGB_CLASS_MAP.get(str(d.get("class_name", "")).lower(), ("outdoor", 0.0))[1],
        reverse=True,
    )
    return out


def _is_false_kamikaze_boat(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    cx: float,
    cy: float,
    conf: float,
    img_w: int,
    img_h: int,
    frame_rgb: Optional[np.ndarray] = None,
) -> bool:
    """Reject classic analog-FPV false boat detections on propellers, upper sky, or flat ocean horizon."""
    if img_w <= 0 or img_h <= 0:
        return False
    # Blurred left/right propeller bars often trigger 25-55% false boat boxes
    if conf < 0.65 and (cx < 0.22 * img_w or cx > 0.78 * img_w) and (0.54 * img_h <= cy <= 0.80 * img_h):
        return True
    # Boats cannot float in upper sky band
    if conf < 0.55 and cy < 0.22 * img_h:
        return True
    # Flat empty ocean horizon has strong vertical edge (dI/dy) but weak horizontal structure (dI/dx)
    if frame_rgb is not None and conf < 0.48:
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        fh, fw = int(arr.shape[0]), int(arr.shape[1])
        ix1 = max(0, min(fw - 2, int(round(min(x1, x2)))))
        iy1 = max(0, min(fh - 2, int(round(min(y1, y2)))))
        ix2 = max(ix1 + 2, min(fw, int(round(max(x1, x2)))))
        iy2 = max(iy1 + 2, min(fh, int(round(max(y1, y2)))))
        if (ix2 - ix1) >= 8 and (iy2 - iy1) >= 6:
            patch = arr[iy1:iy2, ix1:ix2]
            gray_p = patch if patch.ndim == 2 else cv2.cvtColor(patch[..., :3], cv2.COLOR_RGB2GRAY)
            smooth = cv2.GaussianBlur(gray_p, (3, 3), 0)
            gx = np.abs(cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3))
            if float(np.percentile(gx, 98)) < 30.0:
                return True
    return False


def _standardize_kamikaze_rgb_yolo_detections(
    yolo_dets: Sequence[Mapping[str, Any]],
    img_w: int,
    img_h: int,
    x_offset: int = 0,
    roi_norm: Optional[Tuple[float, float, float, float]] = None,
    mask_hud_corners: bool = True,
    frame_rgb: Optional[np.ndarray] = None,
    ignore_boats: bool = False,
    include_buildings: bool = False,
) -> List[Dict[str, Any]]:
    """Convert multi-class Kamikaze RGB YOLO boxes into homing-ready full-frame targets."""
    roi_px = _roi_pixel_bounds(roi_norm, img_w, img_h)
    ranked: List[Tuple[float, Dict[str, Any]]] = []

    for yd in yolo_dets:
        raw_name = str(yd.get("class_name", "")).strip().lower()
        cls_id = int(yd.get("class", -1))
        cls_name = raw_name or _KAMIKAZE_RGB_ID_FALLBACK.get(cls_id, "")
        if cls_name == "building" and include_buildings:
            zone, bonus = "outdoor", -0.20
        elif cls_name not in _KAMIKAZE_RGB_CLASS_MAP:
            continue
        elif ignore_boats and cls_name == "boat":
            continue
        else:
            zone, bonus = _KAMIKAZE_RGB_CLASS_MAP[cls_name]

        x1, y1, x2, y2 = (float(v) for v in yd["bbox"])
        x1 += float(x_offset)
        x2 += float(x_offset)
        center = yd.get("center")
        cx = (float(center[0]) + float(x_offset)) if center is not None else 0.5 * (x1 + x2)
        cy = float(center[1]) if center is not None else 0.5 * (y1 + y2)

        if mask_hud_corners and _is_in_kamikaze_rgb_hud(cx, cy, img_w, img_h):
            continue
        if roi_px is not None:
            rx1, ry1, rx2, ry2 = roi_px
            if not (rx1 <= cx <= rx2 and ry1 <= cy <= ry2):
                continue

        conf = float(yd.get("confidence", 0.5))
        if cls_name == "boat" and _is_false_kamikaze_boat(
            x1, y1, x2, y2, cx, cy, conf, img_w, img_h, frame_rgb=frame_rgb
        ):
            continue
        det = {
            "bbox": (float(x1), float(y1), float(x2), float(y2)),
            "center": (float(cx), float(cy)),
            "confidence": round(conf, 4),
            "class": cls_id if cls_id >= 0 else 0,
            "class_name": cls_name,
            "thermal_peak": 0.0,
            "local_contrast": 0.0,
            "zone": zone,
            "zone_source": f"kamikaze_rgb_{cls_name}",
            "detector_source": "kamikaze_rgb_yolo",
        }
        ranked.append((conf + bonus, det))

    ranked.sort(key=lambda item: item[0], reverse=True)
    return _merge_overlapping_kamikaze_boxes([item[1] for item in ranked])


def _standardize_district_yolo_detections(
    yolo_dets: Sequence[Mapping[str, Any]],
    img_w: int,
    img_h: int,
    x_offset: int = 0,
) -> List[Dict[str, Any]]:
    """Convert 4-district YOLO boxes into standardized full-frame coarse navigation detections."""
    out: List[Dict[str, Any]] = []
    for yd in yolo_dets:
        raw_name = str(yd.get("class_name", "")).strip()
        cls_id = int(yd.get("class", -1))
        cls_name = raw_name if raw_name in PORT_DISTRICT_CLASSES else (
            PORT_DISTRICT_CLASSES[cls_id] if 0 <= cls_id < len(PORT_DISTRICT_CLASSES) else ""
        )
        if not cls_name:
            continue
        x1, y1, x2, y2 = (float(v) for v in yd["bbox"])
        x1 += float(x_offset)
        x2 += float(x_offset)
        center = yd.get("center")
        cx = (float(center[0]) + float(x_offset)) if center is not None else 0.5 * (x1 + x2)
        cy = float(center[1]) if center is not None else 0.5 * (y1 + y2)
        conf = float(yd.get("confidence", 0.5))
        out.append(
            {
                "bbox": (float(x1), float(y1), float(x2), float(y2)),
                "center": (float(cx), float(cy)),
                "confidence": round(conf, 4),
                "class": PORT_DISTRICT_CLASSES.index(cls_name),
                "class_name": cls_name,
                "thermal_peak": 0.0,
                "local_contrast": 0.0,
                "zone": "outdoor",
                "zone_source": "kamikaze_district_yolo",
                "detector_source": "district_yolo",
            }
        )
    out.sort(key=lambda d: float(d["confidence"]), reverse=True)
    return out


def _is_rgb_color_frame(frame_rgb: np.ndarray, min_spread: float = 4.0) -> bool:
    """Return True when the frame carries actual RGB color chroma rather than grayscale thermal."""
    arr = np.asarray(frame_rgb)
    if arr.ndim < 3 or arr.shape[2] < 3:
        return False
    sub = np.asarray(arr[::8, ::8, :3], dtype=np.int16)
    return float(np.mean(sub.max(axis=2) - sub.min(axis=2))) >= float(min_spread)


def _attach_recon_district_addresses(
    detections: Sequence[Mapping[str, Any]],
    district_dets: Sequence[Mapping[str, Any]],
    object_dets: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Attach coarse district_name, district_rel_xy, and anchor_class to Recon detections."""
    if not detections or not district_dets:
        return [dict(d) for d in detections]
    enriched: List[Dict[str, Any]] = []
    for det in detections:
        item = dict(det)
        center = item.get("center")
        if center is not None and len(center) >= 2:
            cx, cy = float(center[0]), float(center[1])
        else:
            bbox = item.get("bbox")
            if bbox is None or len(bbox) < 4:
                enriched.append(item)
                continue
            cx = 0.5 * (float(bbox[0]) + float(bbox[2]))
            cy = 0.5 * (float(bbox[1]) + float(bbox[3]))
        addr = compute_target_district_address(
            (cx, cy),
            district_dets,
            object_dets=object_dets,
        )
        if addr is not None:
            item["district_name"] = addr["district_name"]
            item["district_rel_xy"] = addr["district_rel_xy"]
            if addr.get("anchor_class"):
                item["anchor_class"] = addr["anchor_class"]
        enriched.append(item)
    return enriched


_DISTRICT_SHORT_TAG: Dict[str, str] = {
    "district_1_west_pier": "D1",
    "district_2_harbor": "D2",
    "district_3_fuel": "D3",
    "district_4_village": "D4",
}


def _format_recon_districts(district_dets: Sequence[Mapping[str, Any]]) -> str:
    """Format up to 4 detected districts concisely for Recon HUD/progress bar."""
    parts: List[str] = []
    for det in district_dets[:4]:
        cls_name = str(det.get("class_name", "")).strip()
        if not cls_name:
            continue
        tag = _DISTRICT_SHORT_TAG.get(cls_name, cls_name)
        pct = int(round(100.0 * float(det.get("confidence", 0.0))))
        parts.append(f"{tag}({pct}%)")
    return " ".join(parts)


def _merge_yolo_and_thermal_detections(
    frame_rgb: np.ndarray,
    thermal: ThermalTargetDetector,
    yolo_dets: Sequence[Mapping[str, Any]],
    thermal_dets: Sequence[Mapping[str, Any]],
    building_boxes: Optional[Sequence[Tuple[float, float, float, float]]] = None,
    roi_norm: Optional[Tuple[float, float, float, float]] = None,
    yolo_only: bool = False,
) -> List[Dict[str, Any]]:
    """Standardize YOLO soldier boxes and optionally fuse them with thermal detections."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    img_h, img_w = int(arr.shape[0]), int(arr.shape[1])
    gray = arr if arr.ndim == 2 else cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2GRAY)
    roi_px = _roi_pixel_bounds(roi_norm, img_w, img_h)

    yolo_soldiers: List[Dict[str, Any]] = []
    for yd in yolo_dets:
        cls_name = str(yd.get("class_name", "")).lower()
        cls_id = int(yd.get("class", -1))
        if cls_name == "building" or (cls_name != "soldier" and cls_id != 0):
            continue
        x1, y1, x2, y2 = (float(v) for v in yd["bbox"])
        center = yd.get("center")
        cx = float(center[0]) if center is not None else 0.5 * (x1 + x2)
        cy = float(center[1]) if center is not None else 0.5 * (y1 + y2)
        if getattr(thermal, "mask_hud_corners", True) and _is_in_hud_corner(cx, cy, img_w, img_h):
            continue
        if roi_px is not None:
            rx1, ry1, rx2, ry2 = roi_px
            if not (rx1 <= cx <= rx2 and ry1 <= cy <= ry2):
                continue

        ix1 = max(0, min(img_w - 1, int(round(min(x1, x2)))))
        iy1 = max(0, min(img_h - 1, int(round(min(y1, y2)))))
        ix2 = max(ix1 + 1, min(img_w, int(round(max(x1, x2)))))
        iy2 = max(iy1 + 1, min(img_h, int(round(max(y1, y2)))))
        patch = gray[iy1:iy2, ix1:ix2]
        peak_val = float(patch.max()) if patch.size > 0 else 200.0
        ctx = gray[max(0, iy1 - 8) : min(img_h, iy2 + 8), max(0, ix1 - 8) : min(img_w, ix2 + 8)]
        local_contrast = max(0.0, peak_val - float(np.median(ctx))) if ctx.size > 0 else 40.0
        zone, zone_source = thermal._estimate_zone(
            gray=gray,
            bbox=(ix1, iy1, ix2, iy2),
            building_boxes=building_boxes,
        )
        yolo_soldiers.append(
            {
                "bbox": (float(x1), float(y1), float(x2), float(y2)),
                "center": (float(cx), float(cy)),
                "confidence": round(float(yd.get("confidence", 0.5)), 4),
                "class": 0,
                "class_name": "soldier",
                "thermal_peak": round(peak_val, 1),
                "local_contrast": round(local_contrast, 1),
                "zone": zone,
                "zone_source": zone_source,
                "detector_source": "yolo",
            }
        )

    if yolo_only:
        yolo_soldiers.sort(key=lambda d: float(d["confidence"]), reverse=True)
        return yolo_soldiers

    merged: List[Dict[str, Any]] = []
    matched_thermal: set[int] = set()
    for ydet in yolo_soldiers:
        ycx, ycy = ydet["center"]
        best_idx: Optional[int] = None
        best_score = -1.0
        for ti, tdet in enumerate(thermal_dets):
            if ti in matched_thermal:
                continue
            tcx, tcy = (float(v) for v in tdet["center"])
            dist = math.hypot(ycx - tcx, ycy - tcy)
            iou = _box_iou(ydet["bbox"], tdet["bbox"])
            if dist <= 24.0 or iou >= 0.20:
                score = iou + max(0.0, 24.0 - dist) / 24.0
                if score > best_score:
                    best_score = score
                    best_idx = ti
        if best_idx is not None:
            matched_thermal.add(best_idx)
            tdet = thermal_dets[best_idx]
            fused = dict(ydet)
            fused["confidence"] = round(
                min(0.99, max(float(ydet["confidence"]), float(tdet.get("confidence", 0.0))) + 0.05),
                4,
            )
            fused["thermal_peak"] = round(float(tdet.get("thermal_peak", ydet["thermal_peak"])), 1)
            fused["local_contrast"] = round(float(tdet.get("local_contrast", ydet["local_contrast"])), 1)
            if tdet.get("zone") == "indoor":
                fused["zone"] = "indoor"
                fused["zone_source"] = str(tdet.get("zone_source", ydet["zone_source"]))
            fused["detector_source"] = "yolo+thermal"
            merged.append(fused)
        else:
            merged.append(ydet)

    for ti, tdet in enumerate(thermal_dets):
        if ti in matched_thermal:
            continue
        copy_t = dict(tdet)
        copy_t.setdefault("detector_source", "thermal")
        merged.append(copy_t)

    merged.sort(key=lambda d: float(d["confidence"]), reverse=True)
    return merged


def _detect_with_optional_yolo(
    frame_rgb: np.ndarray,
    thermal: ThermalTargetDetector,
    yolo: Optional[TargetDetector],
    roi_norm: Optional[Tuple[float, float, float, float]] = None,
    yolo_conf: float = 0.35,
    yolo_only: bool = False,
) -> List[Dict[str, Any]]:
    if yolo is None:
        if yolo_only:
            return []
        return thermal.detect(frame_rgb, roi_norm=roi_norm)

    yolo_dets = yolo.detect(Image.fromarray(frame_rgb), conf_threshold=float(yolo_conf), imgsz=640)
    building_boxes = [
        tuple(float(v) for v in d["bbox"])  # type: ignore[misc]
        for d in yolo_dets
        if str(d.get("class_name", "")).lower() == "building"
    ]
    thermal_dets = (
        []
        if yolo_only
        else thermal.detect(
            frame_rgb,
            building_boxes=building_boxes or None,
            roi_norm=roi_norm,
        )
    )
    return _merge_yolo_and_thermal_detections(
        frame_rgb=frame_rgb,
        thermal=thermal,
        yolo_dets=yolo_dets,
        thermal_dets=thermal_dets,
        building_boxes=building_boxes or None,
        roi_norm=roi_norm,
        yolo_only=yolo_only,
    )


def _render_fast_engaged_hud(
    frame_rgb: np.ndarray,
    detections: Sequence[Mapping[str, Any]],
    locked_idx: Optional[int] = None,
    fps: float = 0.0,
    telemetry: Optional[Mapping[str, Any]] = None,
) -> np.ndarray:
    """Render ultra-fast (<2 ms) pure-OpenCV engaged HUD with zero PIL overhead."""
    out = np.ascontiguousarray(frame_rgb, dtype=np.uint8).copy()
    h, w = int(out.shape[0]), int(out.shape[1])
    if h < 48 or w < 64:
        return out

    cx, cy = w // 2, h // 2
    tel = telemetry or {}
    cone_r = float(tel.get("lock_cone_radius_norm", 0.55))
    cv2.ellipse(
        out,
        (cx, cy),
        (max(12, int(round(0.5 * w * cone_r))), max(10, int(round(0.5 * h * cone_r)))),
        0.0,
        0.0,
        360.0,
        (210, 210, 40),
        1,
    )
    cv2.line(out, (cx - 10, cy), (cx + 10, cy), (80, 240, 255), 1)
    cv2.line(out, (cx, cy - 8), (cx, cy + 8), (80, 240, 255), 1)

    locked_center: Optional[Tuple[int, int]] = None
    for idx, det in enumerate(detections):
        bbox = det.get("bbox")
        if bbox is None or len(bbox) < 4:
            continue
        x1 = max(0, min(w - 1, int(round(float(bbox[0])))))
        y1 = max(0, min(h - 1, int(round(float(bbox[1])))))
        x2 = max(x1 + 1, min(w, int(round(float(bbox[2])))))
        y2 = max(y1 + 1, min(h, int(round(float(bbox[3])))))
        is_locked = locked_idx is not None and idx == locked_idx
        if is_locked:
            cv2.rectangle(out, (x1, y1), (x2, y2), (210, 60, 255), 2)
            if (x2 - x1) >= 6 and (y2 - y1) >= 6:
                cv2.rectangle(out, (x1 + 2, y1 + 2), (x2 - 2, y2 - 2), (255, 220, 40), 1)
            locked_center = ((x1 + x2) // 2, (y1 + y2) // 2)
        else:
            cv2.rectangle(out, (x1, y1), (x2, y2), (70, 235, 130), 1)
        cls_raw = str(det.get("class_name", "tgt"))
        cls_short = "PT" if cls_raw == "point_lock" else cls_raw[:6].upper()
        conf_pct = int(round(100.0 * float(det.get("confidence", 0.0))))
        lbl = f"{cls_short} {conf_pct}%"
        ty = max(14, y1 - 4)
        cv2.putText(out, lbl, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 2, cv2.LINE_AA)
        cv2.putText(
            out,
            lbl,
            (x1, ty),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            (255, 235, 120) if is_locked else (120, 255, 170),
            1,
            cv2.LINE_AA,
        )

    foe = tel.get("foe_norm")
    if foe is not None and len(foe) >= 2:
        fx = max(0, min(w - 1, int(round((1.0 + float(foe[0])) * 0.5 * w))))
        fy = max(0, min(h - 1, int(round((1.0 + float(foe[1])) * 0.5 * h))))
        if locked_center is not None:
            cv2.line(out, (fx, fy), locked_center, (255, 65, 65), 1)
        cv2.circle(out, (fx, fy), 4, (255, 65, 65), -1)

    cv2.rectangle(out, (0, 0), (w, 22), (18, 22, 28), -1)
    eng_key = str(tel.get("engage_key", "F6"))
    elap = float(tel.get("engage_elapsed_s", 0.0))
    src = str(tel.get("track_src", "") or str(tel.get("state", "idle")))
    tcls = str(tel.get("target_cls", "none"))
    top_txt = f"{eng_key} LIVE t={elap:.1f}s | FPS={fps:.1f} | src={src} | tgt={tcls}"
    cv2.putText(out, top_txt, (8, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (235, 245, 255), 1, cv2.LINE_AA)

    cv2.rectangle(out, (0, max(0, h - 22)), (w, h), (18, 22, 28), -1)
    keys = "".join(str(k).upper() for k in tel.get("held_keys", ())) or "-"
    err_xy = tel.get("error_xy", (0.0, 0.0))
    ex = float(err_xy[0]) if len(err_xy) >= 1 else 0.0
    ey = float(err_xy[1]) if len(err_xy) >= 2 else 0.0
    dy = int(tel.get("sent_dy", 0))
    pb = float(tel.get("pitch_budget_ratio", 0.0))
    roll_deg = float(tel.get("roll_deg", 0.0))
    bot_txt = f"KEYS:{keys} ex={ex:+.2f} ey={ey:+.2f} dy={dy:+d} pb={pb:+.2f} R={roll_deg:+.0f}deg"
    cv2.putText(out, bot_txt, (8, h - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (160, 245, 190), 1, cv2.LINE_AA)
    return out


def _scale_acro_action_for_dt(
    fwd: float,
    rgt: float,
    up_v: float,
    yaw_v: float,
    dt: float,
    ref_dt: float = 0.25,
    min_throttle: float = 0.35,
    max_pitch_roll: float = 0.45,
) -> Tuple[float, float, float, float]:
    """Scale Acro mouse pitch/roll rates proportionally to frame dt and enforce airborne W throttle."""
    rate_scale = max(0.10, min(1.0, float(dt) / max(1e-3, float(ref_dt))))
    clamped_fwd = max(-float(max_pitch_roll), min(float(max_pitch_roll), float(fwd)))
    clamped_rgt = max(-float(max_pitch_roll), min(float(max_pitch_roll), float(rgt)))
    scaled_fwd = clamped_fwd * rate_scale
    scaled_rgt = clamped_rgt * rate_scale
    safe_up = max(float(min_throttle), min(1.0, float(up_v)))
    safe_yaw = max(-1.0, min(1.0, float(yaw_v)))
    return scaled_fwd, scaled_rgt, safe_up, safe_yaw


_WIN32_VK_MAP: Dict[str, int] = {
    "alt": 0x12,
    "alt_l": 0xA4,
    "alt_r": 0xA5,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
}


def _is_win32_vk_down(vk_code: int) -> bool:
    """Poll hardware key state via GetAsyncKeyState on Windows."""
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(int(vk_code)) & 0x8000)
    except Exception:
        return False


def _should_auto_disengage(
    engaged: bool,
    engage_start_ts: Optional[float],
    now_ts: float,
    max_engage_seconds: float,
) -> bool:
    """Return True when active engagement exceeded positive max_engage_seconds safety limit."""
    if not engaged or engage_start_ts is None or max_engage_seconds <= 0.0:
        return False
    return (float(now_ts) - float(engage_start_ts)) >= float(max_engage_seconds)


def _extract_target_geometry(
    target: Optional[Mapping[str, Any]],
    frame_w: int,
    frame_h: int,
) -> Tuple[Optional[List[float]], Optional[float], Optional[float], Optional[float], Optional[float]]:
    """Extract rounded bbox, pixel size, normalized height, and signed vertical center offset ty_n."""
    if not target:
        return None, None, None, None, None
    bbox_raw = target.get("bbox")
    if bbox_raw is not None and len(bbox_raw) >= 4:
        bx1, by1, bx2, by2 = (float(v) for v in bbox_raw[:4])
        bbox_list = [round(bx1, 1), round(by1, 1), round(bx2, 1), round(by2, 1)]
        w_px = round(max(0.0, bx2 - bx1), 1)
        h_px = round(max(0.0, by2 - by1), 1)
        h_norm = round(h_px / max(1.0, float(frame_h)), 4)
        cy = 0.5 * (by1 + by2)
    else:
        center = target.get("center")
        if center is None:
            return None, None, None, None, None
        cy = float(center[1])
        bbox_list = None
        w_px = None
        h_px = None
        h_norm = None
    ty_n = round((cy - float(frame_h) * 0.5) / max(1.0, float(frame_h) * 0.5), 4)
    return bbox_list, ty_n, w_px, h_px, h_norm


_TARGET_APPROX_HEIGHT_M: Dict[str, float] = {
    "soldier": 1.75,
    "window_opening": 1.6,
    "vehicle": 2.2,
    "boat": 4.0,
    "building": 8.0,
    "approach_building": 8.0,
}


def estimate_target_distance_m(
    class_name: str,
    h_px: Optional[float],
    frame_h: int,
) -> Optional[float]:
    """Estimate rough pinhole distance in meters (~65 deg VFOV) from target pixel height."""
    if h_px is None or float(h_px) < 2.0 or int(frame_h) <= 0:
        return None
    cls_l = str(class_name or "").strip().lower()
    if cls_l.startswith("district_") or cls_l.startswith("seek_district_"):
        real_h = 22.0
    else:
        real_h = _TARGET_APPROX_HEIGHT_M.get(cls_l, 3.0)
    focal_px = 0.785 * float(frame_h)
    dist_m = (real_h * focal_px) / float(h_px)
    return max(2.0, min(1500.0, round(dist_m, 1)))


def resolve_kamikaze_lock_status(
    *,
    homing_state: str,
    track_src: str,
    auto_mission: Optional[AutonomousMissionController],
    target: Optional[Mapping[str, Any]],
) -> str:
    """Return human-readable lock status label for live console telemetry."""
    st = str(homing_state or "idle").lower()
    src = str(track_src or "-").lower()
    if auto_mission is not None and auto_mission.strike_locked:
        if st == "coasting" or src == "coast":
            return f"ПОТЕРЯ({src})"
        return f"ЗАХВАТ({src})"
    if src == "detail_building" or st == "detail_building":
        return "НАВОДКА(building)"
    if src == "district" or st == "district_cruise":
        cls_l = str((target or {}).get("class_name", "")).lower()
        return "ПОИСК_РАЙОНА(seek)" if cls_l.startswith("seek_") else "РАЙОН"
    if st in ("locked", "homing"):
        return f"ЗАХВАТ({src})"
    if st == "coasting":
        return f"ПОТЕРЯ({src})"
    stage = auto_mission.stage if auto_mission is not None else "manual"
    return f"ПОИСК({stage})"


def format_target_console_telemetry(
    target: Optional[Mapping[str, Any]],
    *,
    frame_w: int,
    frame_h: int,
    lock_status: str,
    tti_s: Optional[float] = None,
    det_count: int = 0,
) -> Tuple[str, Optional[Tuple[str, float, float, str]]]:
    """Format chosen target coords, approx distance, and lock status for console output."""
    if target is None:
        det_part = f" det={det_count}" if det_count > 0 else ""
        return f"tgt=searching{det_part} lock={lock_status}", None

    cls_name = str(target.get("class_name", "target")).strip() or "target"
    conf = float(target.get("confidence", 0.0))
    _, _, _, h_px, _ = _extract_target_geometry(target, frame_w, frame_h)
    center = target.get("center")
    bbox = target.get("bbox")
    if center is not None and len(center) >= 2:
        cx, cy = float(center[0]), float(center[1])
    elif bbox is not None and len(bbox) >= 4:
        cx = 0.5 * (float(bbox[0]) + float(bbox[2]))
        cy = 0.5 * (float(bbox[1]) + float(bbox[3]))
    else:
        cx, cy = 0.5 * float(frame_w), 0.5 * float(frame_h)

    dist_m = estimate_target_distance_m(cls_name, h_px, frame_h)
    if dist_m is not None:
        h_part = f"h={int(round(h_px))}px" if h_px is not None else "h=--"
        dist_str = f"~{int(round(dist_m))}m({h_part})"
    else:
        dist_str = "--"
    cov = target.get("coverage")
    if cov is not None and float(cov) > 0.0:
        dist_str = f"{dist_str}/cov={int(round(float(cov) * 100))}%"
    if tti_s is not None and math.isfinite(float(tti_s)) and 0.0 < float(tti_s) < 60.0:
        dist_str = f"{dist_str},TTI={float(tti_s):.1f}s"

    text = (
        f"tgt={cls_name}({conf:.0%}) "
        f"xy=({int(round(cx))},{int(round(cy))}) "
        f"dist={dist_str} lock={lock_status}"
    )
    sig: Tuple[str, float, float, str] = (cls_name, cx, cy, lock_status)
    return text, sig


def track_target_switch_event(
    prev_sig: Optional[Tuple[str, float, float, str]],
    cur_sig: Optional[Tuple[str, float, float, str]],
    telemetry_text: str,
    jump_px: float = 75.0,
) -> Tuple[Optional[Tuple[str, float, float, str]], Optional[str]]:
    """Detect target class, lock-status, or spatial jump switches without flooding empty gaps."""
    if cur_sig is None:
        return prev_sig, None
    cur_cls, cur_cx, cur_cy, cur_lock = cur_sig
    if prev_sig is None:
        return cur_sig, f"[TARGET] ВЫБРАНА ЦЕЛЬ: {telemetry_text}"
    prev_cls, prev_cx, prev_cy, prev_lock = prev_sig
    shift_px = math.hypot(cur_cx - prev_cx, cur_cy - prev_cy)
    if cur_cls != prev_cls or cur_lock != prev_lock or shift_px >= float(jump_px):
        return (
            cur_sig,
            f"[TARGET] СМЕНА: {prev_cls}({int(round(prev_cx))},{int(round(prev_cy))}) [{prev_lock}] -> "
            f"{telemetry_text}",
        )
    return cur_sig, None


def _toggle_engage_state(engage_state: Dict[str, Any], debounce_s: float = 0.35) -> bool:
    """Thread-safe debounced toggle for engage_state shared by pynput and Win32 VK polling."""
    lock = engage_state.get("lock")
    now_m = time.monotonic()
    if lock is not None:
        with lock:
            last_ts = float(engage_state.get("last_toggle_ts", -1e9))
            if (now_m - last_ts) < float(debounce_s):
                return False
            engage_state["last_toggle_ts"] = now_m
            engage_state["engaged"] = not bool(engage_state.get("engaged", False))
            engage_state["toggled"] = True
            return True
    last_ts = float(engage_state.get("last_toggle_ts", -1e9))
    if (now_m - last_ts) < float(debounce_s):
        return False
    engage_state["last_toggle_ts"] = now_m
    engage_state["engaged"] = not bool(engage_state.get("engaged", False))
    engage_state["toggled"] = True
    return True


def _match_engage_key_name(key_name: str, target_engage: str) -> bool:
    """Match pynput key names cleanly, treating 'alt' as any Alt key (alt/alt_l/alt_r/alt_gr)."""
    k = str(key_name or "").strip().lower()
    target = str(target_engage or "").strip().lower()
    if not k or not target:
        return False
    if target == "alt":
        return k in ("alt", "alt_l", "alt_r", "alt_gr")
    return k == target


def _start_f12_listener(
    stop_flag: Dict[str, bool],
    engage_state: Optional[Dict[str, Any]] = None,
    engage_key: Optional[str] = None,
) -> Any:
    try:
        from pynput import keyboard

        target_engage = str(engage_key).strip().lower() if engage_key else ""

        def _on_press(key: object) -> None:
            if key == keyboard.Key.f12:
                stop_flag["stop"] = True
                return
            if not target_engage or engage_state is None:
                return
            kname = getattr(key, "name", None) or getattr(key, "char", None)
            if kname and _match_engage_key_name(str(kname), target_engage):
                if target_engage in ("alt", "alt_l", "alt_r") and _is_win32_vk_down(0x09):
                    return
                _toggle_engage_state(engage_state)

        listener = keyboard.Listener(on_press=_on_press)
        listener.start()
        return listener
    except Exception:
        return None


def _run_image_mode(
    args: argparse.Namespace,
    thermal: ThermalTargetDetector,
    yolo: Optional[TargetDetector],
) -> int:
    if not args.image:
        raise ValueError("--image is required when --mode image is selected.")
    img_path = Path(args.image)
    if not img_path.exists():
        raise FileNotFoundError(f"Image not found: {img_path}")

    with Image.open(img_path) as im:
        frame_rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)

    roi_norm = tuple(float(v) for v in args.roi) if args.roi else None  # type: ignore[assignment]
    detections = _detect_with_optional_yolo(
        frame_rgb,
        thermal,
        yolo,
        roi_norm=roi_norm,
        yolo_conf=args.yolo_conf,
        yolo_only=args.yolo_only,
    )
    sector_report = analyze_clock_sectors(
        detections,
        frame_size=(frame_rgb.shape[1], frame_rgb.shape[0]),
    )
    hud_rgb = render_thermal_recon_hud(
        frame_rgb,
        detections,
        fps=0.0,
        roi_norm=roi_norm,
        sector_report=sector_report,
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    preview_path = out_dir / "thermal_preview.png"
    Image.fromarray(hud_rgb).save(preview_path)

    console = Console()
    table = Table(title=f"Тепловизор: найдено целей — {len(detections)}")
    table.add_column("#", justify="right")
    table.add_column("Зона")
    table.add_column("Увер. %", justify="right")
    table.add_column("Пик ярд.", justify="right")
    table.add_column("Контраст", justify="right")
    table.add_column("BBox (x1,y1,x2,y2)")
    table.add_column("Источник зоны")
    for idx, det in enumerate(detections, start=1):
        bx = ", ".join(str(int(round(v))) for v in det["bbox"])
        table.add_row(
            str(idx),
            "ДОМ" if det["zone"] == "indoor" else "УЛИЦА",
            f"{det['confidence'] * 100:.1f}%",
            f"{det['thermal_peak']:.0f}",
            f"{det['local_contrast']:.0f}",
            f"({bx})",
            str(det["zone_source"]),
        )
    console.print(table)
    console.print(f"Сектора от крестика: {sector_report.format_short_ru()}")
    console.print(f"Saved preview: {preview_path}")
    return 0


def _run_recon_or_kamikaze(
    args: argparse.Namespace,
    thermal: ThermalTargetDetector,
    yolo: Optional[TargetDetector],
) -> int:
    stop_flag = {"stop": False}
    engage_state: Dict[str, Any] = {
        "engaged": (not bool(getattr(args, "engage_key", None))),
        "toggled": False,
        "last_toggle_ts": -1e9,
        "lock": threading.Lock(),
    }
    listener = _start_f12_listener(
        stop_flag,
        engage_state=engage_state,
        engage_key=getattr(args, "engage_key", None),
    )
    is_kamikaze = args.mode == "kamikaze"

    tactical_map = (
        TacticalMap.from_yaml(args.map) if args.map and Path(args.map).exists() else TacticalMap.default_coastal_village()
    )
    coordinator = ReconKamikazeCoordinator(tactical_map=tactical_map)
    is_kamikaze_rgb = bool(is_kamikaze and getattr(args, "kamikaze_rgb", False))
    homing = KamikazeHomingController(
        max_lost_frames=(45 if is_kamikaze_rgb else 8),
        max_lost_s=(1.10 if is_kamikaze_rgb else 0.85),
    )
    roi_norm: Optional[Tuple[float, float, float, float]] = (
        (float(args.roi[0]), float(args.roi[1]), float(args.roi[2]), float(args.roi[3]))
        if args.roi
        else None
    )
    patrol_ctrl = (
        SmartReconController(
            pattern=args.patrol_pattern,
            approach_duration_s=args.approach_seconds,
            orbit_turn_left=args.orbit_turn,
            leg_duration_s=args.leg_seconds,
            zoom_in_key=args.zoom_in_key,
            zoom_out_key=args.zoom_out_key,
            target_goal=args.target_goal,
            wheel_down_sign=args.wheel_down_sign,
            practice_rounds=args.practice_rounds,
            stationary_roi=args.stationary_roi,
            mouse_sensitivity_px=args.mouse_sens,
            sector_sweep=args.sector_sweep,
            level_circle_px=args.circle_px,
            level_pan_step_px=args.pan_step_px,
            level_pan_rate=args.pan_rate,
            level_settle_s=args.settle_seconds,
            level_start_deg=args.start_deg,
            level_tag=args.floor_tag,
        )
        if (not is_kamikaze and args.patrol)
        else None
    )
    if patrol_ctrl is not None and args.calibration_path and patrol_ctrl.pattern != "level_360":
        if patrol_ctrl.load_calibration(args.calibration_path):
            print(f"Loaded turret calibration: {patrol_ctrl.export_calibration()}")
    collector = ThermalSampleCollector(args.collect_dataset) if args.collect_dataset else None

    policy_model = None
    policy_stacker: Optional[PolicyFrameStacker] = None
    if args.policy:
        print(f"Loading BC/PPO policy: {args.policy}", flush=True)
        from stable_baselines3 import PPO

        policy_model = PPO.load(args.policy, device="auto")
        policy_stacker = PolicyFrameStacker(
            tuple(policy_model.observation_space.shape),
            crop_4x3=is_kamikaze_rgb,
        )

    active_live = bool(
        args.live_control and (is_kamikaze or patrol_ctrl is not None or policy_model is not None)
    )
    ctrl_backend = args.backend if active_live else "dry_run"
    is_level_360 = patrol_ctrl is not None and patrol_ctrl.pattern == "level_360"
    is_gamepad_rgb = bool(is_kamikaze_rgb and ctrl_backend == "gamepad")
    raw_w_pwm_duty = getattr(args, "w_pwm_duty", None)
    w_pwm_duty: Optional[float] = max(0.0, min(1.0, float(raw_w_pwm_duty))) if raw_w_pwm_duty is not None else None
    w_pwm_auto = bool(
        getattr(args, "w_pwm_auto", False)
        and w_pwm_duty is None
        and is_kamikaze_rgb
        and not is_gamepad_rgb
    )
    w_pwm_base = max(0.60, min(0.98, float(getattr(args, "w_pwm_base", 0.85))))
    w_pwm_indoor_base = max(0.55, min(0.90, float(getattr(args, "w_pwm_indoor_base", 0.72))))
    ignore_boats = bool(getattr(args, "ignore_boats", False))
    w_pwm_period = (
        max(0.08, min(0.50, float(getattr(args, "w_pwm_period", 0.20))))
        if ((w_pwm_duty is not None or w_pwm_auto) and is_kamikaze_rgb and not is_gamepad_rgb)
        else 0.0
    )
    w_pwm_mode = "fixed" if w_pwm_duty is not None else ("auto" if w_pwm_auto else "const")
    max_engage_seconds = max(0.0, float(getattr(args, "max_engage_seconds", 0.0)))
    experiment_tag = str(getattr(args, "experiment_tag", "") or "")
    dist_w_raw = getattr(args, "district_weights", None)
    district_yolo: Optional[TargetDetector] = (
        TargetDetector(model_path=dist_w_raw) if (dist_w_raw and Path(dist_w_raw).exists()) else None
    )
    if district_yolo is not None:
        print(f"[DISTRICT] Loaded 4-district YOLO weights: {dist_w_raw}", flush=True)
    auto_mission_enabled = bool(is_kamikaze_rgb and getattr(args, "auto_mission", False))
    mission_bearing = 0.0
    mission_zone: Optional[str] = None
    mission_target_class: Optional[str] = None
    target_district: Optional[str] = None
    district_rel_xy: Tuple[float, float] = (0.5, 0.5)
    directive_has_bearing = False
    if auto_mission_enabled:
        m_plan = getattr(args, "mission_plan", None)
        if m_plan:
            directive = load_next_mission_directive(
                m_plan,
                spawn_point=tactical_map.spawn_point,
                spawn_heading_deg=tactical_map.spawn_heading_deg,
            )
            if directive is not None:
                mission_bearing = directive.bearing_offset_deg
                directive_has_bearing = True
                mission_zone = directive.zone
                mission_target_class = directive.class_name
                target_district = directive.district_name
                district_rel_xy = directive.rel_xy
                print(
                    f"[AUTO-MISSION] Целеуказание из {m_plan}: "
                    f"id={directive.target_id} cls={directive.class_name} zone={directive.zone} "
                    f"dist={directive.district_name} rel={directive.rel_xy} bearing={directive.bearing_offset_deg:+.1f}deg",
                    flush=True,
                )
        explicit_dist = getattr(args, "target_district", None)
        if explicit_dist:
            target_district = str(explicit_dist).strip()
            if target_district == "district_2_harbor" and not m_plan:
                district_rel_xy = (0.16, 0.46)
        sec_override = getattr(args, "sector", None)
        if sec_override in SECTOR_BEARING_DEG:
            mission_bearing = SECTOR_BEARING_DEG[str(sec_override)]
        elif target_district and not directive_has_bearing:
            mission_bearing = DISTRICT_DEFAULT_BEARING_DEG.get(target_district, 0.0)
    eff_pref_zone = mission_zone or (None if args.zone == "all" else args.zone)
    is_harbor_outdoor = bool(
        target_district == "district_2_harbor"
        and district_yolo is not None
        and eff_pref_zone != "indoor"
    )
    climb_s = 1.8 if (target_district and district_yolo is not None) else 0.0
    if is_harbor_outdoor:
        homing.boat_aim_rel_xy = (0.82, 0.62)
        print(
            "[AUTO-MISSION] Прицел по корме лодок Зоны 2: boat_aim_rel_xy=(0.82, 0.62)",
            flush=True,
        )
    auto_mission: Optional[AutonomousMissionController] = (
        AutonomousMissionController(
            bearing_offset_deg=mission_bearing,
            preferred_zone=eff_pref_zone,
            auto_lock_conf=float(getattr(args, "auto_lock_conf", 0.35)),
            cruise_throttle=min(0.86, max(0.80, w_pwm_base - 0.01)),
            target_horizon_y=0.58,
            target_district=(target_district if district_yolo is not None else None),
            district_rel_xy=district_rel_xy,
            district_switch_frac=float(getattr(args, "district_switch_frac", 0.50)),
            climb_duration_s=climb_s,
            target_class=mission_target_class,
            min_district_switch_s=(4.0 if climb_s > 0.0 else 0.0),
            detail_handoff_s=(
                9.4
                if is_harbor_outdoor
                else (10.5 if target_district == "district_1_west_pier" else 0.0)
            ),
            hover_loiter_s=0.0,
        )
        if auto_mission_enabled
        else None
    )
    if auto_mission is not None and climb_s > 0.0:
        print(f"[AUTO-MISSION] Режим старт -> набор высоты {climb_s:.1f}s -> фокус на {target_district}", flush=True)
    ctrl_cfg = ControllerConfig(
        backend=ctrl_backend,
        require_game_focus=active_live,
        mouse_sensitivity_px=float(args.mouse_sens),
        # Quantized 18px ticks spaced 18ms apart match UE5 per-tick saturation, plus yaw->roll counter-roll FF.
        mouse_substeps=1,
        mouse_substep_interval_s=(0.018 if (is_kamikaze_rgb and not is_gamepad_rgb) else 0.0),
        yaw_pulse_max_s=(0.14 if is_kamikaze_rgb else 0.0),
        yaw_pulse_min_s=(0.055 if (is_kamikaze_rgb and not is_gamepad_rgb) else 0.0),
        yaw_pulse_cooldown_s=(0.18 if (is_kamikaze_rgb and not is_gamepad_rgb) else 0.0),
        mouse_tick_px=(18 if (is_kamikaze_rgb and not is_gamepad_rgb) else 0),
        yaw_roll_ff_px_per_s=(270.0 if (is_kamikaze_rgb and not is_gamepad_rgb) else 0.0),
        throttle_pwm_period_s=w_pwm_period,
        deadzone=(0.0 if (is_level_360 or is_kamikaze_rgb) else 0.05),
        smoothing_alpha=(0.65 if is_gamepad_rgb else (1.0 if (is_level_360 or is_kamikaze_rgb) else 0.35)),
        key_reassert_interval_s=(0.15 if is_kamikaze_rgb else 0.0),
    )
    controller = GameController(config=ctrl_cfg, enable_emergency_stop=args.live_control)

    yolo_imgsz_rgb = max(256, int(getattr(args, "yolo_imgsz", 416)))
    use_async_yolo = bool(is_kamikaze_rgb and (yolo is not None or district_yolo is not None) and not getattr(args, "sync_yolo", False))
    roll_est: Optional[VisualRollEstimator] = (
        VisualRollEstimator(
            work_w=128,
            max_corners=48,
            foe_min_inliers=14,
            foe_min_expansion_rate=0.35,
            foe_min_scale=1.035,
            foe_min_consecutive=2,
        )
        if is_kamikaze_rgb
        else None
    )
    vis_tracker: Optional[VisualTargetTracker] = (
        VisualTargetTracker(max_unanchored_s=4.5, point_lock_template_blend=0.08, search_pad_px=36)
        if is_kamikaze_rgb
        else None
    )

    def _run_kamikaze_rgb_yolo(frame_in: np.ndarray) -> List[Dict[str, Any]]:
        use_district_stage = bool(
            district_yolo is not None and auto_mission is not None and auto_mission.stage == "district"
        )
        active_model = district_yolo if use_district_stage else yolo
        if active_model is None:
            return []
        fh, fw = int(frame_in.shape[0]), int(frame_in.shape[1])
        cropped_rgb, x_off = _crop_kamikaze_4x3_with_offset(frame_in)
        raw_yolo = active_model.detect(
            np.ascontiguousarray(cropped_rgb[..., ::-1]),
            conf_threshold=(min(float(args.yolo_conf), 0.25) if use_district_stage else float(args.yolo_conf)),
            imgsz=yolo_imgsz_rgb,
        )
        if use_district_stage:
            return _standardize_district_yolo_detections(
                raw_yolo,
                img_w=fw,
                img_h=fh,
                x_offset=x_off,
            )
        return _standardize_kamikaze_rgb_yolo_detections(
            raw_yolo,
            img_w=fw,
            img_h=fh,
            x_offset=x_off,
            roi_norm=roi_norm,
            mask_hud_corners=thermal.mask_hud_corners,
            frame_rgb=frame_in,
            ignore_boats=ignore_boats,
            include_buildings=bool(auto_mission is not None and auto_mission.stage == "detail"),
        )

    if is_kamikaze_rgb and (district_yolo is not None or yolo is not None):
        t_warm = time.perf_counter()
        dummy_bgr = np.zeros((360, 480, 3), dtype=np.uint8)
        for m_name, m_obj in (("district", district_yolo), ("detail", yolo)):
            if m_obj is None:
                continue
            try:
                m_obj.detect(dummy_bgr, conf_threshold=0.5, imgsz=yolo_imgsz_rgb)
            except Exception as exc:
                print(f"[WARMUP] YOLO ({m_name}) warning: {exc}", flush=True)
        warm_ms = (time.perf_counter() - t_warm) * 1000.0
        print(f"[WARMUP] CUDA YOLO ready ({warm_ms:.0f}ms)", flush=True)

    yolo_max_hz = max(0.0, float(getattr(args, "yolo_max_hz", 4.5)))
    yolo_min_interval = (1.0 / yolo_max_hz) if yolo_max_hz > 0.0 else 0.0
    async_yolo: Optional[AsyncYoloWorker] = (
        AsyncYoloWorker(_run_kamikaze_rgb_yolo, min_interval_s=yolo_min_interval) if use_async_yolo else None
    )
    latest_yolo_dets: List[Dict[str, Any]] = []
    latest_yolo_frame: Optional[np.ndarray] = None
    last_yolo_ts: float = -1e9
    last_yolo_cap_ts: float = -1e9
    last_roll_valid_ts: float = -1e9
    prev_had_strong_steer: bool = False
    latest_recon_district_dets: List[Dict[str, Any]] = []
    last_recon_district_ts: float = -1e9
    last_recon_district_rgb_ts: float = -1e9
    last_saved_plan_confirmed: int = 0
    last_saved_plan_ts: float = -1e9
    last_win_refresh_ts: float = -1e9
    focus_loss_streak: int = 0
    view_loss_streak: int = 0
    pause_debug_saved: bool = False

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    blackbox: Optional[KamikazeFlightBlackBox] = (
        KamikazeFlightBlackBox(out_dir / "last_f6_run") if is_kamikaze_rgb else None
    )
    best_snapshot: Optional[np.ndarray] = None
    engage_snapshot: Optional[np.ndarray] = None
    best_count = -1
    last_f6_log_ts = -1e9
    last_engage_hud_ts = -1e9
    last_ptlock_retry_ts = -1e9
    last_strong_ref_bbox: Optional[Tuple[float, float, float, float]] = None
    last_strong_ref_ts: float = -1e9
    prev_target_log_sig: Optional[Tuple[str, float, float, str]] = None
    engage_start_ts: Optional[float] = None
    cap_backend_logged = False
    target_snap_idx = 0
    frames = 0
    affinity_applied = False
    hud_win_created = False
    win_name = (
        "Kamikaze Homing HUD (F12 / Q stop)"
        if is_kamikaze
        else "Thermal Recon HUD (F12 / Q stop)"
    )

    try:
        sound = SoundNotifier(enabled=not args.no_sound)
        if is_level_360 and patrol_ctrl is not None:
            total_goal: Optional[int] = (
                360 * patrol_ctrl.practice_rounds
                if patrol_ctrl.practice_rounds > 0
                else None
            )
            prog_title = f"Этаж {args.floor_tag} (360°)"
        else:
            total_goal = (
                patrol_ctrl.target_goal * patrol_ctrl.practice_rounds
                if (
                    patrol_ctrl is not None
                    and patrol_ctrl.pattern == "turret"
                    and patrol_ctrl.target_goal > 0
                    and patrol_ctrl.practice_rounds > 0
                )
                else None
            )
            if patrol_ctrl is not None and (
                patrol_ctrl.stationary_roi
                or (patrol_ctrl.sector_sweep and patrol_ctrl.practice_rounds != 1)
                or patrol_ctrl.practice_rounds != 1
            ):
                prog_title = "Тренировка турели"
            elif patrol_ctrl is not None:
                prog_title = "Разведка турелью"
            elif is_kamikaze_rgb:
                prog_title = "Камикадзе RGB"
            elif is_kamikaze:
                prog_title = "Камикадзе"
            else:
                prog_title = "Тепловизор"

        prev_det_count = 0
        prev_state = ""
        prev_total_conf = 0
        last_idle_neg_ts = -1e9
        final_done_msg: Optional[str] = None
        temporal_filter = (
            ThermalTemporalFilter(max_match_dist_px=28.0) if args.long_range else None
        )

        with ScreenCapture(
            monitor_index=args.monitor,
            target_size=(args.size[0], args.size[1]),
            auto_detect_window=True,
            preserve_hot_peaks=bool(args.long_range),
            prefer_dxgi=is_kamikaze_rgb,
            dxgi_target_fps=60,
        ) as cap:
            prev_t = time.perf_counter()
            ema_fps = 0.0
            last_bc_ts = -1e9
            cached_bc_act: Tuple[float, float, float, float] = (0.0, 0.0, 0.70, 0.0)
            bc_interval = 1.0 / max(1.0, float(getattr(args, "bc_fps", 4.0)))
            prev_engaged = bool(engage_state["engaged"])
            engage_lbl = str(args.engage_key).upper() if getattr(args, "engage_key", None) else "F6"
            engage_vk = _WIN32_VK_MAP.get(str(getattr(args, "engage_key", "") or "").strip().lower())
            prev_engage_vk_down = _is_win32_vk_down(engage_vk) if engage_vk is not None else False
            print(
                f"Started mode={args.mode} | backend={ctrl_backend} | "
                f"press F12 or Q to stop safely",
                flush=True,
            )
            cap_errors = 0
            with ReconConsoleProgress(
                total_targets=total_goal,
                title=prog_title,
                enabled=not args.no_progress,
            ) as progress:
                while not stop_flag["stop"] and not controller.emergency_stopped:
                    if engage_vk is not None:
                        vk_down = _is_win32_vk_down(engage_vk)
                        if vk_down and not prev_engage_vk_down:
                            if not (engage_vk in (0x12, 0xA4, 0xA5) and _is_win32_vk_down(0x09)):
                                _toggle_engage_state(engage_state)
                        prev_engage_vk_down = vk_down
                    if engage_state.get("toggled"):
                        engage_state["toggled"] = False
                        sound._play_tones(
                            (((1200, 85),) if engage_state["engaged"] else ((520, 90),)),
                            skip_if_busy=False,
                        )
                        if engage_state["engaged"]:
                            print(f"[{engage_lbl}] АВТО-АТАКА ВКЛ (убери пальцы с W и мыши)", flush=True)
                        else:
                            print(f"[{engage_lbl}] ОТМЕНА (ручной полёт)", flush=True)
                    t_cap_start = time.perf_counter()
                    try:
                        frame_rgb = cap.capture()
                        cap_errors = 0
                        if not cap_backend_logged:
                            cap_backend_logged = True
                            d_err = getattr(cap, "dxcam_error", "")
                            print(f"[CAPTURE] backend={cap.capture_backend}" + (f" ({d_err})" if d_err else ""), flush=True)
                    except Exception as exc:
                        cap_errors += 1
                        controller.neutral()
                        if policy_stacker is not None:
                            policy_stacker.reset()
                        last_bc_ts = -1e9
                        cached_bc_act = (0.0, 0.0, 0.70, 0.0)
                        progress.update(
                            completed=prev_total_conf,
                            status=f"ПАУЗА: нет доступа к экрану ({type(exc).__name__})",
                        )
                        if args.max_frames is not None and cap_errors >= max(3, int(args.max_frames)):
                            print(
                                f"Capture unavailable after {cap_errors} retries: {exc}",
                                flush=True,
                            )
                            break
                        time.sleep(0.25)
                        cap.refresh_window()
                        continue
                    now = time.perf_counter()
                    t_cap_ms = (now - t_cap_start) * 1000.0
                    t_yolo_ms = 0.0
                    t_hud_ms = 0.0
                    t_show_ms = 0.0
                    dt = max(1e-3, now - prev_t)
                    prev_t = now
                    inst_fps = 1.0 / dt
                    ema_fps = inst_fps if ema_fps == 0.0 else (0.8 * ema_fps + 0.2 * inst_fps)

                    h_f, w_f = frame_rgb.shape[:2]
                    require_focus = bool(args.live_control)
                    if is_kamikaze_rgb:
                        ok, pause_reason = should_process_kamikaze_rgb_frame(
                            frame_rgb,
                            require_game_focus=require_focus,
                        )
                    else:
                        ok, pause_reason = should_process_thermal_frame(
                            frame_rgb,
                            require_game_focus=require_focus,
                            require_thermal=not args.allow_non_thermal,
                        )

                    locked_idx: Optional[int] = None
                    hint: Optional[str] = None
                    save_snap = False
                    turret_done = False
                    turret_done_msg: Optional[str] = None
                    sector_report: Optional[ClockSectorReport] = None
                    frame_err_xy: Tuple[float, float] = (0.0, 0.0)
                    frame_homing_state: str = "idle"
                    frame_tgt_cls: str = "none"
                    frame_track_src: str = ""
                    frame_yolo_fresh: bool = False
                    frame_glide: bool = False
                    frame_tgt_bbox: Optional[List[float]] = None
                    frame_ty_n: Optional[float] = None
                    frame_tgt_w_px: Optional[float] = None
                    frame_tgt_h_px: Optional[float] = None
                    frame_tgt_h_norm: Optional[float] = None
                    roll_info = RollMotionEstimate(0.0, 0.0, (0.0, 0.0), 0, False)
                    if not is_kamikaze and district_yolo is not None:
                        if _is_rgb_color_frame(frame_rgb):
                            if (now - last_recon_district_ts) >= 0.5:
                                raw_d = district_yolo.detect(
                                    np.ascontiguousarray(frame_rgb[..., ::-1]),
                                    conf_threshold=float(args.yolo_conf),
                                    imgsz=max(640, int(getattr(args, "yolo_imgsz", 640))),
                                )
                                latest_recon_district_dets = _standardize_district_yolo_detections(
                                    raw_d,
                                    img_w=w_f,
                                    img_h=h_f,
                                    x_offset=0,
                                )
                                last_recon_district_ts = now
                                if latest_recon_district_dets:
                                    last_recon_district_rgb_ts = now
                        elif (now - last_recon_district_rgb_ts) > 15.0:
                            latest_recon_district_dets = []
                    if not ok:
                        controller.neutral()
                        is_focus_pause = (pause_reason == "ПАУЗА: кликните в игру")
                        if is_focus_pause:
                            focus_loss_streak += 1
                            view_loss_streak = 0
                        else:
                            focus_loss_streak = 0
                            view_loss_streak += 1
                            if (now - last_win_refresh_ts) >= 1.5:
                                cap.refresh_window()
                                last_win_refresh_ts = now
                        should_disengage = (focus_loss_streak >= 4) or (view_loss_streak >= 3)
                        if should_disengage:
                            was_engaged = bool(
                                is_kamikaze
                                and getattr(args, "engage_key", None)
                                and engage_state.get("engaged", False)
                            )
                            diag_note = ""
                            if is_kamikaze_rgb and not is_focus_pause:
                                fpv_s = kamikaze_fpv_stats(frame_rgb)
                                diag_note = (
                                    f" | frame={fpv_s['width']}x{fpv_s['height']} "
                                    f"L={fpv_s['left_mean']:.1f} R={fpv_s['right_mean']:.1f} C={fpv_s['center_mean']:.1f}"
                                )
                                if was_engaged or not pause_debug_saved:
                                    try:
                                        cv2.imwrite(
                                            str(out_dir / "pause_debug.jpg"),
                                            cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR),
                                        )
                                        pause_debug_saved = True
                                        diag_note += " (pause_debug.jpg)"
                                    except Exception:
                                        pass
                            # Auto-disengage on respawn/view-switch or sustained focus loss so drone never auto-launches!
                            if was_engaged:
                                with engage_state["lock"]:
                                    engage_state["engaged"] = False
                                    engage_state["toggled"] = False
                                prev_engaged = False
                                engage_start_ts = None
                                homing.reset()
                                print(f"[{engage_lbl}] СБРОС ({pause_reason}){diag_note}", flush=True)
                            if roll_est is not None:
                                roll_est.reset()
                            if vis_tracker is not None:
                                vis_tracker.reset()
                            if auto_mission is not None:
                                auto_mission.reset()
                            if async_yolo is not None:
                                async_yolo.clear()
                            latest_yolo_dets = []
                            latest_yolo_frame = None
                            last_yolo_ts = -1e9
                            last_yolo_cap_ts = -1e9
                            last_roll_valid_ts = -1e9
                            prev_had_strong_steer = False
                            prev_target_log_sig = None
                            if blackbox is not None and blackbox.is_active:
                                bb_sum = blackbox.finish_run(reason=f"paused:{pause_reason}")
                                if bb_sum is not None:
                                    print(
                                        f"[BLACKBOX] Сохранено: {blackbox.out_dir} "
                                        f"({bb_sum['duration_s']:.1f}s, {bb_sum['frames']} кадров, "
                                        f"sum_dy={bb_sum['sum_sent_dy']:+d}px, f6_strip.jpg + trace.jsonl)",
                                        flush=True,
                                    )
                        detections = []
                        dist_note = (
                            f" | Районы: {_format_recon_districts(latest_recon_district_dets)}"
                            if (not is_kamikaze and latest_recon_district_dets)
                            else ""
                        )
                        hint = f"{pause_reason}{dist_note}"
                        prev_det_count = 0
                        sound.reset_detection_count()
                        if temporal_filter is not None:
                            temporal_filter.reset()
                        if policy_stacker is not None:
                            policy_stacker.reset()
                        last_bc_ts = -1e9
                        cached_bc_act = (0.0, 0.0, 0.70, 0.0)
                        progress.update(completed=prev_total_conf, status=f"{pause_reason}{dist_note}")
                    else:
                        focus_loss_streak = 0
                        view_loss_streak = 0
                        pause_debug_saved = False
                        if is_kamikaze_rgb:
                            if roll_est is not None:
                                roll_info = roll_est.update(
                                    frame_rgb,
                                    dt=dt,
                                    allow_foe_update=(not prev_had_strong_steer),
                                )
                                if auto_mission is not None and auto_mission.is_climbing:
                                    roll_est.roll_deg = 0.0
                                    roll_est.roll_rate_dps = 0.0
                                    roll_info = RollMotionEstimate(
                                        0.0,
                                        0.0,
                                        roll_info.bg_shift_xy,
                                        roll_info.inliers,
                                        False,
                                        roll_info.scene_scale,
                                        None,
                                        None,
                                    )
                                else:
                                    if roll_info.valid:
                                        last_roll_valid_ts = now
                                    if (
                                        auto_mission is not None
                                        and not auto_mission.strike_locked
                                        and not bool(getattr(args, "no_roll_stabilize", False))
                                    ):
                                        hz_roll = estimate_horizon_roll_deg(frame_rgb)
                                        if hz_roll is not None:
                                            fused_roll = (
                                                (0.72 * roll_est.roll_deg + 0.28 * hz_roll)
                                                if roll_info.valid
                                                else (0.60 * roll_est.roll_deg + 0.40 * hz_roll)
                                            )
                                            roll_est.roll_deg = max(-60.0, min(60.0, fused_roll))
                                            roll_info = RollMotionEstimate(
                                                round(roll_est.roll_deg, 2),
                                                roll_info.roll_rate_dps,
                                                roll_info.bg_shift_xy,
                                                roll_info.inliers,
                                                True,
                                                roll_info.scene_scale,
                                                roll_info.foe_norm,
                                                roll_info.tti_s,
                                            )
                                            last_roll_valid_ts = now
                            if async_yolo is not None:
                                async_yolo.submit(frame_rgb, capture_ts=now)
                                y_res = async_yolo.poll_latest()
                                if y_res is not None:
                                    latest_yolo_dets = y_res.detections
                                    latest_yolo_frame = y_res.frame_rgb
                                    last_yolo_ts = y_res.done_ts
                                    last_yolo_cap_ts = y_res.capture_ts
                                    t_yolo_ms = y_res.infer_ms
                                    frame_yolo_fresh = True
                                detections = list(latest_yolo_dets) if (now - last_yolo_ts) < 1.0 else []
                            elif yolo is not None:
                                t_y0 = time.perf_counter()
                                latest_yolo_dets = _run_kamikaze_rgb_yolo(frame_rgb)
                                t_yolo_ms = (time.perf_counter() - t_y0) * 1000.0
                                latest_yolo_frame = frame_rgb
                                last_yolo_ts = now
                                last_yolo_cap_ts = now
                                frame_yolo_fresh = True
                                detections = list(latest_yolo_dets)
                            else:
                                detections = []
                        else:
                            detections = _detect_with_optional_yolo(
                                frame_rgb,
                                thermal,
                                yolo,
                                roi_norm=roi_norm,
                                yolo_conf=args.yolo_conf,
                                yolo_only=args.yolo_only,
                            )
                            if temporal_filter is not None:
                                detections = temporal_filter.filter(detections)
                        if not (is_kamikaze_rgb and bool(engage_state.get("engaged"))):
                            sector_report = analyze_clock_sectors(detections, frame_size=(w_f, h_f))
                            sec_compact = sector_report.format_compact_counts()
                        else:
                            sector_report = None
                            sec_compact = ""
                        if not detections:
                            sound.reset_detection_count()
                        sky_black_frac = 0.0 if is_kamikaze_rgb else float(np.mean(frame_rgb < 28))
                        if is_kamikaze:
                            pref_zone = None if args.zone == "all" else args.zone
                            if auto_mission is not None and mission_zone and args.zone == "all":
                                pref_zone = mission_zone
                            disengage_reason = "f6_off"
                            is_engaged = bool(engage_state["engaged"])
                            if _should_auto_disengage(is_engaged, engage_start_ts, now, max_engage_seconds):
                                lock = engage_state.get("lock")
                                if lock is not None:
                                    with lock:
                                        engage_state["engaged"] = False
                                        engage_state["toggled"] = False
                                else:
                                    engage_state["engaged"] = False
                                    engage_state["toggled"] = False
                                is_engaged = False
                                disengage_reason = "max_engage_timeout"
                                print(f"[SAFETY] Auto-disengage after {max_engage_seconds:.1f}s", flush=True)
                            just_engaged = bool(is_engaged and not prev_engaged)
                            if is_engaged != prev_engaged:
                                homing.reset()
                                prev_had_strong_steer = False
                                prev_target_log_sig = None
                                last_strong_ref_bbox = None
                                last_strong_ref_ts = -1e9
                                if roll_est is not None:
                                    roll_est.reset()
                                    roll_info = roll_est.update(frame_rgb, dt=dt, allow_foe_update=False)
                                    last_roll_valid_ts = -1e9
                                if vis_tracker is not None:
                                    vis_tracker.reset()
                                if auto_mission is not None:
                                    auto_mission.reset()
                                if is_engaged:
                                    engage_start_ts = now
                                    last_engage_hud_ts = now - 0.15
                                    last_ptlock_retry_ts = now
                                    controller.reset_throttle_stats()
                                    if blackbox is not None:
                                        blackbox.start_run(
                                            meta={
                                                "backend": ctrl_backend,
                                                "capture_backend": cap.capture_backend,
                                                "dxcam_error": getattr(cap, "dxcam_error", ""),
                                                "mouse_sens": float(args.mouse_sens),
                                                "yolo_conf": float(args.yolo_conf),
                                                "yolo_imgsz": yolo_imgsz_rgb,
                                                "async_yolo": use_async_yolo,
                                                "roll_stabilize": (not bool(getattr(args, "no_roll_stabilize", False))),
                                                "point_lock_enabled": (not bool(getattr(args, "no_point_lock", False))),
                                                "engage_key": engage_lbl,
                                                "has_policy": bool(policy_model is not None),
                                                "w_pwm_mode": w_pwm_mode,
                                                "w_pwm_base": (w_pwm_base if w_pwm_auto else None),
                                                "w_pwm_indoor_base": (w_pwm_indoor_base if w_pwm_auto else None),
                                                "ignore_boats": ignore_boats,
                                                "w_pwm_duty": w_pwm_duty,
                                                "w_pwm_period_s": w_pwm_period,
                                                "max_engage_seconds": max_engage_seconds,
                                                "experiment_tag": experiment_tag,
                                            }
                                        )
                                else:
                                    engage_start_ts = None
                                    last_ptlock_retry_ts = -1e9
                                    controller.neutral()
                                    last_bc_ts = -1e9
                                    cached_bc_act = (0.0, 0.0, 0.70, 0.0)
                                    if blackbox is not None and blackbox.is_active:
                                        bb_sum = blackbox.finish_run(reason=disengage_reason)
                                        if bb_sum is not None:
                                            print(
                                                f"[BLACKBOX] Сохранено: {blackbox.out_dir} "
                                                f"({bb_sum['duration_s']:.1f}s, {bb_sum['frames']} кадров, "
                                                f"sum_dy={bb_sum['sum_sent_dy']:+d}px, f6_strip.jpg + trace.jsonl)",
                                                flush=True,
                                            )
                            elif is_engaged and blackbox is not None and not blackbox.is_active:
                                engage_start_ts = now
                                last_engage_hud_ts = now - 0.15
                                last_ptlock_retry_ts = now
                                controller.reset_throttle_stats()
                                blackbox.start_run(
                                    meta={
                                        "backend": ctrl_backend,
                                        "capture_backend": cap.capture_backend,
                                        "dxcam_error": getattr(cap, "dxcam_error", ""),
                                        "mouse_sens": float(args.mouse_sens),
                                        "yolo_conf": float(args.yolo_conf),
                                        "yolo_imgsz": yolo_imgsz_rgb,
                                        "async_yolo": use_async_yolo,
                                        "roll_stabilize": (not bool(getattr(args, "no_roll_stabilize", False))),
                                        "point_lock_enabled": (not bool(getattr(args, "no_point_lock", False))),
                                        "engage_key": engage_lbl,
                                        "has_policy": bool(policy_model is not None),
                                        "w_pwm_mode": w_pwm_mode,
                                        "w_pwm_base": (w_pwm_base if w_pwm_auto else None),
                                        "w_pwm_indoor_base": (w_pwm_indoor_base if w_pwm_auto else None),
                                        "ignore_boats": ignore_boats,
                                        "w_pwm_duty": w_pwm_duty,
                                        "w_pwm_period_s": w_pwm_period,
                                        "max_engage_seconds": max_engage_seconds,
                                        "experiment_tag": experiment_tag,
                                    }
                                )
                            prev_engaged = is_engaged

                            has_bc_policy = policy_model is not None and policy_stacker is not None
                            raw_homing_targets = (
                                _select_kamikaze_rgb_homing_targets(
                                    detections,
                                    img_w=w_f,
                                    img_h=h_f,
                                    has_policy=has_bc_policy,
                                )
                                if is_kamikaze_rgb
                                else detections
                            )

                            # Bridge inter-YOLO frames & latency with multi-scale NCC tracker + Point-and-Lock (or Auto-Mission)
                            homing_targets = raw_homing_targets
                            point_lock_enabled = not bool(getattr(args, "no_point_lock", False))
                            if is_kamikaze_rgb and is_engaged and vis_tracker is not None:
                                if auto_mission is not None and not auto_mission.strike_locked:
                                    if auto_mission.stage == "district":
                                        dist_cands = [
                                            d for d in detections if str(d.get("detector_source", "")) == "district_yolo"
                                        ]
                                        dist_tgt = auto_mission.evaluate_district_guidance(
                                            dist_cands,
                                            frame_size=(w_f, h_f),
                                        )
                                        if auto_mission.district_reached:
                                            print(
                                                "[AUTO-MISSION] Район >= 50% экрана -> переключаюсь на детальный детектор!",
                                                flush=True,
                                            )
                                            if async_yolo is not None:
                                                async_yolo.clear()
                                            latest_yolo_dets = []
                                            last_yolo_ts = -1e9
                                            homing_targets = []
                                            frame_track_src = "detail_switch"
                                        elif dist_tgt is not None:
                                            homing_targets = [dist_tgt]
                                            frame_track_src = "district"
                                        else:
                                            homing_targets = []
                                            frame_track_src = "transit"
                                    else:
                                        auto_det: Optional[Dict[str, Any]] = None
                                        if (frame_yolo_fresh or (now - last_yolo_ts) < 0.45) and raw_homing_targets:
                                            auto_det = auto_mission.evaluate_yolo_autolock(
                                                raw_homing_targets,
                                                frame_size=(w_f, h_f),
                                            )
                                        if auto_det is not None:
                                            print(
                                                f"[AUTO-MISSION] ЗАХВАТ ЦЕЛИ: {auto_det.get('class_name', 'target')} "
                                                f"({float(auto_det.get('confidence', 0.0)):.0%}) -> ПИКИРОВАНИЕ!",
                                                flush=True,
                                            )
                                            anchor_frame = latest_yolo_frame if latest_yolo_frame is not None else frame_rgb
                                            vis_tracker.anchor(anchor_frame, auto_det, dt=dt, point_lock=False)
                                            prop = (
                                                vis_tracker.update(
                                                    frame_rgb,
                                                    dt=max(0.015, min(0.35, now - last_yolo_cap_ts)),
                                                    bg_shift_xy=roll_info.bg_shift_xy,
                                                    scene_scale=roll_info.scene_scale,
                                                )
                                                if (async_yolo is not None and latest_yolo_frame is not None and latest_yolo_frame is not frame_rgb)
                                                else None
                                            )
                                            chosen_auto = prop if prop is not None else auto_det
                                            homing_targets = [chosen_auto]
                                            detections = [chosen_auto] + [
                                                d for d in detections if tuple(d["bbox"]) != tuple(auto_det["bbox"])
                                            ]
                                            frame_track_src = "auto_yolo"
                                        else:
                                            bldg_tgt = auto_mission.evaluate_detail_building_guide(
                                                detections,
                                                frame_size=(w_f, h_f),
                                            )
                                            if bldg_tgt is not None:
                                                homing_targets = [bldg_tgt]
                                                frame_track_src = "detail_building"
                                            else:
                                                homing_targets = []
                                                frame_track_src = "detail_scan"
                                elif just_engaged and point_lock_enabled:
                                    # On F6 press: accept a confident YOLO box tightly near crosshair,
                                    # otherwise lock the visual patch directly under the crosshair!
                                    half_w = max(1.0, 0.5 * float(w_f))
                                    half_h = max(1.0, 0.5 * float(h_f))
                                    tight_cands = []
                                    if (now - last_yolo_ts) < 0.65:
                                        for d in raw_homing_targets:
                                            rad = math.hypot(
                                                (float(d["center"][0]) - half_w) / half_w,
                                                (float(d["center"][1]) - half_h) / half_h,
                                            )
                                            c_val = float(d.get("confidence", 0.0))
                                            if (rad <= 0.35 and c_val >= 0.32) or (rad <= 0.22 and c_val >= 0.25):
                                                tight_cands.append(d)
                                    init_yolo = (
                                        homing.select_target(
                                            tight_cands,
                                            frame_size=(w_f, h_f),
                                            preferred_zone=pref_zone,
                                            center_priority=True,
                                        )
                                        if tight_cands
                                        else None
                                    )
                                    if init_yolo is not None:
                                        anchor_fr = latest_yolo_frame if latest_yolo_frame is not None else frame_rgb
                                        vis_tracker.anchor(anchor_fr, init_yolo, dt=dt, point_lock=False)
                                        prop = (
                                            vis_tracker.update(
                                                frame_rgb,
                                                dt=max(0.015, min(0.35, now - last_yolo_cap_ts)),
                                                bg_shift_xy=roll_info.bg_shift_xy,
                                                scene_scale=roll_info.scene_scale,
                                            )
                                            if (async_yolo is not None and latest_yolo_frame is not None and latest_yolo_frame is not frame_rgb)
                                            else None
                                        )
                                        chosen_init = prop if prop is not None else init_yolo
                                        homing_targets = [chosen_init]
                                        detections = [chosen_init] + [
                                            d for d in detections if tuple(d["bbox"]) != tuple(init_yolo["bbox"])
                                        ]
                                        frame_track_src = "yolo+trk" if prop is not None else "yolo"
                                    else:
                                        pt_det = vis_tracker.anchor_crosshair(
                                            frame_rgb,
                                            zone=(pref_zone or "outdoor"),
                                        )
                                        if pt_det is not None:
                                            homing_targets = [pt_det]
                                            detections = [pt_det]
                                            frame_track_src = "ptlock"
                                        else:
                                            homing_targets = []
                                            frame_track_src = "none"
                                else:
                                    fresh_available = (
                                        (frame_yolo_fresh or (not vis_tracker.is_active and (now - last_yolo_ts) < 0.65))
                                        and bool(raw_homing_targets)
                                    )
                                    yolo_matched: Optional[Dict[str, Any]] = None
                                    if fresh_available:
                                        ref_bbox = (
                                            vis_tracker.current_bbox
                                            if (vis_tracker.is_active and vis_tracker.current_bbox is not None)
                                            else getattr(homing, "_locked_bbox", None)
                                        )
                                        if (
                                            ref_bbox is None
                                            and last_strong_ref_bbox is not None
                                            and (now - last_strong_ref_ts) <= 2.2
                                        ):
                                            ref_bbox = last_strong_ref_bbox
                                        if ref_bbox is not None:
                                            sol_up: Optional[Dict[str, Any]] = None
                                            if (
                                                auto_mission is not None
                                                and auto_mission.strike_locked
                                                and not (vis_tracker.is_active and vis_tracker.is_point_lock)
                                                and getattr(homing, "_locked_class", None) == "boat"
                                            ):
                                                sol_up = _find_soldier_upgrade_candidate(
                                                    raw_homing_targets,
                                                    ref_bbox,
                                                    (w_f, h_f),
                                                )
                                            if sol_up is not None:
                                                print(
                                                    f"[AUTO-MISSION] УТОЧНЕНИЕ ЦЕЛИ: boat -> soldier "
                                                    f"({float(sol_up.get('confidence', 0.0)):.0%})!",
                                                    flush=True,
                                                )
                                                homing.notify_target_switch("soldier")
                                                yolo_matched = sol_up
                                            else:
                                                # Protect active & terminal-coast tracks against distant or side corner jumps
                                                reanchor_src = raw_homing_targets
                                                if (
                                                    auto_mission is not None
                                                    and auto_mission.strike_locked
                                                    and getattr(homing, "_locked_class", None) == "soldier"
                                                ):
                                                    reanchor_src = [
                                                        d
                                                        for d in raw_homing_targets
                                                        if str(d.get("class_name", "")).strip().lower() == "soldier"
                                                    ]
                                                cont_cands = _filter_yolo_reanchor_candidates(
                                                    reanchor_src,
                                                    ref_bbox,
                                                    is_point_lock=bool(vis_tracker.is_active and vis_tracker.is_point_lock),
                                                )
                                                if (
                                                    not cont_cands
                                                    and vis_tracker.is_active
                                                    and not vis_tracker.is_point_lock
                                                    and vis_tracker.unanchored_s > 0.65
                                                    and vis_tracker.anchor_bbox is not None
                                                    and vis_tracker.current_bbox is not None
                                                    and math.hypot(
                                                        0.5 * (float(vis_tracker.current_bbox[0]) + float(vis_tracker.current_bbox[2]))
                                                        - 0.5 * (float(vis_tracker.anchor_bbox[0]) + float(vis_tracker.anchor_bbox[2])),
                                                        0.5 * (float(vis_tracker.current_bbox[1]) + float(vis_tracker.current_bbox[3]))
                                                        - 0.5 * (float(vis_tracker.anchor_bbox[1]) + float(vis_tracker.anchor_bbox[3])),
                                                    ) <= 36.0
                                                ):
                                                    cont_cands = _filter_yolo_reanchor_candidates(
                                                        reanchor_src,
                                                        vis_tracker.anchor_bbox,
                                                        is_point_lock=False,
                                                    )
                                                if cont_cands:
                                                    if len(cont_cands) > 1 and getattr(homing, "_locked_class", None) == "boat":
                                                        rx1_c, ry1_c, rx2_c, ry2_c = (float(v) for v in ref_bbox[:4])
                                                        rcx_c, rcy_c = 0.5 * (rx1_c + rx2_c), 0.5 * (ry1_c + ry2_c)
                                                        yolo_matched = max(
                                                            cont_cands,
                                                            key=lambda cand: (
                                                                _box_iou(tuple(float(v) for v in cand["bbox"][:4]), (rx1_c, ry1_c, rx2_c, ry2_c)),
                                                                -math.hypot(
                                                                    0.5 * (float(cand["bbox"][0]) + float(cand["bbox"][2])) - rcx_c,
                                                                    0.5 * (float(cand["bbox"][1]) + float(cand["bbox"][3])) - rcy_c,
                                                                ),
                                                            ),
                                                        )
                                                    else:
                                                        yolo_matched = homing.select_target(
                                                            cont_cands,
                                                            frame_size=(w_f, h_f),
                                                            preferred_zone=pref_zone,
                                                            center_priority=True,
                                                        )
                                        else:
                                            yolo_matched = homing.select_target(
                                                raw_homing_targets,
                                                frame_size=(w_f, h_f),
                                                preferred_zone=pref_zone,
                                                center_priority=True,
                                            )
                                    if yolo_matched is not None:
                                        anchor_frame = latest_yolo_frame if latest_yolo_frame is not None else frame_rgb
                                        anchored = vis_tracker.anchor(
                                            anchor_frame,
                                            yolo_matched,
                                            dt=max(0.03, now - last_yolo_cap_ts) if last_yolo_cap_ts > 0 else dt,
                                            point_lock=False,
                                        )
                                        if anchored and async_yolo is not None and latest_yolo_frame is not None and latest_yolo_frame is not frame_rgb:
                                            propagated = vis_tracker.update(
                                                frame_rgb,
                                                dt=max(0.015, min(0.35, now - last_yolo_cap_ts)),
                                                bg_shift_xy=roll_info.bg_shift_xy,
                                                scene_scale=roll_info.scene_scale,
                                            )
                                            if propagated is not None:
                                                homing_targets = [propagated]
                                                detections = [propagated] + [
                                                    d for d in detections if tuple(d["bbox"]) != tuple(yolo_matched["bbox"])
                                                ]
                                                frame_track_src = "yolo+trk"
                                            else:
                                                homing_targets = [yolo_matched]
                                                frame_track_src = "yolo"
                                        else:
                                            homing_targets = [yolo_matched]
                                            frame_track_src = "yolo"
                                    elif vis_tracker.is_active:
                                        tracked = vis_tracker.update(
                                            frame_rgb,
                                            dt=dt,
                                            bg_shift_xy=roll_info.bg_shift_xy,
                                            scene_scale=roll_info.scene_scale,
                                        )
                                        if tracked is not None:
                                            homing_targets = [tracked]
                                            detections = [tracked]
                                            frame_track_src = "ptlock" if vis_tracker.is_point_lock else "trk"
                                        else:
                                            homing_targets = []
                                            frame_track_src = "coast"
                                    else:
                                        homing_targets = []
                                        frame_track_src = "none"
                                        if (
                                            point_lock_enabled
                                            and not raw_homing_targets
                                            and engage_start_ts is not None
                                            and (now - engage_start_ts) <= 2.0
                                            and (now - last_ptlock_retry_ts) >= 0.25
                                        ):
                                            last_ptlock_retry_ts = now
                                            pt_retry = vis_tracker.anchor_crosshair(
                                                frame_rgb,
                                                zone=(pref_zone or "outdoor"),
                                            )
                                            if pt_retry is not None:
                                                homing_targets = [pt_retry]
                                                detections = [pt_retry]
                                                frame_track_src = "ptlock"
                                    if homing_targets:
                                        _lead_t = homing_targets[0]
                                        _lead_bb = _lead_t.get("bbox")
                                        _lead_cls = str(_lead_t.get("class_name", "")).strip().lower()
                                        if (
                                            _lead_bb is not None
                                            and len(_lead_bb) >= 4
                                            and _lead_cls not in ("soldier", "window_opening")
                                            and max(float(_lead_bb[2]) - float(_lead_bb[0]), float(_lead_bb[3]) - float(_lead_bb[1])) >= 65.0
                                        ):
                                            last_strong_ref_bbox = (
                                                float(_lead_bb[0]),
                                                float(_lead_bb[1]),
                                                float(_lead_bb[2]),
                                                float(_lead_bb[3]),
                                            )
                                            last_strong_ref_ts = now

                            if not is_engaged:
                                preview_tgt = homing.select_target(
                                    homing_targets,
                                    frame_size=(w_f, h_f),
                                    preferred_zone=pref_zone,
                                    center_priority=is_kamikaze_rgb,
                                )
                                if preview_tgt is not None:
                                    frame_tgt_cls = str(preview_tgt.get("class_name", "target"))
                                    pcx, pcy = float(preview_tgt["center"][0]), float(preview_tgt["center"][1])
                                    frame_err_xy = (
                                        round((pcx - w_f * 0.5) / max(1.0, w_f * 0.5), 4),
                                        round((pcy - h_f * 0.5) / max(1.0, h_f * 0.5), 4),
                                    )
                                    (
                                        frame_tgt_bbox,
                                        frame_ty_n,
                                        frame_tgt_w_px,
                                        frame_tgt_h_px,
                                        frame_tgt_h_norm,
                                    ) = _extract_target_geometry(preview_tgt, w_f, h_f)
                                    frame_homing_state = "preview"
                                    for i, d in enumerate(detections):
                                        if tuple(d["bbox"]) == tuple(preview_tgt["bbox"]):
                                            locked_idx = i
                                            break
                                if len(detections) > prev_det_count:
                                    sound.play_target_detected(count=len(detections))
                                progress.update(
                                    completed=len(detections),
                                    status=f"ОЖИДАНИЕ ({engage_lbl}=АВТО) | Целей:{len(detections)} | FPS:{ema_fps:.1f}",
                                )
                                hint = f"ОЖИДАНИЕ ({engage_lbl}=ЗАХВАТ и АТАКА)"
                            elif is_kamikaze_rgb and auto_mission is not None and not auto_mission.strike_locked and (frame_track_src in ("district", "detail_building") or not homing_targets):
                                roll_deg_arg = (
                                    roll_info.roll_deg
                                    if (
                                        not bool(getattr(args, "no_roll_stabilize", False))
                                        and roll_info.valid
                                    )
                                    else None
                                )
                                hz_y = estimate_horizon_y_norm(frame_rgb)
                                hz_str = f"{hz_y:.2f}" if hz_y is not None else "--"
                                if frame_track_src in ("district", "detail_building") and homing_targets:
                                    dist_d = homing_targets[0]
                                    is_detail_bldg = frame_track_src == "detail_building"
                                    t_out = auto_mission.compute_district_cruise_action(
                                        dist_d,
                                        frame_size=(w_f, h_f),
                                        dt=dt,
                                        roll_deg=roll_deg_arg,
                                        roll_rate_dps=roll_info.roll_rate_dps,
                                        horizon_y_norm=hz_y,
                                        target_hy=(0.43 if is_detail_bldg else None),
                                        cruise_up_override=(0.66 if is_detail_bldg else None),
                                    )
                                    fwd, rgt, up_v, yaw_v = _scale_acro_action_for_dt(
                                        t_out.forward,
                                        t_out.right,
                                        t_out.up,
                                        t_out.yaw,
                                        dt=dt,
                                        ref_dt=0.10,
                                        min_throttle=(0.62 if is_detail_bldg else 0.70),
                                        max_pitch_roll=(0.85 if t_out.phase == "flare_brake" else 0.60),
                                    )
                                    if args.live_control:
                                        controller.move(fwd, rgt, up_v, yaw_v)
                                    prev_had_strong_steer = (
                                        abs(fwd) > 0.15 or abs(yaw_v) > 0.15 or abs(rgt) > 0.12
                                    )
                                    dc = dist_d.get("center") or (0.5 * w_f, 0.5 * h_f)
                                    ex_d = max(-1.0, min(1.0, (float(dc[0]) - 0.5 * w_f) / max(1.0, 0.5 * w_f)))
                                    ey_d = max(-1.0, min(1.0, (float(dc[1]) - 0.5 * h_f) / max(1.0, 0.5 * h_f)))
                                    frame_err_xy = (round(ex_d, 4), round(ey_d, 4))
                                    frame_homing_state = "detail_building" if is_detail_bldg else "district_cruise"
                                    frame_track_src = "detail_building" if is_detail_bldg else "district"
                                    frame_tgt_cls = str(dist_d.get("class_name", "district"))
                                    (
                                        frame_tgt_bbox,
                                        frame_ty_n,
                                        frame_tgt_w_px,
                                        frame_tgt_h_px,
                                        frame_tgt_h_norm,
                                    ) = _extract_target_geometry(dist_d, w_f, h_f)
                                    for i, d in enumerate(detections):
                                        if tuple(d["bbox"]) == tuple(dist_d["bbox"]):
                                            locked_idx = i
                                            break
                                    lock_lbl = resolve_kamikaze_lock_status(
                                        homing_state=frame_homing_state,
                                        track_src=frame_track_src,
                                        auto_mission=auto_mission,
                                        target=dist_d,
                                    )
                                    tgt_telemetry, cur_sig = format_target_console_telemetry(
                                        dist_d,
                                        frame_w=w_f,
                                        frame_h=h_f,
                                        lock_status=lock_lbl,
                                        tti_s=roll_info.tti_s,
                                        det_count=len(detections),
                                    )
                                    prev_target_log_sig, switch_msg = track_target_switch_event(
                                        prev_target_log_sig,
                                        cur_sig,
                                        tgt_telemetry,
                                    )
                                    if switch_msg is not None:
                                        print(switch_msg, flush=True)
                                    if (now - last_f6_log_ts) >= 0.50:
                                        last_f6_log_ts = now
                                        c_tel = controller.get_telemetry()
                                        print(
                                            f"[{engage_lbl}] {frame_homing_state} {tgt_telemetry} "
                                            f"hz={hz_str} ex={ex_d:+.2f} ey={ey_d:+.2f} "
                                            f"roll={roll_info.roll_deg:+.1f}° | "
                                            f"W={up_v:.2f} AD={yaw_v:+.2f} "
                                            f"dx={c_tel['sent_dx']:+d} dy={c_tel['sent_dy']:+d}px "
                                            f"keys={''.join(c_tel['held_keys']).upper() or '-'} | FPS={ema_fps:.1f}",
                                            flush=True,
                                        )
                                    hud_lbl = "DETAIL-BLDG" if is_detail_bldg else "DIST-CRUISE"
                                    hint = f"{hud_lbl} [{frame_tgt_cls}] hz={hz_str} W={up_v:.2f} AD={yaw_v:+.2f}"
                                else:
                                    hover_guide = (
                                        auto_mission.evaluate_hover_boat_guide(
                                            raw_homing_targets,
                                            frame_size=(w_f, h_f),
                                        )
                                        if auto_mission.is_hover_loitering
                                        else None
                                    )
                                    t_out = auto_mission.compute_transit_action(
                                        dt=dt,
                                        roll_deg=roll_deg_arg,
                                        roll_rate_dps=roll_info.roll_rate_dps,
                                        horizon_y_norm=hz_y,
                                        guide_det=hover_guide,
                                    )
                                    fwd, rgt, up_v, yaw_v = _scale_acro_action_for_dt(
                                        t_out.forward,
                                        t_out.right,
                                        t_out.up,
                                        t_out.yaw,
                                        dt=dt,
                                        ref_dt=0.10,
                                        min_throttle=(
                                            -1.0
                                            if t_out.phase in ("flare_brake", "hover_scan")
                                            else (0.80 if t_out.phase == "climb" else 0.62)
                                        ),
                                        max_pitch_roll=(0.85 if t_out.phase == "flare_brake" else 0.60),
                                    )
                                    if args.live_control:
                                        controller.move(fwd, rgt, up_v, yaw_v)
                                    prev_had_strong_steer = (
                                        abs(fwd) > 0.15 or abs(yaw_v) > 0.15 or abs(rgt) > 0.12
                                    )
                                    frame_homing_state = f"transit_{t_out.phase}"
                                    frame_track_src = f"transit_{t_out.phase}"
                                    frame_tgt_cls = "searching"
                                    if (now - last_f6_log_ts) >= 0.50:
                                        last_f6_log_ts = now
                                        c_tel = controller.get_telemetry()
                                        lock_lbl = resolve_kamikaze_lock_status(
                                            homing_state=frame_homing_state,
                                            track_src=frame_track_src,
                                            auto_mission=auto_mission,
                                            target=None,
                                        )
                                        tgt_telemetry, _ = format_target_console_telemetry(
                                            None,
                                            frame_w=w_f,
                                            frame_h=h_f,
                                            lock_status=lock_lbl,
                                            det_count=len(detections),
                                        )
                                        print(
                                            f"[{engage_lbl}] {frame_homing_state} {tgt_telemetry} hz={hz_str} "
                                            f"roll={roll_info.roll_deg:+.1f}° | "
                                            f"W={up_v:.2f} AD={yaw_v:+.2f} "
                                            f"dx={c_tel['sent_dx']:+d} dy={c_tel['sent_dy']:+d}px "
                                            f"keys={''.join(c_tel['held_keys']).upper() or '-'} | FPS={ema_fps:.1f}",
                                            flush=True,
                                        )
                                    hint = f"AUTO-{t_out.phase.upper()} hz={hz_str} W={up_v:.2f} AD={yaw_v:+.2f}"
                            elif is_kamikaze_rgb and not homing_targets and policy_model is not None and policy_stacker is not None:
                                if (now - last_bc_ts) >= bc_interval:
                                    obs_stacked = policy_stacker.push_and_build(frame_rgb)
                                    act, _ = policy_model.predict(obs_stacked, deterministic=True)
                                    act_clipped = np.clip(np.asarray(act, dtype=np.float32), -1.0, 1.0)
                                    cached_bc_act = (
                                        float(act_clipped[0]),
                                        float(act_clipped[1]),
                                        float(act_clipped[2]),
                                        float(act_clipped[3]),
                                    )
                                    last_bc_ts = now
                                fwd, rgt, up_v, yaw_v = _scale_acro_action_for_dt(
                                    *cached_bc_act,
                                    dt=dt,
                                    ref_dt=bc_interval,
                                    min_throttle=0.35,
                                    max_pitch_roll=0.45,
                                )
                                if args.live_control:
                                    controller.move(fwd, rgt, up_v, yaw_v)
                                frame_homing_state = "bc_cruise"
                                progress.update(
                                    completed=len(detections),
                                    status=f"BC-RGB | W={up_v:+.2f} AD={yaw_v:+.2f} | FPS:{ema_fps:.1f}",
                                )
                                tag = "BC-LIVE" if args.live_control else "BC-DRY"
                                hint = f"{tag} W={up_v:+.2f} AD={yaw_v:+.2f} P={fwd:+.2f} R={rgt:+.2f}"
                            else:
                                roll_deg_arg: Optional[float] = None
                                if (
                                    is_kamikaze_rgb
                                    and not bool(getattr(args, "no_roll_stabilize", False))
                                    and (roll_info.valid or (now - last_roll_valid_ts) < 0.5)
                                ):
                                    roll_deg_arg = roll_info.roll_deg
                                tracker_owned = frame_track_src in ("yolo+trk", "trk", "ptlock")
                                out = (
                                    homing.compute_acro_action(
                                        homing_targets,
                                        frame_size=(w_f, h_f),
                                        preferred_zone=pref_zone,
                                        dt=dt,
                                        roll_deg=roll_deg_arg,
                                        roll_rate_dps=roll_info.roll_rate_dps,
                                        bg_shift_xy=((0.0, 0.0) if tracker_owned else roll_info.bg_shift_xy),
                                        foe_norm=roll_info.foe_norm,
                                        tti_s=roll_info.tti_s,
                                        scene_scale=roll_info.scene_scale,
                                        lead_s=0.10,
                                        smith_delay_s=0.12,
                                        base_ref_y=0.048,
                                    )
                                    if is_kamikaze_rgb
                                    else homing.compute_action(homing_targets, frame_size=(w_f, h_f), preferred_zone=pref_zone, dt=dt)
                                )
                                if is_kamikaze_rgb:
                                    if is_gamepad_rgb:
                                        # Analog Xbox 360 sticks: continuous angular rates + proportional throttle!
                                        frame_glide = False
                                        cmd_fwd = max(-0.45, min(0.45, float(out.forward) * 0.45))
                                        cmd_rgt = max(-0.35, min(0.35, float(out.right) * 0.65))
                                        cmd_yaw = max(-0.55, min(0.55, float(out.yaw) * 0.55))
                                        ey_cur = float(out.error_xy[1])
                                        base_thr = 0.58 if out.profile == "acro_indoor" else 0.66
                                        cmd_up = max(0.35, min(0.85, base_thr - 0.50 * ey_cur))
                                    else:
                                        urg_dive = bool(float(out.error_xy[1]) > 0.22 and float(out.forward) < -0.45)
                                        if w_pwm_duty is not None:
                                            frame_glide = False
                                            cmd_fwd, cmd_rgt, cmd_up, cmd_yaw = _scale_acro_action_for_dt(
                                                out.forward,
                                                out.right,
                                                float(w_pwm_duty),
                                                out.yaw,
                                                dt=dt,
                                                ref_dt=0.10,
                                                min_throttle=0.0,
                                                max_pitch_roll=(0.78 if urg_dive else 0.58),
                                            )
                                        elif w_pwm_auto:
                                            frame_glide = False
                                            if auto_mission is not None and auto_mission.strike_locked and out.profile != "acro_indoor":
                                                if getattr(homing, "_locked_class", None) == "soldier":
                                                    cur_base = min(w_pwm_base, 0.70) if is_harbor_outdoor else min(w_pwm_base, 0.74)
                                                    cur_max = 0.78 if is_harbor_outdoor else 0.84
                                                    eff_kp = 0.95
                                                    eff_steep_ey = 0.12
                                                    eff_steep_min = 0.32
                                                    eff_coast_min = 0.48
                                                elif is_harbor_outdoor and getattr(homing, "_locked_class", None) == "boat":
                                                    cur_base = min(w_pwm_base, 0.72)
                                                    cur_max = 0.82
                                                    eff_kp = 0.85
                                                    eff_steep_ey = 0.18
                                                    eff_steep_min = 0.36
                                                    eff_coast_min = 0.52
                                                else:
                                                    cur_base = min(w_pwm_base, 0.76)
                                                    cur_max = 0.86
                                                    eff_kp = 0.85
                                                    eff_steep_ey = 0.18
                                                    eff_steep_min = 0.38
                                                    eff_coast_min = 0.55
                                            else:
                                                cur_base = w_pwm_indoor_base if out.profile == "acro_indoor" else w_pwm_base
                                                cur_max = 0.85 if out.profile == "acro_indoor" else 0.92
                                                eff_kp = 0.70
                                                eff_steep_ey = 0.20
                                                eff_steep_min = 0.0
                                                eff_coast_min = 0.0
                                            if out.state == "locked":
                                                auto_w = KamikazeHomingController.compute_w_pwm_duty(
                                                    ey=float(out.error_xy[1]),
                                                    dey=float(homing.last_error_vel[1]),
                                                    base_duty=cur_base,
                                                    max_duty=cur_max,
                                                    kp=eff_kp,
                                                    steep_dive_min_duty=eff_steep_min,
                                                    steep_dive_ey=eff_steep_ey,
                                                )
                                            elif out.state == "coasting" and float(out.error_xy[1]) > 0.20:
                                                auto_w = KamikazeHomingController.compute_w_pwm_duty(
                                                    ey=float(out.error_xy[1]),
                                                    dey=0.0,
                                                    base_duty=cur_base,
                                                    max_duty=cur_max,
                                                    kp=eff_kp,
                                                    steep_dive_min_duty=eff_coast_min,
                                                    steep_dive_ey=eff_steep_ey,
                                                )
                                            else:
                                                auto_w = cur_base
                                            cmd_fwd, cmd_rgt, cmd_up, cmd_yaw = _scale_acro_action_for_dt(
                                                out.forward,
                                                out.right,
                                                auto_w,
                                                out.yaw,
                                                dt=dt,
                                                ref_dt=0.10,
                                                min_throttle=0.0,
                                                max_pitch_roll=(
                                                    0.62
                                                    if (
                                                        auto_mission is not None
                                                        and auto_mission.strike_locked
                                                        and getattr(homing, "_locked_class", None) == "soldier"
                                                        and out.profile != "acro_indoor"
                                                    )
                                                    else (0.78 if urg_dive else 0.58)
                                                ),
                                            )
                                        else:
                                            frame_glide = bool(out.up <= 0.05)
                                            cmd_fwd, cmd_rgt, cmd_up, cmd_yaw = _scale_acro_action_for_dt(
                                                out.forward,
                                                out.right,
                                                out.up,
                                                out.yaw,
                                                dt=dt,
                                                ref_dt=0.10,
                                                min_throttle=(0.0 if frame_glide else 0.60),
                                                max_pitch_roll=(0.78 if urg_dive else 0.58),
                                            )
                                    prev_had_strong_steer = (
                                        abs(cmd_fwd) > 0.15 or abs(cmd_rgt) > 0.12 or abs(cmd_yaw) > 0.15
                                    )
                                else:
                                    cmd_fwd, cmd_rgt, cmd_up, cmd_yaw = out.forward, out.right, out.up, out.yaw
                                if args.live_control:
                                    controller.move(cmd_fwd, cmd_rgt, cmd_up, cmd_yaw)
                                    if is_kamikaze_rgb and not is_gamepad_rgb:
                                        homing.record_sent_mouse_pitch(
                                            int(controller.get_telemetry()["emitted_dy"])
                                        )
                                frame_err_xy = out.error_xy
                                frame_homing_state = out.state
                                frame_tgt_cls = str(out.target.get("class_name", "none")) if out.target else "none"
                                (
                                    frame_tgt_bbox,
                                    frame_ty_n,
                                    frame_tgt_w_px,
                                    frame_tgt_h_px,
                                    frame_tgt_h_norm,
                                ) = _extract_target_geometry(out.target, w_f, h_f)
                                if is_kamikaze_rgb:
                                    lock_lbl = resolve_kamikaze_lock_status(
                                        homing_state=out.state,
                                        track_src=frame_track_src,
                                        auto_mission=auto_mission,
                                        target=out.target,
                                    )
                                    tgt_telemetry, cur_sig = format_target_console_telemetry(
                                        out.target,
                                        frame_w=w_f,
                                        frame_h=h_f,
                                        lock_status=lock_lbl,
                                        tti_s=roll_info.tti_s,
                                        det_count=len(detections),
                                    )
                                    if out.state == "coasting" and cur_sig is None and prev_target_log_sig is not None:
                                        cur_sig = (prev_target_log_sig[0], prev_target_log_sig[1], prev_target_log_sig[2], lock_lbl)
                                    prev_target_log_sig, switch_msg = track_target_switch_event(
                                        prev_target_log_sig,
                                        cur_sig,
                                        tgt_telemetry,
                                    )
                                    if switch_msg is not None:
                                        print(switch_msg, flush=True)
                                    if (now - last_f6_log_ts) >= 0.50:
                                        last_f6_log_ts = now
                                        c_tel = controller.get_telemetry()
                                        print(
                                            f"[{engage_lbl}] {out.state}({frame_track_src or '-'}) {tgt_telemetry} "
                                            f"ex={out.error_xy[0]:+.2f} ey={out.error_xy[1]:+.2f} "
                                            f"roll={roll_info.roll_deg:+.1f}° | "
                                            f"W={cmd_up:.2f} AD={cmd_yaw:+.2f} "
                                            f"dx={c_tel['sent_dx']:+d} dy={c_tel['sent_dy']:+d}px "
                                            f"keys={''.join(c_tel['held_keys']).upper() or '-'} | FPS={ema_fps:.1f}",
                                            flush=True,
                                        )
                                if out.target is not None:
                                    for i, d in enumerate(detections):
                                        if tuple(d["bbox"]) == tuple(out.target["bbox"]):
                                            locked_idx = i
                                            break
                                if len(detections) > prev_det_count:
                                    sound.play_target_detected(count=len(detections))
                                if not (is_kamikaze_rgb and is_engaged):
                                    progress.update(
                                        completed=len(detections),
                                        status=f"{sec_compact} | Целей:{len(detections)} | FPS:{ema_fps:.1f}",
                                    )
                                if is_kamikaze_rgb:
                                    tag = "ACRO-LIVE" if args.live_control else "ACRO-DRY"
                                    hint = f"{tag} [{out.state}/{out.profile}] W={cmd_up:+.2f} P={cmd_fwd:+.2f} R={cmd_rgt:+.2f} AD={cmd_yaw:+.2f}"
                                else:
                                    tag = "LIVE" if args.live_control else "DRY-RUN"
                                    hint = f"{tag} [{out.state}/{out.profile}] fwd={out.forward:.2f} yaw={out.yaw:+.2f} up={out.up:+.2f}"
                        else:
                            reg_detections = (
                                _attach_recon_district_addresses(detections, latest_recon_district_dets)
                                if latest_recon_district_dets
                                else detections
                            )
                            sx, sy = tactical_map.spawn_point
                            coordinator.register_detections(
                                reg_detections,
                                frame_size=(w_f, h_f),
                                drone_x=sx,
                                drone_y=sy,
                                heading_deg=tactical_map.spawn_heading_deg,
                            )
                            summ = coordinator.summary()
                            if summ["confirmed_total"] > 0 and (
                                summ["confirmed_total"] != last_saved_plan_confirmed
                                or (now - last_saved_plan_ts) >= 3.0
                            ):
                                coordinator.save_mission_plan(out_dir / "recon_targets.json")
                                if summ["confirmed_total"] > last_saved_plan_confirmed:
                                    confirmed_list = [t for t in coordinator._targets.values() if t.confirmed]
                                    if confirmed_list:
                                        latest_t = max(confirmed_list, key=lambda t: int(t.target_id))
                                        print(
                                            f"[RECON] Цель #{latest_t.target_id} подтверждена "
                                            f"({latest_t.zone}, район={latest_t.district_name}, rel={latest_t.district_rel_xy}) -> recon_targets.json",
                                            flush=True,
                                        )
                                last_saved_plan_confirmed = int(summ["confirmed_total"])
                                last_saved_plan_ts = now
                            if patrol_ctrl is not None:
                                cmd = patrol_ctrl.step(
                                    detections,
                                    frame_size=(w_f, h_f),
                                    dt=dt,
                                    sky_black_frac=sky_black_frac,
                                )
                                if (
                                    collector is not None
                                    and cmd.save_training_sample
                                    and sky_black_frac < 0.52
                                ):
                                    if detections:
                                        collector.save_sample(
                                            frame_rgb,
                                            detections,
                                            stage=cmd.sample_stage or "zoom",
                                            sector_report=sector_report,
                                        )
                                        if not is_level_360:
                                            collector.save_negative_sector_sample(
                                                frame_rgb,
                                                detections,
                                                sector_report,
                                                roi_norm=roi_norm,
                                            )
                                    elif is_level_360:
                                        if collector.neg_count < max(35, int(collector.pos_count * 1.5) + 20):
                                            collector.save_full_negative_sample(
                                                frame_rgb,
                                                stage=cmd.sample_stage or f"{args.floor_tag}_neg",
                                                sector_report=sector_report,
                                            )
                                if args.live_control:
                                    if cmd.done:
                                        controller.neutral()
                                    else:
                                        controller.move(cmd.forward, cmd.right, cmd.up, cmd.yaw)
                                        if cmd.wheel_notches != 0:
                                            controller.scroll_wheel(cmd.wheel_notches)
                                        if cmd.key_press:
                                            controller.backend.press_button(cmd.key_press, duration=cmd.key_duration)
                                if cmd.locked_target is not None:
                                    for i, d in enumerate(detections):
                                        if tuple(d["bbox"]) == tuple(cmd.locked_target["bbox"]):
                                            locked_idx = i
                                            break
                                save_snap = cmd.save_target_snapshot
                                turret_done = bool(cmd.done)
                                if cmd.state.startswith("turret_"):
                                    is_train = (
                                        patrol_ctrl.stationary_roi
                                        or (patrol_ctrl.sector_sweep and patrol_ctrl.practice_rounds != 1)
                                        or patrol_ctrl.practice_rounds != 1
                                    )
                                    tag = (
                                        ("TURRET-TRAIN" if is_train else "TURRET-LIVE")
                                        if args.live_control
                                        else ("TURRET-TRAIN-DRY" if is_train else "TURRET-DRY")
                                    )
                                    cal = patrol_ctrl.export_calibration()
                                    cur_total_conf = int(cal["total_confirmations"])
                                    rounds_lbl = "∞" if patrol_ctrl.practice_rounds == 0 else str(patrol_ctrl.practice_rounds)

                                    if (cmd.state == "turret_aim" and prev_state != "turret_aim") or (
                                        len(detections) > prev_det_count
                                    ):
                                        sound.play_target_detected(count=max(1, len(detections)))
                                    if cur_total_conf > prev_total_conf:
                                        sound.play_target_confirmed()
                                    if turret_done:
                                        sound.play_complete()

                                    parts = [f"{tag} [{cmd.state}]"]
                                    if is_train:
                                        parts.append(f"Р:{cmd.round_index}/{rounds_lbl}")
                                    parts.append(f"Цели:{cmd.confirmed_count}/{cmd.target_goal}")
                                    parts.append(f"gain={patrol_ctrl.mouse_x_gain:.2f}")
                                    if cal["mean_aim_error_px"] is not None:
                                        parts.append(f"ош={cal['mean_aim_error_px']:.0f}px")
                                    if collector is not None:
                                        parts.append(f"кадры=+{collector.pos_count}/-{collector.neg_count}")
                                    hint = " ".join(parts)

                                    con_parts = [
                                        f"[{cmd.state}] Р:{cmd.round_index}/{rounds_lbl}",
                                        f"Цели:{cmd.confirmed_count}/{cmd.target_goal}",
                                        f"| {sec_compact}",
                                        f"| FPS:{ema_fps:.1f} | gain:{patrol_ctrl.mouse_x_gain:.2f}",
                                    ]
                                    if cal["mean_aim_error_px"] is not None:
                                        con_parts.append(f"| ош:{cal['mean_aim_error_px']:.0f}px")
                                    if collector is not None:
                                        con_parts.append(f"| кадры:+{collector.pos_count}/-{collector.neg_count}")
                                    progress.update(
                                        completed=cur_total_conf,
                                        status=" ".join(con_parts),
                                        force=(cur_total_conf != prev_total_conf or turret_done),
                                    )
                                    prev_state = cmd.state
                                    prev_total_conf = cur_total_conf
                                elif cmd.state.startswith("level_"):
                                    cal = patrol_ctrl.export_calibration()
                                    rounds_lbl = (
                                        "∞"
                                        if patrol_ctrl.practice_rounds == 0
                                        else str(patrol_ctrl.practice_rounds)
                                    )
                                    if len(detections) > prev_det_count:
                                        sound.play_target_detected(count=len(detections))
                                    if turret_done:
                                        sound.play_complete()

                                    deg_done = (
                                        360 * int(cal["rounds_completed"])
                                        if turret_done
                                        else (cmd.round_index - 1) * 360 + int(round(cmd.sweep_deg))
                                    )
                                    tag = "FLOOR-LIVE" if args.live_control else "FLOOR-DRY"
                                    parts = [
                                        f"{tag} [{cmd.state}] К:{cmd.round_index}/{rounds_lbl}",
                                        f"Курс:{cmd.heading_deg:.0f}° ({cmd.sweep_deg:.0f}/360°)",
                                    ]
                                    if collector is not None:
                                        parts.append(f"кадры=+{collector.pos_count}/-{collector.neg_count}")
                                    hint = " ".join(parts)

                                    con_parts = [
                                        f"[{cmd.state}] К:{cmd.round_index}/{rounds_lbl}",
                                        f"Курс:{cmd.heading_deg:.0f}° ({cmd.sweep_deg:.0f}/360°)",
                                        f"| {sec_compact} | FPS:{ema_fps:.1f}",
                                    ]
                                    if collector is not None:
                                        con_parts.append(f"| кадры:+{collector.pos_count}/-{collector.neg_count}")
                                    progress.update(
                                        completed=deg_done,
                                        status=" ".join(con_parts),
                                        force=(turret_done or cmd.save_training_sample),
                                    )
                                    prev_state = cmd.state
                                else:
                                    if len(detections) > prev_det_count:
                                        sound.play_target_detected(count=len(detections))
                                    progress.update(
                                        completed=summ["confirmed_total"],
                                        status=f"[{cmd.state}] {sec_compact} | FPS:{ema_fps:.1f}",
                                    )
                                    tag = "PATROL-LIVE" if args.live_control else "PATROL-DRY"
                                    hint = (
                                        f"{tag} [{cmd.state}] "
                                        f"D={cmd.yaw:+.2f} W={cmd.up:+.2f} X={cmd.right:+.2f} | "
                                        f"Подтв.: {summ['confirmed_total']} (Ул:{summ['pending_outdoor']} Д:{summ['pending_indoor']})"
                                    )
                                if turret_done:
                                    cal = patrol_ctrl.export_calibration()
                                    if is_level_360:
                                        saved_info = (
                                            f", кадров +{collector.pos_count}/-{collector.neg_count}"
                                            if collector is not None
                                            else ""
                                        )
                                        turret_done_msg = (
                                            f"Этаж {args.floor_tag}: завершено кругов {cal['rounds_completed']}{saved_info}"
                                        )
                                    elif is_train:
                                        turret_done_msg = (
                                            f"Турель-тренировка: завершены {cal['rounds_completed']} раунд(ов), "
                                            f"подтверждений: {cal['total_confirmations']}, gain={cal['mouse_x_gain']:.2f}"
                                        )
                                    else:
                                        turret_done_msg = (
                                            f"Турель: подтверждены все {cmd.confirmed_count}/{cmd.target_goal} белых целей!"
                                        )
                            elif policy_model is not None and policy_stacker is not None:
                                if len(detections) > prev_det_count:
                                    sound.play_target_detected(count=len(detections))
                                progress.update(
                                    completed=summ["confirmed_total"],
                                    status=f"{sec_compact} | FPS:{ema_fps:.1f}",
                                )
                                obs_stacked = policy_stacker.push_and_build(frame_rgb)
                                act, _ = policy_model.predict(obs_stacked, deterministic=True)
                                act_clipped = np.clip(np.asarray(act, dtype=np.float32), -1.0, 1.0)
                                fwd, rgt, up_v, yaw_v = (float(act_clipped[v]) for v in range(4))
                                if args.live_control:
                                    controller.move(fwd, rgt, up_v, yaw_v)
                                frame_homing_state = "bc_cruise"
                                tag = "AUTO-LIVE" if args.live_control else "AUTO-DRY"
                                hint = (
                                    f"{tag} fwd={fwd:+.2f} yaw={yaw_v:+.2f} | "
                                    f"Подтв.: {summ['confirmed_total']} (Ул:{summ['pending_outdoor']} Д:{summ['pending_indoor']})"
                                )
                            else:
                                if len(detections) > prev_det_count:
                                    sound.play_target_detected(count=len(detections))
                                progress.update(
                                    completed=summ["confirmed_total"],
                                    status=f"{sec_compact} | FPS:{ema_fps:.1f}",
                                )
                                hint = f"Подтв.: {summ['confirmed_total']} (Ул:{summ['pending_outdoor']} Д:{summ['pending_indoor']})"
                            if latest_recon_district_dets:
                                hint = f"{hint} | Районы: {_format_recon_districts(latest_recon_district_dets)}"
                        if (
                            collector is not None
                            and not is_level_360
                            and len(detections) == 0
                            and sky_black_frac < 0.52
                            and (now - last_idle_neg_ts) >= 3.0
                            and collector.neg_count < collector.pos_count + 10
                        ):
                            if collector.save_negative_sector_sample(frame_rgb, detections, sector_report, roi_norm=roi_norm) is not None:
                                last_idle_neg_ts = now
                        prev_det_count = len(detections)

                    hud_telemetry: Optional[Dict[str, Any]] = None
                    if is_kamikaze_rgb:
                        ctrl_tel = controller.get_telemetry()
                        eng_now = bool(engage_state.get("engaged"))
                        elap = (now - engage_start_ts) if (eng_now and engage_start_ts is not None) else 0.0
                        hud_telemetry = {
                            "engaged": eng_now,
                            "engage_key": engage_lbl,
                            "engage_elapsed_s": round(elap, 2),
                            "focus_ok": bool(ctrl_tel["focus_ok"]) if ok else False,
                            "held_keys": list(ctrl_tel["held_keys"]),
                            "sent_dx": int(ctrl_tel["sent_dx"]),
                            "sent_dy": int(ctrl_tel["sent_dy"]),
                            "pitch_budget_ratio": round(homing.acro_pitch_budget_ratio, 3),
                            "error_xy": frame_err_xy,
                            "error_vel": homing.last_error_vel,
                            "state": frame_homing_state,
                            "target_cls": frame_tgt_cls,
                            "lock_cone_radius_norm": 0.55,
                            "roll_deg": roll_info.roll_deg,
                            "track_src": frame_track_src,
                            "foe_norm": roll_info.foe_norm,
                        }

                    is_fast_engaged_hud = (
                        is_kamikaze_rgb
                        and ok
                        and hud_telemetry is not None
                        and bool(hud_telemetry["engaged"])
                    )
                    skip_engaged_hud = is_fast_engaged_hud and (now - last_engage_hud_ts) < 0.25
                    hud_rgb: Optional[np.ndarray] = None
                    if not skip_engaged_hud:
                        t_h0 = time.perf_counter()
                        if is_fast_engaged_hud:
                            hud_rgb = _render_fast_engaged_hud(
                                frame_rgb,
                                detections,
                                locked_idx=locked_idx,
                                fps=ema_fps,
                                telemetry=hud_telemetry,
                            )
                            last_engage_hud_ts = now
                        else:
                            hud_detections = (
                                (list(detections) + list(latest_recon_district_dets))
                                if (not is_kamikaze and latest_recon_district_dets)
                                else detections
                            )
                            hud_rgb = render_thermal_recon_hud(
                                frame_rgb,
                                hud_detections,
                                locked_idx=locked_idx,
                                steering_hint=hint,
                                fps=ema_fps,
                                roi_norm=roi_norm,
                                sector_report=(None if is_kamikaze_rgb else sector_report),
                                title=("Камикадзе RGB" if is_kamikaze_rgb else None),
                                telemetry=hud_telemetry,
                            )
                        t_hud_ms = (time.perf_counter() - t_h0) * 1000.0
                    frames += 1
                    if ok and save_snap and hud_rgb is not None:
                        target_snap_idx += 1
                        snap_zone = (
                            str(detections[locked_idx].get("zone", "outdoor"))
                            if locked_idx is not None and locked_idx < len(detections)
                            else "outdoor"
                        )
                        Image.fromarray(hud_rgb).save(
                            out_dir / f"target_{target_snap_idx:03d}_{snap_zone}.png"
                        )
                    if ok and hud_rgb is not None and (len(detections) > best_count or (is_kamikaze_rgb and best_snapshot is None)):
                        best_count = len(detections)
                        best_snapshot = hud_rgb.copy()
                    if ok and hud_rgb is not None and is_kamikaze_rgb and bool(engage_state.get("engaged")) and locked_idx is not None:
                        if engage_snapshot is None:
                            engage_snapshot = hud_rgb.copy()

                    if not args.no_window and hud_rgb is not None:
                        t_s0 = time.perf_counter()
                        use_click_through = bool(
                            getattr(args, "hud_click_through", False)
                            or (args.live_control and args.hud_topmost)
                        )
                        if not hud_win_created:
                            cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)
                            if args.hud_size:
                                cv2.resizeWindow(win_name, int(args.hud_size[0]), int(args.hud_size[1]))
                            hud_pos = getattr(args, "hud_pos", None)
                            if hud_pos:
                                cv2.moveWindow(win_name, int(hud_pos[0]), int(hud_pos[1]))
                            elif args.live_control and args.hud_topmost:
                                try:
                                    monitors = cap.get_monitors()
                                    mon_idx = args.monitor if 0 <= args.monitor < len(monitors) else (1 if len(monitors) > 1 else 0)
                                    mon = monitors[mon_idx]
                                    hud_w = int(args.hud_size[0]) if args.hud_size else int(args.size[0])
                                    park_x = int(mon["left"]) + int(mon["width"]) - hud_w - 16
                                    park_y = int(mon["top"]) + 16
                                    cv2.moveWindow(win_name, park_x, park_y)
                                except Exception:
                                    pass
                            if args.hud_topmost:
                                try:
                                    cv2.setWindowProperty(win_name, cv2.WND_PROP_TOPMOST, 1)
                                except Exception:
                                    pass
                            hud_win_created = True
                        cv2.imshow(win_name, cv2.cvtColor(hud_rgb, cv2.COLOR_RGB2BGR))
                        if not affinity_applied:
                            affinity_applied = _exclude_window_from_capture(
                                win_name, click_through=use_click_through
                            )
                        key = cv2.waitKey(1) & 0xFF
                        try:
                            if cv2.getWindowProperty(win_name, cv2.WND_PROP_VISIBLE) < 1:
                                stop_flag["stop"] = True
                        except Exception:
                            pass
                        if key in (ord("q"), ord("Q"), 27):
                            stop_flag["stop"] = True
                        t_show_ms = (time.perf_counter() - t_s0) * 1000.0

                    if (
                        ok
                        and blackbox is not None
                        and blackbox.is_active
                        and hud_telemetry is not None
                        and hud_telemetry["engaged"]
                    ):
                        blackbox.record_frame(
                            t_rel_s=float(hud_telemetry["engage_elapsed_s"]),
                            hud_rgb=hud_rgb,
                            record={
                                "fps": round(ema_fps, 2),
                                "dt": round(dt, 4),
                                "t_cap_ms": round(t_cap_ms, 1),
                                "t_yolo_ms": round(t_yolo_ms, 1),
                                "t_hud_ms": round(t_hud_ms, 1),
                                "t_show_ms": round(t_show_ms, 1),
                                "focus_ok": hud_telemetry["focus_ok"],
                                "state": frame_homing_state,
                                "tgt": frame_tgt_cls,
                                "det_count": len(detections),
                                "ex": round(float(frame_err_xy[0]), 4),
                                "ey": round(float(frame_err_xy[1]), 4),
                                "ty_n": frame_ty_n,
                                "tgt_bbox": frame_tgt_bbox,
                                "tgt_w_px": frame_tgt_w_px,
                                "tgt_h_px": frame_tgt_h_px,
                                "tgt_h_norm": frame_tgt_h_norm,
                                "dex": round(float(hud_telemetry["error_vel"][0]), 4),
                                "dey": round(float(hud_telemetry["error_vel"][1]), 4),
                                "held_keys": hud_telemetry["held_keys"],
                                "w_held": bool(ctrl_tel.get("w_held", False)),
                                "w_pwm_duty": ctrl_tel.get("w_pwm_duty"),
                                "w_on_frac_actual": float(ctrl_tel.get("w_on_frac_actual", 0.0)),
                                "yaw_pulse_ms": int(ctrl_tel.get("yaw_pulse_ms", 0)),
                                "axes": list(ctrl_tel.get("smoothed_axes", ())),
                                "sent_dx": hud_telemetry["sent_dx"],
                                "sent_dy": hud_telemetry["sent_dy"],
                                "emitted_dx": int(ctrl_tel.get("emitted_dx", 0)),
                                "emitted_dy": int(ctrl_tel.get("emitted_dy", 0)),
                                "pitch_budget_ratio": hud_telemetry["pitch_budget_ratio"],
                                "roll_deg": roll_info.roll_deg,
                                "roll_rate": roll_info.roll_rate_dps,
                                "roll_valid": roll_info.valid,
                                "scene_scale": roll_info.scene_scale,
                                "foe_xy": list(roll_info.foe_norm) if roll_info.foe_norm is not None else None,
                                "track_src": frame_track_src,
                                "point_lock": bool(vis_tracker is not None and vis_tracker.is_point_lock),
                                "glide": frame_glide,
                                "yolo_fresh": frame_yolo_fresh,
                                "yaw_int": round(homing.acro_yaw_int, 4),
                            },
                        )

                    if args.max_frames is not None and frames >= args.max_frames:
                        break
                    if turret_done:
                        final_done_msg = turret_done_msg
                        stop_flag["stop"] = True
                        break
        if final_done_msg:
            print(final_done_msg)
    except KeyboardInterrupt:
        pass
    finally:
        controller.close()
        if async_yolo is not None:
            try:
                async_yolo.close()
            except Exception:
                pass
        if blackbox is not None and blackbox.is_active:
            bb_sum = blackbox.finish_run(reason="exit")
            if bb_sum is not None:
                print(
                    f"[BLACKBOX] Сохранено: {blackbox.out_dir} "
                    f"({bb_sum['duration_s']:.1f}s, {bb_sum['frames']} кадров, "
                    f"sum_dy={bb_sum['sum_sent_dy']:+d}px, f6_strip.jpg + trace.jsonl)",
                    flush=True,
                )
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass
        if not args.no_window:
            try:
                cv2.destroyAllWindows()
            except Exception:
                pass

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not is_kamikaze:
        plan_path = coordinator.save_mission_plan(out_dir / "recon_targets.json")
        print(f"Recon summary: {coordinator.summary()} -> saved {plan_path}")
    if patrol_ctrl is not None and args.calibration_path and patrol_ctrl.pattern != "level_360":
        cal_path = patrol_ctrl.save_calibration(args.calibration_path)
        print(f"Turret calibration: {patrol_ctrl.export_calibration()} -> saved {cal_path}")
    if collector is not None:
        print(
            f"Collected YOLO thermal dataset: {collector.saved_count} samples "
            f"(pos={collector.pos_count}, neg={collector.neg_count}) -> {collector.out_dir}"
        )
    if best_snapshot is not None:
        snap_path = out_dir / f"{args.mode}_snapshot.png"
        Image.fromarray(best_snapshot).save(snap_path)
        print(f"Saved snapshot: {snap_path}")
    if engage_snapshot is not None:
        eng_path = out_dir / "kamikaze_engage_snapshot.png"
        Image.fromarray(engage_snapshot).save(eng_path)
        print(f"Saved engaged snapshot: {eng_path}")
    return 0


def main() -> int:
    """Dispatch selected thermal recon or Kamikaze homing mode."""
    args = parse_args()
    if args.yolo_only and not args.weights:
        raise ValueError("--yolo-only requires --weights PATH.")
    thermal = (
        ThermalTargetDetector(
            min_brightness=174,
            min_peak_brightness=188,
            min_local_contrast=36.0,
            min_area_px=3,
            far_min_brightness=164,
            far_min_peak_brightness=174,
            far_min_local_contrast=52.0,
            far_min_area_px=2,
        )
        if args.long_range
        else ThermalTargetDetector()
    )
    if args.weights:
        print(f"Loading YOLO weights: {args.weights}", flush=True)
    yolo = TargetDetector(model_path=args.weights) if args.weights else None
    if args.mode == "image":
        return _run_image_mode(args, thermal, yolo)
    return _run_recon_or_kamikaze(args, thermal, yolo)


if __name__ == "__main__":
    raise SystemExit(main())
