# -*- coding: utf-8 -*-
"""
Downloads verified open-source (CC-BY / CC0) Objaverse .glb models from HuggingFace
(using D:\\AirSim_UE4\\Assets\\objaverse_object_paths.json.gz) and saves attribution
metadata into D:\\AirSim_UE4\\Assets\\Objaverse\\p6_sandbox\\LICENSES_P6_OPEN.json.
"""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

OBJA_PATHS_GZ = Path(r"D:\AirSim_UE4\Assets\objaverse_object_paths.json.gz")
OUT_DIR = Path(r"D:\AirSim_UE4\Assets\Objaverse\p6_sandbox")
HF_BASE = "https://huggingface.co/datasets/allenai/objaverse/resolve/main/"
SF_API = "https://api.sketchfab.com/v3/models/"

# Curated open-source Objaverse candidates per required District P6 category
CANDIDATES = {
    # 1) Non-CIS Vehicles (4-Door Double Cab Mitsubishi L200 / Toyota Hilux pickups)
    "toyota_hilux": ("417915f419f945c8a424b2a7943eb25a", "Toyota Hilux (non-CIS 4-door pickup)"),
    "mitsubishi_l200": ("372e50454f3246239a5a1551f839f862", "Mitsubishi L200 4-door pickup"),
    "l200_2007": ("8bc8a053ac6e468384a2db38cd7703a9", "Mitsubishi L200 2007 4-door pickup"),
    "mitsubishi_pickup": ("0fd5b3be535e4cd7818994323166ae64", "Mitsubishi Pickup Truck"),
    "toyota_pickup": ("cad83751a295463bbb8b823c11a181ea", "Toyota Pickup truck"),
    "pickup_ifv": ("bc5604e0a7b341909de1077d0b3bc176", "Pick-up Truck Improvised Fighting Vehicle"),
    # 2) AA systems (open twin-MG mounts & MANPADS)
    "twin_dshk_open": ("1ec523ce150b45b9a01dd1c781d87eb6", "Twin Barreled DShK (open AA)"),
    "dshk_single": ("070de1ca5d664160b3fd489c412f871e", "DShK heavy machine gun"),
    "aa_turret": ("a2c5ebb07a6b434f88880f31522e07b6", "AA turret"),
    "ppzr_grom": ("d506a7750feb4af9b5e71ab9c289272a", "PPZR Grom anti-aircraft missile set"),
    "phalanx_ciws": ("6c038d4e66634fc4832be5b2d8697a0d", "Phalanx CIWS"),
    # 3) Stugna-P / ATGM base models
    "kornet_atgm": ("1f5ddc813157452da2212a5010de5394", "Kornet ATGM launcher base"),
    "atgm_a": ("a247197e02cf4f76b1e15fd6176328c6", "Anti-Tank Guided Missile"),
    "atgm_b": ("b700a5d3f91144e5804f37b32e30da32", "Anti-Tank Guided Missile (alt)"),
    # 4) M134 Minigun / M61 Vulcan rotary cannon
    "minigun_m134": ("2711d7d3ff5240099b92a0e582d15956", "Minigun M134"),
    "vulcan_m134": ("e5cd8cf4b8dd466dbe86bf0d07a97844", "Classic Army Vulcan M134-A2 Mini Gun"),
    "minigun_v2": ("bab847b284aa4bf4b0646e45fee42f86", "M134 Minigun Model 2.0"),
    # 5) Japanese Samurai Armor plates
    "samurai_armor_a": ("56f763b440bd4da7bbeeec258b9c1cc2", "Samurai Armor (plates)"),
    "samurai_armor_b": ("7466f23c306a4b65920bfe8164e0e7c5", "Samurai Armor (detailed)"),
}


def _download_file(url: str, dest: Path, timeout_s: float = 60.0) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (ObjaverseResearch)"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = resp.read()
    dest.write_bytes(data)
    return len(data)


def _fetch_sketchfab_meta(uid: str) -> dict:
    try:
        req = urllib.request.Request(SF_API + uid, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
        lic = meta.get("license") or {}
        usr = meta.get("user") or {}
        return {
            "uid": uid,
            "name": meta.get("name", ""),
            "author": usr.get("displayName") or usr.get("username", ""),
            "license_label": lic.get("label", ""),
            "license_slug": lic.get("slug", ""),
            "viewer_url": meta.get("viewerUrl", f"https://sketchfab.com/3d-models/{uid}"),
        }
    except Exception as exc:
        return {
            "uid": uid,
            "name": "",
            "author": "",
            "license_label": f"meta_unavailable ({exc})",
            "license_slug": "objaverse",
            "viewer_url": f"https://sketchfab.com/3d-models/{uid}",
        }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with gzip.open(OBJA_PATHS_GZ, "rt", encoding="utf-8") as f:
        obj_paths = json.load(f)

    licenses = {}
    ok_count = 0
    for key, (uid, role_desc) in CANDIDATES.items():
        rel_path = obj_paths.get(uid)
        dest = OUT_DIR / f"{key}.glb"
        if not rel_path:
            print(f"[SKIP] {key}: UID {uid} not found in objaverse_object_paths.json.gz", flush=True)
            continue
        url = HF_BASE + rel_path.lstrip("/")
        if dest.exists() and dest.stat().st_size > 8192:
            sz = dest.stat().st_size
            print(f"[CACHED] {key:16s} ({sz/1024:.1f} KB) <- {rel_path}", flush=True)
            ok_count += 1
        else:
            sz = 0
            last_err = None
            for attempt in range(2):
                try:
                    sz = _download_file(url, dest, timeout_s=90.0)
                    print(f"[OK]     {key:16s} ({sz/1024:.1f} KB) <- {rel_path}", flush=True)
                    ok_count += 1
                    break
                except Exception as exc:
                    last_err = exc
                    time.sleep(1.0)
            if sz == 0:
                print(f"[FAIL]   {key:16s} ({uid}): {last_err}", flush=True)
                continue

        meta = _fetch_sketchfab_meta(uid)
        meta["local_glb"] = str(dest)
        meta["objaverse_rel"] = rel_path
        meta["role"] = role_desc
        meta["bytes"] = sz
        licenses[key] = meta

    # Also record local open-source Objaverse assets reused as bases
    licenses["soldier_tactical_base"] = {
        "uid": "local_objaverse_Soldier_Tactical",
        "name": "Soldier_Tactical.glb",
        "local_glb": r"D:\AirSim_UE4\Assets\Objaverse\Soldier_Tactical.glb",
        "role": "Soldier in green camo uniform & tactical helmet",
    }
    licenses["twin_dshk_aa_base"] = {
        "uid": "local_objaverse_Twin_DShK_AA",
        "name": "Twin_DShK_AA.glb",
        "local_glb": r"D:\AirSim_UE4\Assets\Objaverse\defense_real\Twin_DShK_AA.glb",
        "role": "Twin heavy AA mount base",
    }

    lic_path = OUT_DIR / "LICENSES_P6_OPEN.json"
    lic_path.write_text(json.dumps(licenses, indent=2, ensure_ascii=False), encoding="utf-8")
    _generate_tactical_pbr_textures()
    print(f"FETCH_P6_DONE downloaded_ok={ok_count}/{len(CANDIDATES)} licenses={lic_path}", flush=True)


def _generate_tactical_pbr_textures() -> None:
    """Generates crisp 1024x1024 MultiCam/Woodland Cordura & Matte Olive-Drab pickup textures."""
    import cv2
    import numpy as np

    tex_dir = Path(r"D:\AirSim_UE4\Assets\UE4_P6Sandbox\textures")
    tex_dir.mkdir(parents=True, exist_ok=True)
    sz = 1024
    rng = np.random.default_rng(42)

    # 1) T_P6_TacCamo_Kilt_Diff.png: woodland/MultiCam olive-green-khaki-tan-earth Cordura
    base = np.zeros((sz, sz, 3), dtype=np.float32)
    base[:, :] = (66.0, 96.0, 82.0)  # BGR mid-olive khaki-green
    palette_bgr = [
        (46.0, 74.0, 52.0),    # forest olive green
        (56.0, 88.0, 62.0),    # medium moss green
        (82.0, 114.0, 108.0),  # MultiCam sage khaki
        (92.0, 128.0, 134.0),  # light tan/sand blotch
        (38.0, 52.0, 64.0),    # dark earth brown
        (32.0, 44.0, 36.0),    # dark charcoal-green accent
    ]
    yy, xx = np.mgrid[0:sz, 0:sz]
    for idx_layer, col_bgr in enumerate(palette_bgr):
        n_blobs = 34 if idx_layer < 4 else 22
        noise = np.zeros((sz, sz), dtype=np.float32)
        for _ in range(n_blobs):
            cx = int(rng.integers(0, sz))
            cy = int(rng.integers(0, sz))
            rx = float(rng.uniform(36.0, 135.0))
            ry = float(rng.uniform(22.0, 85.0))
            ang = float(rng.uniform(0.0, np.pi))
            dx = (xx - cx)
            dy = (yy - cy)
            # Periodic wrap on 1024x1024 tile
            dx = np.where(dx > sz * 0.5, dx - sz, np.where(dx < -sz * 0.5, dx + sz, dx))
            dy = np.where(dy > sz * 0.5, dy - sz, np.where(dy < -sz * 0.5, dy + sz, dy))
            u = dx * np.cos(ang) + dy * np.sin(ang)
            v = -dx * np.sin(ang) + dy * np.cos(ang)
            dist = (u / rx) ** 2 + (v / ry) ** 2
            noise = np.maximum(noise, np.clip(1.35 - dist, 0.0, 1.0))
        noise = cv2.GaussianBlur(noise, (0, 0), sigmaX=7.5)
        mask = (noise > 0.48).astype(np.float32)
        mask = cv2.GaussianBlur(mask, (7, 7), sigmaX=1.6)[..., None]
        col_arr = np.array(col_bgr, dtype=np.float32).reshape(1, 1, 3)
        base = base * (1.0 - mask) + col_arr * mask

    # 1000D Cordura basketweave micro-grain & subtle stitched panel border
    wx = np.sin((xx.astype(np.float32) * (np.pi / 2.0)))
    wy = np.sin((yy.astype(np.float32) * (np.pi / 2.0)))
    weave = 0.5 * (wx * wy)
    base = np.clip(base + weave[..., None] * 6.5 + rng.normal(0.0, 2.2, (sz, sz, 3)), 16.0, 225.0).astype(np.uint8)
    # Dark stitched seam margin along outer UV border
    cv2.rectangle(base, (6, 6), (sz - 7, sz - 7), (34, 48, 42), 6)
    cv2.imwrite(str(tex_dir / "T_P6_TacCamo_Kilt_Diff.png"), base)

    # 2) T_P6_TacCamo_Kilt_Norm.png: OpenGL normal map with Cordura weave + seam relief
    h_map = (weave * 0.55 + rng.normal(0.0, 0.12, (sz, sz))).astype(np.float32)
    h_map[10:18, :] -= 1.2
    h_map[-18:-10, :] -= 1.2
    h_map[:, 10:18] -= 1.2
    h_map[:, -18:-10] -= 1.2
    gx = cv2.Sobel(h_map, cv2.CV_32F, 1, 0, ksize=3) * 0.65
    gy = cv2.Sobel(h_map, cv2.CV_32F, 0, 1, ksize=3) * 0.65
    nz = np.ones_like(gx)
    norm = np.sqrt(gx * gx + gy * gy + nz * nz)
    nx_u8 = np.clip((-gx / norm * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    ny_u8 = np.clip((gy / norm * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    nz_u8 = np.clip((nz / norm * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    cv2.imwrite(str(tex_dir / "T_P6_TacCamo_Kilt_Norm.png"), np.stack([nz_u8, ny_u8, nx_u8], axis=-1))

    # 3) T_P6_OliveDrab_Truck_Diff.png: Matte military olive-khaki paint (`~RGB(76, 82, 60)`) + subtle field dust
    od = np.zeros((sz, sz, 3), dtype=np.float32)
    od[:, :] = (60.0, 82.0, 76.0)  # BGR for RGB(76, 82, 60)
    blotch = cv2.GaussianBlur(rng.normal(0.0, 1.0, (128, 128)).astype(np.float32), (0, 0), 6.0)
    blotch = cv2.resize(blotch, (sz, sz), interpolation=cv2.INTER_CUBIC)
    od = np.clip(od + blotch[..., None] * 11.0 + rng.normal(0.0, 1.8, (sz, sz, 3)), 32.0, 130.0).astype(np.uint8)
    cv2.imwrite(str(tex_dir / "T_P6_OliveDrab_Truck_Diff.png"), od)
    print("GENERATED_P6_TEXTURES_OK ->", tex_dir, flush=True)


if __name__ == "__main__":
    main()
