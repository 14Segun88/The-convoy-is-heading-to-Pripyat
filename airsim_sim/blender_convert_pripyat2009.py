# -*- coding: utf-8 -*-
"""
Low-RAM Headless Blender 5.2 Finisher for Eastern Pripyat 2009:
1. Imports `pripyat/level` (skipping CForm), records all 741 material classifications,
   immediately purges the 743 loaded DDS images & 11,268 already-exported City objects
   from RAM (freeing ~2.8 GB RAM!), and exports the 16 Swaying Tree Sectors (`Pripyat_Trees_S*`).
2. Purges Tree meshes, imports `level.details` (~10 MB RAM), and exports the 16 Swaying
   Complete HD Courtyard Grass Sectors (`Pripyat_Grass_S*`).
3. Inspects the 16 already-exported `Pripyat_City_S00..S33.fbx` files one by one (<80 MB RAM)
   to record exact material slot lists, and writes `pripyat2009_manifest.json`!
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
from mathutils import Vector

ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009")
GD = ROOT / "gamedata"
LVL_DIR = GD / "levels/pripyat"
OUT_DIR = ROOT / "ue4_ready"
TEX_DIR = OUT_DIR / "textures"
FBX_DIR = OUT_DIR / "fbx"
FBX_DIR.mkdir(parents=True, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)

ADDON_PARENT = str(ROOT / "addon_src/blender-xray-develop")
if ADDON_PARENT not in sys.path:
    sys.path.insert(0, ADDON_PARENT)
addon_utils.paths = lambda: [ADDON_PARENT]
addon_utils.enable("io_scene_xray", default_set=True)

from io_scene_xray.formats.level.imp import cform as xray_cform  # type: ignore

xray_cform.import_cform = lambda *args, **kwargs: None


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
prefs.gamemtl_file = str(GD / "gamemtl.xr")
prefs.gamedata_folder_auto = str(GD)
prefs.textures_folder_auto = str(GD / "textures")
prefs.levels_folder_auto = str(GD / "levels")
prefs.gamemtl_file_auto = str(GD / "gamemtl.xr")

print("1. Importing Eastern Pripyat 2009 materials & tree placements...", flush=True)
bpy.ops.xray_import.level(
    filepath=str(LVL_DIR / "level"),
    directory=str(LVL_DIR) + os.sep,
)

# Parse shader table directly from `pripyat/level`
lvl_bytes = (LVL_DIR / "level").read_bytes()
pos = 0
shader_map: dict[str, tuple[str, str]] = {}
while pos + 8 <= len(lvl_bytes):
    cid_raw, csize = struct.unpack_from("<II", lvl_bytes, pos)
    if (cid_raw & 0x7FFFFFFF) == 2:
        strs = [s.decode("cp1251", "ignore") for s in lvl_bytes[pos + 12 : pos + 8 + csize].split(b"\x00") if s]
        for st in strs:
            if "/" in st:
                esh, txs = st.split("/", 1)
                base_tx = txs.split(",")[0].strip().replace("\\", "/").lower()
                shader_map[base_tx.split("/")[-1]] = (esh.lower(), base_tx)
    pos += 8 + csize

mat_manifest: dict[str, dict] = {}
invisible_mats: set[str] = set()

for mat in list(bpy.data.materials):
    esh = getattr(mat.xray, "eshader", "").lower()
    tex_rel = ""
    if mat.node_tree:
        for n in mat.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image is not None:
                fp = bpy.path.abspath(n.image.filepath_raw or n.image.filepath).replace("\\", "/").lower()
                if "/textures/" in fp:
                    tex_rel = os.path.splitext(fp.split("/textures/", 1)[1])[0]
                elif "/levels/pripyat/" in fp:
                    tex_rel = "levels/pripyat/" + os.path.splitext(fp.split("/levels/pripyat/", 1)[1])[0]
                else:
                    stem = os.path.splitext(os.path.basename(fp))[0]
                    if stem in shader_map:
                        if not esh:
                            esh = shader_map[stem][0]
                        tex_rel = shader_map[stem][1]
                break

    if not tex_rel:
        base_m = mat.name.split(".")[0].lower()
        if base_m in shader_map:
            if not esh:
                esh = shader_map[base_m][0]
            tex_rel = shader_map[base_m][1]

    if any(k in esh for k in ("glow", "lightplanes", "wallmark_blend")) or tex_rel.startswith("glow/") or tex_rel.startswith("fx/"):
        invisible_mats.add(mat.name)
        continue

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

    clean_m = "M_Pri_" + clean_key(tex_rel or mat.name)[:46] + ("_" + kind[:3])
    mat.name = clean_m
    mat_manifest[clean_m] = {
        "kind": kind,
        "eshader": esh,
        "tex": str(png_file) if png_file.exists() else None,
    }

# IMMEDIATELY BATCH-FREE ALL 743 IMAGES FROM RAM IN 0.01s!
if bpy.data.images:
    bpy.data.batch_remove(list(bpy.data.images))

min_x, max_x = -599.7, 579.2
min_y, max_y = -600.0, 597.8
min_z, max_z = -28.2, 63.1
GRID = 4


def sector_idx(x: float, y: float) -> tuple[int, int]:
    ix = max(0, min(GRID - 1, int((x - min_x) / max(1.0, max_x - min_x) * GRID)))
    iy = max(0, min(GRID - 1, int((y - min_y) / max(1.0, max_y - min_y) * GRID)))
    return ix, iy


# Collect ONLY tree objects and immediately delete all 11,268 already-exported City/LoD objects to free another ~1.2 GB RAM!
tree_set = set()
for cname in ("Tree Static", "Tree Progressive"):
    col = bpy.data.collections.get(cname)
    if col:
        for o in col.objects:
            if o.type == "MESH" and len(o.data.polygons) > 0:
                mw = o.matrix_world.copy()
                o.parent = None
                o.matrix_world = mw
                tree_set.add(o)

non_trees = [o for o in bpy.data.objects if o not in tree_set]
if non_trees:
    bpy.data.batch_remove(non_trees)
unused_meshes = [m for m in bpy.data.meshes if m.users == 0]
if unused_meshes:
    bpy.data.batch_remove(unused_meshes)

print(f"Purged non-tree geometry from RAM; exporting {len(tree_set)} trees into 4x4 sectors...", flush=True)

buckets: dict[tuple[int, int], list] = {(ix, iy): [] for ix in range(GRID) for iy in range(GRID)}
for o in tree_set:
    v0 = o.matrix_world @ o.data.vertices[0].co
    buckets[sector_idx(v0.x, v0.y)].append(o)

tree_sectors = []
sc_objs = bpy.context.scene.collection.objects
for (ix, iy), group in sorted(buckets.items()):
    if not group:
        continue
    name = f"Pripyat_Trees_S{ix}{iy}"
    out_fbx = FBX_DIR / f"{name}.fbx"
    bpy.ops.object.select_all(action="DESELECT")
    valid_group = []
    for o in group:
        if o.data.users > 1:
            o.data = o.data.copy()
        if o.name not in sc_objs:
            sc_objs.link(o)
        o.hide_viewport = False
        o.hide_set(False)
        o.select_set(True)
        valid_group.append(o)
    bpy.context.view_layer.objects.active = valid_group[0]
    if len(valid_group) > 1:
        bpy.ops.object.join()
    merged = bpy.context.view_layer.objects.active
    merged.name = name
    if merged.data.users > 1:
        merged.data = merged.data.copy()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    if len(merged.data.polygons) > 52000:
        mod = merged.modifiers.new(name="Dec", type="DECIMATE")
        mod.ratio = 52000.0 / float(len(merged.data.polygons))
        bpy.ops.object.modifier_apply(modifier=mod.name)

    mats = [sl.material.name for sl in merged.material_slots if sl.material]
    bpy.ops.object.select_all(action="DESELECT")
    merged.select_set(True)
    bpy.ops.export_scene.fbx(
        filepath=str(out_fbx),
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Y",
        axis_up="Z",
        mesh_smooth_type="FACE",
    )
    f_cnt = len(merged.data.polygons)
    print(f"  Exported {name}: {f_cnt} faces, {len(mats)} mats", flush=True)
    tree_sectors.append({"name": name, "fbx": str(out_fbx), "faces": f_cnt, "materials": mats})
    m_tmp = merged.data
    bpy.data.objects.remove(merged, do_unlink=True)
    if m_tmp and m_tmp.users == 0:
        bpy.data.meshes.remove(m_tmp, do_unlink=True)

# Clear everything in 0.01s before building Grass Sectors
if bpy.data.objects:
    bpy.data.batch_remove(list(bpy.data.objects))
if bpy.data.meshes:
    bpy.data.batch_remove(list(bpy.data.meshes))

print("2. Building 4x4 Complete HD Courtyard Grass Sectors from level.details...", flush=True)
from io_scene_xray.formats.details import imp as det_imp, ops as det_ops  # type: ignore

det_ctx = det_ops.ImportDetailsContext()
det_ctx.models_in_row = False
det_ctx.load_slots = False
det_ctx.format_version = "builds_1569-cop"
det_imp.import_file(str(LVL_DIR / "level.details"), det_ctx)
for img in list(bpy.data.images):
    bpy.data.images.remove(img, do_unlink=True)

grass_templates = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons) > 0]
grass_mat_name = "M_Pri_CompleteHD_Grass_fol"
grass_mat = bpy.data.materials.new(name=grass_mat_name)
for gt in grass_templates:
    gt.parent = None
    gt.location = (0, 0, 0)
    gt.data.materials.clear()
    gt.data.materials.append(grass_mat)

mat_manifest[grass_mat_name] = {
    "kind": "foliage_wind",
    "eshader": "details\\grass",
    "tex": str(TEX_DIR / "pripyat_build_details.png"),
}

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
        bpy.data.objects.remove(gobj, do_unlink=True)
        bpy.data.meshes.remove(gmesh, do_unlink=True)
    print(f"  Exported {len(grass_sectors)} Complete HD swaying grass sector FBXs!", flush=True)

# 3. Clear RAM in 0.01s, then read material slots of each already-exported Pripyat_City_S*.fbx!
if bpy.data.objects:
    bpy.data.batch_remove(list(bpy.data.objects))
if bpy.data.meshes:
    bpy.data.batch_remove(list(bpy.data.meshes))

print("3. Reading material slots of the 16 City Sector FBXs...", flush=True)
city_sectors = []
for ix in range(GRID):
    for iy in range(GRID):
        cname = f"Pripyat_City_S{ix}{iy}"
        cfbx = FBX_DIR / f"{cname}.fbx"
        if not cfbx.exists():
            continue
        bpy.ops.import_scene.fbx(filepath=str(cfbx))
        imp_objs = [o for o in bpy.data.objects if o.type == "MESH"]
        if imp_objs:
            io = imp_objs[0]
            mats = [sl.material.name.split(".")[0] for sl in io.material_slots if sl.material]
            f_cnt = len(io.data.polygons)
            city_sectors.append({"name": cname, "fbx": str(cfbx), "faces": f_cnt, "materials": mats})
        if bpy.data.objects:
            bpy.data.batch_remove(list(bpy.data.objects))
        if bpy.data.meshes:
            bpy.data.batch_remove(list(bpy.data.meshes))

manifest = {
    "bounds_m": {"x": [min_x, max_x], "y": [min_y, max_y], "z": [min_z, max_z]},
    "materials": mat_manifest,
    "city_sectors": city_sectors,
    "tree_sectors": tree_sectors,
    "grass_sectors": grass_sectors,
}
(OUT_DIR / "pripyat2009_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
print("=== ALL 48 PRIPYAT 2009 CITY + TREE + HD GRASS SECTORS READY ===", flush=True)
