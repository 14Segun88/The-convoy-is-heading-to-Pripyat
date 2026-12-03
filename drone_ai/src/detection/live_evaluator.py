"""Live reconnaissance HUD overlay and 'Princess Exam' military vs civilian accuracy evaluator."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
from PIL import Image, ImageDraw
from rich.console import Console
from rich.table import Table

from ..navigation.tactical_hud import _load_font
from .dataset_tools import DEFAULT_CLASSES_PATH, load_classes
from .yolo_trainer import TargetDetector

MILITARY_CLASSES = frozenset(
    {"soldier", "vehicle", "btr", "boat", "quad_moto", "reb", "air_defense"}
)
ROAD_CLASSES = frozenset({"road"})
CIVILIAN_CLASSES = frozenset(
    {"landmark_crane", "landmark_tank", "landmark_lighthouse", "building", "pole", "pier"}
)

CATEGORY_COLORS_RGB: Dict[str, Tuple[int, int, int]] = {
    "military": (239, 68, 68),
    "civilian": (59, 130, 246),
    "road": (34, 197, 94),
    "other": (234, 179, 8),
}

CATEGORY_LABELS_RU: Dict[str, str] = {
    "military": "ВОЕН",
    "civilian": "ГРАЖД",
    "road": "ДОРОГА",
    "other": "ОБЪЕКТ",
}


def classify_category(class_name: str) -> str:
    """Map a YOLO class name to macro-category ('military', 'civilian', 'road', or 'other')."""
    if class_name in MILITARY_CLASSES:
        return "military"
    if class_name in ROAD_CLASSES:
        return "road"
    if class_name in CIVILIAN_CLASSES:
        return "civilian"
    return "other"


def compute_iou_xyxy(
    box_a: Tuple[float, float, float, float],
    box_b: Tuple[float, float, float, float],
) -> float:
    """Compute Intersection-over-Union (IoU) between two (x1, y1, x2, y2) boxes."""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)
    inter_w = max(0.0, inter_x2 - inter_x1)
    inter_h = max(0.0, inter_y2 - inter_y1)
    inter_area = inter_w * inter_h
    if inter_area <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter_area
    return float(inter_area / union) if union > 1e-9 else 0.0


def load_yolo_gt_boxes(
    label_path: Path,
    img_w: int,
    img_h: int,
    class_names: Sequence[str],
) -> List[Dict[str, Any]]:
    """Parse a YOLO .txt label file into pixel-space ground-truth dictionaries."""
    boxes: List[Dict[str, Any]] = []
    if not label_path.exists():
        return boxes

    for raw in label_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 5:
            continue
        cls_id = int(parts[0])
        cx, cy, bw, bh = (float(v) for v in parts[1:])
        x1 = max(0.0, (cx - bw * 0.5) * img_w)
        y1 = max(0.0, (cy - bh * 0.5) * img_h)
        x2 = min(float(img_w), (cx + bw * 0.5) * img_w)
        y2 = min(float(img_h), (cy + bh * 0.5) * img_h)
        cls_name = class_names[cls_id] if 0 <= cls_id < len(class_names) else str(cls_id)
        boxes.append(
            {
                "bbox": (x1, y1, x2, y2),
                "class": cls_id,
                "class_name": cls_name,
                "category": classify_category(cls_name),
            }
        )
    return boxes


def _measure_text(draw: ImageDraw.ImageDraw, text: str, font: Any) -> Tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1])


def render_detection_hud(
    frame_rgb: np.ndarray,
    detections: Sequence[Mapping[str, Any]],
    fps: float = 0.0,
    summary_hint: Optional[str] = None,
) -> np.ndarray:
    """Draw color-coded military/civilian/road bounding boxes and Cyrillic HUD banner."""
    img = Image.fromarray(np.asarray(frame_rgb, dtype=np.uint8)).convert("RGB")
    img_w, img_h = img.size
    draw = ImageDraw.Draw(img)

    font_banner = _load_font(15, bold=True)
    font_label = _load_font(13, bold=True)

    counts = {"military": 0, "civilian": 0, "road": 0, "other": 0}
    banner_h = 30

    for det in detections:
        cls_name = str(det.get("class_name", det.get("class", "unknown")))
        conf = float(det.get("confidence", 0.0))
        cat = classify_category(cls_name)
        counts[cat] = counts.get(cat, 0) + 1
        color = CATEGORY_COLORS_RGB[cat]
        prefix = CATEGORY_LABELS_RU[cat]

        x1, y1, x2, y2 = (float(v) for v in det["bbox"])
        x1_i = max(0, min(img_w - 1, int(round(x1))))
        y1_i = max(0, min(img_h - 1, int(round(y1))))
        x2_i = max(x1_i + 1, min(img_w, int(round(x2))))
        y2_i = max(y1_i + 1, min(img_h, int(round(y2))))

        draw.rectangle([x1_i, y1_i, x2_i, y2_i], outline=color, width=2)

        label_text = (
            f"ДОРОГА {conf * 100:.0f}%"
            if cat == "road"
            else f"{prefix}: {cls_name} {conf * 100:.0f}%"
        )
        tw, th = _measure_text(draw, label_text, font_label)
        pad_x, pad_y = 4, 2
        badge_w = tw + pad_x * 2
        badge_h = th + pad_y * 2

        bx1 = max(0, min(img_w - badge_w, x1_i))
        by1 = y1_i - badge_h if y1_i - badge_h >= banner_h else min(img_h - badge_h, max(banner_h, y1_i + 2))
        draw.rectangle([bx1, by1, bx1 + badge_w, by1 + badge_h], fill=color)
        draw.text((bx1 + pad_x, by1 + pad_y - 1), label_text, fill=(255, 255, 255), font=font_label)

    # Top banner drawn after boxes so header remains crisp and legible
    draw.rectangle([0, 0, img_w, banner_h], fill=(15, 23, 42))
    banner_text = (
        f"Принцесса HUD | FPS: {fps:.1f} | Военные: {counts['military']} | "
        f"Гражданские: {counts['civilian']} | Дорога: {counts['road']}"
    )
    if summary_hint:
        banner_text += f" | {summary_hint}"
    draw.text((10, 6), banner_text, fill=(241, 245, 249), font=font_banner)

    return np.asarray(img, dtype=np.uint8)


def _pr_stats(tp: int, fp: int, fn: int) -> Dict[str, Any]:
    prec = (100.0 * tp / (tp + fp)) if (tp + fp) > 0 else 0.0
    rec = (100.0 * tp / (tp + fn)) if (tp + fn) > 0 else 0.0
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0.0 else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision_pct": round(prec, 2),
        "recall_pct": round(rec, 2),
        "f1_pct": round(f1, 2),
    }


def _match_detections_per_class(
    preds: Sequence[Mapping[str, Any]],
    gts: Sequence[Mapping[str, Any]],
    iou_threshold: float,
) -> Tuple[int, int, int, List[int], List[int]]:
    """Greedy IoU matching restricted to exact same class_name; return counts & matched indices."""
    sorted_pred_idx = sorted(
        range(len(preds)), key=lambda idx: float(preds[idx].get("confidence", 0.0)), reverse=True
    )
    matched_gt: set[int] = set()
    matched_pred: set[int] = set()

    for p_idx in sorted_pred_idx:
        pred = preds[p_idx]
        p_cls = str(pred["class_name"])
        best_iou = iou_threshold
        best_gt = -1
        for g_idx, gt in enumerate(gts):
            if g_idx in matched_gt or str(gt["class_name"]) != p_cls:
                continue
            iou = compute_iou_xyxy(tuple(pred["bbox"]), tuple(gt["bbox"]))
            if iou >= best_iou:
                best_iou = iou
                best_gt = g_idx
        if best_gt >= 0:
            matched_gt.add(best_gt)
            matched_pred.add(p_idx)

    tp = len(matched_gt)
    fp = len(preds) - len(matched_pred)
    fn = len(gts) - len(matched_gt)
    return tp, fp, fn, sorted(matched_pred), sorted(matched_gt)


class PrincessExamEvaluator:
    """Evaluates YOLO military/civilian detection accuracy in live HUD and offline labeled modes."""

    def __init__(
        self,
        detector: TargetDetector,
        conf_threshold: float = 0.35,
        imgsz: int = 640,
        manifest_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.detector = detector
        self.conf_threshold = float(conf_threshold)
        self.imgsz = int(imgsz)
        self.manifest_path = Path(manifest_path) if manifest_path is not None else None

        self.expected_counts: Dict[str, int] = {}
        self.expected_yolo_classes: List[str] = []
        if self.manifest_path is not None and self.manifest_path.exists():
            payload = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            raw_counts = payload.get("counts", {}).get("by_yolo_class", {})
            self.expected_counts = {str(k): int(v) for k, v in raw_counts.items()}
            self.expected_yolo_classes = sorted(
                k for k, v in self.expected_counts.items() if v > 0
            )

        self.frames_total = 0
        self.frames_with_detections = 0
        self._fps_sum = 0.0
        self._fps_count = 0
        self._cat_stats: Dict[str, Dict[str, Any]] = {
            cat: {"total_boxes": 0, "frames_seen": 0, "conf_sum": 0.0, "max_conf": 0.0}
            for cat in ("military", "civilian", "road")
        }
        self._class_stats: Dict[str, Dict[str, Any]] = {}
        self._best_snapshot_rgb: Optional[np.ndarray] = None
        self._best_snapshot_score: Tuple[int, float] = (-1, -1.0)

    def process_frame(
        self,
        frame_rgb: np.ndarray,
        fps: float = 0.0,
    ) -> Tuple[List[Dict[str, Any]], np.ndarray]:
        """Run YOLO detection on one RGB frame, update live stats, and render HUD overlay."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        detections = self.detector.detect(
            Image.fromarray(arr),
            conf_threshold=self.conf_threshold,
            imgsz=self.imgsz,
        )
        annotated = render_detection_hud(arr, detections, fps=fps)

        self.frames_total += 1
        if fps > 0.0:
            self._fps_sum += float(fps)
            self._fps_count += 1
        if detections:
            self.frames_with_detections += 1

        seen_cats: set[str] = set()
        seen_classes: set[str] = set()
        confs: List[float] = []

        for det in detections:
            cls_name = str(det.get("class_name", det.get("class", "unknown")))
            conf = float(det.get("confidence", 0.0))
            confs.append(conf)
            cat = classify_category(cls_name)

            if cat in self._cat_stats:
                cs = self._cat_stats[cat]
                cs["total_boxes"] += 1
                cs["conf_sum"] += conf
                cs["max_conf"] = max(cs["max_conf"], conf)
                seen_cats.add(cat)

            entry = self._class_stats.setdefault(
                cls_name,
                {
                    "category": cat,
                    "total_boxes": 0,
                    "frames_seen": 0,
                    "conf_sum": 0.0,
                    "max_conf": 0.0,
                },
            )
            entry["total_boxes"] += 1
            entry["conf_sum"] += conf
            entry["max_conf"] = max(entry["max_conf"], conf)
            seen_classes.add(cls_name)

        for cat in seen_cats:
            self._cat_stats[cat]["frames_seen"] += 1
        for cls_name in seen_classes:
            self._class_stats[cls_name]["frames_seen"] += 1

        mean_conf = float(sum(confs) / len(confs)) if confs else 0.0
        score = (len(detections), mean_conf)
        if score > self._best_snapshot_score:
            self._best_snapshot_score = score
            self._best_snapshot_rgb = annotated.copy()

        return detections, annotated

    def build_report(self) -> Dict[str, Any]:
        """Compile accumulated frame statistics into a JSON-serializable summary."""
        det_rate = (
            100.0 * self.frames_with_detections / self.frames_total
            if self.frames_total > 0
            else 0.0
        )
        mean_fps = (self._fps_sum / self._fps_count) if self._fps_count > 0 else 0.0

        by_category: Dict[str, Dict[str, Any]] = {}
        for cat, st in self._cat_stats.items():
            total_b = int(st["total_boxes"])
            by_category[cat] = {
                "total_boxes": total_b,
                "frames_seen": int(st["frames_seen"]),
                "mean_conf_pct": round((100.0 * st["conf_sum"] / total_b) if total_b > 0 else 0.0, 2),
                "max_conf_pct": round(100.0 * st["max_conf"], 2),
            }

        by_class: Dict[str, Dict[str, Any]] = {}
        for cls_name in sorted(self._class_stats.keys()):
            st = self._class_stats[cls_name]
            total_b = int(st["total_boxes"])
            by_class[cls_name] = {
                "category": st["category"],
                "total_boxes": total_b,
                "frames_seen": int(st["frames_seen"]),
                "mean_conf_pct": round((100.0 * st["conf_sum"] / total_b) if total_b > 0 else 0.0, 2),
                "max_conf_pct": round(100.0 * st["max_conf"], 2),
            }

        manifest_cov: Optional[Dict[str, Any]] = None
        if self.expected_yolo_classes:
            detected_classes = sorted(c for c in self.expected_yolo_classes if c in by_class)
            missing_classes = sorted(c for c in self.expected_yolo_classes if c not in by_class)
            recall_pct = 100.0 * len(detected_classes) / len(self.expected_yolo_classes)
            manifest_cov = {
                "expected_classes": self.expected_yolo_classes,
                "detected_classes": detected_classes,
                "missing_classes": missing_classes,
                "class_recall_pct": round(recall_pct, 2),
            }

        return {
            "frames_total": self.frames_total,
            "frames_with_detections": self.frames_with_detections,
            "detection_frame_rate_pct": round(det_rate, 2),
            "mean_fps": round(mean_fps, 2),
            "by_category": by_category,
            "by_class": by_class,
            "manifest_coverage": manifest_cov,
        }

    def evaluate_labeled_folder(
        self,
        images_dir: Union[str, Path],
        labels_dir: Optional[Union[str, Path]] = None,
        classes_file: Union[str, Path] = DEFAULT_CLASSES_PATH,
        iou_threshold: float = 0.5,
    ) -> Dict[str, Any]:
        """Evaluate all images in a folder and compute Precision/Recall when YOLO labels exist."""
        img_root = Path(images_dir)
        if not img_root.exists():
            raise FileNotFoundError(f"Images directory not found: {img_root}")

        image_paths = sorted(
            p
            for p in img_root.iterdir()
            if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png"}
        )
        if not image_paths:
            raise ValueError(f"No images found in {img_root}")

        class_names = load_classes(classes_file)
        search_dirs: List[Path] = []
        for cand in (
            Path(labels_dir) if labels_dir is not None else None,
            img_root / "labels",
            img_root,
        ):
            if cand is not None and cand not in search_dirs:
                search_dirs.append(cand)

        class_counts: Dict[str, Dict[str, int]] = {}
        labeled_images = 0
        macro_total = 0
        macro_correct = 0

        for img_path in image_paths:
            with Image.open(img_path) as im:
                rgb_im = im.convert("RGB")
                img_w, img_h = rgb_im.size
                arr = np.asarray(rgb_im, dtype=np.uint8)

            preds, _ = self.process_frame(arr, fps=0.0)

            lbl_path: Optional[Path] = None
            for s_dir in search_dirs:
                cand = s_dir / f"{img_path.stem}.txt"
                if cand.exists():
                    lbl_path = cand
                    break

            if lbl_path is None:
                continue

            labeled_images += 1
            gts = load_yolo_gt_boxes(lbl_path, img_w=img_w, img_h=img_h, class_names=class_names)

            all_classes = {str(d["class_name"]) for d in preds} | {str(g["class_name"]) for g in gts}
            for cls_name in all_classes:
                cls_preds = [d for d in preds if str(d["class_name"]) == cls_name]
                cls_gts = [g for g in gts if str(g["class_name"]) == cls_name]
                tp, fp, fn, _, _ = _match_detections_per_class(cls_preds, cls_gts, iou_threshold)
                agg = class_counts.setdefault(cls_name, {"tp": 0, "fp": 0, "fn": 0})
                agg["tp"] += tp
                agg["fp"] += fp
                agg["fn"] += fn

            # Category-agnostic IoU matching to measure Military vs Civilian classification accuracy
            sorted_p = sorted(
                range(len(preds)), key=lambda i: float(preds[i].get("confidence", 0.0)), reverse=True
            )
            used_gt: set[int] = set()
            for p_idx in sorted_p:
                pred = preds[p_idx]
                best_iou = iou_threshold
                best_gt = -1
                for g_idx, gt in enumerate(gts):
                    if g_idx in used_gt:
                        continue
                    iou = compute_iou_xyxy(tuple(pred["bbox"]), tuple(gt["bbox"]))
                    if iou >= best_iou:
                        best_iou = iou
                        best_gt = g_idx
                if best_gt >= 0:
                    used_gt.add(best_gt)
                    gt_cat = str(gts[best_gt]["category"])
                    pred_cat = classify_category(str(pred["class_name"]))
                    if gt_cat in {"military", "civilian"}:
                        macro_total += 1
                        if pred_cat == gt_cat:
                            macro_correct += 1

        gt_metrics: Optional[Dict[str, Any]] = None
        if labeled_images > 0:
            per_class_metrics = {
                cls_name: {
                    "category": classify_category(cls_name),
                    **_pr_stats(vals["tp"], vals["fp"], vals["fn"]),
                }
                for cls_name, vals in sorted(class_counts.items())
            }
            per_category_metrics: Dict[str, Dict[str, Any]] = {}
            for cat in ("military", "civilian", "road"):
                cat_tp = sum(v["tp"] for k, v in per_class_metrics.items() if v["category"] == cat)
                cat_fp = sum(v["fp"] for k, v in per_class_metrics.items() if v["category"] == cat)
                cat_fn = sum(v["fn"] for k, v in per_class_metrics.items() if v["category"] == cat)
                per_category_metrics[cat] = _pr_stats(cat_tp, cat_fp, cat_fn)

            macro_acc = (100.0 * macro_correct / macro_total) if macro_total > 0 else None
            gt_metrics = {
                "labeled_images": labeled_images,
                "iou_threshold": float(iou_threshold),
                "by_category": per_category_metrics,
                "by_class": per_class_metrics,
                "military_vs_civilian_matched_total": macro_total,
                "military_vs_civilian_matched_correct": macro_correct,
                "military_vs_civilian_accuracy_pct": (
                    round(macro_acc, 2) if macro_acc is not None else None
                ),
            }

        return {
            "live_summary": self.build_report(),
            "ground_truth_metrics": gt_metrics,
        }

    def save_artifacts(
        self,
        out_dir: Union[str, Path],
        report: Mapping[str, Any],
        prefix: str = "exam",
    ) -> Dict[str, Path]:
        """Save JSON report and best annotated HUD snapshot cleanly."""
        target_dir = Path(out_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        report_path = target_dir / f"{prefix}_report_{stamp}.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        saved: Dict[str, Path] = {"report": report_path}

        if self._best_snapshot_rgb is not None:
            snap_path = target_dir / f"{prefix}_snapshot_{stamp}.png"
            Image.fromarray(self._best_snapshot_rgb).save(snap_path)
            saved["snapshot"] = snap_path
        return saved


def print_rich_summary(report: Mapping[str, Any]) -> None:
    """Print a compact Rich summary of live detection statistics and optional GT accuracy."""
    console = Console()
    live = report.get("live_summary", report)

    cat_table = Table(title="Принцесса HUD — сводка по категориям")
    cat_table.add_column("Категория", style="bold")
    cat_table.add_column("Рамок всего", justify="right")
    cat_table.add_column("Кадров с целью", justify="right")
    cat_table.add_column("Средн. увер. %", justify="right")
    cat_table.add_column("Макс. увер. %", justify="right")

    for cat in ("military", "civilian", "road"):
        st = live.get("by_category", {}).get(cat, {})
        cat_table.add_row(
            CATEGORY_LABELS_RU[cat],
            str(st.get("total_boxes", 0)),
            str(st.get("frames_seen", 0)),
            f"{st.get('mean_conf_pct', 0.0):.1f}%",
            f"{st.get('max_conf_pct', 0.0):.1f}%",
        )
    console.print(cat_table)
    console.print(
        f"Кадров: {live.get('frames_total', 0)} | "
        f"С детекциями: {live.get('frames_with_detections', 0)} "
        f"({live.get('detection_frame_rate_pct', 0.0):.1f}%) | "
        f"FPS: {live.get('mean_fps', 0.0):.1f}"
    )

    by_class = live.get("by_class", {})
    if by_class:
        cls_table = Table(title="Детализация по классам")
        cls_table.add_column("Класс")
        cls_table.add_column("Тип")
        cls_table.add_column("Рамок", justify="right")
        cls_table.add_column("Кадров", justify="right")
        cls_table.add_column("Увер. %", justify="right")
        for cls_name, st in by_class.items():
            cls_table.add_row(
                cls_name,
                CATEGORY_LABELS_RU.get(st["category"], st["category"]),
                str(st["total_boxes"]),
                str(st["frames_seen"]),
                f"{st['mean_conf_pct']:.1f}%",
            )
        console.print(cls_table)

    cov = live.get("manifest_coverage")
    if cov:
        console.print(
            f"Покрытие полигона (классы): {len(cov['detected_classes'])}/{len(cov['expected_classes'])} "
            f"({cov['class_recall_pct']:.1f}%), пропущено: {cov['missing_classes']}"
        )

    gt = report.get("ground_truth_metrics")
    if gt:
        gt_table = Table(title=f"Экзамен по разметке (IoU >= {gt['iou_threshold']:.2f})")
        gt_table.add_column("Категория")
        gt_table.add_column("TP", justify="right")
        gt_table.add_column("FP", justify="right")
        gt_table.add_column("FN", justify="right")
        gt_table.add_column("Precision %", justify="right")
        gt_table.add_column("Recall %", justify="right")
        gt_table.add_column("F1 %", justify="right")
        for cat in ("military", "civilian", "road"):
            st = gt["by_category"][cat]
            gt_table.add_row(
                CATEGORY_LABELS_RU[cat],
                str(st["tp"]),
                str(st["fp"]),
                str(st["fn"]),
                f"{st['precision_pct']:.1f}%",
                f"{st['recall_pct']:.1f}%",
                f"{st['f1_pct']:.1f}%",
            )
        console.print(gt_table)
        if gt.get("military_vs_civilian_accuracy_pct") is not None:
            console.print(
                f"Точность различения «Военный / Гражданский»: "
                f"{gt['military_vs_civilian_accuracy_pct']:.1f}% "
                f"({gt['military_vs_civilian_matched_correct']}/{gt['military_vs_civilian_matched_total']})"
            )
