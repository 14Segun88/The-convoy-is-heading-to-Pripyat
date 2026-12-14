# -*- coding: utf-8 -*-
"""
Converts S.T.A.L.K.E.R.: Call of Pripyat + Complete HD .dds textures into
UE 4.27-ready RGBA .png textures, and unswizzles X-Ray (A=Nx, B=Ny, G=Nz)
bump maps into standard RGB tangent-space normal maps!
"""

from __future__ import annotations

import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009")
GD = ROOT / "gamedata"
OUT_TEX = ROOT / "ue4_ready/textures"


def clean_key(rel_no_ext: str) -> str:
    s = rel_no_ext.lower().replace("\\", "/").strip("/")
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out[:60]


def get_level_tex_keys() -> set[str]:
    data = (GD / "levels/pripyat/level").read_bytes()
    pos = 0
    out: set[str] = set()
    while pos + 8 <= len(data):
        cid_raw, csize = struct.unpack_from("<II", data, pos)
        if (cid_raw & 0x7FFFFFFF) == 2:
            strs = [s.decode("cp1251", "ignore") for s in data[pos + 12 : pos + 8 + csize].split(b"\x00") if s]
            for st in strs:
                if "/" in st:
                    _, tx = st.split("/", 1)
                    for part in tx.split(","):
                        p = part.strip().replace("\\", "/").lower()
                        if p and not p.startswith("$"):
                            out.add(p)
        pos += 8 + csize
    return out


def convert_dds(job: tuple[Path, Path, bool]) -> str | None:
    src, dst, is_xray_bump = job
    if dst.exists() and dst.stat().st_size > 128:
        return str(dst)
    try:
        im = Image.open(src).convert("RGBA")
        if is_xray_bump:
            arr = np.array(im, dtype=np.uint8)
            # X-Ray bump packing: R=Spec/Height, G=Nz, B=Ny, A=Nx -> Standard RGB Normal: (Nx, Ny, Nz)
            nor = np.stack([arr[:, :, 3], arr[:, :, 2], arr[:, :, 1]], axis=-1)
            Image.fromarray(nor, mode="RGB").save(dst, format="PNG", compress_level=3)
        else:
            # Check if alpha channel is all 255 -> save RGB to halve file & VRAM size!
            arr = np.array(im, dtype=np.uint8)
            if int(arr[:, :, 3].min()) >= 252:
                Image.fromarray(arr[:, :, :3], mode="RGB").save(dst, format="PNG", compress_level=3)
            else:
                im.save(dst, format="PNG", compress_level=3)
        return str(dst)
    except Exception as exc:
        print(f"  [WARN] DDS convert failed {src.name}: {exc}", flush=True)
        return None


def main() -> None:
    OUT_TEX.mkdir(parents=True, exist_ok=True)
    needed = get_level_tex_keys()

    jobs: list[tuple[Path, Path, bool]] = []
    # 1. Special level textures (terrain, grass details)
    special = [
        (GD / "levels/pripyat/terrain/terrain_pripyat.dds", "terrain_terrain_pripyat", False),
        (GD / "levels/pripyat/build_details.dds", "pripyat_build_details", False),
        (GD / "textures/detail/detail_grnd_asphalt.dds", "detail_grnd_asphalt", False),
        (GD / "textures/detail/detail_grnd_asphalt_bump.dds", "detail_grnd_asphalt_nor", True),
        (GD / "textures/detail/detail_grnd_grass_pri.dds", "detail_grnd_grass_pri", False),
        (GD / "textures/detail/detail_grnd_grass_pri_bump.dds", "detail_grnd_grass_pri_nor", True),
        (GD / "textures/detail/detail_beton_det4_u2.dds", "detail_beton_det4", False),
        (GD / "textures/detail/detail_beton_det4_u2_bump.dds", "detail_beton_det4_nor", True),
    ]
    for src, key, is_bump in special:
        if src.exists():
            jobs.append((src, OUT_TEX / f"{key}.png", is_bump))

    # 2. All level shader diffuse/alpha textures
    tex_root = GD / "textures"
    for rel in sorted(needed):
        if rel.startswith("levels/pripyat/"):
            src = GD / (rel + ".dds")
        else:
            src = tex_root / (rel + ".dds")
        if src.exists():
            jobs.append((src, OUT_TEX / f"{clean_key(rel)}.png", False))

    print(f"Converting {len(jobs)} Pripyat .dds textures to UE4 .png...", flush=True)
    ok = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for res in pool.map(convert_dds, jobs):
            if res:
                ok += 1
    print(f"Converted {ok}/{len(jobs)} textures cleanly into {OUT_TEX}", flush=True)


if __name__ == "__main__":
    main()
