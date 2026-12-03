"""Unit tests for live reconnaissance HUD rendering, manifest coverage, and Precision/Recall."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Dict, List

import numpy as np
from PIL import Image

from src.detection.live_evaluator import (
    PrincessExamEvaluator,
    classify_category,
    compute_iou_xyxy,
    render_detection_hud,
)
from src.detection.yolo_trainer import TargetDetector
from src.utils.config import PROJECT_ROOT


def test_classify_category_and_iou() -> None:
    """Verify military/civilian/road/other mapping and exact IoU math."""
    for name in ("soldier", "btr", "vehicle", "quad_moto", "reb", "air_defense", "boat"):
        assert classify_category(name) == "military"
    for name in ("building", "pole", "pier", "landmark_tank", "landmark_crane", "landmark_lighthouse"):
        assert classify_category(name) == "civilian"
    assert classify_category("road") == "road"
    assert classify_category("unknown_prop") == "other"

    assert abs(compute_iou_xyxy((0.0, 0.0, 10.0, 10.0), (0.0, 0.0, 10.0, 10.0)) - 1.0) < 1e-6
    assert compute_iou_xyxy((0.0, 0.0, 10.0, 10.0), (20.0, 20.0, 30.0, 30.0)) == 0.0
    # Two 10x10 boxes overlapping on 5x10 = 50; union = 100 + 100 - 50 = 150 -> 1/3
    assert abs(compute_iou_xyxy((0.0, 0.0, 10.0, 10.0), (5.0, 0.0, 15.0, 10.0)) - (1.0 / 3.0)) < 1e-6


def test_render_detection_hud_cyrillic_and_colors() -> None:
    """Verify render_detection_hud draws Cyrillic banner and color-coded boxes safely."""
    blank = np.zeros((360, 640, 3), dtype=np.uint8)
    detections = [
        {"bbox": (40.0, 50.0, 140.0, 160.0), "confidence": 0.91, "class": 2, "class_name": "btr"},
        {"bbox": (200.0, 10.0, 360.0, 140.0), "confidence": 0.82, "class": 11, "class_name": "building"},
        {"bbox": (400.0, 180.0, 600.0, 340.0), "confidence": 0.77, "class": 7, "class_name": "road"},
    ]
    out = render_detection_hud(blank, detections, fps=24.5, summary_hint="Тест")
    assert out.shape == (360, 640, 3)
    assert out.dtype == np.uint8
    # Banner pixels and bounding boxes were painted onto the black canvas
    assert int(out[:30].sum()) > 0
    assert int(out[45:170, 35:145].sum()) > 0


def test_evaluator_live_stats_manifest_and_artifacts(tmp_path: Path) -> None:
    """Verify multi-frame stats, manifest coverage %, and saved report + snapshot artifacts."""
    manifest_path = tmp_path / "poligon_manifest.json"
    manifest_path.write_text(
        json.dumps({"counts": {"by_yolo_class": {"btr": 4, "building": 4, "soldier": 10}}}),
        encoding="utf-8",
    )

    frame_preds = [
        [
            {"bbox": (10.0, 40.0, 80.0, 100.0), "confidence": 0.90, "class": 2, "class_name": "btr"},
            {"bbox": (120.0, 50.0, 220.0, 160.0), "confidence": 0.80, "class": 11, "class_name": "building"},
        ],
        [
            {"bbox": (15.0, 45.0, 85.0, 105.0), "confidence": 0.70, "class": 2, "class_name": "btr"},
        ],
        [],
    ]
    idx_state = {"i": 0}

    def _fake_predict(*args, **kwargs):
        dets = frame_preds[idx_state["i"]]
        idx_state["i"] += 1
        boxes = [
            SimpleNamespace(
                xyxy=[np.array(d["bbox"], dtype=np.float32)],
                conf=[np.array([d["confidence"]], dtype=np.float32)],
                cls=[np.array([d["class"]], dtype=np.float32)],
            )
            for d in dets
        ]
        return [SimpleNamespace(boxes=boxes)]

    fake_model = SimpleNamespace(
        names={2: "btr", 11: "building", 0: "soldier"},
        predict=_fake_predict,
    )
    evaluator = PrincessExamEvaluator(
        detector=TargetDetector(model_instance=fake_model),
        manifest_path=manifest_path,
    )

    blank = np.full((240, 320, 3), 64, dtype=np.uint8)
    for _ in range(3):
        evaluator.process_frame(blank, fps=30.0)

    report = evaluator.build_report()
    assert report["frames_total"] == 3
    assert report["frames_with_detections"] == 2
    assert report["by_category"]["military"]["total_boxes"] == 2
    assert report["by_category"]["military"]["frames_seen"] == 2
    assert abs(report["by_category"]["military"]["mean_conf_pct"] - 80.0) < 1e-4
    assert report["by_category"]["civilian"]["total_boxes"] == 1
    assert report["manifest_coverage"]["detected_classes"] == ["btr", "building"]
    assert report["manifest_coverage"]["missing_classes"] == ["soldier"]
    assert abs(report["manifest_coverage"]["class_recall_pct"] - (200.0 / 3.0)) < 0.05

    saved = evaluator.save_artifacts(tmp_path / "logs", report, prefix="unit")
    assert saved["report"].exists()
    assert saved["snapshot"].exists()
    loaded = json.loads(saved["report"].read_text(encoding="utf-8"))
    assert loaded["frames_total"] == 3


def test_evaluator_offline_ground_truth_precision_recall(tmp_path: Path) -> None:
    """Verify exact TP/FP/FN, Precision, Recall, and military-vs-civilian accuracy."""
    img_dir = tmp_path / "imgs"
    lbl_dir = tmp_path / "lbls"
    img_dir.mkdir()
    lbl_dir.mkdir()

    # Two 100x100 images
    img1 = img_dir / "img_00001.jpg"
    img2 = img_dir / "img_00002.jpg"
    Image.new("RGB", (100, 100), color=(20, 30, 40)).save(img1)
    Image.new("RGB", (100, 100), color=(140, 150, 160)).save(img2)

    # GT: img1 has 1 btr (class 2) and 1 soldier (class 0); img2 has 1 building (class 11)
    (lbl_dir / "img_00001.txt").write_text(
        "2 0.30 0.30 0.40 0.40\n0 0.80 0.80 0.10 0.10\n",
        encoding="utf-8",
    )
    (lbl_dir / "img_00002.txt").write_text("11 0.50 0.50 0.40 0.40\n", encoding="utf-8")

    # Mock predictions:
    # img1 -> exact TP btr + false positive vehicle (class 1) near (10..20, 70..80), soldier missed (FN)
    # img2 -> exact TP building
    call_idx = {"n": 0}
    per_call: List[List[Dict[str, object]]] = [
        [
            {"bbox": (10.0, 10.0, 50.0, 50.0), "conf": 0.92, "cls": 2},
            {"bbox": (5.0, 75.0, 25.0, 95.0), "conf": 0.65, "cls": 1},
        ],
        [
            {"bbox": (30.0, 30.0, 70.0, 70.0), "conf": 0.88, "cls": 11},
        ],
    ]

    def _fake_predict(*args, **kwargs):
        items = per_call[call_idx["n"]]
        call_idx["n"] += 1
        boxes = [
            SimpleNamespace(
                xyxy=[np.array(it["bbox"], dtype=np.float32)],
                conf=[np.array([it["conf"]], dtype=np.float32)],
                cls=[np.array([it["cls"]], dtype=np.float32)],
            )
            for it in items
        ]
        return [SimpleNamespace(boxes=boxes)]

    classes = [
        "soldier", "vehicle", "btr", "boat", "quad_moto", "reb", "air_defense",
        "road", "landmark_crane", "landmark_tank", "landmark_lighthouse", "building", "pole", "pier",
    ]
    fake_model = SimpleNamespace(
        names={i: n for i, n in enumerate(classes)},
        predict=_fake_predict,
    )
    evaluator = PrincessExamEvaluator(detector=TargetDetector(model_instance=fake_model))
    out = evaluator.evaluate_labeled_folder(images_dir=img_dir, labels_dir=lbl_dir)
    gt = out["ground_truth_metrics"]
    assert gt is not None
    assert gt["labeled_images"] == 2

    mil = gt["by_category"]["military"]
    civ = gt["by_category"]["civilian"]
    # Military: btr TP=1, soldier FN=1, vehicle FP=1 -> TP=1, FP=1, FN=1 -> Precision=50%, Recall=50%
    assert (mil["tp"], mil["fp"], mil["fn"]) == (1, 1, 1)
    assert mil["precision_pct"] == 50.0
    assert mil["recall_pct"] == 50.0
    # Civilian: building TP=1 -> Precision=100%, Recall=100%
    assert (civ["tp"], civ["fp"], civ["fn"]) == (1, 0, 0)
    assert civ["precision_pct"] == 100.0
    assert civ["recall_pct"] == 100.0
    # Both matched boxes (btr and building) got exact macro-category
    assert gt["military_vs_civilian_accuracy_pct"] == 100.0


def test_run_princess_exam_cli_help() -> None:
    """Verify run_princess_exam.py --help exits cleanly."""
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "run_princess_exam.py"), "--help"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--weights" in proc.stdout
