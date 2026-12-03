"""CLI for running the Live Reconnaissance HUD & 'Princess Exam' detection evaluator."""

from __future__ import annotations

import argparse
from pathlib import Path
import time
from typing import Optional

import cv2

from run_recon_kamikaze import _exclude_window_from_capture
from src.detection.dataset_tools import DEFAULT_CLASSES_PATH
from src.detection.live_evaluator import PrincessExamEvaluator, print_rich_summary
from src.detection.yolo_trainer import TargetDetector
from src.screen_capture import ScreenCapture
from src.utils.config import PROJECT_ROOT

DEFAULT_MANIFEST_PATH: Path = PROJECT_ROOT / "data" / "poligon_manifest.json"


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for live or offline YOLO accuracy evaluation."""
    parser = argparse.ArgumentParser(
        description="Run live 'Princess HUD' overlay or offline YOLO accuracy exam."
    )
    parser.add_argument(
        "--weights",
        type=str,
        required=True,
        help="Path to trained YOLO .pt weights (e.g. drone_ai/data/models/yolo/coastal_v1/weights/best.pt).",
    )
    parser.add_argument(
        "--mode",
        choices=("live", "images"),
        default="live",
        help="Evaluation mode: live game window HUD or offline images folder (default: live).",
    )
    parser.add_argument(
        "--images-dir",
        type=str,
        default=None,
        help="Image folder path when --mode images is selected.",
    )
    parser.add_argument(
        "--labels-dir",
        type=str,
        default=None,
        help="Optional YOLO .txt labels folder for Precision/Recall %% in --mode images.",
    )
    parser.add_argument(
        "--classes",
        type=str,
        default=str(DEFAULT_CLASSES_PATH),
        help="Path to ordered classes.txt.",
    )
    parser.add_argument(
        "--manifest",
        type=str,
        default=str(DEFAULT_MANIFEST_PATH),
        help="Optional poligon_manifest.json path ('none' to disable).",
    )
    parser.add_argument("--conf", type=float, default=0.35, help="Detection confidence threshold (default: 0.35).")
    parser.add_argument("--imgsz", type=int, default=640, help="YOLO inference size (default: 640).")
    parser.add_argument(
        "--size",
        type=int,
        nargs=2,
        default=[960, 540],
        metavar=("WIDTH", "HEIGHT"),
        help="Live capture/display window resolution (default: 960 540).",
    )
    parser.add_argument("--monitor", type=int, default=1, help="Fallback monitor index (default: 1).")
    parser.add_argument(
        "--max-frames",
        type=int,
        default=None,
        help="Optional maximum frame count before auto-stopping in live mode.",
    )
    parser.add_argument("--no-window", action="store_true", help="Disable OpenCV preview window.")
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "logs"),
        help="Directory for exam JSON reports and best annotated snapshot.",
    )
    return parser.parse_args()


def _resolve_manifest(raw: Optional[str]) -> Optional[Path]:
    if raw is None or raw.strip().lower() == "none":
        return None
    cand = Path(raw)
    return cand if cand.exists() else None


def _run_live(args: argparse.Namespace, evaluator: PrincessExamEvaluator) -> int:
    stop_flag = {"stop": False}
    listener = None
    try:
        from pynput import keyboard

        def _on_press(key: object) -> None:
            if key == keyboard.Key.f12:
                stop_flag["stop"] = True

        listener = keyboard.Listener(on_press=_on_press)
        listener.start()
    except Exception:
        listener = None

    win_name = "Princess Exam HUD (F12 / Q exit)"
    affinity_applied = False
    try:
        with ScreenCapture(
            monitor_index=args.monitor,
            target_size=(args.size[0], args.size[1]),
            auto_detect_window=True,
        ) as cap:
            src_desc = (
                f"window '{cap.window_rect.title}'"
                if cap.window_rect is not None
                else f"monitor[{args.monitor}]"
            )
            print(f"Princess Exam live HUD started | source={src_desc} | press F12 or Q to finish")
            prev_t = time.perf_counter()
            ema_fps = 0.0

            while not stop_flag["stop"]:
                frame_rgb = cap.capture()
                now = time.perf_counter()
                dt = max(1e-4, now - prev_t)
                prev_t = now
                inst_fps = 1.0 / dt
                ema_fps = inst_fps if ema_fps == 0.0 else (0.8 * ema_fps + 0.2 * inst_fps)

                _, annotated_rgb = evaluator.process_frame(frame_rgb, fps=ema_fps)

                if not args.no_window:
                    cv2.imshow(win_name, cv2.cvtColor(annotated_rgb, cv2.COLOR_RGB2BGR))
                    key = cv2.waitKey(1) & 0xFF
                    if not affinity_applied:
                        affinity_applied = _exclude_window_from_capture(win_name)
                    if key in (ord("q"), ord("Q"), 27):
                        stop_flag["stop"] = True

                if args.max_frames is not None and evaluator.frames_total >= args.max_frames:
                    break
    except KeyboardInterrupt:
        pass
    finally:
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass
        if not args.no_window:
            try:
                cv2.destroyAllWindows()
            except Exception:
                pass

    report = evaluator.build_report()
    print_rich_summary(report)
    saved = evaluator.save_artifacts(args.out_dir, report, prefix="exam_live")
    print(f"Saved report: {saved['report']}")
    if "snapshot" in saved:
        print(f"Saved best HUD snapshot: {saved['snapshot']}")
    return 0


def _run_images(args: argparse.Namespace, evaluator: PrincessExamEvaluator) -> int:
    if not args.images_dir:
        raise ValueError("--images-dir is required when --mode images is used.")
    report = evaluator.evaluate_labeled_folder(
        images_dir=args.images_dir,
        labels_dir=args.labels_dir,
        classes_file=args.classes,
    )
    print_rich_summary(report)
    saved = evaluator.save_artifacts(args.out_dir, report, prefix="exam_images")
    print(f"Saved report: {saved['report']}")
    if "snapshot" in saved:
        print(f"Saved best HUD snapshot: {saved['snapshot']}")
    return 0


def main() -> int:
    """Load YOLO detector and run live HUD or offline folder accuracy exam."""
    args = parse_args()
    detector = TargetDetector(model_path=args.weights)
    evaluator = PrincessExamEvaluator(
        detector=detector,
        conf_threshold=args.conf,
        imgsz=args.imgsz,
        manifest_path=_resolve_manifest(args.manifest),
    )
    if args.mode == "images":
        return _run_images(args, evaluator)
    return _run_live(args, evaluator)


if __name__ == "__main__":
    raise SystemExit(main())
