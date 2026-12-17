# -*- coding: utf-8 -*-
"""
Generates dead-city Pripyat foliage, branch upgrades (1:1 UV), overgrowth atlases,
and a 100% seamless periodic cloud texture for M_Zone_SkyDome & M_Zone_CloudLightFunc:
  1. Backs up original `trees_trees_*.png` into `textures_pre2k_backup/flora_orig/`
  2. Upgrades the 12 `trees_trees_*` branch/needle textures + DirectX normals
  3. Generates 4 botanical overgrowth atlases + D/N pairs + cloud tile in `dead_city_kit/textures/`
"""
from __future__ import annotations

import math
import os
import shutil
import cv2
import numpy as np

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
TEX_DIR = os.path.join(READY_DIR, "textures")
NORM_DIR = os.path.join(READY_DIR, "normals")
BACKUP_FLORA_DIR = os.path.join(READY_DIR, "textures_pre2k_backup", "flora_orig")
KIT_TEX_DIR = os.path.join(READY_DIR, "dead_city_kit", "textures")

UPGRADE_12 = [
    "trees_trees_vetkagreen1_dead.png",
    "trees_trees_vetkagreen3_dead.png",
    "trees_trees_vetkagreen5_dead.png",
    "trees_trees_vetkabig_dead.png",
    "trees_trees_dub_dead.png",
    "trees_trees_sosna_dead.png",
    "trees_trees_sosna_low_dead.png",
    "trees_trees_elka_dead.png",
    "trees_trees_vetkasux2_dead.png",
    "trees_trees_elka_sux_dead.png",
    "trees_trees_sosna_sux_dead.png",
    "trees_trees_sosna_sux_low_dead.png",
]


def _ensure_flora_backup(fname: str) -> str:
    os.makedirs(BACKUP_FLORA_DIR, exist_ok=True)
    src = os.path.join(TEX_DIR, fname)
    bak = os.path.join(BACKUP_FLORA_DIR, fname)
    if (not os.path.exists(bak)) and os.path.exists(src):
        shutil.copy2(src, bak)
    return bak if os.path.exists(bak) else src


def _dilate_rgb_under_alpha(bgr: np.ndarray, alpha: np.ndarray, iters: int = 8) -> np.ndarray:
    """Propagates valid RGB colors outward into alpha=0 pixels to prevent black mipmap seams."""
    out = bgr.astype(np.float32).copy()
    mask = (alpha > 48).astype(np.uint8)
    kernel = np.ones((3, 3), np.uint8)
    for _ in range(iters):
        if np.all(mask > 0):
            break
        inv = (mask == 0)
        dil = cv2.dilate(out, kernel)
        # Smooth neighbors where original mask was valid
        sum_col = cv2.blur(out * mask[:, :, None], (3, 3))
        sum_cnt = np.maximum(cv2.blur(mask.astype(np.float32), (3, 3)), 1e-5)
        avg = sum_col / sum_cnt[:, :, None]
        new_m = cv2.dilate(mask, kernel)
        fill = inv & (new_m > 0)
        out[fill] = np.where(avg[fill] > 2.0, avg[fill], dil[fill])
        mask = new_m
    return np.clip(out, 0, 255).astype(np.uint8)


def _normal_from_height_and_alpha(bgr: np.ndarray, alpha: np.ndarray | None, strength: float = 1.65) -> np.ndarray:
    """Computes DirectX tangent-space normal map (+Y down) in BGR uint8 for cv2.imwrite."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    h_field = gray * 0.65
    if alpha is not None:
        a_f = alpha.astype(np.float32) / 255.0
        a_blur = cv2.GaussianBlur(a_f, (0, 0), 1.8)
        h_field = h_field + a_blur * 0.45
    dx = cv2.Sobel(h_field, cv2.CV_32F, 1, 0, ksize=3) * strength
    dy = cv2.Sobel(h_field, cv2.CV_32F, 0, 1, ksize=3) * strength
    nx = -dx
    ny = -dy
    nz = np.ones_like(h_field, dtype=np.float32)
    inv = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv
    ny *= inv
    nz *= inv
    nr = np.clip((nx * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    ng = np.clip((ny * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    nb = np.clip((nz * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    return np.stack([nb, ng, nr], axis=-1)


def _draw_leaf_polygon(bgr: np.ndarray, alpha: np.ndarray, cx: float, cy: float, ang: float,
                       length: float, width: float, col_bgr: tuple[int, int, int], shape: str = "birch"):
    ca, sa = math.cos(ang), math.sin(ang)
    px, py = -sa, ca
    if shape == "birch":
        pts = [
            (0.0, 0.0),
            (length * 0.28, width * 0.55),
            (length * 0.62, width * 0.42),
            (length, 0.0),
            (length * 0.62, -width * 0.42),
            (length * 0.28, -width * 0.55),
        ]
    elif shape == "poplar":
        pts = [
            (0.0, 0.0),
            (length * 0.24, width * 0.62),
            (length * 0.68, width * 0.55),
            (length * 0.96, 0.0),
            (length * 0.68, -width * 0.55),
            (length * 0.24, -width * 0.62),
        ]
    elif shape == "oak":
        pts = [
            (0.0, 0.0),
            (length * 0.22, width * 0.35),
            (length * 0.40, width * 0.60),
            (length * 0.62, width * 0.42),
            (length * 0.80, width * 0.52),
            (length, 0.0),
            (length * 0.80, -width * 0.52),
            (length * 0.62, -width * 0.42),
            (length * 0.40, -width * 0.60),
            (length * 0.22, -width * 0.35),
        ]
    else:  # willow / shrub
        pts = [
            (0.0, 0.0),
            (length * 0.35, width * 0.42),
            (length * 0.72, width * 0.30),
            (length, 0.0),
            (length * 0.72, -width * 0.30),
            (length * 0.35, -width * 0.42),
        ]
    arr = np.array(
        [[int(round(cx + u * ca + v * px)), int(round(cy + u * sa + v * py))] for u, v in pts],
        dtype=np.int32,
    )
    cv2.fillPoly(bgr, [arr], col_bgr)
    cv2.fillPoly(alpha, [arr], 250)
    # Subtle midrib highlight
    tip = (int(round(cx + length * 0.82 * ca)), int(round(cy + length * 0.82 * sa)))
    root = (int(round(cx)), int(round(cy)))
    rib_col = tuple(min(255, c + 16) for c in col_bgr)
    cv2.line(bgr, root, tip, rib_col, 1, lineType=cv2.LINE_AA)


def _upgrade_existing_12() -> None:
    rng = np.random.default_rng(19860426)
    os.makedirs(NORM_DIR, exist_ok=True)

    species_palettes = {
        "trees_trees_vetkagreen1_dead.png": ("leaf", "birch", [(116, 146, 60), (78, 104, 45), (146, 134, 56), (96, 128, 52)], (134, 130, 122), 3400),
        "trees_trees_vetkagreen3_dead.png": ("leaf", "poplar", [(84, 116, 50), (122, 146, 66), (70, 98, 44), (104, 132, 58)], (102, 98, 88), 3200),
        "trees_trees_vetkagreen5_dead.png": ("leaf", "willow", [(128, 138, 54), (158, 130, 50), (96, 118, 48), (142, 140, 62)], (108, 102, 90), 3000),
        "trees_trees_vetkabig_dead.png": ("leaf", "poplar", [(82, 112, 48), (126, 144, 62), (72, 98, 42), (108, 128, 54)], (98, 92, 82), 3800),
        "trees_trees_dub_dead.png": ("leaf_clean_web", "oak", [(86, 108, 46), (134, 116, 48), (74, 96, 40), (114, 122, 52)], (96, 86, 74), 3100),
        "trees_trees_sosna_dead.png": ("pine", "pine", [(58, 88, 44), (94, 120, 58), (68, 98, 48), (82, 108, 52)], (106, 82, 66), 1900),
        "trees_trees_sosna_low_dead.png": ("pine", "pine", [(60, 90, 44), (96, 122, 58), (70, 100, 48), (84, 110, 52)], (108, 84, 68), 1900),
        "trees_trees_elka_dead.png": ("pine", "spruce", [(48, 78, 42), (80, 106, 54), (58, 88, 46), (70, 96, 48)], (96, 78, 64), 2400),
        "trees_trees_vetkasux2_dead.png": ("deadwood", "none", [], (112, 104, 92), 0),
        "trees_trees_elka_sux_dead.png": ("deadwood", "none", [], (102, 92, 80), 0),
        "trees_trees_sosna_sux_dead.png": ("deadwood", "none", [], (116, 98, 80), 0),
        "trees_trees_sosna_sux_low_dead.png": ("deadwood", "none", [], (116, 98, 80), 0),
    }

    for fn in UPGRADE_12:
        src = _ensure_flora_backup(fn)
        img = cv2.imread(src, cv2.IMREAD_UNCHANGED)
        if img is None or img.ndim != 3 or img.shape[2] < 4:
            print(f"[SKIP] Missing or non-RGBA: {src}")
            continue

        h, w = img.shape[:2]
        bgr = img[:, :, :3].copy()
        alpha = img[:, :, 3].copy()

        mode, shape_kind, pal_srgb, bark_srgb, n_clusters = species_palettes[fn]

        if mode == "leaf_clean_web":
            # Strip semi-transparent web strands in trees_trees_dub_dead.png before distance transform
            web = alpha < 148
            alpha[web] = 0
            # Also keep mostly dark sturdy skeleton vs lighter web pixels
            luma = (0.114 * bgr[:, :, 0] + 0.587 * bgr[:, :, 1] + 0.299 * bgr[:, :, 2])
            thin_web = (luma > 92.0) & (alpha < 225)
            alpha[thin_web] = 0

        solid = (alpha > 72).astype(np.uint8)
        dist = cv2.distanceTransform(solid, cv2.DIST_L2, 3)

        # Lift dark bark naturally along main branches while keeping grain modulation
        bgr_f = bgr.astype(np.float32)
        gray = (0.114 * bgr_f[:, :, 0] + 0.587 * bgr_f[:, :, 1] + 0.299 * bgr_f[:, :, 2]) / np.maximum(1.0, np.mean(bgr_f[solid > 0]))
        bark_bgr = np.array([bark_srgb[2], bark_srgb[1], bark_srgb[0]], dtype=np.float32)

        # Modulate bark shading gently so trunks/branches show grain and aren't flat black
        lifted_bark = np.clip(bgr_f * 1.15 + bark_bgr[None, None, :] * 0.55 * np.clip(0.55 + 0.45 * gray[:, :, None], 0.3, 1.35), 24.0, 235.0)
        bgr = lifted_bark.astype(np.uint8)
        alpha = np.where(alpha > 64, np.maximum(alpha, 232), 0).astype(np.uint8)

        scale_f = float(w) / 1024.0
        if mode in ("leaf", "leaf_clean_web") and n_clusters > 0:
            # Sample twig pixels (0.5 <= dist <= 3.2 * scale_f)
            ys, xs = np.where((dist >= 0.45) & (dist <= max(2.6, 3.1 * scale_f)))
            if len(ys) == 0:
                ys, xs = np.where(solid > 0)
            if len(ys) > 0:
                chosen = rng.integers(0, len(ys), size=n_clusters)
                for idx in chosen:
                    cy = float(ys[idx]) + float(rng.uniform(-4.5, 4.5)) * scale_f
                    cx = float(xs[idx]) + float(rng.uniform(-4.5, 4.5)) * scale_f
                    base_ang = float(rng.uniform(0.0, 2.0 * math.pi))
                    n_per = int(rng.integers(2, 5))
                    for k in range(n_per):
                        ang = base_ang + (k - 1) * float(rng.uniform(0.55, 0.95)) + float(rng.uniform(-0.22, 0.22))
                        s_rgb = pal_srgb[int(rng.integers(0, len(pal_srgb)))]
                        jit = rng.integers(-11, 12, size=3)
                        col_bgr = (
                            int(np.clip(s_rgb[2] + jit[2], 18, 225)),
                            int(np.clip(s_rgb[1] + jit[1], 22, 230)),
                            int(np.clip(s_rgb[0] + jit[0], 18, 225)),
                        )
                        llen = float(rng.uniform(11.5, 22.0)) * scale_f
                        lwid = llen * float(rng.uniform(0.48, 0.68) if shape_kind != "willow" else rng.uniform(0.32, 0.48))
                        _draw_leaf_polygon(bgr, alpha, cx, cy, ang, llen, lwid, col_bgr, shape=shape_kind)

        elif mode == "pine" and n_clusters > 0:
            # Tint fine needles (dist <= 2.4) toward healthy pine/spruce greens and thicken twigs with needle tufts
            needle_mask = (solid > 0) & (dist <= max(2.2, 2.5 * scale_f))
            # Pick mean conifer color
            p_rgb = np.mean(np.array(pal_srgb, dtype=np.float32), axis=0)
            p_bgr = np.array([p_rgb[2], p_rgb[1], p_rgb[0]], dtype=np.float32)
            luma_n = (0.114 * bgr[:, :, 0] + 0.587 * bgr[:, :, 1] + 0.299 * bgr[:, :, 2]) / 65.0
            conifer = np.clip(p_bgr[None, None, :] * np.clip(0.65 + 0.45 * luma_n[:, :, None], 0.45, 1.35), 18.0, 210.0).astype(np.uint8)
            bgr[needle_mask] = conifer[needle_mask]

            ys, xs = np.where(needle_mask)
            if len(ys) > 0:
                chosen = rng.integers(0, len(ys), size=n_clusters)
                for idx in chosen:
                    cy = float(ys[idx])
                    cx = float(xs[idx])
                    base_ang = float(rng.uniform(0.0, 2.0 * math.pi))
                    for k in range(5):
                        ang = base_ang + (k - 2) * 0.38 + float(rng.uniform(-0.14, 0.14))
                        s_rgb = pal_srgb[int(rng.integers(0, len(pal_srgb)))]
                        col_bgr = (
                            int(np.clip(s_rgb[2] + rng.integers(-8, 9), 18, 200)),
                            int(np.clip(s_rgb[1] + rng.integers(-8, 9), 25, 210)),
                            int(np.clip(s_rgb[0] + rng.integers(-8, 9), 18, 200)),
                        )
                        nlen = float(rng.uniform(8.0, 15.0)) * scale_f
                        p2 = (int(round(cx + math.cos(ang) * nlen)), int(round(cy + math.sin(ang) * nlen)))
                        p1 = (int(round(cx)), int(round(cy)))
                        cv2.line(bgr, p1, p2, col_bgr, max(1, int(round(1.5 * scale_f))), lineType=cv2.LINE_AA)
                        cv2.line(alpha, p1, p2, 248, max(1, int(round(1.5 * scale_f))), lineType=cv2.LINE_AA)

        # Dilate RGB outward into transparent pixels & keep binary-crisp mask edges for BLEND_MASKED
        bgr_dil = _dilate_rgb_under_alpha(bgr, alpha, iters=7)
        out_bgra = np.dstack([bgr_dil, alpha])
        cv2.imwrite(os.path.join(TEX_DIR, fn), out_bgra)

        norm_bgr = _normal_from_height_and_alpha(bgr_dil, alpha, strength=1.55)
        stem = os.path.splitext(fn)[0]
        cv2.imwrite(os.path.join(NORM_DIR, f"{stem}_pbr_n.png"), norm_bgr)
        cov = float((alpha > 80).mean())
        mean_rgb = bgr_dil[alpha > 80][:, ::-1].mean(axis=0) if np.any(alpha > 80) else np.zeros(3)
        print(f"[FLORA12] {fn:36s} {w}x{h} alpha_cov={cov:.2f} meanRGB={mean_rgb.round(1)}")


def _draw_branch_stem(bgr: np.ndarray, alpha: np.ndarray, x0: float, y0: float, x1: float, y1: float,
                      thick: int, col_bgr: tuple[int, int, int], rng: np.random.Generator, steps: int = 8) -> list[tuple[float, float, float]]:
    pts = []
    px, py = x0, y0
    dx, dy = x1 - x0, y1 - y0
    ang = math.atan2(dy, dx)
    for s in range(1, steps + 1):
        t = float(s) / float(steps)
        bend = math.sin(t * math.pi) * float(rng.uniform(-14.0, 14.0))
        nx = x0 + dx * t - math.sin(ang) * bend
        ny = y0 + dy * t + math.cos(ang) * bend
        w_cur = max(1, int(round(thick * (1.0 - 0.65 * t))))
        cv2.line(bgr, (int(px), int(py)), (int(nx), int(ny)), col_bgr, w_cur, lineType=cv2.LINE_AA)
        cv2.line(alpha, (int(px), int(py)), (int(nx), int(ny)), 255, w_cur, lineType=cv2.LINE_AA)
        if t >= 0.22:
            pts.append((nx, ny, math.atan2(ny - py, nx - px)))
        px, py = nx, ny
    return pts


def _generate_atlas_birch_or_shrub(out_d: str, out_n: str, kind: str, seed: int) -> None:
    size = 1024
    rng = np.random.default_rng(seed)
    bgr = np.zeros((size, size, 3), dtype=np.uint8)
    alpha = np.zeros((size, size), dtype=np.uint8)

    if kind == "birch":
        bark_col = (128, 134, 140)
        pal_srgb = [(118, 148, 62), (82, 112, 46), (144, 134, 58), (98, 130, 54)]
        shape_kind = "birch"
        # Main vertical twig fan rooted at bottom center (512, 1005)
        stems = [
            (512, 1008, 505, 86, 12),
            (510, 820, 225, 290, 9),
            (512, 790, 795, 275, 9),
            (508, 600, 185, 175, 7),
            (514, 585, 835, 165, 7),
            (370, 560, 140, 420, 6),
            (650, 545, 885, 410, 6),
            (506, 390, 315, 115, 6),
            (510, 380, 705, 110, 6),
            (290, 360, 165, 220, 5),
            (735, 345, 865, 210, 5),
        ]
    else:  # wild shrub
        bark_col = (72, 82, 92)
        pal_srgb = [(84, 106, 48), (118, 128, 56), (72, 94, 42), (138, 118, 52)]
        shape_kind = "poplar"
        stems = [
            (512, 1008, 512, 105, 11),
            (512, 930, 210, 360, 9),
            (512, 930, 815, 355, 9),
            (512, 830, 120, 560, 7),
            (512, 830, 905, 550, 7),
            (380, 680, 185, 185, 6),
            (645, 675, 835, 180, 6),
            (512, 620, 305, 150, 6),
            (512, 620, 720, 145, 6),
            (265, 480, 130, 290, 5),
            (760, 470, 890, 285, 5),
            (512, 410, 410, 90, 5),
            (512, 410, 615, 90, 5),
        ]

    nodes = []
    for x0, y0, x1, y1, th in stems:
        nodes.extend(_draw_branch_stem(bgr, alpha, x0, y0, x1, y1, th, bark_col, rng, steps=9))

    for nx, ny, b_ang in nodes:
        n_leaves = int(rng.integers(5, 10))
        for _ in range(n_leaves):
            side = float(rng.choice([-1.0, 1.0]))
            ang = b_ang + side * float(rng.uniform(0.32, 1.35)) + float(rng.uniform(-0.2, 0.2))
            ox = nx + float(rng.uniform(-22.0, 22.0))
            oy = ny + float(rng.uniform(-22.0, 22.0))
            s_rgb = pal_srgb[int(rng.integers(0, len(pal_srgb)))]
            jit = rng.integers(-10, 11, size=3)
            col_bgr = (
                int(np.clip(s_rgb[2] + jit[2], 20, 225)),
                int(np.clip(s_rgb[1] + jit[1], 24, 230)),
                int(np.clip(s_rgb[0] + jit[0], 20, 225)),
            )
            llen = float(rng.uniform(28.0, 48.0))
            lwid = llen * float(rng.uniform(0.50, 0.72))
            _draw_leaf_polygon(bgr, alpha, ox, oy, ang, llen, lwid, col_bgr, shape=shape_kind)

    bgr_dil = _dilate_rgb_under_alpha(bgr, alpha, iters=10)
    cv2.imwrite(out_d, np.dstack([bgr_dil, alpha]))
    cv2.imwrite(out_n, _normal_from_height_and_alpha(bgr_dil, alpha, strength=1.55))


def _generate_atlas_pine(out_d: str, out_n: str, seed: int) -> None:
    size = 1024
    rng = np.random.default_rng(seed)
    bgr = np.zeros((size, size, 3), dtype=np.uint8)
    alpha = np.zeros((size, size), dtype=np.uint8)

    twig_col = (58, 76, 104)  # reddish-brown Scots pine shoot
    stems = [
        (512, 1008, 512, 120, 12),
        (512, 790, 220, 340, 8),
        (512, 780, 805, 330, 8),
        (512, 540, 195, 195, 7),
        (512, 535, 830, 190, 7),
        (512, 340, 340, 105, 6),
        (512, 335, 685, 100, 6),
    ]
    nodes = []
    for x0, y0, x1, y1, th in stems:
        nodes.extend(_draw_branch_stem(bgr, alpha, x0, y0, x1, y1, th, twig_col, rng, steps=12))

    pal_srgb = [(56, 86, 42), (82, 112, 54), (68, 98, 48), (98, 124, 60)]
    for nx, ny, b_ang in nodes:
        for _ in range(18):
            side = float(rng.choice([-1.0, 1.0]))
            ang = b_ang + side * float(rng.uniform(0.25, 1.35)) + float(rng.uniform(-0.15, 0.15))
            ox = nx + float(rng.uniform(-10.0, 10.0))
            oy = ny + float(rng.uniform(-10.0, 10.0))
            nlen = float(rng.uniform(34.0, 68.0))
            s_rgb = pal_srgb[int(rng.integers(0, len(pal_srgb)))]
            col_bgr = (
                int(np.clip(s_rgb[2] + rng.integers(-8, 9), 18, 200)),
                int(np.clip(s_rgb[1] + rng.integers(-8, 9), 26, 212)),
                int(np.clip(s_rgb[0] + rng.integers(-8, 9), 18, 200)),
            )
            p1 = (int(round(ox)), int(round(oy)))
            p2 = (int(round(ox + math.cos(ang) * nlen)), int(round(oy + math.sin(ang) * nlen)))
            cv2.line(bgr, p1, p2, col_bgr, 3, lineType=cv2.LINE_AA)
            cv2.line(alpha, p1, p2, 248, 3, lineType=cv2.LINE_AA)

    bgr_dil = _dilate_rgb_under_alpha(bgr, alpha, iters=10)
    cv2.imwrite(out_d, np.dstack([bgr_dil, alpha]))
    cv2.imwrite(out_n, _normal_from_height_and_alpha(bgr_dil, alpha, strength=1.70))


def _generate_atlas_sedge_grass(out_d: str, out_n: str, seed: int) -> None:
    size = 1024
    rng = np.random.default_rng(seed)
    bgr = np.zeros((size, size, 3), dtype=np.uint8)
    alpha = np.zeros((size, size), dtype=np.uint8)

    pal_srgb = [
        (92, 112, 48),   # olive grass
        (118, 128, 56),  # sunlit Chernobyl sedge
        (148, 126, 62),  # dry straw stalk
        (74, 94, 42),    # shaded base green
        (134, 112, 54),  # russet dry blade
    ]

    # Grow 95 arching blades rooted solidly along y = size-1 (v = 0.0)
    for i in range(95):
        x0 = float(rng.uniform(45.0, size - 45.0))
        y0 = float(size - 1)
        h_blade = float(rng.uniform(360.0, 910.0))
        lean = float(rng.uniform(-165.0, 165.0))
        w_base = float(rng.uniform(11.0, 22.0))
        s_rgb = pal_srgb[int(rng.integers(0, len(pal_srgb)))]
        col_base = (
            max(16, s_rgb[2] - 18),
            max(22, s_rgb[1] - 18),
            max(16, s_rgb[0] - 14),
        )
        col_tip = (
            min(225, s_rgb[2] + 18),
            min(230, s_rgb[1] + 22),
            min(220, s_rgb[0] + 18),
        )
        n_seg = 14
        left_pts, right_pts = [], []
        for s in range(n_seg + 1):
            t = float(s) / float(n_seg)
            cx = x0 + lean * (t * t)
            cy = y0 - h_blade * t
            hw = w_base * 0.5 * (1.0 - 0.92 * t)
            left_pts.append((int(round(cx - hw)), int(round(cy))))
            right_pts.append((int(round(cx + hw)), int(round(cy))))
        poly = np.array(left_pts + right_pts[::-1], dtype=np.int32)
        blend_col = (
            int(0.5 * col_base[0] + 0.5 * col_tip[0]),
            int(0.5 * col_base[1] + 0.5 * col_tip[1]),
            int(0.5 * col_base[2] + 0.5 * col_tip[2]),
        )
        cv2.fillPoly(bgr, [poly], blend_col)
        cv2.fillPoly(alpha, [poly], 252)

        # Crisp seed head plumes on taller dry stalks
        if i % 5 == 0 and h_blade > 620.0:
            tx = int(round(x0 + lean))
            ty = int(round(y0 - h_blade))
            for k in range(5):
                ax = tx + int(rng.integers(-18, 19))
                ay = ty + int(rng.integers(-28, 12))
                cv2.ellipse(bgr, (ax, ay), (5, 11), float(rng.uniform(-25, 25)), 0, 360, (78, 132, 162), -1)
                cv2.ellipse(alpha, (ax, ay), (5, 11), 0.0, 0, 360, 248, -1)

    bgr_dil = _dilate_rgb_under_alpha(bgr, alpha, iters=10)
    cv2.imwrite(out_d, np.dstack([bgr_dil, alpha]))
    cv2.imwrite(out_n, _normal_from_height_and_alpha(bgr_dil, alpha, strength=1.45))


def _periodic_cloud_layer(size: int, seed: int, power: float, min_k: float, contrast: float) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = rng.standard_normal((size, size)).astype(np.float32)
    f = np.fft.rfft2(base)
    ky = np.fft.fftfreq(size)[:, None] * size
    kx = np.fft.rfftfreq(size)[None, :] * size
    kr = np.sqrt(kx * kx + ky * ky)
    kr[0, 0] = 1.0
    amp = 1.0 / np.power(np.maximum(min_k, kr), power)
    amp[kr < min_k] *= 0.25
    amp[0, 0] = 0.0
    fld = np.fft.irfft2(f * amp, s=(size, size)).astype(np.float32)
    fld = (fld - fld.mean()) / (fld.std() + 1e-6)
    return np.clip(0.5 + fld * contrast, 0.0, 1.0)


def generate_cloud_tile() -> None:
    size = 1024
    # R = rolling low stratus cloud deck, G = broken high cloud puffs, B = crisp silver-lining wisps
    r_low = _periodic_cloud_layer(size, seed=701, power=1.78, min_k=2.5, contrast=0.22)
    g_mid = _periodic_cloud_layer(size, seed=702, power=1.55, min_k=5.0, contrast=0.24)
    b_wisp = _periodic_cloud_layer(size, seed=703, power=1.28, min_k=11.0, contrast=0.25)

    out_bgr = np.stack([
        np.clip(b_wisp * 255.0, 0, 255).astype(np.uint8),
        np.clip(g_mid * 255.0, 0, 255).astype(np.uint8),
        np.clip(r_low * 255.0, 0, 255).astype(np.uint8),
    ], axis=-1)
    p = os.path.join(KIT_TEX_DIR, "T_Pri_CloudShadow_Tile.png")
    cv2.imwrite(p, out_bgr)
    print(f"[CLOUD] Saved seamless 1024x1024 cloud tile: {p}")


def main() -> None:
    os.makedirs(KIT_TEX_DIR, exist_ok=True)
    _upgrade_existing_12()
    _generate_atlas_birch_or_shrub(
        os.path.join(KIT_TEX_DIR, "T_Pri_BirchBranch_Atlas_D.png"),
        os.path.join(KIT_TEX_DIR, "T_Pri_BirchBranch_Atlas_N.png"),
        "birch",
        seed=8801,
    )
    _generate_atlas_birch_or_shrub(
        os.path.join(KIT_TEX_DIR, "T_Pri_WildShrub_Atlas_D.png"),
        os.path.join(KIT_TEX_DIR, "T_Pri_WildShrub_Atlas_N.png"),
        "shrub",
        seed=8802,
    )
    _generate_atlas_pine(
        os.path.join(KIT_TEX_DIR, "T_Pri_PineBranch_Atlas_D.png"),
        os.path.join(KIT_TEX_DIR, "T_Pri_PineBranch_Atlas_N.png"),
        seed=8803,
    )
    _generate_atlas_sedge_grass(
        os.path.join(KIT_TEX_DIR, "T_Pri_WildSedgeGrass_D.png"),
        os.path.join(KIT_TEX_DIR, "T_Pri_WildSedgeGrass_N.png"),
        seed=8804,
    )
    generate_cloud_tile()
    print("DEAD_CITY_FLORA_SKY_TEX_OK=1")


if __name__ == "__main__":
    main()
