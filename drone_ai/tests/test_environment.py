"""Unit and Gymnasium compliance tests for DroneNavigationEnv."""

from __future__ import annotations

from gymnasium.utils.env_checker import check_env
import numpy as np

from src.game_controller import GameController
from src.navigation.environment import DroneNavigationEnv
from src.screen_capture import ScreenCapture
from src.utils.config import ControllerConfig, EnvConfig


def test_gymnasium_check_env_mock() -> None:
    """Validate DroneNavigationEnv(mode='mock') passes Gymnasium env_checker."""
    env_cfg = EnvConfig(mode="mock", max_steps=50)
    env = DroneNavigationEnv(env_config=env_cfg, render_mode="rgb_array")
    try:
        check_env(env, skip_render_check=False)
    finally:
        env.close()


def test_red_mask_ignores_white_sky_and_detects_pure_red() -> None:
    """Verify true-red mask does not false-trigger on white sky and catches red crashes."""
    white_sky = np.full((84, 84, 3), 255, dtype=np.uint8)
    pure_red = np.zeros((84, 84, 3), dtype=np.uint8)
    pure_red[:, :] = [240, 10, 10]

    env_cfg = EnvConfig(
        mode="live",
        step_interval_s=0.0,
        reset_wait_s=0.0,
        crash_consecutive_frames=2,
        frozen_consecutive_frames=100,
    )
    current_frame = {"img": white_sky}
    cap = ScreenCapture(
        target_size=(84, 84),
        auto_detect_window=False,
        frame_source=lambda: current_frame["img"],
    )
    ctrl = GameController(config=ControllerConfig(backend="dry_run"), enable_emergency_stop=False)
    env = DroneNavigationEnv(
        env_config=env_cfg,
        screen_capture=cap,
        controller=ctrl,
    )
    try:
        assert env.compute_red_ratio(white_sky) == 0.0
        assert env.compute_red_ratio(pure_red) == 1.0

        env.reset()
        _, _, terminated, _, info = env.step(np.zeros(4, dtype=np.float32))
        assert not terminated
        assert info["red_ratio"] == 0.0

        # Two consecutive pure-red frames must terminate as a crash
        current_frame["img"] = pure_red
        _, _, term1, _, _ = env.step(np.zeros(4, dtype=np.float32))
        assert not term1
        _, reward2, term2, _, info2 = env.step(np.zeros(4, dtype=np.float32))
        assert term2 is True
        assert info2["crashed"] is True
        assert reward2 < 0.0
    finally:
        env.close()


def test_black_static_frozen_and_emergency_stop_detectors() -> None:
    """Verify black-screen, static-noise, frozen-frame, and emergency-stop termination."""
    black = np.full((84, 84, 3), 5, dtype=np.uint8)
    rng = np.random.default_rng(42)
    gray_noise = rng.integers(0, 256, size=(84, 84), dtype=np.uint8)
    static_rgb = np.stack([gray_noise, gray_noise, gray_noise], axis=-1)
    calm = np.full((84, 84, 3), 120, dtype=np.uint8)

    env_cfg = EnvConfig(
        mode="live",
        step_interval_s=0.0,
        reset_wait_s=0.0,
        crash_consecutive_frames=1,
        frozen_consecutive_frames=3,
    )
    state = {"img": calm}
    cap = ScreenCapture(
        target_size=(84, 84),
        auto_detect_window=False,
        frame_source=lambda: state["img"],
    )
    ctrl = GameController(config=ControllerConfig(backend="dry_run"), enable_emergency_stop=False)
    env = DroneNavigationEnv(env_config=env_cfg, screen_capture=cap, controller=ctrl)
    try:
        assert env.is_black_screen(black) is True
        assert env.is_black_screen(calm) is False
        assert env.is_static_noise(static_rgb) is True
        assert env.is_static_noise(calm) is False

        # Frozen static calm frame truncates after 3 steps
        env.reset()
        for idx in range(3):
            _, _, term, trunc, info = env.step(np.zeros(4, dtype=np.float32))
            assert term is False
            assert trunc is (idx == 2)
        assert info["frozen_truncated"] is True

        # Black screen terminates immediately when crash_consecutive_frames=1
        env.reset()
        state["img"] = black
        _, _, term_b, _, info_b = env.step(np.zeros(4, dtype=np.float32))
        assert term_b is True
        assert info_b["is_black"] is True

        # Static noise terminates immediately
        env.reset()
        state["img"] = static_rgb
        _, _, term_s, _, info_s = env.step(np.zeros(4, dtype=np.float32))
        assert term_s is True
        assert info_s["is_static"] is True

        # Emergency stop truncates immediately without stepping
        env.reset()
        state["img"] = calm
        ctrl.trigger_emergency_stop()
        _, _, term_e, trunc_e, info_e = env.step(np.ones(4, dtype=np.float32))
        assert term_e is False
        assert trunc_e is True
        assert info_e["emergency_stopped"] is True
    finally:
        env.close()
