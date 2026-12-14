# -*- coding: utf-8 -*-
"""
Surgically extracts the remaining floating rooftop elements over KBO "Yubileyny" (Dom Byta)
that X-Ray's sector compiler stored in adjacent/foliage sectors:
  1. `Pripyat_City_S23` -> `Pripyat_City_S23_NoDomByta.fbx` + `DB_Roof_Smola_S23.fbx` (14-face tar roof at Z=25.1m)
  2. `Pripyat_City_S10` -> `Pripyat_City_S10_NoDomByta.fbx` + `DB_Roof_Decal_S10.fbx` (12-face roof moss decal at Z=20.9m)
  3. `Pripyat_Trees_S12` -> `Pripyat_Trees_S12_NoDomByta.fbx` +
       - `DB_Roof_Tree_West.fbx` (rooftop tree at X~=-83, Y~=86, Z=24.55..29.71m)
       - `DB_Roof_Bush_East.fbx` (rooftop bush/sapling at X~=-46.8, Y~=74.1, Z=21.05..28.89m)
All courtyard/street trees (`Z < 15m` or outside Dom Byta roof) remain 100% untouched in `Pripyat_Trees_S12_NoDomByta`!
"""

import json
import os
import bmesh
import bpy
import numpy as np

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
FBX_DIR = os.path.join(READY_DIR, "fbx")
DB_DIR = os.path.join(READY_DIR, "dom_byta")
MANIFEST_PATH = os.path.join(DB_DIR, "dom_byta_manifest.json")

X_MIN, X_MAX = -91.5, -36.8
Y_MIN, Y_MAX = 71.0, 120.0


def _clean_mats(obj):
    for sl in obj.material_slots:
        if sl.material and "." in sl.material.name:
            bn = sl.material.name.split(".")[0]
            sl.material = bpy.data.materials.get(bn) or sl.material
            sl.material.name = bn


def _export_fbx_obj(obj, out_path):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.fbx(
        filepath=out_path,
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="OFF",
        path_mode="STRIP",
    )


def _extract_centered_piece(bm_src, face_indices, mat_list, out_name, tier_name, quad_idx=0):
    if len(face_indices) == 0:
        return None
    bm_n = bmesh.new()
    vmap = {}
    umap = {}
    nmats = []
    bm_src.faces.ensure_lookup_table()
    for fi in face_indices:
        f = bm_src.faces[fi]
        omi = f.material_index
        if omi not in umap:
            umap[omi] = len(nmats)
            nmats.append(mat_list[omi] if omi < len(mat_list) else None)
        nvs = []
        for v in f.verts:
            nv = vmap.get(v.index)
            if nv is None:
                nv = bm_n.verts.new(v.co)
                vmap[v.index] = nv
            nvs.append(nv)
        try:
            nf = bm_n.faces.new(nvs)
            nf.material_index = umap[omi]
            nf.smooth = f.smooth
        except ValueError:
            continue

    uv_s = bm_src.loops.layers.uv.active
    if uv_s:
        uv_d = bm_n.loops.layers.uv.new(uv_s.name)
        bm_n.faces.ensure_lookup_table()
        vi = 0
        for fi in face_indices:
            fo = bm_src.faces[fi]
            if vi >= len(bm_n.faces):
                break
            fn = bm_n.faces[vi]
            if len(fn.loops) == len(fo.loops):
                for lo, ln in zip(fo.loops, fn.loops):
                    ln[uv_d].uv = lo[uv_s].uv
                vi += 1

    coords = np.array([[v.co.x, v.co.y, v.co.z] for v in bm_n.verts], dtype=np.float64)
    ctr = 0.5 * (coords.min(axis=0) + coords.max(axis=0))
    for v in bm_n.verts:
        v.co.x -= ctr[0]
        v.co.y -= ctr[1]
        v.co.z -= ctr[2]

    m_out = bpy.data.meshes.new(out_name)
    bm_n.to_mesh(m_out)
    bm_n.free()

    mnames = []
    for m in nmats:
        m_out.materials.append(m)
        mnames.append(m.name.split(".")[0] if m else "DefaultMaterial")

    o_out = bpy.data.objects.new(out_name, m_out)
    bpy.context.collection.objects.link(o_out)
    out_fbx = os.path.join(DB_DIR, f"{out_name}.fbx")
    _export_fbx_obj(o_out, out_fbx)
    fcnt = len(m_out.polygons)
    bpy.data.objects.remove(o_out, do_unlink=True)
    bpy.data.meshes.remove(m_out)

    return {
        "name": out_name,
        "fbx": out_fbx.replace("\\", "/"),
        "center_blender_m": [round(float(ctr[0]), 4), round(float(ctr[1]), 4), round(float(ctr[2]), 4)],
        "materials": mnames,
        "faces": fcnt,
        "floor": 7,
        "quadrant": quad_idx,
        "tier": tier_name,
    }


def _load_sector(sec_name):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=os.path.join(FBX_DIR, f"{sec_name}.fbx"))
    imp = [o for o in bpy.context.selected_objects if o.type == "MESH"]
    bpy.context.view_layer.objects.active = imp[0]
    if len(imp) > 1:
        bpy.ops.object.join()
    sec_obj = bpy.context.view_layer.objects.active
    sec_obj.name = sec_name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    _clean_mats(sec_obj)
    return sec_obj


def main():
    new_pieces = []
    extra_sectors = []

    # 1. Cut floating roof slab from Pripyat_City_S23 AND rooftop moss decal from Pripyat_City_S10
    for sec_name, piece_name in [("Pripyat_City_S23", "DB_Roof_Smola_S23"), ("Pripyat_City_S10", "DB_Roof_Decal_S10")]:
        sec_obj = _load_sector(sec_name)
        me = sec_obj.data
        n = len(me.polygons)
        c = np.empty(n * 3, dtype=np.float32)
        me.polygons.foreach_get("center", c)
        c = c.reshape(-1, 3)
        mat_list = [sl.material for sl in sec_obj.material_slots]

        in_db = (c[:, 0] >= X_MIN) & (c[:, 0] <= X_MAX) & (c[:, 1] >= Y_MIN) & (c[:, 1] <= Y_MAX) & (c[:, 2] >= 12.0)
        idxs = np.nonzero(in_db)[0]
        print(f"{sec_name}: cutting {len(idxs)} rooftop faces -> {piece_name}", flush=True)

        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        p_info = _extract_centered_piece(bm, idxs, mat_list, piece_name, "roof_piece", quad_idx=0)
        if p_info:
            new_pieces.append(p_info)

        bmesh.ops.delete(bm, geom=[bm.faces[i] for i in idxs], context="FACES")
        bm.to_mesh(me)
        bm.free()

        out_sec = os.path.join(DB_DIR, f"{sec_name}_NoDomByta.fbx")
        _export_fbx_obj(sec_obj, out_sec)
        extra_sectors.append({
            "orig_sector": sec_name,
            "fbx": out_sec.replace("\\", "/"),
            "materials": [m.name.split(".")[0] if m else "DefaultMaterial" for m in mat_list],
            "remaining_faces": len(me.polygons),
        })

    # 2. Cut the 1 rooftop tree & 1 rooftop bush from Pripyat_Trees_S12 (`Z >= 15.0m` inside Dom Byta footprint)
    sec_obj = _load_sector("Pripyat_Trees_S12")
    me = sec_obj.data
    n = len(me.polygons)
    c = np.empty(n * 3, dtype=np.float32)
    me.polygons.foreach_get("center", c)
    c = c.reshape(-1, 3)
    mat_list = [sl.material for sl in sec_obj.material_slots]

    in_roof_foliage = (c[:, 0] >= X_MIN) & (c[:, 0] <= X_MAX) & (c[:, 1] >= Y_MIN) & (c[:, 1] <= 112.0) & (c[:, 2] >= 20.5)
    west_tree_idxs = np.nonzero(in_roof_foliage & (c[:, 0] < -64.15))[0]
    east_bush_idxs = np.nonzero(in_roof_foliage & (c[:, 0] >= -64.15))[0]
    all_fol_idxs = np.nonzero(in_roof_foliage)[0]
    print(f"Pripyat_Trees_S12: cutting west_tree={len(west_tree_idxs)} faces, east_bush={len(east_bush_idxs)} faces", flush=True)

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    p_tree = _extract_centered_piece(bm, west_tree_idxs, mat_list, "DB_Roof_Tree_West", "roof_foliage", quad_idx=2)
    p_bush = _extract_centered_piece(bm, east_bush_idxs, mat_list, "DB_Roof_Bush_East", "roof_foliage", quad_idx=1)
    if p_tree:
        new_pieces.append(p_tree)
    if p_bush:
        new_pieces.append(p_bush)

    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in all_fol_idxs], context="FACES")
    bm.to_mesh(me)
    bm.free()

    out_tree_sec = os.path.join(DB_DIR, "Pripyat_Trees_S12_NoDomByta.fbx")
    _export_fbx_obj(sec_obj, out_tree_sec)
    extra_sectors.append({
        "orig_sector": "Pripyat_Trees_S12",
        "fbx": out_tree_sec.replace("\\", "/"),
        "materials": [m.name.split(".")[0] if m else "DefaultMaterial" for m in mat_list],
        "remaining_faces": len(me.polygons),
    })

    # Update dom_byta_manifest.json idempotently!
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        mf = json.load(f)

    existing_sec_names = {s["orig_sector"] for s in extra_sectors}
    mf["modified_city_sectors"] = [s for s in mf["modified_city_sectors"] if s["orig_sector"] not in existing_sec_names] + extra_sectors

    new_piece_names = {p["name"] for p in new_pieces}
    mf["core_chunks"] = [c for c in mf["core_chunks"] if c["name"] not in new_piece_names] + new_pieces

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(mf, f, indent=2)

    print("SLICE_FLOATING_EXTRAS_OK:", [(p["name"], p["faces"], p["center_blender_m"]) for p in new_pieces], flush=True)


if __name__ == "__main__":
    main()
