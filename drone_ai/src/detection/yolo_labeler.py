"""Core utilities for fast local desktop YOLO bounding-box labeling and rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np

HEADER_H: int = 54

CLASS_COLORS_BGR: Dict[int, Tuple[int, int, int]] = {
    0: (40, 40, 245),    # soldier / highrise_9 (red)
    1: (0, 220, 255),    # window_opening / wide_building (yellow)
    2: (245, 210, 30),   # boat / key_building (cyan)
    3: (60, 210, 70),    # building / soldier (green)
    4: (20, 140, 255),   # vehicle / aa_system (orange)
    5: (0, 140, 255),    # pickup_aa (deep orange)
    6: (235, 95, 245),   # minigun (magenta)
    7: (255, 225, 50),   # stugna_p (bright sky-cyan)
    8: (55, 55, 255),    # district_p6 (bright red)
}

_SEMANTIC_COLORS_BGR: Dict[str, Tuple[int, int, int]] = {
    "highrise_9": (40, 40, 245),     # red
    "wide_building": (0, 220, 255),  # yellow
    "key_building": (245, 195, 25),  # blue
    "window": (50, 220, 65),         # green
    "room": (15, 145, 255),          # orange
    "staircase": (240, 80, 245),     # magenta
    "entrance": (255, 235, 120),     # light cyan
}


def get_class_color_bgr(cls_id: int, cls_name: str = "") -> Tuple[int, int, int]:
    """Resolve BGR color by semantic class name first, then numeric index fallback."""
    key = cls_name.strip().lower()
    if key in _SEMANTIC_COLORS_BGR:
        return _SEMANTIC_COLORS_BGR[key]
    return CLASS_COLORS_BGR.get(int(cls_id), (200, 200, 200))


_IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
_BoxPixel = Tuple[int, float, float, float, float]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def load_classes(classes_path: Union[str, Path]) -> List[str]:
    """Read non-empty stripped class names from classes.txt."""
    path = Path(classes_path)
    if not path.exists():
        raise FileNotFoundError(f"classes.txt not found: {path}")
    classes = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not classes:
        raise ValueError(f"No classes found in {path}")
    return classes


def list_batch_images(batch_dir: Union[str, Path]) -> List[Path]:
    """List batch images prioritizing confirmed indoor kills, excluding previews/contact sheets."""
    root = Path(batch_dir)
    if not root.exists():
        return []
    images: List[Path] = []
    for p in root.iterdir():
        if not p.is_file() or p.suffix.lower() not in _IMAGE_EXTS:
            continue
        low = p.name.lower()
        if low.startswith("contact_sheet") or low.startswith("_preview"):
            continue
        images.append(p)
    images.sort(
        key=lambda p: (
            0
            if p.name.lower().startswith("kill_indoor_")
            else (1 if p.name.lower().startswith("kill_") else 2),
            p.name.lower(),
        )
    )
    return images


def load_yolo_boxes(label_path: Union[str, Path], img_w: int, img_h: int) -> List[_BoxPixel]:
    """Load YOLO normalized cls cx cy bw bh labels into pixel (cls_id, x1, y1, x2, y2) boxes."""
    path = Path(label_path)
    if not path.exists() or img_w <= 0 or img_h <= 0:
        return []
    boxes: List[_BoxPixel] = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = raw.strip().split()
        if len(parts) != 5:
            continue
        try:
            cls_id = int(float(parts[0]))
            cx = float(parts[1]) * img_w
            cy = float(parts[2]) * img_h
            bw = float(parts[3]) * img_w
            bh = float(parts[4]) * img_h
        except ValueError:
            continue
        x1 = _clamp(cx - 0.5 * bw, 0.0, float(img_w))
        y1 = _clamp(cy - 0.5 * bh, 0.0, float(img_h))
        x2 = _clamp(cx + 0.5 * bw, 0.0, float(img_w))
        y2 = _clamp(cy + 0.5 * bh, 0.0, float(img_h))
        if (x2 - x1) >= 2.0 and (y2 - y1) >= 2.0:
            boxes.append((cls_id, x1, y1, x2, y2))
    return boxes


def save_yolo_boxes(
    label_path: Union[str, Path],
    boxes: Sequence[_BoxPixel],
    img_w: int,
    img_h: int,
    write_empty: bool = False,
    delete_if_empty: bool = False,
) -> bool:
    """Write pixel bounding boxes in YOLO normalized format, optionally handling empty annotations."""
    path = Path(label_path)
    if img_w <= 0 or img_h <= 0:
        return False

    lines: List[str] = []
    for cls_id, raw_x1, raw_y1, raw_x2, raw_y2 in boxes:
        x1 = _clamp(min(raw_x1, raw_x2), 0.0, float(img_w))
        x2 = _clamp(max(raw_x1, raw_x2), 0.0, float(img_w))
        y1 = _clamp(min(raw_y1, raw_y2), 0.0, float(img_h))
        y2 = _clamp(max(raw_y1, raw_y2), 0.0, float(img_h))
        bw = x2 - x1
        bh = y2 - y1
        if bw < 2.0 or bh < 2.0:
            continue
        cx = (x1 + 0.5 * bw) / float(img_w)
        cy = (y1 + 0.5 * bh) / float(img_h)
        nw = bw / float(img_w)
        nh = bh / float(img_h)
        lines.append(f"{int(cls_id)} {cx:.6f} {cy:.6f} {nw:.6f} {nh:.6f}")

    if not lines:
        if write_empty:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8", newline="\n")
            return True
        if delete_if_empty and path.exists():
            path.unlink()
        return False

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return True


def find_first_unlabeled_index(images: Sequence[Path]) -> int:
    """Return index of first image lacking a sibling .txt label file, or 0."""
    for idx, img_path in enumerate(images):
        if not img_path.with_suffix(".txt").exists():
            return idx
    return 0


def delete_box_at_point(boxes: Sequence[_BoxPixel], x: float, y: float) -> List[_BoxPixel]:
    """Remove the smallest-area box containing (x, y), or the last box if none contain it."""
    items = list(boxes)
    if not items:
        return []
    hits: List[Tuple[float, int]] = []
    for idx, (_cls_id, x1, y1, x2, y2) in enumerate(items):
        if min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
            area = abs(x2 - x1) * abs(y2 - y1)
            hits.append((area, idx))
    if hits:
        _, victim = min(hits, key=lambda item: (item[0], -item[1]))
        items.pop(victim)
    else:
        items.pop()
    return items


_KEY_ACTION_MAP: Dict[int, str] = {
    # Empty / background frame: 0, E/e, RU 'у'/'У' (physical E), RU 'е'/'Е' (phonetic)
    ord("0"): "empty",
    ord("e"): "empty",
    ord("E"): "empty",
    243: "empty",
    211: "empty",
    229: "empty",
    197: "empty",
    # Save & next: Space, Enter, Right Arrow (Win/X11), D/d, RU 'в'/'В'
    32: "next",
    13: "next",
    2555904: "next",
    65363: "next",
    ord("d"): "next",
    ord("D"): "next",
    226: "next",
    194: "next",
    # Save & prev: Left Arrow (Win/X11), A/a, RU 'ф'/'Ф'
    2424832: "prev",
    65361: "prev",
    ord("a"): "prev",
    ord("A"): "prev",
    244: "prev",
    212: "prev",
    # Undo last box: Backspace, Z/z, RU 'я'/'Я' (cp1251 255/223)
    8: "undo",
    ord("z"): "undo",
    ord("Z"): "undo",
    255: "undo",
    223: "undo",
    # Clear all boxes: X/x, RU 'ч'/'Ч'
    ord("x"): "clear",
    ord("X"): "clear",
    247: "clear",
    215: "clear",
    # Copy from previous frame: C/c, RU 'с'/'С'
    ord("c"): "copy_prev",
    ord("C"): "copy_prev",
    241: "copy_prev",
    209: "copy_prev",
    # Save & quit: Esc, Q/q, RU 'й'/'Й'
    27: "quit",
    ord("q"): "quit",
    ord("Q"): "quit",
    233: "quit",
    201: "quit",
}


def map_labeler_key(raw_key: int, num_classes: int) -> Optional[Tuple[str, Optional[int]]]:
    """Map raw OpenCV waitKeyEx code across EN, RU (cp1251), and layout-free keys."""
    if int(raw_key) < 0:
        return None
    code = int(raw_key)
    if ord("1") <= code <= ord("9"):
        cls_idx = code - ord("1")
        return ("class", cls_idx) if cls_idx < int(num_classes) else None
    act = _KEY_ACTION_MAP.get(code)
    return (act, None) if act is not None else None


def render_labeler_frame(
    image_bgr: np.ndarray,
    boxes: Sequence[_BoxPixel],
    classes: Sequence[str],
    active_class_id: int,
    img_index: int,
    total_images: int,
    labeled_count: int,
    filename: str,
    draft_box: Optional[Tuple[float, float, float, float]] = None,
    has_empty_marker: bool = False,
) -> np.ndarray:
    """Compose a (H + 54, W, 3) BGR labeler frame with non-overlapping header and class overlays."""
    arr = np.asarray(image_bgr, dtype=np.uint8)
    img_h, img_w = int(arr.shape[0]), int(arr.shape[1])
    canvas = np.zeros((img_h + HEADER_H, img_w, 3), dtype=np.uint8)
    canvas[:HEADER_H, :, :] = (24, 28, 36)
    canvas[HEADER_H:, :, :] = arr

    cls_idx = max(0, min(len(classes) - 1, int(active_class_id))) if classes else 0
    cls_name = classes[cls_idx] if classes else f"cls_{cls_idx}"
    active_color = get_class_color_bgr(cls_idx, cls_name)

    status_tag = " [EMPTY-OK]" if (has_empty_marker and not boxes) else ""
    line1 = (
        f"[{img_index + 1}/{max(1, total_images)}] {filename}{status_tag} | "
        f"Labeled: {labeled_count}/{max(1, total_images)} | "
        f"Active: [{cls_idx + 1}] {cls_name}"
    )
    cls_max = min(9, max(1, len(classes)))
    line2 = f"LMB=box  RMB/Bksp=undo  X=clear  C=copy  1-{cls_max}=class  Space/->=next  <-=prev  0/E=empty  Esc/Q=quit"
    cv2.putText(canvas, line1, (10, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.54, active_color, 1, cv2.LINE_AA)
    cv2.putText(canvas, line2, (10, 43), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (205, 212, 224), 1, cv2.LINE_AA)

    for cls_id, raw_x1, raw_y1, raw_x2, raw_y2 in boxes:
        x1 = int(round(_clamp(min(raw_x1, raw_x2), 0.0, float(img_w - 1))))
        x2 = int(round(_clamp(max(raw_x1, raw_x2), 0.0, float(img_w - 1))))
        y1 = int(round(_clamp(min(raw_y1, raw_y2), 0.0, float(img_h - 1)))) + HEADER_H
        y2 = int(round(_clamp(max(raw_y1, raw_y2), 0.0, float(img_h - 1)))) + HEADER_H
        label = classes[cls_id] if 0 <= int(cls_id) < len(classes) else str(cls_id)
        color = get_class_color_bgr(int(cls_id), label)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
        ty = max(HEADER_H + 14, y1 - 4)
        cv2.putText(canvas, label, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.48, color, 1, cv2.LINE_AA)

    if draft_box is not None:
        dx1, dy1, dx2, dy2 = draft_box
        x1 = int(round(_clamp(min(dx1, dx2), 0.0, float(img_w - 1))))
        x2 = int(round(_clamp(max(dx1, dx2), 0.0, float(img_w - 1))))
        y1 = int(round(_clamp(min(dy1, dy2), 0.0, float(img_h - 1)))) + HEADER_H
        y2 = int(round(_clamp(max(dy1, dy2), 0.0, float(img_h - 1)))) + HEADER_H
        cv2.rectangle(canvas, (x1, y1), (x2, y2), active_color, 1)

    return canvas
