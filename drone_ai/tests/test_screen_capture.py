"""Unit and live smoke tests for src.screen_capture.ScreenCapture."""

from __future__ import annotations

from mss.exception import ScreenShotError
import numpy as np
import pytest

from src.screen_capture import ScreenCapture


def test_mock_bgra_to_rgb_and_resize() -> None:
    """Verify BGRA->RGB color swap and resizing to (640, 480) and (84, 84)."""
    # BGRA: B=10, G=50, R=200, A=255 -> RGB should be [200, 50, 10]
    raw = np.zeros((120, 200, 4), dtype=np.uint8)
    raw[:, :] = [10, 50, 200, 255]

    with ScreenCapture(target_size=(640, 480), auto_detect_window=False, frame_source=lambda: raw) as cap:
        frame = cap.capture()
        assert frame.shape == (480, 640, 3)
        assert frame.dtype == np.uint8
        assert tuple(frame[0, 0]) == (200, 50, 10)

    with ScreenCapture(target_size=(84, 84), auto_detect_window=False, frame_source=lambda: raw) as cap_rl:
        frame_rl = cap_rl.capture()
        assert frame_rl.shape == (84, 84, 3)
        assert frame_rl.dtype == np.uint8


def test_grayscale_normalize_and_roi() -> None:
    """Verify ROI cropping, grayscale channel shape, and [0, 1] normalization."""
    raw = np.zeros((100, 100, 3), dtype=np.uint8)
    raw[20:60, 30:70] = [255, 255, 255]

    with ScreenCapture(
        target_size=(40, 40),
        auto_detect_window=False,
        grayscale=True,
        normalize=True,
        roi=(30, 20, 40, 40),
        frame_source=lambda: raw,
    ) as cap:
        frame = cap.capture()
        assert frame.shape == (40, 40, 1)
        assert frame.dtype == np.float32
        assert float(frame.min()) == pytest.approx(1.0)
        assert float(frame.max()) == pytest.approx(1.0)


def test_capture_region_and_fps_benchmark() -> None:
    """Verify capture_region returns unresized crop and benchmark reports positive FPS."""
    raw = np.zeros((100, 160, 4), dtype=np.uint8)
    raw[10:30, 20:50] = [30, 60, 90, 255]

    with ScreenCapture(target_size=(84, 84), auto_detect_window=False, frame_source=lambda: raw) as cap:
        crop = cap.capture_region(20, 10, 30, 20)
        assert crop.shape == (20, 30, 3)
        assert tuple(crop[0, 0]) == (90, 60, 30)

        stats = cap.benchmark(n_frames=10)
        assert stats["frames"] == 10.0
        assert stats["fps"] > 0.0
        assert stats["avg_ms"] >= 0.0
        assert cap.get_fps() > 0.0


def test_live_desktop_capture_smoke() -> None:
    """Verify live desktop capture yields expected RGB shape and > 20 FPS."""
    with ScreenCapture(monitor_index=1, target_size=(640, 480), auto_detect_window=False) as cap:
        try:
            frame = cap.capture()
            assert frame.shape == (480, 640, 3)
            assert frame.dtype == np.uint8
            stats = cap.benchmark(n_frames=15)
            assert stats["fps"] > 20.0
        except (ScreenShotError, PermissionError) as exc:
            pytest.skip(
                f"Live GDI screen capture unavailable in current session (locked/non-interactive desktop): {exc}"
            )


def test_preserve_hot_peaks_keeps_tiny_window_target_on_downscale() -> None:
    """Verify preserve_hot_peaks retains 2x2 window targets while rejecting isolated 1x1 film grain."""
    raw = np.full((180, 320, 3), 100, dtype=np.uint8)
    raw[20, 20] = 240  # isolated 1x1 grain speck should stay smoothed
    raw[80:94, 150:166] = 40  # dark building window interior
    raw[86:88, 157:159] = 235  # 2x2 warm silhouette inside window

    with ScreenCapture(
        target_size=(160, 90),
        auto_detect_window=False,
        preserve_hot_peaks=False,
        frame_source=lambda: raw,
    ) as cap_std:
        smeared = cap_std.capture()

    with ScreenCapture(
        target_size=(160, 90),
        auto_detect_window=False,
        preserve_hot_peaks=True,
        frame_source=lambda: raw,
    ) as cap_peak:
        preserved = cap_peak.capture()

    assert int(smeared[40:48, 74:84, 0].max()) < 160
    assert int(preserved[40:48, 74:84, 0].max()) >= 220
    assert int(preserved[8:13, 8:13, 0].max()) < 160
    assert int(preserved[10, 60, 0]) == 100


def test_prefer_dxgi_fallback_and_frame_source_safety() -> None:
    """Verify prefer_dxgi stays safe with mock frame_source and cleanly handles disabled/empty DXGI regions."""
    raw = np.zeros((180, 320, 3), dtype=np.uint8)
    raw[:, :] = [15, 25, 35]
    with ScreenCapture(
        target_size=(160, 90),
        auto_detect_window=False,
        prefer_dxgi=True,
        dxgi_target_fps=60,
        frame_source=lambda: raw,
    ) as cap:
        out = cap.capture()
        assert out.shape == (90, 160, 3)
        assert cap.capture_backend == "mss"
        assert cap._ensure_dxcam({"left": 0, "top": 0, "width": 8, "height": 8}) is False


def test_resolve_dxcam_device_output_multigpu() -> None:
    """Verify dual-GPU dxcam output resolution maps monitor geometry to exact (device_idx, output_idx)."""
    class _FakeDxcam:
        @staticmethod
        def output_info() -> str:
            return (
                "Device[0] Output[0]: Res:(1440, 900) Rot:0 Primary:True\n"
                "Device[1] Output[0]: Res:(1920, 1080) Rot:0 Primary:False\n"
            )

    assert ScreenCapture._resolve_dxcam_device_output(
        _FakeDxcam, {"width": 1920, "height": 1080, "is_primary": False}
    ) == (1, 0)
    assert ScreenCapture._resolve_dxcam_device_output(
        _FakeDxcam, {"width": 1440, "height": 900, "is_primary": True}
    ) == (0, 0)
