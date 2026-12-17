# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 builder for `SM_Pri_FallenLeafCluster.fbx`:
12 triangles (3 gently arched, staggered cards representing a ~42 cm scatter of 5 fallen leaves),
upward normals (0,0,1) so resting ground leaves match ground illumination cleanly.
"""
from __future__ import annotations

import math
from pathlib import Path
import bmesh
import bpy
from mathutils import Euler, Vector

OUT_FBX = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\dead_city_kit\SM_Pri_FallenLeafCluster.fbx")


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mat = bpy.data.materials.new(name="M_FallenLeaves")
    mat.use_nodes = True

    bm = bmesh.new()
    uv = bm.loops.layers.uv.verify()

    # 3 staggered slightly cupped leaf-cluster quads (6 tris -> or 2x2 quads = 12 tris, span ~0.42m x 0.42m x 0.04m)
    cards = [
        (Vector((0.0, 0.0, 0.004)), 0.0, 0.02, 0.01, 0.42, 0.42),
        (Vector((0.03, -0.02, 0.012)), 0.95, -0.06, 0.04, 0.36, 0.36),
        (Vector((-0.02, 0.03, 0.018)), 2.10, 0.05, -0.05, 0.34, 0.34),
    ]
    for c_pos, yaw, pitch, roll, sx, sy in cards:
        rot = Euler((pitch, roll, yaw), "XYZ").to_matrix()
        hx, hy = sx * 0.5, sy * 0.5
        # 2x1 bowed strip (4 tris each -> 12 tris total)
        cols_x = (-hx, 0.0, hx)
        cols_u = (0.02, 0.50, 0.98)
        rows_y = (-hy, hy)
        rows_v = (0.02, 0.98)
        grid = []
        for ry, rv in zip(rows_y, rows_v):
            rverts = []
            for cx_l, cu in zip(cols_x, cols_u):
                dz = 0.014 if abs(cx_l) > 0.01 else -0.002
                v = bm.verts.new(c_pos + rot @ Vector((cx_l, ry, dz)))
                rverts.append((v, cu, rv))
            grid.append(rverts)
        for ci in range(2):
            v00, u00, w00 = grid[0][ci]
            v10, u10, w10 = grid[0][ci + 1]
            v11, u11, w11 = grid[1][ci + 1]
            v01, u01, w01 = grid[1][ci]
            f = bm.faces.new((v00, v10, v11, v01))
            f.material_index = 0
            f.smooth = True
            for loop, uvp in zip(f.loops, ((u00, w00), (u10, w10), (u11, w11), (u01, w01))):
                loop[uv].uv = uvp

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("SM_Pri_FallenLeafCluster_M")
    bm.to_mesh(me)
    bm.free()

    ob = bpy.data.objects.new("SM_Pri_FallenLeafCluster", me)
    ob.data.materials.append(mat)
    bpy.context.collection.objects.link(ob)

    up_normals = [(0.0, 0.0, 1.0) for _ in range(len(me.vertices))]
    me.normals_split_custom_set_from_vertices(up_normals)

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
    tris = sum(max(1, len(p.vertices) - 2) for p in me.polygons)
    print(f"FALLEN_LEAVES_FBX_OK=1 tris={tris} path={OUT_FBX}")


if __name__ == "__main__":
    main()
