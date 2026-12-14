# -*- coding: utf-8 -*-
"""
Blender 5.2 Generator for High-Detail Realistic Military UAV/USV/UGV & Emplacement Meshes:
Generates 13 photoreal-proportioned FBX meshes in `D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/defense_kit/`
mapped cleanly onto the weathered 1024x1024 PBR Atlas (`M_Def_Military_PBR` + micro strobes):

  1. SM_Def_DroneGeneral       : Strategic twin-boom MALE UAV (~5.8m wingspan, Orion / Bayraktar TB2 class)
  2. SM_Def_SquadLeader        : Tactical Recon & Relay Group-Leader UAV (~3.0m span, Orlan-10 / ZALA class)
  3. SM_Def_Loitering_Wing     : Delta-wing kamikaze UAV (~2.5m span, Geran-2 / Shahed class)
  4. SM_Def_FPV_Kamikaze       : Carbon X-frame quad FPV w/ PG-7VL warhead (~0.9m span, zero neon rotors!)
  5. SM_Def_UGV_Ground         : Tracked armored combat UGV w/ 30mm turret & ATGMs (~3.1m long)
  6. SM_Def_USV_Naval          : Chined stealth wave-piercing naval kamikaze USV (~5.4m long, Magura V5 class)
  7. SM_Def_Artillery_Howitzer : Towed D-30 122mm field howitzer w/ split trails, gun shield & ammo crates
  8. SM_Def_Emplace_Infantry   : Curved sandbag machine-gun emplacement + PKM bipod weapon
  9. SM_Def_Emplace_AA         : Twin-barrel ZU-23 anti-aircraft tripod emplacement + sandbag nest
 10. SM_Def_Emplace_EW         : Tactical C-UAS EW jammer rack + telescopic directional Yagi mast
 11. SM_Def_Emplace_AT         : Coastal Kornet ATGM tripod emplacement behind sandbag breastwork
 12. SM_Def_Tracer             : Crisp slender projectile tracer (`1.60m x 0.045m x 0.045m`)
 13. SM_Def_EW_Ring            : Low-overdraw thin EW perimeter band (`r=1.0m, h=0.04m`)
"""

import json
import math
import os
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

OUT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\defense_kit"
os.makedirs(OUT_DIR, exist_ok=True)

# Material IDs bound in ue4_import_defense_kit.py
MAT_NAMES = [
    "M_Def_Military_PBR",     # 0 - Textured 6-tile weathered PBR metal/camo/carbon/canvas/optics
    "M_Def_Strobe_Red",       # 1 - Tiny aviation/nav micro-strobe
    "M_Def_Strobe_Amber",     # 2 - Tiny recon relay LED
    "M_Def_Strobe_Cyan",      # 3 - Tiny EW rack indicator LED
    "M_Def_Tracer_Warm",      # 4 - Warm ballistic tracer
    "M_Def_EW_Dome",          # 5 - Low-opacity subtle EW perimeter band
]

# Normalized UV tile rects (u0, u1, v0, v1) inside T_Def_MilAtlas_* (with safe inner margins)
TILE_DARK_SLATE  = (0.02, 0.48, 0.68, 0.98)
TILE_RECON_CAMO  = (0.52, 0.98, 0.68, 0.98)
TILE_CARBON      = (0.02, 0.48, 0.35, 0.65)
TILE_ARMOR_OLIVE = (0.52, 0.98, 0.35, 0.65)
TILE_NAVAL_GREY  = (0.02, 0.48, 0.02, 0.32)
TILE_SANDBAG     = (0.52, 0.73, 0.18, 0.31)
TILE_OPTICS      = (0.77, 0.98, 0.18, 0.31)
TILE_GUNMETAL    = (0.52, 0.73, 0.02, 0.15)
TILE_WARHEAD_OD  = (0.77, 0.98, 0.02, 0.15)


class UnitBuilder:
    """Analytical outward-normal mesh builder with clean atlas-tile UV mapping."""

    def __init__(self):
        self.faces = []  # (pts_list, mat_idx, tile_rect, exp_normal_xyz, uv_scale)

    def add_poly(self, pts, mat_idx, exp_nrm, tile=TILE_DARK_SLATE, uv_scale=0.32):
        if len(pts) < 3:
            return
        v0, v1, v2 = Vector(pts[0]), Vector(pts[1]), Vector(pts[2])
        cn = (v1 - v0).cross(v2 - v0)
        if cn.length_squared < 1e-12:
            return
        en = Vector(exp_nrm)
        p_out = [tuple(p) for p in pts]
        if cn.dot(en) < 0.0:
            p_out.reverse()
        self.faces.append((p_out, mat_idx, tile, (float(en.x), float(en.y), float(en.z)), float(uv_scale)))

    def add_box(self, cx, cy, cz, sx, sy, sz, mat_idx, tile=TILE_DARK_SLATE, rx=0.0, ry=0.0, rz=0.0, uv_scale=0.35):
        rot = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), "XYZ").to_matrix()
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        c_loc = [
            Vector((-hx, -hy, -hz)), Vector((hx, -hy, -hz)), Vector((hx, hy, -hz)), Vector((-hx, hy, -hz)),
            Vector((-hx, -hy,  hz)), Vector((hx, -hy,  hz)), Vector((hx, hy,  hz)), Vector((-hx, hy,  hz)),
        ]
        c_w = Vector((cx, cy, cz))
        pts = [tuple(c_w + rot @ v) for v in c_loc]
        self.add_poly([pts[0], pts[3], pts[2], pts[1]], mat_idx, tuple(rot @ Vector((0, 0, -1))), tile, uv_scale)
        self.add_poly([pts[4], pts[5], pts[6], pts[7]], mat_idx, tuple(rot @ Vector((0, 0,  1))), tile, uv_scale)
        self.add_poly([pts[0], pts[1], pts[5], pts[4]], mat_idx, tuple(rot @ Vector((0, -1, 0))), tile, uv_scale)
        self.add_poly([pts[2], pts[3], pts[7], pts[6]], mat_idx, tuple(rot @ Vector((0,  1, 0))), tile, uv_scale)
        self.add_poly([pts[3], pts[0], pts[4], pts[7]], mat_idx, tuple(rot @ Vector((-1, 0, 0))), tile, uv_scale)
        self.add_poly([pts[1], pts[2], pts[6], pts[5]], mat_idx, tuple(rot @ Vector(( 1, 0, 0))), tile, uv_scale)

    def add_loft_x(self, sections, mat_idx, tile=TILE_DARK_SLATE, cap_front=True, cap_back=True):
        """
        Lofts elliptical/polygonal cross-sections along X.
        sections: list of (x, cy, cz, hy, hz) ordered from stern (low X) to nose (high X), or 8-pt rings.
        """
        segs = 10
        rings = []
        for x, cy, cz, hy, hz in sections:
            ring = []
            for i in range(segs):
                a = (2.0 * math.pi * i) / segs
                ring.append((x, cy + math.cos(a) * hy, cz + math.sin(a) * hz))
            rings.append((ring, (x, cy, cz)))

        for s_i in range(len(rings) - 1):
            r0, c0 = rings[s_i]
            r1, c1 = rings[s_i + 1]
            for i in range(segs):
                jn = (i + 1) % segs
                am = (2.0 * math.pi * (i + 0.5)) / segs
                nrm = (0.0, math.cos(am), math.sin(am))
                self.add_poly([r0[i], r1[i], r1[jn], r0[jn]], mat_idx, nrm, tile)

        if cap_back:
            r0, c0 = rings[0]
            for i in range(segs):
                jn = (i + 1) % segs
                self.add_poly([c0, r0[jn], r0[i]], mat_idx, (-1.0, 0.0, 0.0), tile)
        if cap_front:
            rf, cf = rings[-1]
            for i in range(segs):
                jn = (i + 1) % segs
                self.add_poly([cf, rf[i], rf[jn]], mat_idx, (1.0, 0.0, 0.0), tile)

    def add_cylinder_axis(self, p0, p1, radius, segs, mat_idx, tile=TILE_GUNMETAL, cap0=True, cap1=True, r1=None):
        v0 = Vector(p0)
        v1 = Vector(p1)
        axis = v1 - v0
        if axis.length < 1e-6:
            return
        d = axis.normalized()
        up = Vector((0, 0, 1)) if abs(d.z) < 0.92 else Vector((1, 0, 0))
        u_ax = d.cross(up).normalized()
        v_ax = d.cross(u_ax).normalized()
        rad1 = radius if r1 is None else r1

        ring0, ring1 = [], []
        for i in range(segs):
            a = (2.0 * math.pi * i) / segs
            ca, sa = math.cos(a), math.sin(a)
            off = u_ax * ca + v_ax * sa
            ring0.append(tuple(v0 + off * radius))
            ring1.append(tuple(v1 + off * rad1))

        for i in range(segs):
            jn = (i + 1) % segs
            am = (2.0 * math.pi * (i + 0.5)) / segs
            en = u_ax * math.cos(am) + v_ax * math.sin(am)
            self.add_poly([ring0[i], ring0[jn], ring1[jn], ring1[i]], mat_idx, tuple(en), tile)

        if cap0 and radius > 1e-4:
            c0 = tuple(v0)
            for i in range(segs):
                self.add_poly([c0, ring0[(i + 1) % segs], ring0[i]], mat_idx, tuple(-d), tile)
        if cap1 and rad1 > 1e-4:
            c1 = tuple(v1)
            for i in range(segs):
                self.add_poly([c1, ring1[i], ring1[(i + 1) % segs]], mat_idx, tuple(d), tile)

    def add_open_band_z(self, radius, z0, z1, segs, mat_idx, tile=TILE_DARK_SLATE):
        """Double-sided low-overdraw open cylinder perimeter band (no caps)."""
        rb, rt = [], []
        for i in range(segs):
            a = (2.0 * math.pi * i) / segs
            x, y = math.cos(a) * radius, math.sin(a) * radius
            rb.append((x, y, z0))
            rt.append((x, y, z1))
        for i in range(segs):
            jn = (i + 1) % segs
            am = (2.0 * math.pi * (i + 0.5)) / segs
            cm, sm = math.cos(am), math.sin(am)
            self.add_poly([rb[i], rb[jn], rt[jn], rt[i]], mat_idx, (cm, sm, 0.0), tile)
            self.add_poly([rb[jn], rb[i], rt[i], rt[jn]], mat_idx, (-cm, -sm, 0.0), tile)

    def add_tapered_wing(self, y0, y1, x_le0, x_te0, x_le1, x_te1, z0, z1, thick, mat_idx, tile=TILE_DARK_SLATE):
        """Swept tapered wing half-panel from root y0 to tip y1."""
        ht = thick * 0.5
        b = [
            (x_te0, y0, z0 - ht), (x_le0, y0, z0 - ht),
            (x_le1, y1, z1 - ht), (x_te1, y1, z1 - ht),
        ]
        t = [
            (x_te0, y0, z0 + ht), (x_le0, y0, z0 + ht),
            (x_le1, y1, z1 + ht), (x_te1, y1, z1 + ht),
        ]
        self.add_poly([t[0], t[1], t[2], t[3]], mat_idx, (0.0, 0.0, 1.0), tile)
        self.add_poly([b[0], b[3], b[2], b[1]], mat_idx, (0.0, 0.0, -1.0), tile)
        self.add_poly([b[1], b[2], t[2], t[1]], mat_idx, (1.0, 0.0, 0.0), tile)
        self.add_poly([b[3], b[0], t[0], t[3]], mat_idx, (-1.0, 0.0, 0.0), tile)
        yn = 1.0 if y1 >= y0 else -1.0
        self.add_poly([b[2], b[3], t[3], t[2]], mat_idx, (0.0, yn, 0.0), tile)
        self.add_poly([b[0], b[1], t[1], t[0]], mat_idx, (0.0, -yn, 0.0), tile)

    def add_sphere_ball(self, cx, cy, cz, r, mat_idx, tile=TILE_OPTICS):
        rings, segs = 5, 10
        grid = []
        for r_i in range(rings + 1):
            phi = -0.5 * math.pi + math.pi * (r_i / rings)
            z = cz + math.sin(phi) * r
            rr = math.cos(phi) * r
            row = [(cx + math.cos(2 * math.pi * s / segs) * rr, cy + math.sin(2 * math.pi * s / segs) * rr, z) for s in range(segs)]
            grid.append(row)
        for r_i in range(rings):
            for s in range(segs):
                sn = (s + 1) % segs
                p00, p10 = grid[r_i][s], grid[r_i][sn]
                p11, p01 = grid[r_i + 1][sn], grid[r_i + 1][s]
                n = (
                    0.25 * (p00[0] + p10[0] + p11[0] + p01[0]) - cx,
                    0.25 * (p00[1] + p10[1] + p11[1] + p01[1]) - cy,
                    0.25 * (p00[2] + p10[2] + p11[2] + p01[2]) - cz,
                )
                self.add_poly([p00, p10, p11, p01], mat_idx, n, tile)

    def export_fbx(self, name, bpy_mats):
        bm = bmesh.new()
        used_map = {}
        local_mats = []
        uv_lay = bm.loops.layers.uv.new("UVMap")

        for pts, mi, tile, exp_nrm, uv_sc in self.faces:
            if mi not in used_map:
                used_map[mi] = len(local_mats)
                local_mats.append(mi)
            lmi = used_map[mi]
            bvs = [bm.verts.new(p) for p in pts]
            try:
                f = bm.faces.new(bvs)
                f.material_index = lmi
            except ValueError:
                continue

            u0, u1, v0, v1 = tile
            du, dv = max(1e-4, u1 - u0), max(1e-4, v1 - v0)
            ax, ay, az = abs(exp_nrm[0]), abs(exp_nrm[1]), abs(exp_nrm[2])

            raw_uv = []
            for ox, oy, oz in pts:
                if az >= ax and az >= ay:
                    ru, rv = ox * uv_sc, oy * uv_sc
                elif ax >= ay:
                    ru, rv = oy * uv_sc, oz * uv_sc
                else:
                    ru, rv = ox * uv_sc, oz * uv_sc
                raw_uv.append((ru, rv))

            # Center polygon UVs cleanly inside tile rect [u0, u1] x [v0, v1] so no bleeding occurs
            mu = sum(u for u, _ in raw_uv) / len(raw_uv)
            mv = sum(v for _, v in raw_uv) / len(raw_uv)
            base_u = math.floor(mu)
            base_v = math.floor(mv)
            for loop, (ru, rv) in zip(f.loops, raw_uv):
                lu = max(0.02, min(0.98, ru - base_u))
                lv = max(0.02, min(0.98, rv - base_v))
                loop[uv_lay].uv = (u0 + lu * du, v0 + lv * dv)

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
        return {"name": name, "fbx": out_fbx.replace("\\", "/"), "materials": mnames, "faces": fcnt}


def _add_sandbag_arc(b: UnitBuilder, r_center: float, z0: float, rows: int, n_segs: int, arc_deg: float):
    """Realistic staggered multi-row double-course sandbag parapet facing +X."""
    for row in range(rows):
        rz0 = z0 + row * 0.22
        rc = rz0 + 0.11
        ang_span = math.radians(arc_deg)
        offset_a = (0.5 / max(1, n_segs)) * ang_span if (row % 2 == 1) else 0.0
        for i in range(n_segs):
            a = -0.5 * ang_span + (i + 0.5) * (ang_span / n_segs) + offset_a * 0.5
            bx = math.cos(a) * r_center
            by = math.sin(a) * r_center
            yaw_deg = math.degrees(a) + 90.0
            b.add_box(bx, by, rc, 0.58, 0.34, 0.21, 0, TILE_SANDBAG, rz=yaw_deg, uv_scale=0.55)


def build_all():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy_mats = [bpy.data.materials.new(mn) for mn in MAT_NAMES]
    results = []

    # 1. SM_Def_DroneGeneral: Orion / Bayraktar TB2 Strategic MALE UAV (~5.8m wingspan, forward +X)
    b = UnitBuilder()
    b.add_loft_x([
        (-1.25, 0.0, 0.05, 0.11, 0.12),
        (-0.30, 0.0, 0.08, 0.24, 0.24),
        ( 0.85, 0.0, 0.08, 0.25, 0.26),
        ( 1.45, 0.0, 0.14, 0.22, 0.24),  # SATCOM nose hump
        ( 2.05, 0.0, 0.02, 0.14, 0.14),
        ( 2.35, 0.0, -0.02, 0.04, 0.05),
    ], 0, TILE_DARK_SLATE)
    # High-aspect swept wings w/ canted winglets & underwing hardpoints
    b.add_tapered_wing( 0.18,  2.85,  0.42, -0.18,  0.14, -0.14, 0.06, 0.12, 0.07, 0, TILE_DARK_SLATE)
    b.add_tapered_wing(-0.18, -2.85,  0.42, -0.18,  0.14, -0.14, 0.06, 0.12, 0.07, 0, TILE_DARK_SLATE)
    b.add_tapered_wing( 2.85,  2.98,  0.14, -0.14,  0.04, -0.18, 0.12, 0.34, 0.04, 0, TILE_DARK_SLATE)
    b.add_tapered_wing(-2.85, -2.98,  0.14, -0.14,  0.04, -0.18, 0.12, 0.34, 0.04, 0, TILE_DARK_SLATE)
    # Twin cylindrical tail booms & inverted-V tailplane
    for sy in (-0.82, 0.82):
        b.add_cylinder_axis((0.15, sy, 0.05), (-2.15, sy, 0.10), 0.055, 8, 0, TILE_CARBON)
        b.add_box(-0.95, sy, 0.08, 0.55, 0.12, 0.12, 0, TILE_GUNMETAL)  # underwing pod pylon
        b.add_tapered_wing(sy, sy * 0.52, -1.78, -2.14, -1.85, -2.16, 0.10, 0.58, 0.04, 0, TILE_DARK_SLATE)
    b.add_tapered_wing(-0.42, 0.42, -1.85, -2.16, -1.85, -2.16, 0.58, 0.58, 0.04, 0, TILE_DARK_SLATE)
    # Pusher spinner & 3-blade propeller
    b.add_cylinder_axis((-1.25, 0.0, 0.05), (-1.45, 0.0, 0.05), 0.10, 8, 0, TILE_GUNMETAL, r1=0.03)
    for pa in (0.0, 120.0, 240.0):
        b.add_box(-1.32, 0.0, 0.05, 0.03, 0.92, 0.09, 0, TILE_CARBON, rx=pa)
    # Ventral EO/IR MX-15 gimbal turret + micro tail strobe
    b.add_sphere_ball(1.18, 0.0, -0.22, 0.19, 0, TILE_OPTICS)
    b.add_box(-2.05, 0.0, 0.62, 0.06, 0.05, 0.05, 1, TILE_OPTICS)
    results.append(b.export_fbx("SM_Def_DroneGeneral", bpy_mats))

    # 2. SM_Def_SquadLeader: Orlan-10 / ZALA Recon & Relay UAV (~3.0m wingspan, forward +X)
    b = UnitBuilder()
    b.add_loft_x([
        (-1.15, 0.0, 0.02, 0.05, 0.06),
        (-0.35, 0.0, 0.04, 0.11, 0.12),
        ( 0.45, 0.0, 0.04, 0.13, 0.13),
        ( 0.98, 0.0, 0.02, 0.10, 0.10),
        ( 1.20, 0.0, 0.02, 0.04, 0.04),
    ], 0, TILE_RECON_CAMO)
    b.add_tapered_wing( 0.08,  1.52,  0.34, -0.06,  0.16, -0.12, 0.14, 0.20, 0.045, 0, TILE_RECON_CAMO)
    b.add_tapered_wing(-0.08, -1.52,  0.34, -0.06,  0.16, -0.12, 0.14, 0.20, 0.045, 0, TILE_RECON_CAMO)
    b.add_tapered_wing(-0.55,  0.55, -0.92, -1.16, -0.96, -1.16, 0.04, 0.04, 0.035, 0, TILE_RECON_CAMO)
    b.add_box(-1.02, 0.0, 0.24, 0.34, 0.035, 0.38, 0, TILE_RECON_CAMO)
    # Nose tractor prop + belly EO turret + ventral C2 relay dipole antennas + micro amber LED
    b.add_cylinder_axis((1.20, 0.0, 0.02), (1.30, 0.0, 0.02), 0.045, 8, 0, TILE_GUNMETAL, r1=0.01)
    b.add_box(1.24, 0.0, 0.02, 0.02, 0.48, 0.05, 0, TILE_CARBON, rx=18.0)
    b.add_sphere_ball(0.42, 0.0, -0.12, 0.11, 0, TILE_OPTICS)
    for ay in (-0.36, 0.36):
        b.add_cylinder_axis((0.05, ay, 0.14), (-0.05, ay, -0.22), 0.014, 6, 0, TILE_GUNMETAL)
    b.add_box(-1.02, 0.0, 0.45, 0.04, 0.04, 0.04, 2, TILE_OPTICS)
    results.append(b.export_fbx("SM_Def_SquadLeader", bpy_mats))

    # 3. SM_Def_Loitering_Wing: Geran-2 / Shahed-136 Delta-Wing Kamikaze (~2.5m wingspan, forward +X)
    b = UnitBuilder()
    b.add_loft_x([
        (-1.15, 0.0, 0.04, 0.14, 0.12),
        ( 0.00, 0.0, 0.04, 0.16, 0.13),
        ( 1.05, 0.0, 0.02, 0.12, 0.11),
        ( 1.55, 0.0, 0.00, 0.02, 0.02),
    ], 0, TILE_CARBON)
    # Cranked-arrow delta wings + wingtip vertical endplates
    b.add_tapered_wing( 0.10,  1.25,  0.85, -1.10, -0.45, -1.15, 0.03, 0.03, 0.055, 0, TILE_CARBON)
    b.add_tapered_wing(-0.10, -1.25,  0.85, -1.10, -0.45, -1.15, 0.03, 0.03, 0.055, 0, TILE_CARBON)
    for sy in (-1.25, 1.25):
        b.add_box(-0.82, sy, 0.05, 0.72, 0.035, 0.44, 0, TILE_DARK_SLATE)
    # Pusher engine fairing & 2-blade wooden/carbon prop
    b.add_cylinder_axis((-1.15, 0.0, 0.04), (-1.30, 0.0, 0.04), 0.11, 8, 0, TILE_GUNMETAL, r1=0.06)
    b.add_box(-1.32, 0.0, 0.04, 0.02, 0.62, 0.06, 0, TILE_CARBON, rx=22.0)
    results.append(b.export_fbx("SM_Def_Loitering_Wing", bpy_mats))

    # 4. SM_Def_FPV_Kamikaze: Realistic Military Carbon Quad-FPV w/ PG-7VL Warhead (~0.9m span, zero neon!)
    b = UnitBuilder()
    b.add_box(0.0, 0.0, 0.05, 0.34, 0.16, 0.03, 0, TILE_CARBON)
    b.add_box(0.0, 0.0, -0.02, 0.34, 0.16, 0.03, 0, TILE_CARBON)
    b.add_box(-0.02, 0.0, 0.11, 0.22, 0.12, 0.09, 0, TILE_DARK_SLATE)  # Top 6S LiPo battery pack
    b.add_box(0.0, 0.0, 0.01, 0.88, 0.045, 0.025, 0, TILE_CARBON, rz=45.0)
    b.add_box(0.0, 0.0, 0.01, 0.88, 0.045, 0.025, 0, TILE_CARBON, rz=-45.0)
    for sx in (-0.31, 0.31):
        for sy in (-0.31, 0.31):
            b.add_cylinder_axis((sx, sy, 0.02), (sx, sy, 0.09), 0.045, 8, 0, TILE_GUNMETAL)  # Motor bell
            b.add_box(sx, sy, 0.095, 0.34, 0.04, 0.012, 0, TILE_CARBON, rz=35.0)             # Dark prop blade A
            b.add_box(sx, sy, 0.095, 0.34, 0.04, 0.012, 0, TILE_CARBON, rz=-55.0)            # Dark prop blade B
    # Underslung PG-7VL shaped-charge RPG warhead + forward piezo fuze probe
    b.add_cylinder_axis((-0.24, 0.0, -0.10), (0.14, 0.0, -0.10), 0.055, 8, 0, TILE_WARHEAD_OD, r1=0.095)
    b.add_cylinder_axis((0.14, 0.0, -0.10), (0.34, 0.0, -0.10), 0.095, 8, 0, TILE_WARHEAD_OD, r1=0.022)
    b.add_cylinder_axis((0.34, 0.0, -0.10), (0.44, 0.0, -0.10), 0.016, 6, 0, TILE_GUNMETAL)
    # Forward FPV camera lens + rear VTX antenna
    b.add_box(0.18, 0.0, 0.04, 0.06, 0.06, 0.05, 0, TILE_OPTICS)
    b.add_cylinder_axis((-0.16, 0.04, 0.06), (-0.28, 0.04, 0.24), 0.012, 6, 0, TILE_GUNMETAL)
    results.append(b.export_fbx("SM_Def_FPV_Kamikaze", bpy_mats))

    # 5. SM_Def_UGV_Ground: Uran-9 Tracked Combat UGV (~3.1m long, Z=0 ground, forward +X)
    b = UnitBuilder()
    for sy in (-0.88, 0.88):
        b.add_box(0.0, sy, 0.34, 2.95, 0.42, 0.58, 0, TILE_CARBON)                      # Heavy rubber track belt
        b.add_box(0.0, sy * 1.04, 0.56, 3.05, 0.14, 0.28, 0, TILE_ARMOR_OLIVE)          # Armored side skirt
        for wx in (-1.15, -0.58, 0.0, 0.58, 1.15):
            b.add_cylinder_axis((wx, sy - 0.23, 0.26), (wx, sy + 0.23, 0.26), 0.22, 8, 0, TILE_GUNMETAL)
    # Sloped 4BO armor chassis + rear engine louvers
    b.add_box(-0.05, 0.0, 0.58, 2.75, 1.44, 0.56, 0, TILE_ARMOR_OLIVE)
    b.add_box(1.36, 0.0, 0.52, 0.48, 1.38, 0.42, 0, TILE_ARMOR_OLIVE, ry=24.0)
    # Unmanned turret + 30mm 2A72 barrel + ATGM pods + EO/IR commander head
    b.add_box(-0.12, 0.0, 1.05, 1.15, 0.92, 0.42, 0, TILE_ARMOR_OLIVE)
    b.add_cylinder_axis((0.42, 0.0, 1.08), (1.85, 0.0, 1.10), 0.045, 8, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((1.82, 0.0, 1.10), (1.96, 0.0, 1.10), 0.065, 8, 0, TILE_GUNMETAL)  # Muzzle brake
    for ay in (-0.64, 0.64):
        b.add_cylinder_axis((-0.45, ay, 1.12), (0.38, ay, 1.16), 0.095, 8, 0, TILE_WARHEAD_OD)  # Ataka ATGM tubes
    b.add_box(0.15, -0.25, 1.36, 0.26, 0.24, 0.22, 0, TILE_OPTICS)
    b.add_cylinder_axis((-0.55, 0.35, 1.26), (-0.55, 0.35, 2.05), 0.018, 6, 0, TILE_GUNMETAL)
    results.append(b.export_fbx("SM_Def_UGV_Ground", bpy_mats))

    # 6. SM_Def_USV_Naval: Magura V5 Stealth Naval Kamikaze USV (~5.4m long, waterline Z=0, forward +X)
    b = UnitBuilder()
    b.add_loft_x([
        (-2.55, 0.0, 0.34, 0.72, 0.36),
        (-0.80, 0.0, 0.34, 0.78, 0.38),
        ( 0.95, 0.0, 0.36, 0.68, 0.38),
        ( 2.05, 0.0, 0.40, 0.32, 0.30),
        ( 2.75, 0.0, 0.48, 0.04, 0.08),
    ], 0, TILE_NAVAL_GREY)
    # Low faceted superstructure, Starlink SATCOM dome, EO turret mast & bow fuzes
    b.add_box(-0.65, 0.0, 0.76, 1.65, 0.86, 0.30, 0, TILE_NAVAL_GREY)
    b.add_box( 0.45, 0.0, 0.72, 0.62, 0.64, 0.14, 0, TILE_CARBON, ry=-8.0)     # Starlink flat dish
    b.add_cylinder_axis((-0.45, 0.0, 0.90), (-0.45, 0.0, 1.38), 0.045, 8, 0, TILE_GUNMETAL)
    b.add_sphere_ball(-0.45, 0.0, 1.44, 0.14, 0, TILE_OPTICS)
    b.add_box(2.25, -0.14, 0.56, 0.18, 0.05, 0.05, 0, TILE_GUNMETAL)
    b.add_box(2.25,  0.14, 0.56, 0.18, 0.05, 0.05, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((-2.55, 0.0, 0.24), (-2.78, 0.0, 0.24), 0.18, 8, 0, TILE_GUNMETAL)  # Jet drive nozzle
    results.append(b.export_fbx("SM_Def_USV_Naval", bpy_mats))

    # 7. SM_Def_Artillery_Howitzer: Towed D-30 122mm Howitzer Battery (Z=0 ground, forward +X)
    b = UnitBuilder()
    # Split trail legs + recoil spades + road wheels
    b.add_box(-1.35, -0.95, 0.18, 2.85, 0.14, 0.16, 0, TILE_ARMOR_OLIVE, rz=-24.0)
    b.add_box(-1.35,  0.95, 0.18, 2.85, 0.14, 0.16, 0, TILE_ARMOR_OLIVE, rz= 24.0)
    for sy in (-0.98, 0.98):
        b.add_cylinder_axis((0.15, sy - 0.14, 0.44), (0.15, sy + 0.14, 0.44), 0.42, 10, 0, TILE_CARBON)
    b.add_box(0.15, 0.0, 0.58, 0.72, 1.56, 0.34, 0, TILE_ARMOR_OLIVE)
    b.add_box(0.45, 0.0, 1.05, 0.12, 1.65, 0.92, 0, TILE_ARMOR_OLIVE, ry=-12.0)  # Gun shield
    # Elevated 122mm tube + recoil cradle + muzzle brake
    b.add_cylinder_axis((-0.15, 0.0, 0.85), (1.15, 0.0, 1.52), 0.14, 8, 0, TILE_ARMOR_OLIVE)
    b.add_cylinder_axis((0.35, 0.0, 1.12), (3.45, 0.0, 2.75), 0.085, 8, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((3.42, 0.0, 2.73), (3.72, 0.0, 2.89), 0.13, 8, 0, TILE_GUNMETAL)
    # Ammo crates behind parapet
    b.add_box(-1.85, -0.55, 0.24, 0.92, 0.52, 0.46, 0, TILE_WARHEAD_OD, rz=12.0)
    b.add_box(-1.95,  0.48, 0.24, 0.92, 0.52, 0.46, 0, TILE_WARHEAD_OD, rz=-8.0)
    results.append(b.export_fbx("SM_Def_Artillery_Howitzer", bpy_mats))

    # 8. SM_Def_Emplace_Infantry: Sandbag MG Nest + PKM Heavy MG (Z=0, forward +X, ZERO floating discs!)
    b = UnitBuilder()
    _add_sandbag_arc(b, r_center=1.32, z0=0.0, rows=3, n_segs=11, arc_deg=175.0)
    b.add_cylinder_axis((0.55, 0.0, 0.95), (0.95, -0.45, 0.58), 0.025, 6, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((0.55, 0.0, 0.95), (0.95,  0.45, 0.58), 0.025, 6, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((0.55, 0.0, 0.95), (0.05,  0.00, 0.58), 0.028, 6, 0, TILE_GUNMETAL)
    b.add_box(0.45, 0.0, 1.02, 0.62, 0.12, 0.14, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((0.72, 0.0, 1.04), (1.58, 0.0, 1.06), 0.028, 8, 0, TILE_GUNMETAL)
    b.add_box(0.42, 0.22, 0.94, 0.28, 0.18, 0.22, 0, TILE_WARHEAD_OD)
    b.add_box(-0.65, -0.75, 0.22, 0.78, 0.46, 0.42, 0, TILE_WARHEAD_OD, rz=18.0)
    results.append(b.export_fbx("SM_Def_Emplace_Infantry", bpy_mats))

    # 9. SM_Def_Emplace_AA: Twin-Barrel ZU-23 AA Gun Tripod + Sandbag Nest
    b = UnitBuilder()
    _add_sandbag_arc(b, r_center=1.55, z0=0.0, rows=3, n_segs=12, arc_deg=220.0)
    b.add_cylinder_axis((0.0, 0.0, 0.0), (0.0, 0.0, 0.98), 0.14, 8, 0, TILE_ARMOR_OLIVE)
    for la in (0.0, 120.0, 240.0):
        ar = math.radians(la)
        b.add_cylinder_axis((0.0, 0.0, 0.35), (math.cos(ar) * 0.92, math.sin(ar) * 0.92, 0.04), 0.045, 6, 0, TILE_GUNMETAL)
    b.add_box(-0.08, 0.0, 1.08, 0.72, 0.68, 0.32, 0, TILE_ARMOR_OLIVE)
    for by in (-0.18, 0.18):
        b.add_cylinder_axis((0.15, by, 1.16), (2.05, by, 2.24), 0.036, 8, 0, TILE_GUNMETAL)
        b.add_cylinder_axis((2.05, by, 2.24), (2.22, by, 2.34), 0.055, 8, 0, TILE_GUNMETAL)
    for ay in (-0.44, 0.44):
        b.add_box(0.05, ay, 1.15, 0.44, 0.22, 0.34, 0, TILE_WARHEAD_OD)
    b.add_open_band_z(0.11, 1.48, 1.54, 10, 0, TILE_GUNMETAL)  # Ring sight
    results.append(b.export_fbx("SM_Def_Emplace_AA", bpy_mats))

    # 10. SM_Def_Emplace_EW: Tactical C-UAS EW Jammer Generator + Telescopic Yagi Mast
    b = UnitBuilder()
    b.add_box(-0.55, -0.45, 0.42, 1.25, 0.82, 0.84, 0, TILE_ARMOR_OLIVE)  # Field diesel generator
    b.add_box( 0.48,  0.35, 0.56, 0.85, 0.72, 1.12, 0, TILE_DARK_SLATE)   # Transceiver electronics cabinet
    b.add_box( 0.92,  0.35, 0.92, 0.04, 0.04, 0.04, 3, TILE_OPTICS)       # Micro cyan active LED
    # Tall telescopic mast + 3 directional phased-array jammer panels
    b.add_cylinder_axis((0.0, 0.0, 0.0), (0.0, 0.0, 3.65), 0.075, 8, 0, TILE_GUNMETAL, r1=0.045)
    for ang_p in (-42.0, 0.0, 42.0):
        ar = math.radians(ang_p)
        px, py = math.cos(ar) * 0.28, math.sin(ar) * 0.28
        b.add_box(px, py, 3.55, 0.10, 0.62, 0.48, 0, TILE_DARK_SLATE, rz=ang_p)
        b.add_box(px * 1.18, py * 1.18, 3.55, 0.03, 0.54, 0.40, 0, TILE_CARBON, rz=ang_p)
    b.add_cylinder_axis((0.0, 0.0, 3.65), (0.0, 0.0, 4.45), 0.018, 6, 0, TILE_GUNMETAL)
    results.append(b.export_fbx("SM_Def_Emplace_EW", bpy_mats))

    # 11. SM_Def_Emplace_AT: Coastal Kornet ATGM Launcher behind Sandbag Parapet
    b = UnitBuilder()
    _add_sandbag_arc(b, r_center=1.25, z0=0.0, rows=3, n_segs=10, arc_deg=160.0)
    b.add_cylinder_axis((0.25, 0.0, 0.98), (0.75, -0.48, 0.05), 0.03, 6, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((0.25, 0.0, 0.98), (0.75,  0.48, 0.05), 0.03, 6, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((0.25, 0.0, 0.98), (-0.42, 0.00, 0.05), 0.03, 6, 0, TILE_GUNMETAL)
    b.add_cylinder_axis((-0.38, 0.0, 1.12), (1.18, 0.0, 1.12), 0.11, 10, 0, TILE_WARHEAD_OD)
    b.add_box(0.32, 0.20, 1.16, 0.34, 0.22, 0.24, 0, TILE_DARK_SLATE)
    b.add_box(0.50, 0.20, 1.18, 0.06, 0.14, 0.14, 0, TILE_OPTICS)
    results.append(b.export_fbx("SM_Def_Emplace_AT", bpy_mats))

    # 12. SM_Def_Tracer: Slim crisp ballistic projectile bolt along +X (`1.60m` long)
    b = UnitBuilder()
    b.add_box(0.0, 0.0, 0.0, 1.60, 0.045, 0.045, 4, TILE_OPTICS)
    results.append(b.export_fbx("SM_Def_Tracer", bpy_mats))

    # 13. SM_Def_EW_Ring: Thin low-overdraw tactical EW perimeter ring (`radius=1.0m, h=0.045m`)
    b = UnitBuilder()
    b.add_open_band_z(1.0, 0.0, 0.045, 36, 5, TILE_OPTICS)
    results.append(b.export_fbx("SM_Def_EW_Ring", bpy_mats))

    mf_p = os.path.join(OUT_DIR, "defense_kit_manifest.json")
    with open(mf_p, "w", encoding="utf-8") as f:
        json.dump({"meshes": results}, f, indent=2)
    print(f"DEFENSE_KIT_BLENDER_OK=1 count={len(results)} total_faces={sum(r['faces'] for r in results)}", flush=True)


if __name__ == "__main__":
    build_all()
