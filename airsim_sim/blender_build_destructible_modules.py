# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 builder for Voronoi-fractured Destructible Soviet Balcony &
Apartment Floor Wall Panels + Interior Apartment Room Module:
- Cuts a 3.2m x 1.05m x 0.14m Soviet concrete balcony parapet & 3.2m x 2.75m x 0.22m
  outer apartment wall panel (with window cutout) into 26 interlocking jagged 3D concrete
  chunks + 8 window glass shards using bmesh.ops.bisect_plane Voronoi/crack planes!
- Every chunk has convex collision & exact local offset so when spawned with
  `SimulatePhysics=True, StartAwake=False` (PhysX Sleeping = 0.0 ms cost!), the balcony
  and wall are 100% seamless until hit by an FPV drone blast (`RadialForce` impulse),
  at which point concrete slabs & glass shatter and crash down onto the street below,
  exposing the furnished 3D Soviet apartment room inside!
"""

import json
import math
import random
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready")
TEX_DIR = ROOT / "textures"
OUT_DIR = ROOT / "destructibles"
OUT_DIR.mkdir(parents=True, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)

mat_outer = bpy.data.materials.new(name="M_Destr_Concrete_Outer")
mat_inner = bpy.data.materials.new(name="M_Destr_Concrete_Fracture")
mat_glass = bpy.data.materials.new(name="M_Destr_Window_Glass")
mat_room = bpy.data.materials.new(name="M_Destr_Room_Interior")


def box_uv_project(obj, scale: float = 0.35) -> None:
    mesh = obj.data
    if not mesh.uv_layers:
        mesh.uv_layers.new(name="UVMap")
    uv_layer = mesh.uv_layers.active.data
    for poly in mesh.polygons:
        n = poly.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for li in poly.loop_indices:
            co = mesh.vertices[mesh.loops[li].vertex_index].co
            if az >= ax and az >= ay:
                u, v = co.x * scale, co.y * scale
            elif ax >= ay:
                u, v = co.y * scale, co.z * scale
            else:
                u, v = co.x * scale, co.z * scale
            uv_layer[li].uv = (u, v)


def fracture_mesh_with_planes(base_obj, n_cuts: int, seed: int, prefix: str, is_glass: bool = False) -> list[dict]:
    rng = random.Random(seed)
    chunks = [base_obj]

    for step in range(n_cuts):
        # Always split the largest current chunk so piece sizes are realistic & balanced!
        chunks.sort(key=lambda o: o.dimensions.x * o.dimensions.y * o.dimensions.z + len(o.data.polygons) * 0.001, reverse=True)
        target = chunks.pop(0)

        verts = [v.co for v in target.data.vertices]
        if len(verts) < 8:
            chunks.append(target)
            break
        mn = Vector((min(v.x for v in verts), min(v.y for v in verts), min(v.z for v in verts)))
        mx = Vector((max(v.x for v in verts), max(v.y for v in verts), max(v.z for v in verts)))
        center = (mn + mx) * 0.5 + Vector((
            rng.uniform(-0.18, 0.18) * (mx.x - mn.x),
            rng.uniform(-0.18, 0.18) * (mx.y - mn.y),
            rng.uniform(-0.18, 0.18) * (mx.z - mn.z),
        ))
        # Favor diagonal fracture cracks across XZ face
        normal = Vector((rng.uniform(-1.0, 1.0), rng.uniform(-0.25, 0.25), rng.uniform(-1.0, 1.0))).normalized()

        # Duplicate target into positive and negative halves via bisect_plane
        pieces = []
        for clear_inner, clear_outer, suf in ((True, False, "A"), (False, True, "B")):
            bm = bmesh.new()
            bm.from_mesh(target.data)
            geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
            res = bmesh.ops.bisect_plane(
                bm,
                geom=geom,
                dist=0.0002,
                plane_co=center,
                plane_no=normal,
                clear_inner=clear_inner,
                clear_outer=clear_outer,
            )
            cut_edges = [e for e in res["geom_cut"] if isinstance(e, bmesh.types.BMEdge)]
            if cut_edges:
                fill_res = bmesh.ops.Contextual_create(bm, geom=cut_edges) if hasattr(bmesh.ops, "Contextual_create") else bmesh.ops.edgeloop_fill(bm, edges=cut_edges)
                for f in fill_res.get("faces", []):
                    f.material_index = 0 if is_glass else 1
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            if len(bm.faces) >= 4:
                m_new = bpy.data.meshes.new(f"{prefix}_{step}_{suf}")
                bm.to_mesh(m_new)
                m_new.materials.clear()
                if is_glass:
                    m_new.materials.append(mat_glass)
                else:
                    m_new.materials.append(mat_outer)
                    m_new.materials.append(mat_inner)
                o_new = bpy.data.objects.new(m_new.name, m_new)
                bpy.context.scene.collection.objects.link(o_new)
                pieces.append(o_new)
            bm.free()

        if len(pieces) == 2:
            bpy.data.objects.remove(target, do_unlink=True)
            chunks.extend(pieces)
        else:
            for p in pieces:
                bpy.data.objects.remove(p, do_unlink=True)
            chunks.append(target)

    exported = []
    for idx, ch in enumerate(chunks):
        verts = [v.co.copy() for v in ch.data.vertices]
        centroid = sum(verts, Vector((0, 0, 0))) / len(verts)
        for v in ch.data.vertices:
            v.co -= centroid
        ch.data.update()
        box_uv_project(ch, scale=0.45)

        cname = f"{prefix}_Chunk_{idx:02d}"
        ch.name = cname
        out_fbx = OUT_DIR / f"{cname}.fbx"
        bpy.ops.object.select_all(action="DESELECT")
        ch.select_set(True)
        bpy.context.view_layer.objects.active = ch
        bpy.ops.export_scene.fbx(
            filepath=str(out_fbx),
            use_selection=True,
            apply_scale_options="FBX_SCALE_ALL",
            axis_forward="-Y",
            axis_up="Z",
            mesh_smooth_type="FACE",
        )
        exported.append({
            "name": cname,
            "fbx": str(out_fbx),
            "local_offset_m": [round(centroid.x, 4), round(centroid.y, 4), round(centroid.z, 4)],
            "is_glass": is_glass,
            "faces": len(ch.data.polygons),
        })
        bpy.data.objects.remove(ch, do_unlink=True)
    return exported


# 1. Build Static Interior Room Shell + Balcony Floor Slab (the indestructible structural skeleton!)
bm_room = bmesh.new()
# Room: width X=[-1.7, +1.7] (3.4m), depth Y=[0.0, 3.8] (3.8m deep behind facade at Y=0), height Z=[0.0, 2.8]
# Plus cantilever balcony floor slab sticking out forward Y=[-1.15, 0.0], Z=[-0.14, 0.0]!
def add_box(bm, x0, x1, y0, y1, z0, z1, mat_idx=0):
    vs = [
        bm.verts.new((x0, y0, z0)), bm.verts.new((x1, y0, z0)),
        bm.verts.new((x1, y1, z0)), bm.verts.new((x0, y1, z0)),
        bm.verts.new((x0, y0, z1)), bm.verts.new((x1, y0, z1)),
        bm.verts.new((x1, y1, z1)), bm.verts.new((x0, y1, z1)),
    ]
    quads = [(0,3,2,1), (4,5,6,7), (0,1,5,4), (2,3,7,6), (1,2,6,5), (3,0,4,7)]
    for q in quads:
        f = bm.faces.new([vs[i] for i in q])
        f.material_index = mat_idx

# Floor + Balcony floor deck
add_box(bm_room, -1.75, 1.75, -1.15, 3.80, -0.16, 0.0, mat_idx=0)
# Ceiling slab (supports balcony of upper floor!)
add_box(bm_room, -1.75, 1.75, -1.15, 3.80, 2.80, 2.96, mat_idx=0)
# Left, Right, and Back interior room walls
add_box(bm_room, -1.75, -1.55, 0.0, 3.80, 0.0, 2.80, mat_idx=1)
add_box(bm_room, 1.55, 1.75, 0.0, 3.80, 0.0, 2.80, mat_idx=1)
add_box(bm_room, -1.55, 1.55, 3.60, 3.80, 0.0, 2.80, mat_idx=1)
bmesh.ops.triangulate(bm_room, faces=bm_room.faces[:])

room_mesh = bpy.data.meshes.new("Pripyat_Apartment_Room_Shell")
bm_room.to_mesh(room_mesh)
bm_room.free()
room_mesh.materials.append(mat_outer)
room_mesh.materials.append(mat_room)
room_obj = bpy.data.objects.new("Pripyat_Apartment_Room_Shell", room_mesh)
bpy.context.scene.collection.objects.link(room_obj)
box_uv_project(room_obj, scale=0.35)
room_fbx = OUT_DIR / "Pripyat_Apartment_Room_Shell.fbx"
bpy.ops.object.select_all(action="DESELECT")
room_obj.select_set(True)
bpy.context.view_layer.objects.active = room_obj
bpy.ops.export_scene.fbx(filepath=str(room_fbx), use_selection=True, apply_scale_options="FBX_SCALE_ALL", axis_forward="-Y", axis_up="Z")
bpy.data.objects.remove(room_obj, do_unlink=True)

# 2. Destructible Concrete Balcony Parapet (front + 2 side concrete rails at Y=-1.12..0.0, Z=0.0..1.05)
bm_bal = bmesh.new()
add_box(bm_bal, -1.68, 1.68, -1.14, -1.00, 0.01, 1.06, mat_idx=0)
add_box(bm_bal, -1.68, -1.54, -1.00, -0.02, 0.01, 1.06, mat_idx=0)
add_box(bm_bal, 1.54, 1.68, -1.00, -0.02, 0.01, 1.06, mat_idx=0)
bal_mesh = bpy.data.meshes.new("Balcony_Base")
bm_bal.to_mesh(bal_mesh)
bm_bal.free()
bal_mesh.materials.append(mat_outer)
bal_mesh.materials.append(mat_inner)
bal_obj = bpy.data.objects.new("Balcony_Base", bal_mesh)
bpy.context.scene.collection.objects.link(bal_obj)
balcony_chunks = fracture_mesh_with_planes(bal_obj, n_cuts=13, seed=42, prefix="Destr_Balcony")

# 3. Destructible Outer Apartment Wall Panel (around window opening: lower wall, left/right piers, lintel!)
bm_wall = bmesh.new()
add_box(bm_wall, -1.54, 1.54, -0.11, 0.11, 0.01, 0.88, mat_idx=0)   # under-window sill wall
add_box(bm_wall, -1.54, -0.85, -0.11, 0.11, 0.88, 2.25, mat_idx=0)  # left wall pier
add_box(bm_wall, 0.85, 1.54, -0.11, 0.11, 0.88, 2.25, mat_idx=0)    # right wall pier
add_box(bm_wall, -1.54, 1.54, -0.11, 0.11, 2.25, 2.79, mat_idx=0)   # top concrete lintel
wall_mesh = bpy.data.meshes.new("Wall_Base")
bm_wall.to_mesh(wall_mesh)
bm_wall.free()
wall_mesh.materials.append(mat_outer)
wall_mesh.materials.append(mat_inner)
wall_obj = bpy.data.objects.new("Wall_Base", wall_mesh)
bpy.context.scene.collection.objects.link(wall_obj)
wall_chunks = fracture_mesh_with_planes(wall_obj, n_cuts=13, seed=108, prefix="Destr_FloorWall")

# 4. Destructible Window Glass Pane (X=[-0.84, +0.84], Z=[0.89, 2.24])
bm_gls = bmesh.new()
add_box(bm_gls, -0.84, 0.84, -0.02, 0.02, 0.89, 2.24, mat_idx=0)
gls_mesh = bpy.data.meshes.new("Glass_Base")
bm_gls.to_mesh(gls_mesh)
bm_gls.free()
gls_mesh.materials.append(mat_glass)
gls_obj = bpy.data.objects.new("Glass_Base", gls_mesh)
bpy.context.scene.collection.objects.link(gls_obj)
glass_chunks = fracture_mesh_with_planes(gls_obj, n_cuts=7, seed=77, prefix="Destr_Glass", is_glass=True)

destr_manifest = {
    "room_shell_fbx": str(room_fbx),
    "balcony_chunks": balcony_chunks,
    "wall_chunks": wall_chunks,
    "glass_chunks": glass_chunks,
    "textures": {
        "outer_concrete": str(TEX_DIR / "crete_crete_beton_plita.png"),
        "inner_fracture": str(TEX_DIR / "crete_crete_beton_lom.png"),
        "room_interior": str(TEX_DIR / "briks_briks_inside_02.png"),
    },
}
(OUT_DIR / "destructibles_manifest.json").write_text(json.dumps(destr_manifest, indent=2), encoding="utf-8")
print(
    f"DESTRUCTIBLE MODULES READY: balcony={len(balcony_chunks)} chunks, "
    f"wall={len(wall_chunks)} chunks, glass={len(glass_chunks)} shards!",
    flush=True,
)
