# -*- coding: utf-8 -*-
"""
Downloads open-source CC0 1.0 Public Domain fluid-simulated 64-frame (8x8)
artillery detonation sprite sheets (`Free - 2D Explosion Animations.zip` from
OpenGameArt) and grades `T_Arty_HE_Flipbook_A.png` and `T_Arty_HE_Flipbook_B.png`
for 60Hz GPU-interpolated UE4 playback with zero tile-bleed margins.
"""

from __future__ import annotations

import io
import os
import urllib.request
import zipfile

import numpy as np
from PIL import Image

ZIP_URL = "https://opengameart.org/sites/default/files/Free%20-%202D%20Explosion%20Animations.zip"
VFX_KIT_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/vfx_kit"
CACHE_ZIP = os.path.join(VFX_KIT_DIR, "open_cc0_explosions.zip")
TEX_DIR = os.path.join(VFX_KIT_DIR, "textures")

SOURCES = {
    "T_Arty_HE_Flipbook_A.png": ("Free - 2D Explosion Animations/Half Sized/explosion 2.png", False),
    "T_Arty_HE_Flipbook_B.png": ("Free - 2D Explosion Animations/Half Sized/explosion 3.png", False),
    "T_Arty_HE_Flipbook_C.png": ("Free - 2D Explosion Animations/Half Sized/explosion 1.png", False),
    "T_Arty_HE_Flipbook_D_Smoke.png": ("Free - 2D Explosion Animations/Half Sized/explosion 4.png", True),
}


def _download_zip_if_needed() -> str:
    os.makedirs(VFX_KIT_DIR, exist_ok=True)
    if os.path.exists(CACHE_ZIP) and os.path.getsize(CACHE_ZIP) > 5_000_000:
        print(f"USING_CACHED_ZIP={CACHE_ZIP} size={os.path.getsize(CACHE_ZIP)}")
        return CACHE_ZIP

    req = urllib.request.Request(
        ZIP_URL,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PripyatDefense/1.0"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    if len(data) < 5_000_000:
        raise RuntimeError(f"Downloaded zip unexpectedly small: {len(data)} bytes")
    with open(CACHE_ZIP, "wb") as f:
        f.write(data)
    print(f"DOWNLOADED_ZIP={CACHE_ZIP} size={len(data)}")
    return CACHE_ZIP


def _process_flipbook_8x8(img_bytes: bytes, out_path: str, smoke_mode: bool = False) -> None:
    im = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    w, h = im.size
    if (w, h) != (2048, 2048):
        im = im.resize((2048, 2048), Image.Resampling.LANCZOS)

    arr = np.array(im, dtype=np.float32) / 255.0
    # Reshape to (row=8, cell_h=256, col=8, cell_w=256, 4)
    tiles = arr.reshape(8, 256, 8, 256, 4)

    # Smooth 4px edge margin feather per 256x256 tile so bilinear UV/mips never bleed
    ramp = np.ones(256, dtype=np.float32)
    ramp[:3] = 0.0
    ramp[3] = 0.35
    ramp[4] = 0.70
    ramp[-3:] = 0.0
    ramp[-4] = 0.35
    ramp[-5] = 0.70
    mask2d = np.outer(ramp, ramp)[None, :, None, :, None]
    tiles[..., 3:4] *= mask2d

    # Process per-frame HE flash & cordite/concrete smoke grading
    non_empty_frames = 0
    for r in range(8):
        for c in range(8):
            f_idx = r * 8 + c
            cell = tiles[r, :, c, :, :]
            rgb = cell[..., :3]
            alp = cell[..., 3]

            if smoke_mode:
                smoke_w = float(np.clip((f_idx - 3.0) / 10.0, 0.0, 1.0))
                if smoke_w > 0.0:
                    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
                    ash = np.stack([lum * 0.64, lum * 0.61, lum * 0.58], axis=-1)
                    rgb = rgb * (1.0 - 0.85 * smoke_w) + ash * (0.85 * smoke_w)
                    if f_idx <= 54:
                        alp = np.clip(alp * (1.0 + 0.36 * smoke_w), 0.0, 1.0)
                    else:
                        tail = 1.0 - 0.70 * ((f_idx - 54.0) / 9.0)
                        alp = np.clip(alp * tail, 0.0, 1.0)
            else:
                # Late-frame smoke toning: keep fiery frames 0..20 bright/hot, shift frames 14..60
                # toward dark grey-brown HE artillery cordite + pulverized concrete smoke
                smoke_w = float(np.clip((f_idx - 12.0) / 24.0, 0.0, 1.0))
                if smoke_w > 0.0:
                    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
                    ash = np.stack([lum * 0.94, lum * 0.92, lum * 0.90], axis=-1)
                    rgb = rgb * (1.0 - 0.65 * smoke_w) + ash * (0.65 * smoke_w)
                    # Slightly boost mid-late smoke density, then cleanly taper 52..63
                    if f_idx <= 52:
                        alp = np.clip(alp * (1.0 + 0.22 * smoke_w), 0.0, 1.0)
                    else:
                        tail = 1.0 - 0.55 * ((f_idx - 52.0) / 11.0)
                        alp = np.clip(alp * tail, 0.0, 1.0)

            cell[..., :3] = np.clip(rgb, 0.0, 1.0)
            cell[..., 3] = np.clip(alp, 0.0, 1.0)
            if float(alp.max()) > 0.05:
                non_empty_frames += 1

    out_arr = np.clip(tiles.reshape(2048, 2048, 4) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    Image.fromarray(out_arr, mode="RGBA").save(out_path, optimize=False)
    print(f"SAVED_FLIPBOOK={out_path} size=2048x2048 non_empty_frames={non_empty_frames}/64")


def main() -> None:
    zpath = _download_zip_if_needed()
    with zipfile.ZipFile(zpath, "r") as zf:
        names = set(zf.namelist())
        for dst_name, (inner_name, smoke_mode) in SOURCES.items():
            if inner_name not in names:
                raise RuntimeError(f"Expected entry missing in zip: {inner_name}")
            raw_bytes = zf.read(inner_name)
            _process_flipbook_8x8(raw_bytes, os.path.join(TEX_DIR, dst_name), smoke_mode=smoke_mode)


if __name__ == "__main__":
    main()
