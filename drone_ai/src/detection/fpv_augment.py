"""Analog-FPV camera appearance augmentation bridging clean Recon RGB to noisy Kamikaze FPV."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
from typing import Any, Dict, Optional, Union

import cv2
import numpy as np
from PIL import Image

_IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def make_analog_fpv_copy(frame_rgb: np.ndarray, seed: int = 0) -> np.ndarray:
    """Apply subtle analog-FPV softness, desaturation, and static grain without altering geometry."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3 or arr.size == 0:
        return arr

    rgb = arr[..., :3]
    soft = cv2.GaussianBlur(rgb, (3, 3), 0.6)
    hsv = cv2.cvtColor(soft, cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[..., 1] = np.clip(hsv[..., 1] * 0.78, 0.0, 255.0)
    hsv[..., 2] = np.clip(hsv[..., 2] * 0.96 + 8.0, 0.0, 255.0)
    desat = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB).astype(np.float32)

    rng = np.random.default_rng(int(seed))
    noise = rng.normal(0.0, 14.0, size=desat.shape).astype(np.float32)
    out = np.clip(desat + noise, 0.0, 255.0).astype(np.uint8)
    return out


def build_fpv_augmented_dataset(
    source_dir: Union[str, Path],
    out_dir: Union[str, Path],
    classes_file: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Export analog-FPV augmented copies of every labeled image with verbatim YOLO labels."""
    src = Path(source_dir)
    if not src.exists():
        raise FileNotFoundError(f"Source directory not found: {src}")

    dst = Path(out_dir)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)

    exported = 0
    skipped_unlabeled = 0
    images = sorted(
        p
        for p in src.iterdir()
        if p.is_file()
        and p.suffix.lower() in _IMAGE_EXTS
        and not p.name.lower().startswith(("contact_sheet", "_preview"))
    )

    for idx, img_path in enumerate(images):
        lbl_path = img_path.with_suffix(".txt")
        if not lbl_path.exists():
            skipped_unlabeled += 1
            continue
        rgb = np.asarray(Image.open(img_path).convert("RGB"), dtype=np.uint8)
        aug_rgb = make_analog_fpv_copy(rgb, seed=idx)
        out_stem = f"fpv_{img_path.stem}"
        Image.fromarray(aug_rgb).save(dst / f"{out_stem}.jpg", quality=85)
        shutil.copy2(lbl_path, dst / f"{out_stem}.txt")
        exported += 1

    cls_src = Path(classes_file) if classes_file is not None else (src / "classes.txt")
    if cls_src.exists():
        shutil.copy2(cls_src, dst / "classes.txt")

    if exported == 0:
        raise ValueError(f"No labeled images found in {src} to augment.")

    return {
        "source_dir": str(src),
        "out_dir": str(dst),
        "exported_images": exported,
        "skipped_unlabeled": skipped_unlabeled,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate analog-FPV augmented copies of labeled RGB YOLO frames."
    )
    parser.add_argument("--source", type=str, required=True, help="Input folder with labeled RGB images + .txt files.")
    parser.add_argument("--out", type=str, required=True, help="Output folder for fpv_* images and copied .txt labels.")
    parser.add_argument("--classes", type=str, default=None, help="Optional classes.txt path.")
    return parser.parse_args()


def main() -> int:
    """CLI entrypoint for analog-FPV dataset augmentation."""
    args = _parse_args()
    stats = build_fpv_augmented_dataset(
        source_dir=args.source,
        out_dir=args.out,
        classes_file=args.classes,
    )
    print(
        f"FPV augmentation complete: {stats['exported_images']} images "
        f"(skipped_unlabeled={stats['skipped_unlabeled']}) -> {stats['out_dir']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
