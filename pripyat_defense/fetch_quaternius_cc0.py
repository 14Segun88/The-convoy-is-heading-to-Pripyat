# -*- coding: utf-8 -*-
"""
Downloads Quaternius CC0 'Universal Animation Library' and 'Universal Base Characters'
free Standard/UE FBX tiers into `pripyat_defense/cc0_src_quaternius/`, unpacks them,
and builds `QUATERNIUS_INVENTORY.json` (including Blender-inspected actions & bone names).
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

OUT_DIR = Path(__file__).resolve().parent / "cc0_src_quaternius"
BLENDER_EXE = Path(r"D:\Blender\blender.exe")

PACKS = (
    ("ual", "https://quaternius.itch.io/universal-animation-library"),
    ("ual2", "https://quaternius.itch.io/universal-animation-library-2"),
    ("ubc", "https://quaternius.itch.io/universal-base-characters"),
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _extract_csrf(page_html: str) -> str:
    for pat in (
        r'name=["\']csrf_token["\']\s+value=["\']([^"\']+)["\']',
        r'value=["\']([^"\']+)["\']\s+name=["\']csrf_token["\']',
        r'<meta\s+name=["\']csrf_token["\']\s+content=["\']([^"\']+)["\']',
    ):
        m = re.search(pat, page_html, re.IGNORECASE)
        if m:
            return html.unescape(m.group(1))
    return ""


def _parse_uploads(dl_html: str) -> List[Dict[str, str]]:
    """Parses upload rows from itch download page HTML."""
    uploads: List[Dict[str, str]] = []
    # Blocks around data-upload_id="..."
    for m in re.finditer(r'data-upload_id=["\'](\d+)["\']', dl_html):
        uid = m.group(1)
        start = max(0, m.start() - 500)
        end = min(len(dl_html), m.end() + 1200)
        chunk = dl_html[start:end]
        nm_m = (
            re.search(r'class=["\']upload_name["\'][^>]*>.*?<strong[^>]*title=["\']([^"\']+)["\']', chunk, re.S)
            or re.search(r'class=["\']upload_name["\'][^>]*>.*?<strong[^>]*>([^<]+)<', chunk, re.S)
            or re.search(r'title=["\']([^"\']+\.(?:zip|fbx|glb))["\']', chunk, re.I)
        )
        name = html.unescape(nm_m.group(1).strip()) if nm_m else f"upload_{uid}.zip"
        if not any(u["id"] == uid for u in uploads):
            uploads.append({"id": uid, "name": name})
    return uploads


def _choose_uploads(pack_key: str, uploads: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Selects free Standard/Unreal FBX packages and excludes paid Pro/Source tiers."""
    chosen: List[Dict[str, str]] = []
    for u in uploads:
        low = u["name"].lower()
        if any(bad in low for bad in ("source", "pro", "patron", "patreon")):
            continue
        if any(ext in low for ext in (".zip", ".fbx", ".glb")) or "standard" in low or "unreal" in low:
            chosen.append(u)
    if not chosen and uploads:
        # Take first non-paid candidate
        chosen = [uploads[0]]
    return chosen


def _download_pack(sess: requests.Session, pack_key: str, base_url: str) -> List[Path]:
    pur_url = f"{base_url}/purchase"
    r1 = sess.get(pur_url, timeout=25)
    r1.raise_for_status()
    if "captcha" in r1.text.lower() or "cf-turnstile" in r1.text.lower():
        raise RuntimeError(f"CAPTCHA/anti-bot encountered on {pur_url}")

    csrf = _extract_csrf(r1.text)
    if not csrf:
        raise RuntimeError(f"Could not find csrf_token on {pur_url}")

    dl_api = f"{base_url}/download_url"
    r2 = sess.post(
        dl_api,
        data={"csrf_token": csrf},
        headers={"Referer": pur_url, "X-Requested-With": "XMLHttpRequest"},
        timeout=25,
    )
    r2.raise_for_status()
    j2 = r2.json()
    dl_page_url = j2.get("url")
    if not dl_page_url:
        raise RuntimeError(f"No download page url returned for {base_url}: {j2}")

    r3 = sess.get(dl_page_url, timeout=25)
    r3.raise_for_status()
    parsed = urllib.parse.urlparse(dl_page_url)
    qs = urllib.parse.parse_qs(parsed.query)
    key_val = (qs.get("key") or [""])[0]

    uploads = _parse_uploads(r3.text)
    print(f"[{pack_key}] FOUND_UPLOADS={uploads}", flush=True)
    if not uploads:
        raise RuntimeError(f"No upload IDs found on {dl_page_url}")

    selected = _choose_uploads(pack_key, uploads)
    print(f"[{pack_key}] SELECTED_UPLOADS={selected}", flush=True)

    downloaded: List[Path] = []
    pack_dl_dir = OUT_DIR / "downloads" / pack_key
    pack_dl_dir.mkdir(parents=True, exist_ok=True)
    csrf3 = _extract_csrf(r3.text) or csrf

    for u in selected:
        uid = u["id"]
        file_api = f"{base_url}/file/{uid}?source=game_download"
        if key_val:
            file_api += f"&key={urllib.parse.quote(key_val)}"
        r4 = sess.post(
            file_api,
            data={"csrf_token": csrf3},
            headers={"Referer": dl_page_url, "X-Requested-With": "XMLHttpRequest"},
            timeout=25,
        )
        r4.raise_for_status()
        j4 = r4.json()
        cdn_url = j4.get("url")
        if not cdn_url:
            raise RuntimeError(f"No CDN URL for upload {uid}: {j4}")

        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", u["name"])
        dst = pack_dl_dir / safe_name
        with sess.get(cdn_url, stream=True, timeout=120) as rs:
            rs.raise_for_status()
            cd = rs.headers.get("Content-Disposition", "")
            cd_m = re.search(r'filename=["\']?([^"\';]+)', cd)
            if cd_m:
                fn = re.sub(r"[^A-Za-z0-9._-]+", "_", cd_m.group(1).strip())
                dst = pack_dl_dir / fn
            with open(dst, "wb") as fout:
                for chunk in rs.iter_content(chunk_size=65536):
                    if chunk:
                        fout.write(chunk)
        print(f"[{pack_key}] DOWNLOADED {dst.name} bytes={dst.stat().st_size}", flush=True)
        downloaded.append(dst)
    return downloaded


def _unpack_all(zips: List[Path], pack_key: str) -> Path:
    dest = OUT_DIR / "unpacked" / pack_key
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    for zp in zips:
        if zp.suffix.lower() == ".zip":
            with zipfile.ZipFile(zp, "r") as zf:
                zf.extractall(dest)
        else:
            shutil.copy2(zp, dest / zp.name)
    return dest


def _inspect_with_blender(model_files: List[Path]) -> Dict[str, dict]:
    """Runs Blender headless once to extract bpy.data.actions and armature bones for every FBX/GLB."""
    helper = r'''
import bpy, json, os, sys

files = json.loads(os.environ["QUAT_FILES_JSON"])
out = {}
for fp in files:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ext = os.path.splitext(fp)[1].lower()
    try:
        if ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=fp)
        elif ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=fp)
    except Exception as ex:
        out[fp] = {"error": str(ex), "actions": [], "bones": [], "meshes": []}
        continue
    acts = []
    for a in bpy.data.actions:
        fr = a.frame_range
        acts.append({
            "name": a.name,
            "frames": [round(float(fr[0]), 2), round(float(fr[1]), 2)],
        })
    bones = []
    for ob in bpy.data.objects:
        if ob.type == "ARMATURE" and not bones:
            bones = [b.name for b in ob.data.bones]
    meshes = []
    for ob in bpy.data.objects:
        if ob.type == "MESH":
            tris = sum(max(1, len(p.vertices) - 2) for p in ob.data.polygons)
            meshes.append({"name": ob.name, "tris": int(tris), "mats": [m.name for m in ob.data.materials if m]})
    out[fp] = {"actions": acts, "bones": bones, "meshes": meshes}

with open(os.environ["QUAT_INSPECT_OUT"], "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2)
print("BLENDER_INSPECT_FILES=", len(out))
'''
    with tempfile.TemporaryDirectory() as td:
        sc = Path(td) / "inspect_quat.py"
        out_p = Path(td) / "inspect_out.json"
        sc.write_text(helper, encoding="utf-8")
        env = os.environ.copy()
        env["QUAT_FILES_JSON"] = json.dumps([str(p) for p in model_files])
        env["QUAT_INSPECT_OUT"] = str(out_p)
        subprocess.check_call([str(BLENDER_EXE), "-b", "--python", str(sc)], env=env)
        return json.loads(out_p.read_text(encoding="utf-8"))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})

    inventory = {"license": "CC0 1.0", "packs": {}, "files": []}
    all_models: List[Path] = []

    for pack_key, base_url in PACKS:
        unpacked_dir = OUT_DIR / "unpacked" / pack_key
        dl_dir = OUT_DIR / "downloads" / pack_key
        existing_models = (
            sorted(
                p for p in unpacked_dir.rglob("*")
                if p.is_file() and p.suffix.lower() in (".fbx", ".glb", ".gltf")
            )
            if unpacked_dir.exists() else []
        )
        if existing_models:
            dls = sorted(p for p in dl_dir.glob("*") if p.is_file()) if dl_dir.exists() else []
            unpacked = unpacked_dir
            pack_models = existing_models
            print(f"[{pack_key}] REUSING existing unpacked models ({len(pack_models)})", flush=True)
        else:
            dls = _download_pack(sess, pack_key, base_url)
            unpacked = _unpack_all(dls, pack_key)
            pack_models = sorted(
                p for p in unpacked.rglob("*")
                if p.is_file() and p.suffix.lower() in (".fbx", ".glb", ".gltf")
            )
        all_models.extend(pack_models)
        inventory["packs"][pack_key] = {
            "url": base_url,
            "archives": [str(p.relative_to(OUT_DIR)) for p in dls],
            "unpacked_dir": str(unpacked.relative_to(OUT_DIR)),
            "model_file_count": len(pack_models),
        }

    # If there are very many FBX/GLB files, inspect all FBX + non-split GLB (typically <= 20 files)
    print(f"Inspecting {len(all_models)} FBX/GLB files with Blender...", flush=True)
    inspected = _inspect_with_blender(all_models)

    total_actions = 0
    for mp in all_models:
        info = inspected.get(str(mp), {})
        acts = info.get("actions", [])
        total_actions += len(acts)
        rel_str = str(mp.relative_to(OUT_DIR)).replace("\\", "/")
        parts = rel_str.split("/")
        pack_key = parts[1] if len(parts) >= 2 and parts[0] == "unpacked" else "ual"
        inventory["files"].append({
            "pack": pack_key,
            "rel_path": rel_str,
            "abs_path": str(mp).replace("\\", "/"),
            "size_bytes": mp.stat().st_size,
            "actions": acts,
            "bones": info.get("bones", []),
            "meshes": info.get("meshes", []),
            "error": info.get("error"),
        })

    inv_path = OUT_DIR / "QUATERNIUS_INVENTORY.json"
    inv_path.write_text(json.dumps(inventory, indent=2), encoding="utf-8")
    print(
        f"QUAT_DL_OK=1 files={len(all_models)} actions={total_actions} inventory={inv_path}",
        flush=True,
    )


if __name__ == "__main__":
    main()
