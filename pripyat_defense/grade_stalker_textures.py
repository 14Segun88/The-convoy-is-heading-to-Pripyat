# -*- coding: utf-8 -*-
"""
Chernobyl Zone (S.T.A.L.K.E.R.) Texture Unification Pass (`grade_stalker_textures.py`):
Post-processes all extracted BaseColor/Normal/ARM textures listed in `ak47_kit_manifest.json`
and `defense_kit_manifest.json`:
  - Caps resolution to `2048px` max for FPS AK-47/hands and `1024px` max for vehicles/UAVs/emplacements.
  - Grades every `diff` (BaseColor) texture into Pripyat's dusty, weathered Zone palette:
      28% desaturation + 0.86 luminance + cold Pripyat slate-ochre tint (0.96, 0.97, 0.94)
      + 10% tiled photographic grime from `D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/textures/decal_decal_graz1.png`.
"""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image

GRIME_PATH = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\textures\decal_decal_graz1.png")
AK_MF = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit\ak47_kit_manifest.json")
DEF_MF = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\defense_kit\defense_kit_manifest.json")


def _cap_resize(img: Image.Image, max_dim: int) -> Image.Image:
    w, h = img.size
    if max(w, h) <= max_dim:
        return img
    scale = max_dim / float(max(w, h))
    nw, nh = max(64, int(round(w * scale))), max(64, int(round(h * scale)))
    resample = getattr(Image, "Resampling", Image).LANCZOS
    return img.resize((nw, nh), resample)


def _grade_basecolor(path: Path, grime_src: np.ndarray | None, max_dim: int) -> None:
    if not path.exists():
        return
    im = Image.open(path).convert("RGB")
    im = _cap_resize(im, max_dim)
    arr = np.asarray(im, dtype=np.float32) / 255.0

    # 1. Desaturate vivid plastic hues by 28% toward perceptual luma + 0.86 luminance + Zone slate-ochre cast
    luma = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2])[:, :, None]
    desat = luma + 0.72 * (arr - luma)
    graded = desat * 0.86 * np.array([0.96, 0.97, 0.94], dtype=np.float32)[None, None, :]

    # 2. Blend 10% real tiled Chernobyl photographic grime (multiply + slight surface dust)
    if grime_src is not None:
        h, w = arr.shape[:2]
        gh, gw = grime_src.shape[:2]
        ty = (h + gh - 1) // gh
        tx = (w + gw - 1) // gw
        tiled = np.tile(grime_src, (ty, tx, 1))[:h, :w, :]
        # Multiply darkness + faint mineral dust layer
        graded = graded * (0.90 + 0.14 * tiled)

    out_im = Image.fromarray(np.clip(graded * 255.0, 0.0, 255.0).astype(np.uint8), "RGB")
    out_im.save(path)


def _cap_aux_tex(path: Path, max_dim: int) -> None:
    if not path.exists():
        return
    im = Image.open(path)
    if max(im.size) > max_dim:
        _cap_resize(im, max_dim).save(path)


def grade_all():
    grime_arr = None
    if GRIME_PATH.exists():
        g_im = Image.open(GRIME_PATH).convert("RGB")
        grime_arr = np.asarray(g_im, dtype=np.float32) / 255.0

    seen_diff = set()
    seen_aux = set()
    for mf_path, max_d in ((AK_MF, 2048), (DEF_MF, 1024)):
        if not mf_path.exists():
            continue
        mf = json.loads(mf_path.read_text(encoding="utf-8"))
        for minf in mf.get("materials", {}).values():
            dp = minf.get("diff")
            if dp and dp not in seen_diff:
                seen_diff.add(dp)
                _grade_basecolor(Path(dp), grime_arr, max_d)
            for k in ("nor_gl", "arm"):
                ap = minf.get(k)
                if ap and ap not in seen_aux:
                    seen_aux.add(ap)
                    _cap_aux_tex(Path(ap), min(max_d, 1024))
    print(f"STALKER_TEXTURE_GRADE_OK=1 diff={len(seen_diff)} aux={len(seen_aux)}", flush=True)


if __name__ == "__main__":
    grade_all()
