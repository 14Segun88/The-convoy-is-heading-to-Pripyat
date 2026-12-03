"""Diagnostic and calibration CLI for Stage 1 environment, capture, and gamepad."""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
from pathlib import Path
import subprocess
import sys
import time
from typing import Optional

from mss.exception import ScreenShotError
from PIL import Image
import torch

from src.game_controller import (
    GamepadDriverNotFoundError,
    VirtualGamepadBackend,
    find_vigembus_installer,
)
from src.screen_capture import ScreenCapture, find_game_window
from src.utils.config import CaptureConfig, PathsConfig


def check_vigembus_status() -> tuple[bool, str]:
    """Query Windows Service Manager for ViGEmBus driver state."""
    if sys.platform != "win32":
        return False, "ViGEmBus is only supported on Windows."
    try:
        proc = subprocess.run(
            ["sc.exe", "query", "ViGEmBus"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        installed = proc.returncode == 0 and "RUNNING" in out.upper()
        return installed, out
    except Exception as exc:
        return False, str(exc)


def run_check_env() -> None:
    """Print Python, CUDA GPU, packages, ViGEmBus driver, monitors, and game window."""
    print("=== 1. Python & PyTorch CUDA ===")
    print(f"Python:         {sys.version.split()[0]} ({sys.executable})")
    print(f"PyTorch:        {torch.__version__}")
    cuda_ok = torch.cuda.is_available()
    print(f"CUDA available: {cuda_ok}", end="")
    if cuda_ok:
        gpu_name = torch.cuda.get_device_name(0)
        x = torch.ones((64, 64), device="cuda")
        checksum = float((x @ x).sum().item())
        print(f" ({gpu_name}, kernel_check={checksum:.0f})")
    else:
        print()

    print("\n=== 2. Key Packages ===")
    for pkg in ("gymnasium", "stable_baselines3", "cv2", "mss", "vgamepad", "pydirectinput", "pynput", "win32gui"):
        try:
            mod = importlib.import_module(pkg)
            ver = getattr(mod, "__version__", "installed")
            print(f"  OK   {pkg:20s} {ver}")
        except RuntimeError as exc:
            if pkg == "vgamepad" and "VIGEM_ERROR_BUS_NOT_FOUND" in str(exc):
                try:
                    ver = importlib.metadata.version("vgamepad")
                except Exception:
                    ver = "installed"
                print(f"  OK   {pkg:20s} {ver} (driver ViGEmBus not installed yet)")
            else:
                print(f"  MISS {pkg:20s} ({exc})")
        except Exception as exc:
            print(f"  MISS {pkg:20s} ({exc})")

    print("\n=== 3. ViGEmBus Virtual Gamepad Driver ===")
    vg_ok, vg_msg = check_vigembus_status()
    installer = find_vigembus_installer()
    if vg_ok:
        print("  ViGEmBus status: RUNNING (OK)")
    else:
        print("  ViGEmBus status: NOT INSTALLED / NOT RUNNING")
        first_line = vg_msg.splitlines()[0] if vg_msg else ""
        if first_line:
            print(f"  sc.exe output:   {first_line}")
        if installer:
            print(f"  Bundled setup:   {installer}")
        else:
            print("  Install ViGEmBusSetup_x64.exe from https://github.com/nefarius/ViGEmBus/releases")

    print("\n=== 4. Monitors & Game Window ===")
    cap_cfg = CaptureConfig()
    with ScreenCapture(
        monitor_index=cap_cfg.monitor_index,
        target_size=cap_cfg.target_size,
        window_title_keywords=cap_cfg.window_title_keywords,
        auto_detect_window=False,
    ) as cap:
        for i, mon in enumerate(cap.get_monitors()):
            print(f"  Monitor[{i}]: {mon}")

    win = find_game_window(cap_cfg.window_title_keywords)
    if win is not None:
        print(f"  Game window: FOUND -> '{win.title}' ({win.left}, {win.top}, {win.width}x{win.height})")
    else:
        print("  Game window: not found (will fall back to primary monitor during capture)")


def run_bench_capture(monitor: int, frames: int) -> None:
    """Benchmark live capture FPS and save a sample RGB screenshot."""
    print(f"\n=== Capture Benchmark ({frames} frames, monitor={monitor}) ===")
    cap_cfg = CaptureConfig(monitor_index=monitor)
    paths = PathsConfig()
    out_dir = Path(paths.screenshot_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sample_path = out_dir / "calibration_sample.png"

    with ScreenCapture(
        monitor_index=cap_cfg.monitor_index,
        target_size=cap_cfg.target_size,
        window_title_keywords=cap_cfg.window_title_keywords,
        auto_detect_window=True,
    ) as cap:
        source = (
            f"window '{cap.window_rect.title}'"
            if cap.window_rect is not None
            else f"monitor[{cap.monitor_index}]"
        )
        try:
            sample = cap.capture()
            stats = cap.benchmark(n_frames=frames)
            Image.fromarray(sample).save(sample_path)
        except (ScreenShotError, PermissionError) as exc:
            print(f"  Capture source: {source}")
            print(
                "  WARN: Windows GDI BitBlt access denied (screen is locked, "
                "UAC/admin window is active, or shell is non-interactive)."
            )
            print(f"  Details: {exc}")
            print(
                "  Run directly in an unlocked Windows PowerShell window:\n"
                "    D:\\venvs\\drone_ai\\Scripts\\python.exe calibrate_stage1.py --bench-capture"
            )
            return

    print(f"  Capture source: {source}")
    print(f"  Frame shape:    {sample.shape}, dtype={sample.dtype}")
    print(
        f"  Throughput:     {stats['fps']:.1f} FPS "
        f"(avg={stats['avg_ms']:.2f} ms, p95={stats['p95_ms']:.2f} ms)"
    )
    print(f"  Saved sample:   {sample_path}")


def run_test_gamepad(delay_seconds: float = 0.0) -> int:
    """Perform a short virtual Xbox 360 stick sweep and reset to neutral."""
    print("\n=== Virtual Xbox 360 Gamepad Stick Sweep ===")
    try:
        backend = VirtualGamepadBackend()
    except GamepadDriverNotFoundError as exc:
        print(f"  ERROR: {exc}")
        return 1

    try:
        delay = max(0.0, float(delay_seconds))
        if delay > 0.0:
            print(f"  Switch to the game window now! Starting in {delay:.0f}s...", flush=True)
            rem = int(round(delay))
            for sec in range(rem, 0, -1):
                print(f"    {sec}...", flush=True)
                time.sleep(1.0)
        print("  Sweeping virtual Xbox 360 sticks (watch if the drone reacts in-game):", flush=True)
        steps = (
            ("THROTTLE (Left Stick Y = +0.55)", (0.0, 0.0, 0.55, 0.0)),
            ("PITCH DOWN (Right Stick Y = -0.45)", (-0.45, 0.0, 0.55, 0.0)),
            ("ROLL RIGHT (Right Stick X = +0.35)", (0.0, 0.35, 0.55, 0.0)),
            ("YAW RIGHT (Left Stick X = +0.50)", (0.0, 0.0, 0.55, 0.50)),
            ("CENTER / NEUTRAL", (0.0, 0.0, 0.0, 0.0)),
        )
        hold_s = 0.7 if delay > 0.0 else 0.4
        for label, axes in steps:
            backend.set_axes(*axes)
            print(f"    {label} -> axes={axes}", flush=True)
            time.sleep(hold_s)
        print("  Gamepad test completed and centered.", flush=True)
    finally:
        backend.close()
    return 0


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for calibration and diagnostics."""
    parser = argparse.ArgumentParser(
        description="Stage 1 diagnostics & calibration for FPV Kamikaze Drone AI."
    )
    parser.add_argument("--check-env", action="store_true", help="Check Python, CUDA, ViGEmBus, and windows.")
    parser.add_argument("--bench-capture", action="store_true", help="Run live capture FPS benchmark.")
    parser.add_argument("--test-gamepad", action="store_true", help="Sweep virtual Xbox 360 sticks.")
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=0.0,
        help="Optional countdown before --test-gamepad so you can focus the game window.",
    )
    parser.add_argument("--monitor", type=int, default=1, help="Fallback monitor index for capture benchmark.")
    parser.add_argument("--frames", type=int, default=60, help="Number of frames for capture benchmark.")
    return parser.parse_args()


def main() -> int:
    """Execute requested calibration diagnostics."""
    args = parse_args()
    run_all_default = not (args.check_env or args.bench_capture or args.test_gamepad)

    if args.check_env or run_all_default:
        run_check_env()
    if args.bench_capture or run_all_default:
        run_bench_capture(monitor=args.monitor, frames=args.frames)
    if args.test_gamepad:
        return run_test_gamepad(delay_seconds=args.delay_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
