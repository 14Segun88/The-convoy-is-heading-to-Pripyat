# -*- coding: utf-8 -*-
"""
Generates 1024x1024 PBR Atlas Textures for Pripyat Defense Military Hardware:
  - T_Def_MilAtlas_D.png   (BaseColor sRGB: weathered paint, camo, carbon weave, canvas, gunmetal, optics)
  - T_Def_MilAtlas_N.png   (Tangent-Space Normal map derived from Sobel heightfield + rivets/seams)
  - T_Def_MilAtlas_ORM.png (R=Ambient Occlusion, G=Roughness, B=Metallic)

Atlas Layout (2 columns x 3 rows, UV origin at bottom-left v=0..1, PIL y=0..H top-down):
  - Col 0, UV Row 2 (PIL y:   0..341) : Dark Slate Aerospace Composite (DroneGeneral)
  - Col 1, UV Row 2 (PIL y:   0..341) : Tactical Recon UAV Splinter/Mottled Camo (SquadLeader)
  - Col 0, UV Row 1 (PIL y: 341..682) : Matte Carbon Fiber & Loitering Charcoal (FPV, LoiteringWing)
  - Col 1, UV Row 1 (PIL y: 341..682) : Weathered 4BO Armor Olive-Drab w/ Mud & Edge Chips (UGV, Artillery)
  - Col 0, UV Row 0 (PIL y: 682..1024): Naval Stealth Grey w/ Salt/Waterline Wear (USV)
  - Col 1, UV Row 0 (PIL y: 682..1024): Hardware Sub-Tiles (Gunmetal, Warhead Olive, Sandbag Canvas, Optics Glass)
"""

import os
import numpy as np
from PIL import Image

OUT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\defense_kit"
os.makedirs(OUT_DIR, exist_ok=True)

SIZE = 1024
H_ROW = SIZE // 3  # 341


def _fbm(h: int, w: int, rng: np.random.Generator, octaves=(4, 8, 16, 32, 64)) -> np.ndarray:
    acc = np.zeros((h, w), dtype=np.float32)
    amp = 0.5
    tot = 0.0
    for grid in octaves:
        gh = max(2, grid)
        gw = max(2, grid)
        coarse = rng.random((gh, gw), dtype=np.float32)
        im = Image.fromarray((coarse * 255.0).astype(np.uint8), mode="L").resize((w, h), Image.Resampling.BILINEAR)
        acc += (np.asarray(im, dtype=np.float32) / 255.0) * amp
        tot += amp
        amp *= 0.52
    return acc / max(1e-5, tot)


def _panel_seams(h: int, w: int, step_x: int, step_y: int) -> tuple[np.ndarray, np.ndarray]:
    """Returns (seam_mask [0..1], rivet_mask [0..1])."""
    seam = np.zeros((h, w), dtype=np.float32)
    rivet = np.zeros((h, w), dtype=np.float32)
    for x in range(step_x // 2, w, step_x):
        seam[:, max(0, x - 1) : min(w, x + 1)] = 1.0
    for y in range(step_y // 2, h, step_y):
        seam[max(0, y - 1) : min(h, y + 1), :] = 1.0
    for x in range(step_x // 2, w, step_x):
        for y in range(12, h - 12, 24):
            for dx in (-4, 4):
                xx = min(w - 2, max(1, x + dx))
                rivet[y - 1 : y + 2, xx - 1 : xx + 2] = 1.0
    return seam, rivet


def build_atlas():
    rng = np.random.default_rng(1986)

    diff = np.zeros((SIZE, SIZE, 3), dtype=np.float32)
    height = np.zeros((SIZE, SIZE), dtype=np.float32)
    ao = np.ones((SIZE, SIZE), dtype=np.float32)
    rough = np.full((SIZE, SIZE), 0.65, dtype=np.float32)
    metal = np.zeros((SIZE, SIZE), dtype=np.float32)

    W2 = SIZE // 2  # 512

    # Helper to place tile at (col, pil_y0, pil_y1)
    def set_tile(col: int, y0: int, y1: int, d_rgb, h_map, ao_map, r_map, m_map):
        x0, x1 = col * W2, (col + 1) * W2
        diff[y0:y1, x0:x1] = d_rgb
        height[y0:y1, x0:x1] = h_map
        ao[y0:y1, x0:x1] = ao_map
        rough[y0:y1, x0:x1] = r_map
        metal[y0:y1, x0:x1] = m_map

    # 1) (col=0, y: 0..341) Dark Slate Aerospace Composite
    th, tw = 341, W2
    n0 = _fbm(th, tw, rng)
    seam0, riv0 = _panel_seams(th, tw, 96, 84)
    base0 = np.stack([36 + 14 * n0, 41 + 15 * n0, 48 + 16 * n0], axis=-1)
    base0 *= (1.0 - 0.38 * seam0[..., None])
    base0 += riv0[..., None] * 18.0
    set_tile(
        0, 0, th,
        base0,
        0.5 + 0.12 * n0 - 0.30 * seam0 + 0.18 * riv0,
        1.0 - 0.35 * seam0,
        0.52 + 0.16 * n0 + 0.12 * seam0,
        np.full((th, tw), 0.18, dtype=np.float32) + 0.25 * riv0,
    )

    # 2) (col=1, y: 0..341) Tactical Recon UAV Grey-Olive Splinter/Mottled Camo
    n1 = _fbm(th, tw, rng)
    c1 = _fbm(th, tw, rng, octaves=(4, 8, 16))
    seam1, riv1 = _panel_seams(th, tw, 88, 76)
    camo_patch = (c1 > 0.54).astype(np.float32)
    camo_dark = (c1 < 0.42).astype(np.float32)
    base1 = np.stack([88 + 18 * n1, 95 + 18 * n1, 86 + 16 * n1], axis=-1)
    base1 = base1 * (1.0 - 0.22 * camo_dark[..., None]) + np.array([22, 24, 18], dtype=np.float32) * camo_patch[..., None]
    base1 *= (1.0 - 0.32 * seam1[..., None])
    set_tile(
        1, 0, th,
        base1,
        0.5 + 0.10 * n1 - 0.28 * seam1 + 0.15 * riv1,
        1.0 - 0.32 * seam1,
        0.62 + 0.14 * n1,
        np.full((th, tw), 0.12, dtype=np.float32) + 0.2 * riv1,
    )

    # 3) (col=0, y: 341..682) Matte Carbon-Fiber & Loitering Composite
    y_a, y_b = 341, 682
    th3 = y_b - y_a
    n2 = _fbm(th3, tw, rng)
    yy, xx = np.mgrid[0:th3, 0:tw]
    weave = 0.5 * np.sin(xx * 0.9) * np.sin(yy * 0.9) + 0.5
    seam2, _ = _panel_seams(th3, tw, 112, 96)
    base2 = np.stack([26 + 10 * weave + 8 * n2, 28 + 10 * weave + 8 * n2, 31 + 11 * weave + 8 * n2], axis=-1)
    base2 *= (1.0 - 0.30 * seam2[..., None])
    set_tile(
        0, y_a, y_b,
        base2,
        0.5 + 0.10 * weave + 0.08 * n2 - 0.25 * seam2,
        1.0 - 0.25 * seam2,
        0.46 + 0.16 * n2 - 0.06 * weave,
        np.full((th3, tw), 0.14, dtype=np.float32),
    )

    # 4) (col=1, y: 341..682) Weathered 4BO Armor Olive-Drab w/ Mud & Edge Chips
    n3 = _fbm(th3, tw, rng)
    chip_n = _fbm(th3, tw, rng, octaves=(8, 16, 32, 64))
    seam3, riv3 = _panel_seams(th3, tw, 84, 72)
    chips = np.clip((chip_n - 0.72) * 8.0, 0.0, 1.0)
    mud = np.clip((0.36 - n3) * 3.0, 0.0, 1.0) * 0.65
    base3 = np.stack([52 + 22 * n3, 62 + 24 * n3, 41 + 16 * n3], axis=-1)
    base3 = base3 * (1.0 - mud[..., None]) + np.array([72, 58, 44], dtype=np.float32) * mud[..., None]
    base3 = base3 * (1.0 - 0.6 * chips[..., None]) + np.array([96, 98, 94], dtype=np.float32) * (0.6 * chips[..., None])
    base3 *= (1.0 - 0.35 * seam3[..., None])
    set_tile(
        1, y_a, y_b,
        base3,
        0.5 + 0.16 * n3 - 0.32 * seam3 + 0.22 * riv3 - 0.14 * chips,
        1.0 - 0.38 * seam3,
        np.clip(0.64 + 0.22 * n3 + 0.18 * mud - 0.26 * chips, 0.25, 0.95),
        np.clip(0.18 + 0.55 * chips + 0.2 * riv3, 0.0, 0.90),
    )

    # 5) (col=0, y: 682..1024) Naval Stealth Hull Grey w/ Salt & Welded Plating
    y_c, y_d = 682, 1024
    th5 = y_d - y_c
    n4 = _fbm(th5, tw, rng)
    streak_n = _fbm(th5, tw, rng, octaves=(4, 16, 64))
    seam4, riv4 = _panel_seams(th5, tw, 96, 84)
    salt = np.clip((streak_n - 0.62) * 3.5, 0.0, 1.0)
    base4 = np.stack([40 + 18 * n4, 48 + 20 * n4, 56 + 22 * n4], axis=-1)
    base4 = base4 * (1.0 - 0.28 * salt[..., None]) + np.array([128, 134, 136], dtype=np.float32) * (0.28 * salt[..., None])
    base4 *= (1.0 - 0.35 * seam4[..., None])
    set_tile(
        0, y_c, y_d,
        base4,
        0.5 + 0.14 * n4 - 0.28 * seam4 + 0.18 * riv4,
        1.0 - 0.32 * seam4,
        np.clip(0.45 + 0.25 * n4 + 0.22 * salt, 0.22, 0.90),
        np.full((th5, tw), 0.28, dtype=np.float32) * (1.0 - 0.6 * salt),
    )

    # 6) (col=1, y: 682..1024) Hardware 2x2 Sub-Tiles:
    #    - PIL top-left  (UV u:0.50..0.75, v:0.17..0.33): Sandbag Hessian Canvas
    #    - PIL top-right (UV u:0.75..1.00, v:0.17..0.33): Coated EO/IR Dark Optics Glass
    #    - PIL bot-left  (UV u:0.50..0.75, v:0.00..0.17): Oiled Gunmetal Steel
    #    - PIL bot-right (UV u:0.75..1.00, v:0.00..0.17): Olive Warhead / Mortar Steel
    hy_m = y_c + th5 // 2  # 853
    qx_m = W2 + tw // 2    # 768

    def set_sub(x0, x1, y0, y1, d_rgb, h_m, ao_m, r_m, m_m):
        diff[y0:y1, x0:x1] = d_rgb
        height[y0:y1, x0:x1] = h_m
        ao[y0:y1, x0:x1] = ao_m
        rough[y0:y1, x0:x1] = r_m
        metal[y0:y1, x0:x1] = m_m

    sh_t, sw_t = hy_m - y_c, qx_m - W2
    n_sb = _fbm(sh_t, sw_t, rng)
    yy_s, xx_s = np.mgrid[0:sh_t, 0:sw_t]
    burlap = 0.5 * (np.sin(xx_s * 1.6) + np.sin(yy_s * 1.6)) * 0.5 + 0.5
    d_sb = np.stack([106 + 22 * n_sb + 14 * burlap, 96 + 20 * n_sb + 12 * burlap, 74 + 16 * n_sb + 10 * burlap], axis=-1)
    set_sub(W2, qx_m, y_c, hy_m, d_sb, 0.5 + 0.25 * burlap + 0.1 * n_sb, np.full((sh_t, sw_t), 0.92), np.full((sh_t, sw_t), 0.90), np.zeros((sh_t, sw_t)))

    sw_o = SIZE - qx_m
    yy_o, xx_o = np.mgrid[0:sh_t, 0:sw_o]
    radial = np.hypot((xx_o - sw_o * 0.5) / (sw_o * 0.5), (yy_o - sh_t * 0.5) / (sh_t * 0.5))
    d_opt = np.stack([10 + 18 * np.exp(-radial * 2.5), 24 + 28 * np.exp(-radial * 2.5), 32 + 34 * np.exp(-radial * 2.5)], axis=-1)
    set_sub(qx_m, SIZE, y_c, hy_m, d_opt, np.full((sh_t, sw_o), 0.52), np.ones((sh_t, sw_o)), np.full((sh_t, sw_o), 0.10), np.full((sh_t, sw_o), 0.85))

    sh_b = y_d - hy_m
    n_gm = _fbm(sh_b, sw_t, rng)
    d_gm = np.stack([32 + 16 * n_gm, 35 + 17 * n_gm, 39 + 18 * n_gm], axis=-1)
    set_sub(W2, qx_m, hy_m, y_d, d_gm, 0.5 + 0.14 * n_gm, np.ones((sh_b, sw_t)), 0.34 + 0.14 * n_gm, np.full((sh_b, sw_t), 0.82))

    n_wh = _fbm(sh_b, sw_o, rng)
    d_wh = np.stack([61 + 18 * n_wh, 68 + 18 * n_wh, 43 + 14 * n_wh], axis=-1)
    set_sub(qx_m, SIZE, hy_m, y_d, d_wh, 0.5 + 0.14 * n_wh, np.ones((sh_b, sw_o)), 0.52 + 0.16 * n_wh, np.full((sh_b, sw_o), 0.36))

    # Convert heightfield to tangent-space normal map (DirectX / UE4 green-down Y)
    gx = np.gradient(height, axis=1) * 4.5
    gy = np.gradient(height, axis=0) * 4.5
    nz = np.ones_like(gx)
    norm_len = np.sqrt(gx * gx + gy * gy + nz * nz)
    nx = np.clip((-gx / norm_len) * 0.5 + 0.5, 0.0, 1.0)
    ny = np.clip((gy / norm_len) * 0.5 + 0.5, 0.0, 1.0)
    nz_c = np.clip((nz / norm_len) * 0.5 + 0.5, 0.0, 1.0)
    nrm_rgb = np.stack([nx * 255.0, ny * 255.0, nz_c * 255.0], axis=-1).astype(np.uint8)

    orm_rgb = np.stack([
        np.clip(ao, 0.0, 1.0) * 255.0,
        np.clip(rough, 0.05, 0.98) * 255.0,
        np.clip(metal, 0.0, 1.0) * 255.0,
    ], axis=-1).astype(np.uint8)

    diff_u8 = np.clip(diff, 0.0, 255.0).astype(np.uint8)

    p_d = os.path.join(OUT_DIR, "T_Def_MilAtlas_D.png")
    p_n = os.path.join(OUT_DIR, "T_Def_MilAtlas_N.png")
    p_o = os.path.join(OUT_DIR, "T_Def_MilAtlas_ORM.png")
    Image.fromarray(diff_u8, mode="RGB").save(p_d)
    Image.fromarray(nrm_rgb, mode="RGB").save(p_n)
    Image.fromarray(orm_rgb, mode="RGB").save(p_o)
    print(f"PBR_ATLAS_GENERATED_OK=1 D={p_d} N={p_n} ORM={p_o}", flush=True)


if __name__ == "__main__":
    build_atlas()
