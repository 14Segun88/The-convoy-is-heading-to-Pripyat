"""Unit tests for YOLO batch selection, label validation, splitting, and auto-labeling."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import numpy as np
from PIL import Image
import pytest
import torch
import torchvision
import ultralytics
import yaml

from src.detection.dataset_tools import (
    merge_labeled_datasets,
    select_diverse_batch,
    split_labeled_dataset,
    validate_yolo_label,
)
from src.detection.yolo_trainer import TargetDetector
from src.utils.config import PROJECT_ROOT


def test_torchvision_and_ultralytics_cuda_intact() -> None:
    """Verify torchvision and ultralytics import without downgrading CUDA torch."""
    assert "+cu" in torch.__version__
    assert torch.cuda.is_available()
    assert hasattr(torchvision, "__version__")
    assert hasattr(ultralytics, "YOLO")


def test_select_diverse_batch_filters_blank_and_picks_diverse(tmp_path: Path) -> None:
    """Verify select_diverse_batch drops low-contrast frames and writes manifest + classes."""
    src_dir = tmp_path / "raw"
    out_dir = tmp_path / "batch_1"
    src_dir.mkdir()

    # Create 2 flat sky-only/blank frames that should be rejected
    flat = np.full((60, 80, 3), 180, dtype=np.uint8)
    Image.fromarray(flat).save(src_dir / "img_00001.jpg")
    Image.fromarray(flat).save(src_dir / "img_00002.jpg")

    # Create 10 varied high-contrast images
    rng = np.random.default_rng(7)
    for idx in range(3, 13):
        arr = rng.integers(0, 255, size=(60, 80, 3), dtype=np.uint8)
        arr[:, : idx * 5 % 80, 0] = (idx * 25) % 255
        Image.fromarray(arr).save(src_dir / f"img_{idx:05d}.jpg")

    classes_src = PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"
    manifest = select_diverse_batch(
        source_dir=src_dir,
        out_dir=out_dir,
        count=5,
        min_std=16.0,
        classes_file=classes_src,
    )

    assert manifest["total_source_images"] == 12
    assert manifest["rejected_count"] == 2
    assert manifest["selected_count"] == 5
    assert manifest["remaining_count"] == 5
    assert (out_dir / "classes.txt").exists()
    assert (out_dir / "batch_manifest.json").exists()
    assert len(list(out_dir.glob("img_*.jpg"))) == 5


def test_validate_and_split_labeled_dataset_including_zip(tmp_path: Path) -> None:
    """Verify YOLO label validation, zip label extraction, train/val split, and dataset.yaml."""
    batch_dir = tmp_path / "batch"
    dataset_root = tmp_path / "yolo_ds"
    batch_dir.mkdir()

    img_names = [f"img_{i:05d}.jpg" for i in range(1, 9)]
    for name in img_names:
        Image.new("RGB", (100, 100), color=(120, 140, 160)).save(batch_dir / name)

    # Package 7 positive labels + 1 empty negative label into a makesense.ai-style zip
    zip_path = tmp_path / "labels.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for i, name in enumerate(img_names):
            stem = Path(name).stem
            content = "" if i == 7 else f"{i % 3} 0.500000 0.500000 0.250000 0.250000\n"
            zf.writestr(f"labels/{stem}.txt", content)

    bad_lbl = tmp_path / "bad.txt"
    bad_lbl.write_text("99 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    _, errs = validate_yolo_label(bad_lbl, num_classes=14)
    assert len(errs) == 1

    good_new_lbl = tmp_path / "good_new.txt"
    good_new_lbl.write_text("11 0.5 0.5 0.2 0.2\n13 0.3 0.4 0.1 0.1\n", encoding="utf-8")
    good_cids, good_errs = validate_yolo_label(good_new_lbl)
    assert good_errs == []
    assert good_cids == [11, 13]

    classes_src = PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"
    stats = split_labeled_dataset(
        labeled_dir=batch_dir,
        dataset_root=dataset_root,
        classes_file=classes_src,
        val_ratio=0.25,
        labels_dir=zip_path,
    )

    assert stats["total_labeled"] == 8
    assert stats["train_count"] == 6
    assert stats["val_count"] == 2
    assert stats["empty_label_count"] == 1
    ds_yaml = yaml.safe_load(Path(stats["dataset_yaml"]).read_text(encoding="utf-8"))
    assert Path(ds_yaml["path"]).is_absolute()
    assert ds_yaml["nc"] == 14


def test_target_detector_autolabel_with_mock_model(tmp_path: Path) -> None:
    """Verify TargetDetector.detect and autolabel_images produce valid YOLO .txt files."""
    src_dir = tmp_path / "imgs"
    out_dir = tmp_path / "autolabeled"
    src_dir.mkdir()
    img_path = src_dir / "img_00010.jpg"
    Image.new("RGB", (200, 100), color=(100, 120, 140)).save(img_path)

    fake_box = SimpleNamespace(
        xyxy=[np.array([20.0, 10.0, 120.0, 60.0], dtype=np.float32)],
        conf=[np.array([0.85], dtype=np.float32)],
        cls=[np.array([7], dtype=np.float32)],
    )
    fake_res = SimpleNamespace(boxes=[fake_box])
    fake_model = SimpleNamespace(
        names={i: name for i, name in enumerate(["soldier", "vehicle", "btr", "boat", "quad_moto", "reb", "air_defense", "road", "landmark_crane", "landmark_tank", "landmark_lighthouse", "building", "pole", "pier"])},
        predict=lambda *args, **kwargs: [fake_res],
    )

    detector = TargetDetector(model_instance=fake_model)
    classes_src = PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"
    summary = detector.autolabel_images(
        image_paths=[img_path],
        output_dir=out_dir,
        classes_file=classes_src,
        save_annotated_previews=True,
    )

    assert summary["total_images"] == 1
    assert summary["images_with_detections"] == 1
    assert summary["total_boxes"] == 1
    assert summary["class_counts"]["road"] == 1

    lbl_text = (out_dir / "img_00010.txt").read_text(encoding="utf-8").strip()
    assert lbl_text == "7 0.350000 0.350000 0.500000 0.500000"
    assert (out_dir / "classes.txt").exists()
    assert (out_dir / "_previews" / "img_00010.jpg").exists()
    assert json.loads((out_dir / "autolabel_summary.json").read_text(encoding="utf-8"))["total_boxes"] == 1


def test_merge_labeled_datasets_combines_three_floors_without_collisions(tmp_path: Path) -> None:
    """Verify 3 floor datasets with identical filenames merge safely into stratified train/val splits."""
    for name in ("floor1", "floor2", "floor3"):
        fdir = tmp_path / name
        (fdir / "images").mkdir(parents=True)
        (fdir / "labels").mkdir(parents=True)
        for idx, is_neg in ((1, False), (2, False), (3, True)):
            stem = f"thermal_{idx:04d}"
            Image.new("RGB", (120, 80), color=(90, 90, 90)).save(fdir / "images" / f"{stem}.png")
            lbl = "" if is_neg else "0 0.500000 0.500000 0.080000 0.120000\n"
            (fdir / "labels" / f"{stem}.txt").write_text(lbl, encoding="utf-8")

    classes_src = PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"
    merged_root = tmp_path / "merged_multifloor"
    stats = merge_labeled_datasets(
        source_dirs=[
            tmp_path / "floor1",
            tmp_path / "floor2",
            tmp_path / "floor3",
            tmp_path / "missing_floor",
        ],
        dataset_root=merged_root,
        classes_file=classes_src,
        val_ratio=0.15,
        seed=42,
        skip_missing=True,
    )

    assert stats["total_labeled"] == 9
    assert stats["train_count"] == 6
    assert stats["val_count"] == 3
    assert stats["empty_label_count"] == 3
    assert stats["class_counts"]["soldier"] == 6
    assert set(stats["per_source"].keys()) == {"floor1", "floor2", "floor3"}

    train_imgs = list((merged_root / "images" / "train").glob("*.png"))
    val_imgs = list((merged_root / "images" / "val").glob("*.png"))
    assert len(train_imgs) == 6
    assert len(val_imgs) == 3
    for p in train_imgs:
        assert (merged_root / "labels" / "train" / f"{p.stem}.txt").exists()
    for p in val_imgs:
        assert (merged_root / "labels" / "val" / f"{p.stem}.txt").exists()

    ds_yaml = yaml.safe_load(Path(stats["dataset_yaml"]).read_text(encoding="utf-8"))
    assert ds_yaml["path"] == str(merged_root.resolve().as_posix())
    assert ds_yaml["nc"] == 14
    assert (tmp_path / "floor1" / "images" / "thermal_0001.png").exists()
