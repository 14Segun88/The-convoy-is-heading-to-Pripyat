"""CLI for recording human Keyboard + Mouse road flights into BC & Map demos."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.data_collection.flight_recorder import FlightDemoRecorder
from src.navigation.tactical_hud import TacticalHUDDisplay
from src.navigation.tactical_map import TacticalMap
from src.screen_capture import ScreenCapture
from src.utils.config import PROJECT_ROOT


def parse_args() -> argparse.Namespace:
    """Parse CLI options for flight demonstration recording."""
    parser = argparse.ArgumentParser(
        description="Record Keyboard+Mouse flight demos over Map 1 roads (F7 REC/PAUSE, F6 tag, F12 save)."
    )
    parser.add_argument(
        "--map",
        type=str,
        default=str(PROJECT_ROOT / "configs" / "maps" / "coastal_village.yaml"),
        help="Path to tactical map YAML.",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=20.0,
        help="Recording rate in Hz (default: 20).",
    )
    parser.add_argument(
        "--mouse-scale",
        type=float,
        default=40.0,
        help="Raw mouse counts corresponding to full stick deflection (default: 40.0).",
    )
    parser.add_argument(
        "--scheme",
        choices=("keyboard_mouse", "keyboard"),
        default="keyboard_mouse",
        help="Control mapping scheme (default: keyboard_mouse).",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=1,
        help="Fallback monitor index if game window is not detected.",
    )
    parser.add_argument(
        "--show-hud",
        action="store_true",
        help="Show floating Tactical HUD window (Battleship grid + Clock).",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "demos"),
        help="Root directory for recorded demonstration sessions.",
    )
    return parser.parse_args()


def main() -> int:
    """Run interactive flight demonstration recording session."""
    args = parse_args()
    tmap = TacticalMap.from_yaml(args.map)
    hud = TacticalHUDDisplay(show_window=args.show_hud) if args.show_hud else None

    with ScreenCapture(
        monitor_index=args.monitor,
        target_size=(84, 84),
        auto_detect_window=True,
    ) as cap:
        recorder = FlightDemoRecorder(
            tactical_map=tmap,
            output_root=args.out_dir,
            screen_capture=cap,
            fps=args.fps,
            mouse_scale=args.mouse_scale,
            scheme=args.scheme,
            hud_display=hud,
        )
        src_desc = f"window '{cap.window_rect.title}'" if cap.window_rect else f"monitor[{args.monitor}]"
        print(
            f"FlightDemoRecorder ready | map='{tmap.name}' | source={src_desc} | "
            f"scheme={args.scheme} | fps={args.fps}"
        )
        session_dir = recorder.run_interactive()
        print(f"Saved flight demonstration to: {session_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
