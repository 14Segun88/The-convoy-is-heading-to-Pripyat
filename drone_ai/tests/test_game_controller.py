"""Unit tests for src.game_controller.GameController and control backends."""

from __future__ import annotations

import pytest

from src.game_controller import (
    DroneAction,
    DryRunBackend,
    GameController,
    GamepadDriverNotFoundError,
    VirtualGamepadBackend,
)
from src.utils.config import ControllerConfig


def test_dry_run_mapping_deadzone_and_clamping() -> None:
    """Verify Mode-2 axis pass-through, deadzone filtering, and [-1, 1] clamping."""
    cfg = ControllerConfig(backend="dry_run", smoothing_alpha=1.0, deadzone=0.05)
    with GameController(config=cfg) as ctrl:
        assert isinstance(ctrl.backend, DryRunBackend)

        axes = ctrl.move(0.8, -0.4, 0.5, 0.2)
        assert axes == pytest.approx((0.8, -0.4, 0.5, 0.2))
        assert ctrl.backend.last_axes == pytest.approx((0.8, -0.4, 0.5, 0.2))

        # Values within deadzone become 0.0; values beyond [-1, 1] clamp cleanly
        axes2 = ctrl.move(0.03, 2.5, -3.0, -0.04)
        assert axes2 == pytest.approx((0.0, 1.0, -1.0, 0.0))

    # Exiting context manager must reset axes to neutral
    assert ctrl.backend.reset_count >= 1
    assert ctrl.backend.last_axes == (0.0, 0.0, 0.0, 0.0)


def test_inversion_bias_and_ema_smoothing() -> None:
    """Verify axis inversion, throttle hover bias, and exponential smoothing."""
    cfg = ControllerConfig(
        backend="dry_run",
        smoothing_alpha=0.5,
        deadzone=0.0,
        invert_pitch=True,
        invert_yaw=True,
        throttle_hover_bias=0.2,
    )
    with GameController(config=cfg) as ctrl:
        first = ctrl.move(1.0, 0.0, 0.0, 0.6)
        # targets: (-1.0, 0.0, 0.2, -0.6); alpha=0.5 from 0 -> (-0.5, 0.0, 0.1, -0.3)
        assert first == pytest.approx((-0.5, 0.0, 0.1, -0.3))

        second = ctrl.move(1.0, 0.0, 0.0, 0.6)
        assert second == pytest.approx((-0.75, 0.0, 0.15, -0.45))


def test_execute_action_and_emergency_stop() -> None:
    """Verify DroneAction dispatch and emergency stop locking out further moves."""
    cfg = ControllerConfig(backend="dry_run", smoothing_alpha=1.0)
    with GameController(config=cfg) as ctrl:
        assert isinstance(ctrl.backend, DryRunBackend)

        ctrl.execute_action(DroneAction.THERMAL_VISION, duration=0.0)
        assert ctrl.backend.pressed_buttons == [("XUSB_GAMEPAD_Y", 0.0)]

        ctrl.execute_action(DroneAction.FORWARD, duration=0.0)
        assert ctrl.backend.history[-1] == pytest.approx((1.0, 0.0, 0.0, 0.0))
        assert ctrl.backend.last_axes == (0.0, 0.0, 0.0, 0.0)

        ctrl.move(0.9, 0.9, 0.9, 0.9)
        ctrl.trigger_emergency_stop()
        assert ctrl.emergency_stopped is True
        assert ctrl.backend.last_axes == (0.0, 0.0, 0.0, 0.0)

        # Further move commands must remain neutral until cleared
        blocked = ctrl.move(1.0, 1.0, 1.0, 1.0)
        assert blocked == (0.0, 0.0, 0.0, 0.0)
        assert ctrl.backend.last_axes == (0.0, 0.0, 0.0, 0.0)

        ctrl.clear_emergency_stop()
        resumed = ctrl.move(0.5, 0.0, 0.0, 0.0)
        assert resumed == pytest.approx((0.5, 0.0, 0.0, 0.0))


def test_missing_vigembus_driver_raises_clear_error() -> None:
    """Verify VirtualGamepadBackend raises GamepadDriverNotFoundError on bus error."""

    def _failing_factory() -> None:
        raise RuntimeError("VIGEM_ERROR_BUS_NOT_FOUND")

    with pytest.raises(GamepadDriverNotFoundError, match="ViGEmBus"):
        VirtualGamepadBackend(gamepad_factory=_failing_factory)


def test_throttle_pwm_default_unchanged_and_duty_tracking(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify default throttle_pwm_period_s=0.0 stays binary, while PWM accurately cycles W and releases safely."""
    import time
    import src.game_controller as gc_mod
    from src.game_controller import KeyboardMouseBackend

    class _ThreadSafeMockPDI:
        PAUSE = 0.0

        def __init__(self) -> None:
            self.events: list[tuple[str, str]] = []

        def keyDown(self, key: str) -> None:
            self.events.append(("down", key))

        def keyUp(self, key: str) -> None:
            self.events.append(("up", key))

    # 1. Default throttle_pwm_period_s == 0.0 -> binary continuous hold at 0.50 > axis_threshold
    pdi_def = _ThreadSafeMockPDI()
    kb_def = KeyboardMouseBackend(
        axis_threshold=0.15,
        require_game_focus=False,
        use_mouse_for_pitch_roll=True,
        throttle_pwm_period_s=0.0,
        pdi_module=pdi_def,
    )
    kb_def.set_axes(0.0, 0.0, 0.50, 0.0)
    assert "w" in kb_def.held_keys
    assert kb_def.last_throttle_duty == pytest.approx(1.0)
    assert pdi_def.events == [("down", "w")]
    kb_def.reset()

    # 2. Active PWM at 50% duty over ~0.32s alternates keyDown/keyUp and measures actual ON fraction ~0.50
    pdi_pwm = _ThreadSafeMockPDI()
    kb_pwm = KeyboardMouseBackend(
        axis_threshold=0.15,
        require_game_focus=False,
        use_mouse_for_pitch_roll=True,
        throttle_pwm_period_s=0.10,
        throttle_pwm_min_pulse_s=0.025,
        pdi_module=pdi_pwm,
    )
    try:
        kb_pwm.set_axes(0.0, 0.0, 0.50, 0.0)
        time.sleep(0.32)
        frac = kb_pwm.get_w_on_fraction()
        downs = [ev for ev in pdi_pwm.events if ev == ("down", "w")]
        ups = [ev for ev in pdi_pwm.events if ev == ("up", "w")]
        assert len(downs) >= 2 and len(ups) >= 2
        assert 0.35 <= frac <= 0.65, f"Measured W duty out of tolerance: {frac}"

        # 3. Updating duty in-place to 1.0 holds W continuously ON; 0.0 stops PWM cleanly
        kb_pwm.set_axes(0.0, 0.0, 1.0, 0.0)
        time.sleep(0.04)
        assert "w" in kb_pwm.held_keys
        kb_pwm.set_axes(0.0, 0.0, 0.0, 0.0)
        time.sleep(0.03)
        assert "w" not in kb_pwm.held_keys
    finally:
        kb_pwm.reset()

    # 4. GameController emergency stop (F12 path) and focus loss release W immediately
    pdi_safe = _ThreadSafeMockPDI()
    focused = {"ok": True}
    monkeypatch.setattr(gc_mod, "_is_game_window_focused", lambda _kw: focused["ok"])
    kb_safe = KeyboardMouseBackend(
        axis_threshold=0.15,
        require_game_focus=True,
        use_mouse_for_pitch_roll=True,
        throttle_pwm_period_s=0.10,
        throttle_pwm_min_pulse_s=0.025,
        pdi_module=pdi_safe,
    )
    ctrl = GameController(
        config=ControllerConfig(
            backend="keyboard_mouse",
            smoothing_alpha=1.0,
            deadzone=0.0,
            throttle_pwm_period_s=0.10,
        ),
        enable_emergency_stop=False,
        backend_instance=kb_safe,
    )
    try:
        ctrl.move(0.0, 0.0, 0.65, 0.0)
        time.sleep(0.06)
        ctrl.trigger_emergency_stop()
        assert "w" not in kb_safe.held_keys
        assert ctrl.get_telemetry()["w_held"] is False

        ctrl.clear_emergency_stop()
        ctrl.move(0.0, 0.0, 0.85, 0.0)
        time.sleep(0.06)
        focused["ok"] = False
        ctrl.move(0.0, 0.0, 0.85, 0.0)
        assert "w" not in kb_safe.held_keys
        assert ctrl.get_telemetry()["focus_ok"] is False

        # 5. Idle standby telemetry checks BEFORE move() must not dilute active W-const duty!
        focused["ok"] = True
        ctrl.reset_throttle_stats()
        assert kb_safe.get_w_on_fraction() == 0.0
        time.sleep(0.08)
        assert kb_safe.get_w_on_fraction() == 0.0
        ctrl_const = GameController(
            config=ControllerConfig(
                backend="keyboard_mouse",
                smoothing_alpha=1.0,
                deadzone=0.0,
                throttle_pwm_period_s=0.0,
            ),
            enable_emergency_stop=False,
            backend_instance=kb_def,
        )
        ctrl_const.reset_throttle_stats()
        assert ctrl_const.get_telemetry()["w_on_frac_actual"] == 0.0
        time.sleep(0.08)
        ctrl_const.move(0.0, 0.0, 0.80, 0.0)
        time.sleep(0.08)
        assert ctrl_const.get_telemetry()["w_on_frac_actual"] >= 0.95
    finally:
        ctrl.close()
        kb_def.reset()
