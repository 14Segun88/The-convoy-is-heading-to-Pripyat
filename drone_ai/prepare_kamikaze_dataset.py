"""CLI for exporting Kamikaze RGB sorties to Behavior Cloning and curated YOLO datasets."""

from __future__ import annotations

import argparse

from src.detection.kamikaze_dataset import (
    build_kamikaze_bc_dataset,
    extract_kamikaze_yolo_batch,
)


def parse_args() -> argparse.Namespace:
    """Parse CLI options for Kamikaze RGB dataset preparation."""
    parser = argparse.ArgumentParser(
        description="Convert Kamikaze RGB sorties into BC (.npy) and curated YOLO labeling batches."
    )
    parser.add_argument(
        "--kamikaze-dir",
        type=str,
        default=r"D:\drone_ai_demos\kamikaze_rgb_demos",
        help="Input directory containing sortie_* folders.",
    )
    parser.add_argument(
        "--kill-log",
        type=str,
        default=r"D:\drone_ai_demos\coach_session\kill_log.jsonl",
        help="Path to coach_session kill_log.jsonl.",
    )
    parser.add_argument(
        "--bc-out",
        type=str,
        default=r"D:\drone_ai_demos\kamikaze_bc_dataset",
        help="Output root for DemoStackDataset sortie folders (frames.npy + actions.npy).",
    )
    parser.add_argument(
        "--yolo-batch-out",
        type=str,
        default=r"D:\drone_ai_demos\kamikaze_rgb_yolo_batch1",
        help="Output folder for cropped diverse RGB frames and classes.txt.",
    )
    parser.add_argument("--yolo-count", type=int, default=120, help="Target YOLO batch frame count (default: 120).")
    parser.add_argument(
        "--mouse-scale",
        type=float,
        default=60.0,
        help="Mouse delta pixels mapped to full pitch/roll unit stick (default: 60.0).",
    )
    parser.add_argument("--min-frames", type=int, default=15, help="Minimum frames per sortie for BC export (default: 15).")
    parser.add_argument("--confirmed-only", action="store_true", help="Export only confirmed-kill sorties for BC.")
    parser.add_argument("--skip-bc", action="store_true", help="Skip Behavior Cloning dataset export.")
    parser.add_argument("--skip-yolo-batch", action="store_true", help="Skip curated RGB YOLO batch extraction.")
    return parser.parse_args()


def main() -> int:
    """Execute Kamikaze BC dataset export and/or YOLO batch extraction."""
    args = parse_args()
    if not args.skip_bc:
        bc_stats = build_kamikaze_bc_dataset(
            kamikaze_dir=args.kamikaze_dir,
            out_dir=args.bc_out,
            kill_log_path=args.kill_log,
            mouse_scale_px=args.mouse_scale,
            min_frames=args.min_frames,
            confirmed_only=args.confirmed_only,
        )
        print(
            f"BC dataset ready: {bc_stats['sorties_exported']} sorties "
            f"(confirmed={bc_stats['confirmed_sorties_exported']}), "
            f"{bc_stats['total_frames']} frames -> {bc_stats['out_dir']} "
            f"(bad_json={bc_stats['bad_json_rows']})"
        )

    if not args.skip_yolo_batch:
        yolo_stats = extract_kamikaze_yolo_batch(
            kamikaze_dir=args.kamikaze_dir,
            out_dir=args.yolo_batch_out,
            kill_log_path=args.kill_log,
            count=args.yolo_count,
        )
        print(
            f"YOLO batch ready: {yolo_stats['selected_count']} frames "
            f"(kills={yolo_stats['confirmed_kill_frames']}, indoor={yolo_stats['indoor_frames']}) "
            f"-> {yolo_stats['out_dir']}"
        )
        if yolo_stats.get("contact_sheet"):
            print(f"Contact sheet -> {yolo_stats['contact_sheet']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
