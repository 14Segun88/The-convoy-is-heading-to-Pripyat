# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 exporter that converts downloaded PolyHaven CC0 photogrammetry scans
+ modular Pripyat apartment & factory kits + tactical boat/soldier models into
UE 4.27-ready StaticMesh .fbx files + a clean PBR texture manifest.
"""

import json
import math
import os
import shutil
import bpy
from mathutils import Euler, Matrix, Vector
from pathlib import Path

PH_ROOT = Path(r"D:\AirSim_UE4\Assets\PolyHaven")
LOCAL_MODELS = Path(r"c:\Users\123\Desktop\Наталья проф\godot_sim\assets\models")
OUT_ROOT = Path(r"D:\AirSim_UE4\Assets\UE4_Ready")
TEX_OUT = OUT_ROOT / "textures"
OUT_ROOT.mkdir(parents=True, exist_ok=True)
TEX_OUT.mkdir(parents=True, exist_ok=True)

MANIFEST = {"meshes": {}, "materials": {}}


def _clean_name(s: str) -> str:
    keep = []
    for ch in s:
        if ch.isalnum() or ch == "_":
            keep.append(ch)
        else:
            keep.append("_")
    res = "".join(keep).strip("_")
    while "__" in res:
        res = res.replace("__", "_")
    return res or "Mat"


def _clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _load_gltf(asset_id: str):
    folder = PH_ROOT / asset_id
    files = list(folder.glob("*.gltf")) + list(folder.glob("*.glb"))
    if not files:
        raise FileNotFoundError(f"No gltf/glb in {folder}")
    bpy.ops.import_scene.gltf(filepath=str(files[0]))


def _extract_material_textures(mat) -> dict:
    info = {"diff": None, "nor_gl": None, "arm": None, "alpha": None, "base_rgba": [0.6, 0.6, 0.6, 1.0]}
    if not mat or not mat.use_nodes or not mat.node_tree:
        return info

    for node in mat.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            bc = node.inputs.get("Base Color")
            if bc and not bc.is_linked:
                val = list(bc.default_value)
                info["base_rgba"] = [float(x) for x in val]
        elif node.type == "TEX_IMAGE" and node.image:
            raw_path = bpy.path.abspath(node.image.filepath_raw or node.image.filepath)
            p = Path(raw_path)
            if not p.exists() and node.image.packed_file:
                unpacked = TEX_OUT / f"{_clean_name(mat.name)}_{_clean_name(node.image.name)}.png"
                node.image.filepath_raw = str(unpacked)
                node.image.file_format = "PNG"
                node.image.save()
                p = unpacked
            if p.exists():
                dst = TEX_OUT / p.name
                if not dst.exists():
                    shutil.copy2(p, dst)
                low = p.name.lower()
                if "nor_gl" in low or "normal" in low or "nor_dx" in low:
                    info["nor_gl"] = str(dst)
                elif "_arm" in low or "rough" in low or "orm" in low:
                    info["arm"] = str(dst)
                elif "alpha" in low or "opacity" in low:
                    info["alpha"] = str(dst)
                elif "diff" in low or "color" in low or "albedo" in low or info["diff"] is None:
                    info["diff"] = str(dst)
    return info


def _record_object_materials(obj):
    for slot in obj.material_slots:
        if slot.material:
            clean_mat = _clean_name(slot.material.name)
            slot.material.name = clean_mat
            if clean_mat not in MANIFEST["materials"]:
                MANIFEST["materials"][clean_mat] = _extract_material_textures(slot.material)


def _join_and_export(objs, out_name: str, center_xy=True, ground_z=True, scale_factor=1.0, max_faces=35000):
    meshes = [o for o in objs if o and o.type == "MESH"]
    if not meshes:
        print("WARN: no meshes for", out_name)
        return

    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()

    obj = bpy.context.view_layer.objects.active
    obj.name = out_name

    # Apply transforms first
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    if abs(scale_factor - 1.0) > 1e-4:
        obj.scale = (scale_factor, scale_factor, scale_factor)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    # Compute world bounding box
    verts = [obj.matrix_world @ v.co for v in obj.data.vertices]
    xs = [v.x for v in verts]
    ys = [v.y for v in verts]
    zs = [v.z for v in verts]
    dx = -(min(xs) + max(xs)) * 0.5 if center_xy else 0.0
    dy = -(min(ys) + max(ys)) * 0.5 if center_xy else 0.0
    dz = -min(zs) if ground_z else 0.0
    if abs(dx) > 1e-5 or abs(dy) > 1e-5 or abs(dz) > 1e-5:
        obj.location = (dx, dy, dz)
        bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)

    # Decimate ultra-dense photogrammetry scans so GTX 1650 (4GB) holds 60+ FPS
    poly_count = len(obj.data.polygons)
    if poly_count > max_faces:
        ratio = max(0.08, float(max_faces) / float(poly_count))
        mod = obj.modifiers.new(name="OptimizeGTX1650", type="DECIMATE")
        mod.ratio = ratio
        bpy.ops.object.modifier_apply(modifier=mod.name)
        print(f"  Decimated {out_name}: {poly_count} -> {len(obj.data.polygons)} tris")

    # Remove all other objects before exporting selected
    for other in list(bpy.data.objects):
        if other != obj:
            bpy.data.objects.remove(other, do_unlink=True)

    _record_object_materials(obj)
    fbx_path = OUT_ROOT / f"{out_name}.fbx"
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    bpy.ops.export_scene.fbx(
        filepath=str(fbx_path),
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Y",
        axis_up="Z",
        mesh_smooth_type="FACE",
        add_leaf_bones=False,
        bake_anim=False,
        path_mode="AUTO",
    )

    verts2 = [v.co for v in obj.data.vertices]
    span = [
        round(max(v.x for v in verts2) - min(v.x for v in verts2), 2),
        round(max(v.y for v in verts2) - min(v.y for v in verts2), 2),
        round(max(v.z for v in verts2) - min(v.z for v in verts2), 2),
    ]
    MANIFEST["meshes"][out_name] = {
        "fbx": str(fbx_path),
        "span_m": span,
        "faces": len(obj.data.polygons),
        "materials": [s.material.name for s in obj.material_slots if s.material],
    }
    print(f"Exported {out_name}.fbx  span={span}m  faces={len(obj.data.polygons)}")


def _clone_piece(src_obj, loc_xyz, rot_z_deg=0.0):
    dup = src_obj.copy()
    dup.data = src_obj.data.copy()
    bpy.context.collection.objects.link(dup)
    # Normalize piece to its own local minX=0, centerY=0, minZ=0 before placing!
    verts = [dup.matrix_world @ v.co for v in dup.data.vertices]
    min_x = min(v.x for v in verts)
    mid_y = 0.5 * (min(v.y for v in verts) + max(v.y for v in verts))
    min_z = min(v.z for v in verts)
    shift = Matrix.Translation(Vector((-min_x, -mid_y, -min_z)))
    dup.data.transform(dup.matrix_world)
    dup.matrix_world = Matrix.Identity(4)
    dup.data.transform(shift)

    rot_m = Euler((0.0, 0.0, math.radians(rot_z_deg)), "XYZ").to_matrix().to_4x4()
    trans_m = Matrix.Translation(Vector(loc_xyz))
    dup.matrix_world = trans_m @ rot_m
    return dup


def build_pripyat_apartment_block():
    """Assemble a 5-story (15m tall, 18m x 9m) Pripyat Soviet panel/plaster apartment block with open broken windows."""
    _clear_scene()
    _load_gltf("modular_urban_apartments_facade")
    by_name = {o.name: o for o in bpy.data.objects if o.type == "MESH"}

    w_solid = by_name["wall_standard_standard_01"]
    w_win = by_name["wall_window_centered_double_01"]
    w_door = by_name["wall_door_centered_large_01"]
    win_frame = by_name["window_centered_double_01"]
    crown = by_name["crown_standard_standard_01"]

    built = []
    nx, ny, floors = 6, 3, 5  # 18m wide x 9m deep x 15m tall

    # Front (y=0, rot=0) & Back (y=9m, rot=180)
    for f in range(floors):
        z = f * 3.0
        for ix in range(nx):
            x = ix * 3.0
            # Front wall
            if f == 0 and ix in (1, 4):
                built.append(_clone_piece(w_door, (x, 0.0, z), 0.0))
            else:
                built.append(_clone_piece(w_win, (x, 0.0, z), 0.0))
                # Leave several 2nd & 3rd floor windows WIDE OPEN (broken out) for FPV drone fly-in!
                if not ((f == 1 and ix in (2, 3)) or (f == 2 and ix == 1)):
                    built.append(_clone_piece(win_frame, (x + 0.3, 0.0, z + 0.6), 0.0))
            # Back wall
            built.append(_clone_piece(w_win, (x + 3.0, ny * 3.0, z), 180.0))
            if (f + ix) % 3 != 0:
                built.append(_clone_piece(win_frame, (x + 2.7, ny * 3.0, z + 0.6), 180.0))

    # Left (x=0, rot=90) & Right (x=18m, rot=-90) end walls (characteristic Soviet blank concrete/plaster end walls + 1 window column)
    for f in range(floors):
        z = f * 3.0
        for iy in range(ny):
            y = iy * 3.0
            piece = w_win if iy == 1 else w_solid
            built.append(_clone_piece(piece, (0.0, y + 3.0, z), -90.0))
            built.append(_clone_piece(piece, (nx * 3.0, y, z), 90.0))

    # Roof cornice + concrete roof slab + 2nd-floor interior slab (so targets can stand inside broken windows!)
    for ix in range(nx):
        built.append(_clone_piece(crown, (ix * 3.0, 0.0, floors * 3.0), 0.0))
        built.append(_clone_piece(crown, (ix * 3.0 + 3.0, ny * 3.0, floors * 3.0), 180.0))

    for z_slab in (0.05, 3.0, 6.0, floors * 3.0):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(nx * 1.5, ny * 1.5, z_slab))
        slab = bpy.context.active_object
        slab.scale = (nx * 3.0 - 0.2, ny * 3.0 - 0.2, 0.18)
        if w_solid.data.materials:
            slab.data.materials.append(w_solid.data.materials[0])
        built.append(slab)

    _join_and_export(built, "Pripyat_Apartment_Block", max_faces=45000)


def build_pripyat_factory_hall():
    """Assemble a 2-story (9m tall, 18m x 15m) brick Jupiter-style industrial factory hall with open truck gate & open windows."""
    _clear_scene()
    _load_gltf("modular_factory_facade")
    by_name = {o.name: o for o in bpy.data.objects if o.type == "MESH"}

    w_solid = by_name["wall_standard_standard_01"]
    w_garage = by_name["wall_door_garage_centered_01"]  # 6.0m wide!
    d_garage = by_name["door_garage_centered_01"]
    w_win = by_name["wall_window_tall_large_01"]  # 3.0m wide open industrial window cutout!
    crown = by_name["crown_standard_standard_01"]

    built = []
    # 18m wide (X=0..18), 15m deep (Y=0..15), 9m tall (3 levels of 3m)
    # Front wall (y=0): two 6m truck gates (one WIDE OPEN for FPV fly-in, one with rusted shutter) + two 3m window bays
    built.append(_clone_piece(w_garage, (0.0, 0.0, 0.0), 0.0))  # Open 3.3x2.7m truck gate!
    built.append(_clone_piece(w_garage, (6.0, 0.0, 0.0), 0.0))
    built.append(_clone_piece(d_garage, (7.35, 0.0, 0.0), 0.0))  # Closed rusted steel garage door on 2nd bay
    built.append(_clone_piece(w_win, (12.0, 0.0, 0.0), 0.0))
    built.append(_clone_piece(w_win, (15.0, 0.0, 0.0), 0.0))

    for f in (1, 2):
        z = f * 3.0
        for ix in range(6):
            built.append(_clone_piece(w_win if f == 1 else w_solid, (ix * 3.0, 0.0, z), 0.0))

    # Back wall (y=15m)
    for f in range(3):
        z = f * 3.0
        for ix in range(6):
            built.append(_clone_piece(w_win if f == 1 else w_solid, (ix * 3.0 + 3.0, 15.0, z), 180.0))

    # Side walls (x=0 & x=18m, 15m deep = 5 bays) — leave middle ground bay on West wall open too!
    for f in range(3):
        z = f * 3.0
        for iy in range(5):
            y = iy * 3.0
            if not (f == 0 and iy == 2):
                built.append(_clone_piece(w_win if f == 1 else w_solid, (0.0, y + 3.0, z), -90.0))
            built.append(_clone_piece(w_win if f == 1 else w_solid, (18.0, y, z), 90.0))

    for ix in range(6):
        built.append(_clone_piece(crown, (ix * 3.0, 0.0, 9.0), 0.0))

    # Roof with a Chernobyl/Jupiter broken skylight opening (so drone can ALSO dive in from the roof!)
    for rx, rw in ((4.5, 9.0), (15.75, 4.5)):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(rx, 7.5, 9.0))
        rslab = bpy.context.active_object
        rslab.scale = (rw, 14.8, 0.22)
        if d_garage.data.materials:
            rslab.data.materials.append(d_garage.data.materials[0])
        built.append(rslab)

    _join_and_export(built, "Pripyat_Factory_Hall", max_faces=45000)


def export_single_scans():
    singles = [
        ("Barrel_01", "Rusted_Barrel", 1.0, None, 8000),
        ("concrete_road_barrier", "Concrete_Road_Barrier", 1.0, None, 10000),
        ("covered_car", "Covered_Car", 1.0, None, 18000),
        ("old_military_compressor", "Military_Compressor", 1.35, None, 18000),
        ("old_military_crate", "Military_Crate", 1.0, None, 10000),
        ("overhead_crane", "Overhead_Crane", 1.15, None, 20000),
        ("ocean_buoy", "Ocean_Buoy", 1.0, None, 10000),
        ("street_lamp_01", "Street_Lamp", 1.35, None, 10000),
        ("coast_rocks_01", "Coast_Rocks", 0.65, None, 22000),
        ("fir_sapling_medium", "RedForest_Pine", 2.8, None, 18000),
        ("dead_tree_trunk", "Dead_Tree_Trunk", 1.4, None, 12000),
    ]
    for aid, out_name, sc, filt, max_f in singles:
        if not (PH_ROOT / aid).exists():
            continue
        _clear_scene()
        _load_gltf(aid)
        objs = [o for o in bpy.data.objects if o.type == "MESH"]
        _join_and_export(objs, out_name, scale_factor=sc, max_faces=max_f)

    # Power pole preset_03 from modular_electricity_poles
    _clear_scene()
    _load_gltf("modular_electricity_poles")
    pole_objs = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("preset_03")]
    _join_and_export(pole_objs, "Power_Pole", scale_factor=1.25, max_faces=12000)

    # River Workboat / Barge from ship_pinnace (hull + deck + aft + interior, NO pirate sails/rigging!)
    _clear_scene()
    _load_gltf("ship_pinnace")
    boat_objs = [
        o for o in bpy.data.objects
        if o.type == "MESH" and not any(skip in o.name.lower() for skip in ("sail", "rigging"))
    ]
    _join_and_export(boat_objs, "River_Workboat", scale_factor=0.40, max_faces=22000)

    # Local Patrol Boat & Soldier human silhouette
    for glb_name, out_name, sc in [
        ("patrol_boat.glb", "Patrol_Boat", 1.35),
        ("soldier.glb", "Soldier_Target", 1.0),
    ]:
        p = LOCAL_MODELS / glb_name
        if p.exists():
            _clear_scene()
            bpy.ops.import_scene.gltf(filepath=str(p))
            objs = [o for o in bpy.data.objects if o.type == "MESH"]
            _join_and_export(objs, out_name, scale_factor=sc, max_faces=12000)


if __name__ == "__main__":
    build_pripyat_apartment_block()
    build_pripyat_factory_hall()
    export_single_scans()
    manifest_path = OUT_ROOT / "export_manifest.json"
    manifest_path.write_text(json.dumps(MANIFEST, indent=2), encoding="utf-8")
    print("=== WROTE MANIFEST:", manifest_path, "MESHES:", len(MANIFEST["meshes"]), "MATS:", len(MANIFEST["materials"]))
