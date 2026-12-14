# -*- coding: utf-8 -*-
"""
Unified Single-Pass Blender 5.2 Slicer for ALL THREE Destructible Pripyat Buildings:
  - Preserves Dom Byta's exact cutout (`X in [-91.5, -36.8], Y in [71.0, 120.0]`) directly from original
    `fbx/Pripyat_City_S*.fbx` & `Pripyat_Trees_S*.fbx` in one pass!
  - Cuts Pripyat School #1 (`in_school_h` exact H-footprint, 50/50 across Y=147.0m) including all
    1st-floor interior radiators/sills and ALL rooftop/ledge branches!
  - Cuts Kindergarten "Zolotoy Klyuchik" (`[-114.5..-41.5] x [-110.5..-75.0]`, 50/50 across X=-77.5m)
    including all interior fixtures and ALL rooftop/ledge bushes!
  - Exports each rooftop/ledge bush as its OWN spatially local cluster (`SC_W1_Bush_0`, `SC_W1_Bush_1`, ...)
    with its own local stem pivot so rotating during collapse NEVER creates a 70m lever arm!
"""

from collections import deque
import glob
import json
import math
import os
import bmesh
import bpy
import numpy as np

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
FBX_DIR = os.path.join(READY_DIR, "fbx")
OUT_DIR = os.path.join(READY_DIR, "school_detsad")
os.makedirs(OUT_DIR, exist_ok=True)


def _in_school_h(x, y, margin=0.0):
    in_x = (x >= -4.0 - margin) & (x <= 78.2 + margin)
    in_n = (y >= 109.5 - margin) & (y <= 133.2 + margin)
    in_s = (y >= 161.5 - margin) & (y <= 186.0 + margin)
    in_br = (x >= 30.5 - margin) & (x <= 48.5 + margin) & (y >= 131.0 - margin) & (y <= 163.5 + margin)
    return in_x & (in_n | in_s | in_br)


def _in_detsad(x, y, margin=0.0):
    return (x >= -114.5 - margin) & (x <= -41.5 + margin) & (y >= -110.5 - margin) & (y <= -75.0 + margin)


def _in_dom_byta_city(x, y, z):
    return (x >= -91.5) & (x <= -36.8) & (y >= 71.0) & (y <= 120.0) & (z >= -8.25)


def _in_dom_byta_trees(x, y, z):
    return (x >= -91.5) & (x <= -36.8) & (y >= 71.0) & (y <= 112.0) & (z >= 20.5)


BUILDINGS = [
    {
        "key": "school",
        "prefix": "SC",
        "title": "Pripyat_School_No1",
        "center_xy": (37.0, 147.5),
        "z_ground": 0.85,
        "split_axis": "y",
        "split_val": 147.0,
        "wing1_cond": "lt",
        "floor_edges_w1": [-10.0, 4.2, 8.6, 13.0, 17.8],
        "floor_edges_w2": [-10.0, 4.6, 9.0],
        "roof_z_w1": 17.8,
        "roof_z_w2": 9.0,
    },
    {
        "key": "detsad",
        "prefix": "KD",
        "title": "Pripyat_Kindergarten",
        "center_xy": (-78.0, -93.0),
        "z_ground": 0.65,
        "split_axis": "x",
        "split_val": -77.5,
        "wing1_cond": "ge",
        "floor_edges_w1": [-10.0, 4.2, 8.2],
        "floor_edges_w2": [-10.0, 4.2, 8.2],
        "roof_z_w1": 8.2,
        "roof_z_w2": 8.2,
    },
]

FACADE_KEYWORDS = ("wind_", "glas_", "glass", "briks", "wall_", "wood_", "mtl_", "door_")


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


def _get_islands(bm):
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    vis = [False] * len(bm.faces)
    islands = []
    for f in bm.faces:
        if vis[f.index]:
            continue
        comp = []
        q = deque([f])
        vis[f.index] = True
        while q:
            cur = q.popleft()
            comp.append(cur.index)
            for v in cur.verts:
                for lf in v.link_faces:
                    if not vis[lf.index]:
                        vis[lf.index] = True
                        q.append(lf)
        islands.append(comp)
    return islands


def _extract_submesh(bm_src, face_indices, mat_list, out_name):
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

    if len(bm_n.faces) == 0:
        bm_n.free()
        return None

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
    out_fbx = os.path.join(OUT_DIR, f"{out_name}.fbx")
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
    }


def _cluster_foliage_faces(fc, face_ids, radius_m=9.0):
    """Groups rooftop/ledge foliage faces into spatially compact individual bush clusters (<9m) so each bush rotates around its own stem!"""
    rem = list(face_ids)
    clusters = []
    while rem:
        seed = rem[0]
        sx, sy = fc[seed, 0], fc[seed, 1]
        grp = []
        still = []
        for fi in rem:
            if (fc[fi, 0] - sx) ** 2 + (fc[fi, 1] - sy) ** 2 <= radius_m * radius_m:
                grp.append(fi)
            else:
                still.append(fi)
        # Second pass around cluster centroid
        cx = float(fc[grp, 0].mean())
        cy = float(fc[grp, 1].mean())
        still2 = []
        for fi in still:
            if (fc[fi, 0] - cx) ** 2 + (fc[fi, 1] - cy) ** 2 <= radius_m * radius_m:
                grp.append(fi)
            else:
                still2.append(fi)
        clusters.append(np.array(grp, dtype=np.int32))
        rem = still2
    return clusters


def main():
    # Clean old bush FBX files if any
    for old_f in glob.glob(os.path.join(OUT_DIR, "*_Roof_Foliage.fbx")) + glob.glob(os.path.join(OUT_DIR, "*_Bush_*.fbx")):
        try:
            os.remove(old_f)
        except OSError:
            pass

    bpy.ops.wm.read_factory_settings(use_empty=True)
    staged_city = {"school": [], "detsad": []}
    staged_fol = {"school": [], "detsad": []}
    modified_sectors = []

    all_sec_names = [os.path.splitext(os.path.basename(p))[0] for p in sorted(glob.glob(os.path.join(FBX_DIR, "Pripyat_City_S*.fbx")))]
    all_sec_names += [os.path.splitext(os.path.basename(p))[0] for p in sorted(glob.glob(os.path.join(FBX_DIR, "Pripyat_Trees_S*.fbx")))]

    for sec_name in all_sec_names:
        is_tree = "Trees" in sec_name
        src_fbx = os.path.join(FBX_DIR, f"{sec_name}.fbx")

        bpy.ops.object.select_all(action="DESELECT")
        bpy.ops.import_scene.fbx(filepath=src_fbx)
        imp = [o for o in bpy.context.selected_objects if o.type == "MESH"]
        if not imp:
            continue
        bpy.context.view_layer.objects.active = imp[0]
        if len(imp) > 1:
            bpy.ops.object.join()
        sec_obj = bpy.context.view_layer.objects.active
        sec_obj.name = sec_name
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        _clean_mats(sec_obj)

        me = sec_obj.data
        n = len(me.polygons)
        if n == 0:
            bpy.data.objects.remove(sec_obj, do_unlink=True)
            bpy.data.meshes.remove(me)
            continue

        c = np.empty(n * 3, dtype=np.float32)
        me.polygons.foreach_get("center", c)
        c = c.reshape(-1, 3)

        sec_nrm = np.empty(n * 3, dtype=np.float32)
        me.polygons.foreach_get("normal", sec_nrm)
        sec_nrm = sec_nrm.reshape(-1, 3)

        m_idx = np.empty(n, dtype=np.int32)
        me.polygons.foreach_get("material_index", m_idx)
        mat_objs = [sl.material for sl in sec_obj.material_slots]
        mat_low = [(m.name.split(".")[0].lower() if m else "") for m in mat_objs]
        is_ter = np.array(["terrain" in mn or "water" in mn for mn in mat_low], dtype=bool) if mat_low else np.zeros(1, dtype=bool)
        is_pave = np.array([any(k in mn for k in ("terrain", "water", "grnd_", "asphalt", "bordur")) for mn in mat_low], dtype=bool) if mat_low else np.zeros(1, dtype=bool)
        f_ter = is_ter[np.clip(m_idx, 0, len(is_ter) - 1)]
        f_pave = is_pave[np.clip(m_idx, 0, len(is_pave) - 1)]

        hit_db = _in_dom_byta_trees(c[:, 0], c[:, 1], c[:, 2]) if is_tree else (_in_dom_byta_city(c[:, 0], c[:, 1], c[:, 2]) & (~f_ter))
        hit_sc = _in_school_h(c[:, 0], c[:, 1], margin=(1.8 if is_tree else 0.0)) & (~f_ter)
        hit_kd = _in_detsad(c[:, 0], c[:, 1], margin=(1.4 if is_tree else 0.0)) & (~f_ter)

        if not (np.any(hit_db) or np.any(hit_sc) or np.any(hit_kd)):
            bpy.data.objects.remove(sec_obj, do_unlink=True)
            bpy.data.meshes.remove(me)
            continue

        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        del_mask = hit_db.copy()

        if is_tree:
            islands = _get_islands(bm)
            for bkey, fn_in, z_min_cut in [
                ("school", lambda x, y: _in_school_h(x, y, margin=1.6), 1.35),
                ("detsad", lambda x, y: _in_detsad(x, y, margin=1.0), 2.10),
            ]:
                fol_mask = np.zeros(n, dtype=bool)
                for comp in islands:
                    comp_arr = np.array(comp, dtype=np.int32)
                    cx, cy, _ = c[comp_arr].mean(axis=0)
                    if bool(fn_in(np.array([cx]), np.array([cy]))[0]):
                        z_min = min(v.co.z for fi in comp for v in bm.faces[fi].verts)
                        if z_min >= z_min_cut:
                            fol_mask[comp_arr] = True
                if np.any(fol_mask):
                    del_mask |= fol_mask
                    bm_cp = bm.copy()
                    bm_cp.faces.ensure_lookup_table()
                    bmesh.ops.delete(bm_cp, geom=[bm_cp.faces[i] for i in np.nonzero(~fol_mask)[0]], context="FACES")
                    f_me = bpy.data.meshes.new(f"{sec_name}_{bkey}_fol")
                    bm_cp.to_mesh(f_me)
                    bm_cp.free()
                    for m in mat_objs:
                        f_me.materials.append(m)
                    f_ob = bpy.data.objects.new(f_me.name, f_me)
                    bpy.context.collection.objects.link(f_ob)
                    staged_fol[bkey].append(f_ob)
                    print(f"{sec_name} -> {bkey} foliage: {int(fol_mask.sum())} faces", flush=True)
        else:
            for bkey, fn_in, zg_b in [
                ("school", lambda x, y: _in_school_h(x, y, margin=0.0), 0.85),
                ("detsad", lambda x, y: _in_detsad(x, y, margin=0.0), 0.65),
            ]:
                # Keep ground pavement/sidewalks/curbs (`f_pave` below zg+1.3m or flat ground quads `sec_nrm[:,2]>0.72` below zg+0.55m) SEALED in the ground sector!
                keep_ground_apron = (f_pave & (c[:, 2] <= zg_b + 1.35)) | ((sec_nrm[:, 2] > 0.72) & (c[:, 2] <= zg_b + 0.55))
                b_mask = fn_in(c[:, 0], c[:, 1]) & (~f_ter) & (~keep_ground_apron) & (c[:, 2] >= -2.5)
                cnt_b = int(b_mask.sum())
                if cnt_b > 0:
                    del_mask |= b_mask
                    bm_cp = bm.copy()
                    bm_cp.faces.ensure_lookup_table()
                    bmesh.ops.delete(bm_cp, geom=[bm_cp.faces[i] for i in np.nonzero(~b_mask)[0]], context="FACES")
                    p_me = bpy.data.meshes.new(f"{sec_name}_{bkey}_part")
                    bm_cp.to_mesh(p_me)
                    bm_cp.free()
                    for m in mat_objs:
                        p_me.materials.append(m)
                    p_ob = bpy.data.objects.new(p_me.name, p_me)
                    bpy.context.collection.objects.link(p_ob)
                    staged_city[bkey].append(p_ob)
                    print(f"{sec_name} -> {bkey} city: {cnt_b} faces", flush=True)

        if np.any(del_mask):
            bm.faces.ensure_lookup_table()
            bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.nonzero(del_mask)[0]], context="FACES")
            bm.to_mesh(me)
            bm.free()

            out_sec_fbx = os.path.join(OUT_DIR, f"{sec_name}_Cut3.fbx")
            _export_fbx_obj(sec_obj, out_sec_fbx)
            modified_sectors.append({
                "orig_sector": sec_name,
                "dest_name": f"{sec_name}_Cut3",
                "is_tree": is_tree,
                "fbx": out_sec_fbx.replace("\\", "/"),
                "materials": [m.name.split(".")[0] if m else "DefaultMaterial" for m in mat_objs],
                "remaining_faces": len(me.polygons),
            })
        else:
            bm.free()

        bpy.data.objects.remove(sec_obj, do_unlink=True)
        bpy.data.meshes.remove(me)

    out_buildings = {}
    for b in BUILDINGS:
        bkey = b["key"]
        pref = b["prefix"]
        parts = staged_city[bkey]
        bpy.ops.object.select_all(action="DESELECT")
        for o in parts:
            o.select_set(True)
        bpy.context.view_layer.objects.active = parts[0]
        if len(parts) > 1:
            bpy.ops.object.join()
        master = bpy.context.view_layer.objects.active
        _clean_mats(master)

        bm = bmesh.new()
        bm.from_mesh(master.data)
        p_co = (0.0, b["split_val"], 0.0) if b["split_axis"] == "y" else (b["split_val"], 0.0, 0.0)
        p_no = (0.0, 1.0, 0.0) if b["split_axis"] == "y" else (1.0, 0.0, 0.0)
        bmesh.ops.bisect_plane(bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces), plane_co=p_co, plane_no=p_no)
        bm.to_mesh(master.data)
        bm.free()

        me_m = master.data
        nf = len(me_m.polygons)
        centers = np.empty(nf * 3, dtype=np.float32)
        me_m.polygons.foreach_get("center", centers)
        centers = centers.reshape(-1, 3)

        normals = np.empty(nf * 3, dtype=np.float32)
        me_m.polygons.foreach_get("normal", normals)
        normals = normals.reshape(-1, 3)

        m_idx = np.empty(nf, dtype=np.int32)
        me_m.polygons.foreach_get("material_index", m_idx)
        mat_list = [sl.material for sl in master.material_slots]
        mat_low = [(m.name.split(".")[0].lower() if m else "") for m in mat_list]
        is_fac_mat = np.array([any(k in mn for k in FACADE_KEYWORDS) for mn in mat_low], dtype=bool)
        f_fac_mat = is_fac_mat[np.clip(m_idx, 0, len(is_fac_mat) - 1)]

        axis_idx = 1 if b["split_axis"] == "y" else 0
        is_w1 = (centers[:, axis_idx] < b["split_val"]) if b["wing1_cond"] == "lt" else (centers[:, axis_idx] >= b["split_val"])

        bm_m = bmesh.new()
        bm_m.from_mesh(me_m)
        bm_m.faces.ensure_lookup_table()

        wings_data = {}
        for w_num, w_mask in [(1, is_w1), (2, ~is_w1)]:
            w_idxs = np.nonzero(w_mask)[0]
            wc = centers[w_idxs]
            wx_mid = float(0.5 * (wc[:, 0].min() + wc[:, 0].max()))
            wy_mid = float(0.5 * (wc[:, 1].min() + wc[:, 1].max()))
            f_edges = b[f"floor_edges_w{w_num}"]
            roof_z = b[f"roof_z_w{w_num}"]

            dist_split = np.abs(centers[:, axis_idx] - b["split_val"])
            mostly_vert = np.abs(normals[:, 2]) < 0.55
            wx0, wx1 = float(wc[:, 0].min()), float(wc[:, 0].max())
            wy0, wy1 = float(wc[:, 1].min()), float(wc[:, 1].max())
            on_outer_box = (
                (centers[:, 0] < wx0 + 4.8)
                | (centers[:, 0] > wx1 - 4.8)
                | (centers[:, 1] < wy0 + 4.8)
                | (centers[:, 1] > wy1 - 4.8)
            )
            is_facade = w_mask & (dist_split > 1.2) & (centers[:, 2] <= roof_z) & mostly_vert & (on_outer_box | f_fac_mat)

            ang = np.arctan2(centers[:, 1] - wy_mid, centers[:, 0] - wx_mid)
            bay_6 = np.clip(((ang + math.pi) / (2.0 * math.pi) * 6.0).astype(np.int32), 0, 5)

            fac_chunks = []
            core_chunks = []
            n_fl = len(f_edges) - 1

            for fl in range(n_fl):
                zlo, zhi = f_edges[fl], f_edges[fl + 1]
                in_z = (centers[:, 2] >= zlo) & (centers[:, 2] < zhi) if fl < n_fl - 1 else (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi)
                for bay in range(6):
                    fm = is_facade & in_z & (bay_6 == bay)
                    f_ids = np.nonzero(fm)[0]
                    if len(f_ids) < 6:
                        is_facade[f_ids] = False
                        continue
                    cname = f"{pref}_W{w_num}_Facade_F{fl+1}_B{bay}"
                    inf = _extract_submesh(bm_m, f_ids, mat_list, cname)
                    if inf:
                        inf.update({"wing": w_num, "floor": fl + 1, "bay": bay, "tier": "facade"})
                        fac_chunks.append(inf)

            is_core = w_mask & (~is_facade) & (centers[:, 2] <= roof_z)
            qx = (centers[:, 0] >= wx_mid).astype(np.int32)
            qy = (centers[:, 1] >= wy_mid).astype(np.int32)
            q4 = qy * 2 + qx
            for fl in range(n_fl):
                zlo, zhi = f_edges[fl], f_edges[fl + 1]
                in_z = (centers[:, 2] >= zlo) & (centers[:, 2] < zhi) if fl < n_fl - 1 else (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi)
                for q in range(4):
                    cm = is_core & in_z & (q4 == q)
                    c_ids = np.nonzero(cm)[0]
                    if len(c_ids) == 0:
                        continue
                    cname = f"{pref}_W{w_num}_Core_F{fl+1}_Q{q}"
                    inf = _extract_submesh(bm_m, c_ids, mat_list, cname)
                    if inf:
                        inf.update({"wing": w_num, "floor": fl + 1, "quadrant": q, "tier": "core"})
                        core_chunks.append(inf)

            is_rf = w_mask & (centers[:, 2] > roof_z)
            for q in range(4):
                rm = is_rf & (q4 == q)
                r_ids = np.nonzero(rm)[0]
                if len(r_ids) == 0:
                    continue
                cname = f"{pref}_W{w_num}_Roof_Q{q}"
                inf = _extract_submesh(bm_m, r_ids, mat_list, cname)
                if inf:
                    inf.update({"wing": w_num, "floor": n_fl + 1, "quadrant": q, "tier": "roof_piece"})
                    core_chunks.append(inf)

            wings_data[str(w_num)] = {
                "center_blender_m": [round(wx_mid, 3), round(wy_mid, 3), round(b["z_ground"], 3)],
                "facade_chunks": fac_chunks,
                "core_chunks": core_chunks,
            }

        bm_m.free()

        # Export each rooftop/ledge bush as its OWN local stem-centered mesh (`SC_W1_Bush_0`, `SC_W1_Bush_1`, ...)
        fol_objs = staged_fol[bkey]
        if fol_objs:
            bpy.ops.object.select_all(action="DESELECT")
            for fo in fol_objs:
                fo.select_set(True)
            bpy.context.view_layer.objects.active = fol_objs[0]
            if len(fol_objs) > 1:
                bpy.ops.object.join()
            f_master = bpy.context.view_layer.objects.active
            _clean_mats(f_master)
            f_me = f_master.data
            fn_cnt = len(f_me.polygons)
            fc = np.empty(fn_cnt * 3, dtype=np.float32)
            f_me.polygons.foreach_get("center", fc)
            fc = fc.reshape(-1, 3)
            f_mats = [sl.material for sl in f_master.material_slots]
            fw1 = (fc[:, axis_idx] < b["split_val"]) if b["wing1_cond"] == "lt" else (fc[:, axis_idx] >= b["split_val"])
            bm_f = bmesh.new()
            bm_f.from_mesh(f_me)
            for w_num, fmask in [(1, fw1), (2, ~fw1)]:
                fids = np.nonzero(fmask)[0]
                if len(fids) > 0:
                    n_fl = len(b[f"floor_edges_w{w_num}"]) - 1
                    bush_clusters = _cluster_foliage_faces(fc, fids, radius_m=9.0)
                    for b_idx, c_fids in enumerate(bush_clusters):
                        cname = f"{pref}_W{w_num}_Bush_{b_idx}"
                        inf = _extract_submesh(bm_f, c_fids, f_mats, cname)
                        if inf:
                            inf.update({"wing": w_num, "floor": n_fl + 1, "quadrant": b_idx, "tier": "roof_foliage"})
                            wings_data[str(w_num)]["core_chunks"].append(inf)
            bm_f.free()

        bx_c, by_c = b["center_xy"]
        out_buildings[bkey] = {
            "key": bkey,
            "prefix": pref,
            "title": b["title"],
            "center_blender_m": [round(bx_c, 3), round(by_c, 3), round(b["z_ground"], 3)],
            "z_ground_m": b["z_ground"],
            "split_axis": b["split_axis"],
            "split_val": b["split_val"],
            "wings": wings_data,
        }
        w1_cnt = len(wings_data["1"]["facade_chunks"]) + len(wings_data["1"]["core_chunks"])
        w2_cnt = len(wings_data["2"]["facade_chunks"]) + len(wings_data["2"]["core_chunks"])
        tot_mod_faces = sum(x["faces"] for w in wings_data.values() for x in (w["facade_chunks"] + w["core_chunks"]) if x["tier"] != "roof_foliage")
        print(f"UNIFIED_SLICED {bkey.upper()}: Wing1={w1_cnt}, Wing2={w2_cnt}, master_faces={nf}, exported_faces={tot_mod_faces}", flush=True)

    manifest = {"modified_sectors": modified_sectors, "buildings": out_buildings}
    mf_path = os.path.join(OUT_DIR, "school_detsad_manifest.json")
    with open(mf_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"UNIFIED_MANIFEST_OK sectors={len(modified_sectors)}", flush=True)


if __name__ == "__main__":
    main()
