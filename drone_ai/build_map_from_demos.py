"""CLI for building simplified tactical road corridors and waypoints from recorded flight demos."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.navigation.map_builder import build_map_from_demos, discover_demo_dirs
from src.utils.config import PROJECT_ROOT


def parse_args() -> argparse.Namespace:
    """Parse CLI options for map reconstruction from flight demonstrations."""
    parser = argparse.ArgumentParser(
        description="Reconstruct road corridors and waypoints from recorded Keyboard+Mouse flights."
    )
    parser.add_argument(
        "--demos-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "demos" / "coastal_village"),
        help="Directory containing recorded demo_* sessions (or single demo folder).",
    )
    parser.add_argument(
        "--base-map",
        type=str,
        default=str(PROJECT_ROOT / "configs" / "maps" / "coastal_village.yaml"),
        help="Base map YAML template.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(PROJECT_ROOT / "configs" / "maps" / "coastal_village_recorded.yaml"),
        help="Output YAML path for the reconstructed map.",
    )
    parser.add_argument(
        "--preview",
        type=str,
        default=str(PROJECT_ROOT / "data" / "screenshots" / "recorded_map_preview.png"),
        help="Optional output path for Battleship+Clock preview image.",
    )
    parser.add_argument(
        "--epsilon",
        type=float,
        default=25.0,
        help="Polyline simplification tolerance in meters (default: 25.0).",
    )
    parser.add_argument(
        "--road-width",
        type=float,
        default=60.0,
        help="Recorded road corridor width in meters (default: 60.0).",
    )
    parser.add_argument(
        "--replace-roads",
        action="store_true",
        help="Replace base-map roads instead of appending recorded roads.",
    )
    return parser.parse_args()


def main() -> int:
    """Build tactical map YAML and preview PNG from recorded demos."""
    args = parse_args()
    demo_dirs = discover_demo_dirs(args.demos_dir)
    if not demo_dirs:
        raise FileNotFoundError(
            f"No recorded demos found in {args.demos_dir}. Record a flight first with record_flight.py."
        )

    tmap = build_map_from_demos(
        demo_dirs=demo_dirs,
        base_map_path=args.base_map,
        output_yaml_path=args.output,
        road_width_m=args.road_width,
        epsilon_m=args.epsilon,
        replace_existing_roads=args.replace_roads,
        preview_png_path=args.preview,
    )
    print(
        f"Map rebuilt from {len(demo_dirs)} demo(s) -> {args.output} "
        f"(roads={len(tmap.roads)}, waypoints={len(tmap.waypoints)})"
    )
    if args.preview:
        print(f"Preview saved to: {args.preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
