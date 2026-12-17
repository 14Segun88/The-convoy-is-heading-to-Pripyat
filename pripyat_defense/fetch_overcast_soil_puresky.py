# -*- coding: utf-8 -*-
"""Downloads Poly Haven CC0 `overcast_soil_puresky` 4K panorama + 2K HDR cubemap."""

import os
import urllib.request
from PIL import Image

OUT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\dead_city_kit\textures"
os.makedirs(OUT_DIR, exist_ok=True)

PANO_URL = "https://dl.polyhaven.org/file/ph-assets/HDRIs/extra/Tonemapped%20JPG/overcast_soil_puresky.jpg"
HDR_URL = "https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/overcast_soil_puresky_2k.hdr"

PANO_RAW = os.path.join(OUT_DIR, "_overcast_soil_puresky_8k_tmp.jpg")
PANO_4K = os.path.join(OUT_DIR, "T_Pri_OvercastSoil_PureSky_4K.png")
HDR_CUBE = os.path.join(OUT_DIR, "T_Pri_OvercastSoil_Cube.hdr")

HEADERS = {"User-Agent": "PripyatAssetBuilder/1.0"}


def download(url: str, dst: str):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    with open(dst, "wb") as f:
        f.write(data)
    print(f"Downloaded {dst} ({len(data)} bytes)")


def main():
    download(PANO_URL, PANO_RAW)
    img = Image.open(PANO_RAW).convert("RGB")
    img_4k = img.resize((4096, 2048), Image.Resampling.LANCZOS)
    img_4k.save(PANO_4K, "PNG")
    try:
        os.remove(PANO_RAW)
    except OSError:
        pass
    print(f"Saved {PANO_4K} size={img_4k.size}")

    download(HDR_URL, HDR_CUBE)
    assert os.path.exists(PANO_4K) and os.path.getsize(PANO_4K) > 100000
    assert os.path.exists(HDR_CUBE) and os.path.getsize(HDR_CUBE) > 100000
    print("OVERCAST_SOIL_ASSETS_READY=1")


if __name__ == "__main__":
    main()
