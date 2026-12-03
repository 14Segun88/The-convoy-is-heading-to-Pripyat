"""Dataset curation, diverse batch selection, YOLO validation, and train/val splitting."""

from __future__ import annotations

import json
from pathlib import Path
import random
import shutil
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import zipfile

import numpy as np
from PIL import Image
import yaml

from ..utils.config import PROJECT_ROOT

DEFAULT_CLASSES_PATH: Path = PROJECT_ROOT / "data" / "yolo_dataset" / "classes.txt"
_IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def load_classes(classes_file: Union[str, Path] = DEFAULT_CLASSES_PATH) -> List[str]:
    """Load non-empty ordered class names from a classes.txt file."""
    path = Path(classes_file)
    if not path.exists():
        raise FileNotFoundError(f"Classes file not found: {path}")
    classes = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not classes:
        raise ValueError(f"Classes file is empty: {path}")
    return classes


def _compute_image_stats_and_embedding(img_path: Path) -> Tuple[float, float, np.ndarray]:
    """Compute brightness mean, std, and L2-normalized visual diversity embedding."""
    with Image.open(img_path) as im:
        rgb = im.convert("RGB")
        arr_full = np.asarray(rgb, dtype=np.uint8)
        small = rgb.resize((32, 18), Image.Resampling.BILINEAR)
        arr_small = np.asarray(small, dtype=np.float32).reshape(-1) / 255.0
        gray_small = np.asarray(small.convert("L"), dtype=np.uint8)

    mean_bright = float(arr_full.mean())
    std_bright = float(arr_full.std())
    hist, _ = np.histogram(gray_small, bins=16, range=(0, 256))
    hist_f = hist.astype(np.float32)
    hist_f /= max(1.0, float(hist_f.sum()))

    emb = np.concatenate([arr_small, hist_f * 4.0], axis=0)
    norm = float(np.linalg.norm(emb))
    if norm > 1e-8:
        emb /= norm
    return mean_bright, std_bright, emb


def select_diverse_batch(
    source_dir: Union[str, Path],
    out_dir: Union[str, Path],
    count: int = 100,
    min_std: float = 16.0,
    min_brightness: float = 20.0,
    classes_file: Optional[Union[str, Path]] = DEFAULT_CLASSES_PATH,
    clear_existing: bool = True,
) -> Dict[str, Any]:
    """Select up to `count` maximally diverse frames via greedy farthest-point sampling."""
    src = Path(source_dir)
    dst = Path(out_dir)
    if not src.exists():
        raise FileNotFoundError(f"Source screenshot directory not found: {src}")

    images = sorted(
        p for p in src.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
    )
    if not images:
        raise ValueError(f"No images found in {src}")

    candidates: List[Path] = []
    candidate_stds: List[float] = []
    candidate_embs: List[np.ndarray] = []
    rejected: List[Dict[str, Any]] = []

    for p in images:
        mean_b, std_b, emb = _compute_image_stats_and_embedding(p)
        if std_b < min_std or mean_b < min_brightness:
            rejected.append(
                {
                    "filename": p.name,
                    "mean": round(mean_b, 2),
                    "std": round(std_b, 2),
                }
            )
            continue
        candidates.append(p)
        candidate_stds.append(std_b)
        candidate_embs.append(emb)

    if not candidates:
        raise ValueError(
            f"All {len(images)} images were filtered out (min_std={min_std}, min_brightness={min_brightness})."
        )

    embs = np.stack(candidate_embs, axis=0)
    target_k = min(int(count), len(candidates))

    first_idx = int(np.argmax(candidate_stds))
    selected_indices: List[int] = [first_idx]
    selected_set = {first_idx}
    min_dists = 1.0 - (embs @ embs[first_idx])

    while len(selected_indices) < target_k:
        # Exclude already picked indices
        min_dists[selected_indices[-1]] = -1.0
        next_idx = int(np.argmax(min_dists))
        if next_idx in selected_set:
            break
        selected_indices.append(next_idx)
        selected_set.add(next_idx)
        new_dists = 1.0 - (embs @ embs[next_idx])
        min_dists = np.minimum(min_dists, new_dists)

    # Preserve chronological order when copying selected frames
    selected_sorted_idx = sorted(selected_indices)
    selected_paths = [candidates[i] for i in selected_sorted_idx]
    remaining_paths = [candidates[i] for i in range(len(candidates)) if i not in selected_set]

    if clear_existing and dst.exists():
        for old in dst.iterdir():
            if old.is_file() and old.suffix.lower() in _IMAGE_EXTS:
                old.unlink()
    dst.mkdir(parents=True, exist_ok=True)

    for p in selected_paths:
        shutil.copy2(p, dst / p.name)

    if classes_file is not None and Path(classes_file).exists():
        shutil.copy2(classes_file, dst / "classes.txt")

    manifest = {
        "source_dir": str(src.resolve()),
        "out_dir": str(dst.resolve()),
        "total_source_images": len(images),
        "candidates_passed_filter": len(candidates),
        "selected_count": len(selected_paths),
        "remaining_count": len(remaining_paths),
        "rejected_count": len(rejected),
        "min_std": float(min_std),
        "min_brightness": float(min_brightness),
        "selected_files": [p.name for p in selected_paths],
        "remaining_files": [p.name for p in remaining_paths],
        "rejected_files": rejected,
    }
    with (dst / "batch_manifest.json").open("w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)

    return manifest


def validate_yolo_label(
    label_path: Union[str, Path],
    num_classes: int = 14,
) -> Tuple[List[int], List[str]]:
    """Validate a YOLO .txt annotation file and return (class_ids, error_messages)."""
    path = Path(label_path)
    class_ids: List[int] = []
    errors: List[str] = []

    raw_lines = path.read_text(encoding="utf-8").splitlines()
    for line_no, raw in enumerate(raw_lines, start=1):
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 5:
            errors.append(f"{path.name}:{line_no}: expected 5 fields, got {len(parts)}")
            continue
        try:
            cls_id = int(parts[0])
            cx, cy, w, h = (float(v) for v in parts[1:])
        except ValueError:
            errors.append(f"{path.name}:{line_no}: invalid numeric value")
            continue

        if not (0 <= cls_id < num_classes):
            errors.append(f"{path.name}:{line_no}: class {cls_id} outside [0, {num_classes - 1}]")
            continue
        if not (0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0 and 0.0 < w <= 1.0 and 0.0 < h <= 1.0):
            errors.append(f"{path.name}:{line_no}: normalized box out of bounds ({cx}, {cy}, {w}, {h})")
            continue
        class_ids.append(cls_id)

    return class_ids, errors


def _extract_labels_from_zip(zip_path: Path, target_dir: Path) -> Path:
    """Extract .txt label files from a makesense.ai YOLO export .zip into target_dir."""
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.namelist():
            if member.lower().endswith(".txt") and not member.endswith("/"):
                name = Path(member).name
                if name.lower() == "classes.txt":
                    continue
                (target_dir / name).write_bytes(zf.read(member))
    return target_dir


def split_labeled_dataset(
    labeled_dir: Union[str, Path],
    dataset_root: Union[str, Path],
    classes_file: Union[str, Path] = DEFAULT_CLASSES_PATH,
    val_ratio: float = 0.15,
    seed: int = 42,
    labels_dir: Optional[Union[str, Path]] = None,
    include_unlabeled_as_empty: bool = False,
) -> Dict[str, Any]:
    """Validate annotated YOLO labels, split into train/val, and write dataset.yaml."""
    src_dir = Path(labeled_dir)
    root = Path(dataset_root)
    classes = load_classes(classes_file)

    images = sorted(
        p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
    )
    if not images:
        raise ValueError(f"No images found in {src_dir}")

    extracted_tmp: Optional[Path] = None
    explicit_labels_dir: Optional[Path] = None
    if labels_dir is not None:
        lp = Path(labels_dir)
        if lp.is_file() and lp.suffix.lower() == ".zip":
            extracted_tmp = root / "_extracted_labels_tmp"
            explicit_labels_dir = _extract_labels_from_zip(lp, extracted_tmp)
        else:
            explicit_labels_dir = lp

    search_dirs: List[Path] = []
    if explicit_labels_dir is not None:
        search_dirs.append(explicit_labels_dir)
    if (src_dir / "labels").is_dir():
        search_dirs.append(src_dir / "labels")
    search_dirs.append(src_dir)

    paired: List[Tuple[Path, Optional[Path], List[int]]] = []
    all_errors: List[str] = []
    class_counts: Dict[str, int] = {name: 0 for name in classes}
    empty_label_count = 0

    for img_path in images:
        lbl_path: Optional[Path] = None
        for s_dir in search_dirs:
            cand = s_dir / f"{img_path.stem}.txt"
            if cand.exists():
                lbl_path = cand
                break

        if lbl_path is None:
            if include_unlabeled_as_empty:
                empty_label_count += 1
                paired.append((img_path, None, []))
            continue

        cids, errs = validate_yolo_label(lbl_path, num_classes=len(classes))
        if errs:
            all_errors.extend(errs)
            continue
        if not cids:
            empty_label_count += 1
        for cid in cids:
            class_counts[classes[cid]] += 1
        paired.append((img_path, lbl_path, cids))

    if all_errors:
        if extracted_tmp and extracted_tmp.exists():
            shutil.rmtree(extracted_tmp, ignore_errors=True)
        raise ValueError("Invalid YOLO labels detected:\n" + "\n".join(all_errors[:15]))

    if not paired:
        if extracted_tmp and extracted_tmp.exists():
            shutil.rmtree(extracted_tmp, ignore_errors=True)
        raise ValueError(
            f"No matching .txt annotation files found for images in {src_dir}."
        )

    rng = random.Random(seed)
    shuffled = list(paired)
    rng.shuffle(shuffled)

    if len(shuffled) == 1:
        val_count = 0
    else:
        val_count = max(1, min(len(shuffled) - 1, int(round(len(shuffled) * val_ratio))))
    val_items = shuffled[:val_count]
    train_items = shuffled[val_count:]

    # Rebuild train/val directories cleanly
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        sub_dir = root / sub
        if sub_dir.exists():
            shutil.rmtree(sub_dir)
        sub_dir.mkdir(parents=True, exist_ok=True)

    def _copy_split(items: Sequence[Tuple[Path, Optional[Path], List[int]]], split: str) -> None:
        img_out = root / "images" / split
        lbl_out = root / "labels" / split
        for img_p, lbl_p, _cids in items:
            shutil.copy2(img_p, img_out / img_p.name)
            if lbl_p is not None:
                shutil.copy2(lbl_p, lbl_out / f"{img_p.stem}.txt")
            else:
                (lbl_out / f"{img_p.stem}.txt").write_text("", encoding="utf-8")

    _copy_split(train_items, "train")
    _copy_split(val_items, "val")

    if extracted_tmp and extracted_tmp.exists():
        shutil.rmtree(extracted_tmp, ignore_errors=True)

    dataset_yaml_path = root / "dataset.yaml"
    yaml_payload = {
        "path": str(root.resolve().as_posix()),
        "train": "images/train",
        "val": "images/val" if val_items else "images/train",
        "nc": len(classes),
        "names": {i: name for i, name in enumerate(classes)},
    }
    with dataset_yaml_path.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(yaml_payload, fh, allow_unicode=True, sort_keys=False)

    return {
        "total_labeled": len(paired),
        "train_count": len(train_items),
        "val_count": len(val_items),
        "empty_label_count": empty_label_count,
        "class_counts": class_counts,
        "dataset_yaml": str(dataset_yaml_path),
    }


def merge_labeled_datasets(
    source_dirs: Sequence[Union[str, Path]],
    dataset_root: Union[str, Path],
    classes_file: Union[str, Path] = DEFAULT_CLASSES_PATH,
    val_ratio: float = 0.15,
    seed: int = 42,
    include_unlabeled_as_empty: bool = False,
    skip_missing: bool = False,
) -> Dict[str, Any]:
    """Merge multiple YOLO datasets (e.g. close/mid/far floors) with collision-free prefixes."""
    classes = load_classes(classes_file)
    root = Path(dataset_root)

    train_items: List[Tuple[str, Path, Optional[Path], List[int]]] = []
    val_items: List[Tuple[str, Path, Optional[Path], List[int]]] = []
    all_errors: List[str] = []
    class_counts: Dict[str, int] = {name: 0 for name in classes}
    empty_label_count = 0
    per_source: Dict[str, Dict[str, int]] = {}

    for idx, raw_src in enumerate(source_dirs):
        src = Path(raw_src)
        if not src.exists():
            if skip_missing:
                continue
            raise FileNotFoundError(f"Source dataset directory not found: {src}")

        img_dir = (src / "images") if (src / "images").is_dir() else src
        lbl_dir = (src / "labels") if (src / "labels").is_dir() else src
        images = sorted(
            p for p in img_dir.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
        )
        if not images:
            if skip_missing:
                continue
            raise ValueError(f"No images found in {img_dir}")

        clean_name = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in src.name).strip("_") or "floor"
        prefix = f"s{idx}_{clean_name}"
        src_paired: List[Tuple[str, Path, Optional[Path], List[int]]] = []

        for img_path in images:
            cand = lbl_dir / f"{img_path.stem}.txt"
            lbl_path: Optional[Path] = cand if cand.exists() else None
            if lbl_path is None:
                cand_root = src / f"{img_path.stem}.txt"
                if cand_root.exists():
                    lbl_path = cand_root
            if lbl_path is None:
                if include_unlabeled_as_empty:
                    empty_label_count += 1
                    src_paired.append((prefix, img_path, None, []))
                continue

            cids, errs = validate_yolo_label(lbl_path, num_classes=len(classes))
            if errs:
                all_errors.extend(f"[{src.name}] {e}" for e in errs)
                continue
            if not cids:
                empty_label_count += 1
            for cid in cids:
                class_counts[classes[cid]] += 1
            src_paired.append((prefix, img_path, lbl_path, cids))

        if not src_paired:
            continue

        rng = random.Random(seed + idx)
        shuffled = list(src_paired)
        rng.shuffle(shuffled)
        if len(shuffled) == 1:
            src_val_count = 0
        else:
            src_val_count = max(1, min(len(shuffled) - 1, int(round(len(shuffled) * val_ratio))))
        src_val = shuffled[:src_val_count]
        src_train = shuffled[src_val_count:]
        val_items.extend(src_val)
        train_items.extend(src_train)

        src_key = src.name if src.name not in per_source else f"{src.name}_{idx}"
        per_source[src_key] = {
            "total": len(src_paired),
            "pos": sum(1 for _p, _l, _lp, cids in src_paired if cids),
            "neg": sum(1 for _p, _l, _lp, cids in src_paired if not cids),
            "boxes": sum(len(cids) for _p, _l, _lp, cids in src_paired),
            "train": len(src_train),
            "val": len(src_val),
        }

    if all_errors:
        raise ValueError("Invalid YOLO labels detected:\n" + "\n".join(all_errors[:15]))
    if not train_items and not val_items:
        raise ValueError("No valid labeled images found across source directories.")

    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        sub_dir = root / sub
        if sub_dir.exists():
            shutil.rmtree(sub_dir)
        sub_dir.mkdir(parents=True, exist_ok=True)

    def _copy_merged(items: Sequence[Tuple[str, Path, Optional[Path], List[int]]], split: str) -> None:
        img_out = root / "images" / split
        lbl_out = root / "labels" / split
        for prefix, img_p, lbl_p, _cids in items:
            shutil.copy2(img_p, img_out / f"{prefix}__{img_p.name}")
            out_lbl = lbl_out / f"{prefix}__{img_p.stem}.txt"
            if lbl_p is not None:
                shutil.copy2(lbl_p, out_lbl)
            else:
                out_lbl.write_text("", encoding="utf-8")

    _copy_merged(train_items, "train")
    _copy_merged(val_items, "val")

    dataset_yaml_path = root / "dataset.yaml"
    yaml_payload = {
        "path": str(root.resolve().as_posix()),
        "train": "images/train",
        "val": "images/val" if val_items else "images/train",
        "nc": len(classes),
        "names": {i: name for i, name in enumerate(classes)},
    }
    with dataset_yaml_path.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(yaml_payload, fh, allow_unicode=True, sort_keys=False)

    return {
        "total_labeled": len(train_items) + len(val_items),
        "train_count": len(train_items),
        "val_count": len(val_items),
        "empty_label_count": empty_label_count,
        "class_counts": class_counts,
        "per_source": per_source,
        "dataset_yaml": str(dataset_yaml_path),
    }
