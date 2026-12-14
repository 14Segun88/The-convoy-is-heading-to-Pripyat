# -*- coding: utf-8 -*-
"""
Vectorized Blender 5.2 Slicer for KBO "Yubileyny" (Dom Byta / Service Center) in Eastern Pripyat:
1. Surgically extracts all ~95,500 building polygons of Dom Byta (`X in [-91.5, -36.8]`,
   `Y in [71.0, 120.0]`, keeping `terrain` & ground asphalt intact in `Pripyat_City_S12` & `S22`!).
2. Splits Dom Byta into a Two-Tier Battlefield: Bad Company 2 Destructible Assembly:
   - Tier 1 (Variant 1 — FPV Drone Precision Breaching):
     Up to 48 outer facade, corrugated aluminum (`mtl_gofra_1_color`), glass-block, and window
     panels across 6 floors x 8 perimeter bays (`DB_Facade_F{1..6}_B{0..7}.fbx`), centered at
     each panel's true 3D centroid for PhysX rigid-body shattering!
   - Tier 2 (Variant 2 — Heavy Artillery Total Building Collapse):
     Up to 25 structural reinforced-concrete core, column, staircase, floor-slab quadrants
     (6 vertical floors x 4 quadrants `Q0..Q3` + Rooftop Antenna Tower `DB_Core_RoofAntenna.fbx`),
     allowing open interior drone flight while standing AND full progressive pancake collapse
     into a mountain of concrete ruins under heavy artillery!
"""

import json
import math
import os
import bmesh
import bpy
import numpy as np
from mathutils import Vector

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
FBX_DIR = os.path.join(READY_DIR, "fbx")
DB_OUT_DIR = os.path.join(READY_DIR, "dom_byta")
os.makedirs(DB_OUT_DIR, exist_ok=True)

# Exact verified Dom Byta 3D footprint in Blender world meters (surrounded by open streets on all 4 sides!)
X_MIN, X_MAX = -91.5, -36.8
Y_MIN, Y_MAX = 71.0, 120.0
Z_GROUND_CUT = -8.25  # Keep flat plaza pavement/curbs below -8.25m intact in city sector!

X_MID = 0.5 * (X_MIN + X_MAX)  # -64.15
Y_MID = 0.5 * (Y_MIN + Y_MAX)  # +95.50

# 6 architectural floor Z bands from ground (-8.25m) to 6th floor roof (+18.2m), plus rooftop penthouse/antenna (>18.2m)
FLOOR_Z_EDGES = [-8.25, -3.80, 0.50, 4.80, 9.20, 13.60, 18.20]

FACADE_KEYWORDS = (
    "mtl_gofra",
    "wind_",
    "glass_blocks",
    "glas_",
    "wood_white_painted",
    "wall_house_white",
    "sign_",
    "briks_br",
    "mtl_fence",
    "mtl_girder",
)


def _clean_mat_names(obj):
    for slot in obj.material_slots:
        if slot.material and "." in slot.material.name:
            base_n = slot.material.name.split(".")[0]
            existing = bpy.data.materials.get(base_n)
            if existing:
                slot.material = existing
            else:
                slot.material.name = base_n


def _extract_submesh_and_export(bm_src, face_indices, mat_list, out_name, out_fbx_path):
    """Creates a clean mesh from selected face indices of bm_src, centers pivot at 3D bbox center, exports FBX."""
    bm_new = bmesh.new()
    vert_map = {}
    used_orig_mats = {}
    new_mats = []

    bm_src.faces.ensure_lookup_table()
    for fi in face_indices:
        f = bm_src.faces[fi]
        orig_mi = f.material_index
        if orig_mi not in used_orig_mats:
            used_orig_mats[orig_mi] = len(new_mats)
            new_mats.append(mat_list[orig_mi] if orig_mi < len(mat_list) else None)
        new_verts = []
        for v in f.verts:
            nv = vert_map.get(v.index)
            if nv is None:
                nv = bm_new.verts.new(v.co)
                vert_map[v.index] = nv
            new_verts.append(nv)
        try:
            nf = bm_new.faces.new(new_verts)
            nf.material_index = used_orig_mats[orig_mi]
            nf.smooth = f.smooth
        except ValueError:
            continue

    # Copy UV layer!
    uv_src = bm_src.loops.layers.uv.active
    if uv_src:
        uv_dst = bm_new.loops.layers.uv.new(uv_src.name)
        bm_new.faces.ensure_lookup_table()
        # Map via vertex coordinates per face order
        valid_f_idx = 0
        for fi in face_indices:
            f_old = bm_src.faces[fi]
            if valid_f_idx >= len(bm_new.faces):
                break
            f_new = bm_new.faces[valid_f_idx]
            if len(f_new.loops) == len(f_old.loops):
                for l_old, l_new in zip(f_old.loops, f_new.loops):
                    l_new[uv_dst].uv = l_old[uv_src].uv
                valid_f_idx += 1

    if len(bm_new.faces) == 0:
        bm_new.free()
        return None

    # Compute 3D bounding-box center so rotation/collapse pivots around the chunk's own center!
    coords = np.array([[v.co.x, v.co.y, v.co.z] for v in bm_new.verts], dtype=np.float64)
    bmin = coords.min(axis=0)
    bmax = coords.max(axis=0)
    center = 0.5 * (bmin + bmax)

    for v in bm_new.verts:
        v.co.x -= center[0]
        v.co.y -= center[1]
        v.co.z -= center[2]

    me = bpy.data.meshes.new(out_name)
    bm_new.to_mesh(me)
    bm_new.free()

    mat_names = []
    for m in new_mats:
        me.materials.append(m)
        mat_names.append(m.name.split(".")[0] if m else "DefaultMaterial")

    obj = bpy.data.objects.new(out_name, me)
    bpy.context.collection.objects.link(obj)
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    bpy.ops.export_scene.fbx(
        filepath=out_fbx_path,
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="OFF",
        path_mode="STRIP",
    )
    poly_cnt = len(me.polygons)
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.meshes.remove(me)

    return {
        "name": out_name,
        "fbx": out_fbx_path.replace("\\", "/"),
        "center_blender_m": [round(float(center[0]), 4), round(float(center[1]), 4), round(float(center[2]), 4)],
        "bbox_size_m": [round(float(bmax[0] - bmin[0]), 3), round(float(bmax[1] - bmin[1]), 3), round(float(bmax[2] - bmin[2]), 3)],
        "materials": mat_names,
        "faces": poly_cnt,
    }


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)

    extracted_objects = []
    modified_sectors = []

    for sec_name in ["Pripyat_City_S12", "Pripyat_City_S22"]:
        src_fbx = os.path.join(FBX_DIR, f"{sec_name}.fbx")
        bpy.ops.object.select_all(action="DESELECT")
        bpy.ops.import_scene.fbx(filepath=src_fbx)
        imp_objs = [o for o in bpy.context.selected_objects if o.type == "MESH"]
        bpy.context.view_layer.objects.active = imp_objs[0]
        if len(imp_objs) > 1:
            bpy.ops.object.join()
        sec_obj = bpy.context.view_layer.objects.active
        sec_obj.name = sec_name
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        _clean_mat_names(sec_obj)

        me = sec_obj.data
        n = len(me.polygons)
        c_loc = np.empty(n * 3, dtype=np.float32)
        me.polygons.foreach_get("center", c_loc)
        c_loc = c_loc.reshape(-1, 3)

        m_idx = np.empty(n, dtype=np.int32)
        me.polygons.foreach_get("material_index", m_idx)
        mat_objs = [slot.material for slot in sec_obj.material_slots]
        mat_names_low = [(m.name.split(".")[0].lower() if m else "") for m in mat_objs]
        is_ter_arr = np.array(["terrain" in mn for mn in mat_names_low], dtype=bool) if mat_names_low else np.zeros(1, dtype=bool)
        face_is_ter = is_ter_arr[np.clip(m_idx, 0, len(is_ter_arr) - 1)]

        in_dom_byta = (
            (c_loc[:, 0] >= X_MIN)
            & (c_loc[:, 0] <= X_MAX)
            & (c_loc[:, 1] >= Y_MIN)
            & (c_loc[:, 1] <= Y_MAX)
            & (c_loc[:, 2] >= Z_GROUND_CUT)
            & (~face_is_ter)
        )
        db_indices = np.nonzero(in_dom_byta)[0]
        print(f"{sec_name}: extracting {len(db_indices)} Dom Byta polys out of {n} total...", flush=True)

        if len(db_indices) > 0:
            # Duplicate Dom Byta faces into a staging mesh for merging S12 + S22
            bm = bmesh.new()
            bm.from_mesh(me)
            bm.faces.ensure_lookup_table()

            # Save extracted copy first if primary S12/S22
            bm_db = bm.copy()
            bm_db.faces.ensure_lookup_table()
            non_db = [bm_db.faces[i] for i in np.nonzero(~in_dom_byta)[0]]
            bmesh.ops.delete(bm_db, geom=non_db, context="FACES")
            db_me = bpy.data.meshes.new(f"{sec_name}_DBPart")
            bm_db.to_mesh(db_me)
            bm_db.free()
            for m in mat_objs:
                db_me.materials.append(m)
            db_part_obj = bpy.data.objects.new(f"{sec_name}_DBPart", db_me)
            bpy.context.collection.objects.link(db_part_obj)
            extracted_objects.append(db_part_obj)

            # Delete Dom Byta faces from city sector and export clean `*_NoDomByta.fbx`!
            to_del = [bm.faces[i] for i in db_indices]
            bmesh.ops.delete(bm, geom=to_del, context="FACES")
            bm.to_mesh(me)
            bm.free()

            out_sec_fbx = os.path.join(DB_OUT_DIR, f"{sec_name}_NoDomByta.fbx")
            bpy.ops.object.select_all(action="DESELECT")
            sec_obj.select_set(True)
            bpy.context.view_layer.objects.active = sec_obj
            bpy.ops.export_scene.fbx(
                filepath=out_sec_fbx,
                use_selection=True,
                apply_scale_options="FBX_SCALE_ALL",
                axis_forward="-Z",
                axis_up="Y",
                use_mesh_modifiers=False,
                mesh_smooth_type="OFF",
                path_mode="STRIP",
            )
            modified_sectors.append({
                "orig_sector": sec_name,
                "fbx": out_sec_fbx.replace("\\", "/"),
                "materials": [m.name.split(".")[0] if m else "DefaultMaterial" for m in mat_objs],
                "remaining_faces": len(me.polygons),
            })

        bpy.data.objects.remove(sec_obj, do_unlink=True)
        bpy.data.meshes.remove(me)

    # Join S12_DBPart + S22_DBPart into one complete 95,559-poly Dom Byta master mesh!
    bpy.ops.object.select_all(action="DESELECT")
    for o in extracted_objects:
        o.select_set(True)
    bpy.context.view_layer.objects.active = extracted_objects[0]
    if len(extracted_objects) > 1:
        bpy.ops.object.join()
    db_master = bpy.context.view_layer.objects.active
    _clean_mat_names(db_master)

    me_db = db_master.data
    n_db = len(me_db.polygons)
    centers = np.empty(n_db * 3, dtype=np.float32)
    me_db.polygons.foreach_get("center", centers)
    centers = centers.reshape(-1, 3)

    normals = np.empty(n_db * 3, dtype=np.float32)
    me_db.polygons.foreach_get("normal", normals)
    normals = normals.reshape(-1, 3)

    m_idx = np.empty(n_db, dtype=np.int32)
    me_db.polygons.foreach_get("material_index", m_idx)
    mat_list = [slot.material for slot in db_master.material_slots]
    mat_low = [(m.name.split(".")[0].lower() if m else "") for m in mat_list]

    is_facade_mat = np.array([any(k in mn for k in FACADE_KEYWORDS) for mn in mat_low], dtype=bool)
    face_fac_mat = is_facade_mat[np.clip(m_idx, 0, len(is_facade_mat) - 1)]

    # Outer 5.2m perimeter ring on Floors 1..6 (`z <= 18.2m`) with mostly horizontal normal or facade/window material!
    near_west = centers[:, 0] < (X_MIN + 6.2)
    near_east = centers[:, 0] > (X_MAX - 6.2)
    near_south = centers[:, 1] < (Y_MIN + 6.2)
    near_north = centers[:, 1] > (Y_MAX - 6.2)
    on_perim = (near_west | near_east | near_south | near_north) & (centers[:, 2] <= FLOOR_Z_EDGES[-1])
    mostly_vert = np.abs(normals[:, 2]) < 0.55

    is_tier1_facade = on_perim & (face_fac_mat | mostly_vert)

    bm_master = bmesh.new()
    bm_master.from_mesh(me_db)
    bm_master.faces.ensure_lookup_table()

    # Assign 8 perimeter azimuth bays around building center `(X_MID, Y_MID)`!
    angles = np.arctan2(centers[:, 1] - Y_MID, centers[:, 0] - X_MID)  # [-pi, pi]
    bay_8 = np.clip(((angles + math.pi) / (2.0 * math.pi) * 8.0).astype(np.int32), 0, 7)

    facade_chunks = []
    core_chunks = []

    # 1. Export Tier 1: 6 Floors x 8 Perimeter Bays = up to 48 Drone-Destructible Facade & Window Modules!
    for fl in range(6):
        zlo, zhi = FLOOR_Z_EDGES[fl], FLOOR_Z_EDGES[fl + 1]
        in_z = (centers[:, 2] >= zlo) & (centers[:, 2] < zhi) if fl < 5 else (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi)
        for bay in range(8):
            f_mask = is_tier1_facade & in_z & (bay_8 == bay)
            f_idxs = np.nonzero(f_mask)[0]
            if len(f_idxs) < 8:
                # Merge tiny stray faces into structural core so every chunk is substantial!
                is_tier1_facade[f_idxs] = False
                continue
            cname = f"DB_Facade_F{fl + 1}_B{bay}"
            cfbx = os.path.join(DB_OUT_DIR, f"{cname}.fbx")
            info = _extract_submesh_and_export(bm_master, f_idxs, mat_list, cname, cfbx)
            if info:
                info["floor"] = fl + 1
                info["bay"] = bay
                info["tier"] = "facade"
                facade_chunks.append(info)

    # 2. Export Tier 2: Structural Core, Columns, Stairs & Floor Slabs (6 Floors x 4 Quadrants + Rooftop Antenna)!
    is_core = ~is_tier1_facade
    quad_x = (centers[:, 0] >= X_MID).astype(np.int32)
    quad_y = (centers[:, 1] >= Y_MID).astype(np.int32)
    quad_4 = quad_y * 2 + quad_x  # 0=SW, 1=SE, 2=NW, 3=NE

    for fl in range(6):
        zlo, zhi = FLOOR_Z_EDGES[fl], FLOOR_Z_EDGES[fl + 1]
        in_z = (centers[:, 2] >= zlo) & (centers[:, 2] < zhi) if fl < 5 else (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi)
        for q in range(4):
            c_mask = is_core & in_z & (quad_4 == q)
            c_idxs = np.nonzero(c_mask)[0]
            if len(c_idxs) == 0:
                continue
            cname = f"DB_Core_F{fl + 1}_Q{q}"
            cfbx = os.path.join(DB_OUT_DIR, f"{cname}.fbx")
            info = _extract_submesh_and_export(bm_master, c_idxs, mat_list, cname, cfbx)
            if info:
                info["floor"] = fl + 1
                info["quadrant"] = q
                info["tier"] = "core"
                core_chunks.append(info)

    # Rooftop Penthouse & Monolith Psy-Antenna (`z > 18.20m`)!
    roof_idxs = np.nonzero(centers[:, 2] > FLOOR_Z_EDGES[-1])[0]
    if len(roof_idxs) > 0:
        rname = "DB_Core_F7_RoofAntenna"
        rfbx = os.path.join(DB_OUT_DIR, f"{rname}.fbx")
        rinfo = _extract_submesh_and_export(bm_master, roof_idxs, mat_list, rname, rfbx)
        if rinfo:
            rinfo["floor"] = 7
            rinfo["quadrant"] = 0
            rinfo["tier"] = "roof"
            core_chunks.append(rinfo)

    bm_master.free()

    manifest_out = {
        "building_name": "KBO_Yubileyny_Dom_Byta",
        "center_blender_m": [round(X_MID, 3), round(Y_MID, 3), round(Z_GROUND_CUT, 3)],
        "footprint_blender_m": {"x": [X_MIN, X_MAX], "y": [Y_MIN, Y_MAX], "z_ground": Z_GROUND_CUT},
        "modified_city_sectors": modified_sectors,
        "facade_chunks": facade_chunks,
        "core_chunks": core_chunks,
    }
    manifest_path = os.path.join(DB_OUT_DIR, "dom_byta_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest_out, f, indent=2)

    print(
        f"DOM_BYTA_SLICE_DONE: {len(facade_chunks)} drone facade chunks "
        f"({sum(x['faces'] for x in facade_chunks)} faces) + "
        f"{len(core_chunks)} artillery structural sections "
        f"({sum(x['faces'] for x in core_chunks)} faces)!",
        flush=True,
    )


if __name__ == "__main__":
    main()
