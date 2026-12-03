"""Self-labeled YOLO dataset collector (positive detections + empty clock-sector negatives)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
from PIL import Image

from .clock_sectors import ClockSectorReport, sector_crop_bounds
from .thermal_detector import _roi_pixel_bounds


class ThermalSampleCollector:
    """Saves positive YOLO thermal frames and zero-target background sector crops during practice."""

    def __init__(self, out_dir: Union[str, Path]) -> None:
        self.out_dir = Path(out_dir)
        self.images_dir = self.out_dir / "images"
        self.labels_dir = self.out_dir / "labels"
        self.classes_file = self.out_dir / "classes.txt"
        self.sector_log_path = self.out_dir / "sector_labels.jsonl"
        self.saved_count: int = 0
        self.pos_count: int = 0
        self.neg_count: int = 0
        self._neg_sector_cursor: int = 0
        self._next_idx: int = self._discover_next_index()
        self._initialized: bool = False

    def _discover_next_index(self) -> int:
        if not self.images_dir.exists():
            return 1
        max_idx = 0
        for p in self.images_dir.glob("thermal_*.png"):
            parts = p.stem.split("_")
            if len(parts) >= 2 and parts[1].isdigit():
                max_idx = max(max_idx, int(parts[1]))
        return max_idx + 1

    def _ensure_dirs(self) -> None:
        if self._initialized:
            return
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.labels_dir.mkdir(parents=True, exist_ok=True)
        if not self.classes_file.exists():
            self.classes_file.write_text("soldier\n", encoding="utf-8")
        self._initialized = True

    def _append_sector_log(self, payload: Mapping[str, Any]) -> None:
        with self.sector_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(payload), ensure_ascii=False) + "\n")

    def save_sample(
        self,
        frame_rgb: np.ndarray,
        detections: Sequence[Mapping[str, Any]],
        stage: str = "zoom",
        sector_report: Optional[ClockSectorReport] = None,
    ) -> Optional[Path]:
        """Save one raw positive thermal frame, YOLO bboxes, and sector presence metadata."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0 or not detections:
            return None
        img_h, img_w = int(arr.shape[0]), int(arr.shape[1])
        if img_w <= 0 or img_h <= 0:
            return None

        yolo_lines = []
        for det in detections:
            x1, y1, x2, y2 = (float(v) for v in det["bbox"])
            bx1 = max(0.0, min(float(img_w), min(x1, x2)))
            bx2 = max(0.0, min(float(img_w), max(x1, x2)))
            by1 = max(0.0, min(float(img_h), min(y1, y2)))
            by2 = max(0.0, min(float(img_h), max(y1, y2)))
            bw = bx2 - bx1
            bh = by2 - by1
            if bw <= 0.0 or bh <= 0.0:
                continue
            cx_n = max(0.0, min(1.0, (0.5 * (bx1 + bx2)) / img_w))
            cy_n = max(0.0, min(1.0, (0.5 * (by1 + by2)) / img_h))
            w_n = max(0.0, min(1.0, bw / img_w))
            h_n = max(0.0, min(1.0, bh / img_h))
            yolo_lines.append(f"0 {cx_n:.6f} {cy_n:.6f} {w_n:.6f} {h_n:.6f}")

        if not yolo_lines:
            return None

        self._ensure_dirs()
        clean_stage = "".join(ch for ch in str(stage or "zoom") if ch.isalnum() or ch in ("-", "_")) or "zoom"
        stem = f"thermal_{self._next_idx:04d}_{clean_stage}"
        img_path = self.images_dir / f"{stem}.png"
        lbl_path = self.labels_dir / f"{stem}.txt"

        Image.fromarray(arr).convert("RGB").save(img_path)
        lbl_path.write_text("\n".join(yolo_lines) + "\n", encoding="utf-8")
        self._append_sector_log(
            {
                "image": img_path.name,
                "label": lbl_path.name,
                "has_target": True,
                "stage": clean_stage,
                "sector_counts": (dict(sector_report.sector_counts) if sector_report is not None else None),
            }
        )

        self._next_idx += 1
        self.pos_count += 1
        self.saved_count += 1
        return img_path

    def save_negative_sector_sample(
        self,
        frame_rgb: np.ndarray,
        detections: Sequence[Mapping[str, Any]],
        sector_report: ClockSectorReport,
        max_black_frac: float = 0.70,
        roi_norm: Optional[Tuple[float, float, float, float]] = None,
    ) -> Optional[Path]:
        """Save an empty crop from a target-free clock sector clipped to optional roi_norm."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0:
            return None
        img_h, img_w = int(arr.shape[0]), int(arr.shape[1])
        clear = sector_report.clear_sectors
        if img_w < 32 or img_h < 32 or not clear:
            return None
        roi_px = _roi_pixel_bounds(roi_norm, img_w, img_h)

        for offset in range(len(clear)):
            idx = (self._neg_sector_cursor + offset) % len(clear)
            sector = clear[idx]
            rx1, ry1, rx2, ry2 = sector_crop_bounds(sector, img_w, img_h)
            if roi_px is not None:
                ox1, oy1, ox2, oy2 = roi_px
                rx1 = max(rx1, ox1)
                ry1 = max(ry1, oy1)
                rx2 = min(rx2, ox2)
                ry2 = min(ry2, oy2)
            if (rx2 - rx1) < 32 or (ry2 - ry1) < 32:
                continue

            # Guarantee zero bounding boxes overlap the negative half-frame crop
            has_overlap = False
            for det in detections:
                x1, y1, x2, y2 = (float(v) for v in det["bbox"])
                bx1, bx2 = min(x1, x2), max(x1, x2)
                by1, by2 = min(y1, y2), max(y1, y2)
                if not (bx2 <= rx1 or bx1 >= rx2 or by2 <= ry1 or by1 >= ry2):
                    has_overlap = True
                    break
            if has_overlap:
                continue

            crop = arr[ry1:ry2, rx1:rx2]
            if float(np.mean(crop < 28)) >= float(max_black_frac):
                continue

            self._ensure_dirs()
            stem = f"thermal_{self._next_idx:04d}_neg_{sector}h"
            img_path = self.images_dir / f"{stem}.png"
            lbl_path = self.labels_dir / f"{stem}.txt"

            Image.fromarray(crop).convert("RGB").save(img_path)
            lbl_path.write_text("", encoding="utf-8")
            self._append_sector_log(
                {
                    "image": img_path.name,
                    "label": lbl_path.name,
                    "has_target": False,
                    "sector": sector,
                    "sector_counts": dict(sector_report.sector_counts),
                }
            )

            self._neg_sector_cursor = (idx + 1) % len(clear)
            self._next_idx += 1
            self.neg_count += 1
            self.saved_count += 1
            return img_path

        return None

    def save_full_negative_sample(
        self,
        frame_rgb: np.ndarray,
        stage: str = "neg_full",
        max_black_frac: float = 0.70,
        sector_report: Optional[ClockSectorReport] = None,
    ) -> Optional[Path]:
        """Save a full-frame empty thermal image with an empty YOLO label file."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim < 2 or arr.size == 0:
            return None
        img_h, img_w = int(arr.shape[0]), int(arr.shape[1])
        if img_w < 32 or img_h < 32:
            return None
        if float(np.mean(arr < 28)) >= float(max_black_frac):
            return None

        self._ensure_dirs()
        clean_stage = (
            "".join(ch for ch in str(stage or "neg_full") if ch.isalnum() or ch in ("-", "_"))
            or "neg_full"
        )
        stem = f"thermal_{self._next_idx:04d}_{clean_stage}"
        img_path = self.images_dir / f"{stem}.png"
        lbl_path = self.labels_dir / f"{stem}.txt"

        Image.fromarray(arr).convert("RGB").save(img_path)
        lbl_path.write_text("", encoding="utf-8")
        self._append_sector_log(
            {
                "image": img_path.name,
                "label": lbl_path.name,
                "has_target": False,
                "stage": clean_stage,
                "sector": "full",
                "sector_counts": (
                    dict(sector_report.sector_counts) if sector_report is not None else None
                ),
            }
        )

        self._next_idx += 1
        self.neg_count += 1
        self.saved_count += 1
        return img_path
