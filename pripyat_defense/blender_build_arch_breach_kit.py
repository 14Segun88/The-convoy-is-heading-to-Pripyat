# -*- coding: utf-8 -*-
"""
Headless Blender builder for jagged concrete arch breach rim with bent rebar (`SM_Breach_ArchRim`).
Units: meters. Opening in Y-Z plane, origin at bottom center, X = wall normal.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

OUT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\breach_kit")
OUT_FBX = OUT_DIR / "SM_Breach_ArchRim.fbx"


def _make_mat(name: str, rgba: tuple, roughness: float, metallic: float = 0.0):
    m = bpy.data.materials.new(name=name)
    m.use_nodes = True
    bs = m.node_tree.nodes.get("Principled BSDF")
    if bs:
        bs.inputs["Base Color"].default_value = rgba
        bs.inputs["Roughness"].default_value = roughness
        bs.inputs["Metallic"].default_value = metallic
    return m


def _contour_points(hw: float = 0.70, rect_h: float = 1.61):
    """Returns ~24 (pos_yz, inward_normal_yz) samples around sides + semicircular arch."""
    pts = []
    # Left & right vertical jambs (6 chunks each = 12)
    off = hw + 0.06
    for i in range(6):
        z = 0.14 + (rect_h - 0.18) * (i / 5.0)
        pts.append((Vector((0.0, -off, z)), Vector((0.0, 1.0, 0.0))))
        pts.append((Vector((0.0, off, z)), Vector((0.0, -1.0, 0.0))))
    # Top semicircular arc (12 chunks spanning angles ~15..165 deg)
    n_arc = 12
    for i in range(n_arc):
        ang = math.radians(12.0 + 156.0 * (i / (n_arc - 1)))
        cy = math.cos(ang) * off
        cz = rect_h + math.sin(ang) * off
        nrm = Vector((0.0, -math.cos(ang), -math.sin(ang))).normalized()
        pts.append((Vector((0.0, cy, cz)), nrm))
    return pts


def build_arch_breach_kit():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(20090426)

    m_conc = _make_mat("M_Breach_Concrete", (0.42, 0.40, 0.37, 1.0), roughness=0.90, metallic=0.0)
    m_rebar = _make_mat("M_Breach_Rebar", (0.30, 0.16, 0.08, 1.0), roughness=0.55, metallic=0.60)

    c_pts = _contour_points(hw=0.70, rect_h=1.61)

    # 1. Irregular concrete chunks along arch contour (~24 chunks)
    bm_c = bmesh.new()
    for p, _n in c_pts:
        sx = rng.uniform(0.24, 0.34)
        sy = rng.uniform(0.14, 0.26)
        sz = rng.uniform(0.12, 0.24)
        rot = Euler((
            rng.uniform(-0.22, 0.22),
            rng.uniform(-0.22, 0.22),
            rng.uniform(-0.22, 0.22),
        ), "XYZ").to_matrix().to_4x4()
        xf = Matrix.Translation(p) @ rot @ Matrix.Diagonal((sx, sy, sz, 1.0))
        ret = bmesh.ops.create_cube(bm_c, size=1.0, matrix=xf)
        # Jitter cube vertices slightly for fractured jagged silhouette
        for v in ret["verts"]:
            v.co.x += rng.uniform(-0.025, 0.025)
            v.co.y += rng.uniform(-0.020, 0.020)
            v.co.z += rng.uniform(-0.020, 0.020)
    bmesh.ops.recalc_face_normals(bm_c, faces=bm_c.faces)
    me_c = bpy.data.meshes.new("BreachConcrete_M")
    bm_c.to_mesh(me_c)
    bm_c.free()
    ob_c = bpy.data.objects.new("BreachConcrete", me_c)
    ob_c.data.materials.append(m_conc)
    bpy.context.collection.objects.link(ob_c)

    # 2. 12 bent rebar rods (r=0.006 m, 2 segments 0.15-0.25 m with 20-40 deg bend)
    bm_r = bmesh.new()
    rebar_indices = [1, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23]
    for idx in rebar_indices:
        p, inward = c_pts[idx]
        x_off = rng.uniform(-0.09, 0.09)
        l1 = rng.uniform(0.15, 0.25)
        l2 = rng.uniform(0.15, 0.25)
        bend = math.radians(rng.uniform(20.0, 40.0) * rng.choice((-1.0, 1.0)))

        # Segment 1 protrudes mostly into opening + slightly outward in X
        d1 = Vector((
            rng.uniform(-0.35, 0.35),
            inward.y + rng.uniform(-0.18, 0.18),
            inward.z + rng.uniform(-0.18, 0.18),
        )).normalized()
        q1 = d1.to_track_quat("Z", "Y").to_matrix().to_4x4()
        start = Vector((x_off, p.y, p.z)) - d1 * 0.06
        mid = start + d1 * l1
        c1_mat = Matrix.Translation(0.5 * (start + mid)) @ q1
        bmesh.ops.create_cone(
            bm_r, cap_ends=True, cap_tris=False, segments=8,
            radius1=0.006, radius2=0.006, depth=l1, matrix=c1_mat,
        )

        # Segment 2 bends 20-40 deg relative to d1
        d2 = (Euler((bend * 0.7, bend, bend * 0.5), "XYZ").to_matrix() @ d1).normalized()
        q2 = d2.to_track_quat("Z", "Y").to_matrix().to_4x4()
        end = mid + d2 * l2
        c2_mat = Matrix.Translation(0.5 * (mid + end)) @ q2
        bmesh.ops.create_cone(
            bm_r, cap_ends=True, cap_tris=False, segments=8,
            radius1=0.006, radius2=0.0055, depth=l2, matrix=c2_mat,
        )
    bmesh.ops.recalc_face_normals(bm_r, faces=bm_r.faces)
    me_r = bpy.data.meshes.new("BreachRebar_M")
    bm_r.to_mesh(me_r)
    bm_r.free()
    ob_r = bpy.data.objects.new("BreachRebar", me_r)
    ob_r.data.materials.append(m_rebar)
    bpy.context.collection.objects.link(ob_r)

    bpy.ops.object.select_all(action="DESELECT")
    ob_c.select_set(True)
    ob_r.select_set(True)
    bpy.context.view_layer.objects.active = ob_c
    bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = "SM_Breach_ArchRim"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.export_scene.fbx(
        filepath=str(OUT_FBX),
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="FACE",
        add_leaf_bones=False,
        bake_anim=False,
        path_mode="STRIP",
    )
    print(f"ARCH_RIM_EXPORT_OK=1 faces={len(ob.data.polygons)}", flush=True)


if __name__ == "__main__":
    build_arch_breach_kit()
