# -*- coding: utf-8 -*-
"""
Unified Single-Pass Blender 5.2 Slicer for ALL 13 Destructible Pripyat Landmarks:
  - Preserves exact sector cutouts for the 3 already-assembled buildings in `FlyingExampleMap`:
      1. Dom Byta ("Yubileyny")
      2. Pripyat School #1 (50/50)
      3. Kindergarten "Zolotoy Klyuchik" (50/50)
  - Slices and exports 10 new destructible Pripyat landmarks in one unified pass from pristine `fbx/`:
      * Three 50% / 50% Two-Wing Buildings (`num_wings = 2`):
          4. `prometey`     — Кинотеатр «Прометей» (West Foyer vs East Auditorium across X = 53.0m)
          5. `kafe_pripyat` — Кафе «Припять» (South Stained-Glass Hall vs North Pier/Terrace across Y = 263.0m)
          6. `poliklinika`  — Поликлиника / МСЧ-126 (West Corps vs East Corps across 0.832*X - 0.555*Y = 152.04)
      * Seven 100% Full-Collapse Buildings (`num_wings = 1`):
          7. `knigi`        — Магазин «Книги»
          8. `svetlyachok`  — Магазин «Светлячок»
          9. `univermag`    — «Универмаг»
         10. `himchistka`   — «Химчистка» / Прачечная
         11. `kbo`          — «КБО»
         12. `berizka`      — «Берізка»
         13. `gastronom`    — «Гастроном»
  - Keeps ground sidewalks/curbs/asphalt aprons sealed (`sky_holes = 0`).
  - Uses `rh_grid.npy` + exterior trunk filtering to extract ONLY true rooftop/ledge bushes into
    `<8.5m` local stem-centered clusters (`*_Bush_*`) so zero branches float and street trees stay intact.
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
OUT_DIR = os.path.join(READY_DIR, "pripyat_landmarks")
RH_GRID_PATH = r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch\rh_grid.npy"
os.makedirs(OUT_DIR, exist_ok=True)

RH_GRID = np.load(RH_GRID_PATH)  # (400, 400), X0=-600.0, Y0=-600.0, CELL=3.0


def _rh_at(x, y):
    ix = np.clip(((x - (-600.0)) / 3.0).astype(np.int32), 0, 399)
    iy = np.clip(((y - (-600.0)) / 3.0).astype(np.int32), 0, 399)
    # Max in 3x3 neighborhood to include roof eaves/ledges
    best = RH_GRID[ix, iy].copy()
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            nx = np.clip(ix + dx, 0, 399)
            ny = np.clip(iy + dy, 0, 399)
            best = np.maximum(best, RH_GRID[nx, ny])
    return best


# ==============================================================================
# Existing 3 Buildings (preserved identically in unified `_Cut13` sector meshes!)
# ==============================================================================
def _in_dom_byta_city(x, y, z):
    return (x >= -91.5) & (x <= -36.8) & (y >= 71.0) & (y <= 120.0) & (z >= -8.25)


def _in_dom_byta_trees(x, y, z):
    return (x >= -91.5) & (x <= -36.8) & (y >= 71.0) & (y <= 112.0) & (z >= 20.5)


def _in_school_h(x, y, margin=0.0):
    in_x = (x >= -4.0 - margin) & (x <= 78.2 + margin)
    in_n = (y >= 109.5 - margin) & (y <= 133.2 + margin)
    in_s = (y >= 161.5 - margin) & (y <= 186.0 + margin)
    in_br = (x >= 30.5 - margin) & (x <= 48.5 + margin) & (y >= 131.0 - margin) & (y <= 163.5 + margin)
    return in_x & (in_n | in_s | in_br)


def _in_detsad(x, y, margin=0.0):
    return (x >= -114.5 - margin) & (x <= -41.5 + margin) & (y >= -110.5 - margin) & (y <= -75.0 + margin)


# ==============================================================================
# 10 New Destructible Landmarks Footprints
# ==============================================================================
def _in_prometey(x, y, m=0.0):
    return (x >= -10.5 - m) & (x <= 115.5 + m) & (y >= 337.5 - m) & (y <= 418.5 + m)


def _in_kafe(x, y, m=0.0):
    box = (x >= 249.0 - m) & (x <= 325.5 + m) & (y >= 211.5 - m) & (y <= 325.0 + m)
    excl_park = (x > 296.0 + m) & (y > 268.0 + m)
    return box & (~excl_park)


def _in_poliklinika(x, y, m=0.0):
    u = 0.832 * x - 0.555 * y
    v = 0.555 * x + 0.832 * y
    return (u >= 102.0 - m) & (u <= 190.0 + m) & (v >= 76.0 - m) & (v <= 267.0 + m)


def _in_knigi(x, y, m=0.0):
    box = (x >= 87.5 - m) & (x <= 163.5 + m) & (y >= -223.5 - m) & (y <= -140.5 + m)
    excl_69 = (x >= 130.0 - m) & (y >= -156.5 - m)
    return box & (~excl_69)


def _in_svetlyachok(x, y, m=0.0):
    return (x >= -58.5 - m) & (x <= 13.5 + m) & (y >= -361.5 - m) & (y <= -338.8 + m)


def _in_univermag(x, y, m=0.0):
    u = 0.819 * x - 0.574 * y
    v = 0.574 * x + 0.819 * y
    return (u >= 33.5 - m) & (u <= 82.0 + m) & (v >= -295.5 - m) & (v <= -242.0 + m)


def _in_himchistka(x, y, m=0.0):
    return (x >= -208.0 - m) & (x <= -157.5 + m) & (y >= -379.5 - m) & (y <= -334.5 + m)


def _in_kbo(x, y, m=0.0):
    return (x >= -13.5 - m) & (x <= 31.5 + m) & (y >= 250.5 - m) & (y <= 292.5 + m)


def _in_berizka(x, y, m=0.0):
    box = (x >= 103.5 - m) & (x <= 175.5 + m) & (y >= -76.5 - m) & (y <= -28.5 + m)
    excl_51 = (x >= 153.0 - m) & (y >= -41.0 - m)
    return box & (~excl_51)


def _in_gastronom(x, y, m=0.0):
    return (x >= -211.5 - m) & (x <= -166.5 + m) & (y >= -223.5 - m) & (y <= -175.5 + m)


NEW_BUILDINGS = [
    # --- THREE 50 / 50 BUILDINGS ---
    {
        "key": "prometey",
        "prefix": "PR",
        "title": "Kinoteatr_Prometey",
        "audio_profile": "hall",
        "num_wings": 2,
        "fn": _in_prometey,
        "center_xy": (53.0, 375.0),
        "z_ground": 0.10,
        "roof_max": 16.5,
        "plane_co": (53.0, 375.0, 0.0),
        "plane_no": (1.0, 0.0, 0.0),  # dot < 0 -> Wing 1 (West Foyer), dot >= 0 -> Wing 2 (East Auditorium)
        "floor_edges_w1": [-10.0, 4.8, 9.8],
        "floor_edges_w2": [-10.0, 5.2, 10.4, 15.2],
        "roof_z_w1": 9.8,
        "roof_z_w2": 15.2,
    },
    {
        "key": "kafe_pripyat",
        "prefix": "KP",
        "title": "Kafe_Pripyat",
        "audio_profile": "hall",
        "num_wings": 2,
        "fn": _in_kafe,
        "center_xy": (288.0, 255.0),
        "z_ground": 0.69,
        "roof_max": 16.0,
        "plane_co": (285.0, 263.0, 0.0),
        "plane_no": (0.0, 1.0, 0.0),  # dot < 0 -> Wing 1 (South Stained-Glass Hall), dot >= 0 -> Wing 2 (North Pier)
        "floor_edges_w1": [-10.0, 4.4, 8.6],
        "floor_edges_w2": [-10.0, 4.4, 8.8],
        "roof_z_w1": 8.6,
        "roof_z_w2": 8.8,
    },
    {
        "key": "poliklinika",
        "prefix": "PL",
        "title": "Poliklinika_MSCh126",
        "audio_profile": "hospital",
        "num_wings": 2,
        "fn": _in_poliklinika,
        "center_xy": (216.0, 44.0),
        "z_ground": -0.15,
        "roof_max": 22.0,
        "plane_co": (210.0, 40.865, 0.0),
        "plane_no": (0.83205, -0.55470, 0.0),  # dot < 0 -> Wing 1 (West Corps), dot >= 0 -> Wing 2 (East Corps)
        "floor_edges_w1": [-10.0, 5.8, 12.6, 19.6],
        "floor_edges_w2": [-10.0, 5.8, 12.8, 20.2],
        "roof_z_w1": 19.6,
        "roof_z_w2": 20.2,
    },
    # --- SEVEN 100% FULL-COLLAPSE BUILDINGS ---
    {
        "key": "knigi",
        "prefix": "KN",
        "title": "Magazin_Knigi",
        "audio_profile": "shop",
        "num_wings": 1,
        "fn": _in_knigi,
        "center_xy": (132.0, -182.0),
        "z_ground": -0.12,
        "roof_max": 20.5,
        "floor_edges_w1": [-10.0, 4.2, 8.4, 13.5],
        "roof_z_w1": 13.5,
    },
    {
        "key": "svetlyachok",
        "prefix": "SV",
        "title": "Magazin_Svetlyachok",
        "audio_profile": "shop",
        "num_wings": 1,
        "fn": _in_svetlyachok,
        "center_xy": (-36.0, -350.0),
        "z_ground": -0.37,
        "roof_max": 7.2,
        "floor_edges_w1": [-10.0, 3.1, 5.8],
        "roof_z_w1": 5.8,
    },
    {
        "key": "univermag",
        "prefix": "UN",
        "title": "Univermag",
        "audio_profile": "shop",
        "num_wings": 1,
        "fn": _in_univermag,
        "center_xy": (-110.0, -253.0),
        "z_ground": 0.50,
        "roof_max": 8.0,
        "floor_edges_w1": [-10.0, 3.8, 6.4],
        "roof_z_w1": 6.4,
    },
    {
        "key": "himchistka",
        "prefix": "HM",
        "title": "Himchistka_Prachechnaya",
        "audio_profile": "shop",
        "num_wings": 1,
        "fn": _in_himchistka,
        "center_xy": (-182.0, -358.0),
        "z_ground": 0.61,
        "roof_max": 12.0,
        "floor_edges_w1": [-10.0, 4.2, 7.6, 10.2],
        "roof_z_w1": 10.2,
    },
    {
        "key": "kbo",
        "prefix": "KB",
        "title": "Pavilon_KBO",
        "audio_profile": "shop",
        "num_wings": 1,
        "fn": _in_kbo,
        "center_xy": (9.0, 272.0),
        "z_ground": 0.78,
        "roof_max": 12.5,
        "floor_edges_w1": [-10.0, 4.4, 7.8, 10.4],
        "roof_z_w1": 10.4,
    },
    {
        "key": "berizka",
        "prefix": "BR",
        "title": "Magazin_Berizka",
        "audio_profile": "shop",
        "num_wings": 1,
        "fn": _in_berizka,
        "center_xy": (136.0, -54.0),
        "z_ground": -0.07,
        "roof_max": 9.0,
        "floor_edges_w1": [-10.0, 3.8, 7.0],
        "roof_z_w1": 7.0,
    },
    {
        "key": "gastronom",
        "prefix": "GS",
        "title": "Magazin_Gastronom",
        "audio_profile": "shop",
        "num_wings": 1,
        "fn": _in_gastronom,
        "center_xy": (-189.0, -199.0),
        "z_ground": -0.32,
        "roof_max": 7.8,
        "floor_edges_w1": [-10.0, 3.4, 6.1],
        "roof_z_w1": 6.1,
    },
]

FACADE_KEYWORDS = ("wind_", "glas_", "glass", "vitrin", "briks", "wall_", "wood_", "mtl_", "door_")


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


def _cluster_foliage_faces(fc, face_ids, radius_m=8.0):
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


def _wing_dot(centers_xyz, b):
    pco = b["plane_co"]
    pno = b["plane_no"]
    return (
        (centers_xyz[:, 0] - pco[0]) * pno[0]
        + (centers_xyz[:, 1] - pco[1]) * pno[1]
        + (centers_xyz[:, 2] - pco[2]) * pno[2]
    )


def main():
    for old_f in glob.glob(os.path.join(OUT_DIR, "*.fbx")):
        try:
            os.remove(old_f)
        except OSError:
            pass

    bpy.ops.wm.read_factory_settings(use_empty=True)
    staged_city = {b["key"]: [] for b in NEW_BUILDINGS}
    staged_fol = {b["key"]: [] for b in NEW_BUILDINGS}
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

        # Quick sector skip check across ALL 13 buildings
        any_prev = (
            (_in_dom_byta_trees(c[:, 0], c[:, 1], c[:, 2]) if is_tree else (_in_dom_byta_city(c[:, 0], c[:, 1], c[:, 2]) & (~f_ter)))
            | (_in_school_h(c[:, 0], c[:, 1], margin=(1.8 if is_tree else 0.0)) & (~f_ter))
            | (_in_detsad(c[:, 0], c[:, 1], margin=(1.4 if is_tree else 0.0)) & (~f_ter))
        )
        any_new = np.zeros(n, dtype=bool)
        for b in NEW_BUILDINGS:
            any_new |= b["fn"](c[:, 0], c[:, 1], 0.8 if is_tree else 0.0) & (~f_ter)

        if not (np.any(any_prev) or np.any(any_new)):
            bpy.data.objects.remove(sec_obj, do_unlink=True)
            bpy.data.meshes.remove(me)
            continue

        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        del_mask = np.zeros(n, dtype=bool)

        if is_tree:
            # 1) Preserve exact DomByta + School + Detsad tree cutouts
            del_mask |= _in_dom_byta_trees(c[:, 0], c[:, 1], c[:, 2])
            islands = _get_islands(bm)
            island_stats = []
            ext_ground_trunks = []  # (cx, cy) of street/park trees rooted on ground outside buildings!
            for comp in islands:
                comp_arr = np.array(comp, dtype=np.int32)
                cx, cy, _ = c[comp_arr].mean(axis=0)
                zs = [v.co.z for fi in comp for v in bm.faces[fi].verts]
                z_min, z_max = min(zs), max(zs)
                rh_loc = float(_rh_at(np.array([cx]), np.array([cy]))[0])
                island_stats.append((comp_arr, cx, cy, z_min, z_max, rh_loc))
                if z_min < 1.25 and rh_loc < 4.5:
                    ext_ground_trunks.append((cx, cy))

                # School & Detsad exact preservation
                if bool(_in_school_h(np.array([cx]), np.array([cy]), margin=1.6)[0]) and z_min >= 1.35:
                    del_mask[comp_arr] = True
                elif bool(_in_detsad(np.array([cx]), np.array([cy]), margin=1.0)[0]) and z_min >= 2.10:
                    del_mask[comp_arr] = True

            # 2) Extract rooftop/ledge bushes on all 10 new buildings
            ext_arr = np.array(ext_ground_trunks, dtype=np.float32) if ext_ground_trunks else np.zeros((0, 2), dtype=np.float32)
            for b in NEW_BUILDINGS:
                bkey = b["key"]
                zg = b["z_ground"]
                rmax = b["roof_max"]
                fol_mask = np.zeros(n, dtype=bool)
                for comp_arr, cx, cy, z_min, z_max, rh_loc in island_stats:
                    if not bool(b["fn"](np.array([cx]), np.array([cy]), 0.4)[0]):
                        continue
                    # Must sit above ground (z_min >= zg + 0.95m), over actual building roof/ledge (rh_loc >= 3.0m),
                    # and below roof_max + 2.8m!
                    if z_min < zg + 0.95 or rh_loc < 3.0 or z_min > rmax + 2.8:
                        continue
                    # Protect overhanging upper leaf cards of street trees standing on pavement right next to building
                    if len(ext_arr) > 0:
                        d2 = (ext_arr[:, 0] - cx) ** 2 + (ext_arr[:, 1] - cy) ** 2
                        if float(d2.min()) <= 3.6 * 3.6 and len(comp_arr) <= 12:
                            continue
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
            # 1) Preserve exact DomByta + School + Detsad city cutouts (including DomByta's S23/S10 roof pieces!)
            del_mask |= _in_dom_byta_city(c[:, 0], c[:, 1], c[:, 2]) & (~f_ter)
            for prev_fn, prev_zg in [
                (lambda x, y: _in_school_h(x, y, 0.0), 0.85),
                (lambda x, y: _in_detsad(x, y, 0.0), 0.65),
            ]:
                apron = (f_pave & (c[:, 2] <= prev_zg + 1.35)) | ((sec_nrm[:, 2] > 0.72) & (c[:, 2] <= prev_zg + 0.55))
                del_mask |= prev_fn(c[:, 0], c[:, 1]) & (~f_ter) & (~apron) & (c[:, 2] >= -2.5)

            # 2) Cut and stage all 10 new buildings while keeping ground sidewalk aprons 100% sealed!
            for b in NEW_BUILDINGS:
                bkey = b["key"]
                zg_b = b["z_ground"]
                keep_ground_apron = (f_pave & (c[:, 2] <= zg_b + 1.35)) | ((sec_nrm[:, 2] > 0.72) & (c[:, 2] <= zg_b + 0.55))
                b_mask = b["fn"](c[:, 0], c[:, 1], 0.0) & (~f_ter) & (~keep_ground_apron) & (c[:, 2] >= zg_b - 2.2)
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

            out_sec_fbx = os.path.join(OUT_DIR, f"{sec_name}_Cut13.fbx")
            _export_fbx_obj(sec_obj, out_sec_fbx)
            modified_sectors.append({
                "orig_sector": sec_name,
                "dest_name": f"{sec_name}_Cut13",
                "is_tree": is_tree,
                "fbx": out_sec_fbx.replace("\\", "/"),
                "materials": [m.name.split(".")[0] if m else "DefaultMaterial" for m in mat_objs],
                "remaining_faces": len(me.polygons),
            })
        else:
            bm.free()

        bpy.data.objects.remove(sec_obj, do_unlink=True)
        bpy.data.meshes.remove(me)

    # ==========================================================================
    # Slice each of the 10 new buildings into lightweight facade + core + roof + bush modules!
    # ==========================================================================
    out_buildings = {}
    for b in NEW_BUILDINGS:
        bkey = b["key"]
        pref = b["prefix"]
        nwings = b["num_wings"]
        parts = staged_city[bkey]
        if not parts:
            raise RuntimeError(f"Zero city parts staged for {bkey}!")

        bpy.ops.object.select_all(action="DESELECT")
        for o in parts:
            o.select_set(True)
        bpy.context.view_layer.objects.active = parts[0]
        if len(parts) > 1:
            bpy.ops.object.join()
        master = bpy.context.view_layer.objects.active
        _clean_mats(master)

        if nwings == 2:
            bm = bmesh.new()
            bm.from_mesh(master.data)
            bmesh.ops.bisect_plane(
                bm,
                geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
                plane_co=b["plane_co"],
                plane_no=b["plane_no"],
            )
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

        if nwings == 2:
            w_dot = _wing_dot(centers, b)
            wing_list = [(1, w_dot < 0.0, np.abs(w_dot)), (2, w_dot >= 0.0, np.abs(w_dot))]
            n_bays = 4
            n_quads = 2
        else:
            wing_list = [(1, np.ones(nf, dtype=bool), np.full(nf, 999.0, dtype=np.float32))]
            n_bays = 6
            n_quads = 4

        bm_m = bmesh.new()
        bm_m.from_mesh(me_m)
        bm_m.faces.ensure_lookup_table()

        wings_data = {}
        for w_num, w_mask, dist_split in wing_list:
            w_idxs = np.nonzero(w_mask)[0]
            wc = centers[w_idxs]
            wx_mid = float(0.5 * (wc[:, 0].min() + wc[:, 0].max()))
            wy_mid = float(0.5 * (wc[:, 1].min() + wc[:, 1].max()))
            f_edges = b[f"floor_edges_w{w_num}"]
            roof_z = b[f"roof_z_w{w_num}"]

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
            bay_id = np.clip(((ang + math.pi) / (2.0 * math.pi) * float(n_bays)).astype(np.int32), 0, n_bays - 1)

            fac_chunks = []
            core_chunks = []
            n_fl = len(f_edges) - 1

            for fl in range(n_fl):
                zlo, zhi = f_edges[fl], f_edges[fl + 1]
                in_z = (centers[:, 2] >= zlo) & (centers[:, 2] < zhi) if fl < n_fl - 1 else (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi)
                for bay in range(n_bays):
                    fm = is_facade & in_z & (bay_id == bay)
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
            if n_quads == 2:
                # Split core into 2 halves along wing's longer span
                if (wx1 - wx0) >= (wy1 - wy0):
                    qid = (centers[:, 0] >= wx_mid).astype(np.int32)
                else:
                    qid = (centers[:, 1] >= wy_mid).astype(np.int32)
            else:
                qid = (centers[:, 1] >= wy_mid).astype(np.int32) * 2 + (centers[:, 0] >= wx_mid).astype(np.int32)

            for fl in range(n_fl):
                zlo, zhi = f_edges[fl], f_edges[fl + 1]
                in_z = (centers[:, 2] >= zlo) & (centers[:, 2] < zhi) if fl < n_fl - 1 else (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi)
                for q in range(n_quads):
                    cm = is_core & in_z & (qid == q)
                    c_ids = np.nonzero(cm)[0]
                    if len(c_ids) == 0:
                        continue
                    cname = f"{pref}_W{w_num}_Core_F{fl+1}_Q{q}"
                    inf = _extract_submesh(bm_m, c_ids, mat_list, cname)
                    if inf:
                        inf.update({"wing": w_num, "floor": fl + 1, "quadrant": q, "tier": "core"})
                        core_chunks.append(inf)

            is_rf = w_mask & (centers[:, 2] > roof_z)
            for q in range(n_quads):
                rm = is_rf & (qid == q)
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
        bpy.data.objects.remove(master, do_unlink=True)
        bpy.data.meshes.remove(me_m)

        # Rooftop/ledge bush clusters (<8m local stem pivots)
        fol_objs = staged_fol[bkey]
        n_bushes = 0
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
            if nwings == 2:
                fw_dot = _wing_dot(fc, b)
                f_wings = [(1, fw_dot < 0.0), (2, fw_dot >= 0.0)]
            else:
                f_wings = [(1, np.ones(fn_cnt, dtype=bool))]
            bm_f = bmesh.new()
            bm_f.from_mesh(f_me)
            for w_num, fmask in f_wings:
                fids = np.nonzero(fmask)[0]
                if len(fids) > 0:
                    n_fl = len(b[f"floor_edges_w{w_num}"]) - 1
                    bush_clusters = _cluster_foliage_faces(fc, fids, radius_m=8.0)
                    for b_idx, c_fids in enumerate(bush_clusters):
                        cname = f"{pref}_W{w_num}_Bush_{b_idx}"
                        inf = _extract_submesh(bm_f, c_fids, f_mats, cname)
                        if inf:
                            inf.update({"wing": w_num, "floor": n_fl + 1, "quadrant": b_idx, "tier": "roof_foliage"})
                            wings_data[str(w_num)]["core_chunks"].append(inf)
                            n_bushes += 1
            bm_f.free()
            bpy.data.objects.remove(f_master, do_unlink=True)
            bpy.data.meshes.remove(f_me)

        bx_c, by_c = b["center_xy"]
        tot_mods = sum(len(w["facade_chunks"]) + len(w["core_chunks"]) for w in wings_data.values())
        tot_mod_faces = sum(
            x["faces"]
            for w in wings_data.values()
            for x in (w["facade_chunks"] + w["core_chunks"])
            if x["tier"] != "roof_foliage"
        )
        out_buildings[bkey] = {
            "key": bkey,
            "prefix": pref,
            "title": b["title"],
            "audio_profile": b["audio_profile"],
            "num_wings": nwings,
            "center_blender_m": [round(bx_c, 3), round(by_c, 3), round(b["z_ground"], 3)],
            "z_ground_m": b["z_ground"],
            "wings": wings_data,
        }
        print(
            f"SLICED {bkey.upper():14s} ({nwings}-wing): modules={tot_mods:2d} (bushes={n_bushes}), master_faces={nf}, exported_faces={tot_mod_faces}",
            flush=True,
        )
        assert abs(nf - tot_mod_faces) <= 8, f"Face conservation mismatch on {bkey}: {nf} vs {tot_mod_faces}"

    manifest = {"modified_sectors": modified_sectors, "buildings": out_buildings}
    mf_path = os.path.join(OUT_DIR, "pripyat_landmarks_manifest.json")
    with open(mf_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    tot_all = sum(
        len(w["facade_chunks"]) + len(w["core_chunks"])
        for bi in out_buildings.values()
        for w in bi["wings"].values()
    )
    print(f"LANDMARKS_MANIFEST_OK sectors={len(modified_sectors)} total_new_modules={tot_all}", flush=True)


if __name__ == "__main__":
    main()
