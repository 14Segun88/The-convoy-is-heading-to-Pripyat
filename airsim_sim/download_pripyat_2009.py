# -*- coding: utf-8 -*-
"""
Fast parallel downloader for genuine S.T.A.L.K.E.R.: Call of Pripyat (2009)
Eastern Pripyat (`levels/pripyat`) + Call of Pripyat Complete HD textures.
Stores everything strictly on D:\\AirSim_UE4\\StalkerPripyat2009 (never C:\\).
"""

from __future__ import annotations

import os
import struct
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

OUT_ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009")
GAMEDATA = OUT_ROOT / "gamedata"
DB_DIR = OUT_ROOT / "db"
LISTING_TXT = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\.system_generated\steps\2343\output.txt"
)

BASE_RAR_URL = (
    "https://archive.org/download/Stalker-COP-Preinstalled/"
    "S.T.A.L.K.E.R.%20Call%20of%20Pripyat%20Modded.rar/"
)
PREFIX = "S.T.A.L.K.E.R. Call of Pripyat/"


def make_url(rel_in_game: str) -> str:
    full_rel = PREFIX + rel_in_game.replace("\\", "/").lstrip("/")
    return BASE_RAR_URL + urllib.parse.quote(full_rel, safe="")


def download_one(url: str, dst: Path, retries: int = 3) -> int:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 64:
        return dst.stat().st_size
    tmp = dst.with_suffix(dst.suffix + ".part")
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90) as r, open(tmp, "wb") as f:
                while True:
                    chunk = r.read(262144)
                    if not chunk:
                        break
                    f.write(chunk)
            if tmp.stat().st_size > 0:
                tmp.replace(dst)
                return dst.stat().st_size
        except Exception as exc:
            if attempt == retries - 1:
                print(f"  [WARN] Failed {dst.name}: {exc}", flush=True)
            time.sleep(1.5 * (attempt + 1))
    return 0


def extract_pripyat_textures_from_level(level_path: Path) -> set[str]:
    data = level_path.read_bytes()
    pos = 0
    tex_set: set[str] = set()
    while pos + 8 <= len(data):
        cid_raw, csize = struct.unpack_from("<II", data, pos)
        if (cid_raw & 0x7FFFFFFF) == 2:
            strs = [s.decode("cp1251", "ignore") for s in data[pos + 12 : pos + 8 + csize].split(b"\x00") if s]
            for st in strs:
                if "/" in st:
                    _, tx = st.split("/", 1)
                    for part in tx.split(","):
                        part = part.strip().replace("\\", "/").lower()
                        if part and not part.startswith("$"):
                            tex_set.add(part)
        pos += 8 + csize
    return tex_set


def main() -> None:
    t0 = time.time()
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    DB_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Download blender-xray reference repo zip (contains pure-Python X-Ray DB LZHUF unpacker & level reader!)
    xray_zip = OUT_ROOT / "blender-xray-master.zip"
    if not xray_zip.exists():
        print("Downloading PavelBlend/blender-xray reference...", flush=True)
        download_one("https://github.com/PavelBlend/blender-xray/archive/refs/heads/develop.zip", xray_zip)
    print(f"blender-xray zip ready: {xray_zip.stat().st_size / 1048576:.2f} MB", flush=True)

    # 2. Collect loose modded HD files for Pripyat from Complete mod
    level_file = GAMEDATA / "levels" / "pripyat" / "level"
    tex_set = extract_pripyat_textures_from_level(level_file)

    loose_map: dict[str, str] = {}
    for line in LISTING_TXT.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "gamedata/textures/" in line.lower():
            rel = line.split("gamedata/textures/", 1)[1].strip().replace("\\", "/")
            if rel.lower().endswith(".dds"):
                loose_map[rel[:-4].lower()] = "gamedata/textures/" + rel

    jobs: list[tuple[str, Path]] = [
        ("gamedata/gamemtl.xr", GAMEDATA / "gamemtl.xr"),
        ("gamedata/levels/pripyat/build_details.dds", GAMEDATA / "levels/pripyat/build_details.dds"),
        ("gamedata/levels/pripyat/level_lods.dds", GAMEDATA / "levels/pripyat/level_lods.dds"),
        ("gamedata/levels/pripyat/terrain/terrain_pripyat.dds", GAMEDATA / "levels/pripyat/terrain/terrain_pripyat.dds"),
    ]
    for t in sorted(tex_set):
        if t in loose_map:
            rel_game = loose_map[t]
            jobs.append((rel_game, OUT_ROOT / rel_game))

    print(f"Downloading {len(jobs)} Complete HD Pripyat textures & level overrides with 10 threads...", flush=True)
    done_bytes = 0
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(download_one, make_url(rel), dst): rel for rel, dst in jobs}
        for idx, fut in enumerate(as_completed(futs), 1):
            done_bytes += fut.result()
            if idx % 40 == 0 or idx == len(jobs):
                print(f"  [{idx}/{len(jobs)}] {done_bytes / 1048576:.1f} MB downloaded ({time.time() - t0:.1f}s)", flush=True)

    # 3. Download levels.db1 (181 MB) and levels.db0 (671 MB) in parallel!
    # Wait: let's download levels.db1 first (181 MB) and check if pripyat is inside it before grabbing levels.db0!
    db1 = DB_DIR / "levels.db1"
    print("Downloading levels/levels.db1 (181.7 MB)...", flush=True)
    download_one(make_url("levels/levels.db1"), db1)
    print(f"levels.db1 ready: {db1.stat().st_size / 1048576:.1f} MB ({time.time() - t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
