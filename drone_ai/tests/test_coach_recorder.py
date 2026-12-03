"""Unit tests for CoachSessionManager, crosshair cover extractor, and coach_recorder CLI."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image

from src.detection.coach_capture import (
    CoachSessionManager,
    extract_crosshair_target_box,
    merge_manual_and_auto_detections,
)
from src.utils.config import PROJECT_ROOT


def test_extract_crosshair_target_box_detects_dim_cover_and_falls_back() -> None:
    """Verify hollow reticle preserves centered dim window targets and falls back cleanly."""
    frame = np.full((360, 640, 3), 105, dtype=np.uint8)
    cx, cy = 320, 180

    # Hollow diagonal reticle dashes (gap near exact center)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cv2.line(frame, (cx + sx * 6, cy + sy * 6), (cx + sx * 14, cy + sy * 14), (248, 248, 248), 2)

    # Dark window housing a dim warm soldier silhouette directly under crosshair center
    frame[168:192, 306:334] = 45
    frame[177:183, 318:323] = 165

    det, src = extract_crosshair_target_box(frame, zone="indoor")
    assert src == "crosshair_thermal"
    assert det["zone"] == "indoor"
    assert det["detector_source"] == "coach_crosshair"
    assert abs(det["center"][0] - cx) <= 6.0
    assert abs(det["center"][1] - cy) <= 6.0

    # Occluded / non-hot center falls back cleanly to centered box
    flat = np.full((360, 640, 3), 90, dtype=np.uint8)
    fb_det, fb_src = extract_crosshair_target_box(flat, zone="indoor")
    assert fb_src == "crosshair_fallback"
    assert fb_det["detector_source"] == "coach_fallback"
    assert abs(fb_det["center"][0] - cx) <= 2.0
    assert abs(fb_det["center"][1] - cy) <= 2.0


def test_merge_manual_and_auto_detections_deduplicates_overlap() -> None:
    """Verify merge keeps primary box, suppresses adjacent fragments, and appends distant auto detections."""
    primary = {
        "bbox": (300.0, 160.0, 340.0, 220.0),
        "center": (320.0, 190.0),
        "confidence": 0.85,
        "zone": "indoor",
    }
    auto = [
        {"bbox": (308.0, 172.0, 332.0, 208.0), "center": (322.0, 188.0), "confidence": 0.70, "zone": "outdoor"},
        {"bbox": (312.0, 152.0, 328.0, 168.0), "center": (320.0, 160.0), "confidence": 0.78, "zone": "outdoor"},
        {"bbox": (490.0, 200.0, 510.0, 220.0), "center": (500.0, 210.0), "confidence": 0.90, "zone": "outdoor"},
    ]
    merged = merge_manual_and_auto_detections(primary, auto)
    assert len(merged) == 2
    assert merged[0]["center"] == (320.0, 190.0)
    assert merged[1]["center"] == (500.0, 210.0)


def test_coach_session_manager_cover_sortie_kill_pair_and_disk_guard(tmp_path: Path) -> None:
    """Verify F6 cover, Kamikaze RGB sortie logging, return-to-thermal close, F8 pair, and disk guard."""
    free_state = {"bytes": 8 * (1024**3)}
    mgr = CoachSessionManager(
        cover_dataset_dir=tmp_path / "floor4",
        kamikaze_dir=tmp_path / "kamikaze",
        session_dir=tmp_path / "session",
        kamikaze_fps=4.0,
        jpeg_quality=80,
        min_free_gb=2.5,
        free_bytes_fn=lambda _p: free_state["bytes"],
    )

    # 1. Thermal Recon frame with dim cover soldier under crosshair -> F6 marks cover
    recon_before = np.full((360, 640, 3), 100, dtype=np.uint8)
    recon_before[168:192, 306:334] = 45
    recon_before[177:183, 318:323] = 172

    assert mgr.step_frame(recon_before, held_keys=[], mouse_dx=0, mouse_dy=0, now=1.0) == "recon_thermal"
    marked = mgr.mark_recon_target(recon_before, zone="indoor", now=1.5)
    assert marked is not None
    assert marked["zone"] == "indoor"
    assert mgr.cover_count == 1
    assert (tmp_path / "session" / "previews" / f"{marked['target_tag']}.jpg").exists()

    # 2. User switches to color Kamikaze FPV camera -> sortie_001 opens & saves JPEG + actions.jsonl
    rgb_frame = np.zeros((360, 640, 3), dtype=np.uint8)
    rgb_frame[:, :, 0] = 60
    rgb_frame[:, :, 1] = 140
    rgb_frame[:, :, 2] = 210

    assert mgr.step_frame(rgb_frame, held_keys=["w"], mouse_dx=8, mouse_dy=-4, now=2.0) == "kamikaze_rgb"
    mgr.record_drone_switch(now=2.1)
    assert mgr.step_frame(rgb_frame, held_keys=["w", "d"], mouse_dx=5, mouse_dy=0, now=2.3) == "kamikaze_rgb"
    assert mgr.sortie_count == 1
    assert mgr.rgb_frames_saved == 2

    sortie_dir = tmp_path / "kamikaze" / "sortie_001"
    assert len(list(sortie_dir.glob("frame_*.jpg"))) == 2
    action_rows = [json.loads(line) for line in (sortie_dir / "actions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(action_rows) == 3
    assert action_rows[0]["target_tag"] == marked["target_tag"]
    assert action_rows[1]["event"] == "r_switch"

    # 3. Switching back to Recon thermal for 2 frames closes sortie_001 with meta.json
    assert mgr.step_frame(recon_before, held_keys=[], mouse_dx=0, mouse_dy=0, now=3.0) == "recon_thermal"
    assert mgr.step_frame(recon_before, held_keys=[], mouse_dx=0, mouse_dy=0, now=3.2) == "recon_thermal"
    meta = json.loads((sortie_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["sortie_id"] == "sortie_001"
    assert meta["frames_saved"] == 2

    # 4. After kill -> F8 saves to session/after_kill (NOT floor4 negatives) and links kill_log.jsonl
    recon_after = np.full((360, 640, 3), 98, dtype=np.uint8)
    kill_rec = mgr.mark_eliminated(recon_after, now=4.0)
    assert kill_rec is not None
    assert kill_rec["before"]["before_image"] == marked["before_image"]
    assert kill_rec["kamikaze_sortie_id"] == "sortie_001"
    assert kill_rec["after_image"] == "after_kill_0001.jpg"
    assert kill_rec["after_dir"] == "after_kill"
    assert mgr.eliminated_count == 1
    assert mgr.collector.pos_count == 1
    assert mgr.collector.neg_count == 0
    assert list((tmp_path / "floor4").rglob("*after_kill*")) == []
    after_img_path = tmp_path / "session" / "after_kill" / kill_rec["after_image"]
    assert after_img_path.exists()
    assert Image.open(after_img_path).size == (640, 360)
    assert (tmp_path / "session" / "kill_log.jsonl").exists()

    # Restarting CoachSessionManager on the same session_dir continues numbering without overwriting
    mgr2 = CoachSessionManager(
        cover_dataset_dir=tmp_path / "floor4",
        kamikaze_dir=tmp_path / "kamikaze",
        session_dir=tmp_path / "session",
        free_bytes_fn=lambda _p: free_state["bytes"],
    )
    kill_rec2 = mgr2.mark_eliminated(recon_after, now=4.5)
    assert kill_rec2 is not None
    assert kill_rec2["after_image"] == "after_kill_0002.jpg"
    assert after_img_path.exists()
    assert (tmp_path / "session" / "after_kill" / "after_kill_0002.jpg").exists()

    # 5. Low disk space pauses RGB recording while F6 cover still works
    free_state["bytes"] = int(1.5 * (1024**3))
    assert mgr.step_frame(rgb_frame, held_keys=["w"], mouse_dx=0, mouse_dy=0, now=5.0) == "kamikaze_rgb_disk_paused"
    assert mgr.disk_paused is True
    assert mgr.sortie_count == 1
    assert mgr.mark_recon_target(recon_before, zone="outdoor", now=5.5) is not None
    assert mgr.outdoor_count == 1
    assert Image.open(tmp_path / "floor4" / "images" / marked["before_image"]).size == (640, 360)


def test_coach_recorder_cli_help() -> None:
    """Verify coach_recorder.py --help exits cleanly with key CLI flags."""
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "coach_recorder.py"), "--help"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--cover-dataset" in proc.stdout
    assert "--kamikaze-dir" in proc.stdout
    assert "--min-free-gb" in proc.stdout
