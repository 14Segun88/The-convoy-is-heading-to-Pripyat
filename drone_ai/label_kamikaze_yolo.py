"""Fast local resume-capable desktop YOLO box labeler for Kamikaze RGB batches."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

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

_BoxPixel = Tuple[int, float, float, float, float]


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for the local desktop YOLO box labeler."""
    parser = argparse.ArgumentParser(
        description="Fast local desktop YOLO bounding-box labeler with auto-resume."
    )
    parser.add_argument(
        "--dir",
        type=str,
        default=r"D:\drone_ai_demos\kamikaze_rgb_yolo_batch1",
        help="Folder containing cropped RGB images to label.",
    )
    parser.add_argument(
        "--classes",
        type=str,
        default=r"D:\drone_ai_demos\kamikaze_rgb_yolo_batch1\classes.txt",
        help="Path to classes.txt.",
    )
    parser.add_argument(
        "--default-class",
        type=int,
        default=1,
        help="Initial 0-based active class index (default: 1 = window_opening).",
    )
    parser.add_argument(
        "--start-index",
        type=int,
        default=None,
        help="Optional 0-based start image index (default: auto-resume at first unlabeled frame).",
    )
    return parser.parse_args()


def _load_bgr(image_path: Path) -> np.ndarray:
    rgb = np.asarray(Image.open(image_path).convert("RGB"), dtype=np.uint8)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _count_labeled_and_boxes(images: List[Path]) -> Tuple[int, int]:
    labeled = 0
    total_boxes = 0
    for img in images:
        lbl = img.with_suffix(".txt")
        if lbl.exists():
            labeled += 1
            total_boxes += sum(1 for line in lbl.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())
    return labeled, total_boxes


def main() -> int:
    """Run interactive OpenCV YOLO labeling loop."""
    args = parse_args()
    classes = load_classes(args.classes)
    images = list_batch_images(args.dir)
    if not images:
        raise FileNotFoundError(f"No labelable images found in {args.dir}")

    active_class = max(0, min(len(classes) - 1, int(args.default_class)))
    resume_file = Path(args.dir) / ".resume_index.txt"
    if args.start_index is not None:
        idx = max(0, min(len(images) - 1, int(args.start_index)))
    else:
        all_have_labels = all(p.with_suffix(".txt").exists() for p in images)
        if all_have_labels and resume_file.exists():
            try:
                idx = max(0, min(len(images) - 1, int(resume_file.read_text(encoding="utf-8").strip())))
            except Exception:
                idx = 0
        else:
            idx = find_first_unlabeled_index(images)

    def _persist_resume_index(cur_i: int) -> None:
        try:
            if Path(args.dir).exists():
                resume_file.write_text(str(int(cur_i)), encoding="utf-8")
        except Exception:
            pass

    state: Dict[str, object] = {
        "boxes": [],
        "dragging": False,
        "start_xy": (0.0, 0.0),
        "curr_xy": (0.0, 0.0),
        "img_w": 1,
        "img_h": 1,
        "active_class": active_class,
        "dirty": False,
    }

    def _clamp_img_xy(raw_x: int, raw_y: int) -> Tuple[float, float]:
        iw = float(state["img_w"])
        ih = float(state["img_h"])
        ix = max(0.0, min(iw - 1.0, float(raw_x)))
        iy = max(0.0, min(ih - 1.0, float(raw_y) - float(HEADER_H)))
        return ix, iy

    def _on_mouse(event: int, x: int, y: int, _flags: int, _param: object) -> None:
        ix, iy = _clamp_img_xy(x, y)
        if event == cv2.EVENT_LBUTTONDOWN:
            if y < HEADER_H:
                return
            state["dragging"] = True
            state["start_xy"] = (ix, iy)
            state["curr_xy"] = (ix, iy)
        elif event == cv2.EVENT_MOUSEMOVE and state["dragging"]:
            state["curr_xy"] = (ix, iy)
        elif event == cv2.EVENT_LBUTTONUP and state["dragging"]:
            state["dragging"] = False
            sx, sy = state["start_xy"]  # type: ignore[misc]
            if abs(ix - sx) >= 6.0 and abs(iy - sy) >= 6.0:
                boxes_list: List[_BoxPixel] = state["boxes"]  # type: ignore[assignment]
                boxes_list.append(
                    (int(state["active_class"]), min(sx, ix), min(sy, iy), max(sx, ix), max(sy, iy))
                )
                state["dirty"] = True
        elif event == cv2.EVENT_RBUTTONDOWN:
            if y < HEADER_H:
                return
            boxes_list = state["boxes"]  # type: ignore[assignment]
            updated = delete_box_at_point(boxes_list, ix, iy)
            if len(updated) != len(boxes_list):
                state["boxes"] = updated
                state["dirty"] = True

    win_name = "Kamikaze RGB YOLO Labeler"
    cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(win_name, _on_mouse)

    loaded_idx = -1
    img_bgr: Optional[np.ndarray] = None
    has_empty_marker = False

    try:
        while True:
            if idx != loaded_idx or img_bgr is None:
                img_path = images[idx]
                img_bgr = _load_bgr(img_path)
                ih, iw = int(img_bgr.shape[0]), int(img_bgr.shape[1])
                state["img_w"] = iw
                state["img_h"] = ih
                lbl_path = img_path.with_suffix(".txt")
                boxes = load_yolo_boxes(lbl_path, iw, ih)
                has_empty_marker = lbl_path.exists() and len(boxes) == 0
                state["boxes"] = boxes
                state["dragging"] = False
                state["dirty"] = False
                loaded_idx = idx
                cv2.resizeWindow(win_name, iw, ih + HEADER_H)

            labeled_count, _ = _count_labeled_and_boxes(images)
            draft_box = None
            if state["dragging"]:
                sx, sy = state["start_xy"]  # type: ignore[misc]
                cx, cy = state["curr_xy"]  # type: ignore[misc]
                draft_box = (sx, sy, cx, cy)

            rendered = render_labeler_frame(
                img_bgr,
                boxes=state["boxes"],  # type: ignore[arg-type]
                classes=classes,
                active_class_id=int(state["active_class"]),
                img_index=idx,
                total_images=len(images),
                labeled_count=labeled_count,
                filename=images[idx].name,
                draft_box=draft_box,
                has_empty_marker=has_empty_marker,
            )
            cv2.imshow(win_name, rendered)
            raw_key = cv2.waitKeyEx(20)
            try:
                if cv2.getWindowProperty(win_name, cv2.WND_PROP_VISIBLE) < 1:
                    boxes_list = state["boxes"]  # type: ignore[assignment]
                    if boxes_list or state["dirty"]:
                        save_yolo_boxes(
                            images[idx].with_suffix(".txt"),
                            boxes_list,
                            int(state["img_w"]),
                            int(state["img_h"]),
                            write_empty=False,
                            delete_if_empty=bool(state["dirty"] and not has_empty_marker),
                        )
                    break
            except Exception:
                pass

            mapped = map_labeler_key(raw_key, len(classes))
            if mapped is None:
                continue
            action, cls_arg = mapped

            if action == "class" and cls_arg is not None:
                state["active_class"] = cls_arg
                continue

            if action == "undo":
                boxes_list = state["boxes"]  # type: ignore[assignment]
                if boxes_list:
                    boxes_list.pop()
                    state["dirty"] = True
                continue

            if action == "clear":
                if state["boxes"]:
                    state["boxes"] = []
                    state["dirty"] = True
                has_empty_marker = False
                continue

            if action == "copy_prev" and idx > 0:
                prev_path = images[idx - 1].with_suffix(".txt")
                prev_boxes = load_yolo_boxes(prev_path, int(state["img_w"]), int(state["img_h"]))
                if prev_boxes:
                    state["boxes"] = list(prev_boxes)
                    state["dirty"] = True
                    has_empty_marker = False
                continue

            if action == "empty":
                save_yolo_boxes(
                    images[idx].with_suffix(".txt"),
                    [],
                    int(state["img_w"]),
                    int(state["img_h"]),
                    write_empty=True,
                )
                if idx + 1 < len(images):
                    idx += 1
                    _persist_resume_index(idx)
                else:
                    loaded_idx = -1
                    _persist_resume_index(idx)
                    print(f"Reached last image ({len(images)}/{len(images)}). Press Q or Esc to finish.")
                continue

            if action == "next":
                boxes_list = state["boxes"]  # type: ignore[assignment]
                if boxes_list or state["dirty"]:
                    save_yolo_boxes(
                        images[idx].with_suffix(".txt"),
                        boxes_list,
                        int(state["img_w"]),
                        int(state["img_h"]),
                        write_empty=False,
                        delete_if_empty=bool(state["dirty"] and not has_empty_marker),
                    )
                if idx + 1 < len(images):
                    idx += 1
                    _persist_resume_index(idx)
                else:
                    _persist_resume_index(idx)
                    print(f"Reached last image ({len(images)}/{len(images)}). Press Q or Esc to finish or Left/A to go back.")
                continue

            if action == "prev":
                boxes_list = state["boxes"]  # type: ignore[assignment]
                if boxes_list or state["dirty"]:
                    save_yolo_boxes(
                        images[idx].with_suffix(".txt"),
                        boxes_list,
                        int(state["img_w"]),
                        int(state["img_h"]),
                        write_empty=False,
                        delete_if_empty=bool(state["dirty"] and not has_empty_marker),
                    )
                idx = max(0, idx - 1)
                _persist_resume_index(idx)
                continue

            if action == "quit":
                boxes_list = state["boxes"]  # type: ignore[assignment]
                if boxes_list or state["dirty"]:
                    save_yolo_boxes(
                        images[idx].with_suffix(".txt"),
                        boxes_list,
                        int(state["img_w"]),
                        int(state["img_h"]),
                        write_empty=False,
                        delete_if_empty=bool(state["dirty"] and not has_empty_marker),
                    )
                _persist_resume_index(idx)
                break
    finally:
        cv2.destroyAllWindows()

    labeled_count, total_boxes = _count_labeled_and_boxes(images)
    print(f"Labeling saved: {labeled_count}/{len(images)} frames, {total_boxes} boxes -> {args.dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
