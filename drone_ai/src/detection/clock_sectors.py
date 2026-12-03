"""Clock-face spatial awareness (12h sectors around reticle) for target vs empty-zone training."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

_CARDINAL_SECTORS: Tuple[str, ...] = ("12", "3", "6", "9")


@dataclass(frozen=True)
class ClockSectorReport:
    """Distribution of detected thermal targets around the reticle by clock hours/sectors."""

    total_targets: int
    sector_counts: Dict[str, int]
    hour_counts: Dict[int, int]
    on_crosshair_count: int
    occupied_sectors: Tuple[str, ...]
    clear_sectors: Tuple[str, ...]
    dominant_sector: Optional[str]

    @property
    def has_targets(self) -> bool:
        return self.total_targets > 0

    def format_short_ru(self) -> str:
        """Human-readable Russian summary of which clock sectors contain vs lack targets."""
        if self.total_targets == 0:
            return "СЕКТОРА ЧИСТО (целей нет)"
        occ = ",".join(f"{s}ч({self.sector_counts[s]})" for s in self.occupied_sectors)
        if not self.clear_sectors:
            return f"ЦЕЛЬ:{occ}"
        clr = ",".join(f"{s}ч" for s in self.clear_sectors)
        return f"ЦЕЛЬ:{occ} | НЕТ:{clr}"

    def format_compact_counts(self) -> str:
        """Compact 4-sector readout suitable for progress bars and HUD telemetry."""
        return (
            f"12ч:{self.sector_counts['12']} "
            f"3ч:{self.sector_counts['3']} "
            f"6ч:{self.sector_counts['6']} "
            f"9ч:{self.sector_counts['9']}"
        )


def _detection_center(det: Mapping[str, Any]) -> Tuple[float, float]:
    center = det.get("center")
    if center is not None and len(center) >= 2:
        return float(center[0]), float(center[1])
    x1, y1, x2, y2 = (float(v) for v in det["bbox"])
    return 0.5 * (x1 + x2), 0.5 * (y1 + y2)


def analyze_clock_sectors(
    detections: Sequence[Mapping[str, Any]],
    frame_size: Tuple[int, int],
    center_radius_ratio: float = 0.06,
) -> ClockSectorReport:
    """Bucket detections around screen center into clock hours (1..12) and cardinal sectors."""
    frame_w = max(1, int(frame_size[0]))
    frame_h = max(1, int(frame_size[1]))
    cx0 = frame_w * 0.5
    cy0 = frame_h * 0.5
    cross_rad = float(center_radius_ratio) * min(frame_w, frame_h)

    sector_counts: Dict[str, int] = {sec: 0 for sec in _CARDINAL_SECTORS}
    hour_counts: Dict[int, int] = {h: 0 for h in range(1, 13)}
    on_crosshair = 0

    for det in detections:
        cx, cy = _detection_center(det)
        dx = cx - cx0
        dy = cy - cy0
        if math.hypot(dx, dy) <= cross_rad:
            on_crosshair += 1

        angle_deg = (math.degrees(math.atan2(dx, -dy)) + 360.0) % 360.0
        hour_raw = int(((angle_deg + 15.0) % 360.0) // 30.0)
        hour = 12 if hour_raw == 0 else hour_raw
        hour_counts[hour] += 1

        if angle_deg < 45.0 or angle_deg >= 315.0:
            sector = "12"
        elif angle_deg < 135.0:
            sector = "3"
        elif angle_deg < 225.0:
            sector = "6"
        else:
            sector = "9"
        sector_counts[sector] += 1

    occupied = tuple(sec for sec in _CARDINAL_SECTORS if sector_counts[sec] > 0)
    clear = tuple(sec for sec in _CARDINAL_SECTORS if sector_counts[sec] == 0)
    dominant: Optional[str] = (
        max(occupied, key=lambda sec: sector_counts[sec]) if occupied else None
    )

    return ClockSectorReport(
        total_targets=len(detections),
        sector_counts=sector_counts,
        hour_counts=hour_counts,
        on_crosshair_count=on_crosshair,
        occupied_sectors=occupied,
        clear_sectors=clear,
        dominant_sector=dominant,
    )


def sector_crop_bounds(sector: str, frame_w: int, frame_h: int) -> Tuple[int, int, int, int]:
    """Return half-frame pixel crop (x1, y1, x2, y2) corresponding to a cardinal clock sector."""
    w = max(2, int(frame_w))
    h = max(2, int(frame_h))
    if sector == "12":
        return 0, 0, w, h // 2
    if sector == "6":
        return 0, h // 2, w, h
    if sector == "9":
        return 0, 0, w // 2, h
    if sector == "3":
        return w // 2, 0, w, h
    raise ValueError(f"Unsupported clock sector: {sector!r}")
