"""Tactical Battleship (A1-J10) grid, analog clock bearings, and road-corridor tracking."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Deque, Dict, List, Optional, Set, Tuple, Union

import numpy as np
import yaml

from ..utils.config import PROJECT_ROOT

DEFAULT_COASTAL_MAP_PATH: Path = PROJECT_ROOT / "configs" / "maps" / "coastal_village.yaml"


@dataclass(frozen=True)
class RoadSegment:
    """Named polyline corridor representing a navigable road on the tactical map."""

    id: str
    label: str
    points: Tuple[Tuple[float, float], ...]
    width_m: float = 55.0


@dataclass(frozen=True)
class MapPoint:
    """Named map waypoint or landmark coordinate in meters."""

    name: str
    x: float
    y: float
    kind: str = "waypoint"


@dataclass(frozen=True)
class MapTargetMarker:
    """Target marker displayed on the Battleship tactical grid."""

    id: int
    x: float
    y: float
    label: str
    priority: float = 1.0


@dataclass(frozen=True)
class TacticalTelemetry:
    """Current drone tactical state relative to the map grid, clock, and road network."""

    x: float
    y: float
    z: float
    heading_deg: float
    grid_cell: str
    grid_col: int
    grid_row: int
    clock_str: str
    clock_angle_deg: float
    target_clock_str: str
    target_distance_m: float
    nearest_road: str
    road_distance_m: float
    on_road: bool
    visited_cells: int
    total_cells: int
    coverage_pct: float
    waypoints_reached: int
    total_waypoints: int


def azimuth_deg(origin_xy: Tuple[float, float], point_xy: Tuple[float, float]) -> float:
    """Compute clockwise azimuth degrees from North (12:00=0, 03:00=90, 06:00=180, 09:00=270)."""
    dx = float(point_xy[0]) - float(origin_xy[0])
    dy = float(point_xy[1]) - float(origin_xy[1])
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return 0.0
    return math.degrees(math.atan2(dx, -dy)) % 360.0


def angle_to_clock_str(angle_deg: float) -> str:
    """Format a [0, 360) azimuth angle as a 12-hour clock bearing string (HH:MM)."""
    total_minutes = round((angle_deg % 360.0) * 720.0 / 360.0) % 720
    hours = total_minutes // 60
    minutes = total_minutes % 60
    display_hour = 12 if hours == 0 else hours
    return f"{display_hour:02d}:{minutes:02d}"


def _point_to_segment_distance(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> float:
    """Return shortest Euclidean distance from point (px, py) to segment (x1,y1)-(x2,y2)."""
    vx = x2 - x1
    vy = y2 - y1
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / seg_len_sq))
    proj_x = x1 + t * vx
    proj_y = y1 + t * vy
    return math.hypot(px - proj_x, py - proj_y)


class TacticalMap:
    """Map representation with Battleship grid, clock bearings, roads, and exploration state."""

    def __init__(
        self,
        map_id: str,
        name: str,
        width_m: float = 1000.0,
        height_m: float = 1000.0,
        grid_cols: int = 10,
        grid_rows: int = 10,
        clock_reference: Tuple[float, float] = (500.0, 500.0),
        spawn_point: Tuple[float, float] = (152.0, 593.0),
        spawn_altitude_m: float = 35.0,
        spawn_heading_deg: float = 45.0,
        initial_target: Tuple[float, float] = (500.0, 240.0),
        waypoint_radius_m: float = 55.0,
        water_polygon: Tuple[Tuple[float, float], ...] = (),
        roads: Tuple[RoadSegment, ...] = (),
        waypoints: Tuple[MapPoint, ...] = (),
        landmarks: Tuple[MapPoint, ...] = (),
    ) -> None:
        self.map_id = map_id
        self.name = name
        self.width_m = float(width_m)
        self.height_m = float(height_m)
        self.grid_cols = int(grid_cols)
        self.grid_rows = int(grid_rows)
        self.clock_reference = (float(clock_reference[0]), float(clock_reference[1]))
        self.spawn_point = (float(spawn_point[0]), float(spawn_point[1]))
        self.spawn_altitude_m = float(spawn_altitude_m)
        self.spawn_heading_deg = float(spawn_heading_deg) % 360.0
        self.initial_target = (float(initial_target[0]), float(initial_target[1]))
        self.waypoint_radius_m = float(waypoint_radius_m)
        self.water_polygon = tuple((float(p[0]), float(p[1])) for p in water_polygon)
        self.roads = tuple(roads)
        self.waypoints = tuple(waypoints)
        self.landmarks = tuple(landmarks)

        self.visit_counts: np.ndarray = np.zeros((self.grid_rows, self.grid_cols), dtype=np.int32)
        self.trail: Deque[Tuple[float, float]] = deque(maxlen=400)
        self.reached_waypoints: Set[str] = set()
        self.targets: Dict[int, MapTargetMarker] = {}
        self._next_target_id: int = 1
        self.last_telemetry: Optional[TacticalTelemetry] = None

    @classmethod
    def from_yaml(cls, path: Union[str, Path]) -> "TacticalMap":
        """Load tactical map layout, roads, waypoints, and landmarks from YAML."""
        in_path = Path(path)
        with in_path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}

        roads = tuple(
            RoadSegment(
                id=str(r["id"]),
                label=str(r.get("label", r["id"])),
                points=tuple((float(p[0]), float(p[1])) for p in r.get("points", ())),
                width_m=float(r.get("width_m", 55.0)),
            )
            for r in raw.get("roads", ())
        )
        waypoints = tuple(
            MapPoint(
                name=str(w["name"]),
                x=float(w["x"]),
                y=float(w["y"]),
                kind="waypoint",
            )
            for w in raw.get("waypoints", ())
        )
        landmarks = tuple(
            MapPoint(
                name=str(lm["name"]),
                x=float(lm["x"]),
                y=float(lm["y"]),
                kind="landmark",
            )
            for lm in raw.get("landmarks", ())
        )
        water = tuple((float(p[0]), float(p[1])) for p in raw.get("water_polygon", ()))
        return cls(
            map_id=str(raw.get("id", in_path.stem)),
            name=str(raw.get("name", in_path.stem)),
            width_m=float(raw.get("width_m", 1000.0)),
            height_m=float(raw.get("height_m", 1000.0)),
            grid_cols=int(raw.get("grid_cols", 10)),
            grid_rows=int(raw.get("grid_rows", 10)),
            clock_reference=tuple(raw.get("clock_reference", (500.0, 500.0))),  # type: ignore[arg-type]
            spawn_point=tuple(raw.get("spawn_point", (152.0, 593.0))),  # type: ignore[arg-type]
            spawn_altitude_m=float(raw.get("spawn_altitude_m", 35.0)),
            spawn_heading_deg=float(raw.get("spawn_heading_deg", 45.0)),
            initial_target=tuple(raw.get("initial_target", (500.0, 240.0))),  # type: ignore[arg-type]
            waypoint_radius_m=float(raw.get("waypoint_radius_m", 55.0)),
            water_polygon=water,
            roads=roads,
            waypoints=waypoints,
            landmarks=landmarks,
        )

    @classmethod
    def default_coastal_village(cls) -> "TacticalMap":
        """Load Map 1 ('Прибрежный посёлок') from default YAML config."""
        if DEFAULT_COASTAL_MAP_PATH.exists():
            return cls.from_yaml(DEFAULT_COASTAL_MAP_PATH)
        return cls(map_id="coastal_village", name="Прибрежный посёлок")

    def xy_to_grid(self, x: float, y: float) -> Tuple[int, int, str]:
        """Convert (x, y) meters into Battleship coordinates (col, row, 'A1'-'J10')."""
        cell_w = self.width_m / self.grid_cols
        cell_h = self.height_m / self.grid_rows
        col = max(0, min(self.grid_cols - 1, int(x / cell_w)))
        row = max(0, min(self.grid_rows - 1, int(y / cell_h)))
        label = f"{chr(ord('A') + col)}{row + 1}"
        return col, row, label

    def grid_to_xy(self, cell: str) -> Tuple[float, float]:
        """Convert Battleship cell label (e.g., 'B6') to cell center (x, y) in meters."""
        cleaned = cell.strip().upper()
        if len(cleaned) < 2 or not cleaned[0].isalpha() or not cleaned[1:].isdigit():
            raise ValueError(f"Invalid Battleship cell: {cell!r}")
        col = ord(cleaned[0]) - ord("A")
        row = int(cleaned[1:]) - 1
        if not (0 <= col < self.grid_cols and 0 <= row < self.grid_rows):
            raise ValueError(f"Cell {cell!r} out of {self.grid_cols}x{self.grid_rows} bounds")
        cell_w = self.width_m / self.grid_cols
        cell_h = self.height_m / self.grid_rows
        return ((col + 0.5) * cell_w, (row + 0.5) * cell_h)

    def nearest_road_info(self, x: float, y: float) -> Tuple[str, float, bool]:
        """Find closest road corridor and whether (x, y) is inside its width."""
        best_id = ""
        best_dist = float("inf")
        best_width = 0.0

        for road in self.roads:
            pts = road.points
            if len(pts) == 1:
                dist = math.hypot(x - pts[0][0], y - pts[0][1])
            else:
                dist = min(
                    (
                        _point_to_segment_distance(
                            x,
                            y,
                            pts[i][0],
                            pts[i][1],
                            pts[i + 1][0],
                            pts[i + 1][1],
                        )
                        for i in range(len(pts) - 1)
                    ),
                    default=float("inf"),
                )
            if dist < best_dist:
                best_dist = dist
                best_id = road.id
                best_width = road.width_m

        if not best_id:
            return "", float("inf"), False
        return best_id, float(best_dist), bool(best_dist <= best_width * 0.5)

    def add_target(
        self,
        x: float,
        y: float,
        label: str,
        priority: float = 1.0,
    ) -> int:
        """Register a target marker on the tactical map and return its ID."""
        tid = self._next_target_id
        self._next_target_id += 1
        self.targets[tid] = MapTargetMarker(
            id=tid,
            x=float(x),
            y=float(y),
            label=label,
            priority=float(priority),
        )
        return tid

    def clear_targets(self) -> None:
        """Remove all dynamic target markers from the tactical map."""
        self.targets.clear()

    def reset_session(self) -> None:
        """Clear visited Battleship cells, flight trail, and reached road waypoints."""
        self.visit_counts.fill(0)
        self.trail.clear()
        self.reached_waypoints.clear()
        self.last_telemetry = None

    def update_pose(
        self,
        x: float,
        y: float,
        z: float,
        heading_deg: float,
    ) -> Tuple[TacticalTelemetry, bool, Optional[str]]:
        """Record drone pose, update green Battleship coverage, and compute clock bearings."""
        cx = max(0.0, min(self.width_m, float(x)))
        cy = max(0.0, min(self.height_m, float(y)))
        cz = float(z)
        hdg = float(heading_deg) % 360.0

        col, row, cell_label = self.xy_to_grid(cx, cy)
        self.visit_counts[row, col] += 1
        is_new_cell = bool(self.visit_counts[row, col] == 1)
        self.trail.append((cx, cy))

        # Start a new patrol lap if the previous lap already completed all waypoints
        if self.waypoints and len(self.reached_waypoints) >= len(self.waypoints):
            self.reached_waypoints.clear()

        reached_wp: Optional[str] = None
        for wp in self.waypoints:
            if wp.name in self.reached_waypoints:
                continue
            if math.hypot(cx - wp.x, cy - wp.y) <= self.waypoint_radius_m:
                self.reached_waypoints.add(wp.name)
                reached_wp = wp.name
                break

        clock_angle = azimuth_deg(self.clock_reference, (cx, cy))
        clock_str = angle_to_clock_str(clock_angle)
        target_angle = azimuth_deg((cx, cy), self.initial_target)
        target_clock_str = angle_to_clock_str(target_angle)
        target_dist = math.hypot(self.initial_target[0] - cx, self.initial_target[1] - cy)

        road_id, road_dist, on_road = self.nearest_road_info(cx, cy)
        visited = int(np.count_nonzero(self.visit_counts))
        total_cells = self.grid_rows * self.grid_cols

        telemetry = TacticalTelemetry(
            x=cx,
            y=cy,
            z=cz,
            heading_deg=hdg,
            grid_cell=cell_label,
            grid_col=col,
            grid_row=row,
            clock_str=clock_str,
            clock_angle_deg=clock_angle,
            target_clock_str=target_clock_str,
            target_distance_m=target_dist,
            nearest_road=road_id,
            road_distance_m=road_dist,
            on_road=on_road,
            visited_cells=visited,
            total_cells=total_cells,
            coverage_pct=(visited / max(1, total_cells)) * 100.0,
            waypoints_reached=len(self.reached_waypoints),
            total_waypoints=len(self.waypoints),
        )
        self.last_telemetry = telemetry
        return telemetry, is_new_cell, reached_wp
