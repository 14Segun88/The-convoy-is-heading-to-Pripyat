# -*- coding: utf-8 -*-
"""
Downloads levels/levels.db0 + Complete HD detail textures from Stalker-COP-Preinstalled
at ~22+ MB/s via 20 parallel CDN Range streams, extracts ONLY Eastern Pripyat 2009
(levels/pripyat/*: level.geom, level.geomx, level.cform, level.details, brkbl#*.ogf)
and immediately deletes all temporary RAR/DB archives!
"""

from __future__ import annotations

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
TMP_DIR = OUT_ROOT / "tmp_cop_sp"

sys.path.insert(0, str(OUT_ROOT / "addon_src/blender-xray-develop/io_scene_xray/rw"))
import lzhuf  # type: ignore

RAR_URL = (
    "https://archive.org/download/Stalker-COP-Preinstalled/"
    "S.T.A.L.K.E.R.%20Call%20of%20Pripyat%20Modded.rar"
)


def resolve_cdn(url: str) -> tuple[str, int]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.geturl(), int(r.headers["Content-Length"])


def dl_chunk(cdn_url: str, dst: Path, start: int, end: int) -> int:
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


def unpack_pripyat_from_db0(db_path: Path) -> int:
    with open(db_path, "rb") as f:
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
            if low.startswith("levels\\pripyat\\") and s_real > 0:
                dst = GAMEDATA / name.replace("\\", "/")
                if not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    f.seek(offset)
                    raw = f.read(s_comp)
                    out = bytes(lzhuf.decompress_buffer(raw, s_real)) if s_comp != s_real else raw
                    dst.write_bytes(out)
                    extracted += 1
                    print(f"  + {name} ({s_real / 1048576:.2f} MB)", flush=True)
        return extracted


def main() -> None:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    rar_file = TMP_DIR / "cop_sp.rar"
    t0 = time.time()
    cdn_url, total = resolve_cdn(RAR_URL)
    print(f"Resolved SP CDN ({total / 1048576:.1f} MB)...", flush=True)
    with open(rar_file, "wb") as f:
        f.truncate(total)

    step = 24 * 1024 * 1024
    ranges = [(s, min(total - 1, s + step - 1)) for s in range(0, total, step)]
    done = 0
    with ThreadPoolExecutor(max_workers=20) as pool:
        futs = [pool.submit(dl_chunk, cdn_url, rar_file, s, e) for s, e in ranges]
        for idx, fut in enumerate(as_completed(futs), 1):
            done += fut.result()
            if idx % 20 == 0 or idx == len(ranges):
                dt = max(0.1, time.time() - t0)
                print(
                    f"  [{idx}/{len(ranges)}] {done / 1048576:.1f}/{total / 1048576:.1f} MB "
                    f"({(done / 1048576) / dt:.1f} MB/s)",
                    flush=True,
                )

    print("Extracting levels.db0 + Complete HD detail textures via UnRAR...", flush=True)
    subprocess.run(
        [
            r"C:\Program Files\WinRAR\UnRAR.exe",
            "x",
            "-y",
            str(rar_file),
            r"S.T.A.L.K.E.R. Call of Pripyat\levels\levels.db0",
            r"S.T.A.L.K.E.R. Call of Pripyat\gamedata\textures\detail\*",
            r"S.T.A.L.K.E.R. Call of Pripyat\gamedata\textures\trees\*",
            str(TMP_DIR) + "\\",
        ],
        check=True,
    )
    # Delete 3.64 GB RAR immediately!
    rar_file.unlink(missing_ok=True)

    # Copy extracted Complete HD detail & tree textures into GAMEDATA
    ext_gd = TMP_DIR / "S.T.A.L.K.E.R. Call of Pripyat/gamedata"
    if ext_gd.exists():
        shutil.copytree(ext_gd, GAMEDATA, dirs_exist_ok=True)

    db0 = TMP_DIR / "S.T.A.L.K.E.R. Call of Pripyat/levels/levels.db0"
    cnt = unpack_pripyat_from_db0(db0)
    print(f"Extracted {cnt} Eastern Pripyat 2009 level files from levels.db0!", flush=True)

    shutil.rmtree(TMP_DIR, ignore_errors=True)
    files = [(p.name, round(p.stat().st_size / 1048576, 2)) for p in sorted((GAMEDATA / "levels/pripyat").glob("*")) if p.is_file()]
    print("FINAL PRIPYAT 2009 FILES:", files, flush=True)


if __name__ == "__main__":
    main()
