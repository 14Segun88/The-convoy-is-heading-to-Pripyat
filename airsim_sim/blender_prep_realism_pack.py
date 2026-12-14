# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 processor for the Photorealism Upgrade Pack:
- Unpacks & cleans 5 real camera photogrammetry scans (Factory Leipzig, Abandoned Building,
  Soviet ZIL-157 KUNG, BRDM-2 Armor, IZH-2715 Van), automatically trimming loose ground skirts!
- Builds an inward-facing equirectangular HDRI_Sky_Dome.fbx for real overcast cloud sky!
"""

import json
import math
import bpy
import bmesh
from pathlib import Path

SRC_DIR = Path(r"D:\AirSim_UE4\Assets\RealismPack")
OUT_DIR = Path(r"D:\AirSim_UE4\Assets\UE4_RealismPack")
TEX_DIR = OUT_DIR / "textures"
OUT_DIR.mkdir(parents=True, exist_ok=True)
TEX_DIR.mkdir(parents=True, exist_ok=True)

MANIFEST = {"meshes": {}, "materials": {}}


def _clean(s: str) -> str:
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Mat"


def _save_img(img, prefix: str) -> str | None:
    if img is None:
        return None
    if img.packed_file is not None:
        raw = bytes(img.packed_file.data)
        ext = ".jpg" if raw[:3] == b"\xff\xd8\xff" else ".png"
        dst = TEX_DIR / f"{prefix}_{_clean(img.name)}{ext}"
        if not dst.exists():
            if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n":
                dst.write_bytes(raw)
            else:
                img.filepath_raw = str(dst)
                img.file_format = "PNG"
                img.save()
        return str(dst)
    p = Path(bpy.path.abspath(img.filepath_raw or img.filepath))
    if p.exists() and p.is_file():
        dst = TEX_DIR / f"{prefix}_{p.name}"
        if not dst.exists():
            dst.write_bytes(p.read_bytes())
        return str(dst)
    return None


def _extract_mat(mat, prefix: str) -> dict:
    info = {"diff": None, "nor_gl": None, "arm": None, "unlit_scan": True}
    if not mat or not mat.node_tree:
        return info
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    img_nodes = [n for n in nodes if n.type == "TEX_IMAGE" and n.image is not None]
    for n in img_nodes:
        saved = _save_img(n.image, prefix)
        if not saved:
            continue
        targets = [(lk.to_node.type, lk.to_socket.name.lower()) for lk in links if lk.from_node == n]
        if any(t[0] == "NORMAL_MAP" or "normal" in t[1] for t in targets):
            info["nor_gl"] = saved
        elif any("rough" in t[1] or "metal" in t[1] for t in targets):
            info["arm"] = saved
        elif info["diff"] is None:
            info["diff"] = saved
    if info["diff"] is None and img_nodes:
        info["diff"] = _save_img(img_nodes[0].image, prefix)
    return info


def _trim_photogrammetry_skirt(obj, is_vehicle: bool):
    """Trim wide flat ground-skirt dirt rings around scanned vehicles/buildings."""
    verts = obj.data.vertices
    if len(verts) < 500:
        return
    zs = sorted(v.co.z for v in verts)
    z_min, z_max = zs[int(0.01 * len(zs))], zs[int(0.99 * len(zs))]
    dz = z_max - z_min
    if dz < 0.1:
        return

    # Measure core body XY bounds between 22% and 85% of height
    core_vs = [v.co for v in verts if (z_min + 0.22 * dz) <= v.co.z <= (z_min + 0.85 * dz)]
    if len(core_vs) < 100:
        return
    cxs = sorted(v.x for v in core_vs)
    cys = sorted(v.y for v in core_vs)
    cx0, cx1 = cxs[int(0.02 * len(cxs))], cxs[int(0.98 * len(cxs))]
    cy0, cy1 = cys[int(0.02 * len(cys))], cys[int(0.98 * len(cys))]
    margin = 0.08 if is_vehicle else 0.15
    pad_x = (cx1 - cx0) * margin
    pad_y = (cy1 - cy0) * margin

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    to_del = []
    skirt_z = z_min + (0.14 if is_vehicle else 0.08) * dz
    for v in bm.verts:
        out_xy = (v.co.x < cx0 - pad_x) or (v.co.x > cx1 + pad_x) or (v.co.y < cy0 - pad_y) or (v.co.y > cy1 + pad_y)
        # Delete outer ground skirt or extreme floor disk below tire bottoms
        if out_xy or (is_vehicle and v.co.z < z_min + 0.035 * dz and out_xy):
            to_del.append(v)
        elif is_vehicle and v.co.z < skirt_z and (
            v.co.x < cx0 - pad_x * 0.25 or v.co.x > cx1 + pad_x * 0.25 or v.co.y < cy0 - pad_y * 0.25 or v.co.y > cy1 + pad_y * 0.25
        ):
            to_del.append(v)

    if to_del and len(to_del) < len(bm.verts) * 0.75:
        bmesh.ops.delete(bm, geom=to_del, context="VERTS")
        bm.to_mesh(obj.data)
        obj.data.update()
        print(f"  Trimmed {len(to_del)} ground-skirt vertices on {obj.name}")
    bm.free()


SCANS = [
    # (stem, target_max_xy_m, is_vehicle, max_faces)
    ("Scan_Factory_Leipzig", 38.0, False, 65000),
    ("Scan_Abandoned_Building", 26.0, False, 55000),
    ("Scan_ZIL157_KUNG", 6.85, True, 38000),
    ("Scan_BRDM2_Armor", 5.85, True, 38000),
    ("Scan_IZH2715_SovietVan", 4.25, True, 32000),
]

for stem, target_xy, is_veh, max_faces in SCANS:
    glb = SRC_DIR / f"{stem}.glb"
    if not glb.exists():
        continue
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))

    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 0]
    for o in meshes:
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
    for o in list(bpy.data.objects):
        if o not in meshes:
            bpy.data.objects.remove(o, do_unlink=True)

    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    obj.name = stem
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    _trim_photogrammetry_skirt(obj, is_vehicle=is_veh)

    verts = [v.co for v in obj.data.vertices]
    sx = max(v.x for v in verts) - min(v.x for v in verts)
    sy = max(v.y for v in verts) - min(v.y for v in verts)
    sf = target_xy / max(0.01, max(sx, sy))
    obj.scale = (sf, sf, sf)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    verts = [v.co for v in obj.data.vertices]
    zs_sorted = sorted(v.z for v in verts)
    z_ground = zs_sorted[int(0.015 * len(zs_sorted))]
    obj.location = (-(min(v.x for v in verts) + max(v.x for v in verts)) * 0.5, -(min(v.y for v in verts) + max(v.y for v in verts)) * 0.5, -z_ground)
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)

    if len(obj.data.polygons) > max_faces:
        mod = obj.modifiers.new(name="Dec", type="DECIMATE")
        mod.ratio = float(max_faces) / float(len(obj.data.polygons))
        bpy.ops.object.modifier_apply(modifier=mod.name)

    mat_names = []
    for slot in obj.material_slots:
        if slot.material:
            mc = _clean(f"{stem}_{slot.material.name}")[:48]
            slot.material.name = mc
            if mc not in MANIFEST["materials"]:
                MANIFEST["materials"][mc] = _extract_mat(slot.material, stem)
            mat_names.append(mc)

    fbx_out = OUT_DIR / f"{stem}.fbx"
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.fbx(filepath=str(fbx_out), use_selection=True, apply_scale_options="FBX_SCALE_ALL", axis_forward="-Y", axis_up="Z", mesh_smooth_type="FACE")

    verts2 = [v.co for v in obj.data.vertices]
    span = [round(max(v.x for v in verts2)-min(v.x for v in verts2), 2), round(max(v.y for v in verts2)-min(v.y for v in verts2), 2), round(max(v.z for v in verts2)-min(v.z for v in verts2), 2)]
    MANIFEST["meshes"][stem] = {"fbx": str(fbx_out), "span_m": span, "faces": len(obj.data.polygons), "materials": mat_names}
    print(f"SCAN READY: {stem:26s} span={span} faces={len(obj.data.polygons)}")

# Build inward-facing HDRI_Sky_Dome.fbx (radius = 450m) with equirectangular UVs!
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=450.0, calc_uvs=True, location=(0, 0, 0))
dome = bpy.context.active_object
dome.name = "HDRI_Sky_Dome"
# Flip polygon normals inward so camera inside sees the sky dome!
bm = bmesh.new()
bm.from_mesh(dome.data)
bmesh.ops.reverse_faces(bm, faces=bm.faces)
bm.to_mesh(dome.data)
dome.data.update()
bm.free()
bpy.ops.object.shade_smooth()
mat = bpy.data.materials.new(name="M_OvercastSkyDome")
dome.data.materials.append(mat)
sky_jpg_src = SRC_DIR / "overcast_sky_tonemapped.jpg"
sky_jpg_dst = TEX_DIR / "overcast_sky_tonemapped.jpg"
sky_jpg_dst.write_bytes(sky_jpg_src.read_bytes())
MANIFEST["materials"]["M_OvercastSkyDome"] = {"diff": str(sky_jpg_dst), "nor_gl": None, "arm": None, "is_sky_unlit": True}
dome_fbx = OUT_DIR / "HDRI_Sky_Dome.fbx"
bpy.ops.export_scene.fbx(filepath=str(dome_fbx), use_selection=True, apply_scale_options="FBX_SCALE_ALL", axis_forward="-Y", axis_up="Z")
MANIFEST["meshes"]["HDRI_Sky_Dome"] = {"fbx": str(dome_fbx), "span_m": [900.0, 900.0, 900.0], "faces": len(dome.data.polygons), "materials": ["M_OvercastSkyDome"]}
print("SKY DOME READY")

(OUT_DIR / "realism_manifest.json").write_text(json.dumps(MANIFEST, indent=2), encoding="utf-8")
