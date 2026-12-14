# -*- coding: utf-8 -*-
"""
Blender 5.2 Generator for Battlefield: Bad Company 2 ("Destruction 2.0") Showcase Assets (V2):
  - Algebraic outward normal verification on every quad & triangle (`bm.normal_update()`, NEVER
    `recalc_face_normals` on unwelded islands -> ZERO flipped/culled faces, ZERO UV thread stretching!).
  - Uses genuine S.T.A.L.K.E.R. Pripyat shattered concrete rubble (`M_Pri_crete_crete_beton_lom_opa`)
    for the displaced debris mounds and matches the exact `86.0m x 15.2m` Soviet `P9_88` panel architecture
    (panel-aligned mortar joints, Soviet T-transom windows, weathered ceramic-tile vertical balcony stacks!).
"""

import json
import math
import os
import random
import bmesh
import bpy
import numpy as np
from mathutils import Euler, Vector

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
OUT_DIR = os.path.join(READY_DIR, "bc2_showcase")
os.makedirs(OUT_DIR, exist_ok=True)

MAT_NAMES = [
    "M_Pri_wall_wall_house_white_01_opa",     # 0: Precast white Pripyat concrete panel
    "M_Pri_wall_wall_house_red_01_opa",       # 1: Precast red-ochre Pripyat panel
    "M_Pri_crete_crete_walls_02_opa",         # 2: Broken structural concrete core
    "M_Pri_wall_wall_wallpaper_03_opa",       # 3: Torn floral apartment wallpaper
    "M_Pri_wall_wall_stucco_05_opa",          # 4: Peeling stairwell plaster
    "M_Pri_floor_floor_parket_01_opa",        # 5: Herringbone parquet floor slab top
    "M_Pri_floor_floor_tile_02_opa",          # 6: Concrete/tile floor slab
    "M_Pri_wall_wall_ceiling_01_opa",         # 7: Whitewashed concrete ceiling
    "M_Pri_wood_wood_white_painted_01_opa",   # 8: Splintered wooden Soviet window frames
    "M_Pri_tile_tile_walls_white_01_opa",     # 9: Weathered off-white ceramic tile balcony screen
    "M_Pri_crete_crete_beton_4_opa",          # 10: Weathered gray precast concrete balcony/sill
    "M_Pri_crete_crete_beton_lom_opa",        # 11: Real S.T.A.L.K.E.R. Pripyat crushed concrete rubble!
    "M_Pri_mtl_mtl_rust_dark_opa",            # 12: Rusted bent steel rebar (`арматура`) & beams
    "M_Pri_roof_roof_smola_opa",              # 13: Torn black bitumen tar roof
    "M_Pri_mtl_mtl_gofra_1_color_opa",        # 14: Dom Byta corrugated aluminum cladding
]


def _clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


class MeshSculptor:
    """Outward-normal-verified 3D mesh sculptor with exact analytical planar & panel UVs."""

    def __init__(self):
        # (pts_list, mat_idx, exp_normal_xyz, optional_uvs_list)
        self.faces = []

    def add_poly(self, pts, mat_idx, exp_nrm, uvs=None):
        if len(pts) < 3:
            return
        v0, v1, v2 = Vector(pts[0]), Vector(pts[1]), Vector(pts[2])
        cn = (v1 - v0).cross(v2 - v0)
        if cn.length_squared < 1e-10:
            return
        en = Vector(exp_nrm)
        p_out = [tuple(p) for p in pts]
        u_out = list(uvs) if uvs is not None else None
        if cn.dot(en) < 0.0:
            p_out.reverse()
            if u_out is not None:
                u_out.reverse()
        self.faces.append((p_out, mat_idx, (float(en.x), float(en.y), float(en.z)), u_out))

    def add_oriented_box(self, cx, cy, cz, sx, sy, sz, rx_deg, ry_deg, rz_deg, m_side, m_top=None, m_bot=None):
        mt = m_side if m_top is None else m_top
        mb = m_side if m_bot is None else m_bot
        rot = Euler((math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)), "XYZ").to_matrix()
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        corners_local = [
            Vector((-hx, -hy, -hz)), Vector((hx, -hy, -hz)), Vector((hx, hy, -hz)), Vector((-hx, hy, -hz)),
            Vector((-hx, -hy,  hz)), Vector((hx, -hy,  hz)), Vector((hx, hy,  hz)), Vector((-hx, hy,  hz)),
        ]
        c_ctr = Vector((cx, cy, cz))
        pts = [tuple(c_ctr + rot @ v) for v in corners_local]
        self.add_poly([pts[0], pts[3], pts[2], pts[1]], mb, tuple(rot @ Vector((0, 0, -1))))
        self.add_poly([pts[4], pts[5], pts[6], pts[7]], mt, tuple(rot @ Vector((0, 0,  1))))
        self.add_poly([pts[0], pts[1], pts[5], pts[4]], m_side, tuple(rot @ Vector((0, -1, 0))))
        self.add_poly([pts[2], pts[3], pts[7], pts[6]], m_side, tuple(rot @ Vector((0,  1, 0))))
        self.add_poly([pts[3], pts[0], pts[4], pts[7]], m_side, tuple(rot @ Vector((-1, 0, 0))))
        self.add_poly([pts[1], pts[2], pts[6], pts[5]], m_side, tuple(rot @ Vector(( 1, 0, 0))))

    def add_aabb(self, x0, x1, y0, y1, z0, z1, m_side, m_top=None, m_bot=None, m_front=None, m_back=None):
        if x1 - x0 < 0.008 or y1 - y0 < 0.008 or z1 - z0 < 0.008:
            return
        mt = m_side if m_top is None else m_top
        mb = m_side if m_bot is None else m_bot
        mf = m_side if m_front is None else m_front
        mk = m_side if m_back is None else m_back
        self.add_poly([(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)], mb, (0.0, 0.0, -1.0))
        self.add_poly([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], mt, (0.0, 0.0,  1.0))
        self.add_poly([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], mf, (0.0, -1.0, 0.0))
        self.add_poly([(x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)], mk, (0.0,  1.0, 0.0))
        self.add_poly([(x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)], m_side, (-1.0, 0.0, 0.0))
        self.add_poly([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], m_side, ( 1.0, 0.0, 0.0))

    def add_panel_wall_x(self, x0, x1, y0, y1, z0, z1, ox0, ox1, oz0, oz1, m_ext, m_int, ext_is_front=True, has_transom=True, has_sill=True):
        y_ext = y0 if ext_is_front else y1
        y_int = y1 if ext_is_front else y0
        ny_ext = -1.0 if ext_is_front else 1.0
        ny_int = -ny_ext
        bw = max(0.2, x1 - x0)
        fh = max(0.2, z1 - z0)

        segs = []
        if ox0 > x0 + 0.02:
            segs.append((x0, ox0, z0, z1))
        if ox1 < x1 - 0.02:
            segs.append((ox1, x1, z0, z1))
        if oz0 > z0 + 0.02:
            segs.append((ox0, ox1, z0, oz0))
        if oz1 < z1 - 0.02:
            segs.append((ox0, ox1, oz1, z1))

        for sax, sbx, saz, sbz in segs:
            u0, u1 = (sax - x0) / bw, (sbx - x0) / bw
            v0, v1 = (saz - z0) / fh, (sbz - z0) / fh
            if m_ext in (0, 1):
                if ext_is_front:
                    self.add_poly([(sax, y_ext, saz), (sbx, y_ext, saz), (sbx, y_ext, sbz), (sax, y_ext, sbz)], m_ext, (0.0, -1.0, 0.0), [(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
                else:
                    self.add_poly([(sbx, y_ext, saz), (sax, y_ext, saz), (sax, y_ext, sbz), (sbx, y_ext, sbz)], m_ext, (0.0,  1.0, 0.0), [(1 - u1, v0), (1 - u0, v0), (1 - u0, v1), (1 - u1, v1)])
                self.add_poly([(sax, y_int, saz), (sbx, y_int, saz), (sbx, y_int, sbz), (sax, y_int, sbz)], m_int, (0.0, ny_int, 0.0))
                self.add_poly([(sax, y0, saz), (sax, y1, saz), (sbx, y1, saz), (sbx, y0, saz)], 2, (0.0, 0.0, -1.0))
                self.add_poly([(sax, y0, sbz), (sbx, y0, sbz), (sbx, y1, sbz), (sax, y1, sbz)], 2, (0.0, 0.0,  1.0))
                self.add_poly([(sax, y1, saz), (sax, y0, saz), (sax, y0, sbz), (sax, y1, sbz)], 2, (-1.0, 0.0, 0.0))
                self.add_poly([(sbx, y0, saz), (sbx, y1, saz), (sbx, y1, sbz), (sbx, y0, sbz)], 2, ( 1.0, 0.0, 0.0))
            else:
                mf = m_ext if ext_is_front else m_int
                mk = m_int if ext_is_front else m_ext
                self.add_aabb(sax, sbx, y0, y1, saz, sbz, m_ext, m_front=mf, m_back=mk)

        ry0 = (y0 + 0.12) if ext_is_front else (y1 - 0.22)
        ry1 = (y0 + 0.22) if ext_is_front else (y1 - 0.12)
        j = 0.065
        self.add_aabb(ox0, ox0 + j, ry0, ry1, oz0, oz1, 8)
        self.add_aabb(ox1 - j, ox1, ry0, ry1, oz0, oz1, 8)
        self.add_aabb(ox0, ox1, ry0, ry1, oz1 - j, oz1, 8)
        if oz0 > z0 + 0.18:
            self.add_aabb(ox0, ox1, ry0, ry1, oz0, oz0 + j, 8)
            if has_sill:
                sy0 = (y0 - 0.09) if ext_is_front else (y1 - 0.02)
                sy1 = (y0 + 0.02) if ext_is_front else (y1 + 0.09)
                self.add_aabb(ox0 - 0.08, ox1 + 0.08, sy0, sy1, oz0 - 0.05, oz0 + 0.02, 10)
        if has_transom and (oz1 - oz0) >= 1.35:
            zt_bar = oz1 - 0.40
            x_mid = 0.5 * (ox0 + ox1)
            self.add_aabb(ox0 + j, ox1 - j, ry0 + 0.01, ry1 - 0.01, zt_bar - 0.03, zt_bar + 0.03, 8)
            self.add_aabb(x_mid - 0.03, x_mid + 0.03, ry0 + 0.01, ry1 - 0.01, zt_bar + 0.03, oz1 - j, 8)

    def add_soviet_balcony(self, xc, y_wall, outward_sign, z_fl, width=3.55, depth=1.38, screen_mat=9):
        x0, x1 = xc - width * 0.5, xc + width * 0.5
        if outward_sign < 0:
            ya, yb = y_wall - depth, y_wall
            yp0, yp1 = ya, ya + 0.09
        else:
            ya, yb = y_wall, y_wall + depth
            yp0, yp1 = yb - 0.09, yb
        self.add_aabb(x0, x1, ya, yb, z_fl - 0.16, z_fl + 0.02, 2, m_top=6, m_bot=7)
        for px in (x0 + 0.08, xc, x1 - 0.08):
            self.add_aabb(px - 0.025, px + 0.025, yp0 + 0.01, yp1 - 0.01, z_fl + 0.02, z_fl + 1.06, 12)
        self.add_aabb(x0, x1, yp0, yp1, z_fl + 0.10, z_fl + 0.96, screen_mat)
        self.add_aabb(x0, x0 + 0.09, ya, yb, z_fl + 0.10, z_fl + 0.96, screen_mat)
        self.add_aabb(x1 - 0.09, x1, ya, yb, z_fl + 0.10, z_fl + 0.96, screen_mat)
        self.add_aabb(x0 - 0.02, x1 + 0.02, yp0 - 0.02, yp1 + 0.02, z_fl + 1.02, z_fl + 1.08, 12)
        self.add_aabb(x0 - 0.02, x0 + 0.09, ya, yb, z_fl + 1.02, z_fl + 1.08, 12)
        self.add_aabb(x1 - 0.09, x1 + 0.02, ya, yb, z_fl + 1.02, z_fl + 1.08, 12)

    def add_bent_rebar(self, p_start, dir_vec, length, bend_vec, radius=0.024, mat_idx=12):
        p0 = Vector(p_start)
        d0 = Vector(dir_vec).normalized()
        bv = Vector(bend_vec)
        pts_c = [
            p0,
            p0 + d0 * (length * 0.42),
            p0 + d0 * (length * 0.76) + bv * (length * 0.22),
            p0 + d0 * length + bv * (length * 0.52),
        ]
        up = Vector((0.0, 0.0, 1.0)) if abs(d0.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        u_ax = d0.cross(up).normalized()
        v_ax = d0.cross(u_ax).normalized()
        dirs = [(-u_ax - v_ax), (u_ax - v_ax), (u_ax + v_ax), (-u_ax + v_ax)]
        rings = [[tuple(pc + dv * radius) for dv in dirs] for pc in pts_c]
        out_nrms = [tuple((dirs[k] + dirs[(k + 1) % 4]).normalized()) for k in range(4)]
        for s in range(len(rings) - 1):
            r0, r1 = rings[s], rings[s + 1]
            for k in range(4):
                kn = (k + 1) % 4
                self.add_poly([r0[k], r0[kn], r1[kn], r1[k]], mat_idx, out_nrms[k])
        self.add_poly(rings[-1], mat_idx, tuple(d0))

    def add_jagged_slab(self, cx, cy, cz, span_x, span_y, thick, rx_deg, ry_deg, rz_deg, m_top, m_rim=2, m_bot=7, seed=1, n_rebar=7):
        rng = random.Random(seed)
        rot = Euler((math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)), "XYZ").to_matrix()
        ctr = Vector((cx, cy, cz))
        n_top = tuple(rot @ Vector((0.0, 0.0, 1.0)))
        n_bot = tuple(rot @ Vector((0.0, 0.0, -1.0)))
        n_pts = 10
        top_ring, bot_ring, out_dirs = [], [], []
        for i in range(n_pts):
            ang = (2.0 * math.pi * i) / n_pts + rng.uniform(-0.15, 0.15)
            rad_mul = rng.uniform(0.70, 1.05)
            lx = math.cos(ang) * (span_x * 0.5) * rad_mul
            ly = math.sin(ang) * (span_y * 0.5) * rad_mul
            top_ring.append(tuple(ctr + rot @ Vector((lx, ly, thick * 0.5))))
            bot_ring.append(tuple(ctr + rot @ Vector((lx * 0.97, ly * 0.97, -thick * 0.5))))
            out_dirs.append((rot @ Vector((math.cos(ang), math.sin(ang), 0.0))).normalized())

        tc = tuple(ctr + rot @ Vector((0.0, 0.0, thick * 0.5)))
        bc = tuple(ctr + rot @ Vector((0.0, 0.0, -thick * 0.5)))
        for i in range(n_pts):
            inext = (i + 1) % n_pts
            self.add_poly([tc, top_ring[i], top_ring[inext]], m_top, n_top)
            self.add_poly([bc, bot_ring[inext], bot_ring[i]], m_bot, n_bot)
            n_edge = tuple((out_dirs[i] + out_dirs[inext]).normalized())
            self.add_poly([bot_ring[i], bot_ring[inext], top_ring[inext], top_ring[i]], m_rim, n_edge)

        for _ in range(n_rebar):
            idx_e = rng.randrange(n_pts)
            p_mid = 0.5 * (Vector(top_ring[idx_e]) + Vector(bot_ring[idx_e]))
            b_vec = Vector((rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), rng.uniform(-0.5, 0.25)))
            self.add_bent_rebar(p_mid, out_dirs[idx_e], rng.uniform(0.55, 1.40), b_vec, radius=0.024, mat_idx=12)

    def add_displaced_rubble_mound(self, x0, x1, y0, y1, z_base, z_peak, nx=26, ny=16, seed=42, m_rubble=11):
        """Displaced rubble heap textured with genuine Pripyat shattered concrete `crete_beton_lom` (`11`)!"""
        rng = random.Random(seed)
        phases = [(rng.uniform(0.35, 1.15), rng.uniform(0.35, 1.15), rng.uniform(0, 6.28), rng.uniform(0.35, 0.90)) for _ in range(7)]
        xs = np.linspace(x0, x1, nx + 1)
        ys = np.linspace(y0, y1, ny + 1)
        xc, yc = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        rx, ry = max(0.5, 0.5 * (x1 - x0)), max(0.5, 0.5 * (y1 - y0))

        grid = [[None] * (ny + 1) for _ in range(nx + 1)]
        for ix, xv in enumerate(xs):
            for iy, yv in enumerate(ys):
                ux, uy = abs(xv - xc) / rx, abs(yv - yc) / ry
                falloff = max(0.0, 1.0 - max(ux ** 2.4, uy ** 2.2))
                n_val = sum(amp * math.sin(xv * fx + ph) * math.cos(yv * fy - ph * 0.7) for fx, fy, ph, amp in phases)
                crag = 0.52 * abs(math.sin(xv * 0.62 + yv * 0.48)) + 0.32 * abs(math.cos(xv * 1.35 - yv * 1.15))
                zv = (z_base - 0.40) if falloff <= 0.001 else (z_base + (z_peak - z_base) * (falloff ** 0.62) * (0.68 + 0.22 * crag) + n_val * 0.38 * falloff)
                grid[ix][iy] = (float(xv), float(yv), float(zv))

        for ix in range(nx):
            for iy in range(ny):
                self.add_poly([grid[ix][iy], grid[ix + 1][iy], grid[ix + 1][iy + 1], grid[ix][iy + 1]], m_rubble, (0.0, 0.0, 1.0))
        zb = z_base - 0.40
        self.add_poly([(x0, y0, zb), (x0, y1, zb), (x1, y1, zb), (x1, y0, zb)], m_rubble, (0.0, 0.0, -1.0))

    def export_fbx(self, name, bpy_mats, recenter_pivot=None):
        if not self.faces:
            return None
        bm = bmesh.new()
        used_map = {}
        local_mats = []
        uv_lay = bm.loops.layers.uv.new("UVMap")

        all_pts = np.array([pt for pts, _, _, _ in self.faces for pt in pts], dtype=np.float64)
        ctr = np.array(recenter_pivot, dtype=np.float64) if recenter_pivot is not None else 0.5 * (all_pts.min(axis=0) + all_pts.max(axis=0))

        for pts, mi, exp_nrm, custom_uvs in self.faces:
            if mi not in used_map:
                used_map[mi] = len(local_mats)
                local_mats.append(mi)
            lmi = used_map[mi]
            bvs = [bm.verts.new((vx - ctr[0], vy - ctr[1], vz - ctr[2])) for vx, vy, vz in pts]
            try:
                f = bm.faces.new(bvs)
                f.material_index = lmi
            except ValueError:
                continue

            if custom_uvs is not None:
                for loop, uv_pt in zip(f.loops, custom_uvs):
                    loop[uv_lay].uv = uv_pt
            else:
                ax, ay, az = abs(exp_nrm[0]), abs(exp_nrm[1]), abs(exp_nrm[2])
                sc_uv = 3.2 if mi == 11 else 2.6
                for loop, (ox, oy, oz) in zip(f.loops, pts):
                    if az >= ax and az >= ay:
                        u, v = ox / sc_uv, oy / sc_uv
                    elif ax >= ay:
                        u, v = oy / sc_uv, oz / sc_uv
                    else:
                        u, v = ox / sc_uv, oz / sc_uv
                    loop[uv_lay].uv = (u, v)

        bm.normal_update()
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()

        mnames = []
        for g_mi in local_mats:
            me.materials.append(bpy_mats[g_mi])
            mnames.append(MAT_NAMES[g_mi])

        ob = bpy.data.objects.new(name, me)
        bpy.context.collection.objects.link(ob)
        bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        out_fbx = os.path.join(OUT_DIR, f"{name}.fbx")
        bpy.ops.export_scene.fbx(
            filepath=out_fbx,
            use_selection=True,
            apply_scale_options="FBX_SCALE_ALL",
            axis_forward="-Z",
            axis_up="Y",
            use_mesh_modifiers=False,
            mesh_smooth_type="OFF",
            path_mode="STRIP",
        )
        fcnt = len(me.polygons)
        bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.meshes.remove(me)
        return {
            "name": name,
            "fbx": out_fbx.replace("\\", "/"),
            "pivot_m": [round(float(ctr[0]), 4), round(float(ctr[1]), 4), round(float(ctr[2]), 4)],
            "materials": mnames,
            "faces": fcnt,
        }


def build_p9_88_breached_facades(bpy_mats, orig_manifest):
    """Matches upgraded `P9_88` (`86.0m x 15.2m`) exact pivots, panel UVs, and Soviet ceramic-tile vertical balcony stacks!"""
    FH = 3.20
    half_L = 43.0
    half_W = 7.60
    tier_ranges = [(0, 3), (3, 6), (6, 9)]

    orig_pivots = {}
    for w_d in orig_manifest["archetypes"]["P9_88"]["wings"].values():
        for fc in w_d["facade_chunks"]:
            orig_pivots[fc["name"]] = fc["local_offset_m"]

    results = []
    for w_num in (1, 2):
        wx0 = -half_L if w_num == 1 else 0.0
        wx1 = 0.0 if w_num == 1 else half_L
        w_len = wx1 - wx0
        n_bays = max(4, int(round(w_len / 5.4)))
        bay_w = w_len / float(n_bays)
        stair_bay = n_bays // 2
        breach_bays = {1, 2}

        for side in ("Front", "Back"):
            is_front = (side == "Front")
            y0_w = -half_W if is_front else (half_W - 0.34)
            y1_w = (-half_W + 0.34) if is_front else half_W
            out_s = -1 if is_front else +1

            for t_idx, (fl_a, fl_b) in enumerate(tier_ranges):
                orig_name = f"P9_88_W{w_num}_Apt_{side}_T{t_idx+1}"
                breach_name = f"SM_BC2_{orig_name}_Breach"
                ms = MeshSculptor()
                rng = random.Random(hash(breach_name) & 0xFFFFFFFF)

                for fl in range(fl_a, fl_b):
                    z0 = fl * FH
                    z1 = (fl + 1) * FH
                    is_mid_blast_floor = (fl in (fl_a, fl_a + 1))

                    for b_i in range(n_bays):
                        bx0 = wx0 + b_i * bay_w
                        bx1 = bx0 + bay_w
                        bxc = 0.5 * (bx0 + bx1)

                        if b_i == stair_bay:
                            if is_front and fl == 0:
                                ms.add_panel_wall_x(bx0, bx1, y0_w, y1_w, z0, z1, bxc - 0.95, bxc + 0.95, z0, z0 + 2.45, 2, 4, ext_is_front=True, has_transom=False, has_sill=False)
                            else:
                                ms.add_panel_wall_x(bx0, bx1, y0_w, y1_w, z0, z1, bxc - 0.88, bxc + 0.88, z0 + 0.85, z0 + 2.38, 0, 4, ext_is_front=is_front, has_transom=True)
                            continue

                        if b_i < n_bays - 1 and (b_i + 1) != stair_bay:
                            if not (is_mid_blast_floor and (b_i in breach_bays and (b_i + 1) in breach_bays)):
                                if is_front:
                                    ms.add_aabb(bx1 - 0.10, bx1 + 0.10, -half_W + 0.34, -1.85, z0, z1, 3)
                                else:
                                    ms.add_aabb(bx1 - 0.10, bx1 + 0.10, 1.85, half_W - 0.34, z0, z1, 3)

                        has_bal = (fl >= 1) and ((b_i % 2 == 1) if is_front else ((b_i % 2 == 0) and b_i not in (0, n_bays - 1)))

                        if b_i not in breach_bays or not is_mid_blast_floor:
                            if has_bal:
                                ms.add_panel_wall_x(bx0, bx1, y0_w, y1_w, z0, z1, bxc - 0.72, bxc + 0.72, z0 + 0.04, z0 + 2.38, 0, 3, ext_is_front=is_front, has_transom=True, has_sill=False)
                                ms.add_soviet_balcony(bxc, (-half_W if is_front else half_W), out_s, z0, width=min(3.55, bay_w - 0.60), depth=1.38, screen_mat=9)
                            else:
                                ms.add_panel_wall_x(bx0, bx1, y0_w, y1_w, z0, z1, bxc - 0.98, bxc + 0.98, z0 + 0.88, z0 + 2.38, 0, 3, ext_is_front=is_front, has_transom=True, has_sill=True)
                        else:
                            # Jagged Bad Company 2 Concrete Blast Crater with 26+ bent steel rebar rods!
                            n_teeth = 7
                            step_x = bay_w / float(n_teeth)
                            yc_w = 0.5 * (y0_w + y1_w)
                            for ti in range(n_teeth):
                                txc = bx0 + (ti + 0.5) * step_x
                                edge_f = abs((ti + 0.5) / n_teeth - 0.5) * 2.0
                                bot_h = (0.18 + 0.72 * (edge_f ** 1.7)) * rng.uniform(0.65, 1.25)
                                top_h = (0.16 + 0.68 * (edge_f ** 1.6)) * rng.uniform(0.65, 1.25)
                                if b_i == 1 and ti < 2:
                                    bot_h = max(bot_h, 1.15 * (1.0 - ti * 0.3))
                                    top_h = max(top_h, 0.95 * (1.0 - ti * 0.3))
                                if b_i == 2 and ti >= n_teeth - 2:
                                    k_e = ti - (n_teeth - 2)
                                    bot_h = max(bot_h, 0.45 + 0.65 * k_e)
                                    top_h = max(top_h, 0.45 + 0.55 * k_e)

                                ms.add_oriented_box(txc, yc_w, z0 + bot_h * 0.5, step_x * 0.98, 0.36, bot_h, rng.uniform(-6, 6), rng.uniform(-9, 9), rng.uniform(-5, 5), m_side=0, m_top=11, m_bot=2)
                                ms.add_oriented_box(txc, yc_w, z1 - top_h * 0.5, step_x * 0.98, 0.36, top_h, rng.uniform(-6, 6), rng.uniform(-9, 9), rng.uniform(-5, 5), m_side=0, m_top=2, m_bot=11)
                                if ti % 2 == 0:
                                    ms.add_bent_rebar((txc, yc_w, z0 + bot_h), (rng.uniform(-0.35, 0.35), out_s * rng.uniform(0.25, 0.75), rng.uniform(0.55, 1.0)), rng.uniform(0.55, 1.15), (rng.uniform(-0.3, 0.3), out_s * 0.35, -0.35))
                                    ms.add_bent_rebar((txc, yc_w, z1 - top_h), (rng.uniform(-0.35, 0.35), out_s * rng.uniform(0.2, 0.6), rng.uniform(-1.0, -0.45)), rng.uniform(0.50, 1.05), (rng.uniform(-0.3, 0.3), out_s * 0.3, -0.25))

                            if has_bal and b_i == 1:
                                y_bal = (-half_W - 0.55) if is_front else (half_W + 0.55)
                                ms.add_jagged_slab(bx0 + 1.1, y_bal, z0 - 0.18, 2.1, 1.25, 0.18, 18.0 * out_s, 14.0, 8.0, m_top=6, m_rim=11, seed=fl * 31 + w_num, n_rebar=5)
                                ms.add_oriented_box(bx0 + 1.0, y_bal + out_s * 0.52, z0 + 0.15, 1.85, 0.09, 0.86, 26.0 * out_s, 18.0, 10.0, 9)

                piv = orig_pivots[orig_name]
                inf = ms.export_fbx(breach_name, bpy_mats, recenter_pivot=piv)
                inf["replaces_mesh"] = orig_name
                results.append(inf)
    return results


def build_dom_byta_breach_collar(bpy_mats):
    ms = MeshSculptor()
    rng = random.Random(2009)
    W, H = 7.4, 4.3
    n_seg = 22
    for i in range(n_seg):
        ang = (2.0 * math.pi * i) / n_seg
        ca, sa = math.cos(ang), math.sin(ang)
        px, pz = ca * (W * 0.46), sa * (H * 0.46)
        in_x, in_z = -ca, -sa
        tlen = rng.uniform(0.65, 1.40)
        ms.add_oriented_box(px + in_x * tlen * 0.35, rng.uniform(-0.16, 0.16), pz + in_z * tlen * 0.35, rng.uniform(0.75, 1.30), rng.uniform(0.38, 0.65), rng.uniform(0.55, 1.05), rng.uniform(-18, 18), rng.uniform(-24, 24), rng.uniform(-18, 18), m_side=(14 if i % 4 == 0 else 11), m_top=11, m_bot=2)
        ms.add_bent_rebar((px + in_x * 0.45, 0.0, pz + in_z * 0.45), (in_x + rng.uniform(-0.2, 0.2), rng.uniform(-0.45, 0.45), in_z + rng.uniform(-0.2, 0.2)), rng.uniform(0.75, 1.50), (0.0, rng.uniform(-0.4, 0.4), -0.45))
    return ms.export_fbx("SM_BC2_DB_BreachCollar", bpy_mats, recenter_pivot=(0.0, 0.0, 0.0))


def build_p9_88_seam_scar(bpy_mats):
    ms = MeshSculptor()
    rng = random.Random(909)
    FH = 3.20
    half_W = 7.60
    for fl in range(9):
        z0 = fl * FH
        for k in range(5):
            yc = -half_W + 1.52 + k * 3.04
            shelf_w = rng.uniform(0.85, 1.80)
            ms.add_jagged_slab(0.0, yc, z0 - 0.08, shelf_w * 2.0, 3.1, 0.24, rng.uniform(-4, 4), rng.uniform(-6, 6), rng.uniform(-12, 12), m_top=5, m_rim=11, m_bot=7, seed=fl * 19 + k, n_rebar=4)
        for y_wall in (-half_W + 0.25, -1.18, 1.18, half_W - 0.25):
            ms.add_oriented_box(rng.uniform(-0.22, 0.22), y_wall, z0 + FH * 0.5, rng.uniform(0.75, 1.40), 0.34, FH * 0.95, rng.uniform(-3, 3), rng.uniform(-5, 5), rng.uniform(-8, 8), m_side=(3 if abs(y_wall) < 3.0 else 11), m_top=11, m_bot=2)
    return ms.export_fbx("SM_BC2_P9_88_SeamScar", bpy_mats, recenter_pivot=(0.0, 0.0, 0.0))


def build_p9_88_wing_ruin_piles(bpy_mats):
    results = []
    half_W = 7.60
    for w_num in (1, 2):
        wx0 = -43.0 if w_num == 1 else 0.0
        wx1 = 0.0 if w_num == 1 else 43.0
        wxc = 0.5 * (wx0 + wx1)
        ms = MeshSculptor()
        rng = random.Random(1986 + w_num * 73)

        # 1) Crushed concrete rubble mound (`crete_beton_lom`)
        ms.add_displaced_rubble_mound(wx0 - 2.6, wx1 + 2.6, -half_W - 3.0, half_W + 3.0, z_base=0.0, z_peak=5.3, nx=26, ny=14, seed=400 + w_num, m_rubble=11)

        # 2) Standing jagged 1st-floor concrete perimeter stumps with bent rebar
        for side_y in (-half_W + 0.2, half_W - 0.2):
            for k in range(11):
                sx = wx0 + 1.95 + k * 3.9 + rng.uniform(-0.35, 0.35)
                sh = rng.uniform(1.4, 3.8)
                ms.add_oriented_box(sx, side_y, sh * 0.5 - 0.2, rng.uniform(2.2, 3.6), 0.42, sh, rng.uniform(-7, 7), rng.uniform(-6, 6), rng.uniform(-8, 8), m_side=(0 if k % 2 == 0 else 2), m_top=11, m_bot=2)
                for _ in range(3):
                    ms.add_bent_rebar((sx + rng.uniform(-1.0, 1.0), side_y, sh - 0.25), (rng.uniform(-0.35, 0.35), rng.uniform(-0.35, 0.35), 1.0), rng.uniform(0.7, 1.45), (rng.uniform(-0.4, 0.4), rng.uniform(-0.4, 0.4), -0.35))

        # 3) Pancaked concrete floor & roof slabs at natural 8..22 deg slump angles
        for layer in range(3):
            z_lay = 2.0 + layer * 1.32
            for s_i in range(6):
                sx = wx0 + 3.7 + s_i * 7.0 + rng.uniform(-1.3, 1.3)
                sy = rng.uniform(-3.5, 3.5)
                is_roof = (layer == 2 and s_i % 2 == 0)
                ms.add_jagged_slab(sx, sy, z_lay + rng.uniform(-0.25, 0.40), rng.uniform(6.4, 10.2), rng.uniform(5.6, 9.2), 0.28, rng.uniform(-19, 19), rng.uniform(-15, 15), rng.uniform(-35, 35), m_top=(13 if is_roof else (5 if s_i % 2 == 0 else 6)), m_rim=11, m_bot=7, seed=w_num * 97 + layer * 17 + s_i, n_rebar=7)

        # 4) Shattered white/red precast facade panels + weathered ceramic-tile Soviet balcony screens
        for f_i in range(14):
            fx = rng.uniform(wx0 - 1.4, wx1 + 1.4)
            fy = rng.choice([-1, 1]) * rng.uniform(3.0, 8.4)
            fz = rng.uniform(1.3, 4.3)
            ms.add_jagged_slab(fx, fy, fz, rng.uniform(3.8, 6.0), rng.uniform(2.6, 3.5), 0.26, rng.uniform(-24, 24), rng.uniform(-20, 20), rng.uniform(0, 180), m_top=(1 if f_i % 5 == 0 else 0), m_rim=11, m_bot=3, seed=700 + w_num * 31 + f_i, n_rebar=5)
            if f_i % 2 == 0:
                ms.add_oriented_box(fx + rng.uniform(-1.1, 1.1), fy + rng.uniform(-0.7, 0.7), fz + 0.50, rng.uniform(2.2, 3.2), rng.uniform(0.85, 1.25), 0.14, rng.uniform(-25, 25), rng.uniform(-22, 22), rng.uniform(0, 180), (9 if f_i % 4 == 0 else 10))

        for st_i in range(2):
            ms.add_oriented_box(wxc + (st_i - 0.5) * 9.0, rng.uniform(-2.0, 2.0), 4.5, 1.45, 3.8, 0.35, 20.0, -14.0, rng.uniform(-40, 40), 2, m_top=6)
        ms.add_oriented_box(wxc + 2.5, 1.2, 5.6, 0.12, 0.12, 4.2, 68.0, 24.0, 35.0, 12)

        inf = ms.export_fbx(f"SM_BC2_Ruin_P9_88_W{w_num}", bpy_mats, recenter_pivot=(wxc, 0.0, 0.0))
        inf["wing"] = w_num
        results.append(inf)
    return results


def build_dom_byta_ruin_pile(bpy_mats):
    ms = MeshSculptor()
    rng = random.Random(1979)
    hy = 21.2
    ms.add_aabb(-27.6, 27.6, -24.6, 24.6, -9.2, -0.25, 2, m_top=11, m_bot=2)
    ms.add_displaced_rubble_mound(-28.2, 28.2, -24.2, 24.2, z_base=-0.25, z_peak=6.6, nx=28, ny=24, seed=512, m_rubble=11)

    for ix in range(-3, 4):
        for sy in (-hy + 1.2, hy - 1.2):
            px = ix * 7.4 + rng.uniform(-0.5, 0.5)
            ph = rng.uniform(2.2, 5.0)
            ms.add_oriented_box(px, sy, ph * 0.5 - 0.3, 1.15, 1.15, ph, rng.uniform(-8, 8), rng.uniform(-8, 8), rng.uniform(-12, 12), 2, m_top=11)
            for _ in range(4):
                ms.add_bent_rebar((px, sy, ph - 0.35), (rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 1.0), rng.uniform(0.9, 1.8), (rng.uniform(-0.4, 0.4), rng.uniform(-0.4, 0.4), -0.4))

    for layer in range(3):
        z_l = 2.3 + layer * 1.50
        for k in range(9):
            ang = k * 0.72 + layer * 0.4
            rad = rng.uniform(4.0, 17.2)
            sx, sy = math.cos(ang) * rad * 1.15, math.sin(ang) * rad * 0.92
            is_gofra = (k % 3 == 0)
            is_roof = (layer == 2 and k % 2 == 1)
            ms.add_jagged_slab(sx, sy, z_l + rng.uniform(-0.3, 0.5), rng.uniform(7.5, 12.2), rng.uniform(6.5, 10.5), 0.34, rng.uniform(-18, 18), rng.uniform(-16, 16), rng.uniform(0, 180), m_top=(14 if is_gofra else (13 if is_roof else 6)), m_rim=11, m_bot=7, seed=880 + layer * 29 + k, n_rebar=8)

    ms.add_oriented_box(2.0, -1.5, 6.4, 0.28, 0.28, 9.5, 76.0, 18.0, 42.0, 12)
    ms.add_oriented_box(-4.5, 3.0, 5.9, 0.24, 0.24, 7.8, -72.0, 25.0, -28.0, 12)
    return ms.export_fbx("SM_BC2_Ruin_DomByta", bpy_mats, recenter_pivot=(0.0, 0.0, 0.0))


def build_billboard_quad(bpy_mats):
    ms = MeshSculptor()
    ms.add_poly(
        [(0.0, -0.5, -0.5), (0.0, 0.5, -0.5), (0.0, 0.5, 0.5), (0.0, -0.5, 0.5)],
        mat_idx=0,
        exp_nrm=(1.0, 0.0, 0.0),
        uvs=[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
    )
    return ms.export_fbx("SM_BC2_BillboardQuad", bpy_mats, recenter_pivot=(0.0, 0.0, 0.0))


def main():
    _clear_scene()
    bpy_mats = [bpy.data.materials.new(name=mn) for mn in MAT_NAMES]
    with open(os.path.join(READY_DIR, "residential_kit", "residential_kit_manifest.json"), "r", encoding="utf-8") as f:
        orig_res_mf = json.load(f)

    meshes = []
    meshes.append(build_billboard_quad(bpy_mats))
    meshes.extend(build_p9_88_breached_facades(bpy_mats, orig_res_mf))
    meshes.append(build_dom_byta_breach_collar(bpy_mats))
    meshes.append(build_p9_88_seam_scar(bpy_mats))
    meshes.extend(build_p9_88_wing_ruin_piles(bpy_mats))
    meshes.append(build_dom_byta_ruin_pile(bpy_mats))

    out_mf = os.path.join(OUT_DIR, "bc2_showcase_manifest.json")
    with open(out_mf, "w", encoding="utf-8") as f:
        json.dump({"meshes": meshes}, f, indent=2)
    print(f"BC2_BLENDER_SHOWCASE_V2_DONE=1 count={len(meshes)} total_faces={sum(m['faces'] for m in meshes)}", flush=True)


if __name__ == "__main__":
    main()
