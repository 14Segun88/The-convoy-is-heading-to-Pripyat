# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 builder for 4 low-poly organic Dead-City Overgrowth FBX meshes:
  1. SM_Pri_YoungBirch.fbx   (~140-170 tris, 3.6m) - M_BirchBark + M_BirchLeaves
  2. SM_Pri_PineSapling.fbx  (~120-150 tris, 3.3m) - M_PineBark + M_PineNeedles
  3. SM_Pri_WildShrub.fbx    (~80-110 tris, 1.65x1.30m) - M_WildShrub
  4. SM_Pri_AsphaltGrass.fbx (~38-46 tris, 0.85x0.72m) - M_WildGrass
Uses arched 3D cupped boughs and spherical split vertex normals (never flat X-planes).
"""
from __future__ import annotations

import math
import random
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

OUT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\dead_city_kit")


def _get_or_make_mat(name: str, rgba: tuple[float, float, float, float]) -> bpy.types.Material:
    m = bpy.data.materials.new(name=name)
    m.use_nodes = True
    bs = m.node_tree.nodes.get("Principled BSDF")
    if bs:
        bs.inputs["Base Color"].default_value = rgba
        bs.inputs["Roughness"].default_value = 0.80
    return m


def _add_arched_bough(
    bm: bmesh.types.BMesh,
    uv_layer,
    mat_idx: int,
    origin: Vector,
    yaw_rad: float,
    pitch_rad: float,
    roll_rad: float,
    length: float,
    width: float,
    droop: float = 0.16,
    cup: float = 0.09,
    n_along: int = 2,
) -> None:
    """Builds a curved 3D cupped foliage bough (2x2 or 2x3 quad strip, 8-12 tris), root at v=0, tip at v=1."""
    rot = Euler((pitch_rad, roll_rad, yaw_rad), "XYZ").to_matrix()
    # 3 columns across width (u = 0.04, 0.50, 0.96), n_along+1 rows along length (v = 0..1)
    u_cols = (0.04, 0.50, 0.96)
    x_cols = (-0.5 * width, 0.0, 0.5 * width)
    grid = []
    for r in range(n_along + 1):
        t = float(r) / float(n_along)
        v_uv = t
        # Arched spine along +Y local, drooping gracefully toward tip in Z
        y_loc = t * length
        z_spine = -droop * length * (t * t) + (0.08 * length * math.sin(t * math.pi))
        row_vs = []
        for c_idx in range(3):
            x_loc = x_cols[c_idx] * (0.42 + 0.58 * math.sin(min(1.0, t * 0.85 + 0.18) * math.pi * 0.65))
            # Mild V/U-cupping across bough width so cross-sections aren't paper-flat
            z_cup = cup * width * (1.0 if c_idx != 1 else -0.45) * (0.4 + 0.6 * math.sin(t * math.pi))
            p_loc = Vector((x_loc, y_loc, z_spine + z_cup))
            v = bm.verts.new(origin + rot @ p_loc)
            row_vs.append((v, u_cols[c_idx], v_uv))
        grid.append(row_vs)

    for r in range(n_along):
        for c in range(2):
            v00, u00, w00 = grid[r][c]
            v10, u10, w10 = grid[r][c + 1]
            v11, u11, w11 = grid[r + 1][c + 1]
            v01, u01, w01 = grid[r + 1][c]
            f = bm.faces.new((v00, v10, v11, v01))
            f.material_index = mat_idx
            f.smooth = True
            uvs = [(u00, w00), (u10, w10), (u11, w11), (u01, w01)]
            for loop, uv in zip(f.loops, uvs):
                loop[uv_layer].uv = uv


def _add_curved_trunk(
    bm: bmesh.types.BMesh,
    uv_layer,
    mat_idx: int,
    points: list[tuple[Vector, float]],
    sides: int = 5,
    v_tile: float = 1.6,
) -> None:
    rings = []
    cum_len = 0.0
    prev_p = points[0][0]
    for i, (pt, rad) in enumerate(points):
        if i > 0:
            cum_len += (pt - prev_p).length
        prev_p = pt
        if i < len(points) - 1:
            tang = (points[i + 1][0] - pt).normalized()
        else:
            tang = (pt - points[i - 1][0]).normalized()
        quat = tang.to_track_quat("Z", "Y").to_matrix()
        row = []
        for s in range(sides):
            ang = 2.0 * math.pi * float(s) / float(sides)
            p = pt + quat @ Vector((rad * math.cos(ang), rad * math.sin(ang), 0.0))
            v = bm.verts.new(p)
            u_uv = float(s) / float(sides)
            v_uv = (cum_len * v_tile) % 1.0
            row.append((v, u_uv, v_uv))
        rings.append(row)

    for i in range(len(rings) - 1):
        ra, rb = rings[i], rings[i + 1]
        for s in range(sides):
            sn = (s + 1) % sides
            v00, u00, w00 = ra[s]
            v10, u10, w10 = ra[sn]
            v11, u11, w11 = rb[sn]
            v01, u01, w01 = rb[s]
            f = bm.faces.new((v00, v10, v11, v01))
            f.material_index = mat_idx
            f.smooth = True
            for loop, uv in zip(f.loops, [(u00, w00), (u10, w10), (u11, w11), (u01, w01)]):
                loop[uv_layer].uv = uv


def _apply_spherical_foliage_normals(obj: bpy.types.Object, canopy_center: Vector, foliage_mat_idx: int | None) -> None:
    """Sets soft outward+upward spherical normals on foliage verts for rounded tree/bush shading."""
    me = obj.data
    if hasattr(me, "use_auto_smooth"):
        me.use_auto_smooth = True

    fol_verts = set()
    for poly in me.polygons:
        if foliage_mat_idx is None or poly.material_index == foliage_mat_idx:
            for vi in poly.vertices:
                fol_verts.add(vi)

    # Calculate mesh vertex normals first cleanly
    v_normals = []
    for vi, v in enumerate(me.vertices):
        if vi in fol_verts:
            d = (v.co - canopy_center)
            d.z += 0.55  # upward sky bias prevents black undersides
            if d.length < 1e-4:
                d = Vector((0.0, 0.0, 1.0))
            v_normals.append(tuple(d.normalized()))
        else:
            n = v.normal
            if n.length < 1e-4:
                n = Vector((0.0, 0.0, 1.0))
            v_normals.append(tuple(n.normalized()))

    me.normals_split_custom_set_from_vertices(v_normals)


def _export_fbx(obj: bpy.types.Object, out_path: Path) -> int:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.fbx(
        filepath=str(out_path),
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
    tris = sum(max(1, len(p.vertices) - 2) for p in obj.data.polygons)
    return tris


def build_young_birch() -> int:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(301)
    m_bark = _get_or_make_mat("M_BirchBark", (0.76, 0.75, 0.72, 1.0))
    m_leaf = _get_or_make_mat("M_BirchLeaves", (0.45, 0.56, 0.24, 1.0))

    bm = bmesh.new()
    uv = bm.loops.layers.uv.verify()

    # Slender slightly curved white-birch trunk + 2 upper forks (3.6 m tall)
    _add_curved_trunk(bm, uv, 0, [
        (Vector((0.0, 0.0, -0.10)), 0.085),
        (Vector((0.03, -0.02, 0.90)), 0.068),
        (Vector((0.06, 0.02, 1.85)), 0.052),
        (Vector((0.02, 0.05, 2.75)), 0.034),
        (Vector((-0.02, 0.04, 3.45)), 0.014),
    ], sides=5)
    _add_curved_trunk(bm, uv, 0, [
        (Vector((0.05, 0.01, 1.55)), 0.032),
        (Vector((-0.24, 0.16, 2.25)), 0.020),
        (Vector((-0.48, 0.28, 2.85)), 0.010),
    ], sides=4)
    _add_curved_trunk(bm, uv, 0, [
        (Vector((0.04, 0.03, 1.95)), 0.028),
        (Vector((0.30, -0.22, 2.55)), 0.018),
        (Vector((0.52, -0.36, 3.05)), 0.009),
    ], sides=4)

    # 14 curved 3D leaf-fan boughs arranged across crown tiers
    tiers = [
        (Vector((0.04, 0.01, 1.55)), 5, 0.95, 0.85, 0.18),
        (Vector((0.03, 0.03, 2.25)), 5, 1.05, 0.92, 0.30),
        (Vector((0.00, 0.04, 2.95)), 4, 0.88, 0.78, 0.52),
    ]
    for origin, cnt, blen, bwid, pitch_base in tiers:
        for i in range(cnt):
            yaw = (2.0 * math.pi * i / cnt) + rng.uniform(-0.28, 0.28)
            pitch = pitch_base + rng.uniform(-0.14, 0.16)
            roll = rng.uniform(-0.35, 0.35)
            _add_arched_bough(bm, uv, 1, origin, yaw, pitch, roll, blen * rng.uniform(0.88, 1.12), bwid, droop=0.22, cup=0.10, n_along=2)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("SM_Pri_YoungBirch_M")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("SM_Pri_YoungBirch", me)
    ob.data.materials.append(m_bark)
    ob.data.materials.append(m_leaf)
    bpy.context.collection.objects.link(ob)
    _apply_spherical_foliage_normals(ob, Vector((0.0, 0.0, 2.25)), foliage_mat_idx=1)
    return _export_fbx(ob, OUT_DIR / "SM_Pri_YoungBirch.fbx")


def build_pine_sapling() -> int:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(302)
    m_bark = _get_or_make_mat("M_PineBark", (0.42, 0.31, 0.24, 1.0))
    m_needles = _get_or_make_mat("M_PineNeedles", (0.24, 0.38, 0.18, 1.0))

    bm = bmesh.new()
    uv = bm.loops.layers.uv.verify()

    _add_curved_trunk(bm, uv, 0, [
        (Vector((0.0, 0.0, -0.10)), 0.088),
        (Vector((0.02, 0.01, 0.90)), 0.068),
        (Vector((-0.02, 0.02, 1.90)), 0.048),
        (Vector((0.01, -0.01, 2.80)), 0.026),
        (Vector((0.0, 0.0, 3.30)), 0.010),
    ], sides=5)

    whorls = [
        (Vector((0.02, 0.01, 1.05)), 4, 1.02, 0.86, 0.02),
        (Vector((0.00, 0.02, 1.65)), 4, 0.94, 0.80, 0.14),
        (Vector((-0.01, 0.01, 2.25)), 4, 0.82, 0.72, 0.28),
        (Vector((0.00, 0.00, 2.82)), 3, 0.65, 0.58, 0.48),
    ]
    for origin, cnt, blen, bwid, pitch_base in whorls:
        for i in range(cnt):
            yaw = (2.0 * math.pi * i / cnt) + rng.uniform(-0.22, 0.22)
            pitch = pitch_base + rng.uniform(-0.10, 0.12)
            roll = rng.uniform(-0.25, 0.25)
            _add_arched_bough(bm, uv, 1, origin, yaw, pitch, roll, blen, bwid, droop=0.14, cup=0.08, n_along=2)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("SM_Pri_PineSapling_M")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("SM_Pri_PineSapling", me)
    ob.data.materials.append(m_bark)
    ob.data.materials.append(m_needles)
    bpy.context.collection.objects.link(ob)
    _apply_spherical_foliage_normals(ob, Vector((0.0, 0.0, 1.95)), foliage_mat_idx=1)
    return _export_fbx(ob, OUT_DIR / "SM_Pri_PineSapling.fbx")


def build_wild_shrub() -> int:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(303)
    m_shrub = _get_or_make_mat("M_WildShrub", (0.36, 0.46, 0.21, 1.0))

    bm = bmesh.new()
    uv = bm.loops.layers.uv.verify()

    # 11 arched radiating shrub boughs (outer low skirt + inner upright dome)
    for i in range(7):
        yaw = (2.0 * math.pi * i / 7.0) + rng.uniform(-0.20, 0.20)
        pitch = rng.uniform(0.32, 0.58)
        roll = rng.uniform(-0.28, 0.28)
        orig = Vector((math.cos(yaw) * 0.06, math.sin(yaw) * 0.06, -0.04))
        _add_arched_bough(bm, uv, 0, orig, yaw, pitch, roll, rng.uniform(0.76, 0.96), rng.uniform(0.66, 0.84), droop=0.18, cup=0.11, n_along=2)
    for i in range(4):
        yaw = (2.0 * math.pi * i / 4.0) + 0.45 + rng.uniform(-0.22, 0.22)
        pitch = rng.uniform(0.75, 1.05)
        roll = rng.uniform(-0.25, 0.25)
        orig = Vector((0.0, 0.0, 0.05))
        _add_arched_bough(bm, uv, 0, orig, yaw, pitch, roll, rng.uniform(0.78, 0.98), rng.uniform(0.62, 0.78), droop=0.14, cup=0.09, n_along=2)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("SM_Pri_WildShrub_M")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("SM_Pri_WildShrub", me)
    ob.data.materials.append(m_shrub)
    bpy.context.collection.objects.link(ob)
    _apply_spherical_foliage_normals(ob, Vector((0.0, 0.0, 0.35)), foliage_mat_idx=None)
    return _export_fbx(ob, OUT_DIR / "SM_Pri_WildShrub.fbx")


def build_asphalt_grass() -> int:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(304)
    m_grass = _get_or_make_mat("M_WildGrass", (0.42, 0.48, 0.22, 1.0))

    bm = bmesh.new()
    uv = bm.loops.layers.uv.verify()

    # 7 curving sedge grass clusters in a dense natural clump
    for i in range(7):
        yaw = (2.0 * math.pi * i / 7.0) + rng.uniform(-0.28, 0.28)
        pitch = rng.uniform(1.12, 1.38)
        roll = rng.uniform(-0.22, 0.22)
        rad = rng.uniform(0.03, 0.14) if i > 0 else 0.0
        orig = Vector((math.cos(yaw) * rad, math.sin(yaw) * rad, -0.04))
        _add_arched_bough(bm, uv, 0, orig, yaw, pitch, roll, rng.uniform(0.56, 0.76), rng.uniform(0.52, 0.68), droop=0.15, cup=0.08, n_along=2)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("SM_Pri_AsphaltGrass_M")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("SM_Pri_AsphaltGrass", me)
    ob.data.materials.append(m_grass)
    bpy.context.collection.objects.link(ob)
    _apply_spherical_foliage_normals(ob, Vector((0.0, 0.0, 0.05)), foliage_mat_idx=None)
    return _export_fbx(ob, OUT_DIR / "SM_Pri_AsphaltGrass.fbx")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t_birch = build_young_birch()
    t_pine = build_pine_sapling()
    t_shrub = build_wild_shrub()
    t_grass = build_asphalt_grass()
    print(f"DEAD_CITY_MESHES_OK=1 birch_tris={t_birch} pine_tris={t_pine} shrub_tris={t_shrub} grass_tris={t_grass}", flush=True)


if __name__ == "__main__":
    main()
