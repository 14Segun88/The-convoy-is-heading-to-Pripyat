# -*- coding: utf-8 -*-
"""
Blender 5.2 Generator for BFBC2 Russian Assault First-Person AKM Viewmodel & Supply Crate:
Implements a dedicated `FPSMeshBuilder` with true weapon-scale UV mapping, welded smooth rings
(`mesh_smooth_type="FACE"`), planar stamped-receiver landmarks (rivets, magwell dimple, selector arc),
sculpted Gorka-3 camo sleeves, hard-knuckle gloves with distinct fingers, and a tritium front sight post.

Exports 6 FBX meshes + `ak47_kit_manifest.json` into `D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ak47_kit/`:
  1. SM_FPS_AK47_Body   : AKM body + iron sights (tritium front post Z=+0.0685m) + Gorka-3 arms & gloved hands
  2. SM_FPS_AK47_Mag    : 4-segment curved Tula bakelite 7.62x39 magazine
  3. SM_FPS_AK47_Bolt   : Brushed steel AK bolt carrier & right-side charging handle
  4. SM_FPS_AK47_Flash  : 3-plane additive HDR muzzle flash star + cone
  5. SM_FPS_Shell_762   : Brass bottleneck 7.62x39 spent casing
  6. SM_FPS_SupplyCrate : Military olive ammo & medical resupply crate
"""

import json
import math
import os
import bmesh
import bpy
from mathutils import Euler, Vector

OUT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit"
os.makedirs(OUT_DIR, exist_ok=True)

MAT_NAMES = [
    "M_AK47_PBR",    # 0 - 2048x2048 Frostbite BFBC2 AKM/Gorka PBR atlas
    "M_AK47_Flash",  # 1 - Additive HDR muzzle flash
]

# Tile rects matching generate_ak47_assets.py
TILE_WOOD_STOCK   = (0.02, 0.48, 0.68, 0.98)
TILE_BLUED_STEEL  = (0.52, 0.98, 0.68, 0.98)
TILE_BAKELITE_MAG = (0.02, 0.48, 0.35, 0.64)
TILE_SLEEVE_GORKA = (0.52, 0.98, 0.35, 0.64)
TILE_GLOVE_TACT   = (0.02, 0.48, 0.02, 0.30)
TILE_CHROME_BOLT  = (0.62, 0.73, 0.02, 0.22)
TILE_TRITIUM      = (0.525, 0.595, 0.245, 0.305)
TILE_BRASS_762    = (0.77, 0.98, 0.02, 0.30)


class FPSMeshBuilder:
    """Weapon-scale mesh builder supporting welded smooth limbs/tubes and crisp machined flats."""

    def __init__(self):
        self.bm = bmesh.new()
        self.uv_lay = self.bm.loops.layers.uv.new("UVMap")
        self.used_map = {}
        self.local_mats = []

    def _mat_slot(self, mat_idx: int) -> int:
        if mat_idx not in self.used_map:
            self.used_map[mat_idx] = len(self.local_mats)
            self.local_mats.append(mat_idx)
        return self.used_map[mat_idx]

    def _make_face(self, bvs, mat_idx: int, smooth: bool, uvs):
        try:
            f = self.bm.faces.new(bvs)
        except ValueError:
            return None
        f.material_index = self._mat_slot(mat_idx)
        f.smooth = bool(smooth)
        for loop, uv in zip(f.loops, uvs):
            loop[self.uv_lay].uv = uv
        return f

    def add_planar_quad(self, pts, mat_idx, exp_nrm, tile, uvs_norm, smooth=False):
        v0, v1, v2 = Vector(pts[0]), Vector(pts[1]), Vector(pts[2])
        cn = (v1 - v0).cross(v2 - v0)
        if cn.length_squared < 1e-12:
            return
        en = Vector(exp_nrm)
        p_out = [tuple(p) for p in pts]
        u_out = list(uvs_norm)
        if cn.dot(en) < 0.0:
            p_out.reverse()
            u_out.reverse()
        u0, u1, v0t, v1t = tile
        du, dv = u1 - u0, v1t - v0t
        bvs = [self.bm.verts.new(p) for p in p_out]
        mapped_uvs = [(u0 + max(0.0, min(1.0, uu)) * du, v0t + max(0.0, min(1.0, vv)) * dv) for uu, vv in u_out]
        self._make_face(bvs, mat_idx, smooth, mapped_uvs)

    def add_poly(self, pts, mat_idx, exp_nrm, tile, uv_scale=8.5, smooth=False):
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

        u0, u1, v0t, v1t = tile
        du, dv = max(1e-4, u1 - u0), max(1e-4, v1t - v0t)
        ax, ay, az = abs(en.x), abs(en.y), abs(en.z)

        raw_uv = []
        for ox, oy, oz in p_out:
            if az >= ax and az >= ay:
                ru, rv = ox * uv_scale, oy * uv_scale
            elif ax >= ay:
                ru, rv = oy * uv_scale, oz * uv_scale
            else:
                ru, rv = ox * uv_scale, oz * uv_scale
            raw_uv.append((ru, rv))

        mu = sum(u for u, _ in raw_uv) / len(raw_uv)
        mv = sum(v for _, v in raw_uv) / len(raw_uv)
        base_u = math.floor(mu)
        base_v = math.floor(mv)
        # Keep centered inside tile even if face spans ~1m (crate)
        span_u = max(u for u, _ in raw_uv) - min(u for u, _ in raw_uv)
        span_v = max(v for _, v in raw_uv) - min(v for _, v in raw_uv)
        fit_u = max(1.0, span_u * 1.05)
        fit_v = max(1.0, span_v * 1.05)
        mapped = []
        for ru, rv in raw_uv:
            lu = max(0.02, min(0.98, ((ru - mu) / fit_u) + 0.5))
            lv = max(0.02, min(0.98, ((rv - mv) / fit_v) + 0.5))
            mapped.append((u0 + lu * du, v0t + lv * dv))

        bvs = [self.bm.verts.new(p) for p in p_out]
        self._make_face(bvs, mat_idx, smooth, mapped)

    def add_box(self, cx, cy, cz, sx, sy, sz, mat_idx, tile, rx=0.0, ry=0.0, rz=0.0, uv_scale=8.5, back_face_tile=None):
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
        self.add_poly([pts[3], pts[0], pts[4], pts[7]], mat_idx, tuple(rot @ Vector((-1, 0, 0))), back_face_tile or tile, uv_scale)
        self.add_poly([pts[1], pts[2], pts[6], pts[5]], mat_idx, tuple(rot @ Vector(( 1, 0, 0))), tile, uv_scale)

    def add_planar_receiver_box(self, cx, cy, cz, sx, sy, sz, mat_idx, tile):
        """Maps AKM receiver left & right walls directly across TILE_BLUED_STEEL so rivets/dimple/arc align."""
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        p = [
            (cx - hx, cy - hy, cz - hz), (cx + hx, cy - hy, cz - hz),
            (cx + hx, cy + hy, cz - hz), (cx - hx, cy + hy, cz - hz),
            (cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
            (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz),
        ]
        # Side -Y (right side of weapon in UE4): map X [-hx..hx] -> U [0.04..0.96], Z -> V [0.06..0.68]
        self.add_planar_quad(
            [p[0], p[1], p[5], p[4]], mat_idx, (0, -1, 0), tile,
            [(0.95, 0.06), (0.05, 0.06), (0.05, 0.68), (0.95, 0.68)],
        )
        # Side +Y (left side facing camera): map front-to-back X -> U [0.05..0.95], Z -> V [0.06..0.68]
        self.add_planar_quad(
            [p[2], p[3], p[7], p[6]], mat_idx, (0, 1, 0), tile,
            [(0.05, 0.06), (0.95, 0.06), (0.95, 0.68), (0.05, 0.68)],
        )
        # Top, bottom, front, back with neutral steel sub-region
        for quad, nrm in (
            ([p[0], p[3], p[2], p[1]], (0, 0, -1)),
            ([p[4], p[5], p[6], p[7]], (0, 0, 1)),
            ([p[3], p[0], p[4], p[7]], (-1, 0, 0)),
            ([p[1], p[2], p[6], p[5]], (1, 0, 0)),
        ):
            self.add_planar_quad(quad, mat_idx, nrm, tile, [(0.15, 0.72), (0.45, 0.72), (0.45, 0.90), (0.15, 0.90)])

    def add_smooth_tube_chain(self, nodes, segs: int, mat_idx: int, tile, cap0=True, cap1=True, uv_v_reps=1.0, u_phase=0.0):
        """
        Builds a welded smooth-shaded tube/limb along `nodes`: list of (pos_xyz, radius_or_ry_rz).
        Uses continuous cylindrical UVs cleanly wrapping inside `tile` with zero clamping stretch!
        """
        if len(nodes) < 2:
            return
        pts = [Vector(n[0]) for n in nodes]
        radii = [(n[1], n[1]) if isinstance(n[1], (int, float)) else n[1] for n in nodes]

        # Build parallel-transport frames along polyline
        tangents = []
        for i in range(len(pts)):
            if i == 0:
                t = (pts[1] - pts[0])
            elif i == len(pts) - 1:
                t = (pts[-1] - pts[-2])
            else:
                t = (pts[i + 1] - pts[i - 1])
            tangents.append(t.normalized() if t.length > 1e-6 else Vector((1, 0, 0)))

        d0 = tangents[0]
        up_ref = Vector((0, 0, 1)) if abs(d0.z) < 0.92 else Vector((1, 0, 0))
        u_ax = d0.cross(up_ref).normalized()
        v_ax = d0.cross(u_ax).normalized()

        ring_verts = []
        arc_len = [0.0]
        for i in range(1, len(pts)):
            arc_len.append(arc_len[-1] + (pts[i] - pts[i - 1]).length)
        tot_len = max(1e-4, arc_len[-1])

        for i, (pt, (ry, rz)) in enumerate(zip(pts, radii)):
            t = tangents[i]
            # Parallel transport u_ax onto plane perpendicular to t
            u_proj = u_ax - t * u_ax.dot(t)
            if u_proj.length > 1e-5:
                u_ax = u_proj.normalized()
            v_ax = t.cross(u_ax).normalized()

            rv = []
            for s in range(segs):
                a = (2.0 * math.pi * s) / segs
                wp = pt + u_ax * (math.cos(a) * ry) + v_ax * (math.sin(a) * rz)
                rv.append(self.bm.verts.new(tuple(wp)))
            ring_verts.append(rv)

        u0, u1, v0t, v1t = tile
        du, dv = u1 - u0, v1t - v0t

        for r_i in range(len(ring_verts) - 1):
            rA = ring_verts[r_i]
            rB = ring_verts[r_i + 1]
            cA = pts[r_i]
            cB = pts[r_i + 1]
            vA = 0.03 + 0.94 * ((arc_len[r_i] / tot_len) * uv_v_reps % 1.0001)
            vB = 0.03 + 0.94 * ((arc_len[r_i + 1] / tot_len) * uv_v_reps % 1.0001)
            if vB < vA:
                vB = 0.97

            for s in range(segs):
                sn = (s + 1) % segs
                ua = (u_phase + (s / segs)) % 1.0
                ub = ua + (1.0 / segs)
                if ub > 1.0:
                    ub = 1.0
                quad = [rA[s], rA[sn], rB[sn], rB[s]]
                # Verify outward orientation against radial midpoint vector
                mid_p = (rA[s].co + rA[sn].co + rB[sn].co + rB[s].co) * 0.25
                mid_c = (cA + cB) * 0.5
                en = mid_p - mid_c
                uvs = [
                    (u0 + (0.02 + 0.96 * ua) * du, v0t + vA * dv),
                    (u0 + (0.02 + 0.96 * ub) * du, v0t + vA * dv),
                    (u0 + (0.02 + 0.96 * ub) * du, v0t + vB * dv),
                    (u0 + (0.02 + 0.96 * ua) * du, v0t + vB * dv),
                ]
                cn = (quad[1].co - quad[0].co).cross(quad[2].co - quad[0].co)
                if cn.dot(en) < 0.0:
                    quad.reverse()
                    uvs.reverse()
                self._make_face(quad, mat_idx, True, uvs)

        if cap0:
            c0_v = self.bm.verts.new(tuple(pts[0]))
            r0 = ring_verts[0]
            uc, vc = u0 + 0.5 * du, v0t + 0.5 * dv
            for s in range(segs):
                sn = (s + 1) % segs
                tri = [c0_v, r0[sn], r0[s]]
                cn = (tri[1].co - tri[0].co).cross(tri[2].co - tri[0].co)
                if cn.dot(-tangents[0]) < 0.0:
                    tri = [c0_v, r0[s], r0[sn]]
                self._make_face(tri, mat_idx, True, [(uc, vc), (uc + 0.1 * du, vc), (uc, vc + 0.1 * dv)])

        if cap1:
            c1_v = self.bm.verts.new(tuple(pts[-1]))
            r1 = ring_verts[-1]
            uc, vc = u0 + 0.5 * du, v0t + 0.5 * dv
            for s in range(segs):
                sn = (s + 1) % segs
                tri = [c1_v, r1[s], r1[sn]]
                cn = (tri[1].co - tri[0].co).cross(tri[2].co - tri[0].co)
                if cn.dot(tangents[-1]) < 0.0:
                    tri = [c1_v, r1[sn], r1[s]]
                self._make_face(tri, mat_idx, True, [(uc, vc), (uc + 0.1 * du, vc), (uc, vc + 0.1 * dv)])

    def add_cylinder_axis(self, p0, p1, radius, segs, mat_idx, tile, cap0=True, cap1=True, r1=None):
        rad1 = radius if r1 is None else r1
        self.add_smooth_tube_chain([(p0, radius), (p1, rad1)], segs, mat_idx, tile, cap0=cap0, cap1=cap1)

    def add_smooth_dustcover(self, sections, segs, mat_idx, tile):
        """Smooth welded elliptical top dust-cover mapping longitudinal stiffening ribs from TILE_BLUED_STEEL."""
        u0, u1, v0t, v1t = tile
        du, dv = u1 - u0, v1t - v0t
        rings = []
        xs = [s[0] for s in sections]
        xmin, xmax = min(xs), max(xs)
        xr = max(1e-4, xmax - xmin)

        for x, cy, cz, hy, hz in sections:
            rv = []
            for s in range(segs):
                a = (2.0 * math.pi * s) / segs
                rv.append(self.bm.verts.new((x, cy + math.cos(a) * hy, cz + math.sin(a) * hz)))
            rings.append((rv, (x, cy, cz), x))

        for i in range(len(rings) - 1):
            rA, cA, xA = rings[i]
            rB, cB, xB = rings[i + 1]
            uA = u0 + (0.14 + 0.72 * ((xA - xmin) / xr)) * du
            uB = u0 + (0.14 + 0.72 * ((xB - xmin) / xr)) * du
            for s in range(segs):
                sn = (s + 1) % segs
                vA = v0t + (0.74 + 0.18 * (s / segs)) * dv
                vB = v0t + (0.74 + 0.18 * ((s + 1) / segs)) * dv
                quad = [rA[s], rB[s], rB[sn], rA[sn]]
                mid_p = (rA[s].co + rB[s].co + rB[sn].co + rA[sn].co) * 0.25
                mid_c = (Vector(cA) + Vector(cB)) * 0.5
                uvs = [(uA, vA), (uB, vA), (uB, vB), (uA, vB)]
                cn = (quad[1].co - quad[0].co).cross(quad[2].co - quad[0].co)
                if cn.dot(mid_p - mid_c) < 0.0:
                    quad.reverse()
                    uvs.reverse()
                self._make_face(quad, mat_idx, True, uvs)

    def export_fbx(self, name: str, bpy_mats):
        self.bm.normal_update()
        me = bpy.data.meshes.new(name)
        self.bm.to_mesh(me)
        self.bm.free()

        mnames = []
        for g_mi in self.local_mats:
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
            mesh_smooth_type="FACE",
            path_mode="STRIP",
        )
        fcnt = len(me.polygons)
        bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.meshes.remove(me)
        return {"name": name, "fbx": out_fbx.replace("\\", "/"), "materials": mnames, "faces": fcnt}


def _setup_ak_materials():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mats = []
    for mn in MAT_NAMES:
        m = bpy.data.materials.new(name=mn)
        m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        if bsdf and mn == "M_AK47_Flash":
            bsdf.inputs["Base Color"].default_value = (1.0, 0.72, 0.25, 1.0)
        mats.append(m)
    return mats


def _build_ak_body(bpy_mats):
    b = FPSMeshBuilder()

    # 1. Slanted laminated birch AKM buttstock (-0.198..-0.055 m) & steel buttplate
    b.add_box(-0.128, 0.0, -0.018, 0.145, 0.032, 0.062, 0, TILE_WOOD_STOCK, ry=8.5, uv_scale=6.5)
    b.add_box(-0.198, 0.0, -0.030, 0.010, 0.034, 0.078, 0, TILE_BLUED_STEEL, ry=8.5, uv_scale=10.0)
    b.add_box(-0.060, 0.0, 0.006, 0.028, 0.033, 0.052, 0, TILE_BLUED_STEEL, uv_scale=10.0)

    # 2. Stamped AKM receiver w/ planar rivets/magwell dimple/selector arc + smooth ribbed dust cover (Z<=+0.045m)
    b.add_planar_receiver_box(0.055, 0.0, 0.002, 0.215, 0.036, 0.050, 0, TILE_BLUED_STEEL)
    b.add_smooth_dustcover([
        (-0.050, 0.0, 0.029, 0.017, 0.014),
        ( 0.010, 0.0, 0.032, 0.017, 0.013),
        ( 0.095, 0.0, 0.032, 0.0165, 0.0125),
        ( 0.155, 0.0, 0.031, 0.016, 0.012),
    ], 12, 0, TILE_BLUED_STEEL)
    # Safety/selector lever on right side (-Y in Blender -> +Y right in UE4)
    b.add_box(0.028, -0.020, 0.018, 0.082, 0.004, 0.012, 0, TILE_BLUED_STEEL, ry=7.0, uv_scale=11.0)

    # 3. Trigger guard, curved steel trigger & textured Tula bakelite pistol grip
    b.add_box(0.025, 0.0, -0.040, 0.048, 0.014, 0.005, 0, TILE_BLUED_STEEL, uv_scale=12.0)
    b.add_box(0.049, 0.0, -0.031, 0.006, 0.014, 0.022, 0, TILE_BLUED_STEEL, uv_scale=12.0)
    b.add_box(0.028, 0.0, -0.032, 0.005, 0.006, 0.018, 0, TILE_CHROME_BOLT, ry=22.0, uv_scale=14.0)
    b.add_box(-0.015, 0.0, -0.072, 0.036, 0.028, 0.092, 0, TILE_BAKELITE_MAG, ry=21.0, uv_scale=9.5)

    # 4. Palm-swell laminated wooden lower handguard + smooth upper gas-tube handguard
    b.add_box(0.248, 0.0, 0.004, 0.168, 0.042, 0.033, 0, TILE_WOOD_STOCK, uv_scale=7.5)
    b.add_smooth_tube_chain([
        ((0.174, 0.0, 0.035), (0.017, 0.014)),
        ((0.246, 0.0, 0.036), (0.018, 0.015)),
        ((0.320, 0.0, 0.035), (0.016, 0.013)),
    ], 10, 0, TILE_WOOD_STOCK)
    b.add_box(0.170, 0.0, 0.020, 0.014, 0.043, 0.043, 0, TILE_BLUED_STEEL, uv_scale=10.0)
    b.add_box(0.326, 0.0, 0.020, 0.014, 0.039, 0.043, 0, TILE_BLUED_STEEL, uv_scale=10.0)

    # 5. Smooth 415mm barrel, gas tube, 45-deg gas block, cleaning rod & slant AKM muzzle brake
    b.add_cylinder_axis((0.160, 0.0, 0.028), (0.585, 0.0, 0.028), 0.0095, 12, 0, TILE_BLUED_STEEL)
    b.add_cylinder_axis((0.170, 0.0, 0.044), (0.370, 0.0, 0.044), 0.0085, 10, 0, TILE_BLUED_STEEL)
    b.add_cylinder_axis((0.368, 0.0, 0.044), (0.345, 0.0, 0.028), 0.0110, 10, 0, TILE_BLUED_STEEL)
    b.add_cylinder_axis((0.200, 0.0, 0.012), (0.535, 0.0, 0.012), 0.0034, 8, 0, TILE_BLUED_STEEL)
    b.add_cylinder_axis((0.585, 0.0, 0.028), (0.628, 0.0, 0.028), 0.0128, 12, 0, TILE_BLUED_STEEL, r1=0.010)

    # 6. TRUE ALIGNED 3D IRON SIGHTS (Rear U-notch + Front post w/ glowing tritium shooter-facing tip at Z=+0.0685m)
    b.add_box(0.148, 0.0, 0.052, 0.032, 0.022, 0.010, 0, TILE_BLUED_STEEL, uv_scale=12.0)
    b.add_box(0.152, -0.0085, 0.064, 0.020, 0.005, 0.014, 0, TILE_BLUED_STEEL, uv_scale=14.0)
    b.add_box(0.152, +0.0085, 0.064, 0.020, 0.005, 0.014, 0, TILE_BLUED_STEEL, uv_scale=14.0)

    b.add_box(0.550, 0.0, 0.042, 0.022, 0.014, 0.026, 0, TILE_BLUED_STEEL, uv_scale=12.0)
    b.add_box(0.552, -0.0095, 0.065, 0.010, 0.0028, 0.022, 0, TILE_BLUED_STEEL, uv_scale=14.0)
    b.add_box(0.552, +0.0095, 0.065, 0.010, 0.0028, 0.022, 0, TILE_BLUED_STEEL, uv_scale=14.0)
    # Center front post with pale tritium tip facing shooter (-X)!
    b.add_box(0.552, 0.0, 0.058, 0.0040, 0.0024, 0.009, 0, TILE_BLUED_STEEL, uv_scale=14.0)
    b.add_box(0.552, 0.0, 0.0655, 0.0042, 0.0026, 0.006, 0, TILE_TRITIUM, uv_scale=16.0, back_face_tile=TILE_TRITIUM)

    # 7. BFBC2 Russian Assault Arms: Smooth Sculpted Gorka-3 Camo Sleeves + Hard-Knuckle Gloves + Fingers (Z <= +0.016m)
    # LEFT SUPPORT ARM (+Y in Blender = Left in UE4): slimmed forearm -> cuff -> sculpted glove -> 4 fingers + thumb
    b.add_smooth_tube_chain([
        ((-0.165, 0.155, -0.180), (0.036, 0.034)),
        ((-0.020, 0.105, -0.112), (0.033, 0.031)),
        (( 0.115, 0.058, -0.054), (0.029, 0.027)),
        (( 0.145, 0.048, -0.042), (0.031, 0.029)),  # bunched Gorka wrist cuff flare
        (( 0.162, 0.041, -0.034), (0.026, 0.025)),
    ], 12, 0, TILE_SLEEVE_GORKA, uv_v_reps=1.2, u_phase=0.15)
    # Tactical wrist strap + sculpted palm + knuckle armor bridge
    b.add_smooth_tube_chain([
        ((0.156, 0.040, -0.033), (0.026, 0.023)),
        ((0.174, 0.034, -0.029), (0.025, 0.022)),
    ], 10, 0, TILE_GLOVE_TACT)
    b.add_box(0.214, 0.018, -0.020, 0.068, 0.046, 0.026, 0, TILE_GLOVE_TACT, rz=-12.0, ry=6.0, uv_scale=10.5)
    b.add_box(0.220, 0.032, -0.006, 0.056, 0.018, 0.012, 0, TILE_GLOVE_TACT, rz=-10.0, uv_scale=12.0)  # Hard knuckle ridge
    # 4 curled fingers cradling bottom & right edge of wooden handguard (strictly Z <= +0.010m)
    for fi, fx in enumerate((0.192, 0.209, 0.226, 0.242)):
        b.add_smooth_tube_chain([
            ((fx,  0.008, -0.022), 0.0072),
            ((fx + 0.002, -0.018, -0.015), 0.0068),
            ((fx + 0.003, -0.022,  0.001), 0.0060),
        ], 8, 0, TILE_GLOVE_TACT)
    # Opposable gloved thumb resting cleanly on left side of lower handguard (Z <= +0.013m)
    b.add_smooth_tube_chain([
        ((0.194, 0.028, -0.008), 0.0085),
        ((0.218, 0.024,  0.005), 0.0078),
        ((0.240, 0.022,  0.009), 0.0068),
    ], 8, 0, TILE_GLOVE_TACT)

    # RIGHT TRIGGER ARM (-Y in Blender = Right in UE4)
    b.add_smooth_tube_chain([
        ((-0.195, -0.125, -0.180), (0.036, 0.034)),
        ((-0.110, -0.080, -0.116), (0.032, 0.030)),
        ((-0.056, -0.048, -0.076), (0.028, 0.026)),
        ((-0.040, -0.038, -0.064), (0.029, 0.027)),  # wrist cuff
    ], 12, 0, TILE_SLEEVE_GORKA, uv_v_reps=1.1, u_phase=0.55)
    b.add_box(-0.024, -0.022, -0.056, 0.044, 0.036, 0.046, 0, TILE_GLOVE_TACT, rz=-12.0, uv_scale=11.0)
    b.add_box(-0.016, -0.034, -0.048, 0.038, 0.014, 0.020, 0, TILE_GLOVE_TACT, uv_scale=12.0)  # Knuckle plate
    b.add_smooth_tube_chain([
        ((0.000, -0.022, -0.036), 0.0070),
        ((0.016, -0.014, -0.034), 0.0062),
        ((0.027, -0.004, -0.033), 0.0054),
    ], 8, 0, TILE_GLOVE_TACT)  # Trigger index finger

    return b.export_fbx("SM_FPS_AK47_Body", bpy_mats)


def _build_ak_mag(bpy_mats):
    b = FPSMeshBuilder()
    segs = [
        (0.008,  0.000, -0.024, 0.068, 0.025, 0.056,  8.0),
        (0.024,  0.000, -0.076, 0.066, 0.025, 0.056, 17.0),
        (0.048,  0.000, -0.126, 0.065, 0.024, 0.054, 26.0),
        (0.078,  0.000, -0.172, 0.066, 0.026, 0.050, 34.0),
    ]
    for x, y, z, sx, sy, sz, ry in segs:
        b.add_box(x, y, z, sx, sy, sz, 0, TILE_BAKELITE_MAG, ry=ry, uv_scale=7.5)
    b.add_box(-0.022, 0.0, -0.004, 0.014, 0.018, 0.014, 0, TILE_BLUED_STEEL, uv_scale=12.0)
    b.add_box(0.095, 0.0, -0.194, 0.070, 0.028, 0.010, 0, TILE_BLUED_STEEL, ry=34.0, uv_scale=12.0)
    return b.export_fbx("SM_FPS_AK47_Mag", bpy_mats)


def _build_ak_bolt(bpy_mats):
    b = FPSMeshBuilder()
    b.add_box(0.088, -0.008, 0.034, 0.076, 0.018, 0.015, 0, TILE_CHROME_BOLT, uv_scale=10.0)
    b.add_box(0.098, -0.026, 0.032, 0.014, 0.024, 0.010, 0, TILE_CHROME_BOLT, rz=-12.0, uv_scale=12.0)
    b.add_cylinder_axis((0.098, -0.036, 0.031), (0.098, -0.044, 0.034), 0.0075, 10, 0, TILE_CHROME_BOLT)
    return b.export_fbx("SM_FPS_AK47_Bolt", bpy_mats)


def _build_ak_flash(bpy_mats):
    b = FPSMeshBuilder()
    b.add_cylinder_axis((0.0, 0.0, 0.0), (0.20, 0.0, 0.0), 0.012, 8, 1, TILE_BRASS_762, r1=0.046)
    for ang_deg in (0.0, 60.0, 120.0):
        b.add_box(0.055, 0.0, 0.0, 0.125, 0.003, 0.115, 1, TILE_BRASS_762, rx=ang_deg, uv_scale=6.0)
    return b.export_fbx("SM_FPS_AK47_Flash", bpy_mats)


def _build_shell_762(bpy_mats):
    b = FPSMeshBuilder()
    b.add_cylinder_axis((-0.019, 0.0, 0.0), (0.012, 0.0, 0.0), 0.0056, 8, 0, TILE_BRASS_762, r1=0.0046)
    b.add_cylinder_axis((0.012, 0.0, 0.0), (0.020, 0.0, 0.0), 0.0046, 8, 0, TILE_BRASS_762, r1=0.0039)
    return b.export_fbx("SM_FPS_Shell_762", bpy_mats)


def _build_supply_crate(bpy_mats):
    b = FPSMeshBuilder()
    b.add_box(0.0, 0.0, 0.175, 0.85, 0.50, 0.33, 0, TILE_SLEEVE_GORKA, uv_scale=1.2)
    b.add_box(0.0, 0.0, 0.358, 0.88, 0.53, 0.048, 0, TILE_SLEEVE_GORKA, uv_scale=1.2)
    for sx_b in (-0.36, 0.36):
        b.add_box(sx_b, 0.0, 0.19, 0.06, 0.54, 0.37, 0, TILE_BLUED_STEEL, uv_scale=1.8)
    for lx in (-0.22, 0.22):
        b.add_box(lx, -0.265, 0.33, 0.05, 0.02, 0.08, 0, TILE_BRASS_762, uv_scale=4.0)
        b.add_box(lx,  0.265, 0.33, 0.05, 0.02, 0.08, 0, TILE_BRASS_762, uv_scale=4.0)
    b.add_box(0.0, 0.0, 0.386, 0.20, 0.06, 0.012, 0, TILE_BAKELITE_MAG, uv_scale=3.0)
    b.add_box(0.0, 0.0, 0.386, 0.06, 0.20, 0.012, 0, TILE_BAKELITE_MAG, uv_scale=3.0)
    return b.export_fbx("SM_FPS_SupplyCrate", bpy_mats)


def build_all():
    bpy_mats = _setup_ak_materials()
    results = [
        _build_ak_body(bpy_mats),
        _build_ak_mag(bpy_mats),
        _build_ak_bolt(bpy_mats),
        _build_ak_flash(bpy_mats),
        _build_shell_762(bpy_mats),
        _build_supply_crate(bpy_mats),
    ]
    mf_p = os.path.join(OUT_DIR, "ak47_kit_manifest.json")
    with open(mf_p, "w", encoding="utf-8") as f:
        json.dump({"meshes": results}, f, indent=2)
    print(f"AK47_KIT_BLENDER_OK=1 count={len(results)} total_faces={sum(r['faces'] for r in results)}", flush=True)


if __name__ == "__main__":
    build_all()
