# -*- coding: utf-8 -*-
"""
Generates Organic Pyroclastic Explosion, Shockwave, Billowing Smoke Clusters, and Jagged
Voronoi-Sliced Concrete + Bent Steel Rebar (`арматура`) Rubble Shards in Blender 5.2!
Total disk footprint: < 2 MB for the entire reusable kit!
"""

import json
import math
import os
import random
import bmesh
import bpy

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
OUT_DIR = os.path.join(READY_DIR, "vfx_kit")
os.makedirs(OUT_DIR, exist_ok=True)


def _export_obj_fbx(ob, name):
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    out_p = os.path.join(OUT_DIR, f"{name}.fbx")
    bpy.ops.export_scene.fbx(
        filepath=out_p,
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="FACE",
        path_mode="STRIP",
    )
    return {"name": name, "fbx": out_p.replace("\\", "/"), "faces": len(ob.data.polygons)}


def _make_lobe_cloud(name, lobes, subdiv=2, turb_amp=0.22, seed=1, mat_name="M_VFX_SmokeMat", smooth=True):
    rng = random.Random(seed)
    bm = bmesh.new()
    for lx, ly, lz, rad in lobes:
        ret = bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=rad)
        for v in ret["verts"]:
            # Organic multi-frequency turbulent displacement so zero spherical look!
            nx, ny, nz = v.co.x / max(0.01, rad), v.co.y / max(0.01, rad), v.co.z / max(0.01, rad)
            disp = 1.0 + turb_amp * (
                0.55 * math.sin(nx * 4.3 + seed) * math.cos(ny * 3.9 - nz * 2.7)
                + 0.45 * math.cos(nz * 5.7 + nx * 3.1 + rng.uniform(-0.2, 0.2))
            )
            v.co.x = lx + v.co.x * disp
            v.co.y = ly + v.co.y * disp
            v.co.z = lz + v.co.z * disp

    uv_lay = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        f.smooth = smooth
        for lp in f.loops:
            co = lp.vert.co
            ang = math.atan2(co.y, co.x) / (2.0 * math.pi) + 0.5
            lp[uv_lay].uv = (ang * 2.0, (co.z + 1.5) * 0.5)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    inf = _export_obj_fbx(ob, name)
    inf["materials"] = [mat_name]
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)
    return inf


def _make_shockwave_ring(name="SM_VFX_ShockwaveRing"):
    bm = bmesh.new()
    n_seg = 36
    r_in, r_mid, r_out = 0.62, 0.88, 1.00
    ring_in, ring_top, ring_out, ring_bot = [], [], [], []
    for i in range(n_seg):
        a = 2.0 * math.pi * i / n_seg
        ca, sa = math.cos(a), math.sin(a)
        ring_in.append(bm.verts.new((r_in * ca, r_in * sa, 0.01)))
        ring_top.append(bm.verts.new((r_mid * ca, r_mid * sa, 0.14)))
        ring_out.append(bm.verts.new((r_out * ca, r_out * sa, 0.02)))
        ring_bot.append(bm.verts.new((r_mid * ca, r_mid * sa, -0.04)))

    uv_lay = bm.loops.layers.uv.new("UVMap")
    for i in range(n_seg):
        j = (i + 1) % n_seg
        for va, vb, vc, vd, u_a, u_b in [
            (ring_in[i], ring_top[i], ring_top[j], ring_in[j], 0.15, 0.65),
            (ring_top[i], ring_out[i], ring_out[j], ring_top[j], 0.65, 1.00),
            (ring_out[i], ring_bot[i], ring_bot[j], ring_out[j], 1.00, 0.50),
            (ring_bot[i], ring_in[i], ring_in[j], ring_bot[j], 0.50, 0.15),
        ]:
            f = bm.faces.new([va, vb, vc, vd])
            f.smooth = True
            f.loops[0][uv_lay].uv = (i / float(n_seg), u_a)
            f.loops[1][uv_lay].uv = (i / float(n_seg), u_b)
            f.loops[2][uv_lay].uv = ((i + 1) / float(n_seg), u_b)
            f.loops[3][uv_lay].uv = ((i + 1) / float(n_seg), u_a)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    mname = "M_VFX_ShockMat"
    mat = bpy.data.materials.get(mname) or bpy.data.materials.new(mname)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    inf = _export_obj_fbx(ob, name)
    inf["materials"] = [mname]
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)
    return inf


def _make_voronoi_rebar_shard(idx, outer_mat_name):
    """
    Creates a jagged Voronoi-fractured concrete slab shard with broken edges (`crete_beton_lom`)
    and bent rusted steel rebar rods (`mtl_rust_dark`) sticking out of the fractured sides!
    """
    rng = random.Random(900 + idx * 37)
    name = f"SM_VFX_RubbleRebar_{idx:02d}"
    bm = bmesh.new()

    # Start from a subdivided concrete panel slab (1.6m x 1.1m x 0.28m)
    bmesh.ops.create_cube(bm, size=1.0)
    sx = rng.uniform(1.25, 1.95)
    sy = rng.uniform(0.85, 1.45)
    sz = rng.uniform(0.22, 0.34)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz

    # Slice with 5 random angled Voronoi fracture planes and cap with jagged broken-concrete faces!
    for c_i in range(5):
        ang = math.radians(c_i * 72.0 + rng.uniform(-22.0, 22.0))
        nx = math.cos(ang) * rng.uniform(0.75, 1.0)
        ny = math.sin(ang) * rng.uniform(0.75, 1.0)
        nz = rng.uniform(-0.32, 0.32)
        dist = rng.uniform(0.36, 0.62)
        pco = (nx * dist, ny * dist, nz * 0.15)
        geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
        bmesh.ops.bisect_plane(
            bm,
            geom=geom,
            plane_co=pco,
            plane_no=(nx, ny, nz),
            clear_outer=True,
            use_snap_center=False,
        )
        # Fill the sliced fracture face!
        open_edges = [e for e in bm.edges if len(e.link_faces) == 1]
        if open_edges:
            bmesh.ops.holes_fill(bm, edges=open_edges, sides=24)

    # Displace perimeter vertices slightly for rough chipped concrete edges
    for v in bm.verts:
        v.co.x += rng.uniform(-0.04, 0.04)
        v.co.y += rng.uniform(-0.04, 0.04)
        v.co.z += rng.uniform(-0.02, 0.02)

    # Assign material 0 = outer facade/balcony/wallpaper on top/bottom, material 1 = broken concrete (`beton_lom`) on jagged sides!
    for f in bm.faces:
        f.smooth = False
        f.material_index = 0 if abs(f.normal.z) > 0.68 else 1

    # Add 3 protruding bent steel rebar rods (`арматура`, material 2 = `M_Pri_mtl_mtl_rust_dark_opa`)!
    for r_i in range(3):
        ra = math.radians(r_i * 115.0 + rng.uniform(-25.0, 25.0))
        dx, dy = math.cos(ra), math.sin(ra)
        px, py = -dy, dx
        r_thick = 0.022
        len_1 = rng.uniform(0.35, 0.68)
        len_2 = rng.uniform(0.18, 0.35)
        bend_z = rng.uniform(-0.18, 0.22)
        # Segment 1 (sticking out from broken edge) + Segment 2 (bent tip!)
        x0, y0, z0 = dx * 0.15 + px * (r_i - 1) * 0.18, dy * 0.15 + py * (r_i - 1) * 0.18, rng.uniform(-0.05, 0.05)
        x1, y1, z1 = x0 + dx * len_1, y0 + dy * len_1, z0 + rng.uniform(-0.06, 0.06)
        x2, y2, z2 = x1 + dx * len_2 + px * 0.10, y1 + dy * len_2 + py * 0.10, z1 + bend_z
        for (ax, ay, az), (bx, by, bz) in [((x0, y0, z0), (x1, y1, z1)), ((x1, y1, z1), (x2, y2, z2))]:
            va = [
                bm.verts.new((ax - px * r_thick, ay - py * r_thick, az - r_thick)),
                bm.verts.new((ax + px * r_thick, ay + py * r_thick, az - r_thick)),
                bm.verts.new((ax + px * r_thick, ay + py * r_thick, az + r_thick)),
                bm.verts.new((ax - px * r_thick, ay - py * r_thick, az + r_thick)),
            ]
            vb = [
                bm.verts.new((bx - px * r_thick, by - py * r_thick, bz - r_thick)),
                bm.verts.new((bx + px * r_thick, by + py * r_thick, bz - r_thick)),
                bm.verts.new((bx + px * r_thick, by + py * r_thick, bz + r_thick)),
                bm.verts.new((bx - px * r_thick, by - py * r_thick, bz + r_thick)),
            ]
            for s_k in range(4):
                sn = (s_k + 1) % 4
                rf = bm.faces.new([va[s_k], va[sn], vb[sn], vb[s_k]])
                rf.material_index = 2

    uv_lay = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        nrm = f.normal
        for lp in f.loops:
            co = lp.vert.co
            if abs(nrm.z) >= 0.6:
                lp[uv_lay].uv = (co.x / 1.5, co.y / 1.5)
            else:
                lp[uv_lay].uv = ((co.x + co.y) / 1.2, co.z / 1.2)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()

    mats_used = [
        outer_mat_name,
        "M_Pri_crete_crete_beton_lom_opa",
        "M_Pri_mtl_mtl_rust_dark_opa",
    ]
    for mn in mats_used:
        m = bpy.data.materials.get(mn) or bpy.data.materials.new(mn)
        me.materials.append(m)

    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    inf = _export_obj_fbx(ob, name)
    inf["materials"] = mats_used
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)
    return inf


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    manifest = {"meshes": []}

    # 1. 12-Lobe Pyroclastic Fireball Core (organic cauliflower detonation!)
    pyro_lobes = [
        (0.0, 0.0, 0.05, 0.68),
        (0.42, 0.18, 0.22, 0.48), (-0.44, 0.15, 0.20, 0.50),
        (0.15, 0.46, 0.18, 0.46), (-0.18, -0.45, 0.24, 0.49),
        (0.32, -0.34, 0.35, 0.44), (-0.34, 0.36, 0.38, 0.45),
        (0.08, -0.12, 0.58, 0.52), (-0.15, 0.18, 0.62, 0.46),
        (0.48, -0.08, -0.10, 0.40), (-0.45, -0.14, -0.08, 0.42),
        (0.05, 0.42, -0.12, 0.39),
    ]
    manifest["meshes"].append(_make_lobe_cloud("SM_VFX_PyroCore", pyro_lobes, subdiv=2, turb_amp=0.26, seed=11, mat_name="M_VFX_PyroCore"))

    # 2. Supersonic Shockwave Ring
    manifest["meshes"].append(_make_shockwave_ring("SM_VFX_ShockwaveRing"))

    # 3. Two Organic Multi-Puff Billowing Smoke Clusters (for rising & dispersing wind columns!)
    smoke_a = [
        (0.0, 0.0, 0.0, 0.62),
        (0.48, 0.20, 0.16, 0.52), (-0.50, 0.12, 0.14, 0.54),
        (0.12, 0.52, 0.22, 0.48), (-0.18, -0.48, 0.18, 0.50),
        (0.30, -0.30, 0.42, 0.46), (-0.28, 0.32, 0.46, 0.48),
        (0.05, 0.06, 0.62, 0.45), (-0.08, -0.10, -0.32, 0.42),
    ]
    smoke_b = [
        (0.0, 0.0, 0.04, 0.58),
        (0.54, -0.16, 0.12, 0.50), (-0.44, -0.26, 0.20, 0.53),
        (-0.10, 0.54, 0.16, 0.49), (0.24, 0.42, 0.36, 0.46),
        (-0.34, 0.22, 0.48, 0.47), (0.28, -0.38, 0.32, 0.44),
        (-0.04, -0.08, 0.64, 0.48), (0.12, 0.10, -0.30, 0.40),
    ]
    manifest["meshes"].append(_make_lobe_cloud("SM_VFX_SmokeCluster_A", smoke_a, subdiv=2, turb_amp=0.20, seed=22, mat_name="M_VFX_SmokeDithered"))
    manifest["meshes"].append(_make_lobe_cloud("SM_VFX_SmokeCluster_B", smoke_b, subdiv=2, turb_amp=0.22, seed=33, mat_name="M_VFX_SmokeDithered"))

    # 4. Six Jagged Voronoi-Fractured Concrete + Bent Steel Rebar Shards!
    shard_mats = [
        "M_Pri_wall_wall_house_white_01_opa",
        "M_Pri_wall_wall_house_red_01_opa",
        "M_Pri_mtl_mtl_rja_blue_opa",
        "M_Pri_mtl_mtl_red_painted_opa",
        "M_Pri_wall_wall_wallpaper_03_opa",
        "M_Pri_briks_briks_br4_opa",
    ]
    for idx, smat in enumerate(shard_mats):
        manifest["meshes"].append(_make_voronoi_rebar_shard(idx, smat))

    mf_p = os.path.join(OUT_DIR, "vfx_kit_manifest.json")
    with open(mf_p, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    for m in manifest["meshes"]:
        print(f"VFX_MESH {m['name']:24s} faces={m['faces']:4d} mats={m['materials']}", flush=True)
    print("VFX_KIT_BUILD_OK=1", flush=True)


if __name__ == "__main__":
    main()
