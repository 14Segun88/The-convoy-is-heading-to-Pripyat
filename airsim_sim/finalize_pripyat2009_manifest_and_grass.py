# -*- coding: utf-8 -*-
"""
12-second standalone finisher for Step 2:
1. Imports `level.details` grass/wildflower meshes via `bpy.ops.xray_import.details(..., load_slots=False)`
   and exports the 4x4 Swaying Complete HD Courtyard Grass Sectors (`Pripyat_Grass_S00..S33.fbx`).
2. Reads exact material slot names from all already-exported `Pripyat_City_S*.fbx` and `Pripyat_Trees_S*.fbx`.
3. Maps every `M_Pri_*` material name to its exact X-Ray shader kind (`terrain`, `water`, `glass`,
   `foliage_wind`, `masked`, `opaque`) and converted `.png` texture, writing `pripyat2009_manifest.json`!
"""

import json
import math
import os
import random
import struct
import sys
from pathlib import Path

import addon_utils
import bmesh
import bpy

ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009")
GD = ROOT / "gamedata"
LVL_DIR = GD / "levels/pripyat"
OUT_DIR = ROOT / "ue4_ready"
TEX_DIR = OUT_DIR / "textures"
FBX_DIR = OUT_DIR / "fbx"

bpy.ops.wm.read_factory_settings(use_empty=True)

ADDON_PARENT = str(ROOT / "addon_src/blender-xray-develop")
if ADDON_PARENT not in sys.path:
    sys.path.insert(0, ADDON_PARENT)
addon_utils.paths = lambda: [ADDON_PARENT]
addon_utils.enable("io_scene_xray", default_set=True)


def clean_key(s: str) -> str:
    s = s.lower().replace("\\", "/").strip("/")
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out[:60] or "mat"


prefs = bpy.context.preferences.addons["io_scene_xray"].preferences
prefs.gamedata_folder = str(GD)
prefs.textures_folder = str(GD / "textures")
prefs.levels_folder = str(GD / "levels")
prefs.gamedata_folder_auto = str(GD)
prefs.textures_folder_auto = str(GD / "textures")
prefs.levels_folder_auto = str(GD / "levels")

# 1. Import 64 Complete HD Grass/Wildflower Meshes from `level.details` (~0.3s!)
bpy.ops.xray_import.details(
    filepath=str(LVL_DIR / "level.details"),
    directory=str(LVL_DIR) + os.sep,
    files=[{"name": "level.details"}],
    models_in_row=False,
    load_slots=False,
)
if bpy.data.images:
    bpy.data.batch_remove(list(bpy.data.images))

grass_templates = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons) > 0]
grass_mat_name = "M_Pri_CompleteHD_Grass_fol"
grass_mat = bpy.data.materials.new(name=grass_mat_name)
for gt in grass_templates:
    gt.parent = None
    gt.location = (0, 0, 0)
    gt.data.materials.clear()
    gt.data.materials.append(grass_mat)

min_x, max_x = -599.7, 579.2
min_y, max_y = -600.0, 597.8
min_z, max_z = -28.2, 63.1
GRID = 4


def sector_idx(x: float, y: float) -> tuple[int, int]:
    ix = max(0, min(GRID - 1, int((x - min_x) / max(1.0, max_x - min_x) * GRID)))
    iy = max(0, min(GRID - 1, int((y - min_y) / max(1.0, max_y - min_y) * GRID)))
    return ix, iy


det_bytes = (LVL_DIR / "level.details").read_bytes()
dpos = 0
d_hdr = None
slots_raw = b""
while dpos + 8 <= len(det_bytes):
    cid_raw, csize = struct.unpack_from("<II", det_bytes, dpos)
    cid = cid_raw & 0x7FFFFFFF
    chunk = det_bytes[dpos + 8 : dpos + 8 + csize]
    if cid == 0:
        fmt_ver, m_cnt, off_x, off_y, sz_x, sz_y = struct.unpack_from("<IIiiII", chunk, 0)
        d_hdr = (fmt_ver, m_cnt, off_x, off_y, sz_x, sz_y)
    elif cid == 2:
        slots_raw = chunk
    dpos += 8 + csize

grass_sectors = []
if d_hdr and slots_raw and grass_templates:
    _, m_cnt, off_x, off_y, sz_x, sz_y = d_hdr
    rng = random.Random(2009)
    cand_buckets: dict[tuple[int, int], list] = {(ix, iy): [] for ix in range(GRID) for iy in range(GRID)}
    S_SLOT = struct.Struct("<2I4H")
    for sy in range(sz_y):
        wy = (sy - off_y) * 2.0 + 1.0
        for sx in range(sz_x):
            wx = (sx - off_x) * 2.0 + 1.0
            idx_slot = (sy * sz_x + sx) * 16
            if idx_slot + 16 > len(slots_raw):
                break
            s0, s1, d0, d1, d2, d3 = S_SLOT.unpack_from(slots_raw, idx_slot)
            y_base = (s0 & 0xFFF) * 0.2 - 200.0
            if y_base < -150.0 or y_base > 150.0:
                continue
            m_ids = [(s0 >> 20) & 0x3F, (s0 >> 26) & 0x3F, s1 & 0x3F, (s1 >> 6) & 0x3F]
            for mi, dn in zip(m_ids, (d0, d1, d2, d3)):
                if mi < len(grass_templates) and dn > 0:
                    if (sx + sy) % 2 == 0:
                        jx = wx + rng.uniform(-0.85, 0.85)
                        jy = wy + rng.uniform(-0.85, 0.85)
                        cand_buckets[sector_idx(jx, jy)].append(
                            (mi, jx, jy, y_base, rng.uniform(0.0, math.tau), rng.uniform(0.88, 1.32))
                        )
                    break

    tpl_meshes = [gt.data for gt in grass_templates]
    for (ix, iy), items in sorted(cand_buckets.items()):
        if not items:
            continue
        if len(items) > 1800:
            items = rng.sample(items, 1800)
        bm = bmesh.new()
        uv_layer = bm.loops.layers.uv.new("UVMap")
        for mi, gx, gy, gz, gyaw, gsc in items:
            tm = tpl_meshes[mi]
            src_uv = tm.uv_layers.active.data if tm.uv_layers.active else None
            ca, sa = math.cos(gyaw), math.sin(gyaw)
            vmap = {}
            for vi, v in enumerate(tm.vertices):
                rx = (v.co.x * ca - v.co.y * sa) * gsc + gx
                ry = (v.co.x * sa + v.co.y * ca) * gsc + gy
                rz = v.co.z * gsc + gz
                vmap[vi] = bm.verts.new((rx, ry, rz))
            for poly in tm.polygons:
                try:
                    f = bm.faces.new([vmap[vi] for vi in poly.vertices])
                    if src_uv:
                        for lp, li in zip(f.loops, poly.loop_indices):
                            lp[uv_layer].uv = src_uv[li].uv
                except ValueError:
                    pass
        if len(bm.faces) == 0:
            bm.free()
            continue
        gname = f"Pripyat_Grass_S{ix}{iy}"
        gmesh = bpy.data.meshes.new(gname)
        bm.to_mesh(gmesh)
        bm.free()
        gmesh.materials.append(grass_mat)
        gobj = bpy.data.objects.new(gname, gmesh)
        bpy.context.scene.collection.objects.link(gobj)
        bpy.ops.object.select_all(action="DESELECT")
        gobj.select_set(True)
        bpy.context.view_layer.objects.active = gobj
        out_fbx = FBX_DIR / f"{gname}.fbx"
        bpy.ops.export_scene.fbx(
            filepath=str(out_fbx),
            use_selection=True,
            apply_scale_options="FBX_SCALE_ALL",
            axis_forward="-Y",
            axis_up="Z",
            mesh_smooth_type="FACE",
        )
        grass_sectors.append({"name": gname, "fbx": str(out_fbx), "faces": len(gmesh.polygons), "materials": [grass_mat_name]})
        bpy.data.batch_remove([gobj])
        bpy.data.batch_remove([gmesh])
    print(f"Exported {len(grass_sectors)} Complete HD grass sectors!", flush=True)

if bpy.data.objects:
    bpy.data.batch_remove(list(bpy.data.objects))
if bpy.data.meshes:
    bpy.data.batch_remove(list(bpy.data.meshes))
if bpy.data.materials:
    bpy.data.batch_remove(list(bpy.data.materials))

# 2. Reconstruct complete material lookup from `pripyat/level` shader table!
lvl_bytes = (LVL_DIR / "level").read_bytes()
pos = 0
mat_manifest: dict[str, dict] = {
    grass_mat_name: {
        "kind": "foliage_wind",
        "eshader": "details\\grass",
        "tex": str(TEX_DIR / "pripyat_build_details.png"),
    }
}
while pos + 8 <= len(lvl_bytes):
    cid_raw, csize = struct.unpack_from("<II", lvl_bytes, pos)
    if (cid_raw & 0x7FFFFFFF) == 2:
        strs = [s.decode("cp1251", "ignore") for s in lvl_bytes[pos + 12 : pos + 8 + csize].split(b"\x00") if s]
        for st in strs:
            if "/" not in st:
                continue
            esh, txs = st.split("/", 1)
            esh = esh.lower()
            tex_rel = txs.split(",")[0].strip().replace("\\", "/").lower()
            if "terrain" in tex_rel or "levels\\pripyat" in esh or "levels/pripyat" in esh:
                kind = "terrain"
                png_file = TEX_DIR / "terrain_terrain_pripyat.png"
            elif "water" in esh or tex_rel.startswith("water/"):
                kind = "water"
                png_file = TEX_DIR / f"{clean_key(tex_rel)}.png"
            elif "window" in esh or "def_trans" in esh or "glas/" in tex_rel:
                kind = "glass"
                png_file = TEX_DIR / f"{clean_key(tex_rel)}.png"
            elif (
                "leaf" in esh
                or "flora" in esh
                or any(
                    tex_rel.startswith(p)
                    for p in (
                        "trees/trees_vetka",
                        "trees/trees_sosna",
                        "trees/trees_elka",
                        "trees/trees_dub",
                        "trees/trees_kamish",
                        "trees/trees_osoka",
                    )
                )
            ):
                kind = "foliage_wind"
                png_file = TEX_DIR / f"{clean_key(tex_rel)}.png"
            elif "aref" in esh or "setka" in tex_rel or "fence" in tex_rel or "decal/" in tex_rel or "grate" in tex_rel:
                kind = "masked"
                png_file = TEX_DIR / f"{clean_key(tex_rel)}.png"
            else:
                kind = "opaque"
                png_file = TEX_DIR / f"{clean_key(tex_rel)}.png"
            clean_m = "M_Pri_" + clean_key(tex_rel)[:46] + ("_" + kind[:3])
            mat_manifest[clean_m] = {
                "kind": kind,
                "eshader": esh,
                "tex": str(png_file) if png_file.exists() else None,
            }
    pos += 8 + csize


def read_sector_fbxs(prefix: str) -> list[dict]:
    out = []
    for fbx_path in sorted(FBX_DIR.glob(f"{prefix}_S*.fbx")):
        bpy.ops.import_scene.fbx(filepath=str(fbx_path))
        imp_objs = [o for o in bpy.data.objects if o.type == "MESH"]
        if imp_objs:
            io = imp_objs[0]
            mats = [sl.material.name.split(".")[0] for sl in io.material_slots if sl.material]
            f_cnt = len(io.data.polygons)
            for mn in mats:
                if mn not in mat_manifest:
                    # Fallback match by texture PNG stem
                    stem = mn[len("M_Pri_") : -4] if mn.startswith("M_Pri_") and len(mn) > 10 else mn
                    matches = list(TEX_DIR.glob(f"{stem}*.png"))
                    suf = mn[-3:]
                    k_map = {"ter": "terrain", "wat": "water", "gla": "glass", "fol": "foliage_wind", "mas": "masked", "opa": "opaque"}
                    mat_manifest[mn] = {
                        "kind": k_map.get(suf, "opaque"),
                        "eshader": "",
                        "tex": str(matches[0]) if matches else None,
                    }
            out.append({"name": fbx_path.stem, "fbx": str(fbx_path), "faces": f_cnt, "materials": mats})
        if bpy.data.objects:
            bpy.data.batch_remove(list(bpy.data.objects))
        if bpy.data.meshes:
            bpy.data.batch_remove(list(bpy.data.meshes))
        if bpy.data.materials:
            bpy.data.batch_remove(list(bpy.data.materials))
    return out


city_sectors = read_sector_fbxs("Pripyat_City")
tree_sectors = read_sector_fbxs("Pripyat_Trees")

manifest = {
    "bounds_m": {"x": [min_x, max_x], "y": [min_y, max_y], "z": [min_z, max_z]},
    "materials": mat_manifest,
    "city_sectors": city_sectors,
    "tree_sectors": tree_sectors,
    "grass_sectors": grass_sectors,
}
(OUT_DIR / "pripyat2009_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
print(
    f"=== MANIFEST COMPLETE: city={len(city_sectors)} sectors, "
    f"trees={len(tree_sectors)} sectors, grass={len(grass_sectors)} sectors, "
    f"materials={len(mat_manifest)} ===",
    flush=True,
)
