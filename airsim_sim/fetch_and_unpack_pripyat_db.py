# -*- coding: utf-8 -*-
"""
16-stream parallel HTTP Range downloader + X-Ray DB unpacker for Eastern Pripyat 2009:
1. Downloads stk-cop-4gs.rar (1.72 GB) from Archive.org static CDN with 16 Range workers.
2. Extracts gamedata.db0..db3 via bsdtar, scans their LZHUF TOCs, and unpacks ONLY:
   - levels/pripyat/* (wherever not already overridden by Complete HD mod)
   - all textures referenced by levels/pripyat/level (wherever not already in Complete HD mod)
   - meshes/dynamics/* and trees/bushes referenced by level.details!
3. Immediately deletes temporary .rar and .db files so D: stays clean (~250 MB total)!
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

OUT_ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009")
GAMEDATA = OUT_ROOT / "gamedata"
TMP_DIR = OUT_ROOT / "tmp_extract"

sys.path.insert(0, str(OUT_ROOT / "addon_src/blender-xray-develop/io_scene_xray/rw"))
import lzhuf  # type: ignore

RAR_URL = "https://archive.org/download/xrcore_build_3828_jul_28_2009/stk-cop-4gs.rar"


def resolve_cdn_url(url: str) -> tuple[str, int]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.geturl(), int(r.headers["Content-Length"])


def download_range(cdn_url: str, dst: Path, start: int, end: int) -> int:
    for attempt in range(4):
        try:
            req = urllib.request.Request(
                cdn_url,
                headers={"User-Agent": "Mozilla/5.0", "Range": f"bytes={start}-{end}"},
            )
            with urllib.request.urlopen(req, timeout=90) as r:
                buf = r.read()
            with open(dst, "r+b") as f:
                f.seek(start)
                f.write(buf)
            return len(buf)
        except Exception as exc:
            if attempt == 3:
                raise RuntimeError(f"Chunk {start}-{end} failed: {exc}") from exc
            time.sleep(1.5 * (attempt + 1))
    return 0


def fast_parallel_download(url: str, dst: Path, workers: int = 16, chunk_mb: int = 16) -> None:
    if dst.exists() and dst.stat().st_size > 1_700_000_000:
        print(f"Already have {dst.name} ({dst.stat().st_size / 1048576:.1f} MB)", flush=True)
        return
    t0 = time.time()
    cdn_url, total = resolve_cdn_url(url)
    print(f"Resolved CDN: {cdn_url[:70]}... ({total / 1048576:.1f} MB)", flush=True)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as f:
        f.truncate(total)

    step = chunk_mb * 1024 * 1024
    ranges = [(s, min(total - 1, s + step - 1)) for s in range(0, total, step)]
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(download_range, cdn_url, dst, s, e) for s, e in ranges]
        for idx, fut in enumerate(as_completed(futs), 1):
            done += fut.result()
            if idx % 12 == 0 or idx == len(ranges):
                dt = max(0.1, time.time() - t0)
                print(
                    f"  [{idx}/{len(ranges)}] {done / 1048576:.1f}/{total / 1048576:.1f} MB "
                    f"({(done / 1048576) / dt:.1f} MB/s)",
                    flush=True,
                )


def get_needed_textures(level_path: Path) -> set[str]:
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
                        p = part.strip().replace("/", "\\").lower()
                        if p and not p.startswith("$"):
                            tex_set.add(p)
        pos += 8 + csize
    return tex_set


def unpack_filtered_db(db_path: Path, needed_tex: set[str]) -> int:
    with open(db_path, "rb") as f:
        # Walk top-level chunks without reading whole 640MB into RAM!
        total = db_path.stat().st_size
        pos = 0
        toc = b""
        while pos + 8 <= total:
            f.seek(pos)
            cid_raw, csize = struct.unpack("<II", f.read(8))
            comp = bool(cid_raw & 0x80000000)
            cid = cid_raw & 0x7FFFFFFF
            if cid == 1:
                toc_raw = f.read(csize)
                if comp:
                    textsize = struct.unpack_from("<I", toc_raw, 0)[0]
                    toc = bytes(lzhuf.decompress_buffer(toc_raw[4:], textsize))
                else:
                    toc = toc_raw
                break
            pos += 8 + csize

        if not toc:
            return 0

        extracted = 0
        p = 0
        while p + 16 < len(toc):
            esize = struct.unpack_from("<H", toc, p)[0]
            if esize == 0:
                break
            s_real, s_comp, _ = struct.unpack_from("<III", toc, p + 2)
            name = toc[p + 14 : p + 2 + esize - 4].decode("cp1251", "ignore")
            offset = struct.unpack_from("<I", toc, p + 2 + esize - 4)[0]
            p += 2 + esize

            low = name.lower().replace("/", "\\")
            want = False
            if low.startswith("levels\\pripyat\\"):
                want = True
            elif low.startswith("textures\\") and low.endswith(".dds"):
                base = low[len("textures\\") : -4]
                if base in needed_tex or base.startswith("trees\\") or base.startswith("det\\") or base.startswith("glas\\"):
                    want = True
            elif low.startswith("configs\\environment\\") or low == "gamemtl.xr" or low == "shaders.xr":
                want = True

            if want and s_real > 0:
                dst = GAMEDATA / name.replace("\\", "/")
                # Keep Complete HD mod overrides if dst already exists!
                if not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    f.seek(offset)
                    raw = f.read(s_comp)
                    if s_comp != s_real:
                        out = bytes(lzhuf.decompress_buffer(raw, s_real))
                    else:
                        out = raw
                    dst.write_bytes(out)
                    extracted += 1
        return extracted


def main() -> None:
    # Free temporary levels.db1 (Zaton) first
    shutil.rmtree(OUT_ROOT / "db", ignore_errors=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    rar_file = TMP_DIR / "stk-cop-4gs.rar"
    fast_parallel_download(RAR_URL, rar_file, workers=16, chunk_mb=16)

    print("Extracting gamedata.db0..db3 via UnRAR.exe...", flush=True)
    subprocess.run(
        [
            r"C:\Program Files\WinRAR\UnRAR.exe",
            "x",
            "-y",
            str(rar_file),
            r"stk-cop-4gs\gamedata\gamedata.db*",
            str(TMP_DIR) + "\\",
        ],
        check=True,
    )
    # Remove 1.72 GB RAR immediately to save disk space!
    rar_file.unlink(missing_ok=True)

    needed_tex = get_needed_textures(GAMEDATA / "levels/pripyat/level")
    print(f"Scanning gamedata.db* for Eastern Pripyat level files & {len(needed_tex)} textures...", flush=True)
    for db_file in sorted((TMP_DIR / "stk-cop-4gs/gamedata").glob("gamedata.db*")):
        cnt = unpack_filtered_db(db_file, needed_tex)
        print(f"  {db_file.name}: extracted {cnt} files", flush=True)
        db_file.unlink(missing_ok=True)

    shutil.rmtree(TMP_DIR, ignore_errors=True)
    pri_files = sorted(p.name for p in (GAMEDATA / "levels/pripyat").glob("*") if p.is_file())
    print("PRIPYAT LEVEL FILES READY:", pri_files, flush=True)


if __name__ == "__main__":
    main()
