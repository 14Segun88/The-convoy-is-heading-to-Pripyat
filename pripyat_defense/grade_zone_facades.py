# -*- coding: utf-8 -*-
"""
Gritty Chernobyl Zone Facade Grading (`grade_zone_facades.py`):
Backs up original Pripyat facade textures (`wall_*`, `briks_*`, `crete_*`, `roof_*`, `tile_*`)
on first run into `textures_orig_backup/` and always grades from the untouched originals:
  - 22% desaturation, 0.90 luminance, subtle cold-ochre Zone cast
  - Vertical rain/rust streak masks darkening toward the bottom
  - 12% tiled photographic grime from `decal_decal_graz1.png`
Preserves alpha channels cleanly for cutout/masked textures.
"""

from __future__ import annotations

import shutil
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

TEX_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\textures")
BACKUP_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\textures_orig_backup")
GRIME_PATH = TEX_DIR / "decal_decal_graz1.png"
PREFIXES = ("wall_", "briks_", "crete_", "roof_", "tile_")


def _streak_mask(h: int, w: int, seed: int) -> np.ndarray:
    """Generates smooth vertical weathered rain/soot streaks stronger toward bottom of facade."""
    rng = np.random.default_rng(seed)
    col_noise = rng.uniform(0.35, 1.0, size=(1, w)).astype(np.float32)
    band = np.repeat(col_noise, h, axis=0)
    # Multi-frequency vertical variation
    row_mod = rng.uniform(0.75, 1.0, size=(h, max(4, w // 16))).astype(np.float32)
    row_im = Image.fromarray((row_mod * 255.0).astype(np.uint8), "L").resize((w, h), Image.BILINEAR)
    band = band * (np.asarray(row_im, dtype=np.float32) / 255.0)
    # Blur heavily along Y, moderately along X to create realistic vertical runoff streaks
    s_im = Image.fromarray(np.clip(band * 255.0, 0, 255).astype(np.uint8), "L")
    s_im = s_im.filter(ImageFilter.GaussianBlur(radius=max(3, min(14, w // 48))))
    streaks = np.asarray(s_im, dtype=np.float32) / 255.0
    # Stronger darkening near bottom (y -> h) and top cornice
    y_grad = np.linspace(0.35, 1.0, h, dtype=np.float32)[:, None]
    streak_dark = 1.0 - 0.16 * (1.0 - streaks) * y_grad
    return streak_dark[:, :, None]


def grade_facades() -> int:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    targets = sorted(
        p for p in TEX_DIR.glob("*.png")
        if p.name.startswith(PREFIXES)
    )
    if not targets:
        raise RuntimeError(f"No facade textures found in {TEX_DIR}")

    for p in targets:
        bkp = BACKUP_DIR / p.name
        if not bkp.exists():
            shutil.copy2(p, bkp)

    grime_src = None
    grime_bkp = BACKUP_DIR / GRIME_PATH.name
    g_file = grime_bkp if grime_bkp.exists() else GRIME_PATH
    if g_file.exists():
        g_im = Image.open(g_file).convert("RGB")
        grime_src = np.asarray(g_im, dtype=np.float32) / 255.0

    count = 0
    for idx, dst in enumerate(targets):
        src = BACKUP_DIR / dst.name
        im = Image.open(src)
        has_alpha = "A" in im.getbands()
        alpha_band = im.getchannel("A") if has_alpha else None
        rgb_im = im.convert("RGB")
        arr = np.asarray(rgb_im, dtype=np.float32) / 255.0
        h, w = arr.shape[:2]

        # 1. 22% desaturation, 0.90 luminance, subtle Zone cold-ochre cast
        luma = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2])[:, :, None]
        desat = luma + 0.78 * (arr - luma)
        graded = desat * 0.90 * np.array([0.97, 0.98, 0.93], dtype=np.float32)[None, None, :]

        # 2. Vertical weathering streaks (strength 0.16, darker toward bottom)
        graded = graded * _streak_mask(h, w, seed=4200 + idx)

        # 3. 12% tiled photographic grime multiply
        if grime_src is not None:
            gh, gw = grime_src.shape[:2]
            ty = (h + gh - 1) // gh
            tx = (w + gw - 1) // gw
            tiled = np.tile(grime_src, (ty, tx, 1))[:h, :w, :]
            graded = graded * (0.88 + 0.12 * tiled)

        out_rgb = Image.fromarray(np.clip(graded * 255.0, 0.0, 255.0).astype(np.uint8), "RGB")
        if has_alpha and alpha_band is not None:
            out_rgb.putalpha(alpha_band)
        out_rgb.save(dst, format="PNG")
        count += 1

    print(f"ZONE_FACADES_GRADED_OK=1 count={count}", flush=True)
    return count


if __name__ == "__main__":
    grade_facades()
