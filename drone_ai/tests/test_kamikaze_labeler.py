"""Unit tests for the local desktop YOLO box labeler and Kamikaze RGB YOLO detection standardization."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import threading
import time

import numpy as np
from PIL import Image

from run_recon_kamikaze import (
    _crop_kamikaze_4x3_with_offset,
    _scale_acro_action_for_dt,
    _select_kamikaze_rgb_homing_targets,
    _standardize_kamikaze_rgb_yolo_detections,
    _toggle_engage_state,
)
from src.control.visual_homing import KamikazeHomingController
from src.game_controller import GameController, KeyboardMouseBackend
from src.utils.config import PROJECT_ROOT, ControllerConfig
from src.utils.flight_blackbox import KamikazeFlightBlackBox
from src.detection.fpv_augment import build_fpv_augmented_dataset, make_analog_fpv_copy
from src.detection.thermal_detector import render_thermal_recon_hud
from src.detection.yolo_labeler import (
    HEADER_H,
    delete_box_at_point,
    find_first_unlabeled_index,
    list_batch_images,
    load_classes,
    load_yolo_boxes,
    map_labeler_key,
    render_labeler_frame,
    save_yolo_boxes,
)


def test_yolo_labeler_io_resume_and_render(tmp_path: Path) -> None:
    """Verify class loading, image filtering, YOLO round-trip, undo hit-test, and header render."""
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("soldier\nwindow_opening\nboat\nbuilding\nvehicle\n", encoding="utf-8")
    classes = load_classes(classes_file)
    assert classes == ["soldier", "window_opening", "boat", "building", "vehicle"]

    img_a = tmp_path / "a_first.jpg"
    img_b = tmp_path / "b_second.jpg"
    cs_img = tmp_path / "contact_sheet.jpg"
    for p in (img_a, img_b, cs_img):
        Image.fromarray(np.full((270, 400, 3), 128, dtype=np.uint8)).save(p)

    imgs = list_batch_images(tmp_path)
    assert [p.name for p in imgs] == ["a_first.jpg", "b_second.jpg"]
    assert find_first_unlabeled_index(imgs) == 0

    boxes = [(1, 100.0, 50.0, 180.0, 130.0), (0, 120.0, 70.0, 140.0, 110.0)]
    lbl_a = img_a.with_suffix(".txt")
    assert save_yolo_boxes(lbl_a, boxes, img_w=400, img_h=270) is True
    loaded = load_yolo_boxes(lbl_a, img_w=400, img_h=270)
    assert len(loaded) == 2
    assert loaded[0][0] == 1 and loaded[1][0] == 0
    assert abs(loaded[0][1] - 100.0) <= 1.0 and abs(loaded[0][3] - 180.0) <= 1.0

    # Auto-resume skips already-labeled img_a -> index 1
    assert find_first_unlabeled_index(imgs) == 1

    # Smallest containing box at (130, 90) is box index 1 (inner soldier box)
    after_del = delete_box_at_point(loaded, 130.0, 90.0)
    assert len(after_del) == 1 and after_del[0][0] == 1

    # Clearing boxes with delete_if_empty removes stale .txt
    assert save_yolo_boxes(lbl_a, [], img_w=400, img_h=270, delete_if_empty=True) is False
    assert not lbl_a.exists()

    # Empty background save creates empty .txt
    lbl_b = img_b.with_suffix(".txt")
    assert save_yolo_boxes(lbl_b, [], img_w=400, img_h=270, write_empty=True) is True
    assert lbl_b.read_text(encoding="utf-8") == ""

    bgr = np.full((270, 400, 3), 90, dtype=np.uint8)
    rendered = render_labeler_frame(
        bgr,
        boxes=after_del,
        classes=classes,
        active_class_id=1,
        img_index=0,
        total_images=2,
        labeled_count=1,
        filename="a_first.jpg",
        draft_box=(20.0, 20.0, 60.0, 60.0),
    )
    assert rendered.shape == (270 + HEADER_H, 400, 3)


def test_kamikaze_rgb_yolo_crop_offset_and_class_priority() -> None:
    """Verify 4:3 crop offset restoration, HUD filtering, building skip, and priority order."""
    frame = np.zeros((540, 960, 3), dtype=np.uint8)
    frame[:, 80:880, 1] = 150
    cropped, x_off = _crop_kamikaze_4x3_with_offset(frame)
    assert cropped.shape == (540, 800, 3)
    assert x_off == 80

    raw_yolo = [
        {"bbox": (50.0, 20.0, 120.0, 50.0), "center": (85.0, 35.0), "confidence": 0.95, "class": 2, "class_name": "boat"},
        {"bbox": (300.0, 200.0, 460.0, 350.0), "center": (380.0, 275.0), "confidence": 0.92, "class": 3, "class_name": "building"},
        {"bbox": (350.0, 240.0, 390.0, 280.0), "center": (370.0, 260.0), "confidence": 0.65, "class": 1, "class_name": "window_opening"},
        {"bbox": (400.0, 260.0, 420.0, 295.0), "center": (410.0, 277.5), "confidence": 0.62, "class": 0, "class_name": "soldier"},
        {"bbox": (100.0, 300.0, 240.0, 380.0), "center": (170.0, 340.0), "confidence": 0.80, "class": 2, "class_name": "boat"},
    ]
    dets = _standardize_kamikaze_rgb_yolo_detections(
        raw_yolo,
        img_w=960,
        img_h=540,
        x_offset=x_off,
        mask_hud_corners=True,
    )
    # Top-left HUD false boat skipped, building skipped -> soldier, window_opening, boat remain
    assert [d["class_name"] for d in dets] == ["soldier", "window_opening", "boat"]
    assert dets[0]["zone"] == "outdoor"
    assert dets[1]["zone"] == "indoor"
    # +80 px crop offset restored to full 960px coordinates
    assert dets[0]["center"] == (490.0, 277.5)
    assert dets[1]["center"] == (450.0, 260.0)


def test_label_kamikaze_yolo_cli_help() -> None:
    """Verify label_kamikaze_yolo.py --help exits cleanly."""
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "label_kamikaze_yolo.py"), "--help"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--default-class" in proc.stdout
    assert "--start-index" in proc.stdout


def test_map_labeler_key_en_ru_arrows_and_kill_priority(tmp_path: Path) -> None:
    """Verify EN/RU cp1251/arrow key mapping and kill_indoor priority ordering."""
    assert map_labeler_key(-1, 5) is None
    assert map_labeler_key(ord("0"), 5) == ("empty", None)
    assert map_labeler_key(ord("e"), 5) == ("empty", None)
    assert map_labeler_key(243, 5) == ("empty", None)   # RU cp1251 'у' (physical E)
    assert map_labeler_key(229, 5) == ("empty", None)   # RU cp1251 'е' (phonetic)
    assert map_labeler_key(32, 5) == ("next", None)
    assert map_labeler_key(2555904, 5) == ("next", None)  # Right arrow
    assert map_labeler_key(226, 5) == ("next", None)    # RU cp1251 'в'
    assert map_labeler_key(2424832, 5) == ("prev", None)  # Left arrow
    assert map_labeler_key(244, 5) == ("prev", None)    # RU cp1251 'ф'
    assert map_labeler_key(255, 5) == ("undo", None)    # RU cp1251 'я'
    assert map_labeler_key(241, 5) == ("copy_prev", None)  # RU cp1251 'с'
    assert map_labeler_key(233, 5) == ("quit", None)    # RU cp1251 'й'
    assert map_labeler_key(ord("2"), 5) == ("class", 1)
    assert map_labeler_key(ord("9"), 5) is None

    for name in ("indoor_sortie_027.jpg", "kill_outdoor_sortie_063.jpg", "kill_indoor_sortie_080.jpg"):
        Image.fromarray(np.full((64, 64, 3), 100, dtype=np.uint8)).save(tmp_path / name)
    ordered = [p.name for p in list_batch_images(tmp_path)]
    assert ordered == [
        "kill_indoor_sortie_080.jpg",
        "kill_outdoor_sortie_063.jpg",
        "indoor_sortie_027.jpg",
    ]


def test_fpv_augment_and_capture_rgb_batch_cli_help(tmp_path: Path) -> None:
    """Verify analog-FPV augmentation, label copying, and capture_rgb_batch.py --help."""
    clean = np.full((120, 160, 3), 120, dtype=np.uint8)
    clean[30:90, 40:110, 0] = 220
    clean[30:90, 40:110, 1] = 60
    clean[30:90, 40:110, 2] = 40

    aug_a = make_analog_fpv_copy(clean, seed=7)
    aug_b = make_analog_fpv_copy(clean, seed=7)
    assert aug_a.shape == clean.shape and aug_a.dtype == np.uint8
    assert np.array_equal(aug_a, aug_b)
    assert not np.array_equal(aug_a, clean)

    src_dir = tmp_path / "batch2_src"
    src_dir.mkdir(parents=True)
    (src_dir / "classes.txt").write_text("soldier\nwindow_opening\nboat\nbuilding\nvehicle\n", encoding="utf-8")
    Image.fromarray(clean).save(src_dir / "rgb_0001_cover.jpg")
    (src_dir / "rgb_0001_cover.txt").write_text("0 0.500000 0.500000 0.250000 0.400000\n", encoding="utf-8")
    Image.fromarray(clean).save(src_dir / "rgb_0002_outdoor.jpg")  # unlabeled -> skipped

    out_dir = tmp_path / "batch2_aug"
    stats = build_fpv_augmented_dataset(src_dir, out_dir)
    assert stats["exported_images"] == 1
    assert stats["skipped_unlabeled"] == 1
    assert (out_dir / "fpv_rgb_0001_cover.jpg").exists()
    assert (out_dir / "fpv_rgb_0001_cover.txt").read_text(encoding="utf-8") == (
        "0 0.500000 0.500000 0.250000 0.400000\n"
    )
    assert (out_dir / "classes.txt").exists()

    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "capture_rgb_batch.py"), "--help"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--out" in proc.stdout
    assert "--no-sound" in proc.stdout


def test_acro_homing_polarity_target_filter_and_rgb_hud() -> None:
    """Verify level-wing Acro yaw PWM, bounded pitch, center-priority lock, and HUD render."""
    ctrl = KamikazeHomingController()

    # Searching -> level cruise throttle W without roll/pitch/yaw flip
    search_out = ctrl.compute_acro_action([], frame_size=(960, 540))
    assert search_out.state == "searching"
    assert search_out.forward == 0.0 and search_out.right == 0.0 and search_out.yaw == 0.0 and search_out.up > 0.5

    # Centered target -> zero roll/pitch/yaw, positive throttle
    ctrl.reset()
    centered = [{"bbox": (460.0, 250.0, 500.0, 290.0), "center": (480.0, 270.0), "confidence": 0.8, "zone": "indoor"}]
    c_out = ctrl.compute_acro_action(centered, frame_size=(960, 540))
    assert c_out.forward == 0.0 and c_out.right == 0.0 and c_out.yaw == 0.0
    assert c_out.up > 0.5 and c_out.profile == "acro_indoor"

    # Left/right targets use pure A/D yaw (right==0 always) and PWM pulses for small offsets
    ctrl.reset()
    right_tgt = [{"bbox": (620.0, 250.0, 660.0, 290.0), "center": (640.0, 270.0), "confidence": 0.8, "zone": "outdoor"}]
    r_out = ctrl.compute_acro_action(right_tgt, frame_size=(960, 540), dt=0.05)
    assert r_out.right == 0.0 and r_out.yaw > 0.15

    ctrl.reset()
    left_tgt = [{"bbox": (300.0, 250.0, 340.0, 290.0), "center": (320.0, 270.0), "confidence": 0.8, "zone": "outdoor"}]
    l_out = ctrl.compute_acro_action(left_tgt, frame_size=(960, 540), dt=0.05)
    assert l_out.right == 0.0 and l_out.yaw < -0.15

    # Proportional yaw: small offset ex = 0.10 produces smaller yaw magnitude than large offset ex = 0.35
    ctrl.reset()
    small_right = [{"bbox": (508.0, 250.0, 548.0, 290.0), "center": (528.0, 270.0), "confidence": 0.8, "zone": "outdoor"}]
    big_right = [{"bbox": (628.0, 250.0, 668.0, 290.0), "center": (648.0, 270.0), "confidence": 0.8, "zone": "outdoor"}]
    y_small = ctrl.compute_acro_action(small_right, frame_size=(960, 540), dt=0.05).yaw
    ctrl.reset()
    y_big = ctrl.compute_acro_action(big_right, frame_size=(960, 540), dt=0.05).yaw
    assert 0.18 <= y_small < y_big <= 1.0

    # End-to-end 20 FPS pitch dispatch with deadzone=0.0 actually emits positive mouse dy (nose DOWN)
    ctrl.reset()
    boat_below = [{"bbox": (455.0, 345.0, 505.0, 385.0), "center": (480.0, 365.0), "confidence": 0.6, "zone": "outdoor"}]
    dive_out = ctrl.compute_acro_action(boat_below, frame_size=(960, 540), dt=0.05)
    sf, sr, su, sy = _scale_acro_action_for_dt(
        dive_out.forward, dive_out.right, dive_out.up, dive_out.yaw, dt=0.05, ref_dt=0.25, min_throttle=0.60, max_pitch_roll=0.65
    )
    mouse_moves: list[tuple[int, int]] = []
    class _MockPdi:
        PAUSE = 0.0
        def keyDown(self, _k: str) -> None: pass
        def keyUp(self, _k: str) -> None: pass
    gc = GameController(
        config=ControllerConfig(
            backend="keyboard_mouse",
            deadzone=0.0,
            smoothing_alpha=1.0,
            mouse_sensitivity_px=40.0,
        ),
        enable_emergency_stop=False,
        backend_instance=KeyboardMouseBackend(
            use_mouse_for_pitch_roll=True,
            mouse_sensitivity_px=40.0,
            mouse_mover=lambda dx, dy: mouse_moves.append((dx, dy)),
            pdi_module=_MockPdi(),
        ),
    )
    gc.move(sf, sr, su, sy)
    assert mouse_moves and mouse_moves[-1][0] == 0 and mouse_moves[-1][1] > 0

    # Target BELOW center (ey > 0) -> forward < 0 initially, then capped by cumulative pitch budget
    ctrl.reset()
    below = [{"bbox": (460.0, 360.0, 500.0, 400.0), "center": (480.0, 380.0), "confidence": 0.8, "zone": "outdoor"}]
    b_out = ctrl.compute_acro_action(below, frame_size=(960, 540), dt=0.05)
    assert b_out.forward < 0.0 and b_out.right == 0.0 and b_out.up > 0.5
    final_fwd = b_out.forward
    for _ in range(30):
        final_fwd = ctrl.compute_acro_action(below, frame_size=(960, 540), dt=0.25).forward
    assert final_fwd == 0.0

    # Target ABOVE center (ey < 0) -> forward > 0 (dy < 0 mouse up = pitch UP), right == 0
    ctrl.reset()
    above = [{"bbox": (460.0, 100.0, 500.0, 140.0), "center": (480.0, 120.0), "confidence": 0.8, "zone": "outdoor"}]
    a_out = ctrl.compute_acro_action(above, frame_size=(960, 540), dt=0.05)
    assert a_out.forward > 0.0 and a_out.right == 0.0 and a_out.up > 0.5

    # Coasting when locked target briefly vanishes keeps wings level & zero roll/pitch/yaw
    coast_out = ctrl.compute_acro_action([], frame_size=(960, 540), dt=0.05)
    assert coast_out.state == "coasting"
    assert coast_out.forward == 0.0 and coast_out.right == 0.0 and coast_out.yaw == 0.0 and coast_out.up > 0.5

    # Center-priority target lock chooses crosshair target over high-confidence far-left boat & stays locked
    ctrl.reset()
    far_left_boat = {"bbox": (20.0, 240.0, 140.0, 300.0), "center": (80.0, 270.0), "confidence": 0.95, "class_name": "boat", "zone": "outdoor"}
    center_win = {"bbox": (455.0, 245.0, 505.0, 295.0), "center": (480.0, 270.0), "confidence": 0.35, "class_name": "window_opening", "zone": "indoor"}
    chosen = ctrl.select_target([far_left_boat, center_win], frame_size=(960, 540), center_priority=True)
    assert chosen is not None and chosen["class_name"] == "window_opening"
    lock_out = ctrl.compute_acro_action([far_left_boat, center_win], frame_size=(960, 540))
    assert lock_out.target is not None and lock_out.target["class_name"] == "window_opening"
    shifted_win = {"bbox": (515.0, 250.0, 565.0, 300.0), "center": (540.0, 275.0), "confidence": 0.30, "class_name": "window_opening", "zone": "indoor"}
    kept = ctrl.select_target([far_left_boat, shifted_win], frame_size=(960, 540), center_priority=True)
    assert kept is not None and kept["class_name"] == "window_opening"

    # Tiny distant boat does not hijack BC cruise when has_policy=True; close boat or window does
    far_boat = {"bbox": (100.0, 250.0, 140.0, 280.0), "center": (120.0, 265.0), "confidence": 0.7, "class_name": "boat", "zone": "outdoor", "detector_source": "kamikaze_rgb_yolo"}
    win_det = {"bbox": (450.0, 240.0, 490.0, 280.0), "center": (470.0, 260.0), "confidence": 0.6, "class_name": "window_opening", "zone": "indoor", "detector_source": "kamikaze_rgb_yolo"}
    assert _select_kamikaze_rgb_homing_targets([far_boat], 960, 540, has_policy=True) == []
    assert len(_select_kamikaze_rgb_homing_targets([far_boat, win_det], 960, 540, has_policy=True)) == 1

    # Class HUD renders without errors for soldier / window_opening / boat
    frame = np.full((540, 960, 3), 100, dtype=np.uint8)
    hud = render_thermal_recon_hud(frame, [far_boat, win_det], locked_idx=1, steering_hint="ACRO-DRY")
    assert hud.shape == (540, 960, 3)


def test_keyboard_reassert_and_engage_toggle_debounce() -> None:
    """Verify periodic keyDown re-assertion for W throttle recovery and thread-safe toggle debounce."""
    class _FakePdi:
        PAUSE = 0.0

        def __init__(self) -> None:
            self.downs: list[str] = []
            self.ups: list[str] = []

        def keyDown(self, k: str) -> None:
            self.downs.append(k)

        def keyUp(self, k: str) -> None:
            self.ups.append(k)

    fake_pdi = _FakePdi()
    backend = KeyboardMouseBackend(
        use_mouse_for_pitch_roll=True,
        key_reassert_interval_s=0.05,
        mouse_mover=lambda _dx, _dy: None,
        pdi_module=fake_pdi,
    )
    backend.set_axes(0.0, 0.0, 0.8, 0.0)
    assert fake_pdi.downs == ["w"]
    backend.set_axes(0.0, 0.0, 0.8, 0.0)
    assert fake_pdi.downs == ["w"]
    time.sleep(0.06)
    backend.set_axes(0.0, 0.0, 0.8, 0.0)
    assert fake_pdi.downs == ["w", "w"]
    backend.reset()
    assert fake_pdi.ups == ["w"]

    engage_state = {"engaged": False, "toggled": False, "last_toggle_ts": -1e9, "lock": threading.Lock()}
    assert _toggle_engage_state(engage_state, debounce_s=0.35) is True
    assert engage_state["engaged"] is True and engage_state["toggled"] is True
    # Rapid duplicate call within debounce window is ignored
    assert _toggle_engage_state(engage_state, debounce_s=0.35) is False
    assert engage_state["engaged"] is True


def test_hud_telemetry_bar_and_f6_blackbox_recorder(tmp_path: Path) -> None:
    """Verify HUD telemetry bar rendering, controller telemetry readout, and F6 blackbox output."""
    import json

    class _RecPdi:
        PAUSE = 0.0
        def keyDown(self, _k: str) -> None: pass
        def keyUp(self, _k: str) -> None: pass

    gc = GameController(
        config=ControllerConfig(
            backend="keyboard_mouse",
            deadzone=0.0,
            smoothing_alpha=1.0,
            mouse_sensitivity_px=40.0,
        ),
        enable_emergency_stop=False,
        backend_instance=KeyboardMouseBackend(
            use_mouse_for_pitch_roll=True,
            mouse_sensitivity_px=40.0,
            mouse_mover=lambda _dx, _dy: None,
            pdi_module=_RecPdi(),
        ),
    )
    gc.move(-0.10, 0.0, 0.80, 0.80)
    tel = gc.get_telemetry()
    assert tel["sent_dx"] == 0 and tel["sent_dy"] == 4
    assert set(tel["held_keys"]) == {"w", "d"}
    assert tel["focus_ok"] is True

    frame = np.full((540, 960, 3), 90, dtype=np.uint8)
    boat = {
        "bbox": (450.0, 340.0, 510.0, 390.0),
        "center": (480.0, 365.0),
        "confidence": 0.62,
        "class_name": "boat",
        "zone": "outdoor",
        "detector_source": "kamikaze_rgb_yolo",
    }
    hud_tel = {
        "engaged": True,
        "engage_key": "F6",
        "engage_elapsed_s": 1.2,
        "focus_ok": True,
        "held_keys": tel["held_keys"],
        "sent_dx": tel["sent_dx"],
        "sent_dy": tel["sent_dy"],
        "pitch_budget_ratio": -0.35,
        "error_xy": (0.02, 0.35),
        "error_vel": (-0.05, -0.22),
        "state": "locked",
        "target_cls": "boat",
        "lock_cone_radius_norm": 0.55,
    }
    hud = render_thermal_recon_hud(
        frame,
        [boat],
        locked_idx=0,
        steering_hint="ACRO-LIVE",
        fps=19.5,
        title="Камикадзе RGB",
        telemetry=hud_tel,
    )
    assert hud.shape == (540, 960, 3)
    # Bottom telemetry bar should be painted dark slate (mean much darker than raw 90)
    assert float(hud[-20:, :, :].mean()) < 65.0

    bb_dir = tmp_path / "last_f6_run"
    bb = KamikazeFlightBlackBox(bb_dir, snapshot_interval_s=0.30, max_strip_frames=6)
    bb.start_run(meta={"mouse_sens": 40.0})
    for idx, t_s in enumerate((0.0, 0.15, 0.35, 0.70, 1.05)):
        bb.record_frame(
            t_rel_s=t_s,
            hud_rgb=(None if idx == 1 else hud),
            record={
                "fps": 20.0,
                "focus_ok": True,
                "state": "locked",
                "tgt": "boat",
                "ex": 0.02,
                "ey": max(0.0, 0.35 - idx * 0.07),
                "dex": -0.05,
                "dey": -0.20,
                "held_keys": ["w", "d"] if idx < 2 else ["w"],
                "sent_dx": 0,
                "sent_dy": 4,
                "pitch_budget_ratio": -0.1 * (idx + 1),
            },
        )
    summary = bb.finish_run(reason="f6_off")
    assert summary is not None
    assert summary["frames"] == 5
    assert summary["sum_sent_dy"] == 20
    assert summary["w_held_pct"] == 100.0
    assert summary["strip_frames"] >= 3
    assert (bb_dir / "trace.jsonl").exists()
    assert (bb_dir / "summary.json").exists()
    assert (bb_dir / "f6_strip.jpg").exists()
    lines = (bb_dir / "trace.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 5
    first_row = json.loads(lines[0])
    assert first_row["sent_dy"] == 4 and first_row["tgt"] == "boat"


def test_smooth_mouse_substeps_and_timed_yaw_pulse() -> None:
    """Verify exact mouse substep summation and bounded auto-release of timed A/D yaw pulses."""
    class _PulsePdi:
        PAUSE = 0.0

        def __init__(self) -> None:
            self.downs: list[str] = []
            self.ups: list[str] = []

        def keyDown(self, k: str) -> None:
            self.downs.append(k)

        def keyUp(self, k: str) -> None:
            self.ups.append(k)

    pdi = _PulsePdi()
    chunks: list[tuple[int, int]] = []
    backend = KeyboardMouseBackend(
        use_mouse_for_pitch_roll=True,
        mouse_sensitivity_px=60.0,
        mouse_substeps=6,
        mouse_substep_interval_s=0.0,
        yaw_pulse_max_s=0.06,
        mouse_mover=lambda dx, dy: chunks.append((dx, dy)),
        pdi_module=pdi,
    )
    # Pitch down (-0.5 -> dy=+30px split into 6 substeps summing to exactly +30) + timed D pulse
    backend.set_axes(-0.5, 0.0, 0.8, 0.5)
    assert len(chunks) == 6
    assert sum(c[0] for c in chunks) == 0 and sum(c[1] for c in chunks) == 30
    assert backend.last_sent_dy == 30
    assert "w" in pdi.downs and "d" in pdi.downs
    assert backend.last_yaw_pulse_ms >= 30
    # After pulse expires, D auto-releases while W stays continuously held
    time.sleep(0.08)
    assert "d" in pdi.ups and "w" not in pdi.ups
    backend.reset()
    assert "w" in pdi.ups


def test_multitarget_gated_lock_and_same_ship_box_merge() -> None:
    """Verify gated lock resists 1-frame flicker jumps to side boats and merges fragmented close-up ship boxes."""
    ctrl = KamikazeHomingController(max_lost_frames=4)
    boat_center = {"bbox": (450.0, 250.0, 510.0, 290.0), "center": (480.0, 270.0), "confidence": 0.45, "class_name": "boat", "zone": "outdoor"}
    boat_side = {"bbox": (660.0, 240.0, 760.0, 300.0), "center": (710.0, 270.0), "confidence": 0.90, "class_name": "boat", "zone": "outdoor"}

    # Initial lock picks center boat
    out1 = ctrl.compute_acro_action([boat_center, boat_side], frame_size=(960, 540), dt=0.25)
    assert out1.state == "locked" and out1.target is not None and out1.target["center"] == (480.0, 270.0)

    # Center boat flickers out for 1 frame while side boat stays visible -> MUST coast instead of jumping 230px sideways!
    out2 = ctrl.compute_acro_action([boat_side], frame_size=(960, 540), dt=0.25)
    assert out2.state == "coasting" and out2.target is None and out2.yaw == 0.0

    # Center boat reappears slightly shifted -> immediately re-locks without losing track
    boat_center_shifted = {"bbox": (456.0, 255.0, 518.0, 298.0), "center": (487.0, 276.5), "confidence": 0.42, "class_name": "boat", "zone": "outdoor"}
    out3 = ctrl.compute_acro_action([boat_center_shifted, boat_side], frame_size=(960, 540), dt=0.25)
    assert out3.state == "locked" and out3.target is not None and out3.target["center"] == (487.0, 276.5)

    # Fragmented close-up ship (3 overlapping/adjacent boat detections) merges into 1 unified hull box
    split_ship = [
        {"bbox": (260.0, 340.0, 340.0, 410.0), "center": (300.0, 375.0), "confidence": 0.48, "class": 2, "class_name": "boat"},
        {"bbox": (335.0, 315.0, 405.0, 380.0), "center": (370.0, 347.5), "confidence": 0.32, "class": 2, "class_name": "boat"},
        {"bbox": (400.0, 290.0, 470.0, 355.0), "center": (435.0, 322.5), "confidence": 0.31, "class": 2, "class_name": "boat"},
    ]
    merged = _standardize_kamikaze_rgb_yolo_detections(split_ship, img_w=960, img_h=540, x_offset=80)
    assert len(merged) == 1
    assert merged[0]["confidence"] == 0.48
    assert merged[0]["bbox"] == (340.0, 290.0, 550.0, 410.0)


def test_scale_acro_action_for_dt_fps_independence_and_throttle_floor() -> None:
    """Verify dt/ref_dt mouse scaling, max_pitch_roll cap, and airborne W throttle floor."""
    # At 20 FPS (dt=0.05 vs ref_dt=0.25 -> 0.20x), extreme inputs are capped and rate-scaled
    fwd, rgt, up_v, yaw_v = _scale_acro_action_for_dt(
        fwd=0.90,
        rgt=-0.80,
        up_v=-0.10,
        yaw_v=0.25,
        dt=0.05,
        ref_dt=0.25,
        min_throttle=0.35,
        max_pitch_roll=0.45,
    )
    assert abs(fwd - 0.09) < 1e-6
    assert abs(rgt - (-0.09)) < 1e-6
    assert abs(up_v - 0.35) < 1e-6
    assert abs(yaw_v - 0.25) < 1e-6

    # At training cadence dt=0.25 (1.0x), values within cap pass linearly with throttle floor
    fwd2, rgt2, up2, _ = _scale_acro_action_for_dt(
        fwd=-0.20,
        rgt=0.30,
        up_v=0.78,
        yaw_v=0.0,
        dt=0.25,
        ref_dt=0.25,
        min_throttle=0.55,
        max_pitch_roll=0.40,
    )
    assert abs(fwd2 - (-0.20)) < 1e-6
    assert abs(rgt2 - 0.30) < 1e-6
    assert abs(up2 - 0.78) < 1e-6


def test_visual_roll_estimator_ncc_tracker_and_async_yolo() -> None:
    """Verify optical-flow roll sign, NCC inter-YOLO tracking, and latest-only AsyncYoloWorker."""
    import cv2
    from src.control.visual_tracker import AsyncYoloWorker, VisualRollEstimator, VisualTargetTracker

    # Build rich textured synthetic scene for optical-flow & template tracking
    rng = np.random.default_rng(123)
    base = rng.integers(30, 120, size=(540, 960, 3), dtype=np.uint8)
    for y in range(90, 400, 35):
        for x in range(130, 820, 45):
            cv2.rectangle(base, (x, y), (x + 14, y + 10), (200, 180, 140), -1)
    # Distinct bright boat target near (460..520, 240..280)
    cv2.rectangle(base, (460, 240), (520, 280), (245, 220, 80), -1)
    cv2.circle(base, (490, 260), 10, (40, 40, 180), -1)

    # Rotate image CW by +8 deg (positive angle in OpenCV image coords => drone rolled LEFT: roll_deg < 0)
    rot_m = cv2.getRotationMatrix2D((480.0, 270.0), -8.0, 1.0)  # OpenCV getRotationMatrix2D uses +CCW
    rotated_cw = cv2.warpAffine(base, rot_m, (960, 540), borderMode=cv2.BORDER_REFLECT)

    roll_est = VisualRollEstimator()
    r0 = roll_est.update(base, dt=0.1)
    assert r0.valid is False
    r1 = roll_est.update(rotated_cw, dt=0.1)
    assert r1.valid is True
    assert -12.0 <= r1.roll_deg <= -4.0

    # Translate entire scene right by +18 px and down by +10 px -> NCC tracker follows target cleanly
    shift_m = np.float32([[1.0, 0.0, 18.0], [0.0, 1.0, 10.0]])
    shifted = cv2.warpAffine(base, shift_m, (960, 540), borderMode=cv2.BORDER_REFLECT)

    tracker = VisualTargetTracker(min_score=0.55, max_unanchored_s=0.85)
    init_det = {
        "bbox": (460.0, 240.0, 520.0, 280.0),
        "center": (490.0, 260.0),
        "confidence": 0.72,
        "class": 2,
        "class_name": "boat",
        "zone": "outdoor",
    }
    assert tracker.anchor(base, init_det, dt=0.1) is True
    tracked = tracker.update(shifted, dt=0.1, bg_shift_xy=(18.0, 10.0))
    assert tracked is not None
    assert tracked["detector_source"] == "kamikaze_rgb_tracker"
    assert abs(tracked["center"][0] - 508.0) <= 3.0
    assert abs(tracked["center"][1] - 270.0) <= 3.0

    # Blank uniform frame drops match score below threshold -> returns None safely
    blank = np.full((540, 960, 3), 100, dtype=np.uint8)
    assert tracker.update(blank, dt=0.1) is None

    # AsyncYoloWorker processes latest frame asynchronously without blocking caller
    calls: list[int] = []

    def _fake_detect(fr: np.ndarray) -> list[dict]:
        calls.append(int(fr[0, 0, 0]))
        time.sleep(0.02)
        return [{"bbox": (460.0, 240.0, 520.0, 280.0), "center": (490.0, 260.0), "confidence": 0.8, "class_name": "boat", "zone": "outdoor"}]

    worker = AsyncYoloWorker(_fake_detect)
    try:
        worker.submit(np.full((60, 80, 3), 11, dtype=np.uint8))
        worker.submit(np.full((60, 80, 3), 22, dtype=np.uint8))
        res = None
        for _ in range(40):
            res = worker.poll_latest()
            if res is not None:
                break
            time.sleep(0.01)
        assert res is not None
        assert len(res.detections) == 1
        assert worker.poll_latest() is None
    finally:
        worker.close()


def test_acro_pn_drift_integrator_roll_leveler_and_time_based_coast() -> None:
    """Verify PN lead, lateral drift integrator, closed-loop roll leveling, and time-limited coasting."""
    ctrl = KamikazeHomingController(max_lost_frames=8, max_lost_s=0.50)

    # Persistent right-side drift ramps yaw authority via drift integrator + PN lead
    t1 = [{"bbox": (520.0, 250.0, 560.0, 290.0), "center": (540.0, 270.0), "confidence": 0.7, "class_name": "boat", "zone": "outdoor"}]
    t2 = [{"bbox": (540.0, 250.0, 580.0, 290.0), "center": (560.0, 270.0), "confidence": 0.7, "class_name": "boat", "zone": "outdoor"}]
    out1 = ctrl.compute_acro_action(t1, frame_size=(960, 540), dt=0.10)
    out2 = ctrl.compute_acro_action(t2, frame_size=(960, 540), dt=0.10)
    assert out2.yaw > out1.yaw > 0.18
    assert ctrl.acro_yaw_int > 0.0

    # Closed-loop roll stabilizer counters left bank (roll_deg < 0 => right > 0) and right bank (roll_deg > 0 => right < 0)
    centered = [{"bbox": (460.0, 250.0, 500.0, 290.0), "center": (480.0, 270.0), "confidence": 0.8, "class_name": "boat", "zone": "outdoor"}]
    ctrl.reset()
    left_bank = ctrl.compute_acro_action(centered, frame_size=(960, 540), dt=0.10, roll_deg=-15.0, roll_rate_dps=-5.0)
    assert left_bank.right > 0.15
    right_bank = ctrl.compute_acro_action(centered, frame_size=(960, 540), dt=0.10, roll_deg=+15.0, roll_rate_dps=+5.0)
    assert right_bank.right < -0.15

    # At slow FPS (dt=0.35s), max_lost_s=0.50s exits coasting after 2 frames instead of waiting 8 frames (~3s!)
    ctrl.reset()
    ctrl.compute_acro_action(centered, frame_size=(960, 540), dt=0.35)
    c1 = ctrl.compute_acro_action([], frame_size=(960, 540), dt=0.35)
    assert c1.state == "coasting"
    c2 = ctrl.compute_acro_action([], frame_size=(960, 540), dt=0.35)
    assert c2.state == "searching"


def test_point_lock_foe_impact_guidance_false_boat_filter_and_glide() -> None:
    """Verify false prop/horizon boat filtering, crosshair Point-and-Lock, FOE impact aim, drift-free roll deadband, and glide."""
    import cv2
    from run_recon_kamikaze import _is_false_kamikaze_boat
    from src.control.visual_tracker import VisualRollEstimator, VisualTargetTracker

    # 1. False propeller boat (left edge, low conf) and flat ocean horizon boat are rejected; textured boat passes
    horizon_frame = np.zeros((540, 960, 3), dtype=np.uint8)
    horizon_frame[:260, :] = (170, 185, 200)  # bright uniform sky
    horizon_frame[260:, :] = (50, 85, 115)    # dark uniform ocean -> purely horizontal edge, zero dI/dx!
    assert _is_false_kamikaze_boat(100, 320, 180, 370, 140, 345, 0.42, 960, 540, horizon_frame) is True
    assert _is_false_kamikaze_boat(440, 240, 520, 280, 480, 260, 0.35, 960, 540, horizon_frame) is True

    # Add a real dark-hull / bright-cabin boat silhouette with vertical edges -> MUST pass
    cv2.rectangle(horizon_frame, (455, 248), (505, 272), (35, 30, 28), -1)
    cv2.rectangle(horizon_frame, (472, 242), (488, 256), (225, 220, 210), -1)
    assert _is_false_kamikaze_boat(440, 238, 520, 278, 480, 258, 0.35, 960, 540, horizon_frame) is False

    # 2. Point-and-Lock locks textured crosshair patch directly without YOLO and expands with scene_scale
    rng = np.random.default_rng(7)
    scene = rng.integers(40, 110, size=(540, 960, 3), dtype=np.uint8)
    cv2.rectangle(scene, (455, 252), (505, 288), (230, 200, 70), -1)
    cv2.circle(scene, (480, 270), 9, (30, 40, 190), -1)
    tracker = VisualTargetTracker()
    pt = tracker.anchor_crosshair(scene, box_size=(72, 52))
    assert pt is not None and tracker.is_point_lock is True
    # Scale scene up by 1.08x around center (simulating forward approach)
    zoom_m = cv2.getRotationMatrix2D((480.0, 270.0), 0.0, 1.08)
    zoomed = cv2.warpAffine(scene, zoom_m, (960, 540), borderMode=cv2.BORDER_REFLECT)
    trk = tracker.update(zoomed, dt=0.10, scene_scale=1.08)
    assert trk is not None and trk["point_lock"] is True
    assert (trk["bbox"][2] - trk["bbox"][0]) > 72.0

    # 3. FOE estimation on pure radial zoom expansion around shifted focus (540, 230)
    rich = rng.integers(30, 120, size=(540, 960, 3), dtype=np.uint8)
    for yy in range(95, 370, 32):
        for xx in range(140, 810, 42):
            cv2.rectangle(rich, (xx, yy), (xx + 12, yy + 10), (210, 190, 150), -1)
    zm = cv2.getRotationMatrix2D((540.0, 230.0), 0.0, 1.07)
    rich_zoomed = cv2.warpAffine(rich, zm, (960, 540), borderMode=cv2.BORDER_REFLECT)
    est = VisualRollEstimator()
    est.update(rich, dt=0.15)
    m_foe = est.update(rich_zoomed, dt=0.15)
    assert m_foe.valid is True and m_foe.scene_scale > 1.04
    assert m_foe.foe_norm is not None
    # True focus (540, 230) -> normalized (+0.125, -0.148)
    assert m_foe.foe_norm[0] > 0.02 and m_foe.foe_norm[1] < -0.02

    # 4. Drift-free roll deadband ignores small ±4 deg bias, FOE shifts impact reference, and sustained high ey triggers brief glide
    ctrl = KamikazeHomingController()
    centered = [{"bbox": (460.0, 250.0, 500.0, 290.0), "center": (480.0, 270.0), "confidence": 0.8, "class_name": "boat", "zone": "outdoor"}]
    small_bias = ctrl.compute_acro_action(centered, frame_size=(960, 540), dt=0.10, roll_deg=+4.2, roll_rate_dps=1.0)
    assert small_bias.right == 0.0

    # Target at center (ey_screen=0), but FOE is ABOVE center (foe_ny=-0.18 => flying OVER target) -> pitches DOWN (forward < 0)
    ctrl.reset()
    over_out = ctrl.compute_acro_action(centered, frame_size=(960, 540), dt=0.10, foe_norm=(0.0, -0.18))
    assert over_out.forward < 0.0

    # Sustained outdoor target far below crosshair (ey > 0.20 for >= 0.45s) triggers a brief controlled throttle glide (up == 0.0)
    ctrl.reset()
    far_below = [{"bbox": (455.0, 355.0, 505.0, 395.0), "center": (480.0, 375.0), "confidence": 0.8, "class_name": "boat", "zone": "outdoor"}]
    ups = [ctrl.compute_acro_action(far_below, frame_size=(960, 540), dt=0.12).up for _ in range(7)]
    assert ups[0] > 0.5 and 0.0 in ups and ups[-1] > 0.5

    # 5. Single kamikaze_rgb_tracker candidate passes through select_target without false coasting on large inter-frame jumps
    ctrl.reset()
    t_start = [{"bbox": (460.0, 250.0, 500.0, 290.0), "center": (480.0, 270.0), "confidence": 0.8, "class_name": "boat", "zone": "outdoor", "detector_source": "kamikaze_rgb_tracker"}]
    t_jumped = [{"bbox": (720.0, 250.0, 760.0, 290.0), "center": (740.0, 270.0), "confidence": 0.7, "class_name": "boat", "zone": "outdoor", "detector_source": "kamikaze_rgb_tracker"}]
    out_s1 = ctrl.compute_acro_action(t_start, frame_size=(960, 540), dt=0.12)
    out_s2 = ctrl.compute_acro_action(t_jumped, frame_size=(960, 540), dt=0.12)
    assert out_s1.state == "locked"
    assert out_s2.state == "locked"
    assert out_s2.yaw > 0.0

    # 6. Static white center HUD crosshair must NOT pin Point-and-Lock tracker when real target shifts away
    fr_a = rng.integers(50, 95, size=(540, 960, 3), dtype=np.uint8)
    cv2.rectangle(fr_a, (462, 256), (498, 284), (25, 30, 35), -1)  # dark ship under crosshair
    cv2.line(fr_a, (470, 270), (490, 270), (245, 245, 245), 2)     # static white game crosshair
    cv2.line(fr_a, (480, 263), (480, 277), (245, 245, 245), 2)
    trk_ch = VisualTargetTracker()
    assert trk_ch.anchor_crosshair(fr_a, box_size=(64, 48)) is not None
    # Shift real ship right by +24 px, while static white crosshair stays fixed at (480, 270)!
    fr_b = rng.integers(50, 95, size=(540, 960, 3), dtype=np.uint8)
    cv2.rectangle(fr_b, (486, 256), (522, 284), (25, 30, 35), -1)
    cv2.line(fr_b, (470, 270), (490, 270), (245, 245, 245), 2)
    cv2.line(fr_b, (480, 263), (480, 277), (245, 245, 245), 2)
    moved = trk_ch.update(fr_b, dt=0.08)
    assert moved is not None
    assert moved["center"][0] > 495.0, f"Tracker pinned to static crosshair instead of ship: {moved['center']}"


def test_calibrated_mouse_tick_quantizer_and_yaw_roll_feedforward() -> None:
    """Verify 18px quantized mouse ticks (zero deadzoned sub-ticks) and A/D yaw->roll counter-roll feedforward."""
    from src.game_controller import KeyboardMouseBackend

    class _MockPDI:
        PAUSE = 0.0

        def __init__(self) -> None:
            self.events: list[tuple[str, str]] = []

        def keyDown(self, key: str) -> None:
            self.events.append(("down", key))

        def keyUp(self, key: str) -> None:
            self.events.append(("up", key))

    moves: list[tuple[int, int]] = []
    pdi = _MockPDI()
    kb = KeyboardMouseBackend(
        axis_threshold=0.15,
        require_game_focus=False,
        use_mouse_for_pitch_roll=True,
        mouse_sensitivity_px=54.0,
        mouse_substeps=1,
        mouse_substep_interval_s=0.0,
        mouse_tick_px=18,
        yaw_pulse_max_s=0.14,
        yaw_roll_ff_px_per_s=270.0,
        mouse_mover=lambda dx, dy: moves.append((dx, dy)),
        pdi_module=pdi,
    )

    # 1. Sub-threshold delta (dy=5 px < 9 px half-tick) emits 0 ticks; dy=18 emits 1 tick; dy=54 emits 3 ticks
    kb._dispatch_mouse_delta(0, 5)
    assert moves == []
    kb._dispatch_mouse_delta(0, 18)
    assert moves == [(0, 18)]
    moves.clear()
    kb._dispatch_mouse_delta(0, 54)
    assert moves == [(0, 18), (0, 18), (0, 18)]

    # 2. Yaw pulse D (+0.80 -> 0.112s * 270 = 30.2 px -> 2 ticks of +18 px counter-roll RIGHT)
    moves.clear()
    kb.set_axes(forward_pitch=0.0, right_roll=0.0, throttle=0.80, yaw=0.80)
    assert kb.last_sent_dx == 30
    assert moves == [(18, 0), (18, 0)]

    # 3. Yaw pulse A (-0.80 -> -30.2 px -> 2 ticks of -18 px counter-roll LEFT)
    moves.clear()
    kb.set_axes(forward_pitch=0.0, right_roll=0.0, throttle=0.80, yaw=-0.80)
    assert kb.last_sent_dx == -30
    assert moves == [(-18, 0), (-18, 0)]
    kb.reset()


def test_bright_sky_crosshair_horizon_snap_foe_smooth_and_sigma_delta_yaw_cooldown() -> None:
    """Verify bright-sky crosshair erasure, tight ship snap, FOE derivative immunity, and sigma-delta + yaw cooldown."""
    import cv2
    from src.control.visual_tracker import VisualRollEstimator, VisualTargetTracker
    from src.game_controller import KeyboardMouseBackend

    # 1. Bright sky (gray=205) + pale white crosshair (225) + flat horizon (y=180) + off-center dark ship
    rng = np.random.default_rng(42)
    fr1 = np.zeros((360, 640, 3), dtype=np.uint8)
    fr1[:180, :] = (205, 210, 215)
    fr1[180:, :] = (60, 75, 90)
    noise = rng.integers(-4, 5, size=fr1.shape, dtype=np.int16)
    fr1 = np.clip(fr1.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    # Dark 24x12 ship slightly right/below crosshair center at (330, 184)
    cv2.rectangle(fr1, (318, 178), (342, 190), (22, 24, 28), -1)
    cv2.rectangle(fr1, (326, 174), (334, 180), (195, 195, 195), -1)
    # Pale white game crosshair at exact screen center (320, 180)
    cv2.line(fr1, (310, 180), (330, 180), (225, 225, 225), 2)
    cv2.line(fr1, (320, 172), (320, 188), (225, 225, 225), 2)

    trk = VisualTargetTracker(point_lock_template_blend=0.03)
    pt = trk.anchor_crosshair(fr1)
    assert pt is not None
    bw = pt["bbox"][2] - pt["bbox"][0]
    assert bw < 56.0, f"Expected tight ship box < 56 px, got {bw}"

    # Shift ship to (356, 202) while pale white crosshair stays pinned at (320, 180) and horizon stays at y=180
    fr2 = np.zeros((360, 640, 3), dtype=np.uint8)
    fr2[:180, :] = (205, 210, 215)
    fr2[180:, :] = (60, 75, 90)
    fr2 = np.clip(fr2.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    cv2.rectangle(fr2, (344, 196), (368, 208), (22, 24, 28), -1)
    cv2.rectangle(fr2, (352, 192), (360, 198), (195, 195, 195), -1)
    cv2.line(fr2, (310, 180), (330, 180), (225, 225, 225), 2)
    cv2.line(fr2, (320, 172), (320, 188), (225, 225, 225), 2)

    moved = trk.update(fr2, dt=0.07)
    assert moved is not None
    assert moved["center"][0] > 344.0 and moved["center"][1] > 192.0, (
        f"Tracker stayed pinned to crosshair/horizon instead of ship: {moved['center']}"
    )

    # 2. FOE 2-frame debounce & FOE toggle derivative immunity
    rich = np.full((360, 640, 3), 65, dtype=np.uint8)
    for yy in range(56, 260, 34):
        for xx in range(84, 556, 44):
            cv2.rectangle(rich, (xx, yy), (xx + 16, yy + 12), (210, 190, 150), -1)
    z1 = cv2.warpAffine(rich, cv2.getRotationMatrix2D((360.0, 150.0), 0.0, 1.07), (640, 360), borderMode=cv2.BORDER_REFLECT)
    z2 = cv2.warpAffine(z1, cv2.getRotationMatrix2D((360.0, 150.0), 0.0, 1.07), (640, 360), borderMode=cv2.BORDER_REFLECT)
    est = VisualRollEstimator(foe_min_inliers=14, foe_min_expansion_rate=0.35, foe_min_scale=1.035, foe_min_consecutive=2)
    est.update(rich, dt=0.10)
    m1 = est.update(z1, dt=0.10)
    assert m1.valid is True and m1.inliers >= 14 and m1.foe_norm is None
    m2 = est.update(z2, dt=0.10)
    assert m2.valid is True and m2.inliers >= 14 and m2.foe_norm is not None

    ctrl = KamikazeHomingController()
    stat = [{"bbox": (300.0, 166.0, 340.0, 194.0), "center": (320.0, 180.0), "confidence": 0.8, "class_name": "boat", "zone": "outdoor"}]
    ctrl.compute_acro_action(stat, frame_size=(640, 360), dt=0.07, foe_norm=None)
    ctrl.compute_acro_action(stat, frame_size=(640, 360), dt=0.07, foe_norm=(0.0, -0.22))
    assert abs(ctrl.last_error_vel[1]) < 0.08, f"FOE toggle injected bogus dey spike: {ctrl.last_error_vel}"

    # 3. Sigma-delta mouse tick accumulator + min yaw pulse (75 ms) + delay cooldown (180 ms)
    class _PulsePDI:
        PAUSE = 0.0

        def __init__(self) -> None:
            self.downs: list[str] = []

        def keyDown(self, k: str) -> None:
            self.downs.append(k)

        def keyUp(self, _k: str) -> None:
            pass

    moves2: list[tuple[int, int]] = []
    pdi2 = _PulsePDI()
    kb2 = KeyboardMouseBackend(
        axis_threshold=0.15,
        require_game_focus=False,
        use_mouse_for_pitch_roll=True,
        mouse_sensitivity_px=54.0,
        mouse_substeps=1,
        mouse_substep_interval_s=0.0,
        mouse_tick_px=18,
        yaw_pulse_max_s=0.14,
        yaw_pulse_min_s=0.075,
        yaw_pulse_cooldown_s=0.18,
        yaw_roll_ff_px_per_s=270.0,
        mouse_mover=lambda dx, dy: moves2.append((dx, dy)),
        pdi_module=pdi2,
    )
    # 3 consecutive small dy=+4px commands accumulate to emit 1 crisp 18px tick
    for _ in range(3):
        kb2._dispatch_mouse_delta(0, 4)
    assert moves2 == [(0, 18)]

    # Gentle yaw=0.20 triggers >=75ms D pulse + 1x18px counter-roll tick, then skips within 180ms cooldown
    moves2.clear()
    pdi2.downs.clear()
    kb2.set_axes(forward_pitch=0.0, right_roll=0.0, throttle=0.80, yaw=0.20)
    assert kb2.last_yaw_pulse_ms == 75
    assert pdi2.downs.count("d") == 1
    assert moves2 == [(18, 0)]

    moves2.clear()
    kb2.set_axes(forward_pitch=0.0, right_roll=0.0, throttle=0.80, yaw=0.20)
    assert kb2.last_yaw_pulse_ms == 0
    assert pdi2.downs.count("d") == 1
    assert moves2 == []

    time.sleep(0.19)
    kb2.set_axes(forward_pitch=0.0, right_roll=0.0, throttle=0.80, yaw=0.20)
    assert kb2.last_yaw_pulse_ms == 75
    assert pdi2.downs.count("d") == 2
    assert moves2 == [(18, 0)]
    kb2.reset()


def test_stage1_p0_p1_multiscale_bank_to_turn_smith_predictor_and_dynamic_deadband() -> None:
    """Verify 3-scale NCC growth over flat sea, coordinated bank-to-turn, and 120ms Smith pitch predictor."""
    import cv2
    from src.control.visual_tracker import VisualTargetTracker

    # 1. Multi-scale NCC grows bbox cleanly when only target zooms (scene_scale=1.0)
    bg = np.full((360, 640, 3), 85, dtype=np.uint8)
    ship_patch = np.zeros((32, 48, 3), dtype=np.uint8)
    cv2.rectangle(ship_patch, (10, 10), (38, 22), (25, 28, 32), -1)
    cv2.rectangle(ship_patch, (19, 6), (29, 13), (200, 200, 200), -1)

    fr0 = bg.copy()
    fr0[164:196, 296:344] = ship_patch
    trk = VisualTargetTracker(point_lock_template_blend=0.03)
    assert trk.anchor(fr0, {"bbox": (300.0, 168.0, 340.0, 192.0), "center": (320.0, 180.0), "confidence": 0.8}, point_lock=True)
    init_w = trk.current_bbox[2] - trk.current_bbox[0]

    fr_z1 = bg.copy()
    p1 = cv2.resize(ship_patch, (52, 35), interpolation=cv2.INTER_LINEAR)
    fr_z1[162:197, 294:346] = p1
    o1 = trk.update(fr_z1, dt=0.04, scene_scale=1.0)
    assert o1 is not None
    fr_z2 = bg.copy()
    p2 = cv2.resize(ship_patch, (56, 38), interpolation=cv2.INTER_LINEAR)
    fr_z2[161:199, 292:348] = p2
    o2 = trk.update(fr_z2, dt=0.04, scene_scale=1.0)
    assert o2 is not None
    assert (o2["bbox"][2] - o2["bbox"][0]) >= init_w

    # 2. Small distant ship: ex=+0.03 uses smooth bank-to-turn roll without relay A/D; ex=+0.15 uses both
    ctrl = KamikazeHomingController()
    small_right = [{"bbox": (321.6, 174.0, 337.6, 186.0), "center": (329.6, 180.0), "confidence": 0.8, "zone": "outdoor"}]
    fine_out = ctrl.compute_acro_action(small_right, frame_size=(640, 360), dt=0.04, roll_deg=0.0)
    assert fine_out.right > 0.05 and fine_out.yaw == 0.0

    ctrl.reset()
    far_right = [{"bbox": (360.0, 174.0, 376.0, 186.0), "center": (368.0, 180.0), "confidence": 0.8, "zone": "outdoor"}]
    coarse_out = ctrl.compute_acro_action(far_right, frame_size=(640, 360), dt=0.04, roll_deg=0.0)
    assert coarse_out.right > 0.10 and coarse_out.yaw > 0.15

    # 3. Smith predictor cancels double-firing while +54px mouse pitch tick is in flight (120ms lag)
    ctrl.reset()
    tgt_below = [{"bbox": (300.0, 188.0, 340.0, 200.0), "center": (320.0, 194.4), "confidence": 0.8, "zone": "outdoor"}]
    p_first = ctrl.compute_acro_action(tgt_below, frame_size=(640, 360), dt=0.03, lead_s=0.10, smith_delay_s=0.12)
    assert p_first.forward < -0.10
    ctrl.record_sent_mouse_pitch(108)  # 108 * -0.000692 = -0.075 ey expected in flight
    p_inflight = ctrl.compute_acro_action(tgt_below, frame_size=(640, 360), dt=0.03, lead_s=0.10, smith_delay_s=0.12)
    assert abs(p_inflight.forward) < 0.05, f"Smith predictor failed to absorb in-flight tick: {p_inflight.forward}"
    p_expired = ctrl.compute_acro_action(tgt_below, frame_size=(640, 360), dt=0.14, lead_s=0.10, smith_delay_s=0.12)
    assert p_expired.forward < -0.10

    # 4. Heavy VHS film grain (±14) + bright white cloud decoy above dark ship must NOT hijack Point-and-Lock
    rng_vhs = np.random.default_rng(99)
    base_vhs = np.zeros((360, 640, 3), dtype=np.uint8)
    base_vhs[:180, :] = (205, 210, 215)
    base_vhs[180:, :] = (60, 75, 90)
    v1 = np.clip(
        base_vhs.astype(np.int16) + rng_vhs.integers(-14, 15, size=base_vhs.shape, dtype=np.int16),
        0,
        255,
    ).astype(np.uint8)
    cv2.rectangle(v1, (318, 178), (342, 190), (22, 24, 28), -1)
    cv2.line(v1, (310, 180), (330, 180), (225, 225, 225), 2)
    cv2.line(v1, (320, 172), (320, 188), (225, 225, 225), 2)

    trk_vhs = VisualTargetTracker(point_lock_template_blend=0.08)
    assert trk_vhs.anchor_crosshair(v1) is not None

    v2 = np.clip(
        base_vhs.astype(np.int16) + rng_vhs.integers(-14, 15, size=base_vhs.shape, dtype=np.int16),
        0,
        255,
    ).astype(np.uint8)
    cv2.ellipse(v2, (320, 145), (28, 12), 0, 0, 360, (250, 250, 250), -1)  # bright white cloud decoy!
    cv2.rectangle(v2, (344, 196), (368, 208), (22, 24, 28), -1)  # shifted dark ship in water
    cv2.line(v2, (310, 180), (330, 180), (225, 225, 225), 2)
    cv2.line(v2, (320, 172), (320, 188), (225, 225, 225), 2)

    mv_vhs = trk_vhs.update(v2, dt=0.04)
    assert mv_vhs is not None
    assert mv_vhs["center"][0] > 342.0 and mv_vhs["center"][1] > 188.0, (
        f"Bright cloud or horizon hijacked dark ship lock: {mv_vhs['center']}"
    )


def test_distant_tiny_ship_in_heavy_vhs_grain_and_propeller_rejection() -> None:
    """Verify distant 10x5 ship stays tracked in heavy VHS grain and never jumps to edge propellers."""
    import cv2
    from src.control.visual_tracker import VisualTargetTracker

    rng = np.random.default_rng(77)
    base = np.zeros((360, 640, 3), dtype=np.uint8)
    base[:175, :] = (180, 195, 210)
    base[175:, :] = (90, 115, 140)
    # 4:3 black lens pillars on 640x360
    base[:, :53] = 0
    base[:, 587:] = 0

    def _make_frame(cx: int, cy: int, sw: int, sh: int, with_props: bool = True) -> np.ndarray:
        fr = np.clip(
            base.astype(np.int16) + rng.integers(-16, 17, size=base.shape, dtype=np.int16),
            0,
            255,
        ).astype(np.uint8)
        fr[:, :53] = 0
        fr[:, 587:] = 0
        cv2.rectangle(fr, (cx - sw // 2, cy - sh // 2), (cx + sw // 2, cy + sh // 2), (48, 55, 62), -1)
        if with_props:
            cv2.line(fr, (53, 185), (255, 192), (35, 38, 42), 9)
            cv2.line(fr, (385, 192), (587, 185), (35, 38, 42), 9)
        return fr

    trk = VisualTargetTracker(point_lock_template_blend=0.08)
    f0 = _make_frame(320, 180, 10, 5, with_props=False)
    pt = trk.anchor_crosshair(f0)
    assert pt is not None

    poses = [(324, 182, 12, 6), (330, 185, 14, 7), (336, 188, 17, 8), (342, 191, 20, 10)]
    for cx, cy, sw, sh in poses:
        res = trk.update(_make_frame(cx, cy, sw, sh, with_props=True), dt=0.05)
        assert res is not None, f"Lost distant tiny ship at ({cx},{cy}, {sw}x{sh})"
        assert abs(res["center"][0] - cx) <= 10.0 and abs(res["center"][1] - cy) <= 8.0, (
            f"Tracker drifted onto propeller/grain: {res['center']} vs ({cx},{cy})"
        )


def test_camera_uptilt_base_ref_y_holds_crosshair_above_ship() -> None:
    """Verify automatic camera-uptilt impact offset holds crosshair ~1.5x above the locked ship hull."""
    ctrl = KamikazeHomingController()
    # Ship (28x14 px on 640x360) locked directly on center crosshair (ty_n = 0.0) -> pitches UP (forward > 0)
    on_crosshair = [{"bbox": (306.0, 173.0, 334.0, 187.0), "center": (320.0, 180.0), "confidence": 0.8, "zone": "outdoor"}]
    up_out = ctrl.compute_acro_action(on_crosshair, frame_size=(640, 360), dt=0.05, base_ref_y=0.068)
    assert up_out.forward > 0.05

    # When ship sits ~15 px (ty_n = +0.082) below crosshair, equilibrium holds (forward == 0.0)
    ctrl.reset()
    uptilt_eq = [{"bbox": (306.0, 187.7, 334.0, 201.7), "center": (320.0, 194.7), "confidence": 0.8, "zone": "outdoor"}]
    eq_out = ctrl.compute_acro_action(uptilt_eq, frame_size=(640, 360), dt=0.05, base_ref_y=0.068)
    assert eq_out.forward == 0.0


def test_long_range_point_lock_cloud_jump_rejection_and_approach_fade() -> None:
    """Verify Point-Lock survives >12s dives, rejects upward bright-cloud jumps, and fades uptilt on close approach."""
    import cv2
    from src.control.visual_tracker import VisualTargetTracker

    # 1. Long-range Point-Lock stays active past 15s without self-resetting
    bg_sea = np.full((360, 640, 3), (70, 95, 115), dtype=np.uint8)
    fr_ship = bg_sea.copy()
    cv2.rectangle(fr_ship, (306, 172), (334, 188), (24, 28, 32), -1)
    trk = VisualTargetTracker()
    assert trk.anchor(fr_ship, {"bbox": (298.0, 166.0, 342.0, 194.0), "center": (320.0, 180.0), "confidence": 0.8}, point_lock=True)
    for _ in range(16):
        res_long = trk.update(fr_ship, dt=1.0)
        assert res_long is not None
    assert trk.is_point_lock is True

    # 2. Bright overcast cloud decoy appearing upper-sky after dark sea ship disappears must NOT hijack lock
    fr_cloud_only = np.full((360, 640, 3), (70, 95, 115), dtype=np.uint8)
    fr_cloud_only[:168, :] = (205, 212, 220)
    cv2.ellipse(fr_cloud_only, (320, 146), (26, 10), 0, 0, 360, (172, 178, 186), -1)  # dark pocket inside bright clouds
    assert trk.update(fr_cloud_only, dt=0.05) is None

    # 3. Close approach decays uptilt_y toward hull center and removes tti_s damping when overshooting high (ey >= 0.14)
    ctrl = KamikazeHomingController()
    close_ship = [{"bbox": (260.0, 146.0, 380.0, 222.0), "center": (320.0, 184.0), "confidence": 0.8, "zone": "outdoor"}]
    close_out = ctrl.compute_acro_action(close_ship, frame_size=(640, 360), dt=0.05, base_ref_y=0.048, tti_s=0.8)
    # Close hull slightly below center (ty_n=+0.022) with decayed uptilt (~+0.012) must not pitch UP away from hull
    assert close_out.forward <= 0.0
    ctrl.reset()
    overshoot_close = [{"bbox": (260.0, 200.0, 380.0, 276.0), "center": (320.0, 238.0), "confidence": 0.8, "zone": "outdoor"}]
    dive_no_tti = ctrl.compute_acro_action(overshoot_close, frame_size=(640, 360), dt=0.05, base_ref_y=0.048, tti_s=None)
    ctrl.reset()
    dive_low_tti = ctrl.compute_acro_action(overshoot_close, frame_size=(640, 360), dt=0.05, base_ref_y=0.048, tti_s=0.6)
    assert abs(dive_low_tti.forward - dive_no_tti.forward) < 1e-6 and dive_low_tti.forward < -0.5


def test_w_pwm_experiment_safety_blackbox_slopes_and_analyzer(tmp_path: Path) -> None:
    """Verify max-engage safety timeout, blackbox vertical slopes/duty stats, and experiment analyzer."""
    import pytest
    from run_recon_kamikaze import _should_auto_disengage
    from scripts.analyze_w_pwm_experiment import format_report_table, summarize_experiment_runs
    from src.utils.flight_blackbox import KamikazeFlightBlackBox

    # 1. Auto-disengage guard
    assert _should_auto_disengage(True, 10.0, 19.9, 0.0) is False
    assert _should_auto_disengage(False, 10.0, 25.0, 10.0) is False
    assert _should_auto_disengage(True, 10.0, 19.9, 10.0) is False
    assert _should_auto_disengage(True, 10.0, 20.0, 10.0) is True

    # 2. Blackbox computes w_on_frac_actual, ty_n slopes, ey slopes, and bbox height progression
    bb = KamikazeFlightBlackBox(out_dir=tmp_path / "run_bb")
    bb.start_run(meta={"experiment_tag": "w_50", "w_pwm_duty": 0.50})
    for idx in range(4):
        bb.record_frame(
            t_rel_s=float(idx),
            hud_rgb=None,
            record={
                "fps": 25.0,
                "state": "locked",
                "ex": 0.0,
                "ey": -0.04 + 0.03 * idx,
                "ty_n": 0.01 + 0.03 * idx,
                "tgt_h_px": 28.0 + 4.0 * idx,
                "held_keys": ["w"] if idx % 2 == 0 else [],
                "w_on_frac_actual": 0.50,
                "sent_dx": 0,
                "sent_dy": 5 * idx,
                "emitted_dx": 0,
                "emitted_dy": 18 if idx == 3 else 0,
                "focus_ok": True,
            },
        )
    summary = bb.finish_run(reason="max_engage_timeout")
    assert summary is not None
    assert summary["w_on_frac_actual"] == pytest.approx(0.50)
    assert summary["ey_slope_per_s"] == pytest.approx(0.03, abs=1e-4)
    assert summary["ty_n_slope_per_s"] == pytest.approx(0.03, abs=1e-4)
    assert summary["ty_n_start"] == pytest.approx(0.01)
    assert summary["ty_n_end"] == pytest.approx(0.10)
    assert summary["tgt_h_px_start"] == pytest.approx(28.0)
    assert summary["tgt_h_px_end"] == pytest.approx(40.0)
    assert summary["sum_emitted_dy"] == 18

    # 3. Experiment analyzer groups w_const, w_50, w_65, w_85 cleanly
    synthetic = [
        {"meta": {"experiment_tag": "w_const", "w_pwm_duty": None}, "w_on_frac_actual": 1.0, "fps_mean": 28.0, "duration_s": 8.0, "sum_sent_dy": 200, "ty_n_start": 0.01, "ty_n_end": 0.25, "ty_n_slope_per_s": 0.03, "ey_slope_per_s": 0.03, "tgt_h_px_start": 28.0, "tgt_h_px_end": 70.0, "reason": "f6_off"},
        {"meta": {"experiment_tag": "w_50", "w_pwm_duty": 0.50}, "w_on_frac_actual": 0.50, "fps_mean": 26.0, "duration_s": 10.0, "sum_sent_dy": -40, "ty_n_start": 0.01, "ty_n_end": -0.05, "ty_n_slope_per_s": -0.006, "ey_slope_per_s": -0.006, "tgt_h_px_start": 28.0, "tgt_h_px_end": 54.0, "reason": "max_engage_timeout"},
        {"meta": {"experiment_tag": "w_65", "w_pwm_duty": 0.65}, "w_on_frac_actual": 0.65, "fps_mean": 27.0, "duration_s": 9.0, "sum_sent_dy": 10, "ty_n_start": 0.0, "ty_n_end": 0.02, "ty_n_slope_per_s": 0.002, "ey_slope_per_s": 0.002, "tgt_h_px_start": 28.0, "tgt_h_px_end": 62.0, "reason": "f6_off"},
        {"meta": {"experiment_tag": "w_85", "w_pwm_duty": 0.85}, "w_on_frac_actual": 0.85, "fps_mean": 27.5, "duration_s": 8.5, "sum_sent_dy": 120, "ty_n_start": 0.01, "ty_n_end": 0.14, "ty_n_slope_per_s": 0.015, "ey_slope_per_s": 0.015, "tgt_h_px_start": 28.0, "tgt_h_px_end": 65.0, "reason": "f6_off"},
        {"meta": {}, "w_on_frac_actual": 1.0, "fps_mean": 20.0, "duration_s": 5.0, "sum_sent_dy": 0, "reason": "f6_off"},
    ]
    report = summarize_experiment_runs(synthetic, include_untagged=False)
    assert set(report.keys()) == {"w_const", "w_50", "w_65", "w_85"}
    assert report["w_50"]["actual_w_frac"] == pytest.approx(0.50)
    assert report["w_65"]["ty_n_slope_mean"] == pytest.approx(0.002)
    table = format_report_table(report)
    assert "w_const" in table and "w_50" in table and "w_85" in table


def test_closed_loop_w_pwm_duty_fpv_frame_opt_and_auto_analyzer() -> None:
    """Verify proportional W PWM polarity/clamping, optimized 4:3 check, and w_auto analyzer row."""
    import pytest
    from scripts.analyze_w_pwm_experiment import format_report_table, summarize_experiment_runs
    from src.detection.kamikaze_dataset import is_kamikaze_fpv_frame, kamikaze_fpv_stats

    # 1. Closed-loop W PWM duty: deadband -> 0.85; ey>0 -> lower W (sink); ey<0 -> higher W (lift)
    assert KamikazeHomingController.compute_w_pwm_duty(0.01, 0.02) == pytest.approx(0.85)
    high_fly = KamikazeHomingController.compute_w_pwm_duty(0.20, 0.15)
    assert 0.60 <= high_fly < 0.85
    assert KamikazeHomingController.compute_w_pwm_duty(1.20, 0.50) == pytest.approx(0.60)
    low_fly = KamikazeHomingController.compute_w_pwm_duty(-0.15, -0.10)
    assert 0.85 < low_fly <= 1.00
    assert KamikazeHomingController.compute_w_pwm_duty(-0.80, -0.50) == pytest.approx(1.00)

    # 2. Subsampled is_kamikaze_fpv_frame preserves exact 4:3 pillarbox discrimination
    fr_43 = np.full((360, 640, 3), 120, dtype=np.uint8)
    fr_43[:, :53] = 0
    fr_43[:, 587:] = 0
    assert is_kamikaze_fpv_frame(fr_43) is True
    st_43 = kamikaze_fpv_stats(fr_43)
    assert st_43["is_kamikaze"] is True
    assert st_43["width"] == 640 and st_43["height"] == 360
    assert st_43["left_mean"] < 1.0 and st_43["right_mean"] < 1.0 and st_43["center_mean"] > 100.0
    fr_full = np.full((360, 640, 3), 120, dtype=np.uint8)
    assert is_kamikaze_fpv_frame(fr_full) is False
    st_full = kamikaze_fpv_stats(fr_full)
    assert st_full["is_kamikaze"] is False
    assert st_full["left_mean"] == pytest.approx(120.0)
    # Mild edge bleed / vignette on pillarboxed sidebars (e.g. L=22, R=38, C=171) is still accepted,
    # whereas dark full-screen scene (L=29, R=22, C=32) without pillarbox contrast is rejected.
    fr_bleed = np.full((360, 640, 3), 171, dtype=np.uint8)
    fr_bleed[:, :53] = 22
    fr_bleed[:, 587:] = 38
    assert is_kamikaze_fpv_frame(fr_bleed) is True
    fr_dark_recon = np.full((360, 640, 3), 32, dtype=np.uint8)
    fr_dark_recon[:, :53] = 29
    fr_dark_recon[:, 587:] = 22
    assert is_kamikaze_fpv_frame(fr_dark_recon) is False

    # 3. Analyzer recognizes auto mode without explicit tag and formats auto85 in CmdW column
    auto_runs = [
        {
            "meta": {"w_pwm_mode": "auto", "w_pwm_base": 0.85},
            "w_on_frac_actual": 0.81,
            "fps_mean": 28.0,
            "duration_s": 9.2,
            "sum_sent_dy": 42,
            "ty_n_start": 0.0,
            "ty_n_end": 0.02,
            "ty_n_slope_per_s": 0.002,
            "ey_slope_per_s": 0.002,
            "tgt_h_px_start": 28.0,
            "tgt_h_px_end": 58.0,
            "reason": "f6_off",
        }
    ]
    rep = summarize_experiment_runs(auto_runs, include_untagged=False)
    assert "w_auto85" in rep
    assert "auto85" in format_report_table(rep)

    # 4. ignore_boats drops boat detections while keeping soldier, window_opening, and vehicle
    from run_recon_kamikaze import _standardize_kamikaze_rgb_yolo_detections

    sample_dets = [
        {"bbox": (260.0, 140.0, 290.0, 180.0), "confidence": 0.70, "class": 0, "class_name": "soldier"},
        {"bbox": (300.0, 140.0, 340.0, 170.0), "confidence": 0.65, "class": 1, "class_name": "window_opening"},
        {"bbox": (350.0, 150.0, 410.0, 190.0), "confidence": 0.75, "class": 2, "class_name": "boat"},
        {"bbox": (420.0, 150.0, 460.0, 185.0), "confidence": 0.68, "class": 4, "class_name": "vehicle"},
    ]
    kept_all = _standardize_kamikaze_rgb_yolo_detections(sample_dets, img_w=640, img_h=360, ignore_boats=False)
    assert [d["class_name"] for d in kept_all].count("boat") == 1
    kept_noboat = _standardize_kamikaze_rgb_yolo_detections(sample_dets, img_w=640, img_h=360, ignore_boats=True)
    assert {d["class_name"] for d in kept_noboat} == {"soldier", "window_opening", "vehicle"}
    assert KamikazeHomingController.compute_w_pwm_duty(0.0, 0.0, base_duty=0.72) == pytest.approx(0.72)


def test_async_yolo_rate_throttle_and_reanchor_continuity_guard() -> None:
    """Verify AsyncYoloWorker min_interval_s throttle and active-track decoy rejection."""
    from run_recon_kamikaze import _filter_yolo_reanchor_candidates
    from src.control.visual_tracker import AsyncYoloWorker

    # 1. AsyncYoloWorker with min_interval_s=0.06 limits rapid calls to <=3 in ~0.15s and uses freshest frame
    seen_vals: list[int] = []

    def _detect_fn(fr: np.ndarray) -> list[dict]:
        seen_vals.append(int(fr[0, 0, 0]))
        return []

    worker = AsyncYoloWorker(_detect_fn, min_interval_s=0.06)
    try:
        for val in range(1, 9):
            worker.submit(np.full((40, 60, 3), val, dtype=np.uint8), capture_ts=float(val))
            time.sleep(0.015)
        time.sleep(0.08)
        assert 1 <= len(seen_vals) <= 3
        assert seen_vals[-1] >= 6
    finally:
        worker.close()

    # 2. Active close-up boat track (180x90 at center) rejects tiny distant decoy boat (24x12 at left), keeps close boat + soldier
    close_bbox = (230.0, 135.0, 410.0, 225.0)
    distant_decoy = {"bbox": (20.0, 160.0, 44.0, 172.0), "center": (32.0, 166.0), "confidence": 0.45, "class_name": "boat"}
    close_match = {"bbox": (235.0, 138.0, 405.0, 222.0), "center": (320.0, 180.0), "confidence": 0.85, "class_name": "boat"}
    small_soldier = {"bbox": (305.0, 160.0, 325.0, 185.0), "center": (315.0, 172.5), "confidence": 0.42, "class_name": "soldier"}

    filtered = _filter_yolo_reanchor_candidates([distant_decoy, close_match, small_soldier], close_bbox, is_point_lock=False)
    names = [d["class_name"] for d in filtered]
    assert names == ["boat", "soldier"]
    assert all(d["center"][0] > 200.0 for d in filtered)

    only_decoy = _filter_yolo_reanchor_candidates([distant_decoy], close_bbox, is_point_lock=False)
    assert only_decoy == []


def test_kill_clip_buffer_sampling_trim_and_reset() -> None:
    """Verify F7/F8/F9 KillClipBuffer ignores pre-start pushes, trims explosion flash, caps frames, and resets cleanly."""
    from capture_rgb_batch import KillClipBuffer

    buf = KillClipBuffer(sample_fps=4.0, clip_seconds=3.0, trim_end_s=0.25, max_save_frames=6)
    fr_pre = np.full((64, 64, 3), 99, dtype=np.uint8)
    assert buf.push(fr_pre, 0.0) is False
    assert len(buf) == 0

    buf.start_sortie()
    # Too closely spaced frames at 10 Hz get downsampled cleanly to 4 Hz
    for i in range(18):
        val = 10 + i
        fr = np.full((64, 64, 3), val, dtype=np.uint8)
        buf.push(fr, i * 0.25)

    # Window clip_seconds=3.0 keeps timestamps within 3s of t=4.25 -> starts >=1.25 (val >= 15)
    # trim_end_s=0.25 drops final t=4.25 explosion frame (val=27); max_save_frames=6 caps count
    saved = buf.pop_kill_frames()
    assert len(saved) == 6
    vals = [int(f[0, 0, 0]) for f in saved]
    assert vals[0] >= 15
    assert vals[-1] <= 26
    assert buf.active is False and len(buf) == 0

    # Missed sortie -> restarting with start_sortie() wipes stale frames completely
    buf.start_sortie()
    buf.push(np.full((64, 64, 3), 200, dtype=np.uint8), 10.0)
    buf.start_sortie()
    assert len(buf) == 0
    assert buf.pop_kill_frames() == []

    # C (Latin/Cyrillic/VK 0x43) and F8 all map to 'port' kill-clip event in kill_clip_mode
    from types import SimpleNamespace
    from capture_rgb_batch import _PassiveHotkeyListener

    hl = _PassiveHotkeyListener(debounce_s=0.30, kill_clip_mode=True)
    hl._handle_key(SimpleNamespace(char="c"), now=1.0)
    hl._handle_key(SimpleNamespace(char="с"), now=2.0)
    hl._handle_key(SimpleNamespace(vk=0x43), now=3.0)
    hl._handle_key(SimpleNamespace(name="f8"), now=4.0)
    hl._handle_key(SimpleNamespace(name="f9"), now=5.0)
    assert hl.pop_events() == ["port", "port", "port", "port", "indoor"]


def test_indoor_point_lock_tight_snap_scale_growth_and_hq_clip_timing() -> None:
    """Verify tight indoor Point-Lock snapping, 1.12x scale-growth tracking, and 12 FPS HQ clip buffering."""
    import cv2
    from capture_rgb_batch import KillClipBuffer
    from src.control.visual_tracker import VisualTargetTracker

    # 1. Tight indoor snap refuses 18px-offset decoy, whereas outdoor mode uses wider box
    frame_snap = np.full((360, 640, 3), 135, dtype=np.uint8)
    frame_snap[173:187, 313:327] = 45   # Dark target centered at (320, 180), 14x14
    frame_snap[170:190, 329:347] = 25   # Stronger decoy 18px right at (338, 180), 18x20

    trk_in = VisualTargetTracker()
    det_in = trk_in.anchor_crosshair(frame_snap, zone="indoor")
    assert det_in is not None
    in_cx, in_cy = det_in["center"]
    in_bw = det_in["bbox"][2] - det_in["bbox"][0]
    assert abs(in_cx - 320.0) <= 10.0
    assert abs(in_cy - 180.0) <= 8.0
    assert in_bw <= 40.0

    trk_out = VisualTargetTracker()
    det_out = trk_out.anchor_crosshair(frame_snap, zone="outdoor")
    assert det_out is not None
    out_bw = det_out["bbox"][2] - det_out["bbox"][0]
    assert out_bw >= 42.0

    # 2. Rapid 1.12x scale growth + shift tracks textured window/vehicle target accurately
    rng = np.random.default_rng(7)
    patch0 = rng.integers(30, 110, size=(30, 36, 3), dtype=np.uint8)
    patch0[8:22, 10:26] = rng.integers(15, 55, size=(14, 16, 3), dtype=np.uint8)
    fr1 = np.full((360, 640, 3), 145, dtype=np.uint8)
    fr1[165:195, 302:338] = patch0

    trk_scale = VisualTargetTracker()
    init_det = trk_scale.anchor_crosshair(fr1, box_size=(36, 30), zone="indoor", snap_to_target=False)
    assert init_det is not None

    patch1 = cv2.resize(patch0, (40, 34), interpolation=cv2.INTER_LINEAR)
    fr2 = np.full((360, 640, 3), 145, dtype=np.uint8)
    # Center shifted by (+4, +2) -> (324, 182)
    fr2[165:199, 304:344] = patch1

    tracked = trk_scale.update(fr2, dt=0.04, scene_scale=1.08)
    assert tracked is not None
    assert tracked["track_score"] >= 0.56
    assert abs(tracked["center"][0] - 324.0) <= 4.0
    assert abs(tracked["center"][1] - 182.0) <= 4.0
    new_bw = tracked["bbox"][2] - tracked["bbox"][0]
    assert new_bw > 36.0

    # 3. HD 12 FPS / 2.2s KillClipBuffer keeps close-up terminal frames and drops distant ones
    buf_hq = KillClipBuffer(sample_fps=12.0, clip_seconds=2.2, trim_end_s=0.05, max_save_frames=12)
    buf_hq.start_sortie()
    for i in range(76):  # t = 0.00 .. 3.00 at 25 Hz
        marker = min(255, i)
        fr = np.full((64, 64, 3), marker, dtype=np.uint8)
        buf_hq.push(fr, i * 0.04)

    saved_hq = buf_hq.pop_kill_frames()
    assert 1 <= len(saved_hq) <= 12
    markers = [int(f[0, 0, 0]) for f in saved_hq]
    # Early distant frames (< 0.8s, marker < 20) are dropped; terminal close-up near t=2.95s (marker ~73) is kept
    assert markers[0] >= 20
    assert markers[-1] >= 70
    assert markers[-1] <= 74


def test_steep_dive_w_pwm_cut_and_fast_engaged_hud() -> None:
    """Verify steep-dive W throttle cut drops below cruise floor on ey>0.20 and OpenCV HUD renders <25 ms."""
    import pytest
    from run_recon_kamikaze import _render_fast_engaged_hud

    # 1. Gentle dive (ey <= 0.20) behaves identically with or without steep_dive_min_duty
    gentle_def = KamikazeHomingController.compute_w_pwm_duty(0.15, 0.0, base_duty=0.85)
    gentle_steep = KamikazeHomingController.compute_w_pwm_duty(
        0.15, 0.0, base_duty=0.85, steep_dive_min_duty=0.0
    )
    assert gentle_steep == pytest.approx(gentle_def)

    # 2. Steep ground overshoot (ey=0.40, dey=0.50) cuts duty sharply below 0.30 and reaches 0.0 at ey=0.55
    assert KamikazeHomingController.compute_w_pwm_duty(1.20, 0.50) == pytest.approx(0.60)
    steep_cut = KamikazeHomingController.compute_w_pwm_duty(
        0.40, 0.50, base_duty=0.85, steep_dive_min_duty=0.0
    )
    assert 0.0 <= steep_cut < 0.30
    full_cut = KamikazeHomingController.compute_w_pwm_duty(
        0.55, 0.50, base_duty=0.85, steep_dive_min_duty=0.0
    )
    assert full_cut == pytest.approx(0.0)

    # 3. Pure-OpenCV engaged HUD renders (360, 640, 3) uint8 quickly without PIL stalls
    frame = np.full((360, 640, 3), 110, dtype=np.uint8)
    dets = [
        {
            "bbox": (290.0, 155.0, 345.0, 195.0),
            "center": (317.5, 175.0),
            "confidence": 0.72,
            "class_name": "point_lock",
        }
    ]
    tel = {
        "engage_elapsed_s": 1.4,
        "track_src": "ptlock",
        "target_cls": "point_lock",
        "held_keys": ["w", "a"],
        "error_xy": (-0.01, 0.32),
        "sent_dy": 18,
        "pitch_budget_ratio": -0.25,
        "roll_deg": -3.0,
        "lock_cone_radius_norm": 0.55,
        "foe_norm": (0.05, -0.05),
    }
    _ = _render_fast_engaged_hud(frame, dets, locked_idx=0, fps=28.0, telemetry=tel)
    t0 = time.perf_counter()
    hud_out = _render_fast_engaged_hud(frame, dets, locked_idx=0, fps=28.0, telemetry=tel)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert hud_out.shape == (360, 640, 3)
    assert hud_out.dtype == np.uint8
    assert elapsed_ms < 25.0

    # 4. Alt engage key VK mapping and pynput name matcher
    from run_recon_kamikaze import _WIN32_VK_MAP, _match_engage_key_name

    assert _WIN32_VK_MAP["alt"] == 0x12
    assert _WIN32_VK_MAP["alt_l"] == 0xA4
    assert _WIN32_VK_MAP["alt_r"] == 0xA5
    assert _match_engage_key_name("alt_l", "alt") is True
    assert _match_engage_key_name("alt_r", "alt") is True
    assert _match_engage_key_name("alt_gr", "alt") is True
    assert _match_engage_key_name("f6", "alt") is False
    assert _match_engage_key_name("f6", "f6") is True
    assert _match_engage_key_name("alt_l", "f6") is False


def test_pointlock_compact_box_cap_and_hijack_guard() -> None:
    """Verify Point-Lock keeps compact box under scene_scale growth and blocks loose YOLO hijacks."""
    from run_recon_kamikaze import _filter_yolo_reanchor_candidates
    from src.control.visual_tracker import VisualTargetTracker

    # 1. Repeated scene_scale=1.10 cannot bloat a Point-Lock box past 0.14w x 0.18h on 640x360
    rng = np.random.default_rng(11)
    fr = np.full((360, 640, 3), 160, dtype=np.uint8)
    patch = rng.integers(25, 95, size=(28, 36, 3), dtype=np.uint8)
    fr[166:194, 302:338] = patch

    trk = VisualTargetTracker()
    det0 = trk.anchor_crosshair(fr, zone="outdoor", snap_to_target=False)
    assert det0 is not None
    cur = det0
    for _ in range(15):
        nxt = trk.update(fr, dt=0.05, scene_scale=1.10)
        assert nxt is not None
        cur = nxt
        bw = cur["bbox"][2] - cur["bbox"][0]
        bh = cur["bbox"][3] - cur["bbox"][1]
        assert bw <= 640.0 * 0.14 + 0.5
        assert bh <= 360.0 * 0.18 + 0.5

    # 2. Point-Lock hijack guard blocks side high-conf window (35px) & low-conf soldier (10px), allows centered >=0.55
    pt_bbox = (280.0, 150.0, 360.0, 210.0)  # center=(320, 180)
    side_window = {
        "bbox": (335.0, 160.0, 375.0, 200.0),
        "center": (355.0, 180.0),  # 35px offset
        "confidence": 0.75,
        "class_name": "window_opening",
    }
    weak_soldier = {
        "bbox": (315.0, 170.0, 345.0, 190.0),
        "center": (330.0, 180.0),  # 10px offset, low conf
        "confidence": 0.45,
        "class_name": "soldier",
    }
    strong_centered = {
        "bbox": (306.0, 162.0, 342.0, 198.0),
        "center": (324.0, 180.0),  # 4px offset, conf >= 0.55
        "confidence": 0.62,
        "class_name": "soldier",
    }

    assert _filter_yolo_reanchor_candidates([side_window, weak_soldier], pt_bbox, is_point_lock=True) == []
    kept = _filter_yolo_reanchor_candidates(
        [side_window, weak_soldier, strong_centered], pt_bbox, is_point_lock=True
    )
    assert len(kept) == 1 and kept[0]["class_name"] == "soldier" and kept[0]["confidence"] == 0.62


def test_indoor_zero_snap_and_autonomous_mission_controller(tmp_path: Path) -> None:
    """Verify exact crosshair lock for indoor windows, roof-hop W cap, and Recon->Kamikaze auto-mission."""
    import json
    import pytest
    from src.control.autonomous_mission import AutonomousMissionController, load_next_mission_directive
    from src.control.visual_tracker import VisualTargetTracker

    # 1. Indoor anchor_crosshair disables salience snap so adjacent roof shadow/windows never pull lock off center
    fr_win = np.full((360, 640, 3), 145, dtype=np.uint8)
    fr_win[158:170, 310:334] = 20  # Strong dark shadow just 14px above exact crosshair (320, 180)
    trk_in = VisualTargetTracker()
    det_in = trk_in.anchor_crosshair(fr_win, zone="indoor")
    assert det_in is not None
    assert abs(det_in["center"][0] - 320.0) < 0.01
    assert abs(det_in["center"][1] - 180.0) < 0.01

    # Roof-hop cap keeps upward auto-W <= 0.92 even on ey = -0.50
    assert KamikazeHomingController.compute_w_pwm_duty(-0.50, -0.20, base_duty=0.85, max_duty=0.92) == pytest.approx(0.92)

    # 2. Load recon_targets.json and prioritize outdoor pending target with signed bearing offset
    plan_file = tmp_path / "recon_targets.json"
    plan_file.write_text(
        json.dumps(
            {
                "strike_queue": [
                    {
                        "target_id": 7,
                        "class_name": "soldier",
                        "zone": "outdoor",
                        "world_x": 350.0,
                        "world_y": 500.0,
                        "confirmed": True,
                        "status": "pending",
                    },
                    {
                        "target_id": 8,
                        "class_name": "window_opening",
                        "zone": "indoor",
                        "world_x": 300.0,
                        "world_y": 520.0,
                        "confirmed": True,
                        "status": "pending",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    directive = load_next_mission_directive(plan_file, spawn_point=(152.0, 593.0), spawn_heading_deg=45.0)
    assert directive is not None
    assert directive.target_id == 7 and directive.zone == "outdoor" and directive.class_name == "soldier"
    assert -45.0 <= directive.bearing_offset_deg <= 45.0 and directive.bearing_offset_deg > 10.0

    # 3. AutonomousMissionController phases (turn -> cruise -> search) & YOLO confirmation
    ctrl = AutonomousMissionController(
        bearing_offset_deg=18.0,
        preferred_zone="outdoor",
        auto_lock_conf=0.35,
        instant_lock_conf=0.48,
        min_confirm_hits=2,
        cruise_throttle=0.78,
        yaw_rate_dps=18.0,  # turn_duration_s = 1.0s
    )
    step1 = ctrl.compute_transit_action(dt=0.5, roll_deg=0.0, roll_rate_dps=0.0)
    assert step1.phase == "turn" and step1.yaw > 0.0 and step1.up == pytest.approx(0.78)
    step2 = ctrl.compute_transit_action(dt=1.0, roll_deg=10.0, roll_rate_dps=0.0)
    assert step2.phase == "cruise" and step2.yaw == 0.0 and step2.right < 0.0
    step3 = ctrl.compute_transit_action(dt=5.5, roll_deg=0.0, roll_rate_dps=0.0)
    assert step3.phase == "search"

    low_det = {"bbox": (300.0, 160.0, 340.0, 200.0), "center": (320.0, 180.0), "confidence": 0.20, "class_name": "soldier", "zone": "outdoor"}
    edge_det = {"bbox": (5.0, 160.0, 35.0, 200.0), "center": (20.0, 180.0), "confidence": 0.80, "class_name": "vehicle", "zone": "outdoor"}
    assert ctrl.evaluate_yolo_autolock([low_det, edge_det], frame_size=(640, 360)) is None
    assert ctrl.strike_locked is False

    med_det = {"bbox": (305.0, 165.0, 335.0, 195.0), "center": (320.0, 180.0), "confidence": 0.38, "class_name": "vehicle", "zone": "outdoor"}
    assert ctrl.evaluate_yolo_autolock([med_det], frame_size=(640, 360)) is None
    assert ctrl.strike_locked is False
    locked = ctrl.evaluate_yolo_autolock([med_det], frame_size=(640, 360))
    assert locked is not None and locked["class_name"] == "vehicle" and ctrl.strike_locked is True

    ctrl.reset()
    assert ctrl.strike_locked is False
    high_det = {"bbox": (305.0, 165.0, 335.0, 195.0), "center": (320.0, 180.0), "confidence": 0.55, "class_name": "window_opening", "zone": "indoor"}
    instant = ctrl.evaluate_yolo_autolock([high_det], frame_size=(640, 360))
    assert instant is not None and instant["class_name"] == "window_opening" and ctrl.strike_locked is True

    # 4. Visual horizon estimator + spawn nose-down pitch control
    from src.control.autonomous_mission import estimate_horizon_y_norm

    spawn_fr = np.zeros((360, 640, 3), dtype=np.uint8)
    spawn_fr[:306, :] = (170, 195, 220)  # Top 85% sky
    spawn_fr[306:, :] = (70, 65, 60)     # Bottom 15% dark ground
    hz_spawn = estimate_horizon_y_norm(spawn_fr)
    assert hz_spawn is not None and hz_spawn >= 0.78

    cruise_fr = np.zeros((360, 640, 3), dtype=np.uint8)
    cruise_fr[:180, :] = (170, 195, 220)
    cruise_fr[180:, :] = (70, 65, 60)
    hz_cruise = estimate_horizon_y_norm(cruise_fr)
    assert hz_cruise is not None and 0.45 <= hz_cruise <= 0.55

    ctrl.reset()
    s_spawn = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.87)
    assert s_spawn.forward < -0.35 and s_spawn.up < 0.75
    s_level = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.60)
    assert s_level.forward == 0.0 and s_level.up == pytest.approx(0.78)
    s_steep = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.22)
    assert s_steep.forward > 0.25


def test_district_cascade_pitch_budget_and_recon_addressing(tmp_path: Path) -> None:
    """Verify 4-district coarse-to-fine cascade (>=50% switch), pitch budget cap, and Recon addressing."""
    import pytest
    from src.control.autonomous_mission import (
        AutonomousMissionController,
        compute_target_district_address,
        load_next_mission_directive,
    )
    from src.detection.kamikaze_dataset import PORT_DISTRICT_CLASSES
    from src.swarm.mission_coordinator import ReconKamikazeCoordinator

    assert len(PORT_DISTRICT_CLASSES) == 4

    # 1. Compute district (u, v) address + nearest landmark anchor from Recon detections
    dist_dets = [
        {"bbox": (100.0, 120.0, 300.0, 240.0), "center": (200.0, 180.0), "confidence": 0.9, "class_name": "district_3_fuel"}
    ]
    obj_dets = [
        {"bbox": (235.0, 150.0, 265.0, 175.0), "center": (250.0, 162.5), "confidence": 0.7, "class_name": "vehicle"}
    ]
    addr = compute_target_district_address((250.0, 168.0), dist_dets, object_dets=obj_dets)
    assert addr is not None
    assert addr["district_name"] == "district_3_fuel"
    assert addr["district_rel_xy"] == pytest.approx((0.75, 0.40), abs=1e-3)
    assert addr["anchor_class"] == "vehicle"

    # 2. Coordinator stores district address into recon_targets.json and load_next_mission_directive restores it
    coord = ReconKamikazeCoordinator(min_confirm_frames=1)
    coord.register_detections(
        [
            {
                "bbox": (244.0, 160.0, 256.0, 176.0),
                "center": (250.0, 168.0),
                "confidence": 0.85,
                "class_name": "soldier",
                "zone": "outdoor",
                "district_name": addr["district_name"],
                "district_rel_xy": addr["district_rel_xy"],
                "anchor_class": addr["anchor_class"],
            }
        ],
        frame_size=(640, 360),
        drone_x=152.0,
        drone_y=593.0,
        heading_deg=45.0,
    )
    plan_path = coord.save_mission_plan(tmp_path / "recon_targets.json")
    directive = load_next_mission_directive(plan_path, spawn_point=(152.0, 593.0), spawn_heading_deg=45.0)
    assert directive is not None
    assert directive.district_name == "district_3_fuel"
    assert directive.rel_xy == pytest.approx((0.75, 0.40), abs=1e-3)
    assert directive.anchor_class == "vehicle"

    # 3. Stage switching: district guidance aims at (u, v) when <50%, switches to detail at >=50%
    ctrl = AutonomousMissionController(
        target_district="district_3_fuel",
        district_rel_xy=(0.75, 0.40),
        district_switch_frac=0.50,
        max_transit_pitch_down=0.35,
    )
    assert ctrl.stage == "district" and ctrl.district_reached is False

    far_dist = [{"bbox": (200.0, 130.0, 400.0, 230.0), "center": (300.0, 180.0), "confidence": 0.85, "class_name": "district_3_fuel"}]
    guide = ctrl.evaluate_district_guidance(far_dist, frame_size=(640, 360))
    assert guide is not None
    assert guide["center"] == pytest.approx((350.0, 170.0))
    assert ctrl.stage == "district"

    near_dist = [{"bbox": (120.0, 80.0, 460.0, 280.0), "center": (290.0, 180.0), "confidence": 0.88, "class_name": "district_3_fuel"}]  # 340/640 = 53%
    switched = ctrl.evaluate_district_guidance(near_dist, frame_size=(640, 360))
    assert switched is None
    assert ctrl.district_reached is True and ctrl.stage == "detail"

    # 4. Bounded cumulative pitch prevents endless nose-down flipping into water
    ctrl.reset()
    assert ctrl.stage == "district"
    fwds = [ctrl.compute_transit_action(dt=0.10, roll_deg=0.0, horizon_y_norm=0.87).forward for _ in range(12)]
    assert fwds[0] < -0.35 and fwds[-1] == 0.0


def test_recon_district_address_attachment_and_rgb_guard(tmp_path: Path) -> None:
    """Verify Recon RGB chroma guard and automatic district address roundtrip into recon_targets.json."""
    import numpy as np
    import pytest
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import load_next_mission_directive
    from src.swarm.mission_coordinator import ReconKamikazeCoordinator

    gray_2d = np.full((64, 64), 120, dtype=np.uint8)
    gray_3ch = np.stack([gray_2d, gray_2d, gray_2d], axis=2)
    rgb_color = gray_3ch.copy()
    rgb_color[:, :, 0] = 200
    rgb_color[:, :, 2] = 60

    assert rrk._is_rgb_color_frame(gray_2d) is False
    assert rrk._is_rgb_color_frame(gray_3ch) is False
    assert rrk._is_rgb_color_frame(rgb_color) is True

    raw_dets = [
        {"bbox": (244.0, 160.0, 256.0, 176.0), "center": (250.0, 168.0), "confidence": 0.85, "class_name": "soldier", "zone": "outdoor"}
    ]
    noop = rrk._attach_recon_district_addresses(raw_dets, [])
    assert len(noop) == 1 and "district_name" not in noop[0]

    dist_dets = [
        {"bbox": (100.0, 120.0, 300.0, 240.0), "center": (200.0, 180.0), "confidence": 0.9, "class_name": "district_3_fuel"}
    ]
    obj_dets = [
        {"bbox": (235.0, 150.0, 265.0, 175.0), "center": (250.0, 162.5), "confidence": 0.7, "class_name": "vehicle"}
    ]
    enriched = rrk._attach_recon_district_addresses(raw_dets, dist_dets, object_dets=obj_dets)
    assert len(enriched) == 1
    assert enriched[0]["district_name"] == "district_3_fuel"
    assert enriched[0]["district_rel_xy"] == pytest.approx((0.75, 0.40), abs=1e-3)
    assert enriched[0]["anchor_class"] == "vehicle"

    coord = ReconKamikazeCoordinator(min_confirm_frames=1)
    coord.register_detections(
        enriched,
        frame_size=(640, 360),
        drone_x=152.0,
        drone_y=593.0,
        heading_deg=45.0,
    )
    plan_path = coord.save_mission_plan(tmp_path / "recon_targets.json")
    directive = load_next_mission_directive(plan_path, spawn_point=(152.0, 593.0), spawn_heading_deg=45.0)
    assert directive is not None
    assert directive.district_name == "district_3_fuel"
    assert directive.rel_xy == pytest.approx((0.75, 0.40), abs=1e-3)
    assert directive.anchor_class == "vehicle"

    assert rrk._format_recon_districts(dist_dets) == "D3(90%)"

    from src.detection.thermal_detector import render_thermal_recon_hud

    dist_hud_dets = [
        {
            "bbox": (100.0, 120.0, 300.0, 240.0),
            "center": (200.0, 180.0),
            "confidence": 0.9,
            "class_name": "district_3_fuel",
            "zone": "outdoor",
            "detector_source": "district_yolo",
        }
    ]
    hud_frame = np.zeros((360, 640, 3), dtype=np.uint8)
    hud_img = render_thermal_recon_hud(hud_frame, dist_hud_dets, steering_hint="Районы: D3(90%)")
    assert hud_img.shape == (360, 640, 3)
    assert hud_img.dtype == np.uint8


def test_horizon_dim_blue_sky_and_neighbor_district_seeking() -> None:
    """Verify dim blue sky horizon detection, outside-box rel clamping, and neighbor-district seeking."""
    import numpy as np
    import pytest
    from src.control.autonomous_mission import (
        AutonomousMissionController,
        compute_target_district_address,
        estimate_horizon_y_norm,
    )

    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    split_y = int(0.85 * 360)
    frame[:split_y, :] = (117, 139, 184)
    frame[split_y:, :] = (145, 132, 108)
    hz = estimate_horizon_y_norm(frame)
    assert hz is not None and hz >= 0.75

    d3_only = [
        {"bbox": (260.0, 140.0, 380.0, 220.0), "center": (320.0, 180.0), "confidence": 0.45, "class_name": "district_3_fuel"}
    ]
    ctrl_east = AutonomousMissionController(target_district="district_4_village")
    seek_east = ctrl_east.evaluate_district_guidance(d3_only, frame_size=(640, 360))
    assert seek_east is not None
    assert seek_east["center"][0] > 0.65 * 640.0
    assert seek_east["class_name"] == "seek_district_4_village"
    assert ctrl_east.stage == "district" and ctrl_east.district_reached is False

    ctrl_west = AutonomousMissionController(target_district="district_1_west_pier")
    seek_west = ctrl_west.evaluate_district_guidance(d3_only, frame_size=(640, 360))
    assert seek_west is not None
    assert seek_west["center"][0] < 0.35 * 640.0
    assert seek_west["class_name"] == "seek_district_1_west_pier"
    assert ctrl_west.stage == "district" and ctrl_west.district_reached is False

    outside_addr = compute_target_district_address((630.0, 350.0), d3_only)
    assert outside_addr is not None
    assert outside_addr["district_rel_xy"] == pytest.approx((0.80, 0.80), abs=1e-3)


def test_district_cruise_keeps_airborne_throttle_and_gentle_steering() -> None:
    """Verify district cruise keeps W >= 0.70, ignores vertical ey dives, and filters weak neighbors."""
    import pytest
    from src.control.autonomous_mission import AutonomousMissionController

    ctrl = AutonomousMissionController(target_district="district_4_village", cruise_throttle=0.80)
    low_dist = {
        "bbox": (380.0, 270.0, 490.0, 330.0),
        "center": (435.0, 300.0),
        "confidence": 0.50,
        "class_name": "district_4_village",
    }

    s_spawn = ctrl.compute_district_cruise_action(
        low_dist, frame_size=(640, 360), dt=0.05, roll_deg=0.0, roll_rate_dps=0.0, horizon_y_norm=0.85
    )
    assert s_spawn.phase == "district"
    assert s_spawn.up >= 0.70
    assert 0.0 < s_spawn.yaw <= 0.42
    assert -0.45 <= s_spawn.forward < 0.0

    s_level = ctrl.compute_district_cruise_action(
        low_dist, frame_size=(640, 360), dt=0.05, roll_deg=0.0, roll_rate_dps=0.0, horizon_y_norm=0.60
    )
    assert s_level.forward == 0.0
    assert s_level.up == pytest.approx(0.80)

    weak_neighbor = [
        {"bbox": (260.0, 140.0, 380.0, 220.0), "center": (320.0, 180.0), "confidence": 0.30, "class_name": "district_3_fuel"}
    ]
    assert ctrl.evaluate_district_guidance(weak_neighbor, frame_size=(640, 360)) is None


def test_forward_pitch_budget_and_bottom_edge_district_switch_guard() -> None:
    """Verify sustained forward pitch budget toward hz=0.48 and bottom-edge/streak district switch guards."""
    from src.control.autonomous_mission import AutonomousMissionController

    ctrl = AutonomousMissionController(target_horizon_y=0.48, target_district="district_4_village")
    fwds = [ctrl.compute_transit_action(dt=0.025, roll_deg=0.0, horizon_y_norm=0.85).forward for _ in range(30)]
    assert all(f < -0.35 for f in fwds)
    assert ctrl.compute_transit_action(dt=0.025, roll_deg=0.0, horizon_y_norm=0.48).forward == 0.0

    bottom_grass = [
        {"bbox": (100.0, 310.0, 500.0, 360.0), "center": (300.0, 335.0), "confidence": 0.45, "class_name": "district_4_village"}
    ]
    assert ctrl.evaluate_district_guidance(bottom_grass, frame_size=(640, 360)) is None
    assert ctrl.district_reached is False

    low_wide = [
        {"bbox": (100.0, 260.0, 500.0, 350.0), "center": (300.0, 305.0), "confidence": 0.45, "class_name": "district_4_village"}
    ]
    g_bot = ctrl.evaluate_district_guidance(low_wide, frame_size=(640, 360))
    assert g_bot is not None
    assert ctrl.district_reached is False

    med_valid = [
        {"bbox": (120.0, 100.0, 480.0, 260.0), "center": (300.0, 180.0), "confidence": 0.45, "class_name": "district_4_village"}
    ]
    g_first = ctrl.evaluate_district_guidance(med_valid, frame_size=(640, 360))
    assert g_first is not None and ctrl.district_reached is False
    g_second = ctrl.evaluate_district_guidance(med_valid, frame_size=(640, 360))
    assert g_second is None and ctrl.district_reached is True


def test_climb_phase_sand_horizon_rejection_and_relative_neighbor_seek() -> None:
    """Verify sand horizon rejection, initial climb-then-focus phase, level-wing cruise, and relative seek."""
    import numpy as np
    from src.control.autonomous_mission import AutonomousMissionController, estimate_horizon_y_norm

    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    frame[:180, :] = (167, 186, 220)  # Top 50% blue sky
    frame[180:, :] = (192, 185, 188)  # Bottom 50% bright tan sand
    hz = estimate_horizon_y_norm(frame)
    assert hz is not None and 0.45 <= hz <= 0.56

    ctrl = AutonomousMissionController(
        bearing_offset_deg=18.0,
        target_district="district_4_village",
        climb_duration_s=1.8,
        target_horizon_y=0.48,
    )
    assert ctrl.is_climbing is True and ctrl.turn_sign == 0.0
    step_c = ctrl.compute_transit_action(dt=0.3, roll_deg=0.0, horizon_y_norm=0.84)
    assert step_c.phase == "climb" and step_c.yaw == 0.0 and step_c.up >= 0.84
    d3_far_left = [
        {"bbox": (60.0, 140.0, 160.0, 220.0), "center": (110.0, 180.0), "confidence": 0.50, "class_name": "district_3_fuel"}
    ]
    assert ctrl.evaluate_district_guidance(d3_far_left, frame_size=(640, 360)) is None

    for _ in range(5):
        ctrl.compute_transit_action(dt=0.3, roll_deg=0.0, horizon_y_norm=0.62)
    assert ctrl.is_climbing is False
    seek_back_left = ctrl.evaluate_district_guidance(d3_far_left, frame_size=(640, 360))
    assert seek_back_left is not None and seek_back_left["class_name"] == "seek_district_4_village"
    assert seek_back_left["center"][0] < 320.0

    cruise = ctrl.compute_district_cruise_action(
        {"bbox": (400.0, 140.0, 480.0, 220.0), "center": (440.0, 180.0), "confidence": 0.60, "class_name": "district_4_village"},
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        roll_rate_dps=0.0,
        horizon_y_norm=0.50,
    )
    assert cruise.right == 0.0
    assert abs(cruise.yaw) <= 0.35

    # Specular cyan ocean (R=103,G=146,B=169) below brighter upper sky (R=162,G=183,B=214) must not inflate hz
    sea_fr = np.zeros((360, 640, 3), dtype=np.uint8)
    sea_fr[:135, :] = (162, 183, 214)
    sea_fr[135:, :] = (103, 146, 169)
    hz_sea = estimate_horizon_y_norm(sea_fr)
    assert hz_sea is not None and 0.32 <= hz_sea <= 0.42

    # When real pier is high above crosshair (ey=-0.30) even with noisy high hz, pull UP and never drop throttle
    low_nose_step = ctrl.compute_district_cruise_action(
        {"bbox": (275.0, 120.0, 338.0, 136.0), "center": (306.0, 126.0), "confidence": 0.60, "class_name": "district_1_west_pier"},
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        horizon_y_norm=0.88,
    )
    assert low_nose_step.up >= 0.84
    assert low_nose_step.forward > 0.0


def test_detail_descent_and_building_approach_before_strike_lock() -> None:
    """Verify detail street descent, building approach guidance without strike lock, and widened autolock."""
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import AutonomousMissionController

    ctrl = AutonomousMissionController(target_district="district_4_village")
    near_dist = [
        {"bbox": (120.0, 80.0, 480.0, 260.0), "center": (300.0, 170.0), "confidence": 0.75, "class_name": "district_4_village"}
    ]
    assert ctrl.evaluate_district_guidance(near_dist, frame_size=(640, 360)) is None
    assert ctrl.district_reached is True and ctrl.stage == "detail"

    step_det = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.50)
    assert step_det.phase == "detail_approach"
    assert step_det.yaw == 0.0
    assert step_det.up <= 0.72
    assert step_det.forward < 0.0

    bldg_dets = [
        {"bbox": (257.0, 141.0, 333.0, 196.0), "center": (295.0, 168.5), "confidence": 0.64, "class_name": "building", "zone": "outdoor"}
    ]
    assert rrk._select_kamikaze_rgb_homing_targets(bldg_dets, 640, 360, has_policy=False) == []
    assert rrk._select_kamikaze_rgb_homing_targets(bldg_dets, 640, 360, has_policy=True) == []

    guide = ctrl.evaluate_detail_building_guide(bldg_dets, frame_size=(640, 360))
    assert guide is not None
    assert guide["class_name"] == "approach_building"
    assert guide["detector_source"] == "detail_building"
    assert ctrl.strike_locked is False

    low_soldier = [
        {"bbox": (300.0, 295.0, 330.0, 325.0), "center": (315.0, 310.0), "confidence": 0.43, "class_name": "soldier", "zone": "outdoor"}
    ]
    locked = ctrl.evaluate_yolo_autolock(low_soldier, frame_size=(640, 360))
    assert locked is not None and locked["class_name"] == "soldier"
    assert ctrl.strike_locked is True


def test_outdoor_soldier_autolock_filter_and_detail_speed_brake() -> None:
    """Verify outdoor soldier mode rejects windows/weak vehicles, fast-locks soldiers, and brakes steep dive speed."""
    from src.control.autonomous_mission import AutonomousMissionController

    ctrl = AutonomousMissionController(
        preferred_zone="outdoor",
        target_class="soldier",
        auto_lock_conf=0.28,
        target_district="district_4_village",
    )
    near_dist = [
        {"bbox": (120.0, 80.0, 480.0, 260.0), "center": (300.0, 170.0), "confidence": 0.75, "class_name": "district_4_village"}
    ]
    assert ctrl.evaluate_district_guidance(near_dist, frame_size=(640, 360)) is None
    assert ctrl.district_reached is True

    brake_step = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.30)
    assert brake_step.forward > 0.0
    assert brake_step.up <= 0.68

    win_and_weak_veh = [
        {"bbox": (300.0, 160.0, 340.0, 200.0), "center": (320.0, 180.0), "confidence": 0.57, "class_name": "window_opening", "zone": "indoor"},
        {"bbox": (300.0, 160.0, 340.0, 200.0), "center": (320.0, 180.0), "confidence": 0.35, "class_name": "vehicle", "zone": "outdoor"},
    ]
    assert ctrl.evaluate_yolo_autolock(win_and_weak_veh, frame_size=(640, 360)) is None
    assert ctrl.strike_locked is False

    strong_veh = [
        {"bbox": (300.0, 160.0, 340.0, 200.0), "center": (320.0, 180.0), "confidence": 0.62, "class_name": "vehicle", "zone": "outdoor"}
    ]
    veh_lock = ctrl.evaluate_yolo_autolock(strong_veh, frame_size=(640, 360))
    assert veh_lock is not None and veh_lock["class_name"] == "vehicle" and ctrl.strike_locked is True

    ctrl.reset()
    sol = [
        {"bbox": (305.0, 165.0, 330.0, 195.0), "center": (317.5, 180.0), "confidence": 0.39, "class_name": "soldier", "zone": "outdoor"}
    ]
    sol_lock = ctrl.evaluate_yolo_autolock(sol, frame_size=(640, 360))
    assert sol_lock is not None and sol_lock["class_name"] == "soldier" and ctrl.strike_locked is True

    # Verify saturated transit pitch resets on entering detail stage and approach_building dives onto low targets.
    ctrl_sat = AutonomousMissionController(
        target_district="district_1_west_pier",
        target_horizon_y=0.48,
        climb_duration_s=1.8,
        min_district_switch_s=4.0,
    )
    near_pier = [
        {"bbox": (120.0, 80.0, 480.0, 260.0), "center": (300.0, 170.0), "confidence": 0.75, "class_name": "district_1_west_pier"}
    ]
    for _ in range(30):
        ctrl_sat.compute_transit_action(dt=0.1, roll_deg=0.0, horizon_y_norm=0.85)
    assert ctrl_sat.elapsed_s < 4.0
    early_pier = ctrl_sat.evaluate_district_guidance(near_pier, frame_size=(640, 360))
    assert early_pier is not None and early_pier["class_name"] == "district_1_west_pier" and ctrl_sat.district_reached is False
    for _ in range(15):
        ctrl_sat.compute_transit_action(dt=0.1, roll_deg=0.0, horizon_y_norm=0.58)
    assert ctrl_sat.elapsed_s >= 4.0
    assert ctrl_sat.evaluate_district_guidance(near_pier, frame_size=(640, 360)) is None
    assert ctrl_sat.district_reached is True
    bldg_low = ctrl_sat.compute_district_cruise_action(
        {"bbox": (260.0, 230.0, 380.0, 310.0), "center": (320.0, 270.0), "confidence": 0.70, "class_name": "approach_building"},
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        horizon_y_norm=0.43,
        target_hy=0.43,
        cruise_up_override=0.66,
    )
    assert bldg_low.forward < 0.0
    bldg_above = ctrl_sat.compute_district_cruise_action(
        {"bbox": (268.0, 115.0, 298.0, 163.0), "center": (283.0, 139.0), "confidence": 0.79, "class_name": "approach_building"},
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        horizon_y_norm=0.47,
        target_hy=0.43,
        cruise_up_override=0.66,
    )
    assert bldg_above.up >= 0.84
    assert bldg_above.forward > 0.0


def test_kamikaze_target_console_telemetry_and_switch_logging() -> None:
    """Verify target coordinates, distance estimate, lock status, and switch detection logs."""
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import AutonomousMissionController

    assert rrk.estimate_target_distance_m("boat", 36.0, 360) == 31.4
    assert rrk.estimate_target_distance_m("soldier", None, 360) is None

    ctrl = AutonomousMissionController(target_district="district_1_west_pier")
    bldg_tgt = {"bbox": (260.0, 140.0, 320.0, 200.0), "center": (290.0, 170.0), "confidence": 0.72, "class_name": "approach_building"}
    lbl_b = rrk.resolve_kamikaze_lock_status(homing_state="detail_building", track_src="detail_building", auto_mission=ctrl, target=bldg_tgt)
    assert lbl_b == "НАВОДКА(building)"
    txt_b, sig_b = rrk.format_target_console_telemetry(bldg_tgt, frame_w=640, frame_h=360, lock_status=lbl_b)
    assert "xy=(290,170)" in txt_b and "dist=~38m(h=60px)" in txt_b and "lock=НАВОДКА(building)" in txt_b
    sig, msg1 = rrk.track_target_switch_event(None, sig_b, txt_b)
    assert msg1 is not None and "ВЫБРАНА ЦЕЛЬ" in msg1

    # Brief missing frames keep previous target signature without spamming
    sig, msg_empty = rrk.track_target_switch_event(sig, None, "tgt=searching")
    assert sig == sig_b and msg_empty is None

    # Switching from building guide to locked boat or soldier logs СМЕНА immediately
    ctrl._strike_locked = True
    boat_tgt = {"bbox": (300.0, 160.0, 360.0, 200.0), "center": (330.0, 180.0), "confidence": 0.78, "class_name": "boat"}
    lbl_lock = rrk.resolve_kamikaze_lock_status(homing_state="locked", track_src="auto_yolo", auto_mission=ctrl, target=boat_tgt)
    assert lbl_lock == "ЗАХВАТ(auto_yolo)"
    txt_boat, sig_boat = rrk.format_target_console_telemetry(boat_tgt, frame_w=640, frame_h=360, lock_status=lbl_lock, tti_s=2.4)
    assert "xy=(330,180)" in txt_boat and "TTI=2.4s" in txt_boat and "lock=ЗАХВАТ(auto_yolo)" in txt_boat
    sig, msg2 = rrk.track_target_switch_event(sig, sig_boat, txt_boat)
    assert msg2 is not None and "СМЕНА:" in msg2 and "boat(78%)" in msg2

    # Same-class spatial jump >= 75 px also flags a switch
    boat2 = {"bbox": (450.0, 160.0, 510.0, 200.0), "center": (480.0, 180.0), "confidence": 0.65, "class_name": "boat"}
    txt_boat2, sig_boat2 = rrk.format_target_console_telemetry(boat2, frame_w=640, frame_h=360, lock_status=lbl_lock)
    _, msg3 = rrk.track_target_switch_event(sig, sig_boat2, txt_boat2)
    assert msg3 is not None and "СМЕНА:" in msg3


def test_detail_building_hysteresis_and_soldier_over_boat_priority() -> None:
    """Verify approach_building keeps anchor continuity across flickers and soldier beats boat in autolock."""
    from src.control.autonomous_mission import AutonomousMissionController

    ctrl = AutonomousMissionController(
        preferred_zone="outdoor",
        target_class="soldier",
        auto_lock_conf=0.28,
        target_district=None,
    )
    b1 = {"bbox": (230.0, 150.0, 270.0, 190.0), "center": (250.0, 170.0), "confidence": 0.50, "class_name": "building"}
    b2_far = {"bbox": (420.0, 150.0, 480.0, 210.0), "center": (450.0, 180.0), "confidence": 0.55, "class_name": "building"}
    g1 = ctrl.evaluate_detail_building_guide([b1], frame_size=(640, 360))
    assert g1 is not None and abs(g1["center"][0] - 250.0) < 1e-3

    # Slightly higher conf far crane at x=450 should not pull lock off active anchor at x=250
    g2 = ctrl.evaluate_detail_building_guide([b1, b2_far], frame_size=(640, 360))
    assert g2 is not None and abs(g2["center"][0] - 250.0) < 1e-3

    # Brief 0.3s empty frame holds last building guide instead of dropping into yaw search
    ctrl.elapsed_s += 0.3
    g_hold = ctrl.evaluate_detail_building_guide([], frame_size=(640, 360))
    assert g_hold is not None and abs(g_hold["center"][0] - 250.0) < 1e-3

    # Soldier (0.40) beats high-confidence boat (0.78); without soldier, boat locks cleanly
    both = [
        {"bbox": (280.0, 160.0, 370.0, 210.0), "center": (325.0, 185.0), "confidence": 0.78, "class_name": "boat", "zone": "outdoor"},
        {"bbox": (310.0, 165.0, 330.0, 195.0), "center": (320.0, 180.0), "confidence": 0.40, "class_name": "soldier", "zone": "outdoor"},
    ]
    lk_sol = ctrl.evaluate_yolo_autolock(both, frame_size=(640, 360))
    assert lk_sol is not None and lk_sol["class_name"] == "soldier"

    ctrl.reset()
    boat_only = [both[0]]
    lk_boat = ctrl.evaluate_yolo_autolock(boat_only, frame_size=(640, 360))
    assert lk_boat is not None and lk_boat["class_name"] == "boat" and ctrl.strike_locked is True

    # Pier district_2_harbor switches to detail at cov=0.35 (near pier) and weak boat ripples (<0.42) are rejected
    ctrl_d2 = AutonomousMissionController(
        preferred_zone="outdoor",
        target_class="soldier",
        auto_lock_conf=0.28,
        target_district="district_2_harbor",
        min_district_switch_s=4.0,
    )
    ctrl_d2.elapsed_s = 10.0
    pier_cov35 = [
        {"bbox": (210.0, 223.0, 422.0, 349.0), "center": (316.0, 286.0), "confidence": 0.56, "class_name": "district_2_harbor"}
    ]
    assert ctrl_d2.evaluate_district_guidance(pier_cov35, frame_size=(640, 360)) is not None
    assert ctrl_d2.evaluate_district_guidance(pier_cov35, frame_size=(640, 360)) is None
    assert ctrl_d2.district_reached is True and ctrl_d2.stage == "detail"

    weak_wave_boat = [
        {"bbox": (290.0, 210.0, 350.0, 260.0), "center": (320.0, 235.0), "confidence": 0.34, "class_name": "boat", "zone": "outdoor"}
    ]
    assert ctrl_d2.evaluate_yolo_autolock(weak_wave_boat, frame_size=(640, 360)) is None
    assert ctrl_d2.strike_locked is False

    # District hold bridges 1.8s dropout before falling back to neighbor seek, and terminal jump > 65px is blocked
    import run_recon_kamikaze as rrk

    ctrl_hold = AutonomousMissionController(target_district="district_2_harbor", min_district_switch_s=4.0)
    ctrl_hold.elapsed_s = 10.0
    d2_far = [{"bbox": (290.0, 190.0, 350.0, 230.0), "center": (320.0, 210.0), "confidence": 0.50, "class_name": "district_2_harbor"}]
    d3_right = [{"bbox": (460.0, 220.0, 580.0, 300.0), "center": (520.0, 260.0), "confidence": 0.80, "class_name": "district_3_fuel"}]
    assert ctrl_hold.evaluate_district_guidance(d2_far, frame_size=(640, 360))["class_name"] == "district_2_harbor"
    ctrl_hold.elapsed_s = 11.8
    held_d2 = ctrl_hold.evaluate_district_guidance(d3_right, frame_size=(640, 360))
    assert held_d2 is not None and held_d2["class_name"] == "district_2_harbor"

    term_bbox = (294.0, 84.0, 454.0, 246.0)
    side_edge_boat = [{"bbox": (376.0, 222.0, 436.0, 302.0), "center": (406.0, 262.0), "confidence": 0.47, "class_name": "boat"}]
    assert rrk._filter_yolo_reanchor_candidates(side_edge_boat, term_bbox, is_point_lock=False) == []
    deck_soldier = [{"bbox": (300.0, 140.0, 324.0, 175.0), "center": (312.0, 157.5), "confidence": 0.42, "class_name": "soldier"}]
    assert len(rrk._filter_yolo_reanchor_candidates(deck_soldier, term_bbox, is_point_lock=False)) == 1

    # After 3+ direct pier detections, mid-bay dropout holds straight course (no seek_ yank) and promotes to detail at 10.5s
    ctrl_ho = AutonomousMissionController(
        target_district="district_2_harbor",
        min_district_switch_s=4.0,
        detail_handoff_s=10.5,
    )
    ctrl_ho.elapsed_s = 6.0
    for _ in range(3):
        assert ctrl_ho.evaluate_district_guidance(d2_far, frame_size=(640, 360))["class_name"] == "district_2_harbor"
    ctrl_ho.elapsed_s = 9.0
    # Beyond 2.5s hold with only neighbor d3_right: recent_direct blocks seek_ yank and transit stays straight (yaw=0)
    assert ctrl_ho.evaluate_district_guidance(d3_right, frame_size=(640, 360)) is None
    st_mid = ctrl_ho.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.56)
    assert st_mid.phase == "cruise" and st_mid.yaw == 0.0
    ctrl_ho.elapsed_s = 10.6
    assert ctrl_ho.evaluate_district_guidance(d3_right, frame_size=(640, 360)) is None
    assert ctrl_ho.district_reached is True and ctrl_ho.stage == "detail"


def test_flight_regression_partial_hull_decoy_single_lock_and_takeoff_guard() -> None:
    """Verify close-up partial-box decoy rejection, giant takeoff box filter, and unconditional detail handoff."""
    import numpy as np
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import AutonomousMissionController
    from src.control.visual_tracker import VisualTargetTracker

    # 1. Close-up ship (269x162) rejects overlapping 136x89 partial hull/bridge snap; 108x99 rejects 54x47 decoy
    hull_big = (187.0, 92.0, 456.0, 254.0)
    partial_left = [{"bbox": (201.0, 95.0, 337.0, 184.0), "center": (269.0, 139.5), "confidence": 0.65, "class_name": "boat"}]
    assert rrk._filter_yolo_reanchor_candidates(partial_left, hull_big, is_point_lock=False) == []

    ship_99 = (281.0, 138.0, 389.0, 237.0)
    bg_boat_47 = [{"bbox": (330.0, 177.0, 384.0, 224.0), "center": (357.0, 200.5), "confidence": 0.52, "class_name": "boat"}]
    assert rrk._filter_yolo_reanchor_candidates(bg_boat_47, ship_99, is_point_lock=False) == []

    # 2. Single direct pier lock prevents mid-bay search wobble and hands off to detail at 10.5s
    d2_far = [{"bbox": (207.0, 247.0, 266.0, 258.0), "center": (236.5, 252.5), "confidence": 0.45, "class_name": "district_2_harbor"}]
    d3_right = [{"bbox": (460.0, 220.0, 580.0, 300.0), "center": (520.0, 260.0), "confidence": 0.80, "class_name": "district_3_fuel"}]
    ctrl_1 = AutonomousMissionController(target_district="district_2_harbor", min_district_switch_s=4.0, detail_handoff_s=10.5)
    ctrl_1.elapsed_s = 1.1
    assert ctrl_1.evaluate_district_guidance(d2_far, frame_size=(640, 360))["class_name"] == "district_2_harbor"
    ctrl_1.elapsed_s = 7.8
    assert ctrl_1.evaluate_district_guidance(d3_right, frame_size=(640, 360)) is None
    t_mid = ctrl_1.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.56)
    assert t_mid.phase == "cruise" and t_mid.yaw == 0.0
    ctrl_1.elapsed_s = 10.6
    assert ctrl_1.evaluate_district_guidance(d3_right, frame_size=(640, 360)) is None
    assert ctrl_1.district_reached is True and ctrl_1.stage == "detail"

    # 3. Giant takeoff neighbor box (82% width) is ignored by seek_, and 12.0s unconditional safety handoff triggers detail
    ctrl_0 = AutonomousMissionController(target_district="district_2_harbor", min_district_switch_s=4.0, detail_handoff_s=10.5)
    ctrl_0.elapsed_s = 2.0
    giant_neighbor = [{"bbox": (58.0, 109.0, 586.0, 358.0), "center": (322.0, 233.5), "confidence": 0.84, "class_name": "district_3_fuel"}]
    assert ctrl_0.evaluate_district_guidance(giant_neighbor, frame_size=(640, 360)) is None
    ctrl_0.elapsed_s = 12.1
    assert ctrl_0.evaluate_district_guidance([], frame_size=(640, 360)) is None
    assert ctrl_0.district_reached is True and ctrl_0.stage == "detail"

    # 4. Non-point-lock tracker expands smoothly past 45% frame height (162px on 360p) during close-up approach
    fr0 = np.full((360, 640, 3), 180, dtype=np.uint8)
    fr0[90:270, 210:430] = 60
    fr0[120:240, 260:380] = 120
    trk = VisualTargetTracker(max_unanchored_s=4.5)
    assert trk.anchor(fr0, {"bbox": (210.0, 90.0, 430.0, 270.0), "class_name": "boat", "confidence": 0.75}, point_lock=False)
    res_big = trk.update(fr0, dt=0.03, scene_scale=1.06)
    assert res_big is not None
    assert (res_big["bbox"][3] - res_big["bbox"][1]) > 180.0


def test_harbor_patrol_boat_separation_bounded_tracker_and_water_foe_guard() -> None:
    """Verify patrol boat vs docked ship separation, bounded NCC growth, upper-half water FOE guard, and approach descent."""
    import cv2
    import numpy as np
    import pytest
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import AutonomousMissionController
    from src.control.visual_tracker import VisualRollEstimator, VisualTargetTracker

    # 1. Small patrol boat (35x25) 6px away from large docked ship (110x65) must stay separate; reanchor blocks jump
    patrol_boat = {
        "bbox": (290.0, 210.0, 325.0, 235.0),
        "center": (307.5, 222.5),
        "confidence": 0.54,
        "class": 2,
        "class_name": "boat",
    }
    docked_ship = {
        "bbox": (300.0, 139.0, 410.0, 204.0),
        "center": (355.0, 171.5),
        "confidence": 0.78,
        "class": 2,
        "class_name": "boat",
    }
    separated = rrk._merge_overlapping_kamikaze_boxes([patrol_boat, docked_ship])
    assert len(separated) == 2
    assert rrk._filter_yolo_reanchor_candidates([docked_ship], patrol_boat["bbox"], is_point_lock=False) == []

    # 2. Tracker anchored on 50x36 boat stays bounded by max_bh <= max(0.28*360, 36*1.45) = 100.8 px across 25 steps
    rng = np.random.default_rng(11)
    fr = rng.integers(50, 95, size=(360, 640, 3), dtype=np.uint8)
    cv2.rectangle(fr, (295, 162), (345, 198), (30, 35, 45), -1)
    cv2.rectangle(fr, (310, 168), (330, 186), (220, 220, 210), -1)
    trk = VisualTargetTracker(max_unanchored_s=4.5)
    assert trk.anchor(fr, {"bbox": (295.0, 162.0, 345.0, 198.0), "class_name": "boat", "confidence": 0.65}, point_lock=False)
    last_res = None
    for _ in range(25):
        last_res = trk.update(fr, dt=0.04, scene_scale=1.06)
    assert last_res is not None
    assert (last_res["bbox"][3] - last_res["bbox"][1]) <= 101.8

    # 3. Upper-half-only corners (harbor cranes over featureless ocean) must NOT trigger FOE impact shift
    top_only = np.full((360, 640, 3), 120, dtype=np.uint8)
    for yy in range(55, 130, 18):
        for xx in range(120, 520, 32):
            cv2.rectangle(top_only, (xx, yy), (xx + 10, yy + 8), (220, 210, 190), -1)
    zm = cv2.getRotationMatrix2D((320.0, 95.0), 0.0, 1.06)
    top_zoomed = cv2.warpAffine(top_only, zm, (640, 360), borderMode=cv2.BORDER_REFLECT)
    est = VisualRollEstimator()
    est.update(top_only, dt=0.10)
    m_top = est.update(top_zoomed, dt=0.10)
    assert m_top.foe_norm is None

    # 4. approach_building dropping below center (ey=+0.55) with bright hill horizon=0.35 must pitch DOWN (forward < -0.15)
    ctrl_b = AutonomousMissionController(target_district="district_4_village")
    ctrl_b._district_reached = True
    ctrl_b._detail_entered_elapsed = 10.0
    ctrl_b.elapsed_s = 12.0
    bldg = {"bbox": (300.0, 260.0, 340.0, 300.0), "center": (320.0, 279.0), "confidence": 0.60, "class_name": "approach_building"}
    step_b = ctrl_b.compute_district_cruise_action(
        bldg,
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        horizon_y_norm=0.35,
        target_hy=0.43,
        cruise_up_override=0.66,
    )
    assert step_b.forward < -0.15


def test_climb_roll_lockout_horizon_roll_harbor_cone_and_soldier_upgrade() -> None:
    """Verify climb roll lockout, propeller-immune horizon roll, harbor cone filter, and boat->soldier upgrade."""
    import math
    import cv2
    import numpy as np
    import pytest
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import AutonomousMissionController, estimate_horizon_roll_deg

    # 1. estimate_horizon_roll_deg detects ~-20 deg bank with dark propeller bars and ~0 deg on flat horizon
    flat = np.zeros((360, 640, 3), dtype=np.uint8)
    flat[:175, :] = (165, 185, 220)
    flat[175:, :] = (50, 95, 120)
    flat_r = estimate_horizon_roll_deg(flat)
    assert flat_r is not None and abs(flat_r) <= 3.0

    tilted = np.zeros((360, 640, 3), dtype=np.uint8)
    for x in range(640):
        hy = int(round(175.0 + math.tan(math.radians(20.0)) * (x - 320.0)))
        hy_c = max(0, min(360, hy))
        tilted[:hy_c, x] = (165, 185, 220)
        tilted[hy_c:, x] = (50, 95, 120)
    # Draw thick black propeller bars across upper frame
    cv2.line(tilted, (80, 145), (235, 155), (25, 25, 25), 14)
    cv2.line(tilted, (405, 155), (560, 145), (25, 25, 25), 14)
    tilted_r = estimate_horizon_roll_deg(tilted)
    assert tilted_r is not None and -25.0 <= tilted_r <= -15.0

    # 2. Climb locks out roll stabilization; cruise respects +-3.5 deg deadband
    ctrl = AutonomousMissionController(target_district="district_2_harbor", climb_duration_s=1.8)
    climb_step = ctrl.compute_transit_action(dt=0.10, roll_deg=10.0, roll_rate_dps=40.0, horizon_y_norm=0.58)
    assert climb_step.phase == "climb" and climb_step.right == 0.0
    ctrl.elapsed_s = 2.5
    cruise_db = ctrl.compute_transit_action(dt=0.10, roll_deg=2.8, roll_rate_dps=5.0, horizon_y_norm=0.58)
    assert cruise_db.right == 0.0

    # 3. district_2_harbor (outdoor) disables detail_building hijack and tightens side-boat cone in first 3.5s
    ctrl._district_reached = True
    ctrl._detail_entered_elapsed = 10.0
    ctrl.elapsed_s = 11.0
    bldg = [{"bbox": (400.0, 220.0, 440.0, 260.0), "center": (420.0, 240.0), "confidence": 0.70, "class_name": "building"}]
    assert ctrl.evaluate_detail_building_guide(bldg, frame_size=(640, 360)) is None

    side_boat = [{"bbox": (140.0, 195.0, 195.0, 220.0), "center": (167.5, 207.5), "confidence": 0.75, "class_name": "boat", "zone": "outdoor"}]
    assert ctrl.evaluate_yolo_autolock(side_boat, frame_size=(640, 360)) is None

    center_boat = [{"bbox": (325.0, 190.0, 380.0, 218.0), "center": (352.5, 204.0), "confidence": 0.65, "class_name": "boat", "zone": "outdoor"}]
    lk_cb = ctrl.evaluate_yolo_autolock(center_boat, frame_size=(640, 360))
    assert lk_cb is not None and lk_cb["class_name"] == "boat"

    ctrl.reset()
    ctrl._district_reached = True
    ctrl._detail_entered_elapsed = 10.0
    ctrl.elapsed_s = 11.0
    sol_fast = [{"bbox": (305.0, 170.0, 325.0, 195.0), "center": (315.0, 182.5), "confidence": 0.36, "class_name": "soldier", "zone": "outdoor"}]
    lk_sf = ctrl.evaluate_yolo_autolock(sol_fast, frame_size=(640, 360))
    assert lk_sf is not None and lk_sf["class_name"] == "soldier"

    # 4. _find_soldier_upgrade_candidate upgrades locked empty boat onto nearby soldier (~80px away)
    boat_ref = (260.0, 175.0, 310.0, 205.0)
    near_sol = {"bbox": (355.0, 175.0, 375.0, 200.0), "center": (365.0, 187.5), "confidence": 0.40, "class_name": "soldier"}
    up_sol = rrk._find_soldier_upgrade_candidate([near_sol], boat_ref, frame_size=(640, 360))
    assert up_sol is not None and up_sol["class_name"] == "soldier"

    # 5. Zone 2 basin targeting: rel_xy (0.16, 0.46) unclamped, tighter harbor yaw deadband, asymmetric boat filter & rank
    from src.control.visual_homing import KamikazeHomingController

    ctrl_z2 = AutonomousMissionController(
        target_district="district_2_harbor",
        district_rel_xy=(0.16, 0.46),
        climb_duration_s=1.8,
    )
    assert ctrl_z2.district_rel_xy == (0.16, 0.46)

    cruise_small = ctrl_z2.compute_district_cruise_action(
        {"bbox": (260.0, 170.0, 340.0, 210.0), "center": (300.0, 190.0), "confidence": 0.70, "class_name": "district_2_harbor"},
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        horizon_y_norm=0.58,
    )
    assert cruise_small.yaw == 0.0

    cruise_left = ctrl_z2.compute_district_cruise_action(
        {"bbox": (244.0, 170.0, 324.0, 210.0), "center": (284.0, 190.0), "confidence": 0.70, "class_name": "district_2_harbor"},
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        horizon_y_norm=0.58,
    )
    assert cruise_left.yaw < 0.0

    ctrl_z2._district_reached = True
    ctrl_z2._detail_entered_elapsed = 10.0
    ctrl_z2.elapsed_s = 11.0
    right_zone1_boat = [
        {"bbox": (385.0, 195.0, 435.0, 220.0), "center": (410.0, 207.5), "confidence": 0.75, "class_name": "boat", "zone": "outdoor"}
    ]
    assert ctrl_z2.evaluate_yolo_autolock(right_zone1_boat, frame_size=(640, 360)) is None

    left_z2_boat = {"bbox": (248.0, 190.0, 296.0, 218.0), "center": (272.0, 204.0), "confidence": 0.62, "class_name": "boat", "zone": "outdoor"}
    right_z1_boat = {"bbox": (331.0, 190.0, 379.0, 218.0), "center": (355.0, 204.0), "confidence": 0.68, "class_name": "boat", "zone": "outdoor"}
    chosen_boat = ctrl_z2.evaluate_yolo_autolock([right_z1_boat, left_z2_boat], frame_size=(640, 360))
    assert chosen_boat is not None and chosen_boat["center"][0] == 272.0

    # 6. Outdoor steep-dive W PWM floor (>= 0.38) and higher stern aim on boat vs generic outdoor target
    assert (
        KamikazeHomingController.compute_w_pwm_duty(
            ey=0.40,
            dey=0.0,
            base_duty=0.76,
            max_duty=0.86,
            kp=0.85,
            steep_dive_min_duty=0.38,
            steep_dive_ey=0.18,
        )
        >= 0.38
    )
    hc_boat = KamikazeHomingController()
    hc_other = KamikazeHomingController()
    boat_t = [{"bbox": (290.0, 160.0, 350.0, 210.0), "center": (320.0, 185.0), "confidence": 0.80, "class_name": "boat", "zone": "outdoor"}]
    other_t = [{"bbox": (290.0, 160.0, 350.0, 210.0), "center": (320.0, 185.0), "confidence": 0.80, "class_name": "vehicle", "zone": "outdoor"}]
    out_boat = hc_boat.compute_acro_action(boat_t, frame_size=(640, 360), dt=0.05, base_ref_y=0.0)
    out_other = hc_other.compute_acro_action(other_t, frame_size=(640, 360), dt=0.05, base_ref_y=0.0)
    assert out_boat.error_xy[1] < out_other.error_xy[1]

    # 7. Harbor district cruise yaw clears GameController axis_threshold (0.15) on small ex,
    #    tiny/above-horizon boats are rejected at autolock, reanchor blocks upward jump/shrink,
    #    and small-boat NCC caps upward search pad.
    from src.control.visual_tracker import VisualTargetTracker

    assert cruise_left.yaw <= -0.20
    cruise_right = ctrl_z2.compute_district_cruise_action(
        {"bbox": (322.0, 170.0, 402.0, 210.0), "center": (362.0, 190.0), "confidence": 0.70, "class_name": "district_2_harbor"},
        frame_size=(640, 360),
        dt=0.05,
        roll_deg=0.0,
        horizon_y_norm=0.58,
    )
    assert cruise_right.yaw >= 0.20

    ctrl_z2.reset()
    ctrl_z2._district_reached = True
    ctrl_z2._detail_entered_elapsed = 10.0
    ctrl_z2.elapsed_s = 12.5
    tiny_sky_boat = [{"bbox": (239.0, 144.0, 253.0, 157.0), "center": (246.0, 150.5), "confidence": 0.80, "class_name": "boat", "zone": "outdoor"}]
    above_hz_boat = [{"bbox": (304.0, 143.0, 336.0, 163.0), "center": (320.0, 153.0), "confidence": 0.80, "class_name": "boat", "zone": "outdoor"}]
    assert ctrl_z2.evaluate_yolo_autolock(tiny_sky_boat, frame_size=(640, 360)) is None
    assert ctrl_z2.evaluate_yolo_autolock(above_hz_boat, frame_size=(640, 360)) is None
    far_left_west = [{"bbox": (233.6, 193.8, 263.4, 215.2), "center": (248.5, 204.5), "confidence": 0.75, "class_name": "boat", "zone": "outdoor"}]
    bottom_right_z1 = [{"bbox": (355.6, 286.7, 402.4, 310.3), "center": (379.0, 298.5), "confidence": 0.75, "class_name": "boat", "zone": "outdoor"}]
    assert ctrl_z2.evaluate_yolo_autolock(far_left_west, frame_size=(640, 360)) is None
    assert ctrl_z2.evaluate_yolo_autolock(bottom_right_z1, frame_size=(640, 360)) is None
    real_z2_boat = [{"bbox": (315.0, 213.0, 342.0, 231.0), "center": (328.5, 222.0), "confidence": 0.65, "class_name": "boat", "zone": "outdoor"}]
    lk_real = ctrl_z2.evaluate_yolo_autolock(real_z2_boat, frame_size=(640, 360))
    assert lk_real is not None and lk_real["class_name"] == "boat"

    mid_ref = (266.0, 207.0, 303.0, 223.0)  # 37x16 (592 px^2 >= 400)
    shrink_speck = [{"bbox": (277.0, 209.0, 293.0, 221.0), "center": (285.0, 215.0), "confidence": 0.70, "class_name": "boat"}]  # 16x12 (192 px^2 < 0.42*592)
    upward_jump = [{"bbox": (323.0, 140.0, 339.0, 151.0), "center": (331.0, 145.5), "confidence": 0.70, "class_name": "boat"}]
    assert rrk._filter_yolo_reanchor_candidates(shrink_speck, mid_ref, is_point_lock=False) == []
    assert rrk._filter_yolo_reanchor_candidates(upward_jump, mid_ref, is_point_lock=False) == []

    closeup_ref = (337.0, 152.0, 376.0, 238.0)  # 39x86 closeup boat
    sideways_boat = [{"bbox": (390.0, 170.0, 442.0, 237.0), "center": (416.0, 203.5), "confidence": 0.75, "class_name": "boat"}]  # ~60px sideways jump
    assert rrk._filter_yolo_reanchor_candidates(sideways_boat, closeup_ref, is_point_lock=False) == []

    rng_ncc = np.random.default_rng(7)
    fr_a = rng_ncc.integers(75, 105, size=(360, 640, 3), dtype=np.uint8)
    cv2.rectangle(fr_a, (309, 177), (341, 199), (25, 30, 40), -1)
    cv2.rectangle(fr_a, (318, 182), (332, 192), (225, 225, 215), -1)
    trk_cap = VisualTargetTracker(max_unanchored_s=4.5)
    assert trk_cap.anchor(fr_a, {"bbox": (309.0, 177.0, 341.0, 199.0), "class_name": "boat", "confidence": 0.75}, point_lock=False)
    fr_b = rng_ncc.integers(75, 105, size=(360, 640, 3), dtype=np.uint8)
    # Identical decoy patch 44px higher (> pad_y_up for bh=22) while original stays dimly present
    cv2.rectangle(fr_b, (309, 133), (341, 155), (25, 30, 40), -1)
    cv2.rectangle(fr_b, (318, 138), (332, 148), (225, 225, 215), -1)
    cv2.rectangle(fr_b, (309, 177), (341, 199), (45, 50, 60), -1)
    cv2.rectangle(fr_b, (318, 182), (332, 192), (185, 185, 175), -1)
    res_cap = trk_cap.update(fr_b, dt=0.04)
    assert res_cap is not None and res_cap["center"][1] >= 170.0

    # 8. Block 142614 west-pier boat (ex=-0.20, ey=+0.10), block 142725 zero-overlap upward-left jump,
    #    and allow boat->soldier upgrade during close-up 180x90 px approach at conf=0.30.
    west_pier_boat = [{"bbox": (240.0, 200.1, 269.0, 217.9), "center": (254.5, 209.0), "confidence": 0.78, "class_name": "boat", "zone": "outdoor"}]
    assert ctrl_z2.evaluate_yolo_autolock(west_pier_boat, frame_size=(640, 360)) is None

    z2_ref = (295.8, 213.2, 325.2, 231.8)
    zero_iou_up_left = [{"bbox": (260.0, 190.0, 290.0, 208.0), "center": (275.0, 199.0), "confidence": 0.75, "class_name": "boat"}]
    assert rrk._filter_yolo_reanchor_candidates(zero_iou_up_left, z2_ref, is_point_lock=False) == []

    big_boat_ref = (230.0, 140.0, 410.0, 230.0)  # 180x90 close-up boat
    stern_sol = {"bbox": (305.0, 165.0, 325.0, 190.0), "center": (315.0, 177.5), "confidence": 0.30, "class_name": "soldier"}
    up_close = rrk._find_soldier_upgrade_candidate([stern_sol], big_boat_ref, frame_size=(640, 360))
    assert up_close is not None and up_close["class_name"] == "soldier"


def test_harbor_flare_brake_hover_scan_and_tiny_soldier_anchor() -> None:
    """Verify harbor flare_brake/hover_scan phases, deferred boat fallback, tiny soldier NCC anchor, and S brake scaling."""
    import cv2
    import numpy as np
    import pytest
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import AutonomousMissionController
    from src.control.visual_tracker import VisualTargetTracker

    # 1. Premature cov=0.28 at t=6.2s stays in cruise; handoff at 8.4s triggers closed-loop flare_brake (hz->0.78, yaw=0) then buoyant hover_scan
    ctrl = AutonomousMissionController(
        target_district="district_2_harbor",
        preferred_zone="outdoor",
        target_horizon_y=0.50,
        cruise_throttle=0.68,
        hover_loiter_s=4.5,
        climb_duration_s=0.9,
        min_district_switch_s=4.0,
        detail_handoff_s=8.4,
    )
    ctrl.elapsed_s = 6.2
    d2_early = [{"bbox": (210.0, 215.0, 390.0, 255.0), "center": (300.0, 235.0), "confidence": 0.75, "class_name": "district_2_harbor"}]  # cov=0.281, cy=235>=0.625*360
    assert ctrl.evaluate_district_guidance(d2_early, frame_size=(640, 360)) is not None
    assert ctrl.district_reached is False

    ctrl.elapsed_s = 8.45
    assert ctrl.evaluate_district_guidance([], frame_size=(640, 360)) is None
    assert ctrl.district_reached is True and ctrl.is_hover_loitering is True

    far_left_boat = {"bbox": (210.0, 200.0, 250.0, 225.0), "center": (230.0, 212.5), "confidence": 0.85, "class_name": "boat", "zone": "outdoor"}  # ex=-0.281
    center_boat = {"bbox": (274.0, 200.0, 334.0, 226.0), "center": (304.0, 213.0), "confidence": 0.72, "class_name": "boat", "zone": "outdoor"}  # ex=-0.05, bw=60px
    assert ctrl.evaluate_hover_boat_guide([far_left_boat], frame_size=(640, 360)) is None
    guide = ctrl.evaluate_hover_boat_guide([far_left_boat, center_boat], frame_size=(640, 360))
    assert guide is not None and guide["center"] == (304.0, 213.0)

    # detail_age = 0.25s -> closed-loop flare_brake (up=0.0, yaw=0.0, forward>=0.50 at hz=0.50), stops cleanly at hz=0.78
    st_flare = ctrl.compute_transit_action(dt=0.25, roll_deg=0.0, horizon_y_norm=0.50, guide_det=guide)
    assert st_flare.phase == "flare_brake"
    assert st_flare.up == pytest.approx(0.0)
    assert st_flare.yaw == pytest.approx(0.0)
    assert st_flare.forward >= 0.50
    st_stop = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.78, guide_det=guide)
    assert st_stop.phase == "flare_brake" and st_stop.forward == pytest.approx(0.0)

    # detail_age = 0.95s -> reverse-thrust brake-catch (up=0.62)
    ctrl.elapsed_s = 9.35
    st_catch = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.76, guide_det=guide)
    assert st_catch.phase == "flare_brake" and st_catch.up == pytest.approx(0.62)

    # detail_age = 1.60s -> buoyant single-PWM hover_scan (up=0.58, target_hy=0.58 -> forward<0 at hz=0.76)
    ctrl.elapsed_s = 10.00
    st_hover = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.76, guide_det=guide)
    assert st_hover.phase == "hover_scan"
    assert st_hover.up == pytest.approx(0.58)
    assert st_hover.forward < 0.0

    # Water-altitude safety guard: boat guide above crosshair (cy=155 -> ey_g=-0.14) boosts up>=0.74 and pitches UP
    low_alt_boat = {"bbox": (274.0, 142.0, 334.0, 168.0), "center": (304.0, 155.0), "confidence": 0.72, "class_name": "boat", "zone": "outdoor"}
    guard_guide = ctrl.evaluate_hover_boat_guide([low_alt_boat], frame_size=(640, 360))
    assert guard_guide is not None
    st_guard = ctrl.compute_transit_action(dt=0.05, roll_deg=0.0, horizon_y_norm=0.58, guide_det=guard_guide)
    assert st_guard.phase == "hover_scan"
    assert st_guard.up >= 0.74
    assert st_guard.forward > 0.0

    # 2. During hover_loiter (<3.0s), center boat is skipped & far-left boat is ALWAYS rejected; soldier conf=0.29 locks immediately
    assert ctrl.evaluate_yolo_autolock([far_left_boat, center_boat], frame_size=(640, 360)) is None
    assert ctrl.strike_locked is False

    sol = {"bbox": (308.0, 175.0, 322.0, 192.0), "center": (315.0, 183.5), "confidence": 0.29, "class_name": "soldier", "zone": "outdoor"}
    lk_sol = ctrl.evaluate_yolo_autolock([far_left_boat, center_boat, sol], frame_size=(640, 360))
    assert lk_sol is not None and lk_sol["class_name"] == "soldier" and ctrl.strike_locked is True

    # 3. At detail_age >= 3.0s without soldier, center boat (bw=60px) locks while far-left boat stays rejected even at detail_age=6.0s
    ctrl_fb = AutonomousMissionController(target_district="district_2_harbor", preferred_zone="outdoor", hover_loiter_s=4.5)
    ctrl_fb._district_reached = True
    ctrl_fb._detail_entered_elapsed = 8.4
    ctrl_fb.elapsed_s = 14.4  # detail_age = 6.0 > hover_loiter_s
    assert ctrl_fb.evaluate_yolo_autolock([far_left_boat], frame_size=(640, 360)) is None
    ctrl_fb.elapsed_s = 11.6  # detail_age = 3.2 (within hover_loiter_s)
    lk_fb = ctrl_fb.evaluate_yolo_autolock([far_left_boat, center_boat], frame_size=(640, 360))
    assert lk_fb is not None and lk_fb["center"] == (304.0, 213.0) and ctrl_fb.strike_locked is True

    # 4. Tiny 7x9 px soldier bbox pads cleanly to >= 12x12 px so VisualTargetTracker.anchor succeeds
    rng_s = np.random.default_rng(19)
    fr_s = rng_s.integers(75, 110, size=(360, 640, 3), dtype=np.uint8)
    cv2.rectangle(fr_s, (353, 188), (360, 197), (25, 30, 35), -1)
    cv2.rectangle(fr_s, (355, 190), (358, 193), (235, 230, 210), -1)
    trk_s = VisualTargetTracker()
    tiny_sol = {"bbox": (352.7, 188.4, 360.1, 197.2), "center": (356.4, 192.8), "confidence": 0.55, "class_name": "soldier", "zone": "outdoor"}
    assert trk_s.anchor(fr_s, tiny_sol, dt=0.05, point_lock=False) is True
    assert trk_s.current_bbox is not None
    assert (trk_s.current_bbox[2] - trk_s.current_bbox[0]) >= 12.0
    assert (trk_s.current_bbox[3] - trk_s.current_bbox[1]) >= 12.0


def test_harbor_boat_stern_aim_and_deck_soldier_upgrade() -> None:
    """Verify Zone 2 stern boat aim (0.84, 0.64) preserves center lock gating, low-std soldier anchor, and deck upgrade."""
    import numpy as np
    import pytest
    import run_recon_kamikaze as rrk
    from src.control.visual_homing import KamikazeHomingController
    from src.control.visual_tracker import VisualTargetTracker

    hc_def = KamikazeHomingController()
    hc_stern = KamikazeHomingController(boat_aim_rel_xy=(0.84, 0.64))

    centered_boat = [
        {
            "bbox": (260.0, 155.0, 380.0, 215.0),
            "center": (320.0, 185.0),
            "confidence": 0.80,
            "class_name": "boat",
            "zone": "outdoor",
            "detector_source": "kamikaze_rgb_tracker",
        }
    ]
    out_def = hc_def.compute_acro_action(centered_boat, frame_size=(640, 360), dt=0.05, base_ref_y=0.0)
    out_stern = hc_stern.compute_acro_action(centered_boat, frame_size=(640, 360), dt=0.05, base_ref_y=0.0)

    assert out_def.error_xy[0] == pytest.approx(0.0, abs=1e-6)
    assert out_stern.error_xy[0] > 0.10
    assert out_stern.yaw > 0.0
    assert out_stern.error_xy[1] > out_def.error_xy[1]
    assert hc_stern._locked_center == (320.0, 185.0)

    big_boat_ref = (230.0, 140.0, 410.0, 230.0)
    deck_sol = {"bbox": (364.0, 182.0, 376.0, 198.0), "center": (370.0, 190.0), "confidence": 0.26, "class_name": "soldier"}
    off_deck_sol = {"bbox": (174.0, 182.0, 186.0, 198.0), "center": (180.0, 190.0), "confidence": 0.26, "class_name": "soldier"}
    assert rrk._find_soldier_upgrade_candidate([off_deck_sol], big_boat_ref, frame_size=(640, 360)) is None
    up = rrk._find_soldier_upgrade_candidate([off_deck_sol, deck_sol], big_boat_ref, frame_size=(640, 360))
    assert up is not None and up["center"] == (370.0, 190.0)

    # Low-contrast soldier patch (std ~ 2.5 < 4.0) still anchors cleanly
    low_fr = np.full((360, 640, 3), 50, dtype=np.uint8)
    low_fr[184:196, 367:373] = 56
    trk_low = VisualTargetTracker()
    low_sol = {"bbox": (364.0, 182.0, 376.0, 198.0), "center": (370.0, 190.0), "confidence": 0.45, "class_name": "soldier", "zone": "outdoor"}
    assert trk_low.anchor(low_fr, low_sol, dt=0.05, point_lock=False) is True


def test_harbor_bumpless_soldier_upgrade_decoy_boat_and_tight_soldier_pad() -> None:
    """Verify Zone 2 climb exit, mid-bay smoothing, offshore boat block, bumpless switch, and tight soldier pad."""
    import cv2
    import numpy as np
    import pytest
    import run_recon_kamikaze as rrk
    from src.control.autonomous_mission import AutonomousMissionController
    from src.control.visual_homing import KamikazeHomingController
    from src.control.visual_tracker import VisualTargetTracker

    # 1. district_2_harbor (hover_loiter_s=0.0) holds climb at 0.90s, unlocks at 1.45s, and clamps partial shrink
    ctrl = AutonomousMissionController(
        target_district="district_2_harbor",
        district_rel_xy=(0.16, 0.46),
        climb_duration_s=1.8,
        hover_loiter_s=0.0,
    )
    d2_early = [{"bbox": (210.0, 220.0, 300.0, 236.0), "center": (255.0, 228.0), "confidence": 0.65, "class_name": "district_2_harbor"}]
    ctrl.elapsed_s = 0.90
    assert ctrl.evaluate_district_guidance(d2_early, frame_size=(640, 360)) is None
    assert ctrl.is_climbing is True

    ctrl.elapsed_s = 1.45
    g_unlock = ctrl.evaluate_district_guidance(d2_early, frame_size=(640, 360))
    assert g_unlock is not None and g_unlock["class_name"] == "district_2_harbor"
    assert ctrl.is_climbing is False

    # Advance streak >= 5 and mid-bay elapsed >= 4.2s, then shrink bbox 91px -> 61px shifted right
    d2_full = [{"bbox": (316.5, 217.0, 407.5, 255.0), "center": (362.0, 236.0), "confidence": 0.70, "class_name": "district_2_harbor"}]
    for t_step in (3.0, 3.5, 4.0, 4.5, 5.0, 7.3):
        ctrl.elapsed_s = t_step
        g_full = ctrl.evaluate_district_guidance(d2_full, frame_size=(640, 360))
    assert g_full is not None
    prev_aim_x = float(g_full["center"][0])

    ctrl.elapsed_s = 7.78
    d2_shrunk = [{"bbox": (378.0, 233.0, 439.0, 269.0), "center": (408.5, 251.0), "confidence": 0.68, "class_name": "district_2_harbor"}]
    g_shrunk = ctrl.evaluate_district_guidance(d2_shrunk, frame_size=(640, 360))
    assert g_shrunk is not None
    assert abs(float(g_shrunk["center"][0]) - prev_aim_x) <= 10.0 + 1e-6

    # 2. Vertical offshore bay boat (28x44) rejected at autolock and blocked from hijacking horizontal boat (34x18)
    ctrl._district_reached = True
    ctrl._detail_entered_elapsed = 9.0
    ctrl.elapsed_s = 12.5
    offshore_vert = [{"bbox": (282.0, 214.0, 310.0, 258.0), "center": (296.0, 236.0), "confidence": 0.80, "class_name": "boat", "zone": "outdoor"}]
    assert ctrl.evaluate_yolo_autolock(offshore_vert, frame_size=(640, 360)) is None

    pier_horiz = (299.0, 177.0, 333.0, 195.0)  # 34x18 at y=186
    assert rrk._filter_yolo_reanchor_candidates(offshore_vert, pier_horiz, is_point_lock=False) == []

    # Tiny low-conf soldier smudge (8x10, conf=0.27) blocked on boat->soldier upgrade; 12x14 passes
    big_boat = (260.0, 150.0, 380.0, 220.0)
    tiny_smudge = [{"bbox": (346.0, 180.0, 354.0, 190.0), "center": (350.0, 185.0), "confidence": 0.27, "class_name": "soldier"}]
    assert rrk._find_soldier_upgrade_candidate(tiny_smudge, big_boat, (640, 360)) is None

    # 3. Bumpless boat -> soldier switch (no fake dex/dey whip, yaw <= 0.55, gentle ±5 deg bank)
    hc = KamikazeHomingController(boat_aim_rel_xy=(0.82, 0.62))
    boat_det1 = [{"bbox": (280.0, 165.0, 350.0, 205.0), "center": (315.0, 185.0), "confidence": 0.80, "class_name": "boat", "zone": "outdoor"}]
    boat_det2 = [{"bbox": (270.0, 165.0, 340.0, 205.0), "center": (305.0, 185.0), "confidence": 0.80, "class_name": "boat", "zone": "outdoor"}]
    hc.compute_acro_action(boat_det1, (640, 360), dt=0.04, roll_deg=0.0, base_ref_y=0.0)
    hc.compute_acro_action(boat_det2, (640, 360), dt=0.04, roll_deg=0.0, base_ref_y=0.0)
    assert hc.last_error_vel[0] != 0.0

    # 3a: explicit notify_target_switch resets history immediately
    hc.notify_target_switch("soldier")
    assert hc.last_error_vel == (0.0, 0.0)
    assert hc.acro_yaw_int == 0.0
    sol_off = [{"bbox": (420.0, 180.0, 434.0, 196.0), "center": (427.0, 188.0), "confidence": 0.55, "class_name": "soldier", "zone": "outdoor"}]
    out_sol = hc.compute_acro_action(sol_off, (640, 360), dt=0.04, roll_deg=4.8, roll_rate_dps=0.0, base_ref_y=0.0)
    assert hc.last_error_vel == (0.0, 0.0)
    assert abs(out_sol.yaw) <= 0.55 + 1e-6
    assert out_sol.right <= 0.02  # target_roll capped at +5.0 deg so at roll=4.8 right is ~0 (not banked to +14)

    # 3b: implicit class change boat -> soldier also avoids derivative spike
    hc2 = KamikazeHomingController(boat_aim_rel_xy=(0.82, 0.62))
    hc2.compute_acro_action(boat_det1, (640, 360), dt=0.04, roll_deg=0.0, base_ref_y=0.0)
    hc2.compute_acro_action(boat_det2, (640, 360), dt=0.04, roll_deg=0.0, base_ref_y=0.0)
    out_implicit = hc2.compute_acro_action(sol_off, (640, 360), dt=0.04, roll_deg=4.8, base_ref_y=0.0)
    assert hc2.last_error_vel == (0.0, 0.0)
    assert abs(out_implicit.yaw) <= 0.55 + 1e-6

    # 4. Small-soldier NCC ignores stronger decoy 38px away and holds 1 low-score blur frame via coast_hold
    rng = np.random.default_rng(42)
    fr0 = rng.integers(80, 100, size=(360, 640, 3), dtype=np.uint8)
    cv2.rectangle(fr0, (314, 174), (326, 186), (30, 35, 45), -1)
    cv2.rectangle(fr0, (317, 177), (323, 183), (210, 210, 200), -1)
    trk = VisualTargetTracker(max_unanchored_s=4.5, min_score=0.56)
    assert trk.anchor(fr0, {"bbox": (314.0, 174.0, 326.0, 186.0), "class_name": "soldier", "confidence": 0.55}, point_lock=False)

    fr1 = rng.integers(80, 100, size=(360, 640, 3), dtype=np.uint8)
    # Place high-contrast identical soldier decoy 38px right (outside tight soldier pad) while dim real soldier remains at center
    cv2.rectangle(fr1, (352, 174), (364, 186), (10, 10, 10), -1)
    cv2.rectangle(fr1, (355, 177), (361, 183), (250, 250, 250), -1)
    cv2.rectangle(fr1, (315, 174), (327, 186), (45, 50, 58), -1)
    cv2.rectangle(fr1, (318, 177), (324, 183), (185, 185, 175), -1)
    res1 = trk.update(fr1, dt=0.04)
    assert res1 is not None and abs(res1["center"][0] - 321.0) <= 6.0

    # Blur + darken patch slightly so NCC score sits in [0.40, 0.56) -> coast_hold keeps track alive 1 frame
    fr_blur = fr0.copy()
    fr_blur[170:190, 310:330] = cv2.GaussianBlur(fr_blur[170:190, 310:330], (7, 7), 2.0)
    fr_blur = cv2.addWeighted(fr_blur, 0.55, np.full_like(fr_blur, 90), 0.45, 0)
    res_hold = trk.update(fr_blur, dt=0.04, bg_shift_xy=(2.0, 1.0))
    assert res_hold is not None
    assert abs(res_hold["center"][0] - 323.0) <= 5.0


def test_soldier_terminal_dive_no_uptilt_no_pullup_and_dive_throttle() -> None:
    """Verify soldier dive ignores positive base_ref_y uptilt, blocks pull-up when ey>=0, and drops W throttle."""
    from src.control.visual_homing import KamikazeHomingController

    hc = KamikazeHomingController()
    # Soldier at y=204 (24px below center) with base_ref_y=+0.048 must NOT subtract 0.048 uptilt -> dives crisply
    sol_low = [{"bbox": (322.0, 198.0, 334.0, 210.0), "center": (328.0, 204.0), "confidence": 0.50, "class_name": "soldier", "zone": "outdoor"}]
    out1 = hc.compute_acro_action(sol_low, (640, 360), dt=0.05, roll_deg=0.0, base_ref_y=0.048)
    assert out1.error_xy[1] > 0.13
    assert out1.forward < -0.35

    # Next frame: soldier rises from y=204 -> y=184 (still below center, ey > 0, negative dey) -> must NOT pull nose UP
    sol_mid = [{"bbox": (322.0, 178.0, 334.0, 190.0), "center": (328.0, 184.0), "confidence": 0.50, "class_name": "soldier", "zone": "outdoor"}]
    out2 = hc.compute_acro_action(sol_mid, (640, 360), dt=0.05, roll_deg=0.0, base_ref_y=0.048)
    assert out2.error_xy[1] > 0.0
    assert out2.forward <= 0.0

    # Harbor soldier W PWM cuts below 0.60 on dive (ey=0.15) and caps <= 0.78 on ey=-0.10
    w_dive = KamikazeHomingController.compute_w_pwm_duty(
        ey=0.15,
        dey=0.0,
        base_duty=0.70,
        max_duty=0.78,
        kp=0.95,
        steep_dive_min_duty=0.32,
        steep_dive_ey=0.12,
    )
    assert 0.32 <= w_dive < 0.58
    w_cap = KamikazeHomingController.compute_w_pwm_duty(
        ey=-0.10,
        dey=0.0,
        base_duty=0.70,
        max_duty=0.78,
        kp=0.95,
        steep_dive_min_duty=0.32,
        steep_dive_ey=0.12,
    )
    assert w_cap <= 0.78












