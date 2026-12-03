"""CLI for Wave-1 YOLOv8 training (and optional Wave-2 auto-labeling of remaining frames)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List

from src.detection.dataset_tools import merge_labeled_datasets, split_labeled_dataset
from src.detection.yolo_trainer import TargetDetector
from src.utils.config import PROJECT_ROOT


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for YOLOv8 training."""
    parser = argparse.ArgumentParser(
        description="Train YOLOv8 on labeled drone screenshots (GTX 1650 optimized)."
    )
    parser.add_argument(
        "--labeled-dir",
        type=str,
        default=None,
        help="Optional labeled batch folder (automatically validates & splits before training).",
    )
    parser.add_argument(
        "--labels-dir",
        type=str,
        default=None,
        help="Optional folder or makesense.ai .zip containing .txt labels.",
    )
    parser.add_argument(
        "--dataset-root",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset"),
        help="YOLO dataset root when --labeled-dir is used.",
    )
    parser.add_argument(
        "--classes",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"),
        help="Path to classes.txt.",
    )
    parser.add_argument(
        "--merge-datasets",
        nargs="+",
        type=str,
        default=None,
        help="Merge multiple labeled/collected YOLO datasets (e.g. Floor 1 + Floor 2 + Floor 3) before training.",
    )
    parser.add_argument(
        "--skip-missing-sources",
        action="store_true",
        help="Skip missing or empty directories in --merge-datasets instead of failing.",
    )
    parser.add_argument(
        "--data",
        type=str,
        default=str(PROJECT_ROOT / "data" / "yolo_dataset" / "dataset.yaml"),
        help="Path to dataset.yaml.",
    )
    parser.add_argument("--model", type=str, default="yolov8n.pt", help="Base YOLO weights (default: yolov8n.pt).")
    parser.add_argument("--epochs", type=int, default=80, help="Training epochs (default: 80).")
    parser.add_argument("--batch", type=int, default=8, help="Batch size (default: 8 for 4GB VRAM).")
    parser.add_argument("--imgsz", type=int, default=640, help="Image size (default: 640).")
    parser.add_argument(
        "--project",
        type=str,
        default=str(PROJECT_ROOT / "data" / "models" / "yolo"),
        help="Project output directory for trained YOLO runs.",
    )
    parser.add_argument("--name", type=str, default="coastal_v1", help="Run name under project directory.")
    parser.add_argument(
        "--autolabel-remaining",
        action="store_true",
        help="After training, auto-label remaining screenshots listed in batch_manifest.json.",
    )
    parser.add_argument(
        "--autolabel-conf",
        type=float,
        default=0.35,
        help="Confidence threshold for Wave-2 auto-labeling (default: 0.35).",
    )
    return parser.parse_args()


def _remaining_images_from_manifest(labeled_dir: Path) -> List[Path]:
    """Read remaining_files from batch_manifest.json if present."""
    manifest_path = labeled_dir / "batch_manifest.json"
    if not manifest_path.exists():
        return []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    src_dir = Path(manifest["source_dir"])
    return [src_dir / name for name in manifest.get("remaining_files", ())]


def main() -> int:
    """Split dataset if requested, train YOLO, and optionally run Wave-2 auto-labeling."""
    args = parse_args()
    data_yaml = Path(args.data)

    if args.merge_datasets:
        stats = merge_labeled_datasets(
            source_dirs=args.merge_datasets,
            dataset_root=args.dataset_root,
            classes_file=args.classes,
            skip_missing=args.skip_missing_sources,
        )
        data_yaml = Path(stats["dataset_yaml"])
        print(
            f"Merged {len(stats['per_source'])} datasets -> train={stats['train_count']}, "
            f"val={stats['val_count']}, total={stats['total_labeled']}, "
            f"empty_neg={stats['empty_label_count']}, boxes={sum(stats['class_counts'].values())}"
        )
        for src_name, src_stats in stats["per_source"].items():
            print(
                f"  - {src_name}: total={src_stats['total']} "
                f"(pos={src_stats['pos']}, neg={src_stats['neg']}, boxes={src_stats['boxes']}, "
                f"train={src_stats['train']}, val={src_stats['val']})"
            )
    elif args.labeled_dir is not None:
        stats = split_labeled_dataset(
            labeled_dir=args.labeled_dir,
            dataset_root=args.dataset_root,
            classes_file=args.classes,
            labels_dir=args.labels_dir,
        )
        data_yaml = Path(stats["dataset_yaml"])
        print(
            f"Prepared dataset: train={stats['train_count']}, val={stats['val_count']}, "
            f"boxes={sum(stats['class_counts'].values())}"
        )

    if not data_yaml.exists():
        raise FileNotFoundError(
            f"dataset.yaml not found at {data_yaml}. Pass --labeled-dir to build it first."
        )

    detector = TargetDetector(default_weights=args.model)
    best_weights = detector.train(
        data_yaml=data_yaml,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        project=args.project,
        name=args.name,
    )
    print(f"YOLO training complete. Best weights: {best_weights}")

    if args.autolabel_remaining:
        src_batch = Path(args.labeled_dir) if args.labeled_dir else PROJECT_ROOT / "data" / "yolo_dataset" / "batch_1"
        remaining = _remaining_images_from_manifest(src_batch)
        if not remaining:
            print("No remaining_files found in batch_manifest.json; skipping auto-labeling.")
        else:
            trained = TargetDetector(model_path=best_weights)
            out_dir = Path(args.dataset_root) / "batch_2_autolabeled"
            summary = trained.autolabel_images(
                image_paths=remaining,
                output_dir=out_dir,
                classes_file=args.classes,
                conf_threshold=args.autolabel_conf,
                imgsz=args.imgsz,
                save_annotated_previews=True,
            )
            print(
                f"Wave-2 auto-labeling complete -> {summary['output_dir']} | "
                f"images={summary['total_images']}, boxes={summary['total_boxes']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
