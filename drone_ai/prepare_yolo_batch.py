"""CLI for selecting diverse YOLO labeling batches and splitting labeled datasets."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.detection.dataset_tools import select_diverse_batch, split_labeled_dataset
from src.utils.config import PROJECT_ROOT


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for batch selection or train/val splitting."""
    parser = argparse.ArgumentParser(
        description="Prepare diverse batch_1 screenshots or validate & split labeled YOLO datasets."
    )
    parser.add_argument(
        "--select-batch",
        action="store_true",
        help="Select diverse batch_1 screenshots (default when --split is not passed).",
    )
    parser.add_argument(
        "--split",
        action="store_true",
        help="Validate labeled YOLO .txt annotations and split into train/val dataset.",
    )
    parser.add_argument(
        "--source",
        type=str,
        default=str(PROJECT_ROOT / "data" / "screenshots" / "coastal_village"),
        help="Source screenshot folder for --select-batch.",
    )
    parser.add_argument(
        "--out",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "batch_1"),
        help="Destination folder for --select-batch.",
    )
    parser.add_argument("--count", type=int, default=100, help="Number of diverse frames (default: 100).")
    parser.add_argument("--min-std", type=float, default=16.0, help="Minimum pixel std to skip blank frames.")
    parser.add_argument("--min-brightness", type=float, default=20.0, help="Minimum mean brightness.")
    parser.add_argument(
        "--labeled-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "batch_1"),
        help="Folder containing labeled images for --split.",
    )
    parser.add_argument(
        "--labels-dir",
        type=str,
        default=None,
        help="Optional folder or makesense.ai .zip containing YOLO .txt labels.",
    )
    parser.add_argument(
        "--dataset-root",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset"),
        help="Output YOLO dataset root for --split.",
    )
    parser.add_argument(
        "--classes",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"),
        help="Path to classes.txt.",
    )
    parser.add_argument("--val-ratio", type=float, default=0.15, help="Validation split fraction.")
    parser.add_argument("--include-empty", action="store_true", help="Treat unlabeled images as negative examples.")
    return parser.parse_args()


def main() -> int:
    """Execute batch selection or dataset splitting."""
    args = parse_args()

    if args.split:
        stats = split_labeled_dataset(
            labeled_dir=args.labeled_dir,
            dataset_root=args.dataset_root,
            classes_file=args.classes,
            val_ratio=args.val_ratio,
            labels_dir=args.labels_dir,
            include_unlabeled_as_empty=args.include_empty,
        )
        print(
            f"YOLO dataset ready: {stats['dataset_yaml']} | "
            f"total={stats['total_labeled']} (train={stats['train_count']}, val={stats['val_count']}, "
            f"empty={stats['empty_label_count']})"
        )
        print("Boxes per class:", stats["class_counts"])
        return 0

    manifest = select_diverse_batch(
        source_dir=args.source,
        out_dir=args.out,
        count=args.count,
        min_std=args.min_std,
        min_brightness=args.min_brightness,
        classes_file=args.classes,
    )
    print(
        f"Selected {manifest['selected_count']} diverse frames -> {manifest['out_dir']} "
        f"(filtered={manifest['rejected_count']} low-contrast, remaining_for_wave2={manifest['remaining_count']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
