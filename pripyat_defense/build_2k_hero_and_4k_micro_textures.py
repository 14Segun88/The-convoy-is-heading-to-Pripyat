# -*- coding: utf-8 -*-
"""
Generates:
1. Seamless periodic 512x512 4K micro-concrete detail pair (`micro_concrete_4k_512_d.png`, `micro_concrete_4k_512_n.png`)
2. 36 crisp 2K (2048px long side, aspect-preserving 1:1 UV) hero diffuse + normal textures
   for Pripyat buildings, ruins, bark, asphalt, grass, and breach rubble.
Always backs up untouched originals into `textures_pre2k_backup/` on first run.
"""
from __future__ import annotations

import os
import shutil
import cv2
import numpy as np

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
TEX_DIR = os.path.join(READY_DIR, "textures")
NORM_DIR = os.path.join(READY_DIR, "normals")
BREACH_TEX_DIR = os.path.join(READY_DIR, "breach_kit", "textures")
BACKUP_DIR = os.path.join(READY_DIR, "textures_pre2k_backup")

HERO_33 = [
    "wall_wall_pripyat_houses.png",
    "wall_wall_house_white_01.png",
    "wall_wall_house_white_02.png",
    "wall_wall_house_red_01.png",
    "wall_wall_house_red_02.png",
    "wall_wall_stucco_01.png",
    "wall_wall_stucco_05.png",
    "wall_wall_stucco_06.png",
    "wall_wall_stena_01.png",
    "wall_wall_ceiling_01.png",
    "tile_tile_white_01.png",
    "tile_tile_white_blasted_01.png",
    "crete_crete_beton_lom.png",
    "crete_crete_walls_02.png",
    "crete_crete_walls_old_01.png",
    "crete_crete_beton_4.png",
    "crete_crete_beton_8.png",
    "crete_crete_dirt_4.png",
    "crete_crete_stupeni_a.png",
    "briks_briks_br3.png",
    "briks_briks_br4.png",
    "briks_briks_stucco.png",
    "briks_briks_inside_02.png",
    "roof_roof_smola.png",
    "trees_trees_bark_a_01.png",
    "trees_trees_bark_a_02.png",
    "trees_trees_bark_sosna_01.png",
    "trees_trees_bark_sosna_02.png",
    "trees_trees_bark_sux_mox.png",
    "detail_grnd_asphalt.png",
    "detail_grnd_grass_pri.png",
    "grnd_grnd_dirt_dark.png",
    "grnd_grnd_land_01.png",
]

BREACH_3 = [
    ("T_Arty_ConcreteRubble_D.png", "T_Arty_ConcreteRubble_N.png"),
    ("T_Arty_BldgCavity_D.png", "T_Arty_BldgCavity_N.png"),
    ("T_Arty_EarthCrater_D.png", "T_Arty_EarthCrater_N.png"),
]


def _ensure_backup(src_path: str, sub: str, fname: str) -> str:
    bdir = os.path.join(BACKUP_DIR, sub)
    os.makedirs(bdir, exist_ok=True)
    bpath = os.path.join(bdir, fname)
    if not os.path.exists(bpath) and os.path.exists(src_path):
        shutil.copy2(src_path, bpath)
    return bpath if os.path.exists(bpath) else src_path


def _periodic_fbm(size: int, seed: int, octaves=((4, 1.0), (10, 0.72), (24, 0.55), (56, 0.40), (112, 0.28))) -> np.ndarray:
    rng = np.random.default_rng(seed)
    noise_base = rng.standard_normal((size, size)).astype(np.float32)
    f_noise = np.fft.rfft2(noise_base)
    ky = np.fft.fftfreq(size)[:, None] * size
    kx = np.fft.rfftfreq(size)[None, :] * size
    kr = np.sqrt(kx * kx + ky * ky)
    kr[0, 0] = 1.0

    # Band-limited 1/f^0.85 periodic spectrum -> totally seamless micro-mineral grain + fine cracks
    amp = 1.0 / np.power(np.maximum(1.5, kr), 0.92)
    amp[kr < 3.0] *= (kr[kr < 3.0] / 3.0)
    amp[0, 0] = 0.0
    field = np.fft.irfft2(f_noise * amp, s=(size, size)).astype(np.float32)

    # Add subtle pitted pores using wrapped Gaussian disks
    pores = np.zeros((size, size), dtype=np.float32)
    for _ in range(360):
        py = int(rng.integers(0, size))
        px = int(rng.integers(0, size))
        rad = int(rng.integers(1, 4))
        depth = float(rng.uniform(0.35, 1.0))
        for dy in range(-rad, rad + 1):
            for dx in range(-rad, rad + 1):
                d2 = dx * dx + dy * dy
                if d2 <= rad * rad:
                    w = 1.0 - np.sqrt(d2) / (rad + 0.5)
                    pores[(py + dy) % size, (px + dx) % size] -= depth * w

    # Fine hairline micro-cracks wrapped seamlessly
    for _ in range(18):
        cy = float(rng.uniform(0, size))
        cx = float(rng.uniform(0, size))
        ang = float(rng.uniform(0, 2.0 * np.pi))
        steps = int(rng.integers(32, 85))
        for _s in range(steps):
            ang += float(rng.uniform(-0.35, 0.35))
            cx = (cx + np.cos(ang) * 1.1) % size
            cy = (cy + np.sin(ang) * 1.1) % size
            iy, ix = int(cy) % size, int(cx) % size
            pores[iy, ix] = min(pores[iy, ix], -0.85)
            pores[(iy + 1) % size, ix] = min(pores[(iy + 1) % size, ix], -0.45)

    field = (field - field.mean()) / (field.std() + 1e-6)
    pores = (pores - pores.mean()) / (pores.std() + 1e-6)
    comb = 0.76 * field + 0.24 * pores
    comb = (comb - comb.mean()) / (comb.std() + 1e-6)
    return comb


def generate_micro_concrete_512() -> None:
    size = 512
    h = _periodic_fbm(size, seed=20090426)

    # Diffuse modulation texture centered cleanly around 128 (~102..154)
    d_f = np.clip(128.0 + h * 15.5, 64.0, 192.0).astype(np.uint8)
    d_rgb = np.stack([d_f, d_f, d_f], axis=-1)
    d_path = os.path.join(TEX_DIR, "micro_concrete_4k_512_d.png")
    cv2.imwrite(d_path, d_rgb)

    # Seamless tangent normal via cyclic differences (np.roll -> zero tile seam!)
    dx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * 0.5
    dy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * 0.5
    strength = 1.45
    nx = -dx * strength
    ny = -dy * strength
    nz = np.ones_like(h, dtype=np.float32)
    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len

    # OpenCV writes BGR
    nr = np.clip((nx * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    ng = np.clip((ny * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    nb = np.clip((nz * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    n_bgr = np.stack([nb, ng, nr], axis=-1)
    n_path = os.path.join(TEX_DIR, "micro_concrete_4k_512_n.png")
    cv2.imwrite(n_path, n_bgr)
    print(f"[MICRO] Generated 512x512 pair: {d_path}, {n_path}")


def _tile_periodic_grain(h_tile: np.ndarray, out_h: int, out_w: int) -> np.ndarray:
    th, tw = h_tile.shape[:2]
    reps_y = (out_h + th - 1) // th
    reps_x = (out_w + tw - 1) // tw
    tiled = np.tile(h_tile, (reps_y, reps_x))[:out_h, :out_w]
    return tiled


def _upscale_diffuse_2k(src_bgr_or_bgra: np.ndarray, grain_tile: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    h, w = src_bgr_or_bgra.shape[:2]
    long_side = max(h, w)
    scale = 2048.0 / float(long_side)
    new_w = max(8, int(round(w * scale)))
    new_h = max(8, int(round(h * scale)))

    has_alpha = (src_bgr_or_bgra.ndim == 3 and src_bgr_or_bgra.shape[2] == 4)
    bgr = src_bgr_or_bgra[:, :, :3] if src_bgr_or_bgra.ndim == 3 else cv2.cvtColor(src_bgr_or_bgra, cv2.COLOR_GRAY2BGR)
    alpha = src_bgr_or_bgra[:, :, 3] if has_alpha else None

    if new_w != w or new_h != h:
        up_bgr = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)
        if alpha is not None:
            up_a = cv2.resize(alpha, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)
        else:
            up_a = None
    else:
        up_bgr = bgr.copy()
        up_a = alpha.copy() if alpha is not None else None

    # Edge-preserving bilateral micro-contrast boost
    smooth = cv2.bilateralFilter(up_bgr, d=5, sigmaColor=22, sigmaSpace=5).astype(np.float32)
    up_f = up_bgr.astype(np.float32)
    detail = up_f - smooth
    enhanced = up_f + 0.55 * detail

    # Mineral micro-grain masked out on dark window glass (< 0.16 luma)
    luma = (0.114 * up_f[:, :, 0] + 0.587 * up_f[:, :, 1] + 0.299 * up_f[:, :, 2]) / 255.0
    win_mask = np.clip((luma - 0.16) / 0.12, 0.0, 1.0).astype(np.float32)
    grain = _tile_periodic_grain(grain_tile, new_h, new_w)
    grain_mod = 1.0 + grain * 0.032 * win_mask
    enhanced *= grain_mod[:, :, None]

    out_bgr = np.clip(enhanced, 0.0, 255.0).astype(np.uint8)
    if up_a is not None:
        out_img = np.dstack([out_bgr, up_a])
    else:
        out_img = out_bgr
    return out_img, out_bgr


def _build_sharp_2k_normal(out_bgr_2k: np.ndarray, orig_norm_path: str | None) -> np.ndarray:
    new_h, new_w = out_bgr_2k.shape[:2]
    gray = cv2.cvtColor(out_bgr_2k, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    # High-frequency detail Sobel gradient from crisp 2K diffuse
    blur_low = cv2.GaussianBlur(gray, (0, 0), 3.0)
    hf = gray - blur_low
    gx = cv2.Sobel(hf, cv2.CV_32F, 1, 0, ksize=3) * 1.15
    gy = cv2.Sobel(hf, cv2.CV_32F, 0, 1, ksize=3) * 1.15

    if orig_norm_path and os.path.exists(orig_norm_path):
        n_orig = cv2.imread(orig_norm_path, cv2.IMREAD_COLOR)
        if n_orig is not None:
            if n_orig.shape[0] != new_h or n_orig.shape[1] != new_w:
                n_orig = cv2.resize(n_orig, (new_w, new_h), interpolation=cv2.INTER_CUBIC)
            nf = n_orig.astype(np.float32) / 255.0
            bnx = nf[:, :, 2] * 2.0 - 1.0
            bny = nf[:, :, 1] * 2.0 - 1.0
            bnz = np.maximum(0.05, nf[:, :, 0] * 2.0 - 1.0)
            nx = bnx - gx * 0.70
            ny = bny - gy * 0.70
            nz = bnz
        else:
            nx, ny, nz = -gx * 1.2, -gy * 1.2, np.ones_like(gray)
    else:
        nx, ny, nz = -gx * 1.2, -gy * 1.2, np.ones_like(gray)

    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nr = np.clip((nx * inv_len * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    ng = np.clip((ny * inv_len * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    nb = np.clip((nz * inv_len * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    return np.stack([nb, ng, nr], axis=-1)


def main() -> None:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    generate_micro_concrete_512()
    grain_tile = np.clip(_periodic_fbm(512, seed=19860501), -2.5, 2.5) / 2.5

    done_count = 0
    for fn in HERO_33:
        dst_d = os.path.join(TEX_DIR, fn)
        if not os.path.exists(dst_d):
            print(f"[WARN] Missing hero diffuse: {dst_d}")
            continue
        bak_d = _ensure_backup(dst_d, "textures", fn)
        img_d = cv2.imread(bak_d, cv2.IMREAD_UNCHANGED)
        if img_d is None:
            print(f"[WARN] Failed read: {bak_d}")
            continue
        out_d, out_bgr = _upscale_diffuse_2k(img_d, grain_tile)
        cv2.imwrite(dst_d, out_d)

        # Resolve or create matching 2K normal file (*_nor.png in textures/, else *_pbr_n.png in normals/)
        stem = os.path.splitext(fn)[0]
        nor_in_tex = os.path.join(TEX_DIR, stem + "_nor.png")
        nor_in_nrm = os.path.join(NORM_DIR, stem + "_nor.png")
        pbr_in_nrm = os.path.join(NORM_DIR, stem + "_pbr_n.png")
        os.makedirs(NORM_DIR, exist_ok=True)
        if os.path.exists(nor_in_tex):
            dst_n, nor_fn, sub_n = nor_in_tex, stem + "_nor.png", "textures"
            bak_n = _ensure_backup(dst_n, sub_n, nor_fn)
        elif os.path.exists(nor_in_nrm):
            dst_n, nor_fn, sub_n = nor_in_nrm, stem + "_nor.png", "normals"
            bak_n = _ensure_backup(dst_n, sub_n, nor_fn)
        else:
            dst_n, nor_fn = pbr_in_nrm, stem + "_pbr_n.png"
            bak_n = dst_n if os.path.exists(dst_n) else None
        out_n = _build_sharp_2k_normal(out_bgr, bak_n)
        cv2.imwrite(dst_n, out_n)
        done_count += 1
        h2, w2 = out_d.shape[:2]
        print(f"[{done_count:02d}/36] {fn} -> {w2}x{h2}" + (f" (+ {nor_fn})" if dst_n else ""))

    for d_fn, n_fn in BREACH_3:
        dst_d = os.path.join(BREACH_TEX_DIR, d_fn)
        dst_n = os.path.join(BREACH_TEX_DIR, n_fn)
        if not os.path.exists(dst_d):
            print(f"[WARN] Missing breach tex: {dst_d}")
            continue
        bak_d = _ensure_backup(dst_d, "breach_kit_textures", d_fn)
        bak_n = _ensure_backup(dst_n, "breach_kit_textures", n_fn) if os.path.exists(dst_n) else None
        img_d = cv2.imread(bak_d, cv2.IMREAD_UNCHANGED)
        out_d, out_bgr = _upscale_diffuse_2k(img_d, grain_tile)
        cv2.imwrite(dst_d, out_d)
        if os.path.exists(dst_n):
            out_n = _build_sharp_2k_normal(out_bgr, bak_n)
            cv2.imwrite(dst_n, out_n)
        done_count += 1
        h2, w2 = out_d.shape[:2]
        print(f"[{done_count:02d}/36] {d_fn} -> {w2}x{h2} (+ {n_fn})")

    print(f"COMPLETED_2K_4K_GENERATION count={done_count}")


if __name__ == "__main__":
    main()
