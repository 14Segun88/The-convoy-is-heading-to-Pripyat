# -*- coding: utf-8 -*-
r"""
Step 1 (Revised) of Pripyat P6 Indoor + Multi-Floor Hunter Pipeline:
  1. Preserves user labels (`labels_user_backup/`).
  2. Fixes 3 minor class typos, enforces min box span (0.026 x 0.028) for tiny windows/doorways,
     splits `staircase` -> `staircase_up` / `staircase_down`, and omits skipped empty frames.
  3. Saves full 640x360 + 2 native unresized 1:1 640x360 crops around small indoor boxes,
     using balanced 5-frame indoor val (`rgb_0025, 0034, 0036, 0041, 0055`) + 6x indoor train aug.
  4. Samples 64 train + 12 val clean exterior frames (`0,1,2`) from `datasets/pripyat_p6_recon_v1`.
  5. Fine-tunes from `pripyat_p6_recon_v1/weights/best.pt` (CUDA GTX 1650, amp=False),
     extracts `configs/p6_indoor_nav_graph.json`, saves `pripyat_p6_kamikaze_v1/weights/best.pt`
     and `p6_indoor_yolo_val_predictions.jpg`.
"""

from __future__ import annotations

import json
import math
import os
import random
import shutil
from pathlib import Path
from typing import Dict, List, Tuple

TMP_ROOT = Path(r"D:\drone_ai_demos\_tmp")
TMP_ROOT.mkdir(parents=True, exist_ok=True)
os.environ["TEMP"] = str(TMP_ROOT)
os.environ["TMP"] = str(TMP_ROOT)
os.environ["YOLO_CONFIG_DIR"] = str(TMP_ROOT / "ultralytics")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
from ultralytics import YOLO  # noqa: E402

ROOT_DIR = Path(r"c:\Users\123\Desktop\Наталья проф")
CFG_PATH = ROOT_DIR / "configs" / "p6_garrison_and_buildings.json"
GRAPH_OUT_PATH = ROOT_DIR / "configs" / "p6_indoor_nav_graph.json"

BATCH_DIR = Path(r"D:\drone_ai_demos\pripyat_p6_indoor_nav_batch1")
RECON_DS_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_p6_recon_v1")
DS_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_p6_indoor_nav_v1")

PRETRAINED_P6 = Path(r"D:\drone_ai_demos\models\yolo\pripyat_p6_recon_v1\weights\best.pt")
FALLBACK_PT = ROOT_DIR / "drone_ai" / "yolov8n.pt"
BASE_PT = PRETRAINED_P6 if PRETRAINED_P6.exists() else FALLBACK_PT

YOLO_PROJECT = Path(r"D:\drone_ai_demos\models\yolo")
RUN_NAME = "pripyat_p6_indoor_nav_v1"
KAMIKAZE_BEST_PT = YOLO_PROJECT / "pripyat_p6_kamikaze_v1" / "weights" / "best.pt"
VAL_MOSAIC_ART = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\p6_indoor_yolo_val_predictions.jpg"
)
SUMMARY_JSON = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch\indoor_yolo_summary.json"
)

CLASSES_7 = [
    "highrise_9",
    "wide_building",
    "key_building",
    "window",
    "room",
    "staircase_up",
    "staircase_down",
]
CLS_TO_ID = {c: i for i, c in enumerate(CLASSES_7)}
CLASS_COLORS_BGR = {
    0: (40, 40, 245),
    1: (0, 220, 255),
    2: (245, 195, 25),
    3: (50, 220, 65),
    4: (15, 145, 255),
    5: (240, 80, 245),
    6: (190, 90, 175),
}
VAL_INDOOR_STEMS = {"rgb_0025", "rgb_0034", "rgb_0036", "rgb_0041", "rgb_0055"}


def clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def parse_clean_indoor_boxes(stem: str, raw_text: str) -> List[Tuple[int, float, float, float, float]]:
    """Parse manual labels, fix 3 typos, split staircase_up/down, and clamp min box span."""
    parsed: List[Tuple[int, float, float, float, float]] = []
    for ln in raw_text.splitlines():
        parts = ln.strip().split()
        if len(parts) != 5:
            continue
        cid = int(float(parts[0]))
        cx, cy, bw, bh = map(float, parts[1:])

        if stem == "rgb_0056":
            if cid == 4 and 0.40 <= cx <= 0.54 and 0.55 <= cy <= 0.70:
                cid = 5
        elif stem == "rgb_0027":
            if cy > 0.68:
                continue
            if cid == 4 and 0.45 <= cx <= 0.55 and 0.43 <= cy <= 0.51:
                cid = 3
        elif stem == "rgb_0028":
            if cy > 0.74 or bh < 0.016:
                continue

        if cid not in (0, 1, 2, 3, 4, 5):
            continue
        bw = max(bw, 0.026)
        bh = max(bh, 0.028)
        parsed.append((cid, clamp01(cx), clamp01(cy), min(1.0, bw), min(1.0, bh)))

    stair_indices = [idx for idx, item in enumerate(parsed) if item[0] == 5]
    if len(stair_indices) >= 2:
        stair_sorted = sorted(stair_indices, key=lambda idx: parsed[idx][1])
        for rank, idx in enumerate(stair_sorted):
            _, cx, cy, bw, bh = parsed[idx]
            new_c = CLS_TO_ID["staircase_up"] if rank == 0 else CLS_TO_ID["staircase_down"]
            parsed[idx] = (new_c, cx, cy, bw, bh)
    elif len(stair_indices) == 1:
        idx = stair_indices[0]
        _, cx, cy, bw, bh = parsed[idx]
        parsed[idx] = (CLS_TO_ID["staircase_up"], cx, cy, bw, bh)

    return parsed


def extract_indoor_nav_graph(bldgs: List[dict]) -> dict:
    """Calibrate multi-floor stairwell & doorway 3D layout from user `.meta.json` poses."""
    by_key = {b["key"]: b for b in bldgs}
    res70_pts: List[Tuple[float, float, float, float, int]] = []
    res93_pts: List[Tuple[float, float, float, float, int]] = []

    for mf in sorted(BATCH_DIR.glob("rgb_*.meta.json")):
        m = json.loads(mf.read_text(encoding="utf-8"))
        if not m.get("indoors"):
            continue
        bk = m.get("building_key", "")
        if bk not in ("res_70", "res_93"):
            continue
        b = by_key.get(bk)
        if not b:
            continue
        cx, cy, cz = m["cam_loc_cm"]
        bx, by, bz = b["center_world"]
        yr = math.radians(-float(b.get("yaw_deg", 0.0)))
        dx, dy = cx - bx, cy - by
        lx = dx * math.cos(yr) - dy * math.sin(yr)
        ly = dx * math.sin(yr) + dy * math.cos(yr)
        yaw_local = float(m["cam_rot_deg"][1]) - float(b.get("yaw_deg", 0.0))
        rec = (lx, ly, cz - bz, yaw_local, int(m.get("floor_index", 1)))
        if bk == "res_70":
            res70_pts.append(rec)
        else:
            res93_pts.append(rec)

    r70_b = by_key["res_70"]
    r70_hx = 0.5 * (r70_b["box_max"][0] - r70_b["box_min"][0])
    r70_hy = 0.5 * (r70_b["box_max"][1] - r70_b["box_min"][1])
    east_xs = [p[0] for p in res70_pts if abs(p[0]) > 500.0]
    stair_x_mean = float(np.mean(east_xs)) if east_xs else 2440.0
    wide_x_frac = round(abs(stair_x_mean) / max(100.0, r70_hx), 3)

    landing_ys_70 = [p[1] for p in res70_pts if p[1] > 200.0 and -125.0 <= p[3] <= -55.0]
    inter_ys_70 = [p[1] for p in res70_pts if p[1] < -200.0 and 55.0 <= p[3] <= 125.0]
    wide_y_land_frac = round((float(np.mean(landing_ys_70)) if landing_ys_70 else 675.0) / max(100.0, r70_hy), 3)
    wide_y_inter_frac = round((float(np.mean(inter_ys_70)) if inter_ys_70 else -715.0) / max(100.0, r70_hy), 3)

    r93_b = by_key["res_93"]
    r93_hy = 0.5 * (r93_b["box_max"][1] - r93_b["box_min"][1])
    landing_ys_93 = [p[1] for p in res93_pts if p[1] > 300.0]
    inter_ys_93 = [p[1] for p in res93_pts if p[1] < -100.0]
    hr_y_land_frac = round((float(np.mean(landing_ys_93)) if landing_ys_93 else 1015.0) / max(100.0, r93_hy), 3)
    hr_y_inter_frac = round((float(np.mean(inter_ys_93)) if inter_ys_93 else -330.0) / max(100.0, r93_hy), 3)

    graph = {
        "version": 1,
        "source_frames": len(res70_pts) + len(res93_pts),
        "floor_height_cm": 300.0,
        "floor_eye_offset_cm": 145.0,
        "archetypes": {
            "wide_building": {
                "num_stairwells": 2,
                "stairwell_x_norm": [-wide_x_frac, wide_x_frac],
                "landing_y_norm": wide_y_land_frac,
                "inter_landing_y_norm": wide_y_inter_frac,
                "doorway_dx_cm": [-225.0, 225.0],
                "room_depth_dx_cm": [-540.0, 540.0],
                "doorway_dy_cm": -110.0,
                "typical_floors": 9,
                "exterior_entrance_y_sign": 1.0,
            },
            "highrise_9": {
                "num_stairwells": 1,
                "stairwell_x_norm": [0.0],
                "landing_y_norm": hr_y_land_frac,
                "inter_landing_y_norm": hr_y_inter_frac,
                "doorway_dx_cm": [-390.0, 390.0],
                "room_depth_dx_cm": [-720.0, 720.0],
                "doorway_dy_cm": -160.0,
                "typical_floors": 16,
                "exterior_entrance_y_sign": 1.0,
            },
            "key_building": {
                "num_stairwells": 0,
                "stairwell_x_norm": [0.0],
                "landing_y_norm": 0.0,
                "inter_landing_y_norm": 0.0,
                "doorway_dx_cm": [-420.0, 420.0],
                "room_depth_dx_cm": [-750.0, 750.0],
                "doorway_dy_cm": 0.0,
                "typical_floors": 2,
                "exterior_entrance_y_sign": 1.0,
            },
        },
    }
    GRAPH_OUT_PATH.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"SAVED_NAV_GRAPH={GRAPH_OUT_PATH}", flush=True)
    return graph


def make_native_crops_1to1(
    img: np.ndarray,
    boxes: List[Tuple[int, float, float, float, float]],
    crop_w: int = 640,
    crop_h: int = 360,
    max_crops: int = 2,
) -> List[Tuple[np.ndarray, List[Tuple[int, float, float, float, float]]]]:
    """Extract native unresized 640x360 crops centered on small window/room/stair clusters."""
    ih, iw = img.shape[:2]
    if iw < crop_w or ih < crop_h or not boxes:
        return []
    # Prioritize small boxes (window=3, room=4) and staircase boxes (5,6)
    targets = sorted(boxes, key=lambda b: (0 if b[0] in (3, 4) else 1, b[3] * b[4]))
    crops = []
    used_centers: List[Tuple[float, float]] = []
    for _, cx, cy, _, _ in targets:
        px, py = cx * iw, cy * ih
        if any(abs(px - ux) < 160.0 and abs(py - uy) < 120.0 for ux, uy in used_centers):
            continue
        x0 = int(max(0, min(iw - crop_w, round(px - 0.5 * crop_w))))
        y0 = int(max(0, min(ih - crop_h, round(py - 0.5 * crop_h))))
        remapped = []
        for c, bcx, bcy, bbw, bbh in boxes:
            bx1 = (bcx - 0.5 * bbw) * iw - x0
            by1 = (bcy - 0.5 * bbh) * ih - y0
            bx2 = (bcx + 0.5 * bbw) * iw - x0
            by2 = (bcy + 0.5 * bbh) * ih - y0
            cx1 = max(0.0, min(float(crop_w), bx1))
            cy1 = max(0.0, min(float(crop_h), by1))
            cx2 = max(0.0, min(float(crop_w), bx2))
            cy2 = max(0.0, min(float(crop_h), by2))
            if (cx2 - cx1) < 12.0 or (cy2 - cy1) < 12.0:
                continue
            remapped.append((
                c,
                clamp01(0.5 * (cx1 + cx2) / crop_w),
                clamp01(0.5 * (cy1 + cy2) / crop_h),
                clamp01((cx2 - cx1) / crop_w),
                clamp01((cy2 - cy1) / crop_h),
            ))
        if remapped:
            crops.append((img[y0 : y0 + crop_h, x0 : x0 + crop_w].copy(), remapped))
            used_centers.append((px, py))
            if len(crops) >= max_crops:
                break
    return crops


def augment_frame(
    img: np.ndarray, boxes: List[Tuple[int, float, float, float, float]], aug_id: int, rng: random.Random
) -> Tuple[np.ndarray, List[Tuple[int, float, float, float, float]]]:
    """Generate realistic FPV optical augmentations while preserving staircase_up/down labels."""
    h, w = img.shape[:2]
    out_img = img.copy()
    out_boxes = list(boxes)

    if aug_id % 2 == 1:
        out_img = cv2.flip(out_img, 1)
        out_boxes = [(c, clamp01(1.0 - cx), cy, bw, bh) for (c, cx, cy, bw, bh) in out_boxes]

    zoom = rng.uniform(0.86, 0.98)
    cw, ch = int(w * zoom), int(h * zoom)
    ox = rng.randint(0, max(0, w - cw))
    oy = rng.randint(0, max(0, h - ch))
    out_img = cv2.resize(out_img[oy : oy + ch, ox : ox + cw], (w, h), interpolation=cv2.INTER_LINEAR)

    remapped: List[Tuple[int, float, float, float, float]] = []
    for c, cx, cy, bw, bh in out_boxes:
        px1 = max(0.0, min(float(cw), (cx - 0.5 * bw) * w - ox))
        py1 = max(0.0, min(float(ch), (cy - 0.5 * bh) * h - oy))
        px2 = max(0.0, min(float(cw), (cx + 0.5 * bw) * w - ox))
        py2 = max(0.0, min(float(ch), (cy + 0.5 * bh) * h - oy))
        if (px2 - px1) < 10.0 or (py2 - py1) < 10.0:
            continue
        remapped.append((
            c,
            clamp01(0.5 * (px1 + px2) / cw),
            clamp01(0.5 * (py1 + py2) / ch),
            clamp01((px2 - px1) / cw),
            clamp01((py2 - py1) / ch),
        ))

    alpha = rng.uniform(0.82, 1.24)
    beta = rng.uniform(-16.0, 20.0)
    out_img = np.clip(out_img.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
    if aug_id >= 4:
        noise = rng.randint(3, 7)
        arr = out_img.astype(np.int16) + np.random.randint(-noise, noise + 1, out_img.shape, dtype=np.int16)
        out_img = np.clip(arr, 0, 255).astype(np.uint8)
    return out_img, remapped


def save_yolo_sample(
    img_bgr: np.ndarray, boxes: List[Tuple[int, float, float, float, float]], split: str, stem: str
) -> None:
    resized = img_bgr if (img_bgr.shape[1], img_bgr.shape[0]) == (640, 360) else cv2.resize(img_bgr, (640, 360), interpolation=cv2.INTER_AREA)
    img_out = DS_DIR / "images" / split / f"{stem}.jpg"
    lbl_out = DS_DIR / "labels" / split / f"{stem}.txt"
    img_out.parent.mkdir(parents=True, exist_ok=True)
    lbl_out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(img_out), resized, [cv2.IMWRITE_JPEG_QUALITY, 92])
    lines = [f"{int(c)} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}" for (c, cx, cy, bw, bh) in boxes]
    lbl_out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def main() -> int:
    rng = random.Random(20261216)
    np.random.seed(20261216)

    cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    bldgs = list(cfg.get("buildings", []))
    extract_indoor_nav_graph(bldgs)

    backup_dir = BATCH_DIR / "labels_user_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for t in sorted(BATCH_DIR.glob("rgb_*.txt")):
        dst = backup_dir / t.name
        if not dst.exists():
            shutil.copy2(t, dst)

    if DS_DIR.exists():
        shutil.rmtree(DS_DIR, ignore_errors=True)
    for sp in ("train", "val"):
        (DS_DIR / "images" / sp).mkdir(parents=True, exist_ok=True)
        (DS_DIR / "labels" / sp).mkdir(parents=True, exist_ok=True)

    # 1) Indoor labeled frames + 1:1 native crops + 6x train augmentations
    indoor_train_cnt = 0
    indoor_val_cnt = 0
    for t in sorted(BATCH_DIR.glob("rgb_*.txt")):
        raw = t.read_text(encoding="utf-8", errors="ignore").strip()
        if not raw:
            continue
        boxes = parse_clean_indoor_boxes(t.stem, raw)
        if not boxes:
            continue
        img_p = BATCH_DIR / f"{t.stem}.png"
        if not img_p.exists():
            continue
        img = cv2.imread(str(img_p), cv2.IMREAD_COLOR)
        if img is None:
            continue

        is_val = t.stem in VAL_INDOOR_STEMS
        sp = "val" if is_val else "train"
        crops = make_native_crops_1to1(img, boxes, 640, 360, max_crops=(1 if is_val else 2))

        if is_val:
            save_yolo_sample(img, boxes, "val", f"in_{t.stem}")
            indoor_val_cnt += 1
            for ci, (c_img, c_boxes) in enumerate(crops):
                save_yolo_sample(c_img, c_boxes, "val", f"inc_{t.stem}_{ci}")
                indoor_val_cnt += 1
        else:
            save_yolo_sample(img, boxes, "train", f"in_{t.stem}")
            indoor_train_cnt += 1
            for ci, (c_img, c_boxes) in enumerate(crops):
                save_yolo_sample(c_img, c_boxes, "train", f"inc_{t.stem}_{ci}")
                indoor_train_cnt += 1
                if ci == 0:
                    f_img = cv2.flip(c_img, 1)
                    f_boxes = [(c, clamp01(1.0 - cx), cy, bw, bh) for (c, cx, cy, bw, bh) in c_boxes]
                    save_yolo_sample(f_img, f_boxes, "train", f"inc_{t.stem}_{ci}_flip")
                    indoor_train_cnt += 1
            for aug_k in range(1, 7):
                aug_img, aug_boxes = augment_frame(img, boxes, aug_k, rng)
                if aug_boxes:
                    save_yolo_sample(aug_img, aug_boxes, "train", f"in_{t.stem}_aug{aug_k}")
                    indoor_train_cnt += 1

    # 2) Clean occlusion-free exterior building samples (classes 0,1,2) from pripyat_p6_recon_v1
    ext_counts = {"train": 0, "val": 0}
    ext_limits = {"train": 64, "val": 12}
    for sp in ("train", "val"):
        lbl_dir = RECON_DS_DIR / "labels" / sp
        img_dir = RECON_DS_DIR / "images" / sp
        if not lbl_dir.exists():
            continue
        cands = sorted(lbl_dir.glob("*.txt"))
        rng.shuffle(cands)
        for lf in cands:
            keep = []
            for ln in lf.read_text(encoding="utf-8", errors="ignore").splitlines():
                ps = ln.strip().split()
                if len(ps) != 5:
                    continue
                cid = int(float(ps[0]))
                if cid in (0, 1, 2):
                    cx, cy, bw, bh = map(float, ps[1:])
                    if bw >= 0.03 and bh >= 0.03:
                        keep.append((cid, clamp01(cx), clamp01(cy), clamp01(bw), clamp01(bh)))
            if not keep:
                continue
            img_p = None
            for ext in (".jpg", ".png"):
                cand_i = img_dir / f"{lf.stem}{ext}"
                if cand_i.exists():
                    img_p = cand_i
                    break
            if img_p is None:
                continue
            im = cv2.imread(str(img_p), cv2.IMREAD_COLOR)
            if im is None:
                continue
            save_yolo_sample(im, keep, sp, f"recon_{lf.stem}")
            ext_counts[sp] += 1
            if ext_counts[sp] >= ext_limits[sp]:
                break

    yaml_lines = [
        f"path: {DS_DIR.as_posix()}",
        "train: images/train",
        "val: images/val",
        f"nc: {len(CLASSES_7)}",
        "names:",
    ] + [f"  {i}: {name}" for i, name in enumerate(CLASSES_7)]
    ds_yaml = DS_DIR / "dataset.yaml"
    ds_yaml.write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")

    cls_counts: Dict[int, int] = {i: 0 for i in range(len(CLASSES_7))}
    val_cls_counts: Dict[int, int] = {i: 0 for i in range(len(CLASSES_7))}
    for sp in ("train", "val"):
        for lf in (DS_DIR / "labels" / sp).glob("*.txt"):
            for ln in lf.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    c = int(float(ln.split()[0]))
                    cls_counts[c] = cls_counts.get(c, 0) + 1
                    if sp == "val":
                        val_cls_counts[c] = val_cls_counts.get(c, 0) + 1

    print(
        f"DATASET_BUILT train_in={indoor_train_cnt} val_in={indoor_val_cnt} "
        f"ext_train={ext_counts['train']} ext_val={ext_counts['val']}",
        flush=True,
    )
    for i, name in enumerate(CLASSES_7):
        print(f"  class[{i}] {name:14s}: total={cls_counts.get(i, 0)} (val={val_cls_counts.get(i, 0)})", flush=True)

    # 3) Fine-tune YOLOv8 on CUDA (amp=False)
    print(f"TRAINING_YOLO base={BASE_PT} device={torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'cpu'}", flush=True)
    model = YOLO(str(BASE_PT))
    model.train(
        data=str(ds_yaml),
        epochs=48,
        imgsz=640,
        batch=8,
        lr0=0.0035,
        cos_lr=True,
        close_mosaic=15,
        patience=35,
        device=0 if torch.cuda.is_available() else "cpu",
        workers=0,
        amp=False,
        cache=False,
        save_period=-1,
        project=str(YOLO_PROJECT),
        name=RUN_NAME,
        exist_ok=True,
        verbose=False,
    )
    best_pt = YOLO_PROJECT / RUN_NAME / "weights" / "best.pt"
    if not best_pt.exists():
        best_pt = YOLO_PROJECT / RUN_NAME / "weights" / "last.pt"
    KAMIKAZE_BEST_PT.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best_pt, KAMIKAZE_BEST_PT)

    best_model = YOLO(str(best_pt))
    val_res = best_model.val(
        data=str(ds_yaml),
        imgsz=640,
        batch=8,
        device=0 if torch.cuda.is_available() else "cpu",
        project=str(YOLO_PROJECT),
        name=f"{RUN_NAME}_val",
        exist_ok=True,
        verbose=False,
    )
    map50 = float(getattr(val_res.box, "map50", 0.0))
    map5095 = float(getattr(val_res.box, "map", 0.0))

    per_class = {}
    for cid, cname in enumerate(CLASSES_7):
        if cid in val_res.box.ap_class_index:
            pos = list(val_res.box.ap_class_index).index(cid)
            p, rec, ap50, ap = val_res.box.class_result(pos)
            per_class[cname] = {"P": round(float(p), 3), "R": round(float(rec), 3), "mAP50": round(float(ap50), 3)}

    val_imgs = (
        sorted((DS_DIR / "images" / "val").glob("in_*.jpg"))[:3]
        + sorted((DS_DIR / "images" / "val").glob("inc_*.jpg"))[:2]
        + sorted((DS_DIR / "images" / "val").glob("recon_*.jpg"))[:1]
    )
    tiles = []
    for vp in val_imgs[:6]:
        im = cv2.imread(str(vp), cv2.IMREAD_COLOR)
        if im is None:
            continue
        preds = best_model.predict(im, conf=0.22, imgsz=640, verbose=False)
        if preds and preds[0].boxes is not None:
            for b in preds[0].boxes:
                cid = int(b.cls.item())
                conf = float(b.conf.item())
                x1, y1, x2, y2 = [int(round(v)) for v in b.xyxy[0].tolist()]
                col = CLASS_COLORS_BGR.get(cid, (200, 200, 200))
                cv2.rectangle(im, (x1, y1), (x2, y2), col, 2)
                lbl = f"{CLASSES_7[cid]} {conf:.0%}"
                cv2.putText(im, lbl, (x1, max(16, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.46, col, 1, cv2.LINE_AA)
        cv2.putText(im, vp.stem, (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(cv2.resize(im, (640, 360)))
    while len(tiles) < 6:
        tiles.append(np.zeros((360, 640, 3), dtype=np.uint8))
    mosaic = np.vstack([np.hstack(tiles[:3]), np.hstack(tiles[3:6])])
    VAL_MOSAIC_ART.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(VAL_MOSAIC_ART), mosaic, [cv2.IMWRITE_JPEG_QUALITY, 92])

    summary = {
        "best_pt": str(best_pt),
        "kamikaze_best_pt": str(KAMIKAZE_BEST_PT),
        "classes": CLASSES_7,
        "val_map50": round(map50, 4),
        "val_map50_95": round(map5095, 4),
        "per_class": per_class,
        "mosaic": str(VAL_MOSAIC_ART),
    }
    SUMMARY_JSON.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("YOLO_PIPELINE_OK=" + json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
