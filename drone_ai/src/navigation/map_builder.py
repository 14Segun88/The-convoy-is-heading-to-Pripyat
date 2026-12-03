"""Build simplified road corridors, waypoints, and anchors from recorded flight demos."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from PIL import Image
import yaml

from .tactical_hud import render_tactical_frame
from .tactical_map import MapPoint, RoadSegment, TacticalMap


def load_demo_trajectory(demo_dir: Union[str, Path]) -> np.ndarray:
    """Load (N, 2) float32 trajectory [(x, y), ...] from raw_inputs.jsonl inside demo_dir."""
    jsonl_path = Path(demo_dir) / "raw_inputs.jsonl"
    if not jsonl_path.exists():
        return np.zeros((0, 2), dtype=np.float32)

    pts: List[Tuple[float, float]] = []
    with jsonl_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if "x" in item and "y" in item:
                pts.append((float(item["x"]), float(item["y"])))
    if not pts:
        return np.zeros((0, 2), dtype=np.float32)
    return np.asarray(pts, dtype=np.float32)


def simplify_polyline(
    points: np.ndarray,
    epsilon_m: float = 25.0,
) -> List[Tuple[float, float]]:
    """Simplify dense trajectory points into clean road vertices using cv2.approxPolyDP."""
    arr = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    if len(arr) == 0:
        return []
    if len(arr) == 1:
        return [(float(arr[0, 0]), float(arr[0, 1]))]

    contour = arr.reshape(-1, 1, 2)
    approx = cv2.approxPolyDP(contour, epsilon=float(epsilon_m), closed=False)
    simplified = [(float(p[0, 0]), float(p[0, 1])) for p in approx]
    if len(simplified) == 1:
        simplified.append((float(arr[-1, 0]), float(arr[-1, 1])))
    return simplified


def sample_waypoints(
    polyline: Sequence[Tuple[float, float]],
    spacing_m: float = 140.0,
    prefix: str = "wp",
) -> List[MapPoint]:
    """Sample evenly spaced patrol waypoints along a simplified road polyline."""
    if not polyline:
        return []
    spacing = max(10.0, float(spacing_m))
    waypoints: List[MapPoint] = [
        MapPoint(name=f"{prefix}_0", x=float(polyline[0][0]), y=float(polyline[0][1]))
    ]
    accum = 0.0
    wp_idx = 1

    for i in range(len(polyline) - 1):
        x1, y1 = polyline[i]
        x2, y2 = polyline[i + 1]
        seg_len = math.hypot(x2 - x1, y2 - y1)
        if seg_len <= 1e-6:
            continue
        dist_along = spacing - accum
        while dist_along <= seg_len + 1e-6:
            t = min(1.0, dist_along / seg_len)
            wx = x1 + t * (x2 - x1)
            wy = y1 + t * (y2 - y1)
            waypoints.append(MapPoint(name=f"{prefix}_{wp_idx}", x=float(wx), y=float(wy)))
            wp_idx += 1
            dist_along += spacing
        accum = (accum + seg_len) % spacing

    last_x, last_y = polyline[-1]
    if math.hypot(last_x - waypoints[-1].x, last_y - waypoints[-1].y) > spacing * 0.35:
        waypoints.append(MapPoint(name=f"{prefix}_{wp_idx}", x=float(last_x), y=float(last_y)))
    return waypoints


def discover_demo_dirs(demos_root: Union[str, Path]) -> List[Path]:
    """Return sorted list of demo session folders containing raw_inputs.jsonl or frames.npy."""
    root = Path(demos_root)
    if not root.exists():
        return []
    if (root / "raw_inputs.jsonl").exists() or (root / "frames.npy").exists():
        return [root]
    return sorted(
        [
            p
            for p in root.iterdir()
            if p.is_dir() and ((p / "raw_inputs.jsonl").exists() or (p / "frames.npy").exists())
        ]
    )


def build_map_from_demos(
    demo_dirs: Sequence[Union[str, Path]],
    base_map_path: Union[str, Path],
    output_yaml_path: Union[str, Path],
    road_width_m: float = 60.0,
    epsilon_m: float = 25.0,
    waypoint_spacing_m: float = 140.0,
    replace_existing_roads: bool = False,
    preview_png_path: Optional[Union[str, Path]] = None,
) -> TacticalMap:
    """Reconstruct recorded road corridors, waypoints, and anchors into a tactical map YAML."""
    base_path = Path(base_map_path)
    with base_path.open("r", encoding="utf-8") as fh:
        raw_yaml: Dict[str, Any] = yaml.safe_load(fh) or {}

    base_map = TacticalMap.from_yaml(base_path)
    recorded_roads: List[Dict[str, Any]] = [] if replace_existing_roads else list(raw_yaml.get("roads", []))
    recorded_wps: List[Dict[str, Any]] = [] if replace_existing_roads else list(raw_yaml.get("waypoints", []))
    anchors: List[Dict[str, Any]] = list(raw_yaml.get("anchors", []))

    for idx, d_dir in enumerate(demo_dirs, start=1):
        demo_path = Path(d_dir)
        traj = load_demo_trajectory(demo_path)
        if len(traj) >= 2:
            poly = simplify_polyline(traj, epsilon_m=epsilon_m)
            road_id = f"recorded_road_{idx}"
            recorded_roads.append(
                {
                    "id": road_id,
                    "label": f"Записанный маршрут #{idx}",
                    "width_m": float(road_width_m),
                    "points": [[round(px, 1), round(py, 1)] for px, py in poly],
                }
            )
            wps = sample_waypoints(poly, spacing_m=waypoint_spacing_m, prefix=f"rec{idx}_wp")
            for wp in wps:
                recorded_wps.append({"name": wp.name, "x": round(wp.x, 1), "y": round(wp.y, 1)})

        summary_path = demo_path / "summary.json"
        if summary_path.exists():
            with summary_path.open("r", encoding="utf-8") as fh:
                summary = json.load(fh)
            for anc in summary.get("anchors", ()):
                kf_rel = anc.get("file", "")
                anchors.append(
                    {
                        "name": anc.get("name", f"anchor_{idx}"),
                        "image_path": str((demo_path / kf_rel).resolve()) if kf_rel else "",
                        "x": float(anc.get("x", 0.0)),
                        "y": float(anc.get("y", 0.0)),
                        "heading_deg": float(anc.get("heading_deg", 0.0)),
                    }
                )

    raw_yaml["roads"] = recorded_roads
    raw_yaml["waypoints"] = recorded_wps
    if anchors:
        raw_yaml["anchors"] = anchors

    out_yaml = Path(output_yaml_path)
    out_yaml.parent.mkdir(parents=True, exist_ok=True)
    with out_yaml.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(raw_yaml, fh, allow_unicode=True, sort_keys=False)

    rebuilt = TacticalMap.from_yaml(out_yaml)

    if preview_png_path is not None:
        rebuilt.reset_session()
        for d_dir in demo_dirs:
            traj = load_demo_trajectory(d_dir)
            for px, py in traj:
                rebuilt.update_pose(float(px), float(py), base_map.spawn_altitude_m, base_map.spawn_heading_deg)
        if rebuilt.last_telemetry is None:
            rebuilt.update_pose(
                rebuilt.spawn_point[0],
                rebuilt.spawn_point[1],
                rebuilt.spawn_altitude_m,
                rebuilt.spawn_heading_deg,
            )
        assert rebuilt.last_telemetry is not None
        frame = render_tactical_frame(rebuilt, rebuilt.last_telemetry)
        prev_path = Path(preview_png_path)
        prev_path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(frame).save(prev_path)

    return rebuilt
