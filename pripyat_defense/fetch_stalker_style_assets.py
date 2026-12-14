# -*- coding: utf-8 -*-
"""
Downloads verified baked-PBR `.glb` 3D assets from HuggingFace `allenai/objaverse`
using the local `D:/AirSim_UE4/Assets/objaverse_object_paths.json.gz` index into
`D:/AirSim_UE4/Assets/Objaverse/defense_real/`.
"""

from __future__ import annotations

import gzip
import json
import os
import time
import urllib.request
from pathlib import Path

INDEX_GZ = Path(r"D:\AirSim_UE4\Assets\objaverse_object_paths.json.gz")
OUT_DIR = Path(r"D:\AirSim_UE4\Assets\Objaverse\defense_real")

PRIMARY_ASSETS = {
    "AK47_FPS_Rigged.glb": "c57b0a289af147c68c4b06d9ef960469",
    "AKM_Textured.glb": "16f2058586d643818871bfb1a90f47a1",
    "Bayraktar_TB2.glb": "9e313e94d5584d73a92835a9979744c6",
    "Recon_UAV.glb": "6d14e465f6b44c29ab5f8c487424e2ef",
    "MQ9_StrikeWing.glb": "fabe963feb354c5584b51f9c470c3f7e",
    "FPV_RacingQuad.glb": "370fa7dd443c409789c9b0a2794a61ac",
    "Field_Howitzer.glb": "8b619e8bffc1417bb49644813ccdbd96",
    "Twin_DShK_AA.glb": "df0a97950c1140d087541734ed597743",
    "PKM_MG.glb": "79bc67a78b434e65950f0257fe5f09a5",
    "Sandbag.glb": "169d7e568e594e0780f5742c48a9e3b0",
}

FALLBACK_ASSETS = {
    "AK47_PBR_Standalone.glb": "16f2058586d643818871bfb1a90f47a1",
    "FPS_AK47_Alt.glb": "7b8ea5691173424a94e92cfd4411077d",
}


def download_uid(uid: str, rel_path: str, dst: Path) -> None:
    if dst.exists() and dst.stat().st_size > 10_000:
        print(f"SKIP {dst.name} ({dst.stat().st_size / 1048576:.2f} MB)", flush=True)
        return
    url = f"https://huggingface.co/datasets/allenai/objaverse/resolve/main/{rel_path}"
    tmp = dst.with_suffix(".glb.part")
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = resp.read()
            if len(data) < 4096 or data[:4] != b"glTF":
                raise RuntimeError(f"Invalid GLB header/size for {uid}: {len(data)} bytes")
            tmp.write_bytes(data)
            if dst.exists():
                dst.unlink()
            tmp.rename(dst)
            print(f"DOWNLOADED {dst.name} ({len(data) / 1048576:.2f} MB)", flush=True)
            return
        except Exception as exc:
            if attempt == 3:
                raise RuntimeError(f"Failed {dst.name} ({uid}): {exc}") from exc
            time.sleep(1.5 * (attempt + 1))


def fetch_group(include_fallbacks: bool = False) -> dict[str, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with gzip.open(INDEX_GZ, "rt", encoding="utf-8") as f:
        idx = json.load(f)

    targets = dict(PRIMARY_ASSETS)
    if include_fallbacks:
        targets.update(FALLBACK_ASSETS)

    out = {}
    for fname, uid in targets.items():
        if uid not in idx:
            raise KeyError(f"UID {uid} missing from {INDEX_GZ}")
        dst = OUT_DIR / fname
        download_uid(uid, idx[uid], dst)
        out[fname] = dst
    print(f"FETCH_STALKER_ASSETS_OK=1 count={len(out)}", flush=True)
    return out


if __name__ == "__main__":
    import sys
    fetch_group(include_fallbacks=("--with-fallbacks" in sys.argv))
