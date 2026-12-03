"""CLI for collecting high-resolution game screenshots for YOLO object & road labeling."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.data_collection.screenshot_collector import ScreenshotCollector
from src.screen_capture import ScreenCapture
from src.utils.config import PROJECT_ROOT


def parse_args() -> argparse.Namespace:
    """Parse CLI options for screenshot dataset collection."""
    parser = argparse.ArgumentParser(
        description="Collect labeled screenshots from FPV Kamikaze Drone (F9 manual, F8 burst, F12 exit)."
    )
    parser.add_argument(
        "--map",
        type=str,
        default="coastal_village",
        help="Map subfolder name under data/screenshots/ (default: coastal_village).",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=None,
        help="Optional explicit output directory overriding --map.",
    )
    parser.add_argument(
        "--size",
        type=int,
        nargs=2,
        default=[1280, 720],
        metavar=("WIDTH", "HEIGHT"),
        help="Saved screenshot resolution (default: 1280 720).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.5,
        help="Auto-burst interval in seconds when F8 is active (default: 1.5).",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=1,
        help="Fallback monitor index if game window is not detected (default: 1).",
    )
    parser.add_argument(
        "--auto-burst",
        action="store_true",
        help="Start immediately with auto-burst mode enabled.",
    )
    parser.add_argument(
        "--format",
        choices=("jpg", "png"),
        default="jpg",
        help="Output image format (default: jpg).",
    )
    return parser.parse_args()


def main() -> int:
    """Launch interactive screenshot collection session."""
    args = parse_args()
    out_dir = Path(args.out_dir) if args.out_dir else PROJECT_ROOT / "data" / "screenshots" / args.map

    with ScreenCapture(
        monitor_index=args.monitor,
        target_size=(args.size[0], args.size[1]),
        auto_detect_window=True,
    ) as cap:
        collector = ScreenshotCollector(
            save_dir=out_dir,
            screen_capture=cap,
            image_format=args.format,
        )
        src_desc = f"window '{cap.window_rect.title}'" if cap.window_rect else f"monitor[{args.monitor}]"
        print(f"ScreenshotCollector ready | source={src_desc} | dir={out_dir}")
        count = collector.run_interactive(
            burst_interval_s=args.interval,
            auto_burst=args.auto_burst,
        )
        print(f"Done. Saved {count} screenshot(s) in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
