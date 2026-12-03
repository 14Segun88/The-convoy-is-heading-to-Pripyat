"""CLI for Wave-2 auto-labeling remaining screenshots using trained YOLO weights."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.detection.yolo_trainer import TargetDetector
from src.utils.config import PROJECT_ROOT

_IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def parse_args() -> argparse.Namespace:
    """Parse CLI options for Wave-2 auto-labeling."""
    parser = argparse.ArgumentParser(
        description="Auto-label remaining screenshots in YOLO .txt format using trained weights."
    )
    parser.add_argument(
        "--weights",
        type=str,
        default=str(PROJECT_ROOT / "data" / "models" / "yolo" / "coastal_v1" / "weights" / "best.pt"),
        help="Trained YOLO .pt weights path.",
    )
    parser.add_argument(
        "--source-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "screenshots" / "coastal_village"),
        help="Folder containing all raw screenshots.",
    )
    parser.add_argument(
        "--exclude-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "batch_1"),
        help="Optional already-labeled batch folder to exclude.",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "batch_2_autolabeled"),
        help="Output folder for auto-labeled images and .txt annotations.",
    )
    parser.add_argument(
        "--classes",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"),
        help="Path to classes.txt.",
    )
    parser.add_argument("--conf", type=float, default=0.35, help="Detection confidence threshold.")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference image size.")
    parser.add_argument("--previews", action="store_true", help="Save annotated preview images to _previews/.")
    return parser.parse_args()


def main() -> int:
    """Run Wave-2 auto-labeling on unlabeled screenshots."""
    args = parse_args()
    weights_path = Path(args.weights)
    if not weights_path.exists():
        raise FileNotFoundError(f"YOLO weights not found: {weights_path}")

    src_dir = Path(args.source_dir)
    exclude_names = set()
    if args.exclude_dir and Path(args.exclude_dir).exists():
        exclude_names = {
            p.name for p in Path(args.exclude_dir).iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
        }

    candidates = sorted(
        p
        for p in src_dir.iterdir()
        if p.is_file() and p.suffix.lower() in _IMAGE_EXTS and p.name not in exclude_names
    )
    if not candidates:
        raise ValueError(f"No unlabeled images found in {src_dir} after excluding {args.exclude_dir}.")

    detector = TargetDetector(model_path=weights_path)
    summary = detector.autolabel_images(
        image_paths=candidates,
        output_dir=args.out_dir,
        classes_file=args.classes,
        conf_threshold=args.conf,
        imgsz=args.imgsz,
        save_annotated_previews=args.previews,
    )
    print(
        f"Auto-labeled {summary['total_images']} images ({summary['images_with_detections']} with boxes, "
        f"total={summary['total_boxes']}) -> {summary['output_dir']}"
    )
    print("Detections per class:", summary["class_counts"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
