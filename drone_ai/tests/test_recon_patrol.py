"""Unit tests for mouse-wheel gimbal control, SmartReconController patrol/zoom, and capture guards."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from run_recon_kamikaze import should_process_thermal_frame
from src.control.recon_patrol import SmartReconController
from src.detection.thermal_dataset_collector import ThermalSampleCollector
from src.game_controller import DryRunBackend, GameController, KeyboardMouseBackend
from src.utils.recon_feedback import ReconConsoleProgress, SoundNotifier


def test_mouse_wheel_backend_and_controller_emergency_stop() -> None:
    """Verify DryRunBackend/KeyboardMouseBackend mouse wheel support and F12 emergency gating."""
    dry = DryRunBackend()
    ctrl = GameController(backend_instance=dry, enable_emergency_stop=False)
    ctrl.scroll_wheel(1)
    ctrl.scroll_wheel(-2)
    assert dry.wheel_history == [1, -2]

    ctrl.trigger_emergency_stop()
    ctrl.scroll_wheel(3)
    assert dry.wheel_history == [1, -2]

    wheels = []

    class FakePdi:
        PAUSE = 0.0

        @staticmethod
        def keyDown(k: str) -> None:
            pass

        @staticmethod
        def keyUp(k: str) -> None:
            pass

    km = KeyboardMouseBackend(wheel_mover=lambda n: wheels.append(n), pdi_module=FakePdi)
    km.scroll_wheel(1)
    km.scroll_wheel(-1)
    assert wheels == [1, -1]


def test_smart_recon_snake_patrol_alternates_turns_at_constant_altitude() -> None:
    """Verify SmartReconController snake pattern flies W forward and alternates turns."""
    ctrl = SmartReconController(pattern="snake", leg_duration_s=0.2, turn_duration_s=0.1, shift_duration_s=0.1)
    frame_size = (640, 360)

    leg0 = ctrl.step([], frame_size=frame_size, dt=0.1)
    assert leg0.state == "patrol_leg"
    assert leg0.up > 0.0
    assert leg0.forward == 0.0

    # Complete leg 0 -> patrol_turn_1 (even leg -> positive mouse turn)
    ctrl.step([], frame_size=frame_size, dt=0.12)
    turn1_even = ctrl.step([], frame_size=frame_size, dt=0.05)
    assert turn1_even.state == "patrol_turn_1"
    assert turn1_even.right > 0.0
    assert turn1_even.forward == 0.0

    # Advance through shift + turn_2 -> leg 1 -> turn_1 (odd leg -> negative mouse turn)
    ctrl.step([], frame_size=frame_size, dt=0.08)  # finish turn_1 -> shift
    ctrl.step([], frame_size=frame_size, dt=0.12)  # finish shift -> turn_2
    ctrl.step([], frame_size=frame_size, dt=0.12)  # finish turn_2 -> leg 1
    ctrl.step([], frame_size=frame_size, dt=0.22)  # finish leg 1 -> turn_1 (odd)
    turn1_odd = ctrl.step([], frame_size=frame_size, dt=0.05)
    assert turn1_odd.state == "patrol_turn_1"
    assert turn1_odd.right < 0.0
    assert turn1_odd.leg_index == 1


def test_smart_recon_inspect_lock_zoom_unzoom_and_cooldown() -> None:
    """Verify target detection pauses W flight, gimbal-centers with wheel, zooms E, saves snap, unzooms Q."""
    ctrl = SmartReconController(
        pattern="snake",
        inspect_lock_timeout_s=1.0,
        inspect_zoom_hold_s=0.4,
        inspect_unzoom_s=0.2,
        inspect_cooldown_s=5.0,
        wheel_interval_s=0.05,
        zoom_in_key="e",
        zoom_out_key="q",
    )
    frame_size = (640, 360)

    # Off-center low-right thermal target (x=520 > 320, y=300 > 180)
    off_center = [{"bbox": (510.0, 290.0, 530.0, 310.0), "center": (520.0, 300.0), "confidence": 0.9, "zone": "outdoor"}]
    c_lock = ctrl.step(off_center, frame_size=frame_size, dt=0.1)
    assert c_lock.state == "inspect_lock"
    assert c_lock.up == 0.0
    assert c_lock.forward == 0.0
    assert c_lock.right > 0.0
    assert c_lock.wheel_notches == -1

    # Centered target enters inspect_zoom, sends zoom-in key 'e', saves zoomed snapshot, then unzooms 'q'
    centered = [{"bbox": (312.0, 172.0, 328.0, 188.0), "center": (320.0, 180.0), "confidence": 0.95, "zone": "outdoor"}]
    saw_zoom_key = False
    saw_snap = False
    saw_unzoom_key = False
    resumed_patrol = False

    for _ in range(15):
        out = ctrl.step(centered, frame_size=frame_size, dt=0.1)
        if out.state == "inspect_zoom" and out.key_press == "e":
            saw_zoom_key = True
        if out.save_target_snapshot:
            saw_snap = True
        if out.state == "inspect_unzoom" and out.key_press == "q":
            saw_unzoom_key = True
        if out.state == "patrol_leg":
            resumed_patrol = True
            break

    assert saw_zoom_key
    assert saw_snap
    assert saw_unzoom_key
    assert resumed_patrol

    # Cooldown prevents immediate re-inspection of the same spot
    next_step = ctrl.step(centered, frame_size=frame_size, dt=0.1)
    assert next_step.state == "patrol_leg"


def test_should_process_thermal_frame_blocks_color_alttab() -> None:
    """Verify monochrome thermal frames pass while colorful Alt+Tab desktop captures pause."""
    color_alttab = np.zeros((180, 320, 3), dtype=np.uint8)
    color_alttab[:, :160, 0] = 240
    color_alttab[:, 160:, 2] = 220

    ok_color, msg_color = should_process_thermal_frame(
        color_alttab, require_game_focus=False, require_thermal=True
    )
    assert not ok_color
    assert "тепловизор" in msg_color

    thermal_frame = np.full((180, 320, 3), 110, dtype=np.uint8)
    ok_th, msg_th = should_process_thermal_frame(
        thermal_frame, require_game_focus=False, require_thermal=True
    )
    assert ok_th
    assert msg_th == ""


def test_smart_recon_orbit_tilts_down_approaches_and_orbits_village() -> None:
    """Verify orbit pattern tilts camera down 4 notches, approaches on W, orbits with D + inward left turn."""
    ctrl = SmartReconController(
        pattern="orbit",
        init_tilt_notches=4,
        approach_duration_s=0.2,
        wheel_interval_s=0.05,
        inspect_lock_timeout_s=0.3,
        inspect_zoom_hold_s=0.2,
        inspect_unzoom_s=0.1,
    )
    frame_size = (1280, 720)

    wheel_down_count = 0
    saw_approach = False
    orbit_cmd = None

    for _ in range(20):
        cmd = ctrl.step([], frame_size=frame_size, dt=0.1)
        if cmd.state == "patrol_init" and cmd.wheel_notches == -1:
            wheel_down_count += 1
        elif cmd.state == "patrol_approach":
            saw_approach = True
            assert cmd.up > 0.0
            assert cmd.forward == 0.0
        elif cmd.state == "patrol_orbit":
            orbit_cmd = cmd
            break

    assert wheel_down_count == 4
    assert saw_approach
    assert orbit_cmd is not None
    assert orbit_cmd.yaw > 0.0
    assert orbit_cmd.right < 0.0
    assert orbit_cmd.forward == 0.0

    # Target seen during orbit triggers inspection and returns to patrol_orbit
    centered = [{"bbox": (630.0, 350.0, 650.0, 370.0), "center": (640.0, 360.0), "confidence": 0.9, "zone": "outdoor"}]
    returned_orbit = False
    for _ in range(15):
        out = ctrl.step(centered, frame_size=frame_size, dt=0.1)
        if out.state == "patrol_orbit":
            returned_orbit = True
            break
    assert returned_orbit


def test_turret_scan_aim_auto_wheel_flip_zoom_and_goal_completion() -> None:
    """Verify default turret mode: sky guard, wheel polarity auto-flip, 3x E/Q zoom, revisit skip, and done=True."""
    ctrl = SmartReconController(
        target_goal=2,
        wheel_down_sign=-1,
        wheel_interval_s=0.1,
        inspect_lock_timeout_s=1.5,
        auto_calibrate_wheel=True,
    )
    assert ctrl.pattern == "turret"
    frame_size = (1280, 720)

    # 1. Empty detections -> clockwise hover scan (second-hand rotation in place)
    scan_cmd = ctrl.step([], frame_size=frame_size, dt=0.1)
    assert scan_cmd.state == "turret_scan"
    assert scan_cmd.right > 0.0
    assert scan_cmd.forward == 0.0 and scan_cmd.up == 0.0 and scan_cmd.yaw == 0.0
    assert scan_cmd.wheel_notches == 0

    # 2. Sky guard blocks zoom/lock and tilts down when frame is >65% black sky
    sky_det = [{"bbox": (630.0, 120.0, 650.0, 140.0), "center": (640.0, 130.0), "confidence": 0.95, "zone": "outdoor"}]
    sky_cmd = ctrl.step(sky_det, frame_size=frame_size, dt=0.1, sky_black_frac=0.90)
    assert sky_cmd.state == "turret_scan"
    assert sky_cmd.wheel_notches == ctrl.wheel_down_sign
    assert sky_cmd.key_press is None
    assert not sky_cmd.save_target_snapshot

    # 3. Target #1 near bottom -> emits wrong initial sign (-1), game moves target farther down -> auto-flips to +1
    low_t1 = [{"bbox": (632.0, 550.0, 648.0, 570.0), "center": (640.0, 560.0), "confidence": 0.92, "zone": "outdoor"}]
    aim_1 = ctrl.step(low_t1, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
    assert aim_1.state == "turret_aim"
    assert aim_1.wheel_notches == -1

    worse_t1 = [{"bbox": (632.0, 610.0, 648.0, 630.0), "center": (640.0, 620.0), "confidence": 0.92, "zone": "outdoor"}]
    aim_2 = ctrl.step(worse_t1, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
    assert ctrl.wheel_down_sign == 1
    assert aim_2.state == "turret_aim"
    assert aim_2.wheel_notches == 1

    # 4. Center target #1 -> 3x zoom-in ('e'), snapshot saved, 3x zoom-out ('q'), returns to scan with 1/2 confirmed
    center_t1 = [{"bbox": (632.0, 352.0, 648.0, 368.0), "center": (640.0, 360.0), "confidence": 0.93, "zone": "outdoor"}]
    zoom_in_keys = []
    zoom_out_keys = []
    snaps = 0
    resumed = False
    for _ in range(35):
        out = ctrl.step(center_t1, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
        if out.state == "turret_zoom_in" and out.key_press is not None:
            zoom_in_keys.append(out.key_press)
        if out.save_target_snapshot:
            snaps += 1
        if out.state == "turret_zoom_out" and out.key_press is not None:
            zoom_out_keys.append(out.key_press)
        if out.state == "turret_scan" and out.confirmed_count == 1:
            resumed = True
            assert not out.done
            break

    assert zoom_in_keys == ["e", "e", "e"]
    assert zoom_out_keys == ["q", "q", "q"]
    assert snaps == 1
    assert resumed

    # 5. Revisit skip: confirmed target #1 still visible near center does NOT re-lock
    for _ in range(3):
        skip_cmd = ctrl.step(center_t1, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
        assert skip_cmd.state == "turret_scan"
        assert skip_cmd.right > 0.0

    # 6. Distinct target #2 on right side glides to center as turret turns -> 3x E/Q, goal 2/2 and done=True
    right_t2 = [{"bbox": (1172.0, 352.0, 1188.0, 368.0), "center": (1180.0, 360.0), "confidence": 0.91, "zone": "outdoor"}]
    lock_t2 = ctrl.step(right_t2, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
    assert lock_t2.state == "turret_aim"
    assert lock_t2.right > 0.0

    for mid_x in (980.0, 800.0):
        mid_t2 = [{"bbox": (mid_x - 8.0, 352.0, mid_x + 8.0, 368.0), "center": (mid_x, 360.0), "confidence": 0.91, "zone": "outdoor"}]
        mid_cmd = ctrl.step(mid_t2, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
        assert mid_cmd.state == "turret_aim"
        assert mid_cmd.right > 0.0

    center_t2 = [{"bbox": (632.0, 352.0, 648.0, 368.0), "center": (640.0, 360.0), "confidence": 0.91, "zone": "outdoor"}]
    t2_in_keys = []
    t2_out_keys = []
    done_cmd = None
    for _ in range(35):
        out = ctrl.step(center_t2, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
        if out.state == "turret_zoom_in" and out.key_press is not None:
            t2_in_keys.append(out.key_press)
        if out.state == "turret_zoom_out" and out.key_press is not None:
            t2_out_keys.append(out.key_press)
        if out.done:
            done_cmd = out
            break

    assert t2_in_keys == ["e", "e", "e"]
    assert t2_out_keys == ["q", "q", "q"]
    assert done_cmd is not None
    assert done_cmd.state == "turret_complete"
    assert done_cmd.confirmed_count == 2
    assert done_cmd.target_goal == 2
    assert done_cmd.action.tolist() == [0.0, 0.0, 0.0, 0.0]


def test_turret_practice_roi_calibration_persistence_and_sample_collector(tmp_path: Path) -> None:
    """Verify stationary ROI scan, online gain tuning, multi-round practice, calibration JSON, and YOLO collector."""
    ctrl = SmartReconController(
        pattern="turret",
        stationary_roi=True,
        target_goal=1,
        practice_rounds=2,
        mouse_x_gain=0.55,
        turret_aim_timeout_s=2.0,
    )
    frame_size = (1280, 720)
    raw_frame = np.full((720, 1280, 3), 90, dtype=np.uint8)
    collector = ThermalSampleCollector(tmp_path / "ds")

    # 1. stationary_roi holds near current ROI without spinning 360 deg away
    hold_cmd = ctrl.step([], frame_size=frame_size, dt=0.1)
    assert hold_cmd.state == "turret_scan"
    assert abs(hold_cmd.right) <= 0.05

    # 2. Under-response boosts mouse_x_gain; overshoot across center damps it
    t_right = [{"bbox": (1042.0, 352.0, 1058.0, 368.0), "center": (1050.0, 360.0), "confidence": 0.9, "zone": "outdoor"}]
    ctrl.step(t_right, frame_size=frame_size, dt=0.1)
    t_sluggish = [{"bbox": (1037.0, 352.0, 1053.0, 368.0), "center": (1045.0, 360.0), "confidence": 0.9, "zone": "outdoor"}]
    ctrl.step(t_sluggish, frame_size=frame_size, dt=0.1)
    gain_boosted = ctrl.mouse_x_gain
    assert gain_boosted > 0.55

    t_over = [{"bbox": (572.0, 352.0, 588.0, 368.0), "center": (580.0, 360.0), "confidence": 0.9, "zone": "outdoor"}]
    ctrl.step(t_over, frame_size=frame_size, dt=0.1)
    gain_damped = ctrl.mouse_x_gain
    assert gain_damped < gain_boosted

    # 3. Round 1 center & zoom triggers both 'wide' and 'zoom' YOLO dataset samples, then starts Round 2
    centered = [{"bbox": (632.0, 352.0, 648.0, 368.0), "center": (640.0, 360.0), "confidence": 0.93, "zone": "outdoor"}]
    stages = []
    round2_cmd = None
    for _ in range(35):
        out = ctrl.step(centered, frame_size=frame_size, dt=0.1)
        if out.save_training_sample:
            stages.append(out.sample_stage)
            saved_path = collector.save_sample(raw_frame, centered, stage=out.sample_stage)
            assert saved_path is not None and saved_path.exists()
        if out.state == "turret_scan" and out.round_index == 2:
            round2_cmd = out
            break

    assert stages == ["wide", "zoom"]
    assert collector.saved_count == 2
    assert (tmp_path / "ds" / "classes.txt").read_text(encoding="utf-8").strip() == "soldier"
    lbl_files = sorted((tmp_path / "ds" / "labels").glob("*.txt"))
    assert len(lbl_files) == 2
    assert lbl_files[0].read_text(encoding="utf-8").startswith("0 0.500000 0.500000 ")
    assert round2_cmd is not None and not round2_cmd.done
    assert ctrl.mouse_x_gain == gain_damped

    # 4. Round 2 completes practice_rounds=2 -> done=True and calibration round-trips cleanly
    done_cmd = None
    for _ in range(35):
        out = ctrl.step(centered, frame_size=frame_size, dt=0.1)
        if out.done:
            done_cmd = out
            break

    assert done_cmd is not None
    assert done_cmd.state == "turret_complete"
    cal = ctrl.export_calibration()
    assert cal["rounds_completed"] == 2
    assert cal["total_confirmations"] == 2

    cal_file = tmp_path / "turret_cal.json"
    ctrl.save_calibration(cal_file)
    reloaded = SmartReconController(pattern="turret")
    assert reloaded.load_calibration(cal_file) is True
    assert abs(reloaded.mouse_x_gain - cal["mouse_x_gain"]) < 1e-4
    assert reloaded.wheel_down_sign == cal["wheel_down_sign"]


def test_sound_notifier_cooldown_tones_and_progress_bar() -> None:
    """Verify SoundNotifier detect cooldown, tones, mute flag, and Rich progress bar lifecycle."""
    recorded = []
    sound = SoundNotifier(
        enabled=True,
        detect_cooldown_s=1.2,
        beeper=lambda f, d: recorded.append((f, d)),
        async_play=False,
    )

    assert sound.play_target_detected(now=10.0) is True
    assert sound.play_target_detected(now=10.5) is False
    assert sound.play_target_detected(now=11.3) is True
    assert recorded == [(1050, 90), (1050, 90)]

    recorded.clear()
    assert sound.play_target_detected(count=2, now=11.5) is True
    assert recorded == [(1050, 90), (1050, 90)]

    recorded.clear()
    assert sound.play_target_detected(count=3, now=11.6) is True
    assert recorded == [(1050, 90), (1050, 90), (1050, 90)]
    assert sound.play_target_detected(count=3, now=11.7) is False

    sound.reset_detection_count()
    assert sound.play_target_detected(count=1, now=11.8) is False

    recorded.clear()
    assert sound.play_target_detected(count=10, now=13.5) is True
    assert len(recorded) == 6
    assert recorded == [(1050, 90)] * 6

    recorded.clear()
    assert sound.play_target_confirmed() is True
    assert recorded == [(1350, 80), (1750, 110)]

    recorded.clear()
    assert sound.play_complete() is True
    assert recorded == [(1050, 75), (1350, 75), (1850, 130)]

    muted = SoundNotifier(
        enabled=False,
        beeper=lambda f, d: recorded.append((f, d)),
        async_play=False,
    )
    recorded.clear()
    assert muted.play_target_detected(now=20.0) is False
    assert muted.play_target_confirmed() is False
    assert muted.play_complete() is False
    assert recorded == []

    with ReconConsoleProgress(total_targets=15, title="Тренировка турели", enabled=True, min_update_interval_s=0.0) as prog:
        prog.update(completed=1, status="захват", force=True)
        prog.update(completed=15, status="готово", force=True)

    with ReconConsoleProgress(total_targets=None, title="Камикадзе", enabled=True, min_update_interval_s=0.0) as prog:
        prog.update(completed=3, status="поиск")

    with ReconConsoleProgress(total_targets=4, enabled=False) as prog:
        prog.update(completed=2, status="выкл", force=True)


def test_stationary_roi_confirms_three_close_boats_and_avoids_deadlock() -> None:
    """Verify 3 closely spaced boats are confirmed in order, strong mouse kick applies, and stalls escape."""
    ctrl = SmartReconController(
        pattern="turret",
        stationary_roi=True,
        target_goal=3,
        practice_rounds=2,
        turret_aim_timeout_s=2.0,
    )
    frame_size = (1280, 720)

    # Minimum kick when slightly off-center + high upper clamp when far off-center
    near_edge = [{"bbox": (674.0, 352.0, 690.0, 368.0), "center": (682.0, 360.0), "confidence": 0.9, "zone": "outdoor"}]
    kick_cmd = ctrl.step(near_edge, frame_size=frame_size, dt=0.1)
    assert kick_cmd.state == "turret_aim"
    assert abs(kick_cmd.right) >= 0.079

    far_right = [{"bbox": (1192.0, 352.0, 1208.0, 368.0), "center": (1200.0, 360.0), "confidence": 0.9, "zone": "outdoor"}]
    fast_cmd = ctrl.step(far_right, frame_size=frame_size, dt=0.1)
    assert abs(fast_cmd.right) > 0.45

    ctrl.reset()
    confirmed_world_xs = []
    round2_reached = False
    pan_x = 0.0
    world_xs = [340.0, 480.0, 640.0]
    for _ in range(180):
        view = [
            {
                "bbox": (wx - pan_x - 8.0, 352.0, wx - pan_x + 8.0, 368.0),
                "center": (wx - pan_x, 360.0),
                "confidence": 0.90 + 0.01 * i,
                "zone": "outdoor",
            }
            for i, wx in enumerate(world_xs)
        ]
        cmd = ctrl.step(view, frame_size=frame_size, dt=0.1)
        if cmd.save_target_snapshot and cmd.locked_target is not None:
            confirmed_world_xs.append(round(float(cmd.locked_target["center"][0]) + pan_x, 0))
        if cmd.round_index == 2 and cmd.state == "turret_scan":
            round2_reached = True
            break
        pan_x += cmd.right * (640.0 / 1.5) * 0.1

    assert len(confirmed_world_xs) == 3
    assert set(confirmed_world_xs) == {340.0, 480.0, 640.0}
    assert round2_reached

    # Deadlock escape: target_goal=3 but only 1 boat ever seen -> advances round after 1.2s stall
    ctrl2 = SmartReconController(pattern="turret", stationary_roi=True, target_goal=3, practice_rounds=1)
    one_bot = [{"bbox": (632.0, 352.0, 648.0, 368.0), "center": (640.0, 360.0), "confidence": 0.95, "zone": "outdoor"}]
    escaped = False
    for _ in range(45):
        out = ctrl2.step(one_bot, frame_size=frame_size, dt=0.1)
        if out.done and out.state == "turret_complete":
            escaped = True
            break
    assert escaped

    # Empty-ROI active search: prolonged empty input triggers brisk sweep + downward gimbal nudge
    ctrl3 = SmartReconController(pattern="turret", stationary_roi=True, wheel_interval_s=0.12)
    empty_cmds = [ctrl3.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.1) for _ in range(15)]
    assert max(abs(c.right) for c in empty_cmds) >= 0.15
    assert any(c.wheel_notches == ctrl3.wheel_down_sign for c in empty_cmds)


def test_sector_sweep_oscillates_front_hemisphere_nods_pitch_and_advances_rounds() -> None:
    """Verify sector_sweep oscillates across front arc, alternates pitch at turnarounds, and advances rounds."""
    ctrl = SmartReconController(
        pattern="turret",
        sector_sweep=True,
        sector_sweep_half_span=0.5,
        target_goal=4,
        practice_rounds=2,
        turret_scan_rate=0.5,
        wheel_interval_s=0.05,
    )
    frame_size = (1280, 720)

    sweep1 = [ctrl.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.2) for _ in range(14)]
    assert sweep1[0].right > 0.0
    assert any(c.right < 0.0 for c in sweep1)
    assert any(c.wheel_notches == ctrl.wheel_down_sign for c in sweep1)

    sweep2 = [ctrl.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.2) for _ in range(26)]
    assert any(c.right > 0.0 for c in sweep2)
    assert any(c.wheel_notches == -ctrl.wheel_down_sign for c in sweep2)

    # Confirm 1 target then finish a 2-reversal empty pass -> round advances to 2 without stalling
    bot = [{"bbox": (632.0, 352.0, 648.0, 368.0), "center": (640.0, 360.0), "confidence": 0.92, "zone": "outdoor"}]
    unzoomed = False
    for _ in range(30):
        out = ctrl.step(bot, frame_size=frame_size, dt=0.1, sky_black_frac=0.2)
        if out.state == "turret_scan" and out.confirmed_count == 1:
            unzoomed = True
            break
    assert unzoomed

    round_advanced = False
    for _ in range(60):
        out = ctrl.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.2)
        if out.round_index == 2 and not out.done:
            round_advanced = True
            break
    assert round_advanced
    assert ctrl.export_calibration()["rounds_completed"] == 1


def test_sky_guard_self_reverses_when_stuck_in_dark_sky_and_ignores_target_switch_flip() -> None:
    """Verify target-switch immunity, verified-sign lock, self-reversing sky recovery, and 0.52 zoom abort."""
    frame_size = (1280, 720)

    # 1. Target-switch immunity: large sideways target switch (ex jump >= 0.12) never flips wheel_down_sign
    ctrl = SmartReconController(
        pattern="turret",
        wheel_down_sign=1,
        wheel_interval_s=0.1,
        auto_calibrate_wheel=True,
    )
    bot_a = [{"bbox": (632.0, 550.0, 648.0, 570.0), "center": (640.0, 560.0), "confidence": 0.9, "zone": "outdoor"}]
    cmd1 = ctrl.step(bot_a, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
    assert cmd1.state == "turret_aim"
    assert cmd1.wheel_notches == 1

    bot_b_switched = [{"bbox": (872.0, 640.0, 888.0, 660.0), "center": (880.0, 650.0), "confidence": 0.92, "zone": "outdoor"}]
    ctrl.step(bot_b_switched, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
    assert ctrl.wheel_down_sign == 1

    # 2. Verified-sign lock: after 2 pulses that reduce |ey|, noisy increase does NOT flip wheel_down_sign
    ctrl.reset()
    for y_pos in (560.0, 490.0, 440.0, 540.0):
        step_bot = [{"bbox": (632.0, y_pos - 8.0, 648.0, y_pos + 8.0), "center": (640.0, y_pos), "confidence": 0.92, "zone": "outdoor"}]
        ctrl.step(step_bot, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
        assert ctrl.wheel_down_sign == 1

    # 3. Dark-sky self-recovery (worsening sky): wrong -1 raises sky_black_frac 0.58 -> 0.72, flips to +1
    ctrl_sky = SmartReconController(
        pattern="turret",
        sector_sweep=True,
        wheel_down_sign=-1,
        wheel_interval_s=0.1,
    )
    c1 = ctrl_sky.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.58)
    assert c1.state == "turret_scan"
    assert c1.right == 0.0
    assert c1.wheel_notches == -1

    c2 = ctrl_sky.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.72)
    assert ctrl_sky.wheel_down_sign == 1
    assert c2.right == 0.0
    assert c2.wheel_notches == 1

    # 4. Dark-sky ceiling-pin recovery: pinned at sky_black_frac=0.95 for >= 2 pulses flips -1 -> +1
    ctrl_pin = SmartReconController(
        pattern="turret",
        wheel_down_sign=-1,
        wheel_interval_s=0.1,
    )
    ctrl_pin.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.95)
    ctrl_pin.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.95)
    p3 = ctrl_pin.step([], frame_size=frame_size, dt=0.1, sky_black_frac=0.95)
    assert ctrl_pin.wheel_down_sign == 1
    assert p3.wheel_notches == 1

    # 5. turret_zoom_in aborts without counting target if sky_black_frac reaches 0.58 (>= 0.52)
    ctrl_abort = SmartReconController(pattern="turret", target_goal=4)
    centered = [{"bbox": (632.0, 352.0, 648.0, 368.0), "center": (640.0, 360.0), "confidence": 0.92, "zone": "outdoor"}]
    z1 = ctrl_abort.step(centered, frame_size=frame_size, dt=0.1, sky_black_frac=0.1)
    assert z1.state == "turret_zoom_in"
    z2 = ctrl_abort.step(centered, frame_size=frame_size, dt=0.1, sky_black_frac=0.58)
    assert z2.state == "turret_zoom_out"
    assert z2.confirmed_count == 0


def test_level_360_horizontal_sweep_zero_wheel_zero_zoom_and_full_negatives(tmp_path: Path) -> None:
    """Verify level_360 holds horizon level (wheel=0, no E/Q zoom), completes 360 rounds, and saves full negatives."""
    import json
    from src.detection.clock_sectors import analyze_clock_sectors

    ctrl = SmartReconController(
        pattern="level_360",
        practice_rounds=2,
        mouse_sensitivity_px=100.0,
        level_circle_px=200.0,
        level_pan_step_px=50.0,
        level_pan_rate=0.25,
        level_settle_s=0.10,
        level_start_deg=90.0,
        level_tag="f2_mid",
    )
    frame_size = (960, 540)
    target_det = [{"bbox": (470.0, 260.0, 490.0, 280.0), "center": (480.0, 270.0), "confidence": 0.90, "zone": "outdoor"}]

    stages: list[str] = []
    headings: list[float] = []
    saw_round_2 = False
    done_cmd = None
    sweep_cursor = 0.0

    for _ in range(120):
        dets = target_det if sweep_cursor <= 180.0 else []
        cmd = ctrl.step(dets, frame_size=frame_size, dt=0.10, sky_black_frac=0.22)
        assert cmd.wheel_notches == 0
        assert cmd.key_press is None
        assert cmd.forward == 0.0
        assert cmd.up == 0.0
        assert cmd.yaw == 0.0
        assert cmd.right >= 0.0
        headings.append(cmd.heading_deg)
        sweep_cursor = 0.0 if (cmd.round_index == 2 and cmd.sweep_deg < 45.0) else cmd.sweep_deg
        if cmd.save_training_sample:
            stages.append(cmd.sample_stage)
        if cmd.round_index == 2 and not cmd.done:
            saw_round_2 = True
        if cmd.done:
            done_cmd = cmd
            break

    assert done_cmd is not None
    assert done_cmd.state == "level_complete"
    assert saw_round_2
    assert "f2_mid_pos" in stages
    assert "f2_mid_neg" in stages
    assert any(205.0 <= h <= 245.0 for h in headings)
    assert max(headings) >= 315.0
    assert ctrl.export_calibration()["rounds_completed"] == 2

    collector = ThermalSampleCollector(tmp_path / "floor2_ds")
    lit_frame = np.full((540, 960, 3), 95, dtype=np.uint8)
    empty_report = analyze_clock_sectors([], frame_size=frame_size)
    neg_path = collector.save_full_negative_sample(
        lit_frame, stage="f2_mid_neg", sector_report=empty_report
    )
    assert neg_path is not None and neg_path.exists() and "_f2_mid_neg" in neg_path.name
    assert (collector.labels_dir / f"{neg_path.stem}.txt").read_text(encoding="utf-8") == ""
    log_row = json.loads(collector.sector_log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert log_row["has_target"] is False
    assert log_row["sector"] == "full"

    dark_frame = np.full((540, 960, 3), 10, dtype=np.uint8)
    assert collector.save_full_negative_sample(dark_frame, stage="f2_mid_neg") is None
