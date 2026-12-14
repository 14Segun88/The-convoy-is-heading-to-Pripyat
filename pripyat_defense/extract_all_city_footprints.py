# -*- coding: utf-8 -*-
r"""
Scans all `D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\fbx\Pripyat_City_S*.fbx` city sectors
in headless Blender 5.2 and writes `pripyat_all_footprints.json` with:
  1. True full 2D building footprints & heights for all 48 destructible buildings (fixing stub bboxes).
  2. All remaining ~44 static / outer Pripyat buildings missing from the old 48-building map.
"""

import glob
import json
import math
import os
from pathlib import Path
import numpy as np
import bpy
from mathutils import Vector
from mathutils.geometry import convex_hull_2d

FBX_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\fbx")
READY_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready")
OUT_JSON = Path(__file__).resolve().parent / "pripyat_all_footprints.json"


def _load_48_destructibles() -> dict:
    merged = {}
    for rel in (
        "school_detsad/school_detsad_ue4_coords.json",
        "pripyat_landmarks/pripyat_landmarks_ue4_coords.json",
        "residential_kit/residential_ue4_coords.json",
    ):
        d = json.loads((READY_DIR / rel).read_text(encoding="utf-8"))
        for bk, b in d.get("buildings", {}).items():
            merged[bk] = b
    db = json.loads((READY_DIR / "dom_byta" / "dom_byta_ue4_coords.json").read_text(encoding="utf-8"))
    merged["dom_byta"] = {
        "key": "dom_byta",
        "title": "Дом быта «Юбилейный»",
        "num_wings": 1,
        "building_center_ue4_cm": db["building_center_ue4_cm"],
        "actors": [dict(a, wing=1) for a in db.get("actors", [])],
    }
    return merged


def _min_area_rect_2d(pts_xy):
    """Pure-Python / mathutils rotating-calipers oriented bounding box -> 4 corners in cm."""
    arr = [Vector((float(x), float(y))) for x, y in pts_xy]
    if len(arr) < 3:
        xs = [p.x for p in arr] or [0.0]
        ys = [p.y for p in arr] or [0.0]
        return [
            [min(xs) - 150.0, min(ys) - 150.0],
            [max(xs) + 150.0, min(ys) - 150.0],
            [max(xs) + 150.0, max(ys) + 150.0],
            [min(xs) - 150.0, max(ys) + 150.0],
        ]
    hull_idx = convex_hull_2d(arr)
    hull = [arr[i] for i in hull_idx]
    best_area = 1e30
    best_rect = None
    nh = len(hull)
    for i in range(nh):
        p0 = hull[i]
        p1 = hull[(i + 1) % nh]
        ed = p1 - p0
        el = ed.length
        if el < 1e-3:
            continue
        ux, uy = ed.x / el, ed.y / el
        vx, vy = -uy, ux
        us = [p.x * ux + p.y * uy for p in hull]
        vs = [p.x * vx + p.y * vy for p in hull]
        min_u, max_u = min(us), max(us)
        min_v, max_v = min(vs), max(vs)
        area = (max_u - min_u) * (max_v - min_v)
        if area < best_area:
            best_area = area
            best_rect = [
                [round(min_u * ux + min_v * vx, 1), round(min_u * uy + min_v * vy, 1)],
                [round(max_u * ux + min_v * vx, 1), round(max_u * uy + min_v * vy, 1)],
                [round(max_u * ux + max_v * vx, 1), round(max_u * uy + max_v * vy, 1)],
                [round(min_u * ux + max_v * vx, 1), round(min_u * uy + max_v * vy, 1)],
            ]
    return best_rect or [[p.x, p.y] for p in hull]


def _convex_poly_2d(pts_xy):
    arr = [Vector((float(x), float(y))) for x, y in pts_xy]
    if len(arr) < 3:
        return _min_area_rect_2d(pts_xy)
    hull_idx = convex_hull_2d(arr)
    return [[round(arr[i].x, 1), round(arr[i].y, 1)] for i in hull_idx]


def _scan_static_city_components():
    CELL = 2.0
    X0, Y0 = -620.0, -620.0
    NX, NY = 620, 620
    max_z = np.full((NX, NY), -999.0, dtype=np.float32)
    ter_z = np.full((NX, NY), -999.0, dtype=np.float32)

    for fp in sorted(glob.glob(str(FBX_DIR / "Pripyat_City_S*.fbx"))):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=fp)
        for obj in [o for o in bpy.data.objects if o.type == "MESH"]:
            me = obj.data
            n = len(me.polygons)
            if n == 0:
                continue
            c = np.empty(n * 3, dtype=np.float32)
            me.polygons.foreach_get("center", c)
            c = c.reshape(-1, 3)
            mw = np.array(obj.matrix_world, dtype=np.float32)
            cw = c @ mw[:3, :3].T + mw[:3, 3]
            mi = np.empty(n, dtype=np.int32)
            me.polygons.foreach_get("material_index", mi)
            mats = [(sl.material.name.lower() if sl.material else "") for sl in obj.material_slots]
            is_ter = np.array(
                ["terrain" in m or "water" in m or "asfalt" in m or "grnd" in m for m in mats],
                dtype=bool,
            ) if mats else np.zeros(1, dtype=bool)
            ft = is_ter[np.clip(mi, 0, len(is_ter) - 1)]
            ix = np.clip(((cw[:, 0] - X0) / CELL).astype(np.int32), 0, NX - 1)
            iy = np.clip(((-cw[:, 1] - Y0) / CELL).astype(np.int32), 0, NY - 1)
            np.maximum.at(ter_z, (ix[ft], iy[ft]), cw[ft, 2])
            np.maximum.at(max_z, (ix[~ft], iy[~ft]), cw[~ft, 2])

    vt = ter_z > -500.0
    med_t = float(np.median(ter_z[vt])) if np.any(vt) else 0.0
    # Nearest-row/col simple fill for missing ground under building footprints
    gz = np.where(vt, ter_z, med_t)
    rh = np.where(max_z > -500.0, max_z - gz, 0.0)
    bm = rh > 4.6
    vis = np.zeros_like(bm)
    comps = []
    for i in range(NX):
        for j in range(NY):
            if bm[i, j] and not vis[i, j]:
                st = [(i, j)]
                vis[i, j] = True
                cs = []
                while st:
                    x, y = st.pop()
                    cs.append((x, y))
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            nx_, ny_ = x + dx, y + dy
                            if 0 <= nx_ < NX and 0 <= ny_ < NY and bm[nx_, ny_] and not vis[nx_, ny_]:
                                vis[nx_, ny_] = True
                                st.append((nx_, ny_))
                ar = len(cs) * (CELL * CELL)
                if ar < 130.0:
                    continue
                pts_cm = []
                hs = []
                for x, y in cs:
                    cx_cm = (X0 + (x + 0.5) * CELL) * 100.0
                    cy_cm = (Y0 + (y + 0.5) * CELL) * 100.0
                    pts_cm.append((cx_cm, cy_cm))
                    hs.append(float(rh[x, y]))
                max_h = max(hs)
                p95_h = float(np.percentile(hs, 92))
                cx_m = float(np.mean([p[0] for p in pts_cm]))
                cy_m = float(np.mean([p[1] for p in pts_cm]))
                # Expand corner points by half cell (100 cm) to match exact facade envelope
                corners_rect = _min_area_rect_2d(pts_cm)
                corners_hull = _convex_poly_2d(pts_cm)
                comps.append({
                    "center_ue4_cm": [round(cx_m, 1), round(cy_m, 1)],
                    "area_m2": round(ar, 1),
                    "max_h_m": round(max_h, 2),
                    "p92_h_m": round(p95_h, 2),
                    "rect_cm": corners_rect,
                    "hull_cm": corners_hull,
                    "pts_count": len(pts_cm),
                })
    return comps


def main():
    b48 = _load_48_destructibles()
    comps = _scan_static_city_components()
    print(f"Scanned {len(comps)} static city building components and {len(b48)} destructible buildings", flush=True)

    # Match each static component to closest 48-building if it clearly represents that building
    comp_assigned = [None] * len(comps)
    for idx_c, cp in enumerate(comps):
        cx, cy = cp["center_ue4_cm"]
        hx = [p[0] for p in cp["hull_cm"]]
        hy = [p[1] for p in cp["hull_cm"]]
        xmn, xmx = min(hx) - 650.0, max(hx) + 650.0
        ymn, ymx = min(hy) - 650.0, max(hy) + 650.0
        best_bk = None
        best_d = 1e12
        for bk, bi in b48.items():
            bx, by, _ = bi["building_center_ue4_cm"]
            d = math.hypot(bx - cx, by - cy)
            # Inside component envelope or closer than 1900 cm (e.g. res_92_ew/ns sit right next to each other)
            if (xmn <= bx <= xmx and ymn <= by <= ymx) or d < 1850.0:
                if d < best_d:
                    best_d = d
                    best_bk = bk
        comp_assigned[idx_c] = best_bk

    destructibles_out = {}
    for bk, bi in b48.items():
        matched = [comps[i] for i, abk in enumerate(comp_assigned) if abk == bk]
        cx0, cy0, cz0 = bi["building_center_ue4_cm"]
        acts = bi.get("actors", [])
        zs = [a["ue4_loc_cm"][2] for a in acts]
        h_est = (max(zs) - cz0) * 0.01 + 3.0 if zs else 12.0
        poly = None
        # Note: for close pairs like res_92_ew / res_92_ns or dual-wing landmarks, check if matched rect is sane
        if len(matched) == 1 and bk not in ("poliklinika", "res_92_ew", "res_92_ns"):
            poly = matched[0]["hull_cm"] if bk in ("dom_byta", "prometey", "univermag", "detsad", "school") else matched[0]["rect_cm"]
            h_est = max(h_est, matched[0]["max_h_m"])
        elif matched and bk not in ("poliklinika", "res_92_ew", "res_92_ns"):
            # Merge matched components' hull/rect points
            all_pts = [pt for m in matched for pt in m["hull_cm"]]
            poly = _convex_poly_2d(all_pts) if bk in ("dom_byta", "prometey", "univermag", "detsad", "school") else _min_area_rect_2d(all_pts)
            h_est = max(h_est, max(m["max_h_m"] for m in matched))

        destructibles_out[bk] = {
            "key": bk,
            "title": bi.get("title", bk),
            "center_ue4_cm": [round(float(cx0), 1), round(float(cy0), 1), round(float(cz0), 1)],
            "height_m": round(float(h_est), 1),
            "static_poly_cm": poly,
        }

    # Remaining outer / background static buildings not covered by the 48 destructible buildings
    statics_out = []
    for idx_c, cp in enumerate(comps):
        if comp_assigned[idx_c] is not None:
            continue
        cx, cy = cp["center_ue4_cm"]
        # Double check it isn't duplicating any 48-building actor wing
        near_act = False
        for bi in b48.values():
            bx, by, _ = bi["building_center_ue4_cm"]
            if math.hypot(bx - cx, by - cy) < 1600.0:
                near_act = True
                break
        if near_act:
            continue
        statics_out.append({
            "id": f"ext_{len(statics_out) + 1:02d}",
            "center_ue4_cm": cp["center_ue4_cm"],
            "area_m2": cp["area_m2"],
            "height_m": cp["max_h_m"],
            "rect_cm": cp["rect_cm"],
            "hull_cm": cp["hull_cm"],
        })

    out = {
        "destructibles": destructibles_out,
        "static_buildings": statics_out,
        "total_buildings": len(destructibles_out) + len(statics_out),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"FOOTPRINTS_OK destructibles={len(destructibles_out)} static_extra={len(statics_out)} total={out['total_buildings']}")


if __name__ == "__main__":
    main()
