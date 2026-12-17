# -*- coding: utf-8 -*-
"""
Generates 1024x1024 RGBA fallen-leaves cluster texture + DirectX normal map:
  - D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/dead_city_kit/textures/T_Pri_FallenLeaves_D.png
  - D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/dead_city_kit/textures/T_Pri_FallenLeaves_N.png
5 scattered serrated Chernobyl birch/poplar/oak leaves in muted olive, ochre-gold & sage.
"""
from __future__ import annotations

import math
from pathlib import Path
import numpy as np
from PIL import Image

OUT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\dead_city_kit\textures")
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _dilate_rgb_under_alpha(rgba: np.ndarray, iters: int = 8) -> np.ndarray:
    rgb = rgba[..., :3].astype(np.float32)
    mask = rgba[..., 3] > 20
    for _ in range(iters):
        if mask.all():
            break
        acc = np.zeros_like(rgb)
        cnt = np.zeros(mask.shape, dtype=np.float32)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            sr = np.roll(rgb, shift=(dy, dx), axis=(0, 1))
            sm = np.roll(mask, shift=(dy, dx), axis=(0, 1)).astype(np.float32)
            acc += sr * sm[..., None]
            cnt += sm
        fill = (~mask) & (cnt > 0)
        rgb[fill] = acc[fill] / cnt[fill, None]
        mask = mask | fill
    out = rgba.copy()
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return out


def _draw_leaf(
    diff: np.ndarray,
    height: np.ndarray,
    alpha: np.ndarray,
    cx: float,
    cy: float,
    length: float,
    width: float,
    angle_deg: float,
    col_base: np.ndarray,
    col_tip: np.ndarray,
    rng: np.random.Generator,
):
    H, W = alpha.shape
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)

    y0 = max(0, int(cy - length - width))
    y1 = min(H, int(cy + length + width))
    x0 = max(0, int(cx - length - width))
    x1 = min(W, int(cx + length + width))

    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx = xx - cx
    dy = yy - cy
    # Local coordinates: u along length [-0.5..0.5], v across width [-0.5..0.5]
    lx = (dx * ca + dy * sa) / length
    ly = (-dx * sa + dy * ca) / width

    # Organic slight curve along leaf spine
    ly_c = ly - 0.06 * np.sin(lx * math.pi * 1.4)

    # Birch/poplar ovate shape (t in 0..1 from petiole to tip)
    t = lx + 0.5
    in_len = (t >= -0.08) & (t <= 1.0)
    t_c = np.clip(t, 0.0, 1.0)
    # Width profile: widest at t ~ 0.35, tapering sharply to tip
    w_prof = np.sin(np.power(t_c, 0.72) * math.pi) * (1.0 - 0.25 * t_c)
    # Fine serrated margin
    serr = 1.0 + 0.055 * np.sin(t_c * 38.0)
    half_w = 0.5 * w_prof * serr

    # Stem/petiole near t in [-0.08..0.04]
    in_stem = (t >= -0.08) & (t <= 0.05) & (np.abs(ly_c) <= 0.032)
    in_blade = (t >= 0.0) & (t <= 1.0) & (np.abs(ly_c) <= np.maximum(0.0, half_w))
    lmask = in_stem | in_blade
    if not np.any(lmask):
        return

    # Midrib + diagonal lateral veins + curl cup height
    midrib = np.exp(-np.square(ly_c / 0.035))
    vein_phase = np.sin((t_c * 10.5 - np.abs(ly_c) * 4.2) * math.pi)
    veins = np.clip(vein_phase, 0.0, 1.0) * np.exp(-np.square(np.abs(ly_c) - 0.18) * 18.0) * 0.45
    curl_h = 0.55 + 0.28 * np.abs(ly_c) + 0.15 * midrib - 0.09 * veins

    noise = rng.normal(0.0, 0.05, size=t.shape).astype(np.float32)
    spot = np.clip(rng.uniform(-0.08, 0.12) + noise, -0.15, 0.22)
    col = col_base[None, None, :] * (1.0 - t_c[..., None]) + col_tip[None, None, :] * t_c[..., None]
    col = col * (1.0 - 0.18 * midrib[..., None] + spot[..., None])
    col[in_stem & (~in_blade)] = np.array([78.0, 62.0, 42.0], dtype=np.float32)

    sub_diff = diff[y0:y1, x0:x1]
    sub_h = height[y0:y1, x0:x1]
    sub_a = alpha[y0:y1, x0:x1]

    # Soft anti-aliased edge inside mask
    edge_d = np.where(in_blade, half_w - np.abs(ly_c), 0.025)
    soft_a = np.where(lmask, np.clip(edge_d * 28.0, 0.35, 1.0), 0.0)
    a_u8 = np.clip(soft_a * 255.0, 0, 255).astype(np.uint8)

    write = lmask & (a_u8 >= sub_a)
    sub_diff[write] = np.clip(col[write], 0, 255).astype(np.uint8)
    sub_h[write] = curl_h[write]
    sub_a[write] = np.maximum(sub_a[write], a_u8[write])


def main():
    SIZE = 1024
    rng = np.random.default_rng(198604)
    diff = np.zeros((SIZE, SIZE, 3), dtype=np.uint8)
    height = np.full((SIZE, SIZE), 0.5, dtype=np.float32)
    alpha = np.zeros((SIZE, SIZE), dtype=np.uint8)

    # 5 varied fallen leaves spread across [0..1] UV with clean gaps
    specs = [
        # (cx, cy, length, width, angle_deg, base_rgb, tip_rgb) - muted Chernobyl olive / autumn ochre / dusty sage
        (260, 270, 310, 210, -28, [88, 96, 44], [122, 108, 48]),
        (730, 250, 290, 200, 145, [118, 94, 42], [92, 68, 34]),
        (510, 520, 320, 225, 38, [74, 88, 42], [102, 104, 50]),
        (275, 760, 285, 195, -112, [104, 86, 44], [84, 72, 38]),
        (745, 745, 305, 210, 62, [82, 92, 48], [116, 98, 46]),
    ]
    for cx, cy, l, w, ang, bcol, tcol in specs:
        _draw_leaf(
            diff,
            height,
            alpha,
            float(cx),
            float(cy),
            float(l),
            float(w),
            float(ang),
            np.array(bcol, dtype=np.float32),
            np.array(tcol, dtype=np.float32),
            rng,
        )

    rgba = np.dstack([diff, alpha])
    rgba = _dilate_rgb_under_alpha(rgba, iters=10)
    Image.fromarray(rgba, mode="RGBA").save(OUT_DIR / "T_Pri_FallenLeaves_D.png")

    # DirectX tangent normal map from curl heightfield
    gy, gx = np.gradient(height)
    strength = 2.4
    nx = -gx * strength
    ny = gy * strength
    nz = np.ones_like(nx)
    nlen = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    nmap = np.dstack([
        ((nx / nlen) * 0.5 + 0.5) * 255.0,
        ((ny / nlen) * 0.5 + 0.5) * 255.0,
        ((nz / nlen) * 0.5 + 0.5) * 255.0,
    ]).clip(0, 255).astype(np.uint8)
    Image.fromarray(nmap, mode="RGB").save(OUT_DIR / "T_Pri_FallenLeaves_N.png")
    print(f"FALLEN_LEAVES_TEX_OK=1 nonzero_alpha={(alpha > 80).mean():.3f}")


if __name__ == "__main__":
    main()
