# -*- coding: utf-8 -*-
"""
Generates physical normal maps, physical surface-class PBR parameters, and a 4-channel
Eastern Pripyat Terrain Splat + Puddle + Hemi-AO map (`terrain_pripyat_splat.png`)
for all 290 S.T.A.L.K.E.R.: Call of Pripyat (2009) materials.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

READY_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready")
TEX_DIR = READY_DIR / "textures"
NORM_DIR = READY_DIR / "normals"
MANIFEST_IN = READY_DIR / "pripyat2009_manifest.json"
DESTR_MANIFEST = READY_DIR / "destructibles" / "destructibles_manifest.json"
PBR_MANIFEST_OUT = READY_DIR / "pripyat2009_pbr_manifest.json"


def classify_surface(mat_name: str, kind: str, tex_path: str | None) -> dict:
    """Assign physically accurate UE4 PBR parameters & StarterContent 2K detail category."""
    low = (mat_name + " " + (os.path.basename(tex_path) if tex_path else "")).lower()

    if kind == "terrain" or "terrain" in low:
        return {
            "surface": "terrain",
            "detail_cat": "asphalt",
            "norm_strength": 0.0,
            "rough_min": 0.62,
            "rough_max": 0.88,
            "metallic": 0.0,
            "specular": 0.35,
            "detail_scale": 230.0,
            "detail_norm_str": 0.85,
        }
    if kind == "water" or "water" in low:
        return {
            "surface": "water",
            "detail_cat": "none",
            "norm_strength": 0.0,
            "rough_min": 0.05,
            "rough_max": 0.08,
            "metallic": 0.0,
            "specular": 0.78,
            "detail_scale": 1.0,
            "detail_norm_str": 0.0,
        }
    if "wind_" in low or "glass_blocks" in low:
        # Opaque apartment windows: reflective glass panes + weathered dusty muntins!
        return {
            "surface": "window_opaque",
            "detail_cat": "concrete",
            "norm_strength": 2.4,
            "rough_min": 0.06,
            "rough_max": 0.56,
            "metallic": 0.05,
            "specular": 0.82,
            "detail_scale": 8.0,
            "detail_norm_str": 0.22,
        }
    if kind == "glass" or "glas_" in low:
        return {
            "surface": "glass",
            "detail_cat": "none",
            "norm_strength": 1.6,
            "rough_min": 0.06,
            "rough_max": 0.25,
            "metallic": 0.0,
            "specular": 0.85,
            "detail_scale": 1.0,
            "detail_norm_str": 0.0,
        }
    if any(k in low for k in ("mtl_", "veh_", "bochka", "truba", "angar", "rja", "rust", "radiator", "vent", "arm_", "fence", "grate", "girder", "luk_")):
        return {
            "surface": "metal_rust",
            "detail_cat": "metal",
            "norm_strength": 3.1,
            "rough_min": 0.30,
            "rough_max": 0.78,
            "metallic": 0.58,
            "specular": 0.58,
            "detail_scale": 14.0,
            "detail_norm_str": 0.52,
        }
    if any(k in low for k in ("briks", "brick")):
        return {
            "surface": "brick",
            "detail_cat": "brick",
            "norm_strength": 3.6,
            "rough_min": 0.68,
            "rough_max": 0.94,
            "metallic": 0.0,
            "specular": 0.25,
            "detail_scale": 14.0,
            "detail_norm_str": 0.62,
        }
    if "tile_" in low:
        return {
            "surface": "tile",
            "detail_cat": "concrete",
            "norm_strength": 3.0,
            "rough_min": 0.20,
            "rough_max": 0.68,
            "metallic": 0.0,
            "specular": 0.58,
            "detail_scale": 16.0,
            "detail_norm_str": 0.35,
        }
    if any(k in low for k in ("wood_", "door_", "carp", "bed", "parquet", "bark")):
        return {
            "surface": "wood_bark",
            "detail_cat": "wood",
            "norm_strength": 3.4,
            "rough_min": 0.58,
            "rough_max": 0.90,
            "metallic": 0.0,
            "specular": 0.22,
            "detail_scale": 12.0,
            "detail_norm_str": 0.50,
        }
    if any(k in low for k in ("grnd_", "dirt", "garbage", "earth")):
        return {
            "surface": "ground_debris",
            "detail_cat": "rock",
            "norm_strength": 3.5,
            "rough_min": 0.66,
            "rough_max": 0.95,
            "metallic": 0.0,
            "specular": 0.20,
            "detail_scale": 16.0,
            "detail_norm_str": 0.65,
        }
    if kind == "foliage_wind" or "trees_" in low or "grass" in low:
        return {
            "surface": "foliage",
            "detail_cat": "none",
            "norm_strength": 2.2,
            "rough_min": 0.58,
            "rough_max": 0.84,
            "metallic": 0.0,
            "specular": 0.18,
            "detail_scale": 1.0,
            "detail_norm_str": 0.0,
        }
    # Default: Soviet precast concrete panels, plaster walls, roofs, curbs, architectural props
    return {
        "surface": "concrete",
        "detail_cat": "concrete",
        "norm_strength": 3.3,
        "rough_min": 0.64,
        "rough_max": 0.92,
        "metallic": 0.0,
        "specular": 0.28,
        "detail_scale": 20.0,
        "detail_norm_str": 0.58,
    }


def _scharr_xy(h: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Tile-seamless circular-wrap Scharr gradient for crisp mortar/panel/rivet normal maps."""
    hp = np.pad(h, 1, mode="wrap")
    gx = (
        3.0 * (hp[:-2, 2:] - hp[:-2, :-2])
        + 10.0 * (hp[1:-1, 2:] - hp[1:-1, :-2])
        + 3.0 * (hp[2:, 2:] - hp[2:, :-2])
    ) / 32.0
    gy = (
        3.0 * (hp[2:, :-2] - hp[:-2, :-2])
        + 10.0 * (hp[2:, 1:-1] - hp[:-2, 1:-1])
        + 3.0 * (hp[2:, 2:] - hp[:-2, 2:])
    ) / 32.0
    return gx, gy


def _make_normal_one(task: tuple[str, str, float]) -> tuple[str, str]:
    src_path, dst_path, strength = task
    if os.path.exists(dst_path):
        return src_path, dst_path
    im = Image.open(src_path).convert("RGB")
    w, h = im.size
    max_dim = max(w, h)
    if max_dim > 1024:
        scale = 1024.0 / max_dim
        im = im.resize((max(16, int(w * scale)), max(16, int(h * scale))), Image.Resampling.LANCZOS)

    # Multi-scale heightfield: fine micro-grain + medium structural bevels (mortar/seams/ribs)
    im_med = im.filter(ImageFilter.GaussianBlur(radius=1.6))
    a_fine = np.asarray(im, dtype=np.float32) / 255.0
    a_med = np.asarray(im_med, dtype=np.float32) / 255.0

    h_fine = 0.299 * a_fine[..., 0] + 0.587 * a_fine[..., 1] + 0.114 * a_fine[..., 2]
    h_med = 0.299 * a_med[..., 0] + 0.587 * a_med[..., 1] + 0.114 * a_med[..., 2]

    gx1, gy1 = _scharr_xy(h_fine)
    gx2, gy2 = _scharr_xy(h_med)

    # DirectX / UE4 convention (or OpenGL with flip_green=False; we output standard UE4 tangent normal directly!)
    nx = -(0.62 * gx1 + 0.85 * gx2) * strength * 4.5
    ny = (0.62 * gy1 + 0.85 * gy2) * strength * 4.5
    nz = np.ones_like(nx)
    inv_len = 1.0 / np.maximum(1e-6, np.sqrt(nx * nx + ny * ny + nz * nz))
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len

    out = np.empty((nx.shape[0], nx.shape[1], 3), dtype=np.uint8)
    out[..., 0] = np.clip((nx * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    out[..., 1] = np.clip((ny * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    out[..., 2] = np.clip((nz * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(out, mode="RGB").save(dst_path, optimize=False, compress_level=3)
    return src_path, dst_path


def _tileable_noise(size: int, freq: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    grid = rng.random((freq, freq), dtype=np.float32)
    pil_g = Image.fromarray((grid * 255.0).astype(np.uint8), mode="L")
    up = pil_g.resize((size, size), Image.Resampling.BICUBIC)
    return np.asarray(up, dtype=np.float32) / 255.0


def build_terrain_splat_and_rgb() -> tuple[str, str]:
    """
    Separates `terrain_terrain_pripyat.png` into:
      1) `terrain_pripyat_rgb.png` (clean 24-bit macro albedo without alpha transparency bug)
      2) `terrain_pripyat_splat.png` (2048x2048 RGBA linear splatmap):
         - R: Courtyard Grass / Moss blend weight
         - G: Earth / Cracked Gravel shoulder weight
         - B: Post-Rain Street Puddle mask (smooth reflective wet patches ONLY on open asphalt!)
         - A: Baked X-Ray Hemi Ambient Occlusion (0.48..1.0 under buildings & trees)
    """
    src_ter = TEX_DIR / "terrain_terrain_pripyat.png"
    rgb_out = TEX_DIR / "terrain_pripyat_rgb.png"
    splat_out = TEX_DIR / "terrain_pripyat_splat.png"

    im = Image.open(src_ter).convert("RGBA")
    arr = np.asarray(im, dtype=np.float32) / 255.0
    rgb = arr[..., :3]
    alpha_ao = arr[..., 3]  # X-Ray baked hemi light/AO: 0 under buildings, ~0.9 on open streets!

    # Boost contrast & natural tones of macro RGB slightly so macro color guides asphalt vs courtyard nicely
    rgb_u8 = np.clip(rgb * 255.0 * 1.18, 0, 255).astype(np.uint8)
    Image.fromarray(rgb_u8, mode="RGB").save(rgb_out, compress_level=3)

    # Detect smooth grey asphalt streets vs. organic grassy/earthy courtyards & fields!
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    lum_blur = np.asarray(
        Image.fromarray((lum * 255.0).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius=4.0)),
        dtype=np.float32,
    ) / 255.0
    local_dev = np.abs(lum - lum_blur)
    local_std = np.asarray(
        Image.fromarray(np.clip(local_dev * 255.0 * 6.0, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius=6.0)),
        dtype=np.float32,
    ) / 255.0

    # Warmth/greenness index: courtyards/fields in CoP ortho have warmer olive/brown tint vs neutral cool-grey roads
    warm_olive = np.clip((rgb[..., 1] - rgb[..., 2]) * 14.0 + (rgb[..., 0] - rgb[..., 2]) * 8.0, 0.0, 1.0)
    n_org = 0.55 * _tileable_noise(im.size[0], 28, 101) + 0.45 * _tileable_noise(im.size[0], 72, 202)

    # Grass weight (R): strictly in courtyard/park zones (0.0 on smooth neutral grey asphalt streets!)
    is_road_like = np.clip(1.0 - local_std * 2.8, 0.0, 1.0)
    grass_w = np.clip((1.0 - is_road_like) * warm_olive * (0.35 + 0.55 * n_org), 0.0, 0.42)

    # Earth/gravel weight (G): transitions & dirt shoulders
    earth_w = np.clip(local_std * 0.9 * (1.0 - grass_w), 0.0, 0.55)

    # Rain Puddle mask (B): vivid post-rain street puddles along open asphalt roads (`alpha_ao > 0.68`)!
    p_noise = (
        0.52 * _tileable_noise(im.size[0], 38, 777)
        + 0.30 * _tileable_noise(im.size[0], 96, 888)
        + 0.18 * _tileable_noise(im.size[0], 210, 999)
    )
    open_asphalt = np.clip((is_road_like - 0.30) * 2.5, 0.0, 1.0) * np.clip((alpha_ao - 0.66) * 4.5, 0.0, 1.0)
    puddle_raw = np.clip((p_noise - 0.48) * 3.8, 0.0, 1.0) * open_asphalt
    puddles = np.power(puddle_raw, 0.68) * 0.96

    # Remap Hemi AO (A) cleanly to [0.46 .. 1.0] so building bases have rich contact shadow without black blotches
    ao_clean = np.clip(0.46 + 0.54 * np.clip(alpha_ao / 0.88, 0.0, 1.0), 0.46, 1.0)

    splat = np.empty((im.size[1], im.size[0], 4), dtype=np.uint8)
    splat[..., 0] = np.clip(grass_w * 255.0, 0, 255).astype(np.uint8)
    splat[..., 1] = np.clip(earth_w * 255.0, 0, 255).astype(np.uint8)
    splat[..., 2] = np.clip(puddles * 255.0, 0, 255).astype(np.uint8)
    splat[..., 3] = np.clip(ao_clean * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(splat, mode="RGBA").save(splat_out, compress_level=3)
    return str(rgb_out), str(splat_out)


def main():
    NORM_DIR.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST_IN, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    with open(DESTR_MANIFEST, "r", encoding="utf-8") as f:
        destr_manifest = json.load(f)

    ter_rgb_path, ter_splat_path = build_terrain_splat_and_rgb()
    print(f"Built terrain RGB & 4-channel PBR splatmap: {ter_splat_path}")

    # Collect normal generation tasks & enrich all 290 + 3 destructible materials
    norm_tasks = {}
    enriched_mats = {}

    all_mat_entries = dict(manifest["materials"])
    dtex = destr_manifest["textures"]
    all_mat_entries["M_Destr_Concrete_Outer"] = {"kind": "opaque", "tex": dtex["outer_concrete"]}
    all_mat_entries["M_Destr_Concrete_Fracture"] = {"kind": "opaque", "tex": dtex["inner_fracture"]}
    all_mat_entries["M_Destr_Room_Interior"] = {"kind": "opaque", "tex": dtex["room_interior"]}

    for mname, minfo in all_mat_entries.items():
        kind = minfo.get("kind", "opaque")
        tpath = minfo.get("tex")
        if kind == "terrain":
            tpath = ter_rgb_path
        pbr = classify_surface(mname, kind, tpath)
        norm_path = None
        if tpath and os.path.exists(tpath) and pbr["norm_strength"] > 0.0:
            base_stem = os.path.splitext(os.path.basename(tpath))[0]
            norm_path = str(NORM_DIR / f"{base_stem}_pbr_n.png")
            norm_tasks[tpath] = (tpath, norm_path, pbr["norm_strength"])
        enriched_mats[mname] = {
            **minfo,
            "tex": tpath,
            "norm_tex": norm_path,
            "pbr": pbr,
        }

    print(f"Generating {len(norm_tasks)} multi-scale tangent-space PBR normal maps...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(_make_normal_one, norm_tasks.values()))

    total_norm_mb = sum(f.stat().st_size for f in NORM_DIR.glob("*.png")) / (1024 * 1024)
    print(f"Done! Generated {len(list(NORM_DIR.glob('*.png')))} normal maps ({total_norm_mb:.1f} MB total).")

    out_data = {
        **manifest,
        "terrain_rgb": ter_rgb_path,
        "terrain_splat": ter_splat_path,
        "pbr_materials": enriched_mats,
    }
    with open(PBR_MANIFEST_OUT, "w", encoding="utf-8") as f:
        json.dump(out_data, f, indent=2)
    print(f"Saved enriched PBR manifest -> {PBR_MANIFEST_OUT}")


if __name__ == "__main__":
    main()
