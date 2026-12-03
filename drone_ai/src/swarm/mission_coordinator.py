"""Target deduplication, outdoor/indoor classification, and Recon -> Kamikaze mission queue."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from ..navigation.tactical_map import TacticalMap


@dataclass
class TrackedTarget:
    """Confirmed or candidate thermal/visual target on the tactical map."""

    target_id: int
    class_name: str
    zone: str
    strike_profile: str
    world_x: float
    world_y: float
    grid_cell: str
    seen_count: int
    confirmed: bool
    status: str
    confidence: float
    last_bbox: Tuple[float, float, float, float]
    last_seen_ts: float
    district_name: Optional[str] = None
    district_rel_xy: Tuple[float, float] = (0.5, 0.5)
    anchor_class: Optional[str] = None


def _strike_profile_for_zone(zone: str) -> str:
    return "kamikaze_indoor_precision" if zone == "indoor" else "kamikaze_outdoor_dive"


class ReconKamikazeCoordinator:
    """Collects recon detections, filters noise, and schedules Outdoor -> Indoor Kamikaze strikes."""

    def __init__(
        self,
        tactical_map: Optional[TacticalMap] = None,
        dedup_radius_m: float = 18.0,
        min_confirm_frames: int = 3,
        default_range_m: float = 65.0,
        hfov_deg: float = 75.0,
    ) -> None:
        self.tactical_map = tactical_map or TacticalMap.default_coastal_village()
        self.dedup_radius_m = float(dedup_radius_m)
        self.min_confirm_frames = int(min_confirm_frames)
        self.default_range_m = float(default_range_m)
        self.hfov_deg = float(hfov_deg)

        self._targets: Dict[int, TrackedTarget] = {}
        self._next_id: int = 1

    def _project_detection_to_world(
        self,
        cx: float,
        cy: float,
        frame_w: int,
        frame_h: int,
        drone_x: float,
        drone_y: float,
        heading_deg: float,
    ) -> Tuple[float, float, str]:
        ex = (float(cx) - frame_w * 0.5) / max(1.0, frame_w * 0.5)
        ey = (float(cy) - frame_h * 0.5) / max(1.0, frame_h * 0.5)
        bearing_deg = (float(heading_deg) + ex * (self.hfov_deg * 0.5)) % 360.0
        # Slight range modulation with vertical angle on screen
        est_range = max(12.0, self.default_range_m * (1.0 - 0.35 * ey))
        rad = math.radians(bearing_deg)
        wx = max(0.0, min(self.tactical_map.width_m, float(drone_x) + est_range * math.sin(rad)))
        wy = max(0.0, min(self.tactical_map.height_m, float(drone_y) - est_range * math.cos(rad)))
        _, _, grid_cell = self.tactical_map.xy_to_grid(wx, wy)
        return wx, wy, grid_cell

    def register_detections(
        self,
        detections: Sequence[Mapping[str, Any]],
        frame_size: Tuple[int, int],
        drone_x: float,
        drone_y: float,
        heading_deg: float,
    ) -> List[TrackedTarget]:
        """Deduplicate current-frame detections and confirm targets seen across >= min_confirm_frames."""
        frame_w, frame_h = int(frame_size[0]), int(frame_size[1])
        now = time.time()
        updated: List[TrackedTarget] = []

        for det in detections:
            cx, cy = det["center"]
            cls_name = str(det.get("class_name", "soldier"))
            zone = "indoor" if str(det.get("zone", "outdoor")) == "indoor" else "outdoor"
            conf = float(det.get("confidence", 0.5))
            bbox = tuple(float(v) for v in det["bbox"])  # type: ignore[assignment]
            d_name_raw = det.get("district_name")
            d_name = str(d_name_raw).strip() if d_name_raw else None
            rel_raw = det.get("district_rel_xy")
            rel_xy = (
                (float(rel_raw[0]), float(rel_raw[1]))
                if (isinstance(rel_raw, (list, tuple)) and len(rel_raw) >= 2)
                else (0.5, 0.5)
            )
            anc_raw = det.get("anchor_class")
            anchor_cls = str(anc_raw).strip().lower() if anc_raw else None

            wx, wy, cell = self._project_detection_to_world(
                cx=float(cx),
                cy=float(cy),
                frame_w=frame_w,
                frame_h=frame_h,
                drone_x=drone_x,
                drone_y=drone_y,
                heading_deg=heading_deg,
            )

            best_target: Optional[TrackedTarget] = None
            best_dist = self.dedup_radius_m
            for target in self._targets.values():
                if target.class_name != cls_name:
                    continue
                dist = math.hypot(target.world_x - wx, target.world_y - wy)
                if dist <= best_dist:
                    best_dist = dist
                    best_target = target

            if best_target is not None:
                best_target.seen_count += 1
                best_target.world_x = 0.7 * best_target.world_x + 0.3 * wx
                best_target.world_y = 0.7 * best_target.world_y + 0.3 * wy
                _, _, best_target.grid_cell = self.tactical_map.xy_to_grid(
                    best_target.world_x, best_target.world_y
                )
                best_target.confidence = round(0.6 * best_target.confidence + 0.4 * conf, 4)
                best_target.last_bbox = bbox  # type: ignore[assignment]
                best_target.last_seen_ts = now
                if d_name is not None:
                    best_target.district_name = d_name
                    best_target.district_rel_xy = rel_xy
                if anchor_cls is not None:
                    best_target.anchor_class = anchor_cls
                if zone == "indoor":
                    best_target.zone = "indoor"
                    best_target.strike_profile = _strike_profile_for_zone("indoor")
                if best_target.seen_count >= self.min_confirm_frames:
                    best_target.confirmed = True
                updated.append(best_target)
            else:
                tid = self._next_id
                self._next_id += 1
                confirmed = self.min_confirm_frames <= 1
                new_target = TrackedTarget(
                    target_id=tid,
                    class_name=cls_name,
                    zone=zone,
                    strike_profile=_strike_profile_for_zone(zone),
                    world_x=wx,
                    world_y=wy,
                    grid_cell=cell,
                    seen_count=1,
                    confirmed=confirmed,
                    status="pending",
                    confidence=round(conf, 4),
                    last_bbox=bbox,  # type: ignore[assignment]
                    last_seen_ts=now,
                    district_name=d_name,
                    district_rel_xy=rel_xy,
                    anchor_class=anchor_cls,
                )
                self._targets[tid] = new_target
                updated.append(new_target)

        return updated

    def build_strike_queue(
        self,
        drone_xy: Optional[Tuple[float, float]] = None,
    ) -> List[TrackedTarget]:
        """Return confirmed pending targets ordered outdoor-first, nearest-first per group."""
        ref_x, ref_y = drone_xy if drone_xy is not None else self.tactical_map.spawn_point
        pending = [
            t
            for t in self._targets.values()
            if t.confirmed and t.status == "pending"
        ]
        pending.sort(
            key=lambda t: (
                0 if t.zone == "outdoor" else 1,
                math.hypot(t.world_x - ref_x, t.world_y - ref_y),
            )
        )
        return pending

    def select_next_target(
        self,
        drone_xy: Optional[Tuple[float, float]] = None,
    ) -> Optional[TrackedTarget]:
        """Return highest-priority confirmed pending target, or None if queue is empty."""
        queue = self.build_strike_queue(drone_xy=drone_xy)
        return queue[0] if queue else None

    def mark_target_result(self, target_id: int, eliminated: bool) -> TrackedTarget:
        """Update strike outcome ('eliminated' or 'missed') for a tracked target."""
        if target_id not in self._targets:
            raise KeyError(f"Unknown target_id: {target_id}")
        target = self._targets[target_id]
        target.status = "eliminated" if eliminated else "missed"
        return target

    def summary(self) -> Dict[str, Any]:
        """Compile mission progress metrics across confirmed and candidate targets."""
        all_t = list(self._targets.values())
        confirmed = [t for t in all_t if t.confirmed]
        pending_out = [t for t in confirmed if t.status == "pending" and t.zone == "outdoor"]
        pending_in = [t for t in confirmed if t.status == "pending" and t.zone == "indoor"]
        eliminated = [t for t in confirmed if t.status == "eliminated"]
        missed = [t for t in confirmed if t.status == "missed"]
        completion = (100.0 * len(eliminated) / len(confirmed)) if confirmed else 0.0

        queue = self.build_strike_queue()
        return {
            "total_candidates": len(all_t),
            "confirmed_total": len(confirmed),
            "pending_outdoor": len(pending_out),
            "pending_indoor": len(pending_in),
            "eliminated": len(eliminated),
            "missed": len(missed),
            "completion_pct": round(completion, 2),
            "strike_queue_ids": [t.target_id for t in queue],
        }

    def save_mission_plan(self, path: Union[str, Path]) -> Path:
        """Save confirmed targets, outdoor->indoor strike queue, and summary to JSON."""
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        queue = self.build_strike_queue()
        payload = {
            "map_id": self.tactical_map.map_id,
            "summary": self.summary(),
            "strike_queue": [asdict(t) for t in queue],
            "all_targets": [asdict(t) for t in self._targets.values()],
        }
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return out_path
