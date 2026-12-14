# -*- coding: utf-8 -*-
"""
Unified Single-Pass Sector Cutter + Foundation Sealer for ALL 47 Modified Buildings in Pripyat:
  - Preserves ALL 13 already-built destructible landmarks (`DomByta` + `School` + `Detsad` + 10 Landmarks)
    with 0.0mm change so their existing actors in `FlyingExampleMap` remain 100% intact.
  - Leaves ALL crossed-out (`X`) outer perimeter buildings 100% untouched!
  - Cuts out the 31 hollow CoP central residential buildings (`BLUE_IDS`) from `Pripyat_City_S*`,
    seals each cut footprint with a flush weathered-concrete foundation slab at exact `z_ground`
    (`sky_holes = 0` both intact and collapsed!), and removes floating rooftop bushes above them
    from `Pripyat_Trees_S*` while keeping street/courtyard trees untouched.
  - Saves `Pripyat_City_S*_Cut44.fbx`, `Pripyat_Trees_S*_Cut44.fbx`, and `blue_residential_manifest.json`
    with exact 3D placement transforms (`cx, cy, z_ground, yaw_bl_deg, scale_x, scale_y`) for all 34
    new walkable & destructible Soviet residential buildings!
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
OUT_DIR = os.path.join(READY_DIR, "residential_kit")
SCRATCH = r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch"
os.makedirs(OUT_DIR, exist_ok=True)

RH_GRID = np.load(os.path.join(SCRATCH, "rh_grid.npy"))
BLUE_CELL_MAP = np.load(os.path.join(SCRATCH, "blue_cell_map.npy"))  # (400, 400), >=0 means bid in BLUE_IDS!

BLUE_IDS = {
    12, 14, 18, 20, 23, 26, 29, 42, 45, 46, 48, 50, 52, 62, 63,
    66, 69, 70, 72, 75, 76, 78, 81, 82, 85, 90, 92, 93, 94, 95, 100,
}


def _rh_at(x, y):
    ix = np.clip(((x + 600.0) / 3.0).astype(np.int32), 0, 399)
    iy = np.clip(((y + 600.0) / 3.0).astype(np.int32), 0, 399)
    best = RH_GRID[ix, iy].copy()
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            best = np.maximum(best, RH_GRID[np.clip(ix + dx, 0, 399), np.clip(iy + dy, 0, 399)])
    return best


def _in_blue_footprint(x, y, dilate_cells=1):
    """Returns boolean mask of points lying inside any BLUE_IDS connected component (dilated by 1 cell=3m for eaves/balconies)."""
    ix = np.clip(((x + 600.0) / 3.0).astype(np.int32), 0, 399)
    iy = np.clip(((y + 600.0) / 3.0).astype(np.int32), 0, 399)
    hit = BLUE_CELL_MAP[ix, iy] >= 0
    for dx in range(-dilate_cells, dilate_cells + 1):
        for dy in range(-dilate_cells, dilate_cells + 1):
            if dx == 0 and dy == 0:
                continue
            hit |= BLUE_CELL_MAP[np.clip(ix + dx, 0, 399), np.clip(iy + dy, 0, 399)] >= 0
    # Also include the low 1-story connector between #81_W and #81_E (`X in [18..66], Y in [-272..-228]`)
    hit |= (x >= 18.0) & (x <= 66.0) & (y >= -272.0) & (y <= -228.0)
    return hit


# ==============================================================================
# Existing 13 Landmarks (MUST NOT TOUCH — exact cutouts preserved!)
# ==============================================================================
def _in_dom_byta_city(x, y, z):
    return (x >= -91.5) & (x <= -36.8) & (y >= 71.0) & (y <= 120.0) & (z >= -8.25)


def _in_dom_byta_trees(x, y, z):
    return (x >= -91.5) & (x <= -36.8) & (y >= 71.0) & (y <= 112.0) & (z >= 20.5)


def _in_school_h(x, y, m=0.0):
    in_x = (x >= -4.0 - m) & (x <= 78.2 + m)
    in_n = (y >= 109.5 - m) & (y <= 133.2 + m)
    in_s = (y >= 161.5 - m) & (y <= 186.0 + m)
    in_br = (x >= 30.5 - m) & (x <= 48.5 + m) & (y >= 131.0 - m) & (y <= 163.5 + m)
    return in_x & (in_n | in_s | in_br)


def _in_detsad(x, y, m=0.0):
    return (x >= -114.5 - m) & (x <= -41.5 + m) & (y >= -110.5 - m) & (y <= -75.0 + m)


def _in_prometey(x, y, m=0.0):
    return (x >= -10.5 - m) & (x <= 115.5 + m) & (y >= 337.5 - m) & (y <= 418.5 + m)


def _in_kafe(x, y, m=0.0):
    return (x >= 249.0 - m) & (x <= 325.5 + m) & (y >= 211.5 - m) & (y <= 325.0 + m) & (~((x > 296.0 + m) & (y > 268.0 + m)))


def _in_poliklinika(x, y, m=0.0):
    u = 0.832 * x - 0.555 * y
    v = 0.555 * x + 0.832 * y
    return (u >= 102.0 - m) & (u <= 190.0 + m) & (v >= 76.0 - m) & (v <= 267.0 + m)


def _in_knigi(x, y, m=0.0):
    return (x >= 87.5 - m) & (x <= 163.5 + m) & (y >= -223.5 - m) & (y <= -140.5 + m) & (~((x >= 130.0 - m) & (y >= -156.5 - m)))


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
    return (x >= 103.5 - m) & (x <= 175.5 + m) & (y >= -76.5 - m) & (y <= -28.5 + m) & (~((x >= 153.0 - m) & (y >= -41.0 - m)))


def _in_gastronom(x, y, m=0.0):
    return (x >= -211.5 - m) & (x <= -166.5 + m) & (y >= -223.5 - m) & (y <= -175.5 + m)


LANDMARKS_12 = [
    (_in_school_h,    0.85, 24.0),
    (_in_detsad,      0.65, 10.0),
    (_in_prometey,    0.10, 16.5),
    (_in_kafe,        0.69, 16.0),
    (_in_poliklinika,-0.15, 22.0),
    (_in_knigi,      -0.12, 20.5),
    (_in_svetlyachok,-0.37,  7.2),
    (_in_univermag,   0.50,  8.0),
    (_in_himchistka,  0.61, 12.0),
    (_in_kbo,         0.78, 12.5),
    (_in_berizka,    -0.07,  9.0),
    (_in_gastronom,  -0.32,  7.8),
]


def _in_any_landmark(x, y, m=0.0):
    res = (x >= -91.5 - m) & (x <= -36.8 + m) & (y >= 71.0 - m) & (y <= 120.0 + m)
    for fn, _, _ in LANDMARKS_12:
        res |= fn(x, y, m)
    return res


# Exact 34 Walkable Residential Building Placements across the 31 Blue-Circled Buildings!
RESIDENTIAL_PLACEMENTS = [
    {"key": "res_12",    "title": "Высотка №12 (16 эт.)",     "arch": "T16_26", "cx":   58.5, "cy":  273.0, "yaw":  0.0, "sx": 1.00, "sy": 1.00},
    {"key": "res_14",    "title": "Панелька №14 (9 эт.)",     "arch": "P9_148", "cx": -114.0, "cy":  262.5, "yaw":  0.0, "sx": 1.02, "sy": 1.04},
    {"key": "res_18_nw", "title": "Высотка №18-СЗ (16 эт.)",  "arch": "T16_26", "cx":  120.5, "cy":  239.5, "yaw":  0.0, "sx": 1.00, "sy": 1.00},
    {"key": "res_18_se", "title": "Высотка №18-ЮВ (16 эт.)",  "arch": "T16_26", "cx":  150.5, "cy":  198.5, "yaw":  0.0, "sx": 1.00, "sy": 1.00},
    {"key": "res_20",    "title": "Панелька №20 (9 эт.)",     "arch": "P9_60",  "cx":  -43.5, "cy":  212.5, "yaw": 90.0, "sx": 1.00, "sy": 1.05},
    {"key": "res_23",    "title": "Панелька №23 (9 эт.)",     "arch": "P9_60",  "cx":  -66.0, "cy":  160.5, "yaw":  0.0, "sx": 1.00, "sy": 1.04},
    {"key": "res_26",    "title": "Высотка №26 (16 эт.)",     "arch": "T16_26", "cx":  157.4, "cy":  143.0, "yaw":  0.0, "sx": 1.00, "sy": 1.00},
    {"key": "res_29",    "title": "Панелька №29 (9 эт.)",     "arch": "P9_88",  "cx": -129.6, "cy":  110.4, "yaw": 56.0, "sx": 1.00, "sy": 1.05},
    {"key": "res_42",    "title": "Панелька №42 (9 эт.)",     "arch": "P9_88",  "cx":  101.0, "cy":   35.2, "yaw": 56.0, "sx": 1.12, "sy": 1.05},
    {"key": "res_45",    "title": "Панелька №45 (9 эт.)",     "arch": "P9_88",  "cx": -175.5, "cy":    9.0, "yaw":  0.0, "sx": 1.00, "sy": 1.05},
    {"key": "res_46",    "title": "Панелька №46 (9 эт.)",     "arch": "P9_60",  "cx":  -60.0, "cy":    4.5, "yaw":  0.0, "sx": 1.00, "sy": 1.04},
    {"key": "res_48",    "title": "Панелька №48 (9 эт.)",     "arch": "P9_60",  "cx":   36.0, "cy":  -16.5, "yaw":  0.0, "sx": 1.00, "sy": 1.04},
    {"key": "res_50",    "title": "Панелька №50 (9 эт.)",     "arch": "P9_88",  "cx": -247.5, "cy":  -28.5, "yaw": 90.0, "sx": 1.10, "sy": 1.04},
    {"key": "res_52",    "title": "Панелька №52 (9 эт.)",     "arch": "P9_88",  "cx": -127.0, "cy":  -45.3, "yaw": 56.0, "sx": 1.12, "sy": 1.05},
    {"key": "res_62",    "title": "Панелька №62 (9 эт.)",     "arch": "P9_88",  "cx": -202.5, "cy":  -99.0, "yaw":  0.0, "sx": 1.00, "sy": 1.05},
    {"key": "res_63",    "title": "Панелька №63 (9 эт.)",     "arch": "P9_88",  "cx":    7.4, "cy":  -99.4, "yaw": 56.0, "sx": 1.12, "sy": 1.05},
    {"key": "res_66",    "title": "Панелька №66 (9 эт.)",     "arch": "P9_88",  "cx":   71.5, "cy": -112.6, "yaw": 56.0, "sx": 0.96, "sy": 1.05},
    {"key": "res_69_w",  "title": "Жилой корпус №69-З (5 эт.)","arch": "K5_56", "cx":  145.5, "cy": -121.5, "yaw": 90.0, "sx": 1.10, "sy": 1.05},
    {"key": "res_69_e",  "title": "Жилой корпус №69-В (5 эт.)","arch": "K5_56", "cx":  170.0, "cy": -121.5, "yaw": 90.0, "sx": 1.10, "sy": 1.05},
    {"key": "res_70",    "title": "Панелька №70 (9 эт.)",     "arch": "P9_88",  "cx": -181.5, "cy": -145.5, "yaw":  0.0, "sx": 1.00, "sy": 1.04},
    {"key": "res_72",    "title": "Панелька №72 (9 эт.)",     "arch": "P9_60",  "cx":  -57.0, "cy": -151.5, "yaw":  0.0, "sx": 1.00, "sy": 1.04},
    {"key": "res_75",    "title": "Хрущёвка №75 (5 эт.)",     "arch": "K5_44",  "cx":  237.0, "cy": -181.5, "yaw": 90.0, "sx": 0.96, "sy": 1.02},
    {"key": "res_76",    "title": "Панелька №76 (9 эт.)",     "arch": "P9_88",  "cx": -247.5, "cy": -189.0, "yaw": 90.0, "sx": 1.12, "sy": 1.04},
    {"key": "res_78",    "title": "Панелька №78 (9 эт.)",     "arch": "P9_88",  "cx": -124.7, "cy": -205.4, "yaw": 56.0, "sx": 1.12, "sy": 1.05},
    {"key": "res_81_w",  "title": "Панелька №81-З (9 эт.)",   "arch": "P9_88",  "cx":   12.0, "cy": -225.0, "yaw": 90.0, "sx": 1.02, "sy": 1.06},
    {"key": "res_81_e",  "title": "Панелька №81-В (9 эт.)",   "arch": "P9_88",  "cx":   71.5, "cy": -225.0, "yaw": 90.0, "sx": 1.02, "sy": 1.06},
    {"key": "res_82",    "title": "Панелька №82 (9 эт.)",     "arch": "P9_60",  "cx":  235.5, "cy": -246.0, "yaw": 90.0, "sx": 1.00, "sy": 1.04},
    {"key": "res_85",    "title": "Панелька №85 (9 эт.)",     "arch": "P9_88",  "cx": -211.5, "cy": -258.0, "yaw":  0.0, "sx": 1.00, "sy": 1.05},
    {"key": "res_90",    "title": "Панелька №90 (9 эт.)",     "arch": "P9_88",  "cx":  175.5, "cy": -289.5, "yaw":  0.0, "sx": 1.00, "sy": 1.04},
    {"key": "res_92_ns", "title": "Хрущёвка №92-СЮ (5 эт.)",  "arch": "K5_56",  "cx":  -43.5, "cy": -303.0, "yaw": 90.0, "sx": 1.08, "sy": 1.02},
    {"key": "res_92_ew", "title": "Хрущёвка №92-ЗВ (5 эт.)",  "arch": "K5_44",  "cx":  -10.5, "cy": -280.0, "yaw":  0.0, "sx": 1.02, "sy": 1.02},
    {"key": "res_93",    "title": "Высотка №93 (16 эт.)",     "arch": "T16_26", "cx": -228.0, "cy": -306.0, "yaw":  0.0, "sx": 1.00, "sy": 1.00},
    {"key": "res_94",    "title": "Высотка №94 (16 эт.)",     "arch": "T16_26", "cx": -154.7, "cy": -306.1, "yaw":  0.0, "sx": 1.00, "sy": 1.00},
    {"key": "res_95",    "title": "Панелька №95 (9 эт.)",     "arch": "P9_88",  "cx":   75.0, "cy": -306.0, "yaw":  0.0, "sx": 0.98, "sy": 1.05},
    {"key": "res_100",   "title": "Высотка №100 (16 эт.)",    "arch": "T16_26", "cx": -235.6, "cy": -368.5, "yaw":  0.0, "sx": 1.00, "sy": 1.00},
]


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


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    modified_sectors = []
    ground_samples = {p["key"]: [] for p in RESIDENTIAL_PLACEMENTS}

    # Load archetype base sizes
    kit_mf = json.load(open(os.path.join(OUT_DIR, "residential_kit_manifest.json"), "r", encoding="utf-8"))["archetypes"]

    # First pass over City & Tree sectors (put Pripyat_City_S12 last among city sectors so ground_samples from ALL city sectors are collected before S12 seals the 35 foundation pads!)
    city_secs = [os.path.splitext(os.path.basename(p))[0] for p in sorted(glob.glob(os.path.join(FBX_DIR, "Pripyat_City_S*.fbx")))]
    if "Pripyat_City_S12" in city_secs:
        city_secs = [s for s in city_secs if s != "Pripyat_City_S12"] + ["Pripyat_City_S12"]
    tree_secs = [os.path.splitext(os.path.basename(p))[0] for p in sorted(glob.glob(os.path.join(FBX_DIR, "Pripyat_Trees_S*.fbx")))]

    # Collect exact sidewalk ground Z around each of the 35 residential placements first, OR measure inline per sector!
    for sec_name in city_secs + tree_secs:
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

        # Sample ground Z around residential placements from City pavement
        if not is_tree:
            pave_pts = c[f_pave]
            if len(pave_pts) > 0:
                for p in RESIDENTIAL_PLACEMENTS:
                    d2 = (pave_pts[:, 0] - p["cx"]) ** 2 + (pave_pts[:, 1] - p["cy"]) ** 2
                    near = d2 <= 55.0 * 55.0
                    if np.any(near):
                        ground_samples[p["key"]].extend(pave_pts[near, 2].tolist())

        in_lm = _in_any_landmark(c[:, 0], c[:, 1], m=(1.8 if is_tree else 0.0))
        in_blue = _in_blue_footprint(c[:, 0], c[:, 1], dilate_cells=1) & (~in_lm)

        if not (np.any(in_lm) or np.any(in_blue)):
            bpy.data.objects.remove(sec_obj, do_unlink=True)
            bpy.data.meshes.remove(me)
            continue

        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        del_mask = np.zeros(n, dtype=bool)

        if is_tree:
            # 1) Preserve exact tree cutouts on all 13 existing landmarks
            del_mask |= _in_dom_byta_trees(c[:, 0], c[:, 1], c[:, 2])
            islands = _get_islands(bm)
            ext_trunks = []
            isl_info = []
            for comp in islands:
                comp_arr = np.array(comp, dtype=np.int32)
                cx_i, cy_i, _ = c[comp_arr].mean(axis=0)
                zs = [v.co.z for fi in comp for v in bm.faces[fi].verts]
                z_min, z_max = min(zs), max(zs)
                rh_loc = float(_rh_at(np.array([cx_i]), np.array([cy_i]))[0])
                isl_info.append((comp_arr, cx_i, cy_i, z_min, z_max, rh_loc))
                if z_min < 1.25 and rh_loc < 4.5:
                    ext_trunks.append((cx_i, cy_i))

                if bool(_in_school_h(np.array([cx_i]), np.array([cy_i]), m=1.6)[0]) and z_min >= 1.35:
                    del_mask[comp_arr] = True
                elif bool(_in_detsad(np.array([cx_i]), np.array([cy_i]), m=1.0)[0]) and z_min >= 2.10:
                    del_mask[comp_arr] = True

            ext_arr = np.array(ext_trunks, dtype=np.float32) if ext_trunks else np.zeros((0, 2), dtype=np.float32)
            for fn_lm, zg_lm, rmax_lm in LANDMARKS_12[2:]:
                for comp_arr, cx_i, cy_i, z_min, _, rh_loc in isl_info:
                    if not bool(fn_lm(np.array([cx_i]), np.array([cy_i]), 0.4)[0]):
                        continue
                    if z_min < zg_lm + 0.95 or rh_loc < 3.0 or z_min > rmax_lm + 2.8:
                        continue
                    if len(ext_arr) > 0:
                        d2 = (ext_arr[:, 0] - cx_i) ** 2 + (ext_arr[:, 1] - cy_i) ** 2
                        if float(d2.min()) <= 3.6 * 3.6 and len(comp_arr) <= 12:
                            continue
                    del_mask[comp_arr] = True

            # 2) Remove floating rooftop/ledge bushes over replaced BLUE_IDS buildings (keep ground street trees!)
            for comp_arr, cx_i, cy_i, z_min, _, rh_loc in isl_info:
                if bool(_in_blue_footprint(np.array([cx_i]), np.array([cy_i]), dilate_cells=1)[0]):
                    if z_min >= 1.25 and rh_loc >= 3.2:
                        del_mask[comp_arr] = True
                    # Also clear any tree growing INSIDE the exact rectangular slab footprint of a new walkable house!
                    for p in RESIDENTIAL_PLACEMENTS:
                        ak = kit_mf[p["arch"]]
                        hl = 0.5 * ak["base_L_m"] * p["sx"] + 1.2
                        hw = 0.5 * ak["base_W_m"] * p["sy"] + 1.2
                        rad = math.radians(p["yaw"])
                        dx_p, dy_p = cx_i - p["cx"], cy_i - p["cy"]
                        lu = abs(dx_p * math.cos(rad) + dy_p * math.sin(rad))
                        lv = abs(-dx_p * math.sin(rad) + dy_p * math.cos(rad))
                        if lu <= hl and lv <= hw:
                            del_mask[comp_arr] = True
                            break
        else:
            # 1) Preserve exact City cutouts on all 13 existing landmarks
            del_mask |= _in_dom_byta_city(c[:, 0], c[:, 1], c[:, 2]) & (~f_ter)
            for fn_lm, zg_lm, _ in LANDMARKS_12:
                apron = (f_pave & (c[:, 2] <= zg_lm + 1.35)) | ((sec_nrm[:, 2] > 0.72) & (c[:, 2] <= zg_lm + 0.55))
                del_mask |= fn_lm(c[:, 0], c[:, 1], 0.0) & (~f_ter) & (~apron) & (c[:, 2] >= zg_lm - 2.5)

            # 2) Cut all 31 hollow CoP residential buildings (`in_blue`), keeping ground sidewalk aprons intact!
            loc_med_zg = float(np.median(c[f_pave, 2])) if np.any(f_pave) else -0.25
            apron_blue = (f_pave & (c[:, 2] <= loc_med_zg + 1.45)) | ((sec_nrm[:, 2] > 0.72) & (c[:, 2] <= loc_med_zg + 0.55))
            blue_cut = in_blue & (~f_ter) & (~apron_blue)
            del_mask |= blue_cut
            if np.any(blue_cut):
                print(f"{sec_name} -> cut {int(blue_cut.sum())} old hollow blue residential faces", flush=True)

        if np.any(del_mask):
            bm.faces.ensure_lookup_table()
            bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.nonzero(del_mask)[0]], context="FACES")

            # Seal flush concrete foundation pads in Pripyat_City_S12 (central anchor sector!) or matching sector
            if sec_name == "Pripyat_City_S12":
                # Ensure concrete pad material slot exists on S12 so every replaced building has a 100% sealed foundation slab!
                pad_mat_name = "M_Pri_crete_crete_walls_02_opa"
                pad_slot = None
                for si, m in enumerate(mat_objs):
                    if m and m.name.split(".")[0] == pad_mat_name:
                        pad_slot = si
                        break
                if pad_slot is None:
                    pm = bpy.data.materials.get(pad_mat_name) or bpy.data.materials.new(pad_mat_name)
                    me.materials.append(pm)
                    mat_objs.append(pm)
                    pad_slot = len(mat_objs) - 1

                uv_lay = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
                # Add flush concrete foundation pads for ALL 35 residential placements right into S12_Cut44!
                for p in RESIDENTIAL_PLACEMENTS:
                    ak = kit_mf[p["arch"]]
                    # Pad slightly wider (+2.4m) than building footprint so zero gap ever meets the surrounding sidewalk!
                    hl = 0.5 * ak["base_L_m"] * p["sx"] + 2.4
                    hw = 0.5 * ak["base_W_m"] * p["sy"] + 2.4
                    rad = math.radians(p["yaw"])
                    ux, uy = math.cos(rad), math.sin(rad)
                    vx, vy = -uy, ux
                    zg = float(np.median(ground_samples[p["key"]])) if ground_samples[p["key"]] else -0.25
                    z_top = zg - 0.04
                    z_bot = zg - 1.40
                    corners = [
                        (p["cx"] - hl * ux - hw * vx, p["cy"] - hl * uy - hw * vy),
                        (p["cx"] + hl * ux - hw * vx, p["cy"] + hl * uy - hw * vy),
                        (p["cx"] + hl * ux + hw * vx, p["cy"] + hl * uy + hw * vy),
                        (p["cx"] - hl * ux + hw * vx, p["cy"] - hl * uy + hw * vy),
                    ]
                    vt = [bm.verts.new((cx_c, cy_c, z_top)) for cx_c, cy_c in corners]
                    vb = [bm.verts.new((cx_c, cy_c, z_bot)) for cx_c, cy_c in corners]
                    f_top = bm.faces.new(vt)
                    f_top.material_index = pad_slot
                    for lp, (cx_c, cy_c) in zip(f_top.loops, corners):
                        lp[uv_lay].uv = (cx_c / 3.0, cy_c / 3.0)
                    for k_s in range(4):
                        kn = (k_s + 1) % 4
                        fs = bm.faces.new([vb[k_s], vb[kn], vt[kn], vt[k_s]])
                        fs.material_index = pad_slot

            bm.to_mesh(me)
            bm.free()

            out_sec_fbx = os.path.join(OUT_DIR, f"{sec_name}_Cut44.fbx")
            _export_fbx_obj(sec_obj, out_sec_fbx)
            modified_sectors.append({
                "orig_sector": sec_name,
                "dest_name": f"{sec_name}_Cut44",
                "is_tree": is_tree,
                "fbx": out_sec_fbx.replace("\\", "/"),
                "materials": [m.name.split(".")[0] if m else "DefaultMaterial" for m in mat_objs],
                "remaining_faces": len(me.polygons),
            })
        else:
            bm.free()

        bpy.data.objects.remove(sec_obj, do_unlink=True)
        bpy.data.meshes.remove(me)

    # Finalize ground elevations (`z_ground`) for all 35 residential placements
    out_placements = []
    for p in RESIDENTIAL_PLACEMENTS:
        samps = ground_samples[p["key"]]
        zg = round(float(np.median(samps)), 3) if samps else -0.25
        p_out = dict(p)
        p_out["z_ground_m"] = zg
        out_placements.append(p_out)
        print(f"PLACEMENT {p['key']:10s} ({p['arch']:6s}): pos=({p['cx']:6.1f},{p['cy']:6.1f},Z={zg:5.2f}m) yaw={p['yaw']:4.1f} scale=({p['sx']},{p['sy']})", flush=True)

    out_mf = {
        "modified_sectors": modified_sectors,
        "placements": out_placements,
    }
    mf_path = os.path.join(OUT_DIR, "blue_residential_manifest.json")
    with open(mf_path, "w", encoding="utf-8") as f:
        json.dump(out_mf, f, indent=2)
    print(f"BLUE_SECTOR_CUT_OK sectors={len(modified_sectors)} placements={len(out_placements)}", flush=True)


if __name__ == "__main__":
    main()
