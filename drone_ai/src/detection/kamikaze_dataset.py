"""Kamikaze color RGB sortie preprocessing, Behavior Cloning dataset export, and YOLO batch curation."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from PIL import Image, ImageDraw

KAMIKAZE_YOLO_CLASSES: Tuple[str, ...] = (
    "soldier",
    "window_opening",
    "boat",
    "building",
    "vehicle",
)

PORT_DISTRICT_CLASSES: Tuple[str, ...] = (
    "district_1_west_pier",
    "district_2_harbor",
    "district_3_fuel",
    "district_4_village",
)


def crop_kamikaze_4x3(frame_rgb: np.ndarray) -> np.ndarray:
    """Crop black 4:3 pillarbox sidebars from 16:9 captures (e.g., 960x540 -> 800x540)."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    if arr.ndim < 2 or arr.size == 0:
        return arr
    h, w = int(arr.shape[0]), int(arr.shape[1])
    if h <= 0 or w <= 0 or (float(w) / float(h)) < 1.55:
        return arr
    margin = w // 12
    if margin <= 0 or (w - 2 * margin) < 16:
        return arr
    left_mean = float(arr[:, :margin].mean())
    right_mean = float(arr[:, w - margin :].mean())
    if left_mean < 18.0 and right_mean < 18.0:
        return np.ascontiguousarray(arr[:, margin : w - margin])
    return arr


def kamikaze_fpv_stats(frame_rgb: np.ndarray) -> Dict[str, Any]:
    """Compute Kamikaze 4:3 pillarboxed FPV gate status and sidebar/center mean luminance."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3 or arr.size == 0:
        return {
            "is_kamikaze": False,
            "width": 0,
            "height": 0,
            "left_mean": 0.0,
            "right_mean": 0.0,
            "center_mean": 0.0,
        }
    h, w = int(arr.shape[0]), int(arr.shape[1])
    if h <= 0 or w <= 0 or (float(w) / float(h)) < 1.55:
        return {
            "is_kamikaze": False,
            "width": w,
            "height": h,
            "left_mean": 0.0,
            "right_mean": 0.0,
            "center_mean": 0.0,
        }
    sample = arr[::4, ::4, :3] if (h >= 64 and w >= 128) else arr[..., :3]
    sw = int(sample.shape[1])
    margin = sw // 12
    if margin <= 0 or (sw - 2 * margin) < 8:
        return {
            "is_kamikaze": False,
            "width": w,
            "height": h,
            "left_mean": 0.0,
            "right_mean": 0.0,
            "center_mean": 0.0,
        }
    left_mean = float(sample[:, :margin].mean())
    right_mean = float(sample[:, sw - margin :].mean())
    center_mean = float(sample[:, margin : sw - margin].mean())
    max_side = max(left_mean, right_mean)
    strict_bars = left_mean < 18.0 and right_mean < 18.0 and center_mean > 22.0
    strong_pillarbox = (
        left_mean < 45.0
        and right_mean < 45.0
        and center_mean > 22.0
        and (center_mean - max_side) >= 25.0
        and center_mean >= (max_side * 2.0)
    )
    is_fpv = bool(strict_bars or strong_pillarbox)
    return {
        "is_kamikaze": is_fpv,
        "width": w,
        "height": h,
        "left_mean": left_mean,
        "right_mean": right_mean,
        "center_mean": center_mean,
    }


def is_kamikaze_fpv_frame(frame_rgb: np.ndarray) -> bool:
    """Return True only for Kamikaze drone's 4:3 pillarboxed camera feed on 16:9 captures."""
    return bool(kamikaze_fpv_stats(frame_rgb)["is_kamikaze"])


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def action_row_to_vector(
    row: Mapping[str, Any],
    mouse_scale_px: float = 60.0,
) -> np.ndarray:
    """Map one coach_recorder actions.jsonl row to [forward_pitch, right_roll, throttle, yaw] in [-1, 1]."""
    scale = max(1.0, float(mouse_scale_px))
    raw_keys = row.get("keys", []) or []
    keys = {str(k).lower() for k in raw_keys}
    dx = float(row.get("dx", 0.0) or 0.0)
    dy = float(row.get("dy", 0.0) or 0.0)

    forward_pitch = _clamp(-dy / scale, -1.0, 1.0)
    right_roll = _clamp(dx / scale, -1.0, 1.0)
    throttle = (1.0 if "w" in keys else 0.0) - (1.0 if "s" in keys else 0.0)
    yaw = (1.0 if "d" in keys else 0.0) - (1.0 if "a" in keys else 0.0)
    return np.array([forward_pitch, right_roll, throttle, yaw], dtype=np.float32)


def _scan_sorties(kamikaze_dir: Path) -> List[Dict[str, Any]]:
    sorties: List[Dict[str, Any]] = []
    if not kamikaze_dir.exists():
        return sorties
    for sdir in sorted(kamikaze_dir.glob("sortie_*")):
        if not sdir.is_dir():
            continue
        frames = sorted(sdir.glob("frame_*.jpg"))
        meta_path = sdir / "meta.json"
        meta: Dict[str, Any] = {}
        if meta_path.exists():
            try:
                loaded = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    meta = loaded
            except Exception:
                meta = {}
        target = meta.get("target") if isinstance(meta.get("target"), dict) else {}
        sorties.append(
            {
                "sortie_id": sdir.name,
                "dir": sdir,
                "frames": frames,
                "frame_count": len(frames),
                "target": target,
                "target_tag": target.get("target_tag"),
                "zone": str(target.get("zone") or "").lower() or None,
            }
        )
    return sorties


def resolve_confirmed_kill_sorties(
    kamikaze_dir: Union[str, Path],
    kill_log_path: Union[str, Path],
    min_frames: int = 15,
) -> Dict[str, Dict[str, Any]]:
    """Resolve each confirmed kill in kill_log.jsonl to its primary full-length sortie."""
    kdir = Path(kamikaze_dir)
    kl_path = Path(kill_log_path)
    if not kl_path.exists():
        return {}

    sorties = _scan_sorties(kdir)
    by_id = {s["sortie_id"]: s for s in sorties}
    by_tag: Dict[str, List[Dict[str, Any]]] = {}
    for s in sorties:
        tag = s.get("target_tag")
        if tag:
            by_tag.setdefault(str(tag), []).append(s)

    resolved: Dict[str, Dict[str, Any]] = {}
    for raw_line in kl_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        before = rec.get("before") if isinstance(rec.get("before"), dict) else {}
        tag = before.get("target_tag")
        zone = str(before.get("zone") or "outdoor").lower()
        after_image = rec.get("after_image")
        logged_id = rec.get("kamikaze_sortie_id")

        chosen: Optional[Dict[str, Any]] = None
        if tag and str(tag) in by_tag:
            candidates = by_tag[str(tag)]
            long_cands = [c for c in candidates if int(c["frame_count"]) >= int(min_frames)]
            pool = long_cands if long_cands else candidates
            chosen = max(pool, key=lambda c: (int(c["frame_count"]), c["sortie_id"]))
        elif logged_id and str(logged_id) in by_id and int(by_id[str(logged_id)]["frame_count"]) > 0:
            chosen = by_id[str(logged_id)]

        if chosen is None:
            continue
        sid = str(chosen["sortie_id"])
        resolved[sid] = {
            "zone": "indoor" if zone == "indoor" else "outdoor",
            "target_tag": tag,
            "after_image": after_image,
            "frames": int(chosen["frame_count"]),
            "logged_sortie_id": logged_id,
        }
    return resolved


def _parse_actions_for_sortie(sdir: Path) -> Tuple[List[Tuple[Path, np.ndarray, Dict[str, Any]]], int]:
    """Read valid (frame_path, action_vec, raw_row) tuples from sortie actions.jsonl."""
    ap = sdir / "actions.jsonl"
    if not ap.exists():
        return [], 0
    bad_rows = 0
    paired: List[Tuple[Path, Dict[str, Any]]] = []
    seen_frames: set[str] = set()
    for raw_line in ap.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except Exception:
            bad_rows += 1
            continue
        if not isinstance(row, dict) or "frame" not in row or "keys" not in row:
            continue
        frame_name = str(row["frame"])
        if frame_name in seen_frames:
            continue
        fpath = sdir / frame_name
        if not fpath.is_file():
            continue
        seen_frames.add(frame_name)
        paired.append((fpath, row))
    return [(fp, np.empty(0, dtype=np.float32), row) for fp, row in paired], bad_rows


def build_kamikaze_bc_dataset(
    kamikaze_dir: Union[str, Path],
    out_dir: Union[str, Path],
    kill_log_path: Optional[Union[str, Path]] = None,
    obs_size: Tuple[int, int] = (84, 84),
    mouse_scale_px: float = 60.0,
    min_frames: int = 15,
    confirmed_only: bool = False,
) -> Dict[str, Any]:
    """Export Kamikaze RGB sorties into DemoStackDataset-compatible frames.npy and actions.npy."""
    kdir = Path(kamikaze_dir)
    odir = Path(out_dir)
    odir.mkdir(parents=True, exist_ok=True)
    for stale in odir.glob("sortie_*"):
        if stale.is_dir():
            shutil.rmtree(stale)

    confirmed = (
        resolve_confirmed_kill_sorties(kdir, kill_log_path, min_frames=min_frames)
        if kill_log_path is not None
        else {}
    )
    sorties = _scan_sorties(kdir)
    obs_w, obs_h = max(16, int(obs_size[0])), max(16, int(obs_size[1]))

    exported = 0
    confirmed_exported = 0
    total_frames = 0
    total_bad_json = 0

    for s in sorties:
        sid = str(s["sortie_id"])
        is_confirmed = sid in confirmed
        if confirmed_only and not is_confirmed:
            continue

        raw_pairs, bad_rows = _parse_actions_for_sortie(s["dir"])
        total_bad_json += bad_rows
        if len(raw_pairs) < int(min_frames):
            continue

        frame_arrays: List[np.ndarray] = []
        action_arrays: List[np.ndarray] = []
        for fpath, _, row in raw_pairs:
            try:
                rgb = np.asarray(Image.open(fpath).convert("RGB"), dtype=np.uint8)
            except Exception:
                continue
            cropped = crop_kamikaze_4x3(rgb)
            resized = cv2.resize(cropped, (obs_w, obs_h), interpolation=cv2.INTER_AREA)
            frame_arrays.append(resized)
            action_arrays.append(action_row_to_vector(row, mouse_scale_px=mouse_scale_px))

        if len(frame_arrays) < int(min_frames):
            continue

        frames_np = np.stack(frame_arrays, axis=0).astype(np.uint8, copy=False)
        actions_np = np.stack(action_arrays, axis=0).astype(np.float32, copy=False)

        s_out = odir / sid
        s_out.mkdir(parents=True, exist_ok=True)
        np.save(s_out / "frames.npy", frames_np)
        np.save(s_out / "actions.npy", actions_np)
        meta = {
            "sortie_id": sid,
            "frames": int(frames_np.shape[0]),
            "obs_size": [obs_w, obs_h],
            "mouse_scale_px": float(mouse_scale_px),
            "confirmed_kill": bool(is_confirmed),
            "zone": (
                confirmed[sid]["zone"]
                if is_confirmed
                else (s.get("zone") or "unknown")
            ),
            "target_tag": s.get("target_tag"),
        }
        (s_out / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        exported += 1
        if is_confirmed:
            confirmed_exported += 1
        total_frames += int(frames_np.shape[0])

    summary = {
        "kamikaze_dir": str(kdir),
        "out_dir": str(odir),
        "sorties_exported": exported,
        "confirmed_sorties_exported": confirmed_exported,
        "total_frames": total_frames,
        "bad_json_rows": total_bad_json,
        "obs_size": [obs_w, obs_h],
        "mouse_scale_px": float(mouse_scale_px),
        "recommended_live_mouse_sens": 18.0,
    }
    (odir / "conversion_meta.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def _even_indices(start: int, end_exclusive: int, n_pick: int) -> List[int]:
    """Select up to n_pick indices across [start, end_exclusive), always including the last frame."""
    span = end_exclusive - start
    if span <= 0 or n_pick <= 0:
        return []
    if span <= n_pick:
        return list(range(start, end_exclusive))
    if n_pick == 1:
        return [end_exclusive - 1]
    raw = [int(round(start + i * (span - 1) / float(n_pick - 1))) for i in range(n_pick)]
    raw[-1] = end_exclusive - 1
    return sorted(set(raw))


def _frame_hist_feature(frame_rgb: np.ndarray) -> np.ndarray:
    """Compute L2-normalized grayscale + saturation 32-bin feature for frame diversity ranking."""
    hsv = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2HSV)
    hist_v = cv2.calcHist([hsv], [2], None, [16], [0, 256]).flatten()
    hist_s = cv2.calcHist([hsv], [1], None, [16], [0, 256]).flatten()
    feat = np.concatenate([hist_v, hist_s]).astype(np.float32)
    norm = float(np.linalg.norm(feat))
    return feat / norm if norm > 1e-6 else feat


def _select_diverse_indices(
    features: Sequence[np.ndarray],
    seed_features: Sequence[np.ndarray],
    limit: int,
) -> List[int]:
    """Greedy farthest-point selection in histogram space avoiding near-duplicate frames."""
    if limit <= 0 or not features:
        return []
    chosen: List[int] = []
    remaining = list(range(len(features)))
    ref_feats = list(seed_features)

    while remaining and len(chosen) < limit:
        if not ref_feats:
            pick = remaining[0]
        else:
            ref_mat = np.stack(ref_feats, axis=0)
            cand_mat = np.stack([features[i] for i in remaining], axis=0)
            # Cosine similarity <= 1 -> distance = 1 - max_sim
            max_sim = np.max(cand_mat @ ref_mat.T, axis=1)
            pick = remaining[int(np.argmin(max_sim))]
        chosen.append(pick)
        ref_feats.append(features[pick])
        remaining.remove(pick)
    return chosen


def _build_contact_sheet(
    image_paths: Sequence[Tuple[str, Path]],
    out_path: Path,
    cols: int = 4,
    rows: int = 4,
    tile_size: Tuple[int, int] = (320, 216),
) -> Optional[Path]:
    """Render up to 16 selected cropped frames into a labeled 4x4 JPEG contact sheet."""
    if not image_paths:
        return None
    n_tiles = min(len(image_paths), cols * rows)
    tw, th = int(tile_size[0]), int(tile_size[1])
    canvas = Image.new("RGB", (cols * tw, rows * th), (18, 20, 24))
    draw = ImageDraw.Draw(canvas)

    for idx in range(n_tiles):
        label, path = image_paths[idx]
        r_i, c_i = divmod(idx, cols)
        x0, y0 = c_i * tw, r_i * th
        try:
            tile = Image.open(path).convert("RGB").resize((tw, th), Image.Resampling.BILINEAR)
            canvas.paste(tile, (x0, y0))
        except Exception:
            pass
        draw.rectangle([x0 + 2, y0 + 2, x0 + tw - 4, y0 + 20], fill=(12, 16, 22))
        draw.text((x0 + 6, y0 + 5), label[:42], fill=(245, 215, 90))

    canvas.save(out_path, quality=88)
    return out_path


def extract_kamikaze_yolo_batch(
    kamikaze_dir: Union[str, Path],
    out_dir: Union[str, Path],
    kill_log_path: Optional[Union[str, Path]] = None,
    count: int = 120,
    kill_tail_frames: int = 4,
    min_sortie_frames: int = 20,
    jpeg_quality: int = 90,
) -> Dict[str, Any]:
    """Curate a cropped, diverse terminal-frame RGB YOLO batch prioritizing confirmed kills."""
    kdir = Path(kamikaze_dir)
    odir = Path(out_dir)
    if odir.exists():
        shutil.rmtree(odir)
    odir.mkdir(parents=True, exist_ok=True)

    target_count = max(1, int(count))
    confirmed = (
        resolve_confirmed_kill_sorties(kdir, kill_log_path, min_frames=15)
        if kill_log_path is not None
        else {}
    )
    sorties = _scan_sorties(kdir)
    by_id = {s["sortie_id"]: s for s in sorties}

    selected_items: List[Dict[str, Any]] = []
    seed_features: List[np.ndarray] = []

    # Priority 1: confirmed-kill terminal frames (indoor kills first, then outdoor kills)
    ordered_kills = sorted(
        confirmed.items(),
        key=lambda kv: (0 if kv[1]["zone"] == "indoor" else 1, kv[0]),
    )
    for sid, info in ordered_kills:
        if len(selected_items) >= target_count:
            break
        s = by_id.get(sid)
        if s is None or not s["frames"]:
            continue
        frames: List[Path] = s["frames"]
        n = len(frames)
        tail_len = min(n, min(12, max(int(kill_tail_frames), int(round(n * 0.25)))))
        idxs = _even_indices(n - tail_len, n, min(int(kill_tail_frames), target_count - len(selected_items)))
        for idx in idxs:
            fpath = frames[idx]
            try:
                rgb = np.asarray(Image.open(fpath).convert("RGB"), dtype=np.uint8)
            except Exception:
                continue
            cropped = crop_kamikaze_4x3(rgb)
            seed_features.append(_frame_hist_feature(cropped))
            fnum = fpath.stem.replace("frame_", "")
            out_name = f"kill_{info['zone']}_{sid}_f{fnum}.jpg"
            out_path = odir / out_name
            Image.fromarray(cropped).save(out_path, quality=int(jpeg_quality))
            selected_items.append(
                {
                    "file": out_name,
                    "source_sortie": sid,
                    "source_frame": fpath.name,
                    "priority": "confirmed_kill",
                    "zone": info["zone"],
                    "cropped_shape": [int(cropped.shape[1]), int(cropped.shape[0])],
                    "out_path": out_path,
                }
            )

    # Priority 2: remaining sorties >= min_sortie_frames (prefer indoor targets, select diverse terminal frames)
    remaining_slots = max(0, target_count - len(selected_items))
    if remaining_slots > 0:
        pool_candidates: List[Tuple[int, str, str, Path, np.ndarray, np.ndarray]] = []
        other_sorties = [
            s
            for s in sorties
            if s["sortie_id"] not in confirmed and int(s["frame_count"]) >= int(min_sortie_frames)
        ]
        other_sorties.sort(key=lambda s: (0 if s.get("zone") == "indoor" else 1, s["sortie_id"]))

        for s in other_sorties:
            sid = str(s["sortie_id"])
            zone = str(s.get("zone") or "unknown")
            frames = s["frames"]
            n = len(frames)
            tail_len = min(n, max(3, int(round(n * 0.25))))
            for idx in _even_indices(n - tail_len, n, 3):
                fpath = frames[idx]
                try:
                    rgb = np.asarray(Image.open(fpath).convert("RGB"), dtype=np.uint8)
                except Exception:
                    continue
                cropped = crop_kamikaze_4x3(rgb)
                feat = _frame_hist_feature(cropped)
                prio = 0 if zone == "indoor" else 1
                pool_candidates.append((prio, sid, zone, fpath, cropped, feat))

        indoor_cands = [c for c in pool_candidates if c[0] == 0]
        outdoor_cands = [c for c in pool_candidates if c[0] != 0]

        for group in (indoor_cands, outdoor_cands):
            if remaining_slots <= 0 or not group:
                continue
            pick_n = min(remaining_slots, len(group))
            chosen_idxs = _select_diverse_indices(
                [c[5] for c in group],
                seed_features=seed_features,
                limit=pick_n,
            )
            for gi in chosen_idxs:
                _, sid, zone, fpath, cropped, feat = group[gi]
                seed_features.append(feat)
                fnum = fpath.stem.replace("frame_", "")
                out_name = f"{zone}_{sid}_f{fnum}.jpg"
                out_path = odir / out_name
                Image.fromarray(cropped).save(out_path, quality=int(jpeg_quality))
                selected_items.append(
                    {
                        "file": out_name,
                        "source_sortie": sid,
                        "source_frame": fpath.name,
                        "priority": "diverse_terminal",
                        "zone": zone,
                        "cropped_shape": [int(cropped.shape[1]), int(cropped.shape[0])],
                        "out_path": out_path,
                    }
                )
            remaining_slots = max(0, target_count - len(selected_items))

    classes_path = odir / "classes.txt"
    classes_path.write_text("\n".join(KAMIKAZE_YOLO_CLASSES) + "\n", encoding="utf-8")

    # Prioritize confirmed indoor + diverse kills for the 4x4 visual contact sheet
    preview_items = [
        (it["file"], it["out_path"])
        for it in (
            [x for x in selected_items if x["priority"] == "confirmed_kill" and x["zone"] == "indoor"]
            + [x for x in selected_items if x["priority"] == "confirmed_kill" and x["zone"] != "indoor"]
            + [x for x in selected_items if x["priority"] != "confirmed_kill"]
        )
    ]
    sheet_picks = preview_items[:16]
    contact_path = _build_contact_sheet(sheet_picks, odir / "contact_sheet.jpg")

    manifest = {
        "kamikaze_dir": str(kdir),
        "out_dir": str(odir),
        "selected_count": len(selected_items),
        "confirmed_kill_frames": sum(1 for it in selected_items if it["priority"] == "confirmed_kill"),
        "diverse_terminal_frames": sum(1 for it in selected_items if it["priority"] != "confirmed_kill"),
        "indoor_frames": sum(1 for it in selected_items if it["zone"] == "indoor"),
        "classes_file": str(classes_path),
        "contact_sheet": str(contact_path) if contact_path else None,
        "frames": [
            {k: v for k, v in it.items() if k != "out_path"}
            for it in selected_items
        ],
    }
    (odir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest
