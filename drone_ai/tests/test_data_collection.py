"""Tests for ScreenshotCollector, Keyboard+Mouse inputs, FlightDemoRecorder, and YOLO templates."""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from src.data_collection.flight_recorder import (
    FlightDemoRecorder,
    InputSnapshot,
    _RAWINPUT,
    _RAWINPUTHEADER,
    _RAWMOUSE,
    inputs_to_action,
)
from src.data_collection.screenshot_collector import ScreenshotCollector
from src.game_controller import KeyboardMouseBackend
from src.navigation.tactical_map import TacticalMap
from src.screen_capture import ScreenCapture
from src.utils.config import PROJECT_ROOT


def test_yolo_template_and_classes_consistency() -> None:
    """Verify YOLO dataset YAML and classes.txt define matching 14 Map-1 classes."""
    yaml_path = PROJECT_ROOT / "configs" / "yolo_coastal_village.yaml"
    classes_path = PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"
    assert yaml_path.exists()
    assert classes_path.exists()

    with yaml_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    lines = [ln.strip() for ln in classes_path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    assert data["nc"] == len(lines) == 14
    for idx, name in enumerate(lines):
        assert data["names"][idx] == name


def test_screenshot_collector_sequential_and_dedup(tmp_path: Path) -> None:
    """Verify ScreenshotCollector numbers files sequentially and skips duplicates."""
    frame_a = np.full((120, 160, 3), 100, dtype=np.uint8)
    frame_b = np.full((120, 160, 3), 150, dtype=np.uint8)
    state = {"img": frame_a}

    with ScreenCapture(
        target_size=(160, 120),
        auto_detect_window=False,
        frame_source=lambda: state["img"],
    ) as cap:
        collector = ScreenshotCollector(save_dir=tmp_path, screen_capture=cap, min_frame_diff=5.0)
        p1 = collector.capture_one(tag="manual")
        assert p1 is not None and p1.name == "img_00001.jpg"

        # Identical frame skipped in burst mode
        p_dup = collector.capture_one(tag="burst", skip_if_similar=True)
        assert p_dup is None

        # Changed frame saved as next index
        state["img"] = frame_b
        p2 = collector.capture_one(tag="burst", skip_if_similar=True)
        assert p2 is not None and p2.name == "img_00002.jpg"

    # Re-instantiating resumes at img_00003
    with ScreenCapture(
        target_size=(160, 120),
        auto_detect_window=False,
        frame_source=lambda: frame_a,
    ) as cap2:
        collector2 = ScreenshotCollector(save_dir=tmp_path, screen_capture=cap2)
        p3 = collector2.capture_one(tag="manual")
        assert p3 is not None and p3.name == "img_00003.jpg"

    meta_lines = (tmp_path / "metadata.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(meta_lines) == 3


def test_inputs_to_action_and_raw_structs() -> None:
    """Verify keyboard+mouse action mapping and x64 RawInput struct sizes."""
    # Upward mouse (negative dy) -> positive forward_pitch; right mouse -> positive roll
    act = inputs_to_action(["w", "d"], mouse_dx=20, mouse_dy=-40, mouse_scale=40.0, scheme="keyboard_mouse")
    assert act == pytest.approx((1.0, 0.5, 1.0, 1.0))

    # Camera zoom keys (Q/E) must NOT trigger yaw steering in keyboard_mouse mode
    assert inputs_to_action(["q"], 0, 0, scheme="keyboard_mouse") == pytest.approx((0.0, 0.0, 0.0, 0.0))
    assert inputs_to_action(["e"], 0, 0, scheme="keyboard_mouse") == pytest.approx((0.0, 0.0, 0.0, 0.0))

    act_kb = inputs_to_action(["s", "a", "space", "q"], mouse_dx=99, mouse_dy=99, scheme="keyboard")
    assert act_kb == pytest.approx((-1.0, -1.0, 1.0, -1.0))

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(_RAWINPUTHEADER) == 24
        assert ctypes.sizeof(_RAWMOUSE) == 24
        assert ctypes.sizeof(_RAWINPUT) == 48


def test_keyboard_mouse_backend_with_mocks() -> None:
    """Verify KeyboardMouseBackend sends W/S/A/D keys and relative mouse deltas."""
    events = []
    mouse_moves = []

    class FakePdi:
        PAUSE = 0.0

        @staticmethod
        def keyDown(k: str) -> None:
            events.append(("down", k))

        @staticmethod
        def keyUp(k: str) -> None:
            events.append(("up", k))

    backend = KeyboardMouseBackend(
        use_mouse_for_pitch_roll=True,
        mouse_sensitivity_px=20.0,
        mouse_mover=lambda dx, dy: mouse_moves.append((dx, dy)),
        pdi_module=FakePdi,
    )
    backend.set_axes(forward_pitch=0.5, right_roll=-0.5, throttle=1.0, yaw=-1.0)
    assert ("down", "w") in events
    assert ("down", "a") in events
    assert mouse_moves[-1] == (-10, -10)

    backend.reset()
    assert ("up", "w") in events
    assert ("up", "a") in events


def test_flight_demo_recorder_saves_session(tmp_path: Path) -> None:
    """Verify FlightDemoRecorder records frames, actions, raw logs, and keyframes."""
    tmap = TacticalMap.default_coastal_village()
    step_num = {"i": 0}

    def _frame_src() -> np.ndarray:
        step_num["i"] += 1
        return np.full((84, 84, 3), min(220, 80 + step_num["i"] * 10), dtype=np.uint8)

    def _input_src() -> InputSnapshot:
        return InputSnapshot(keys=("w",), mouse_dx=4, mouse_dy=-12, action=(0.3, 0.1, 1.0, 0.0))

    with ScreenCapture(target_size=(84, 84), auto_detect_window=False, frame_source=_frame_src) as cap:
        rec = FlightDemoRecorder(
            tactical_map=tmap,
            output_root=tmp_path,
            screen_capture=cap,
            fps=20.0,
            input_source=_input_src,
        )
        rec.record_step(tag="port_crane")
        rec.record_step()
        rec.record_step()
        session_dir = rec.save_session()

    frames = np.load(session_dir / "frames.npy")
    actions = np.load(session_dir / "actions.npy")
    assert frames.shape == (3, 84, 84, 3)
    assert frames.dtype == np.uint8
    assert actions.shape == (3, 4)
    assert actions.dtype == np.float32
    assert (session_dir / "raw_inputs.jsonl").exists()
    summary = json.loads((session_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["total_frames"] == 3
    assert len(summary["anchors"]) == 1
    assert (session_dir / summary["anchors"][0]["file"]).exists()
