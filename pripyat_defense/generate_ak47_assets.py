# -*- coding: utf-8 -*-
"""
Generates 2048x2048 Battlefield: Bad Company 2 ("Frostbite 1.5 Russian Assault") PBR Atlas
(`T_AK47_Atlas_D/N/ORM.png`) and 44.1 kHz Stereo HDR Tape-Saturated ("War Tapes") WAV SFX
in `D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ak47_kit/`.

Normalized UV Tiles (bottom-up v=0..1):
  - TILE_WOOD_STOCK   : (0.00..0.50, 0.66..1.00) -> Laminated amber-cherry birch plywood
  - TILE_BLUED_STEEL  : (0.50..1.00, 0.66..1.00) -> Weathered parkerized steel + stamped magwell dimple, rivets, selector arc & edge wear
  - TILE_BAKELITE_MAG : (0.00..0.50, 0.33..0.66) -> Tula AG-4S swirled orange-plum bakelite w/ ribs & checkering
  - TILE_SLEEVE_GORKA : (0.50..1.00, 0.33..0.66) -> Russian Assault Gorka-3 khaki canvas + Flora woodland camo, wrinkles & seams
  - TILE_GLOVE_TACTICAL:(0.00..0.50, 0.00..0.33) -> Olive-charcoal Nomex mesh, suede palm, polymer knuckle ridges & tan seams
  - TILE_CHROME_BOLT  : (0.50..0.75, 0.00..0.33) -> Brushed steel bolt carrier + pale tritium front-sight strip (0.52..0.60, 0.24..0.31)
  - TILE_BRASS_762    : (0.75..1.00, 0.00..0.33) -> Golden brass 7.62x39 casing & crate hardware
"""

from __future__ import annotations

import os
import sys
import wave
import numpy as np
from PIL import Image

OUT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit"
SIZE = 2048
SR = 44100


def _uv_rect_to_px(u0: float, u1: float, v0: float, v1: float):
    x0 = max(0, int(round(u0 * SIZE)))
    x1 = min(SIZE, int(round(u1 * SIZE)))
    y0 = max(0, int(round((1.0 - v1) * SIZE)))
    y1 = min(SIZE, int(round((1.0 - v0) * SIZE)))
    return x0, y0, x1, y1


def _smooth_noise(noise: np.ndarray, passes: int = 3) -> np.ndarray:
    low = noise.astype(np.float32, copy=True)
    for _ in range(passes):
        low = 0.25 * (np.roll(low, 1, 0) + np.roll(low, -1, 0) + np.roll(low, 1, 1) + np.roll(low, -1, 1))
    return low


def _lowfreq_field(rng: np.random.Generator, h: int, w: int, gh: int, gw: int) -> np.ndarray:
    grid = rng.normal(0.0, 1.0, (max(2, gh), max(2, gw))).astype(np.float32)
    resample = getattr(Image, "Resampling", Image).BICUBIC
    up = Image.fromarray(grid, mode="F").resize((w, h), resample)
    return np.asarray(up, dtype=np.float32)


def _set_px_rect_norm(
    diff: np.ndarray,
    height: np.ndarray,
    orm: np.ndarray,
    u0: float,
    u1: float,
    v0: float,
    v1: float,
    mask_fn,
):
    x0, y0, x1, y1 = _uv_rect_to_px(u0, u1, v0, v1)
    h, w = y1 - y0, x1 - x0
    if h <= 0 or w <= 0:
        return
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / max(1.0, w - 1.0)
    v = 1.0 - yy / max(1.0, h - 1.0)
    mask_fn(diff[y0:y1, x0:x1], height[y0:y1, x0:x1], orm[y0:y1, x0:x1], u, v)


def _paint_wood_tile(diff, height, orm, rect, rng):
    x0, y0, x1, y1 = _uv_rect_to_px(*rect)
    h, w = y1 - y0, x1 - x0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / max(1.0, w - 1.0)
    v = 1.0 - yy / max(1.0, h - 1.0)

    n_hi = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    n_lo = _lowfreq_field(rng, h, w, 16, 20)
    n_med = _smooth_noise(n_hi, 2)

    # Authentic dark weathered Soviet oxblood/walnut laminated birch plywood
    warp = n_lo * 2.8 + np.sin(u * 8.0 + n_lo * 1.8) * 1.1
    ply = np.sin(v * 22.0 + warp)
    ring = 0.60 * ply + 0.40 * np.sin(v * 82.0 + warp * 1.6)
    pores = _smooth_noise(rng.normal(0.0, 1.0, (h, max(1, w // 4))), 1)
    pores = np.repeat(pores, 4, axis=1)[:, :w]

    base = np.array([108.0, 46.0, 20.0], dtype=np.float32)
    dark_ply = np.array([46.0, 18.0, 8.0], dtype=np.float32)
    honey = np.array([152.0, 76.0, 32.0], dtype=np.float32)

    t_dark = np.clip(-ply * 0.65 + 0.25, 0.0, 1.0)[:, :, None]
    t_light = np.clip(ring * 0.55 + 0.15, 0.0, 1.0)[:, :, None]
    col = base * (1.0 - t_dark) + dark_ply * t_dark
    col = col * (1.0 - 0.45 * t_light) + honey * (0.45 * t_light)
    col += (n_med * 6.0 + pores * 4.5)[:, :, None]

    # Grip wear scratches & vertical handguard ventilation grooves
    edge_worn = np.clip(1.0 - np.minimum(np.minimum(u, 1.0 - u), np.minimum(v, 1.0 - v)) * 18.0, 0.0, 1.0)
    col = col * (1.0 - 0.25 * edge_worn[:, :, None]) + honey * (0.25 * edge_worn[:, :, None])

    ht = ring * 0.35 + pores * 0.18 + n_med * 0.12 - edge_worn * 0.15
    rough = np.clip((0.36 + 0.10 * n_med + 0.14 * edge_worn - 0.06 * ring) * 255.0, 48.0, 220.0)
    ao = np.clip((0.94 + 0.05 * ht) * 255.0, 140.0, 255.0)

    diff[y0:y1, x0:x1] = np.clip(col, 0.0, 255.0).astype(np.uint8)
    height[y0:y1, x0:x1] = ht
    orm[y0:y1, x0:x1, 0] = ao.astype(np.uint8)
    orm[y0:y1, x0:x1, 1] = rough.astype(np.uint8)
    orm[y0:y1, x0:x1, 2] = 0


def _paint_steel_tile(diff, height, orm, rect, rng):
    x0, y0, x1, y1 = _uv_rect_to_px(*rect)
    h, w = y1 - y0, x1 - x0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / max(1.0, w - 1.0)
    v = 1.0 - yy / max(1.0, h - 1.0)

    n_hi = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    n_lo = _smooth_noise(n_hi, 5)
    micro = 0.55 * n_hi + 0.45 * np.roll(n_hi, 2, 1)

    base = np.array([92.0, 100.0, 112.0], dtype=np.float32)
    wear_col = np.array([186.0, 194.0, 204.0], dtype=np.float32)
    rivet_col = np.array([202.0, 208.0, 216.0], dtype=np.float32)

    col = base[None, None, :] + (n_lo * 12.0 + micro * 5.5)[:, :, None]
    ht = n_lo * 0.18 + micro * 0.08
    rough = np.full((h, w), 0.40, dtype=np.float32) + 0.09 * n_lo
    metal = np.full((h, w), 0.56, dtype=np.float32)
    ao = np.full((h, w), 0.92, dtype=np.float32)

    # 1. Stamped dust-cover stiffening ribs in upper third (v in 0.72..0.94)
    in_ribs = (v > 0.72) & (v < 0.94)
    rib_wave = np.sin((u - 0.12) * 34.0)
    rib_mask = np.clip((rib_wave - 0.25) * 1.8, 0.0, 1.0) * in_ribs.astype(np.float32) * (u > 0.14) * (u < 0.86)
    ht += rib_mask * 0.65
    col += rib_mask[:, :, None] * np.array([24.0, 26.0, 28.0], dtype=np.float32)
    rough -= rib_mask * 0.06
    ao -= np.clip((-rib_wave - 0.35) * 1.5, 0.0, 1.0) * in_ribs * 0.18

    # 2. Recessed oval magazine-well stamping dimple ("выштамповка") at (u=0.53, v=0.28)
    du = (u - 0.53) / 0.135
    dv = (v - 0.28) / 0.095
    rad2 = du * du + dv * dv
    dimple = np.clip(1.0 - rad2, 0.0, 1.0) ** 1.3
    rim_ring = np.exp(-((np.sqrt(rad2) - 0.96) ** 2) / 0.012)
    ht -= dimple * 1.35
    ht += rim_ring * 0.25
    ao -= dimple * 0.26
    col = col * (1.0 - 0.22 * dimple[:, :, None]) + wear_col * (0.28 * rim_ring[:, :, None])

    # 3. Raised steel AKM rivets along front trunnion, trigger housing & rear trunnion
    rivet_pts = [
        (0.09, 0.30), (0.09, 0.56), (0.16, 0.44),
        (0.41, 0.20), (0.58, 0.16),
        (0.84, 0.24), (0.84, 0.52), (0.91, 0.40),
    ]
    for ru, rv in rivet_pts:
        rr = np.sqrt(((u - ru) / 0.022) ** 2 + ((v - rv) / 0.030) ** 2)
        dome = np.clip(1.0 - rr * rr, 0.0, 1.0)
        halo = np.exp(-((rr - 1.15) ** 2) / 0.08)
        ht += dome * 1.45
        ao -= halo * 0.28
        col = col * (1.0 - dome[:, :, None]) + rivet_col * dome[:, :, None]
        rough = rough * (1.0 - dome) + 0.18 * dome
        metal = metal * (1.0 - dome) + 0.92 * dome

    # 4. Selector lever scratch arc + pale-white AB/OD notches on right-side band (u=0.22..0.42)
    arc_r = np.sqrt(((u - 0.35) / 0.19) ** 2 + ((v - 0.46) / 0.26) ** 2)
    arc = np.exp(-((arc_r - 0.85) ** 2) / 0.0022) * (u > 0.20) * (u < 0.36) * (v > 0.25) * (v < 0.64)
    col = col * (1.0 - 0.72 * arc[:, :, None]) + wear_col * (0.72 * arc[:, :, None])
    ht -= arc * 0.42
    rough = rough * (1.0 - 0.5 * arc) + 0.22 * arc
    metal = np.maximum(metal, 0.85 * arc)
    # Two crisp selector index ticks
    for nu, nv in ((0.22, 0.44), (0.25, 0.29)):
        tick = ((np.abs(u - nu) < 0.015) & (np.abs(v - nv) < 0.009)).astype(np.float32)
        col = col * (1.0 - 0.85 * tick[:, :, None]) + np.array([228.0, 232.0, 224.0]) * (0.85 * tick[:, :, None])

    # 5. Frostbite signature bright edge wear + diagonal micro-scratches
    b_dist = np.minimum(np.minimum(u, 1.0 - u), np.minimum(v, 1.0 - v))
    edge_m = np.clip(1.0 - b_dist * 26.0, 0.0, 1.0) * (0.55 + 0.45 * n_lo)
    diag = np.clip(np.sin((u * 35.0 + v * 65.0) + n_lo * 8.0) - 0.93, 0.0, 1.0) * 9.0 * (n_lo > 0.15)
    wear_tot = np.clip(edge_m * 0.75 + diag * 0.50, 0.0, 1.0)
    col = col * (1.0 - wear_tot[:, :, None]) + wear_col * wear_tot[:, :, None]
    rough = rough * (1.0 - 0.5 * wear_tot) + 0.20 * wear_tot
    metal = metal * (1.0 - wear_tot) + 0.88 * wear_tot

    diff[y0:y1, x0:x1] = np.clip(col, 0.0, 255.0).astype(np.uint8)
    height[y0:y1, x0:x1] = ht
    orm[y0:y1, x0:x1, 0] = np.clip(ao * 255.0, 30.0, 255.0).astype(np.uint8)
    orm[y0:y1, x0:x1, 1] = np.clip(rough * 255.0, 38.0, 225.0).astype(np.uint8)
    orm[y0:y1, x0:x1, 2] = np.clip(metal * 255.0, 0.0, 255.0).astype(np.uint8)


def _paint_bakelite_tile(diff, height, orm, rect, rng):
    x0, y0, x1, y1 = _uv_rect_to_px(*rect)
    h, w = y1 - y0, x1 - x0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / max(1.0, w - 1.0)
    v = 1.0 - yy / max(1.0, h - 1.0)

    n_hi = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    n_lo = _lowfreq_field(rng, h, w, 24, 24)
    swirl = np.sin(u * 12.0 + n_lo * 2.2) * 0.5 + np.cos(v * 8.0 + n_lo * 1.9) * 0.5

    c_mid = np.array([128.0, 46.0, 20.0], dtype=np.float32)
    c_plum = np.array([68.0, 22.0, 14.0], dtype=np.float32)
    c_amber = np.array([164.0, 68.0, 28.0], dtype=np.float32)

    t_p = np.clip(-swirl * 0.5 + 0.3, 0.0, 1.0)[:, :, None]
    t_a = np.clip(swirl * 0.5 + 0.2, 0.0, 1.0)[:, :, None]
    col = c_mid * (1.0 - t_p) + c_plum * t_p
    col = col * (1.0 - 0.42 * t_a) + c_amber * (0.42 * t_a)
    col += n_hi[:, :, None] * 4.0

    # Horizontal molding ribs + lower diamond pistol-grip checkering band (v < 0.42)
    ribs = np.sin(v * 52.0) * 0.5 + 0.5
    is_check = (v < 0.42).astype(np.float32)
    chk = np.sin((u + v) * 95.0) * np.sin((u - v) * 95.0)
    ht = (ribs * 0.85 * (1.0 - is_check)) + (chk * 0.72 * is_check) + swirl * 0.16
    ao = np.clip((0.92 + ht * 0.12 - is_check * 0.06) * 255.0, 70.0, 255.0)
    rough = np.clip((0.34 + is_check * 0.18 + 0.06 * n_lo) * 255.0, 50.0, 210.0)

    diff[y0:y1, x0:x1] = np.clip(col, 0.0, 255.0).astype(np.uint8)
    height[y0:y1, x0:x1] = ht
    orm[y0:y1, x0:x1, 0] = ao.astype(np.uint8)
    orm[y0:y1, x0:x1, 1] = rough.astype(np.uint8)
    orm[y0:y1, x0:x1, 2] = 18


def _paint_gorka_sleeve_tile(diff, height, orm, rect, rng):
    """BFBC2 Russian Assault Gorka-3 + macro-scale Flora woodland camo blotches, deep folds & cuff."""
    x0, y0, x1, y1 = _uv_rect_to_px(*rect)
    h, w = y1 - y0, x1 - x0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / max(1.0, w - 1.0)
    v = 1.0 - yy / max(1.0, h - 1.0)

    n_hi = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    f1 = _lowfreq_field(rng, h, w, 14, 22)
    f2 = _lowfreq_field(rng, h, w, 22, 34)
    fold_f = _lowfreq_field(rng, h, w, 10, 14)

    c_khaki = np.array([74.0, 72.0, 50.0], dtype=np.float32)
    c_green = np.array([38.0, 54.0, 32.0], dtype=np.float32)
    c_pine = np.array([24.0, 34.0, 22.0], dtype=np.float32)
    c_gorka = np.array([54.0, 44.0, 32.0], dtype=np.float32)
    c_cuff = np.array([32.0, 36.0, 30.0], dtype=np.float32)

    # Crisp macro Flora woodland camo blotches
    m_green = np.clip((f1 - 0.08) * 5.0 + 0.5, 0.0, 1.0)[:, :, None]
    m_pine = np.clip((f2 - 0.22) * 5.5 + 0.5, 0.0, 1.0)[:, :, None]
    col = c_khaki[None, None, :] * (1.0 - m_green) + c_green * m_green
    col = col * (1.0 - 0.80 * m_pine) + c_pine * (0.80 * m_pine)

    # Dark earth/Gorka forearm reinforcement panel + dark elastic cuff (v > 0.88)
    m_patch = (
        np.clip((v - 0.25) * 14.0, 0.0, 1.0)
        * np.clip((0.68 - v) * 14.0, 0.0, 1.0)
        * np.clip((u - 0.25) * 14.0, 0.0, 1.0)
        * np.clip((0.75 - u) * 14.0, 0.0, 1.0)
    )[:, :, None]
    col = col * (1.0 - 0.65 * m_patch) + c_gorka * (0.65 * m_patch)
    m_cuff = np.clip((v - 0.87) * 28.0, 0.0, 1.0)[:, :, None]
    col = col * (1.0 - m_cuff) + c_cuff * m_cuff

    # Heavy Gorka canvas weave + ripstop crosshatch
    weave = 0.5 * np.sin(xx * 1.15) + 0.5 * np.sin(yy * 1.15)
    rip = (((np.sin(xx * 0.42) > 0.85) | (np.sin(yy * 0.42) > 0.85))).astype(np.float32) * 0.5
    col += (weave * 4.5 + rip * 5.0 + n_hi * 3.5)[:, :, None]

    # Bold macro diagonal sleeve wrinkle folds + seam stitching
    folds = np.sin(u * 18.0 + v * 11.0 + fold_f * 4.0) * 0.65 + np.sin(v * 28.0 + fold_f * 2.5) * 0.35
    seam1 = np.exp(-(((u - 0.22) * 140.0) ** 2)) + np.exp(-(((u - 0.24) * 140.0) ** 2))
    seam2 = np.exp(-(((u - 0.72) * 140.0) ** 2)) + np.exp(-(((u - 0.74) * 140.0) ** 2))
    stitch = (seam1 + seam2) * (np.sin(v * 180.0) > 0.1).astype(np.float32)

    # Darken fold valleys & lighten ridges slightly for readable relief
    col += (folds * 12.0)[:, :, None]
    col = col * (1.0 - 0.25 * stitch[:, :, None]) + np.array([124.0, 114.0, 82.0]) * (0.42 * stitch[:, :, None])
    ht = folds * 1.35 + weave * 0.24 + rip * 0.20 + stitch * 0.40
    ao = np.clip((0.76 + 0.22 * folds - 0.14 * (seam1 + seam2)) * 255.0, 115.0, 252.0)
    rough = np.clip((0.78 + 0.08 * fold_f - 0.05 * folds) * 255.0, 145.0, 245.0)

    diff[y0:y1, x0:x1] = np.clip(col, 0.0, 255.0).astype(np.uint8)
    height[y0:y1, x0:x1] = ht
    orm[y0:y1, x0:x1, 0] = ao.astype(np.uint8)
    orm[y0:y1, x0:x1, 1] = rough.astype(np.uint8)
    orm[y0:y1, x0:x1, 2] = 0


def _paint_glove_tile(diff, height, orm, rect, rng):
    """Two-tone BFBC2 Russian Assault glove: olive-charcoal Nomex mesh, dark suede & molded knuckle ridges."""
    x0, y0, x1, y1 = _uv_rect_to_px(*rect)
    h, w = y1 - y0, x1 - x0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / max(1.0, w - 1.0)
    v = 1.0 - yy / max(1.0, h - 1.0)

    n_hi = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    n_lo = _smooth_noise(n_hi, 4)

    c_nomex = np.array([72.0, 76.0, 66.0], dtype=np.float32)
    c_suede = np.array([48.0, 50.0, 54.0], dtype=np.float32)
    c_armor = np.array([38.0, 40.0, 44.0], dtype=np.float32)
    c_stitch = np.array([152.0, 138.0, 96.0], dtype=np.float32)

    hex_p = np.sin(xx * 0.72) * np.sin(yy * 0.72)
    col = c_nomex[None, None, :] + (hex_p * 7.5 + n_lo * 7.0)[:, :, None]
    ht = hex_p * 0.38 + n_hi * 0.09
    rough = np.full((h, w), 0.58, dtype=np.float32) + 0.08 * n_lo

    # Suede palm/finger grip band (v < 0.42)
    suede_m = np.clip((0.44 - v) * 18.0, 0.0, 1.0)
    suede_g = _smooth_noise(n_hi, 1) * 0.5 + n_lo * 0.5
    col = col * (1.0 - suede_m[:, :, None]) + (c_suede + suede_g[:, :, None] * 6.0) * suede_m[:, :, None]
    rough = rough * (1.0 - suede_m) + 0.72 * suede_m

    # Molded polymer hard-knuckle ridge band (v in 0.56..0.76)
    kn_y = np.exp(-(((v - 0.66) / 0.085) ** 2))
    kn_lobes = 0.55 + 0.45 * np.cos((u - 0.5) * 4.0 * 2.0 * np.pi)
    armor_m = np.clip(kn_y * kn_lobes * 1.35, 0.0, 1.0)
    col = col * (1.0 - armor_m[:, :, None]) + c_armor * armor_m[:, :, None]
    ht += armor_m * 1.15
    rough = rough * (1.0 - armor_m) + 0.32 * armor_m

    # Tan tactical seam line at v=0.44
    seam = np.exp(-(((v - 0.44) * 110.0) ** 2)) * (np.sin(u * 220.0) > 0.05).astype(np.float32)
    col = col * (1.0 - 0.7 * seam[:, :, None]) + c_stitch * (0.7 * seam[:, :, None])

    ao = np.clip((0.88 + 0.10 * ht) * 255.0, 80.0, 255.0)
    diff[y0:y1, x0:x1] = np.clip(col, 0.0, 255.0).astype(np.uint8)
    height[y0:y1, x0:x1] = ht
    orm[y0:y1, x0:x1, 0] = ao.astype(np.uint8)
    orm[y0:y1, x0:x1, 1] = np.clip(rough * 255.0, 60.0, 230.0).astype(np.uint8)
    orm[y0:y1, x0:x1, 2] = np.clip(armor_m * 36.0, 0.0, 255.0).astype(np.uint8)


def _paint_metal_subtile(diff, height, orm, rect, base_rgb, rough_val, metal_val, rng, with_tritium=False):
    x0, y0, x1, y1 = _uv_rect_to_px(*rect)
    h, w = y1 - y0, x1 - x0
    n_hi = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    n_lo = _smooth_noise(n_hi, 3)
    w4 = (w // 4) * 4
    brush = np.zeros_like(n_hi)
    if w4 > 0:
        b4 = np.mean(n_hi[:, :w4].reshape(h, w4 // 4, 4), axis=2).repeat(4, axis=1)
        brush[:, :w4] = b4
    pat = 0.7 * brush + 0.3 * n_lo

    col = np.array(base_rgb, dtype=np.float32)[None, None, :] + pat[:, :, None] * np.array([15.0, 13.0, 9.0], dtype=np.float32)
    ht = pat * 0.25
    diff[y0:y1, x0:x1] = np.clip(col, 0.0, 255.0).astype(np.uint8)
    height[y0:y1, x0:x1] = ht
    orm[y0:y1, x0:x1, 0] = np.clip((0.95 + 0.04 * ht) * 255.0, 140.0, 255.0).astype(np.uint8)
    orm[y0:y1, x0:x1, 1] = np.clip((rough_val + 0.06 * n_lo) * 255.0, 25.0, 200.0).astype(np.uint8)
    orm[y0:y1, x0:x1, 2] = int(np.clip(metal_val * 255.0, 0.0, 255.0))

    if with_tritium:
        # High-visibility pale tritium-green/white front-sight post strip at (0.52..0.60, 0.24..0.31)
        def _trit(d, hh, o, uu, vv):
            dot = np.exp(-(((uu - 0.5) * 2.5) ** 2 + ((vv - 0.6) * 2.5) ** 2))
            d[:, :, 0] = np.clip(185.0 + 48.0 * dot, 0, 255).astype(np.uint8)
            d[:, :, 1] = np.clip(242.0 + 13.0 * dot, 0, 255).astype(np.uint8)
            d[:, :, 2] = np.clip(175.0 + 45.0 * dot, 0, 255).astype(np.uint8)
            o[:, :, 0] = 255
            o[:, :, 1] = 65
            o[:, :, 2] = 0
        _set_px_rect_norm(diff, height, orm, 0.515, 0.605, 0.235, 0.315, _trit)


def build_pbr_atlas():
    rng = np.random.default_rng(2047)
    diff = np.full((SIZE, SIZE, 3), 58, dtype=np.uint8)
    height = np.zeros((SIZE, SIZE), dtype=np.float32)
    orm = np.zeros((SIZE, SIZE, 3), dtype=np.uint8)
    orm[:, :, 0] = 230
    orm[:, :, 1] = 140

    _paint_wood_tile(diff, height, orm, (0.00, 0.50, 0.66, 1.00), rng)
    _paint_steel_tile(diff, height, orm, (0.50, 1.00, 0.66, 1.00), rng)
    _paint_bakelite_tile(diff, height, orm, (0.00, 0.50, 0.33, 0.66), rng)
    _paint_gorka_sleeve_tile(diff, height, orm, (0.50, 1.00, 0.33, 0.66), rng)
    _paint_glove_tile(diff, height, orm, (0.00, 0.50, 0.00, 0.33), rng)
    _paint_metal_subtile(diff, height, orm, (0.50, 0.75, 0.00, 0.33), (204, 210, 216), 0.20, 0.90, rng, with_tritium=True)
    _paint_metal_subtile(diff, height, orm, (0.75, 1.00, 0.00, 0.33), (208, 168, 70), 0.22, 0.90, rng, with_tritium=False)

    # Convert height -> UE4 tangent-space normal map
    dx = np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)
    dy = np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)
    strength = 2.8
    nx = -dx * strength
    ny = -dy * strength
    nz = np.ones_like(nx)
    inv_l = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz)
    nrm_img = np.stack(
        [
            np.clip((nx * inv_l * 0.5 + 0.5) * 255.0, 0, 255),
            np.clip((ny * inv_l * 0.5 + 0.5) * 255.0, 0, 255),
            np.clip((nz * inv_l * 0.5 + 0.5) * 255.0, 0, 255),
        ],
        axis=2,
    ).astype(np.uint8)

    Image.fromarray(diff, "RGB").save(os.path.join(OUT_DIR, "T_AK47_Atlas_D.png"))
    Image.fromarray(nrm_img, "RGB").save(os.path.join(OUT_DIR, "T_AK47_Atlas_N.png"))
    Image.fromarray(orm, "RGB").save(os.path.join(OUT_DIR, "T_AK47_Atlas_ORM.png"))
    print("AK47_TEXTURES_OK=1 size=2048", flush=True)


def _bp_noise(rng: np.random.Generator, n: int, f_lo: float, f_hi: float) -> np.ndarray:
    x = rng.normal(0.0, 1.0, n).astype(np.float32)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    spec = np.fft.rfft(x)
    mask = ((freqs >= f_lo) & (freqs <= f_hi)).astype(np.float32)
    return np.fft.irfft(spec * mask, n=n).astype(np.float32)


def _add_tap(dst: np.ndarray, src: np.ndarray, delay_s: float, gain: float):
    d = int(delay_s * SR)
    if d <= 0 or d >= len(dst):
        return
    ln = min(len(dst) - d, len(src))
    dst[d : d + ln] += src[:ln] * gain


def _save_stereo_wav(name: str, left: np.ndarray, right: np.ndarray, drive: float = 1.75, target_peak: float = 0.86):
    n = min(len(left), len(right))
    l = left[:n].astype(np.float32)
    r = right[:n].astype(np.float32)
    # Remove any DC offset
    l -= np.mean(l)
    r -= np.mean(r)
    peak = max(float(np.max(np.abs(l))), float(np.max(np.abs(r))), 1e-5)
    # Soft analog War Tapes saturation curve
    norm_d = np.tanh(drive)
    ls = np.tanh((l / peak) * drive) / norm_d
    rs = np.tanh((r / peak) * drive) / norm_d
    st = np.stack([ls, rs], axis=1)
    pcm = (np.clip(st * target_peak, -0.99, 0.99) * 32767.0).astype(np.int16)
    p = os.path.join(OUT_DIR, name)
    with wave.open(p, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    print(f"SAVED_STEREO_WAV {p} ({n/SR:.2f}s)", flush=True)


def _synth_ak_shot(rng: np.random.Generator, pitch_var: float) -> tuple[np.ndarray, np.ndarray]:
    dur = 1.30
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float32) / SR

    # 1. Heavy 7.62x39 sub-bass chest thump (168 -> 46 Hz exponential drop)
    f_sub = (168.0 * pitch_var) * np.exp(-t * 40.0) + 46.0
    thump = np.sin(2.0 * np.pi * f_sub * t) * np.exp(-t * 20.0) * 1.25

    # 2. Muzzle transient crack (550..8200 Hz) + mid chest punch (110..620 Hz)
    crack_l = _bp_noise(rng, n, 550.0, 8200.0) * np.exp(-t * 24.0) * 1.55
    crack_r = _bp_noise(rng, n, 550.0, 8200.0) * np.exp(-t * 24.0) * 1.55
    body = _bp_noise(rng, n, 110.0, 640.0) * np.exp(-t * 11.5) * 1.15

    # 3. Right-ear Kalashnikov bolt carrier clack + stamped receiver ring
    bt = np.maximum(0.0, t - 0.026)
    b_on = (t > 0.026).astype(np.float32)
    clack = b_on * (
        0.45 * np.sin(2.0 * np.pi * (1380.0 * pitch_var) * bt) * np.exp(-bt * 95.0)
        + 0.65 * np.sin(2.0 * np.pi * (2840.0 * pitch_var) * bt) * np.exp(-bt * 125.0)
        + 0.35 * np.sin(2.0 * np.pi * 4250.0 * bt) * np.exp(-bt * 165.0)
    )

    core_l = thump + body + 0.90 * crack_l + 0.10 * crack_r + 0.72 * clack
    core_r = thump + body + 0.10 * crack_l + 0.90 * crack_r + 1.05 * clack

    # 4. Decorrelated stereo Pripyat urban canyon slapback reflections
    refl_l = _bp_noise(rng, n, 170.0, 2100.0) * np.exp(-t * 4.2) * 0.42
    refl_r = _bp_noise(rng, n, 160.0, 1950.0) * np.exp(-t * 4.0) * 0.42
    l = core_l.copy()
    r = core_r.copy()
    _add_tap(l, core_l * 0.45 + refl_l, 0.076, 0.48)
    _add_tap(r, core_r * 0.45 + refl_r, 0.118, 0.44)
    _add_tap(l, refl_l, 0.195, 0.36)
    _add_tap(r, refl_r, 0.310, 0.32)

    # 5. Subtle right-channel spent brass casing tink on concrete at 0.39s and 0.47s
    st1 = np.maximum(0.0, t - 0.39)
    st2 = np.maximum(0.0, t - 0.47)
    tink = ((t > 0.39).astype(np.float32)) * np.sin(2.0 * np.pi * 6350.0 * st1) * np.exp(-st1 * 90.0) * 0.11
    tink += ((t > 0.47).astype(np.float32)) * np.sin(2.0 * np.pi * 8820.0 * st2) * np.exp(-st2 * 110.0) * 0.07
    r += tink
    l += tink * 0.25

    fade = np.clip((dur - t) / 0.14, 0.0, 1.0)
    return l * fade, r * fade


def build_audio():
    rng = np.random.default_rng(2010)

    # 1. Shot variations 1..3 + SFX_AK47_Shot.wav fallback
    for idx, pvar in enumerate((1.00, 1.035, 0.968), start=1):
        sl, sr = _synth_ak_shot(rng, pvar)
        _save_stereo_wav(f"SFX_AK47_Shot_{idx}.wav", sl, sr, drive=1.95, target_peak=0.88)
        if idx == 1:
            _save_stereo_wav("SFX_AK47_Shot.wav", sl, sr, drive=1.95, target_peak=0.88)

    # 2. SFX_AK47_Tail.wav (1.65s): Booming post-burst urban valley echo
    n_t = int(1.65 * SR)
    tt = np.arange(n_t, dtype=np.float32) / SR
    env = np.clip(tt / 0.04, 0.0, 1.0) * np.exp(-tt * 2.5) * np.clip((1.65 - tt) / 0.20, 0.0, 1.0)
    tail_l = _bp_noise(rng, n_t, 120.0, 1450.0) * env + _bp_noise(rng, n_t, 55.0, 210.0) * env * 0.75
    tail_r = _bp_noise(rng, n_t, 125.0, 1380.0) * env + _bp_noise(rng, n_t, 55.0, 210.0) * env * 0.75
    _add_tap(tail_r, tail_l, 0.062, 0.42)
    _add_tap(tail_l, tail_r, 0.145, 0.35)
    _save_stereo_wav("SFX_AK47_Tail.wav", tail_l, tail_r, drive=1.45, target_peak=0.78)

    # 3. SFX_AK47_Reload.wav (2.15s): Gorka cloth + latch + bakelite mag + charging rack
    n2 = int(2.15 * SR)
    m2_l = np.zeros(n2, dtype=np.float32)
    m2_r = np.zeros(n2, dtype=np.float32)

    def _clack_st(ts: float, f0: float, f1: float, dur: float, gain: float, pan_r: float = 0.55):
        i0 = int(ts * SR)
        k = int(dur * SR)
        if i0 + k >= n2:
            return
        tk = np.arange(k, dtype=np.float32) / SR
        tone = np.sin(2.0 * np.pi * f0 * tk) * np.exp(-tk * (4.2 / dur))
        ns = _bp_noise(rng, k, min(f0, f1), max(f0, f1) * 1.65) * np.exp(-tk * (5.0 / dur))
        sig = (0.55 * tone + 0.90 * ns) * gain
        m2_l[i0 : i0 + k] += sig * (1.0 - pan_r) * 1.35
        m2_r[i0 : i0 + k] += sig * pan_r * 1.35

    _clack_st(0.05, 380.0, 1400.0, 0.14, 0.32, 0.35)   # Gorka sleeve rustle
    _clack_st(0.14, 1880.0, 3600.0, 0.08, 0.75, 0.52)  # Mag latch release click
    _clack_st(0.26, 600.0, 1950.0, 0.17, 0.55, 0.42)   # Empty bakelite slide out
    _clack_st(0.68, 420.0, 1750.0, 0.18, 0.38, 0.32)   # Pouch pull & velcro
    _clack_st(1.06, 860.0, 2300.0, 0.12, 0.90, 0.50)   # Rock front lug into magwell
    _clack_st(1.18, 2280.0, 4100.0, 0.08, 1.00, 0.55)  # Steel rear catch lock snap
    _clack_st(1.58, 1340.0, 3100.0, 0.13, 0.80, 0.72)  # Charging handle pull (right-biased)
    _clack_st(1.78, 2150.0, 4600.0, 0.12, 1.08, 0.74)  # Bolt carrier slam forward
    _save_stereo_wav("SFX_AK47_Reload.wav", m2_l, m2_r, drive=1.55, target_peak=0.80)

    # 4. SFX_AK47_Empty.wav (0.20s): Crisp dry-fire hammer click
    n3 = int(0.20 * SR)
    t3 = np.arange(n3, dtype=np.float32) / SR
    emp = (np.sin(2.0 * np.pi * 2550.0 * t3) * 0.75 + _bp_noise(rng, n3, 1300.0, 5600.0)) * np.exp(-t3 * 72.0)
    _save_stereo_wav("SFX_AK47_Empty.wav", emp * 0.85, emp, drive=1.35, target_peak=0.72)

    # 5. SFX_GP25_Launch.wav (1.05s): 40mm underbarrel hollow metallic THUMP-POP
    ng = int(1.05 * SR)
    tg = np.arange(ng, dtype=np.float32) / SR
    gp_thump = np.sin(2.0 * np.pi * (195.0 * np.exp(-tg * 22.0) + 86.0) * tg) * np.exp(-tg * 14.0) * 1.35
    gp_ring = np.sin(2.0 * np.pi * 412.0 * tg) * np.exp(-tg * 18.0) * 0.45
    gp_hiss = _bp_noise(rng, ng, 320.0, 3600.0) * np.exp(-tg * 9.5) * 0.85
    g_l = gp_thump + gp_ring + gp_hiss
    g_r = gp_thump + gp_ring * 0.92 + _bp_noise(rng, ng, 320.0, 3600.0) * np.exp(-tg * 9.5) * 0.85
    _add_tap(g_r, g_l * 0.35, 0.085, 0.40)
    _save_stereo_wav("SFX_GP25_Launch.wav", g_l, g_r, drive=1.80, target_peak=0.86)

    # 6. SFX_GP25_Boom.wav (1.90s): Heavy BFBC2 War Tapes sub-bass explosion + gravel debris + canyon echo
    nb = int(1.90 * SR)
    tb = np.arange(nb, dtype=np.float32) / SR
    sub = np.sin(2.0 * np.pi * (92.0 * np.exp(-tb * 9.0) + 34.0) * tb) * np.exp(-tb * 4.2) * 1.45
    bl_l = _bp_noise(rng, nb, 70.0, 4800.0) * np.exp(-tb * 5.8) * 1.25
    bl_r = _bp_noise(rng, nb, 70.0, 4800.0) * np.exp(-tb * 5.8) * 1.25
    deb_env = np.clip((tb - 0.14) / 0.08, 0.0, 1.0) * np.exp(-np.maximum(0.0, tb - 0.14) * 2.8)
    deb_l = _bp_noise(rng, nb, 900.0, 6800.0) * deb_env * 0.55
    deb_r = _bp_noise(rng, nb, 900.0, 6800.0) * deb_env * 0.55
    b_l = sub + bl_l + deb_l
    b_r = sub + bl_r + deb_r
    _add_tap(b_l, bl_r * 0.5, 0.125, 0.42)
    _add_tap(b_r, bl_l * 0.5, 0.210, 0.36)
    b_fade = np.clip((1.90 - tb) / 0.25, 0.0, 1.0)
    _save_stereo_wav("SFX_GP25_Boom.wav", b_l * b_fade, b_r * b_fade, drive=2.15, target_peak=0.90)

    # 7. SFX_Footstep_1..4.wav (0.26s): Heavy boot crunch on concrete/gravel + gear rustle
    for idx in range(1, 5):
        nf = int(0.26 * SR)
        tf = np.arange(nf, dtype=np.float32) / SR
        f0 = 78.0 + idx * 7.0
        heel = np.sin(2.0 * np.pi * f0 * np.exp(-tf * 18.0) * tf) * np.exp(-tf * 24.0) * 1.15
        grit = _bp_noise(rng, nf, 480.0, 4200.0) * np.exp(-tf * 26.0) * 0.90
        gear = _bp_noise(rng, nf, 1600.0, 5200.0) * np.clip(tf / 0.04, 0.0, 1.0) * np.exp(-tf * 16.0) * 0.22
        fl = heel + grit + gear * (1.2 if idx % 2 else 0.7)
        fr = heel + _bp_noise(rng, nf, 480.0, 4200.0) * np.exp(-tf * 26.0) * 0.85 + gear * (0.7 if idx % 2 else 1.2)
        _save_stereo_wav(f"SFX_Footstep_{idx}.wav", fl, fr, drive=1.40, target_peak=0.68)

    # 8. SFX_Bullet_Hit.wav (0.15s): Tactile BFBC2 confirm thwack
    nh = int(0.15 * SR)
    th = np.arange(nh, dtype=np.float32) / SR
    hit_s = (np.sin(2.0 * np.pi * 1720.0 * th) * 0.65 + _bp_noise(rng, nh, 900.0, 5400.0)) * np.exp(-th * 58.0)
    _save_stereo_wav("SFX_Bullet_Hit.wav", hit_s, hit_s * 0.95, drive=1.35, target_peak=0.72)

    # 9. SFX_Medkit_Resupply.wav (0.55s): Pouch zip + ammo brass clink + VHF radio squelch chirp
    nm = int(0.55 * SR)
    tm = np.arange(nm, dtype=np.float32) / SR
    zip_s = _bp_noise(rng, nm, 1800.0, 6200.0) * np.exp(-tm * 10.0) * 0.55
    clink = ((tm > 0.14).astype(np.float32)) * np.sin(2.0 * np.pi * 4100.0 * np.maximum(0.0, tm - 0.14)) * np.exp(-np.maximum(0.0, tm - 0.14) * 55.0) * 0.45
    ptt = ((tm > 0.28) & (tm < 0.42)).astype(np.float32) * (
        0.38 * np.sin(2.0 * np.pi * 1950.0 * tm) + 0.32 * _bp_noise(rng, nm, 900.0, 3400.0)
    )
    ml = zip_s + clink + ptt * 0.85
    mr = zip_s * 0.85 + clink * 1.1 + ptt
    _save_stereo_wav("SFX_Medkit_Resupply.wav", ml, mr, drive=1.35, target_peak=0.76)

    # 10. SFX_Player_Hurt.wav (0.60s): Visceral chest thud + brief muffled concussive pressure
    n4 = int(0.60 * SR)
    t4 = np.arange(n4, dtype=np.float32) / SR
    hurt_thump = np.sin(2.0 * np.pi * 84.0 * np.exp(-t4 * 11.0) * t4) * np.exp(-t4 * 9.5) * 1.35
    hurt_grit = _bp_noise(rng, n4, 95.0, 1450.0) * np.exp(-t4 * 12.0) * 0.90
    ear_ring = np.sin(2.0 * np.pi * 2400.0 * t4) * np.exp(-t4 * 6.0) * 0.10
    _save_stereo_wav("SFX_Player_Hurt.wav", hurt_thump + hurt_grit + ear_ring, hurt_thump + hurt_grit * 0.95 + ear_ring * 0.8, drive=1.70, target_peak=0.82)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    build_pbr_atlas()
    if "--textures-only" not in sys.argv:
        build_audio()


if __name__ == "__main__":
    main()
