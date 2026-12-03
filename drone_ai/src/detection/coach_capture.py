"""Human-in-the-loop cover labeling, before/after kill logging, and Kamikaze RGB capture."""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from PIL import Image

from .clock_sectors import analyze_clock_sectors
from .thermal_dataset_collector import ThermalSampleCollector
from .thermal_detector import ThermalTargetDetector, is_thermal_frame, render_thermal_recon_hud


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


def extract_crosshair_target_box(
    frame_rgb: np.ndarray,
    search_radius_px: int = 55,
    zone: str = "indoor",
    fallback_box_ratio: Tuple[float, float] = (0.028, 0.052),
) -> Tuple[Dict[str, Any], str]:
    """Extract a thermal soldier box under/near the crosshair, or return a centered fallback box."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    gray = arr if arr.ndim == 2 else cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2GRAY)
    img_h, img_w = gray.shape[:2]
    cx0, cy0 = img_w // 2, img_h // 2

    ksize = max(15, min(51, int(round(img_w * 0.03)))) | 1
    small_w = max(8, img_w // 4)
    small_h = max(8, img_h // 4)
    small_k = max(5, int(round(ksize / 4.0))) | 1
    gray_small = cv2.resize(gray, (small_w, small_h), interpolation=cv2.INTER_AREA)
    bg_small = cv2.GaussianBlur(gray_small, (small_k, small_k), 0)
    bg = cv2.resize(bg_small, (img_w, img_h), interpolation=cv2.INTER_LINEAR)
    local_delta = gray.astype(np.float32) - bg.astype(np.float32)

    hot_mask = ((gray >= 148) & (local_delta >= 28.0)).astype(np.uint8) * 255

    # Mask ONLY the 4 outer diagonal dashes of the hollow 'x' reticle so center pixels stay alive.
    inner = max(3, int(round(0.008 * min(img_w, img_h))))
    arm = max(15, int(round(0.045 * min(img_w, img_h))))
    thick = max(5, int(round(0.012 * min(img_w, img_h))))
    for sx in (-1, 1):
        for sy in (-1, 1):
            cv2.line(
                hot_mask,
                (cx0 + sx * inner, cy0 + sy * inner),
                (cx0 + sx * arm, cy0 + sy * arm),
                0,
                thickness=thick,
            )

    r = max(12, int(search_radius_px))
    rx1, ry1 = max(0, cx0 - r), max(0, cy0 - r)
    rx2, ry2 = min(img_w, cx0 + r + 1), min(img_h, cy0 + r + 1)
    roi_mask = cv2.morphologyEx(
        hot_mask[ry1:ry2, rx1:rx2],
        cv2.MORPH_CLOSE,
        np.ones((3, 3), dtype=np.uint8),
    )
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(roi_mask, connectivity=8)

    max_area = float(0.03 * img_w * img_h)
    best: Optional[Tuple[float, Tuple[int, int, int, int], float, float]] = None
    for cid in range(1, num_labels):
        x = int(stats[cid, cv2.CC_STAT_LEFT])
        y = int(stats[cid, cv2.CC_STAT_TOP])
        w = int(stats[cid, cv2.CC_STAT_WIDTH])
        h = int(stats[cid, cv2.CC_STAT_HEIGHT])
        area = int(stats[cid, cv2.CC_STAT_AREA])
        if area < 2 or area > max_area or w <= 0 or h <= 0:
            continue

        fx, fy = rx1 + x, ry1 + y
        comp_mask = labels[y : y + h, x : x + w] == cid
        peak_val = float(gray[fy : fy + h, fx : fx + w][comp_mask].max())
        if peak_val < 156.0:
            continue
        peak_contrast = float(local_delta[fy : fy + h, fx : fx + w][comp_mask].max())
        dist_c = math.hypot((fx + 0.5 * w) - cx0, (fy + 0.5 * h) - cy0)
        score = peak_val + peak_contrast - 1.5 * dist_c
        if best is None or score > best[0]:
            best = (score, (fx, fy, fx + w, fy + h), peak_val, peak_contrast)

    norm_zone = "indoor" if str(zone).lower() == "indoor" else "outdoor"
    if best is not None:
        _, (bx1, by1, bx2, by2), peak_val, peak_contrast = best
        pad = 4
        px1 = float(max(0, bx1 - pad))
        py1 = float(max(0, by1 - pad))
        px2 = float(min(img_w, bx2 + pad))
        py2 = float(min(img_h, by2 + pad))
        conf = max(0.55, min(0.99, 0.55 + 0.44 * min(1.0, (peak_val - 148.0) / 80.0)))
        det = {
            "bbox": (px1, py1, px2, py2),
            "center": (0.5 * (px1 + px2), 0.5 * (py1 + py2)),
            "confidence": round(conf, 4),
            "class": 0,
            "class_name": "soldier",
            "thermal_peak": round(peak_val, 1),
            "local_contrast": round(peak_contrast, 1),
            "zone": norm_zone,
            "zone_source": f"coach_{norm_zone}",
            "detector_source": "coach_crosshair",
        }
        return det, "crosshair_thermal"

    bw = max(14, int(round(fallback_box_ratio[0] * img_w)))
    bh = max(16, int(round(fallback_box_ratio[1] * img_h)))
    fx1 = float(max(0, cx0 - bw // 2))
    fy1 = float(max(0, cy0 - bh // 2))
    fx2 = float(min(img_w, int(fx1) + bw))
    fy2 = float(min(img_h, int(fy1) + bh))
    patch = gray[int(fy1) : int(fy2), int(fx1) : int(fx2)]
    d_patch = local_delta[int(fy1) : int(fy2), int(fx1) : int(fx2)]
    peak_val = float(patch.max()) if patch.size > 0 else 150.0
    peak_contrast = float(d_patch.max()) if d_patch.size > 0 else 25.0
    det = {
        "bbox": (fx1, fy1, fx2, fy2),
        "center": (0.5 * (fx1 + fx2), 0.5 * (fy1 + fy2)),
        "confidence": 0.80,
        "class": 0,
        "class_name": "soldier",
        "thermal_peak": round(peak_val, 1),
        "local_contrast": round(peak_contrast, 1),
        "zone": norm_zone,
        "zone_source": f"coach_{norm_zone}_fallback",
        "detector_source": "coach_fallback",
    }
    return det, "crosshair_fallback"


def _box_center_inside_expanded(
    center: Sequence[float],
    box: Sequence[float],
    margin_px: float,
) -> bool:
    cx, cy = float(center[0]), float(center[1])
    bx1, by1, bx2, by2 = (float(v) for v in box[:4])
    return (bx1 - margin_px <= cx <= bx2 + margin_px) and (by1 - margin_px <= cy <= by2 + margin_px)


def merge_manual_and_auto_detections(
    primary_det: Mapping[str, Any],
    auto_dets: Sequence[Mapping[str, Any]],
    min_center_dist_px: float = 18.0,
    max_iou: float = 0.15,
    box_margin_px: float = 10.0,
) -> List[Dict[str, Any]]:
    """Combine human-marked crosshair target with non-overlapping automatic thermal detections."""
    kept: List[Dict[str, Any]] = [dict(primary_det)]
    for cand in auto_dets:
        cx, cy = float(cand["center"][0]), float(cand["center"][1])
        overlap = any(
            math.hypot(cx - float(k["center"][0]), cy - float(k["center"][1])) <= min_center_dist_px
            or _box_iou(cand["bbox"], k["bbox"]) >= max_iou
            or _box_center_inside_expanded(cand["center"], k["bbox"], box_margin_px)
            or _box_center_inside_expanded(k["center"], cand["bbox"], box_margin_px)
            for k in kept
        )
        if not overlap:
            kept.append(dict(cand))
    return kept


def _existing_ancestor(path: Path) -> Path:
    cur = path.resolve()
    while not cur.exists() and cur != cur.parent:
        cur = cur.parent
    return cur if cur.exists() else Path(path.anchor or ".")


class CoachSessionManager:
    """Manages Floor-4 cover samples, before/after kill logs, and disk-safe Kamikaze RGB sorties."""

    def __init__(
        self,
        cover_dataset_dir: Union[str, Path],
        kamikaze_dir: Union[str, Path],
        session_dir: Union[str, Path],
        kamikaze_fps: float = 4.0,
        jpeg_quality: int = 82,
        min_free_gb: float = 2.5,
        free_bytes_fn: Optional[Callable[[Path], int]] = None,
        thermal_detector: Optional[ThermalTargetDetector] = None,
    ) -> None:
        self.cover_dataset_dir = Path(cover_dataset_dir)
        self.kamikaze_dir = Path(kamikaze_dir)
        self.session_dir = Path(session_dir)
        self.kamikaze_fps = max(0.5, float(kamikaze_fps))
        self.jpeg_quality = max(40, min(95, int(jpeg_quality)))
        self.min_free_gb = max(0.1, float(min_free_gb))
        self._free_bytes_fn = free_bytes_fn or (lambda p: int(shutil.disk_usage(p).free))
        self.thermal_detector = thermal_detector or ThermalTargetDetector(
            min_brightness=174,
            min_peak_brightness=188,
            min_local_contrast=36.0,
            min_area_px=3,
            far_min_brightness=164,
            far_min_peak_brightness=174,
            far_min_local_contrast=52.0,
            far_min_area_px=2,
        )

        self.collector = ThermalSampleCollector(self.cover_dataset_dir)
        self.kill_log_path = self.session_dir / "kill_log.jsonl"
        self.previews_dir = self.session_dir / "previews"
        self.after_kill_dir = self.session_dir / "after_kill"

        self.cover_count: int = 0
        self.outdoor_count: int = 0
        self.eliminated_count: int = 0
        self.sortie_count: int = 0
        self.rgb_frames_saved: int = 0
        self.disk_paused: bool = False

        self._next_sortie_idx: int = self._discover_next_sortie_index()
        self._next_after_kill_idx: int = self._discover_next_after_kill_index()
        self._active_target: Optional[Dict[str, Any]] = None
        self._active_sortie_id: Optional[str] = None
        self._active_sortie_dir: Optional[Path] = None
        self._sortie_started_ts: Optional[float] = None
        self._sortie_frame_idx: int = 0
        self._last_rgb_ts: float = -1e9
        self._thermal_streak: int = 0
        self._current_mode: str = "recon_thermal"

    def _discover_next_sortie_index(self) -> int:
        if not self.kamikaze_dir.exists():
            return 1
        max_idx = 0
        for p in self.kamikaze_dir.iterdir():
            if p.is_dir() and p.name.startswith("sortie_"):
                suffix = p.name[len("sortie_") :]
                if suffix.isdigit():
                    max_idx = max(max_idx, int(suffix))
        return max_idx + 1

    def _discover_next_after_kill_index(self) -> int:
        if not self.after_kill_dir.exists():
            return 1
        max_idx = 0
        for p in self.after_kill_dir.iterdir():
            if p.is_file() and p.stem.startswith("after_kill_"):
                suffix = p.stem[len("after_kill_") :]
                if suffix.isdigit():
                    max_idx = max(max_idx, int(suffix))
        return max_idx + 1

    def free_gb(self) -> float:
        """Return free space in GB on the target Kamikaze recording drive."""
        probe = _existing_ancestor(self.kamikaze_dir)
        return float(self._free_bytes_fn(probe)) / float(1024**3)

    @property
    def current_mode(self) -> str:
        return self._current_mode

    def mark_recon_target(
        self,
        frame_rgb: np.ndarray,
        zone: str,
        now: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        """Capture one crosshair-centered human-labeled target frame (cover or outdoor)."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0:
            return None
        img_h, img_w = int(arr.shape[0]), int(arr.shape[1])
        norm_zone = "indoor" if str(zone).lower() == "indoor" else "outdoor"

        primary, source = extract_crosshair_target_box(arr, zone=norm_zone)
        auto_dets = self.thermal_detector.detect(arr)
        merged = merge_manual_and_auto_detections(primary, auto_dets)
        sector_report = analyze_clock_sectors(merged, frame_size=(img_w, img_h))
        stage = "f4_cover" if norm_zone == "indoor" else "f4_outdoor"

        img_path = self.collector.save_sample(
            arr,
            merged,
            stage=stage,
            sector_report=sector_report,
        )
        if img_path is None:
            return None

        self.previews_dir.mkdir(parents=True, exist_ok=True)
        hud_rgb = render_thermal_recon_hud(
            arr,
            merged,
            locked_idx=0,
            steering_hint=f"COACH [{stage}] src={source}",
            fps=0.0,
            sector_report=sector_report,
        )
        Image.fromarray(hud_rgb).save(
            self.previews_dir / f"{img_path.stem}.jpg",
            quality=80,
        )

        ts = time.time() if now is None else float(now)
        self._active_target = {
            "target_tag": img_path.stem,
            "before_image": img_path.name,
            "zone": norm_zone,
            "bbox_source": source,
            "box_count": len(merged),
            "ts": round(ts, 3),
            "sortie_id": None,
        }
        if norm_zone == "indoor":
            self.cover_count += 1
        else:
            self.outdoor_count += 1
        return dict(self._active_target)

    def mark_eliminated(
        self,
        frame_rgb: np.ndarray,
        now: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        """Save post-strike frame to session_dir/after_kill (not YOLO dataset) and log in kill_log.jsonl."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0:
            return None

        self.after_kill_dir.mkdir(parents=True, exist_ok=True)
        after_name = f"after_kill_{self._next_after_kill_idx:04d}.jpg"
        self._next_after_kill_idx += 1
        Image.fromarray(arr).convert("RGB").save(
            self.after_kill_dir / after_name,
            quality=85,
        )

        ts = time.time() if now is None else float(now)
        record = {
            "before": dict(self._active_target) if self._active_target is not None else None,
            "kamikaze_sortie_id": (
                self._active_target.get("sortie_id")
                if self._active_target is not None
                else self._active_sortie_id
            ),
            "after_image": after_name,
            "after_dir": "after_kill",
            "ts": round(ts, 3),
        }
        self.session_dir.mkdir(parents=True, exist_ok=True)
        with self.kill_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

        self._active_target = None
        self.eliminated_count += 1
        return record

    def record_drone_switch(self, now: Optional[float] = None) -> None:
        """Record user pressing the drone-switch key ('R') if a Kamikaze sortie is active."""
        if self._active_sortie_dir is None:
            return
        ts = time.time() if now is None else float(now)
        event = {"event": "r_switch", "ts": round(ts, 3)}
        with (self._active_sortie_dir / "actions.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def close_active_sortie(self, now: Optional[float] = None) -> None:
        """Finalize and flush metadata for the active Kamikaze sortie directory."""
        if self._active_sortie_dir is None:
            return
        ts = time.time() if now is None else float(now)
        meta = {
            "sortie_id": self._active_sortie_id,
            "started_ts": self._sortie_started_ts,
            "ended_ts": round(ts, 3),
            "frames_saved": int(self._sortie_frame_idx),
            "target": dict(self._active_target) if self._active_target is not None else None,
        }
        (self._active_sortie_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._active_sortie_id = None
        self._active_sortie_dir = None
        self._sortie_started_ts = None
        self._sortie_frame_idx = 0

    def step_frame(
        self,
        frame_rgb: np.ndarray,
        held_keys: Sequence[str],
        mouse_dx: int,
        mouse_dy: int,
        now: float,
    ) -> str:
        """Auto-detect Recon thermal vs Kamikaze RGB camera and record sorties safely."""
        if is_thermal_frame(frame_rgb):
            self._thermal_streak += 1
            if self._active_sortie_dir is not None and self._thermal_streak >= 2:
                self.close_active_sortie(now=now)
            self._current_mode = "recon_thermal"
            return "recon_thermal"

        self._thermal_streak = 0
        self._current_mode = "kamikaze_rgb"
        if self.free_gb() < self.min_free_gb:
            self.disk_paused = True
            return "kamikaze_rgb_disk_paused"
        self.disk_paused = False

        if self._active_sortie_dir is None:
            sortie_id = f"sortie_{self._next_sortie_idx:03d}"
            self._next_sortie_idx += 1
            sortie_dir = self.kamikaze_dir / sortie_id
            sortie_dir.mkdir(parents=True, exist_ok=True)
            self._active_sortie_id = sortie_id
            self._active_sortie_dir = sortie_dir
            self._sortie_started_ts = round(float(now), 3)
            self._sortie_frame_idx = 0
            self.sortie_count += 1
            if self._active_target is not None:
                self._active_target["sortie_id"] = sortie_id

        if (now - self._last_rgb_ts) >= (1.0 / self.kamikaze_fps):
            frame_name = f"frame_{self._sortie_frame_idx:05d}.jpg"
            arr = np.asarray(frame_rgb, dtype=np.uint8)
            Image.fromarray(arr).convert("RGB").save(
                self._active_sortie_dir / frame_name,
                quality=self.jpeg_quality,
            )
            action_row = {
                "frame": frame_name,
                "ts": round(float(now), 3),
                "keys": sorted(str(k) for k in held_keys),
                "dx": int(mouse_dx),
                "dy": int(mouse_dy),
                "target_tag": (
                    self._active_target.get("target_tag")
                    if self._active_target is not None
                    else None
                ),
            }
            with (self._active_sortie_dir / "actions.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(action_row, ensure_ascii=False) + "\n")
            self._last_rgb_ts = float(now)
            self._sortie_frame_idx += 1
            self.rgb_frames_saved += 1

        return "kamikaze_rgb"

    def close(self, now: Optional[float] = None) -> None:
        """Finalize any open Kamikaze sortie on exit."""
        self.close_active_sortie(now=now)

    def summary(self) -> Dict[str, Any]:
        """Return live counters and remaining free disk space in GB."""
        return {
            "cover_count": int(self.cover_count),
            "outdoor_count": int(self.outdoor_count),
            "eliminated_count": int(self.eliminated_count),
            "collector_pos": int(self.collector.pos_count),
            "collector_neg": int(self.collector.neg_count),
            "sortie_count": int(self.sortie_count),
            "rgb_frames_saved": int(self.rgb_frames_saved),
            "disk_paused": bool(self.disk_paused),
            "free_gb": round(self.free_gb(), 2),
        }
