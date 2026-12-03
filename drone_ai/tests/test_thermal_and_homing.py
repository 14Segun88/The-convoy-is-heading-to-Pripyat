"""Unit tests for ThermalTargetDetector, ReconKamikazeCoordinator, and KamikazeHomingController."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np

from src.control.visual_homing import KamikazeHomingController
from src.detection.thermal_detector import ThermalTargetDetector, is_thermal_frame
from src.navigation.tactical_map import TacticalMap
from src.swarm.mission_coordinator import ReconKamikazeCoordinator
from src.utils.config import PROJECT_ROOT


def test_is_thermal_frame_and_detector_ignores_crosshair_and_hud() -> None:
    """Verify monochrome check, hot soldier detection, HUD/reticle masking, and indoor tagging."""
    color_img = np.zeros((180, 320, 3), dtype=np.uint8)
    color_img[:, :, 0] = 220
    color_img[:, :, 2] = 40
    assert not is_thermal_frame(color_img)

    thermal_img = np.full((360, 640, 3), 105, dtype=np.uint8)
    assert is_thermal_frame(thermal_img)

    # White center crosshair + off-center thin diagonal crosshair arms should be filtered out
    cx, cy = 320, 180
    cv2.line(thermal_img, (cx - 12, cy - 12), (cx + 12, cy + 12), (245, 245, 245), 2)
    cv2.line(thermal_img, (cx - 12, cy + 12), (cx + 12, cy - 12), (245, 245, 245), 2)
    cv2.line(thermal_img, (210, 210), (222, 222), (250, 250, 250), 1)
    cv2.line(thermal_img, (238, 210), (226, 222), (250, 250, 250), 1)

    # White HUD counter text bottom-left should be masked out
    thermal_img[300:315, 20:90] = 250

    # Two real glowing thermal soldier blobs (outdoor right, inside building left)
    thermal_img[120:132, 480:490] = 248
    thermal_img[110:122, 120:130] = 245

    detector = ThermalTargetDetector()
    dets = detector.detect(thermal_img, building_boxes=[(100.0, 90.0, 160.0, 160.0)])

    assert len(dets) == 2
    zones = {
        ("indoor" if d["center"][0] < 200 else "outdoor"): d["zone"] for d in dets
    }
    assert zones == {"indoor": "indoor", "outdoor": "outdoor"}


def test_coordinator_dedup_confirm_and_outdoor_priority(tmp_path: Path) -> None:
    """Verify 1-frame noise rejection, 3-frame confirmation, Outdoor -> Indoor ordering, and JSON export."""
    tmap = TacticalMap.default_coastal_village()
    coord = ReconKamikazeCoordinator(tactical_map=tmap, min_confirm_frames=3)

    # 1-frame transient false alarm
    coord.register_detections(
        [
            {
                "bbox": (100.0, 100.0, 120.0, 120.0),
                "center": (110.0, 110.0),
                "confidence": 0.65,
                "class_name": "soldier",
                "zone": "outdoor",
            }
        ],
        frame_size=(640, 360),
        drone_x=500.0,
        drone_y=500.0,
        heading_deg=0.0,
    )
    assert coord.summary()["confirmed_total"] == 0

    # 3 frames of one indoor target (center) + one outdoor target (right)
    for _ in range(3):
        coord.register_detections(
            [
                {
                    "bbox": (300.0, 160.0, 320.0, 180.0),
                    "center": (310.0, 170.0),
                    "confidence": 0.85,
                    "class_name": "soldier",
                    "zone": "indoor",
                },
                {
                    "bbox": (500.0, 160.0, 520.0, 180.0),
                    "center": (510.0, 170.0),
                    "confidence": 0.90,
                    "class_name": "soldier",
                    "zone": "outdoor",
                },
            ],
            frame_size=(640, 360),
            drone_x=500.0,
            drone_y=500.0,
            heading_deg=0.0,
        )

    queue = coord.build_strike_queue()
    assert len(queue) == 2
    assert [t.zone for t in queue] == ["outdoor", "indoor"]

    first = coord.select_next_target()
    assert first is not None and first.zone == "outdoor"
    coord.mark_target_result(first.target_id, eliminated=True)
    assert coord.summary()["completion_pct"] == 50.0

    plan_path = coord.save_mission_plan(tmp_path / "recon_targets.json")
    assert plan_path.exists()
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    assert len(data["strike_queue"]) == 1
    assert data["strike_queue"][0]["zone"] == "indoor"


def test_kamikaze_homing_steering_and_indoor_slowdown() -> None:
    """Verify yaw steering polarity, slower indoor precision profile, coasting, and searching."""
    ctrl = KamikazeHomingController(max_lost_frames=3)
    frame_size = (640, 360)

    out_right = ctrl.compute_action(
        [{"bbox": (500.0, 160.0, 530.0, 190.0), "center": (515.0, 175.0), "confidence": 0.9, "zone": "outdoor"}],
        frame_size=frame_size,
    )
    assert out_right.state == "locked"
    assert out_right.yaw > 0.0

    ctrl.reset()
    out_left = ctrl.compute_action(
        [{"bbox": (100.0, 160.0, 130.0, 190.0), "center": (115.0, 175.0), "confidence": 0.9, "zone": "outdoor"}],
        frame_size=frame_size,
    )
    assert out_left.yaw < 0.0

    # Compare centered outdoor vs centered indoor forward speed
    ctrl.reset()
    centered_outdoor = ctrl.compute_action(
        [{"bbox": (305.0, 165.0, 335.0, 195.0), "center": (320.0, 180.0), "confidence": 0.95, "zone": "outdoor"}],
        frame_size=frame_size,
    )
    ctrl.reset()
    centered_indoor = ctrl.compute_action(
        [{"bbox": (305.0, 165.0, 335.0, 195.0), "center": (320.0, 180.0), "confidence": 0.95, "zone": "indoor"}],
        frame_size=frame_size,
    )
    assert centered_indoor.forward < centered_outdoor.forward

    # Brief loss enters coasting, extended loss enters searching
    coasting = ctrl.compute_action([], frame_size=frame_size)
    assert coasting.state == "coasting"
    for _ in range(3):
        lost = ctrl.compute_action([], frame_size=frame_size)
    assert lost.state == "searching"


def test_run_recon_kamikaze_cli_help() -> None:
    """Verify run_recon_kamikaze.py --help exits cleanly."""
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "run_recon_kamikaze.py"), "--help"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--mode" in proc.stdout
    assert "--policy" in proc.stdout
    assert "--live-control" in proc.stdout
    assert "--no-sound" in proc.stdout
    assert "--no-progress" in proc.stdout
    assert "--roi" in proc.stdout
    assert "--practice-rounds" in proc.stdout
    assert "--sector-sweep" in proc.stdout
    assert "--long-range" in proc.stdout
    assert "--yolo-only" in proc.stdout
    assert "--yolo-conf" in proc.stdout
    assert "--circle-px" in proc.stdout
    assert "--floor-tag" in proc.stdout
    assert "--start-deg" in proc.stdout


def test_policy_frame_stacker_chw_and_hwc() -> None:
    """Verify PolicyFrameStacker builds (12, 84, 84) oldest->newest CHW stacks cleanly."""
    from run_recon_kamikaze import PolicyFrameStacker

    stacker = PolicyFrameStacker((12, 84, 84))
    f1 = np.full((180, 320, 3), 10, dtype=np.uint8)
    f2 = np.full((180, 320, 3), 50, dtype=np.uint8)
    out1 = stacker.push_and_build(f1)
    assert out1.shape == (12, 84, 84)
    assert out1.dtype == np.uint8
    # First 9 channels are zero padding, last 3 channels match f1
    assert int(out1[:9].max()) == 0
    assert int(out1[9:].mean()) == 10

    out2 = stacker.push_and_build(f2)
    assert int(out2[6:9].mean()) == 10
    assert int(out2[9:12].mean()) == 50


def test_screen_capture_integration_and_no_stale_grab_rgb() -> None:
    """Verify ScreenCapture.capture() integrates cleanly with ThermalTargetDetector and CLI scripts."""
    from run_recon_kamikaze import PolicyFrameStacker
    from src.screen_capture import ScreenCapture

    fake_frame = np.full((360, 640, 3), 90, dtype=np.uint8)
    fake_frame[80:94, 420:434] = 248

    with ScreenCapture(
        target_size=(320, 180),
        auto_detect_window=False,
        frame_source=lambda: fake_frame,
    ) as cap:
        captured = cap.capture()

    assert captured.shape == (180, 320, 3)
    assert captured.dtype == np.uint8

    detector = ThermalTargetDetector()
    dets = detector.detect(captured)
    assert len(dets) == 1

    stack = PolicyFrameStacker((12, 84, 84)).push_and_build(captured)
    assert stack.shape == (12, 84, 84)

    for script_name in ("run_recon_kamikaze.py", "run_princess_exam.py"):
        assert "grab_rgb" not in (PROJECT_ROOT / script_name).read_text(encoding="utf-8")


def test_exclude_window_from_capture_missing_window() -> None:
    """Verify _exclude_window_from_capture handles nonexistent windows safely."""
    from run_recon_kamikaze import _exclude_window_from_capture

    assert _exclude_window_from_capture("__nonexistent_window_test__") is False


def test_thermal_detector_roi_and_centered_target_near_crosshair() -> None:
    """Verify thin diagonal reticle mask keeps centered targets visible and ROI excludes outside bots."""
    thermal_img = np.full((360, 640, 3), 105, dtype=np.uint8)
    cx, cy = 320, 180
    cv2.line(thermal_img, (cx - 12, cy - 12), (cx + 12, cy + 12), (245, 245, 245), 2)
    cv2.line(thermal_img, (cx - 12, cy + 12), (cx + 12, cy - 12), (245, 245, 245), 2)

    # Soldier directly below crosshair diamond + soldier outside normalized ROI
    thermal_img[192:204, 315:327] = 246
    thermal_img[50:62, 580:592] = 248

    detector = ThermalTargetDetector()
    full_dets = detector.detect(thermal_img)
    assert len(full_dets) == 2

    roi_dets = detector.detect(thermal_img, roi_norm=(0.15, 0.12, 0.78, 0.82))
    assert len(roi_dets) == 1
    assert 300.0 <= roi_dets[0]["center"][0] <= 340.0
    assert 185.0 <= roi_dets[0]["center"][1] <= 215.0


def test_clock_sectors_12_clear_6_occupied_and_negative_collector(tmp_path: Path) -> None:
    """Verify clock-face sector occupancy (12h clear vs 6h occupied), HUD compass, and negative crop collector."""
    from src.detection.clock_sectors import analyze_clock_sectors
    from src.detection.thermal_dataset_collector import ThermalSampleCollector
    from src.detection.thermal_detector import render_thermal_recon_hud

    frame_size = (1280, 720)
    bottom_dets = [
        {"bbox": (510.0, 520.0, 530.0, 540.0), "center": (520.0, 530.0), "confidence": 0.92, "zone": "outdoor"},
        {"bbox": (630.0, 560.0, 650.0, 580.0), "center": (640.0, 570.0), "confidence": 0.94, "zone": "outdoor"},
        {"bbox": (750.0, 530.0, 770.0, 550.0), "center": (760.0, 540.0), "confidence": 0.91, "zone": "outdoor"},
    ]
    report = analyze_clock_sectors(bottom_dets, frame_size=frame_size)
    assert report.has_targets is True
    assert report.sector_counts == {"12": 0, "3": 0, "6": 3, "9": 0}
    assert report.occupied_sectors == ("6",)
    assert report.clear_sectors == ("12", "3", "9")
    assert report.dominant_sector == "6"
    assert "6ч(3)" in report.format_short_ru()
    assert "12ч" in report.format_short_ru()

    empty_report = analyze_clock_sectors([], frame_size=frame_size)
    assert empty_report.has_targets is False
    assert empty_report.dominant_sector is None
    assert "ЧИСТО" in empty_report.format_short_ru()

    collector = ThermalSampleCollector(tmp_path / "clock_ds")
    lit_frame = np.full((720, 1280, 3), 100, dtype=np.uint8)
    pos_path = collector.save_sample(lit_frame, bottom_dets, stage="wide", sector_report=report)
    neg_path = collector.save_negative_sector_sample(lit_frame, bottom_dets, report)

    assert pos_path is not None and pos_path.exists()
    assert neg_path is not None and neg_path.exists() and "_neg_12h" in neg_path.name
    assert collector.pos_count == 1
    assert collector.neg_count == 1
    assert (collector.labels_dir / f"{neg_path.stem}.txt").read_text(encoding="utf-8") == ""

    neg_roi_path = collector.save_negative_sector_sample(
        lit_frame,
        bottom_dets,
        report,
        roi_norm=(0.08, 0.06, 0.92, 0.95),
    )
    assert neg_roi_path is not None and neg_roi_path.exists()
    from PIL import Image as PILImage

    with PILImage.open(neg_roi_path) as nim:
        nw, nh = nim.size
    assert nw <= int(round(1280 * 0.84)) + 2
    assert nh <= int(round(720 * 0.89)) + 2

    log_records = [json.loads(line) for line in collector.sector_log_path.read_text(encoding="utf-8").splitlines()]
    assert [r["has_target"] for r in log_records[:2]] == [True, False]
    assert log_records[1]["sector"] == "12"

    # Reject predominantly black empty sky as negative crop
    sky_frame = np.full((720, 1280, 3), 10, dtype=np.uint8)
    assert collector.save_negative_sector_sample(sky_frame, [], empty_report) is None

    hud_rgb = render_thermal_recon_hud(lit_frame, bottom_dets, fps=12.0, sector_report=report)
    assert hud_rgb.shape == lit_frame.shape
    assert hud_rgb.dtype == np.uint8


def test_merge_yolo_soldier_and_thermal_detections_hybrid_and_yolo_only() -> None:
    """Verify hybrid YOLO+thermal fusion, ROI filtering for YOLO boxes, and yolo_only mode."""
    from run_recon_kamikaze import _merge_yolo_and_thermal_detections

    frame = np.full((360, 640, 3), 100, dtype=np.uint8)
    frame[170:190, 310:330] = 240
    thermal = ThermalTargetDetector()

    yolo_dets = [
        {"bbox": (312.0, 172.0, 328.0, 188.0), "center": (320.0, 180.0), "confidence": 0.85, "class": 0, "class_name": "soldier"},
        {"bbox": (192.0, 112.0, 208.0, 128.0), "center": (200.0, 120.0), "confidence": 0.72, "class": 0, "class_name": "soldier"},
        {"bbox": (10.0, 10.0, 30.0, 30.0), "center": (20.0, 20.0), "confidence": 0.90, "class": 0, "class_name": "soldier"},
    ]
    thermal_dets = [
        {"bbox": (311.0, 171.0, 329.0, 189.0), "center": (320.0, 180.0), "confidence": 0.82, "thermal_peak": 242.0, "local_contrast": 110.0, "zone": "outdoor", "zone_source": "default_outdoor"},
        {"bbox": (450.0, 200.0, 466.0, 216.0), "center": (458.0, 208.0), "confidence": 0.78, "thermal_peak": 220.0, "local_contrast": 80.0, "zone": "outdoor", "zone_source": "default_outdoor"},
    ]

    roi = (0.15, 0.15, 0.90, 0.90)
    hybrid = _merge_yolo_and_thermal_detections(
        frame_rgb=frame,
        thermal=thermal,
        yolo_dets=yolo_dets,
        thermal_dets=thermal_dets,
        roi_norm=roi,
        yolo_only=False,
    )
    # 1 fused (320,180), 1 yolo-only (200,120), 1 thermal-only (458,208); (20,20) filtered out by ROI
    assert len(hybrid) == 3
    sources = {tuple(round(v) for v in d["center"]): d["detector_source"] for d in hybrid}
    assert sources == {
        (320, 180): "yolo+thermal",
        (200, 120): "yolo",
        (458, 208): "thermal",
    }
    fused_det = next(d for d in hybrid if d["detector_source"] == "yolo+thermal")
    assert fused_det["confidence"] == 0.9

    pure_ai = _merge_yolo_and_thermal_detections(
        frame_rgb=frame,
        thermal=thermal,
        yolo_dets=yolo_dets,
        thermal_dets=thermal_dets,
        roi_norm=roi,
        yolo_only=True,
    )
    assert len(pure_ai) == 2
    assert all(d["detector_source"] == "yolo" for d in pure_ai)


def test_long_range_far_speck_tier_and_sky_horizon_guard() -> None:
    """Verify dual-tier long-range detector catches far/window clusters while ignoring 1-px grain and horizon."""
    frame = np.full((240, 320, 3), 105, dtype=np.uint8)
    # Dark top sky band (rows 0..40) + bright sharp pixel right along the horizon edge (y=42)
    frame[:41, :] = 10
    frame[42:44, 180:182] = 210

    # Isolated 1-px film-grain noise speck should be rejected (far_min_area_px=2)
    frame[180, 120] = 200

    # Distant pinpoint outdoor target (2x2 px, dim peak=174 over gray=105 background)
    frame[130:132, 220:222] = 174

    # Dark window with 2-px thermal silhouette (peak=178 over dark interior=45)
    frame[140:160, 80:100] = 45
    frame[150:152, 90:91] = 178

    det = ThermalTargetDetector(
        min_brightness=174,
        min_peak_brightness=188,
        min_local_contrast=36.0,
        min_area_px=3,
        far_min_brightness=164,
        far_min_peak_brightness=174,
        far_min_local_contrast=52.0,
        far_min_area_px=2,
    )
    dets = det.detect(frame)
    centers = [(round(d["center"][0]), round(d["center"][1])) for d in dets]
    assert len(dets) == 2
    assert any(abs(cx - 221) <= 3 and abs(cy - 131) <= 3 for cx, cy in centers)
    assert any(abs(cx - 90) <= 3 and abs(cy - 151) <= 3 for cx, cy in centers)
    assert all(cy > 50 for _cx, cy in centers)


def test_thermal_temporal_filter_rejects_one_frame_snowflakes_and_tracks_panning_targets() -> None:
    """Verify ThermalTemporalFilter rejects 1-frame grain flashes while keeping panning soldiers and YOLO."""
    from src.detection.thermal_detector import ThermalTemporalFilter

    filt = ThermalTemporalFilter(max_match_dist_px=28.0)

    f1 = [
        {"bbox": (412.0, 231.0, 420.0, 241.0), "center": (416.0, 236.0), "confidence": 0.85, "detector_source": "thermal"},
        {"bbox": (259.0, 509.0, 267.0, 517.0), "center": (263.0, 513.0), "confidence": 0.65, "detector_source": "thermal"},
    ]
    assert filt.filter(f1) == []

    # Frame 2: real soldier shifted slightly from panning (12px <= 28px), new random snowflake elsewhere
    f2 = [
        {"bbox": (400.0, 231.0, 408.0, 241.0), "center": (404.0, 236.0), "confidence": 0.88, "detector_source": "thermal"},
        {"bbox": (354.0, 386.0, 362.0, 394.0), "center": (358.0, 390.0), "confidence": 0.62, "detector_source": "thermal"},
    ]
    out2 = filt.filter(f2)
    assert len(out2) == 1
    assert out2[0]["center"] == (404.0, 236.0)

    # YOLO detections pass immediately without needing 2 frames
    f3_yolo = [
        {"bbox": (100.0, 100.0, 110.0, 110.0), "center": (105.0, 105.0), "confidence": 0.72, "detector_source": "yolo"},
    ]
    out3 = filt.filter(f3_yolo)
    assert len(out3) == 1 and out3[0]["detector_source"] == "yolo"

    # reset() clears history so thermal target must confirm across 2 frames again
    filt.reset()
    assert filt.filter([f2[0]]) == []
    assert len(filt.filter([f2[0]])) == 1


def test_merge_yolo_filters_hud_corners() -> None:
    """Verify HUD corner overlays are excluded from YOLO soldier detections when mask_hud_corners is active."""
    from run_recon_kamikaze import _merge_yolo_and_thermal_detections

    frame = np.full((540, 960, 3), 90, dtype=np.uint8)
    yolo_dets = [
        {"bbox": (860.0, 15.0, 920.0, 50.0), "center": (890.0, 32.5), "confidence": 0.91, "class": 0, "class_name": "soldier"},
        {"bbox": (20.0, 440.0, 80.0, 510.0), "center": (50.0, 475.0), "confidence": 0.88, "class": 0, "class_name": "soldier"},
        {"bbox": (450.0, 505.0, 510.0, 535.0), "center": (480.0, 520.0), "confidence": 0.86, "class": 0, "class_name": "soldier"},
        {"bbox": (400.0, 260.0, 420.0, 300.0), "center": (410.0, 280.0), "confidence": 0.82, "class": 0, "class_name": "soldier"},
    ]

    masked_dets = _merge_yolo_and_thermal_detections(
        frame_rgb=frame,
        thermal=ThermalTargetDetector(mask_hud_corners=True),
        yolo_dets=yolo_dets,
        thermal_dets=[],
        yolo_only=True,
    )
    assert len(masked_dets) == 1
    assert masked_dets[0]["center"] == (410.0, 280.0)

    unmasked_dets = _merge_yolo_and_thermal_detections(
        frame_rgb=frame,
        thermal=ThermalTargetDetector(mask_hud_corners=False),
        yolo_dets=yolo_dets,
        thermal_dets=[],
        yolo_only=True,
    )
    assert len(unmasked_dets) == 4
