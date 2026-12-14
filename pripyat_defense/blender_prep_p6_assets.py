# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 asset assembly & PBR texture exporter for District P6 (`D6_south_market`).

Builds 5 UE4-ready StaticMeshes + unpacked PBR textures + `p6_sandbox_manifest.json`
in D:\\AirSim_UE4\\Assets\\UE4_P6Sandbox\\:
  1. SM_P6_Soldier_Samurai  - Soldier_Tactical (green camo + military helmet, relaxed stance)
                              fitted with Japanese Samurai armor plates (Do chest/back cuirass,
                              Sode layered shoulder plates, Kusazuri thigh tassets).
  2. SM_P6_Toyota_AA        - Non-CIS Toyota Pickup truck with rear-bed Twin AA mount.
  3. SM_P6_Building_AA      - Compact roof/terrace/bay AA emplacement (Twin AA + Grom MANPADS pod).
  4. SM_P6_StugnaP          - Stugna-P ATGM launcher (tripod + ТПК launch tube + ПН-І sight
                              + ПДУ-215 remote control suitcase & field cable).
  5. SM_P6_Minigun_Vulcan   - 6-barrel M134 Minigun / M61 Vulcan rotary cannon on tactical tripod.

Also renders a multi-angle close-up verification sheet (`p6_blender_preview.png`) in scratch/.
"""

import json
import math
from pathlib import Path
import sys
import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

RAW_P6_DIR = Path(r"D:\AirSim_UE4\Assets\Objaverse\p6_sandbox")
OBJA_DIR = Path(r"D:\AirSim_UE4\Assets\Objaverse")
OUT_DIR = Path(r"D:\AirSim_UE4\Assets\UE4_P6Sandbox")
TEX_DIR = OUT_DIR / "textures"
PREVIEW_IMG = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch\p6_blender_preview.png"
)

OUT_DIR.mkdir(parents=True, exist_ok=True)
TEX_DIR.mkdir(parents=True, exist_ok=True)
PREVIEW_IMG.parent.mkdir(parents=True, exist_ok=True)


def _clean(s: str) -> str:
    out = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Mat"


def _save_blender_image(img, prefix: str):
    if img is None:
        return None
    if img.packed_file is not None:
        raw = bytes(img.packed_file.data)
        if raw[:3] == b"\xff\xd8\xff":
            ext = ".jpg"
        elif raw[:8] == b"\x89PNG\r\n\x1a\n":
            ext = ".png"
        else:
            ext = ".png"
        dst = TEX_DIR / f"{prefix}_{_clean(img.name)}{ext}"
        if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n":
            dst.write_bytes(raw)
        else:
            img.filepath_raw = str(dst)
            img.file_format = "PNG"
            img.save()
        return str(dst)
    raw_p = Path(bpy.path.abspath(img.filepath_raw or img.filepath))
    if raw_p.exists() and raw_p.is_file():
        dst = TEX_DIR / f"{prefix}_{_clean(raw_p.stem)}{raw_p.suffix}"
        dst.write_bytes(raw_p.read_bytes())
        return str(dst)
    return None


def _extract_mat(mat, asset_prefix: str) -> dict:
    info = {
        "diff": None,
        "nor_gl": None,
        "arm": None,
        "base_rgba": [0.48, 0.50, 0.46, 1.0],
        "metallic": 0.05,
        "roughness": 0.68,
        "unlit_scan": False,
    }
    if not mat:
        return info
    if not mat.use_nodes or not mat.node_tree:
        c = list(mat.diffuse_color)
        info["base_rgba"] = [float(x) for x in c]
        return info

    nodes = mat.node_tree.nodes
    links = mat.node_tree.links

    for n in nodes:
        if n.type == "BSDF_PRINCIPLED":
            bc = n.inputs.get("Base Color")
            if bc and not bc.is_linked:
                info["base_rgba"] = [float(x) for x in bc.default_value]
            mt = n.inputs.get("Metallic")
            if mt and not mt.is_linked:
                info["metallic"] = float(mt.default_value)
            rg = n.inputs.get("Roughness")
            if rg and not rg.is_linked:
                info["roughness"] = float(rg.default_value)
        elif n.type in ("BACKGROUND", "EMISSION"):
            info["unlit_scan"] = True

    img_nodes = [n for n in nodes if n.type == "TEX_IMAGE" and n.image is not None]
    for n in img_nodes:
        saved = _save_blender_image(n.image, asset_prefix)
        if not saved:
            continue
        targets = []
        for lk in links:
            if lk.from_node == n:
                targets.append((lk.to_node.type, lk.to_socket.name.lower()))
        iname = n.image.name.lower()
        is_norm = any(t[0] == "NORMAL_MAP" or "normal" in t[1] for t in targets) or ("normal" in iname)
        is_orm = any(
            "rough" in t[1] or "metal" in t[1] or t[0] in ("SEPARATE_COLOR", "SEPRGB") for t in targets
        ) or ("rough" in iname or "metal" in iname)
        is_color = any(
            t[1] in ("base color", "color", "surface") or t[0] in ("BACKGROUND", "EMISSION", "MIX", "MIX_RGB")
            for t in targets
        )
        if is_norm and info["nor_gl"] is None:
            info["nor_gl"] = saved
        elif is_orm and not is_color and info["arm"] is None:
            info["arm"] = saved
        elif info["diff"] is None:
            info["diff"] = saved

    if info["diff"] is None and img_nodes:
        # Don't accidentally assign a normal map as diffuse if a second image wasn't found
        first_nm = img_nodes[0].image.name.lower()
        if "normal" not in first_nm:
            info["diff"] = _save_blender_image(img_nodes[0].image, asset_prefix)
    return info


def _import_glb_baked_meshes(glb_path: Path, exclude_substrings=()):
    """Imports a GLB cleanly into the current scene and returns baked standalone mesh objects."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(glb_path))
    new_objs = [o for o in bpy.data.objects if o not in before]
    depsgraph = bpy.context.evaluated_depsgraph_get()
    baked = []
    for o in new_objs:
        if o.type != "MESH" or len(o.data.polygons) < 4:
            continue
        nl = o.name.lower()
        if "icosphere" in nl or "outline" in nl:
            continue
        if any(bad in nl for bad in exclude_substrings):
            continue
        o.hide_set(False)
        o.hide_viewport = False
        eval_obj = o.evaluated_get(depsgraph)
        me = bpy.data.meshes.new_from_object(eval_obj, preserve_all_data_layers=True, depsgraph=depsgraph)
        bo = bpy.data.objects.new(o.name + "_bk", me)
        bo.matrix_world = o.matrix_world.copy()
        bpy.context.collection.objects.link(bo)
        baked.append(bo)
    for o in new_objs:
        try:
            bpy.data.objects.remove(o, do_unlink=True)
        except Exception:
            pass
    return baked


def _join_objects(objs, name: str):
    if not objs:
        raise RuntimeError(f"No objects to join for {name}")
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = name
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return ob


def _world_verts(ob):
    return [v.co for v in ob.data.vertices]


def _normalize_ob(ob, mode: str, target_m: float, ground_z0: bool = True, center_xy: bool = True):
    verts = _world_verts(ob)
    xs = [v.x for v in verts]
    ys = [v.y for v in verts]
    zs = [v.z for v in verts]
    dx = max(1e-4, max(xs) - min(xs))
    dy = max(1e-4, max(ys) - min(ys))
    dz = max(1e-4, max(zs) - min(zs))
    if mode == "height":
        sf = target_m / dz
    elif mode == "length_y":
        sf = target_m / dy
    elif mode == "length_x":
        sf = target_m / dx
    else:
        sf = target_m / max(dx, dy)
    for v in ob.data.vertices:
        v.co *= sf
    ob.data.update()
    verts = _world_verts(ob)
    xs = [v.x for v in verts]
    ys = [v.y for v in verts]
    zs = [v.z for v in verts]
    ox = -0.5 * (min(xs) + max(xs)) if center_xy else 0.0
    oy = -0.5 * (min(ys) + max(ys)) if center_xy else 0.0
    oz = -min(zs) if ground_z0 else 0.0
    for v in ob.data.vertices:
        v.co += Vector((ox, oy, oz))
    ob.data.update()
    return ob


def _delete_verts_pred(ob, pred):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    to_del = [v for v in bm.verts if pred(v.co)]
    if to_del:
        bmesh.ops.delete(bm, geom=to_del, context="VERTS")
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def _make_simple_mat(name: str, rgba, metallic: float = 0.2, roughness: float = 0.55):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = tuple(rgba)
        bsdf.inputs["Metallic"].default_value = float(metallic)
        bsdf.inputs["Roughness"].default_value = float(roughness)
    return mat


def _finalize_and_export(ob, mesh_name: str, max_faces: int, yaw_rot_deg: float, manifest: dict, record_pivots: dict = None, center_xy: bool = True, snap_min_z: bool = True):
    if abs(yaw_rot_deg) > 1e-4:
        rm = Matrix.Rotation(math.radians(yaw_rot_deg), 4, "Z")
        for v in ob.data.vertices:
            v.co = rm @ v.co
        ob.data.update()

    # Re-snap min_z=0 and center XY after all edits (unless pivot-preserved turret head)
    verts = _world_verts(ob)
    xs = [v.x for v in verts]
    ys = [v.y for v in verts]
    zs = [v.z for v in verts]
    ox = (-0.5 * (min(xs) + max(xs))) if center_xy else 0.0
    oy = (-0.5 * (min(ys) + max(ys))) if center_xy else 0.0
    oz = (-min(zs)) if snap_min_z else 0.0
    if abs(ox) > 1e-6 or abs(oy) > 1e-6 or abs(oz) > 1e-6:
        for v in ob.data.vertices:
            v.co += Vector((ox, oy, oz))
        ob.data.update()

    if len(ob.data.polygons) > max_faces:
        bpy.context.view_layer.objects.active = ob
        mod = ob.modifiers.new(name="Dec", type="DECIMATE")
        mod.ratio = float(max_faces) / float(len(ob.data.polygons))
        bpy.ops.object.modifier_apply(modifier=mod.name)

    # Deduplicate/clean material names and collect material manifest
    mat_list = []
    for slot in ob.material_slots:
        mat = slot.material
        if not mat:
            continue
        cm = _clean(f"{mesh_name}_{mat.name}")[:48]
        mat.name = cm
        mat_list.append(cm)
        if cm not in manifest["materials"]:
            manifest["materials"][cm] = _extract_mat(mat, mesh_name)

    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    fbx_path = OUT_DIR / f"{mesh_name}.fbx"
    bpy.ops.export_scene.fbx(
        filepath=str(fbx_path),
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Y",
        axis_up="Z",
        use_mesh_modifiers=False,
        path_mode="STRIP",
    )

    verts = _world_verts(ob)
    xs = [v.x for v in verts]
    ys = [v.y for v in verts]
    zs = [v.z for v in verts]
    info = {
        "fbx": str(fbx_path),
        "faces": len(ob.data.polygons),
        "dims_m": [
            round(max(xs) - min(xs), 3),
            round(max(ys) - min(ys), 3),
            round(max(zs) - min(zs), 3),
        ],
        "materials": mat_list,
    }
    if record_pivots:
        if "turret_pivot_m" in record_pivots:
            px, py, pz = record_pivots["turret_pivot_m"]
            info["turret_pivot_cm"] = [
                round((px + ox) * 100.0, 2),
                round((py + oy) * 100.0, 2),
                round((pz + oz) * 100.0, 2),
            ]
        if "gunner_floor_z_m" in record_pivots:
            info["gunner_floor_z_cm"] = round((float(record_pivots["gunner_floor_z_m"]) + oz) * 100.0, 2)
        if "bed_x_range_m" in record_pivots:
            bx0, bx1 = record_pivots["bed_x_range_m"]
            info["bed_x_range_cm"] = [round((bx0 + ox) * 100.0, 2), round((bx1 + ox) * 100.0, 2)]
        if "bed_y_range_m" in record_pivots:
            by0, by1 = record_pivots["bed_y_range_m"]
            info["bed_y_range_cm"] = [round((by0 + oy) * 100.0, 2), round((by1 + oy) * 100.0, 2)]
    manifest["meshes"][mesh_name] = info
    print(
        f"EXPORTED {mesh_name}: faces={len(ob.data.polygons)} "
        f"dims={info['dims_m']} mats={len(mat_list)}",
        flush=True,
    )
    return ob


def _export_pivot_preserved(ob, mesh_name: str, max_faces: int, manifest: dict):
    """Exports a rotating turret head while keeping local (0,0,0) locked at the trunnion/pintle pivot."""
    return _finalize_and_export(ob, mesh_name, max_faces, 0.0, manifest, center_xy=False, snap_min_z=False)


def _make_tex_mat(name: str, diff_path: Path, norm_path: Path = None, metallic: float = 0.0, roughness: float = 0.80):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Metallic"].default_value = float(metallic)
        bsdf.inputs["Roughness"].default_value = float(roughness)
        if diff_path and Path(diff_path).exists():
            tn = nt.nodes.new("ShaderNodeTexImage")
            tn.image = bpy.data.images.load(str(diff_path), check_existing=True)
            nt.links.new(tn.outputs["Color"], bsdf.inputs["Base Color"])
        if norm_path and Path(norm_path).exists():
            nn = nt.nodes.new("ShaderNodeTexImage")
            nn.image = bpy.data.images.load(str(norm_path), check_existing=True)
            nn.image.colorspace_settings.name = "Non-Color"
            nm = nt.nodes.new("ShaderNodeNormalMap")
            nm.inputs["Strength"].default_value = 0.65
            nt.links.new(nn.outputs["Color"], nm.inputs["Color"])
            nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _make_trapezoid_flap_bmesh(top_w, bot_w, height, thick, mat_idx_main=0):
    """Creates a clean UV-mapped trapezoidal ballistic flap centered at origin facing +X outside."""
    bm = bmesh.new()
    ht, hb, hz, tx = top_w * 0.5, bot_w * 0.5, height * 0.5, thick * 0.5
    # 4 front (+tx), 4 back (-tx)
    v_f = [
        bm.verts.new((+tx, -ht, +hz)),
        bm.verts.new((+tx, +ht, +hz)),
        bm.verts.new((+tx, +hb, -hz)),
        bm.verts.new((+tx, -hb, -hz)),
    ]
    v_b = [
        bm.verts.new((-tx, -ht, +hz)),
        bm.verts.new((-tx, +ht, +hz)),
        bm.verts.new((-tx, +hb, -hz)),
        bm.verts.new((-tx, -hb, -hz)),
    ]
    faces = [
        bm.faces.new([v_f[0], v_f[3], v_f[2], v_f[1]]),
        bm.faces.new([v_b[0], v_b[1], v_b[2], v_b[3]]),
        bm.faces.new([v_f[0], v_f[1], v_b[1], v_b[0]]),
        bm.faces.new([v_f[2], v_f[3], v_b[3], v_b[2]]),
        bm.faces.new([v_f[0], v_b[0], v_b[3], v_f[3]]),
        bm.faces.new([v_f[1], v_f[2], v_b[2], v_b[1]]),
    ]
    uv_lay = bm.loops.layers.uv.new("UVMap")
    uv_quad = [(0.0, 1.0), (0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]
    for f in faces:
        f.material_index = mat_idx_main
        for lp, uv in zip(f.loops, uv_quad[: len(f.loops)]):
            lp[uv_lay].uv = uv
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def _make_curved_arc_plate_bmesh(r_in: float, r_out: float, z_bot: float, z_top: float, ang_start: float, ang_end: float, n_seg: int = 5):
    """Creates a UV-mapped curved ballistic shell spanning [ang_start, ang_end] around local Z."""
    bm = bmesh.new()
    rings = []
    for i in range(n_seg + 1):
        u = i / float(n_seg)
        a = ang_start + u * (ang_end - ang_start)
        ca, sa = math.cos(a), math.sin(a)
        rings.append((
            bm.verts.new((r_out * ca, r_out * sa, z_top)),
            bm.verts.new((r_out * ca, r_out * sa, z_bot)),
            bm.verts.new((r_in * ca, r_in * sa, z_top)),
            bm.verts.new((r_in * ca, r_in * sa, z_bot)),
        ))
    uv_lay = bm.loops.layers.uv.new("UVMap")
    for i in range(n_seg):
        u0, u1 = i / float(n_seg), (i + 1) / float(n_seg)
        ot0, ob0, it0, ib0 = rings[i]
        ot1, ob1, it1, ib1 = rings[i + 1]
        for vs, uvs in [
            ([ot0, ob0, ob1, ot1], [(u0, 1.0), (u0, 0.0), (u1, 0.0), (u1, 1.0)]),
            ([it1, ib1, ib0, it0], [(u1, 1.0), (u1, 0.0), (u0, 0.0), (u0, 1.0)]),
            ([ot0, ot1, it1, it0], [(u0, 1.0), (u1, 1.0), (u1, 0.8), (u0, 0.8)]),
            ([ib0, ib1, ob1, ob0], [(u0, 0.0), (u1, 0.0), (u1, 0.2), (u0, 0.2)]),
        ]:
            f = bm.faces.new(vs)
            for lp, uv in zip(f.loops, uvs):
                lp[uv_lay].uv = uv
    f_l = bm.faces.new([rings[0][2], rings[0][3], rings[0][1], rings[0][0]])
    f_r = bm.faces.new([rings[-1][0], rings[-1][1], rings[-1][3], rings[-1][2]])
    for f in (f_l, f_r):
        for lp in f.loops:
            lp[uv_lay].uv = (0.5, 0.5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def _build_ballistic_kilt_and_armor(sol, r_grid):
    """
    Builds modern Tactical Ballistic Kilt + Plate Carrier + Modular Deltoid Pads matching YouTube `3TEeBDJufeY`:
      - Coyote/olive battle belt + front Cobra quick-release buckle (`z = 0.95..1.02 m`)
      - 8 overlapping pleated trapezoidal camo soft-armor panels (`z = 0.61..0.985 m`) with 3D MOLLE straps
      - Front/back camo SAPI plate carrier (`z = 1.015..1.405 m`) + side cummerbunds + shoulder straps
      - Curved 2-tier overlapping camo deltoid/shoulder shrapnel pads hugging the upper sleeves
    """
    camo_diff = TEX_DIR / "T_P6_TacCamo_Kilt_Diff.png"
    camo_norm = TEX_DIR / "T_P6_TacCamo_Kilt_Norm.png"
    mat_camo = _make_tex_mat("Kilt_Cordura_Camo", camo_diff, camo_norm, metallic=0.0, roughness=0.84)
    mat_molle = _make_simple_mat("Kilt_MOLLE_Webbing", (0.21, 0.25, 0.16, 1.0), metallic=0.0, roughness=0.86)
    mat_belt = _make_simple_mat("Tactical_BattleBelt", (0.29, 0.26, 0.18, 1.0), metallic=0.05, roughness=0.78)
    mat_buckle = _make_simple_mat("Cobra_Buckle_Tan", (0.42, 0.36, 0.22, 1.0), metallic=0.65, roughness=0.38)

    n_zb, n_ab = len(r_grid), len(r_grid[0])

    def _r_sol(z_val, ang_rad):
        zb = min(n_zb - 1, max(0, int(((z_val - 0.60) / 0.90) * n_zb)))
        a_m = math.atan2(math.sin(ang_rad), math.cos(ang_rad)) + math.pi
        ab = min(n_ab - 1, max(0, int((a_m / (2.0 * math.pi)) * n_ab)))
        return r_grid[zb][ab]

    objs = []

    # 1) Snug Tactical War Belt (`z = 0.95..1.02 m`) + Front Cobra Buckle
    bm_b = bmesh.new()
    segs = 36
    ring_bot, ring_top, ring_ib, ring_it = [], [], [], []
    for k in range(segs):
        ang = (2.0 * math.pi * k) / segs
        r_raw = _r_sol(0.985, ang)
        r_out = max(0.115, min(0.195, r_raw)) + 0.010
        r_in = max(0.08, r_out - 0.018)
        ca, sa = math.cos(ang), math.sin(ang)
        ring_bot.append(bm_b.verts.new((r_out * ca, r_out * sa, 0.948)))
        ring_top.append(bm_b.verts.new((r_out * ca, r_out * sa, 1.020)))
        ring_ib.append(bm_b.verts.new((r_in * ca, r_in * sa, 0.948)))
        ring_it.append(bm_b.verts.new((r_in * ca, r_in * sa, 1.020)))
    for k in range(segs):
        kn = (k + 1) % segs
        bm_b.faces.new([ring_bot[k], ring_bot[kn], ring_top[kn], ring_top[k]])
        bm_b.faces.new([ring_top[k], ring_top[kn], ring_it[kn], ring_it[k]])
        bm_b.faces.new([ring_ib[k], ring_ib[kn], ring_bot[kn], ring_bot[k]])
    bmesh.ops.recalc_face_normals(bm_b, faces=bm_b.faces)
    me_b = bpy.data.meshes.new("WarBelt")
    bm_b.to_mesh(me_b)
    bm_b.free()
    belt = bpy.data.objects.new("WarBelt", me_b)
    bpy.context.collection.objects.link(belt)
    belt.data.materials.append(mat_belt)
    objs.append(belt)

    r_front_belt = max(0.115, min(0.195, _r_sol(0.985, 0.0))) + 0.016
    bm_c = bmesh.new()
    bmesh.ops.create_cube(bm_c, size=1.0)
    me_c = bpy.data.meshes.new("CobraBuckle")
    bm_c.to_mesh(me_c)
    bm_c.free()
    bck = bpy.data.objects.new("CobraBuckle", me_c)
    bpy.context.collection.objects.link(bck)
    bck.scale = (0.016, 0.075, 0.064)
    bck.location = (r_front_belt, 0.0, 0.984)
    bck.data.materials.append(mat_buckle)
    objs.append(bck)

    # 2) 8 Overlapping Pleated Camo Ballistic Kilt Panels (`z = 0.61..0.98 m`) + 3 horizontal MOLLE straps each!
    flap_specs = [
        (24.0,  0.145, 0.190, 0.37, 13.0, 0.016),
        (-24.0, 0.145, 0.190, 0.37, 13.0, 0.016),
        (68.0,  0.155, 0.215, 0.36, 15.0, 0.020),
        (-68.0, 0.155, 0.215, 0.36, 15.0, 0.020),
        (114.0, 0.155, 0.210, 0.36, 14.0, 0.018),
        (-114.0,0.155, 0.210, 0.36, 14.0, 0.018),
        (158.0, 0.150, 0.198, 0.37, 12.0, 0.016),
        (-158.0,0.150, 0.198, 0.37, 12.0, 0.016),
    ]
    for idx_f, (deg, tw, bw, fh, tilt_deg, rad_off) in enumerate(flap_specs):
        ang = math.radians(deg)
        r_mid = max(_r_sol(0.95, ang), _r_sol(0.76, ang)) + rad_off + 0.018
        bm_f = _make_trapezoid_flap_bmesh(tw, bw, fh, 0.020)
        me_f = bpy.data.meshes.new(f"KiltFlap_{idx_f}")
        bm_f.to_mesh(me_f)
        bm_f.free()
        fl = bpy.data.objects.new(me_f.name, me_f)
        bpy.context.collection.objects.link(fl)
        fl.data.materials.append(mat_camo)

        rot_fl = Euler((0.0, math.radians(-tilt_deg), ang + math.radians(3.5 if deg >= 0 else -3.5)), "XYZ")
        fl.rotation_euler = rot_fl
        fl.location = (r_mid * math.cos(ang), r_mid * math.sin(ang), 0.79)
        objs.append(fl)

        rmat = rot_fl.to_matrix().to_4x4()
        loc_base = Vector((r_mid * math.cos(ang), r_mid * math.sin(ang), 0.79))
        for rz_loc in (0.105, 0.0, -0.105):
            w_row = tw + (bw - tw) * (0.5 - rz_loc / fh)
            bm_m = bmesh.new()
            bmesh.ops.create_cube(bm_m, size=1.0)
            me_m = bpy.data.meshes.new(f"KiltMolle_{idx_f}_{rz_loc:.2f}")
            bm_m.to_mesh(me_m)
            bm_m.free()
            mo = bpy.data.objects.new(me_m.name, me_m)
            bpy.context.collection.objects.link(mo)
            mo.scale = (0.008, w_row * 0.88, 0.026)
            mo.rotation_euler = rot_fl
            mo.location = loc_base + (rmat @ Vector((0.012, 0.0, rz_loc)))
            mo.data.materials.append(mat_molle)
            objs.append(mo)

    # 3) Camo Tactical Plate Carrier (`z = 1.015..1.405 m`) + Side Cummerbunds + Shoulder Straps
    r_front_pc = max(_r_sol(1.26, 0.0), _r_sol(1.10, 0.0)) + 0.016
    r_back_pc = max(_r_sol(1.26, math.pi), _r_sol(1.10, math.pi)) + 0.016
    for pc_sgn, pc_nm, r_pc in ((1.0, "Front", r_front_pc), (-1.0, "Back", r_back_pc)):
        ang_pc = 0.0 if pc_sgn > 0 else math.pi
        bm_p = _make_trapezoid_flap_bmesh(0.24, 0.28, 0.39, 0.026)
        me_p = bpy.data.meshes.new(f"PlateCarrier_{pc_nm}")
        bm_p.to_mesh(me_p)
        bm_p.free()
        pc = bpy.data.objects.new(me_p.name, me_p)
        bpy.context.collection.objects.link(pc)
        pc.rotation_euler = (0.0, 0.0, ang_pc)
        pc.location = (r_pc * math.cos(ang_pc), r_pc * math.sin(ang_pc), 1.21)
        pc.data.materials.append(mat_camo)
        objs.append(pc)
        for rz_p in (0.095, 0.0, -0.095):
            bm_pm = bmesh.new()
            bmesh.ops.create_cube(bm_pm, size=1.0)
            me_pm = bpy.data.meshes.new(f"PCMolle_{pc_nm}_{rz_p:.2f}")
            bm_pm.to_mesh(me_pm)
            bm_pm.free()
            pmo = bpy.data.objects.new(me_pm.name, me_pm)
            bpy.context.collection.objects.link(pmo)
            pmo.scale = (0.009, 0.22, 0.024)
            pmo.location = ((r_pc + 0.015) * pc_sgn, 0.0, 1.21 + rz_p)
            pmo.data.materials.append(mat_molle)
            objs.append(pmo)

    # Side cummerbund panels + shoulder carrier straps linking Front & Back PC cleanly
    for side in (-1.0, 1.0):
        ang_side = side * math.pi * 0.5
        r_side = max(_r_sol(1.10, ang_side), 0.165) + 0.010
        bm_cb = _make_trapezoid_flap_bmesh(0.21, 0.22, 0.19, 0.018)
        me_cb = bpy.data.meshes.new(f"Cummerbund_{int(side)}")
        bm_cb.to_mesh(me_cb)
        bm_cb.free()
        cbo = bpy.data.objects.new(me_cb.name, me_cb)
        bpy.context.collection.objects.link(cbo)
        cbo.rotation_euler = (0.0, 0.0, ang_side)
        cbo.location = (0.0, side * r_side, 1.115)
        cbo.data.materials.append(mat_camo)
        objs.append(cbo)

        for st_z in (1.14, 1.07):
            bm_cs = bmesh.new()
            bmesh.ops.create_cube(bm_cs, size=1.0)
            me_cs = bpy.data.meshes.new(f"CBMolle_{int(side)}_{st_z:.2f}")
            bm_cs.to_mesh(me_cs)
            bm_cs.free()
            cso = bpy.data.objects.new(me_cs.name, me_cs)
            bpy.context.collection.objects.link(cso)
            cso.scale = (0.18, 0.008, 0.022)
            cso.location = (0.0, side * (r_side + 0.010), st_z)
            cso.data.materials.append(mat_molle)
            objs.append(cso)

        bm_ss = bmesh.new()
        bmesh.ops.create_cube(bm_ss, size=1.0)
        me_ss = bpy.data.meshes.new(f"ShoulderStrap_{int(side)}")
        bm_ss.to_mesh(me_ss)
        bm_ss.free()
        sso = bpy.data.objects.new(me_ss.name, me_ss)
        bpy.context.collection.objects.link(sso)
        sso.scale = (0.24, 0.068, 0.022)
        sso.location = (0.0, side * 0.105, 1.415)
        sso.data.materials.append(mat_camo)
        objs.append(sso)

    # 4) Curved 2-tier Modular Camo Deltoid Shoulder Pads hugging actual sleeve geometry (`z = 1.22..1.45 m`)
    for side in (-1.0, 1.0):
        arm_vs = [
            v.co for v in sol.data.vertices
            if 1.25 <= v.co.z <= 1.44 and (side * v.co.y) > 0.16
        ]
        if arm_vs:
            cy_arm = sum(v.y for v in arm_vs) / len(arm_vs)
            cx_arm = sum(v.x for v in arm_vs) / len(arm_vs)
            r_arm = max(0.055, min(0.095, max(math.hypot(v.x - cx_arm, v.y - cy_arm) for v in arm_vs) * 0.86))
        else:
            cx_arm, cy_arm, r_arm = 0.0, side * 0.195, 0.072

        # Anchor inner pivot slightly closer to shoulder seam so curved shell hugs outer bicep smoothly
        cy_pivot = cy_arm - side * (r_arm * 0.25)
        ang_mid = side * math.pi * 0.5
        ang_span = math.radians(66.0)
        for t_i, (zb, zt, r_extra) in enumerate([(1.325, 1.435, 0.014), (1.225, 1.345, 0.022)]):
            r_in = r_arm + r_extra
            r_out = r_in + 0.014
            bm_d = _make_curved_arc_plate_bmesh(r_in, r_out, zb, zt, ang_mid - ang_span, ang_mid + ang_span, n_seg=6)
            me_d = bpy.data.meshes.new(f"DeltoidArc_{int(side)}_{t_i}")
            bm_d.to_mesh(me_d)
            bm_d.free()
            do = bpy.data.objects.new(me_d.name, me_d)
            bpy.context.collection.objects.link(do)
            do.location = (cx_arm, cy_pivot, 0.0)
            do.data.materials.append(mat_camo)
            objs.append(do)

            # Curved MOLLE strap along outer rim of each deltoid shell
            bm_dm = _make_curved_arc_plate_bmesh(
                r_out, r_out + 0.006, 0.5 * (zb + zt) - 0.012, 0.5 * (zb + zt) + 0.012,
                ang_mid - ang_span * 0.82, ang_mid + ang_span * 0.82, n_seg=5,
            )
            me_dm = bpy.data.meshes.new(f"DeltoidMolle_{int(side)}_{t_i}")
            bm_dm.to_mesh(me_dm)
            bm_dm.free()
            dmo = bpy.data.objects.new(me_dm.name, me_dm)
            bpy.context.collection.objects.link(dmo)
            dmo.location = (cx_arm, cy_pivot, 0.0)
            dmo.data.materials.append(mat_molle)
            objs.append(dmo)

        # Sloped deltoid top yoke bridging Plate Carrier shoulder strap cleanly onto Deltoid shell
        bm_yk = bmesh.new()
        bmesh.ops.create_cube(bm_yk, size=1.0)
        me_yk = bpy.data.meshes.new(f"DeltoidYoke_{int(side)}")
        bm_yk.to_mesh(me_yk)
        bm_yk.free()
        yko = bpy.data.objects.new(me_yk.name, me_yk)
        bpy.context.collection.objects.link(yko)
        yko.scale = (0.095, 0.095, 0.018)
        yko.rotation_euler = (side * math.radians(18.0), 0.0, 0.0)
        yko.location = (cx_arm, side * (0.145 + r_arm * 0.55), 1.425)
        yko.data.materials.append(mat_molle)
        objs.append(yko)

    return _join_objects(objs, "Tactical_Ballistic_Kilt_Armor")


def build_soldier_samurai(manifest: dict):
    """Soldier_Tactical (green camo + helmet) + Modern Tactical Ballistic Kilt, Plate Carrier & Deltoid Pads."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # 1) Load base tactical soldier (green camo + military helmet)
    sol_objs = _import_glb_baked_meshes(OBJA_DIR / "Soldier_Tactical.glb")
    sol = _join_objects(sol_objs, "Soldier_Base")
    _normalize_ob(sol, "height", 1.80)

    # Relaxed natural guard arm pose
    for v in sol.data.vertices:
        ax = abs(v.co.x)
        if ax > 0.165 and 1.15 < v.co.z < 1.60:
            w = min(1.0, (ax - 0.165) / 0.08)
            ang = math.radians(68.0 * w) * (1.0 if v.co.x > 0 else -1.0)
            piv_x = 0.175 if v.co.x > 0 else -0.175
            piv_z = 1.44
            dx = v.co.x - piv_x
            dz = v.co.z - piv_z
            ca, sa = math.cos(abs(ang)), math.sin(abs(ang))
            if v.co.x > 0:
                v.co.x = piv_x + dx * ca + dz * sa
                v.co.z = piv_z - dx * sa + dz * ca
            else:
                v.co.x = piv_x + dx * ca - dz * sa
                v.co.z = piv_z + dx * sa + dz * ca
    sol.data.update()

    # Rotate Soldier +90 deg Z -> faces +X in Blender & UE4
    rot_s = Matrix.Rotation(math.radians(90.0), 4, "Z")
    for v in sol.data.vertices:
        v.co = rot_s @ v.co
    sol.data.update()

    # Measure soldier torso & thigh radial profile (z in [0.60, 1.50], core |y| < 0.21)
    n_zb, n_ab = 24, 32
    r_grid = [[0.14] * n_ab for _ in range(n_zb)]
    for v in sol.data.vertices:
        c = v.co
        if 0.60 <= c.z <= 1.50 and abs(c.y) < 0.22:
            zb = min(n_zb - 1, max(0, int(((c.z - 0.60) / 0.90) * n_zb)))
            ang = math.atan2(c.y, c.x) + math.pi
            ab = min(n_ab - 1, max(0, int((ang / (2.0 * math.pi)) * n_ab)))
            r_xy = math.hypot(c.x, c.y)
            if r_xy > r_grid[zb][ab]:
                r_grid[zb][ab] = r_xy

    # Attach 360° Tactical Ballistic Kilt + Plate Carrier + Modular Camo Deltoid Armor
    armor = _build_ballistic_kilt_and_armor(sol, r_grid)
    combined = _join_objects([sol, armor], "SM_P6_Soldier_Samurai")
    return _finalize_and_export(combined, "SM_P6_Soldier_Samurai", max_faces=26000, yaw_rot_deg=0.0, manifest=manifest)


def _build_open_twin_mg_aa_cradle(mount_xyz=(0.0, 0.0, 0.0), elev_deg=28.0):
    """
    Open unshielded Twin Machine-Gun AA cradle matching user's photo `media_1796856465849_c0dc5dd6.jpg`:
      - Two parallel DShK-12.7mm heavy guns (open, NO battleship shield!) pitched +28 deg skyward along +X
      - Olive-green side ammo boxes, U-trunnion yoke, rear tubular spade grips, & spider-web AA ring sight!
    """
    mat_steel = _make_simple_mat("AA_Cradle_DarkSteel", (0.13, 0.14, 0.13, 1.0), metallic=0.72, roughness=0.40)
    mat_post = _make_simple_mat("AA_Pintle_SteelColumn", (0.28, 0.29, 0.27, 1.0), metallic=0.76, roughness=0.38)
    mat_ammo = _make_simple_mat("AA_AmmoBox_Olive", (0.18, 0.22, 0.14, 1.0), metallic=0.22, roughness=0.58)
    mat_sight = _make_simple_mat("AA_RingSight_Black", (0.07, 0.07, 0.07, 1.0), metallic=0.78, roughness=0.35)

    # 1) Load DShK single gun, excluding Object_4 (thin folding ground tripod legs)
    d_objs = _import_glb_baked_meshes(RAW_P6_DIR / "dshk_single.glb", exclude_substrings=("object_4",))
    gun = _join_objects(d_objs, "DShK_Gun")
    # In dshk_single: muzzle extended to y = -8.74, handle at y = +5.79, upright Z = 5.26..7.66
    # Center receiver pivot near (0,0,0), normalize barrel length = 1.62m, rotate -90 deg Z so muzzle (-Y) -> +X!
    _delete_verts_pred(gun, lambda c: c.z < 4.5)
    gv = _world_verts(gun)
    if gv:
        gz_mid = 0.5 * (min(c.z for c in gv) + max(c.z for c in gv))
        gy_mid = 0.5 * (min(c.y for c in gv) + max(c.y for c in gv))
        gx_mid = 0.5 * (min(c.x for c in gv) + max(c.x for c in gv))
        span = max(max(c.y for c in gv) - min(c.y for c in gv), 0.1)
        sf = 1.62 / span
        for v in gun.data.vertices:
            v.co = Vector(((v.co.x - gx_mid) * sf, (v.co.y - gy_mid) * sf, (v.co.z - gz_mid) * sf))
        gun.data.update()
    # Rotate +90 deg Z so -Y (muzzle) -> +X (forward)!Wait: (0, -1, 0) rotated +90 Z -> x' = -y = +1 -> YES, +90 Z!
    rot_z = Matrix.Rotation(math.radians(90.0), 4, "Z")
    for v in gun.data.vertices:
        v.co = rot_z @ v.co
    gun.data.update()

    gun2 = gun.copy()
    gun2.data = gun.data.copy()
    bpy.context.collection.objects.link(gun2)
    for g_ob, y_lat in ((gun, -0.145), (gun2, +0.145)):
        for v in g_ob.data.vertices:
            v.co += Vector((0.18, y_lat, 0.06))
        g_ob.data.update()

    parts = [gun, gun2]

    # 2) Twin olive-green side ammo boxes flanking each gun (`y = +/-0.27`)
    for y_box in (-0.27, +0.27):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        me = bpy.data.meshes.new("AA_AmmoBox")
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new("AA_AmmoBox", me)
        bpy.context.collection.objects.link(ob)
        ob.scale = (0.30, 0.14, 0.21)
        ob.location = (-0.06, y_box, 0.02)
        ob.data.materials.append(mat_ammo)
        parts.append(ob)

    # 3) U-trunnion yoke + crossbeam under receivers + rear tubular spade grip handles
    for sc_xyz, loc_xyz in (
        ((0.26, 0.36, 0.08), (0.04, 0.0, -0.05)),   # horizontal trunnion saddle
        ((0.06, 0.06, 0.24), (-0.42, -0.12, -0.02)), # left rear grip bar
        ((0.06, 0.06, 0.24), (-0.42, +0.12, -0.02)), # right rear grip bar
        ((0.22, 0.03, 0.03), (-0.34, -0.12, -0.08)), # left side frame strut
        ((0.22, 0.03, 0.03), (-0.34, +0.12, -0.08)), # right side frame strut
        ((0.02, 0.02, 0.22), (0.14, 0.0, 0.16)),    # AA ring sight vertical stem
    ):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        me = bpy.data.meshes.new("AA_CradleBar")
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new("AA_CradleBar", me)
        bpy.context.collection.objects.link(ob)
        ob.scale = sc_xyz
        ob.location = loc_xyz
        ob.data.materials.append(mat_steel)
        parts.append(ob)

    # 4) Circular AA spider-web ring sight (`r = 0.095 m`, oriented vertically perpendicular to barrel +X!)
    bm_rg = bmesh.new()
    segs_r = 20
    r_outer, r_inner = 0.095, 0.082
    vo, vi = [], []
    for k in range(segs_r):
        ang = (2.0 * math.pi * k) / segs_r
        vo.append(bm_rg.verts.new((0.145, r_outer * math.cos(ang), 0.28 + r_outer * math.sin(ang))))
        vi.append(bm_rg.verts.new((0.145, r_inner * math.cos(ang), 0.28 + r_inner * math.sin(ang))))
    for k in range(segs_r):
        kn = (k + 1) % segs_r
        bm_rg.faces.new([vi[k], vo[k], vo[kn], vi[kn]])
    bmesh.ops.recalc_face_normals(bm_rg, faces=bm_rg.faces)
    me_rg = bpy.data.meshes.new("AA_RingSight")
    bm_rg.to_mesh(me_rg)
    bm_rg.free()
    rg = bpy.data.objects.new("AA_RingSight", me_rg)
    bpy.context.collection.objects.link(rg)
    rg.data.materials.append(mat_sight)
    parts.append(rg)

    # Join elevating gun assembly & pitch up `+elev_deg` around pivot `(0,0,0)` -> rotation `(0, -elev_deg, 0)`!
    cradle = _join_objects(parts, "Open_TwinMG_Cradle")
    rot_el = Matrix.Rotation(math.radians(-elev_deg), 4, "Y")
    for v in cradle.data.vertices:
        v.co = (rot_el @ v.co) + Vector(mount_xyz)
    cradle.data.update()

    # Fixed vertical pintle fork neck underneath pivot
    bm_n = bmesh.new()
    bmesh.ops.create_cone(bm_n, cap_ends=True, cap_tris=False, segments=14, radius1=0.058, radius2=0.048, depth=0.22)
    me_n = bpy.data.meshes.new("AA_ForkNeck")
    bm_n.to_mesh(me_n)
    bm_n.free()
    neck = bpy.data.objects.new("AA_ForkNeck", me_n)
    bpy.context.collection.objects.link(neck)
    neck.location = (mount_xyz[0], mount_xyz[1], mount_xyz[2] - 0.11)
    neck.data.materials.append(mat_post)

    return _join_objects([cradle, neck], "Open_TwinMG_AA_Head"), mat_post


def build_toyota_aa(manifest: dict):
    """
    Matte Olive-Drab 4-Door Non-CIS Pickup (`Mitsubishi L200`) + Tall Vertical Steel Pintle Column
    + Open Unshielded Twin-DShK AA Cradle + Lowered Rear Tailgate Platform (`SM_P6_Toyota_AA`),
    matching user photo `media_1796856465849_c0dc5dd6.jpg`!
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # 1) Load 4-door Double-Cab Mitsubishi L200 pickup (`mitsubishi_l200.glb`)
    t_objs = _import_glb_baked_meshes(RAW_P6_DIR / "mitsubishi_l200.glb")
    truck = _join_objects(t_objs, "Mitsubishi_L200_Pickup")
    _normalize_ob(truck, "length_y", 5.20)
    # In mitsubishi_l200, headlights (Phare) are at -Y and taillights (Feux_rouge) at +Y -> +90 deg Z puts hood -> +X!
    rot_f = Matrix.Rotation(math.radians(90.0), 4, "Z")
    for v in truck.data.vertices:
        v.co = rot_f @ v.co
    truck.data.update()
    _normalize_ob(truck, "length_x", 5.20)

    # Paint pickup matching user's matte olive-drab photo (`media_1796856465849_c0dc5dd6.jpg`)
    od_diff = TEX_DIR / "T_P6_OliveDrab_Truck_Diff.png"
    mat_body = _make_tex_mat("L200_Matte_OliveDrab", od_diff, None, metallic=0.06, roughness=0.74)
    mat_trim = _make_simple_mat("L200_BlackTrim", (0.08, 0.09, 0.08, 1.0), metallic=0.22, roughness=0.68)
    mat_tire = _make_simple_mat("L200_TireRubber", (0.06, 0.06, 0.06, 1.0), metallic=0.0, roughness=0.88)
    mat_rim = _make_simple_mat("L200_RimGunmetal", (0.16, 0.17, 0.14, 1.0), metallic=0.58, roughness=0.46)
    mat_glass = _make_simple_mat("L200_SmokedGlass", (0.05, 0.07, 0.07, 1.0), metallic=0.12, roughness=0.18)
    for sl in truck.material_slots:
        nm = sl.material.name.lower() if sl.material else ""
        if "pneu" in nm:
            sl.material = mat_tire
        elif "jante" in nm or "disk" in nm:
            sl.material = mat_rim
        elif "vitre" in nm or "phare" in nm:
            sl.material = mat_glass
        elif "body" in nm or "chrome" in nm or "alu" in nm or "partie" in nm:
            sl.material = mat_body
        else:
            sl.material = mat_trim

    tv = _world_verts(truck)
    cab_top_z = max(c.z for c in tv)
    bed_floor_z = min((c.z for c in tv if -2.1 <= c.x <= -1.3 and abs(c.y) < 0.45 and c.z > 0.40), default=0.46)
    print(f"L200 bounds: dx={max(c.x for c in tv)-min(c.x for c in tv):.2f} cab_top_z={cab_top_z:.2f} bed_floor_z={bed_floor_z:.2f}", flush=True)

    # 2) Tall vertical cylindrical steel pintle column rising from cargo bed floor behind rear axle (`col_x = -2.05 m`)
    col_x = -2.05
    piv_z = bed_floor_z + 1.32
    mat_post = _make_simple_mat("AA_Pintle_SteelColumn", (0.28, 0.29, 0.27, 1.0), metallic=0.76, roughness=0.38)

    col_h = (piv_z - 0.14) - bed_floor_z
    bm_c = bmesh.new()
    bmesh.ops.create_cone(bm_c, cap_ends=True, cap_tris=False, segments=16, radius1=0.056, radius2=0.050, depth=max(0.6, col_h))
    me_c = bpy.data.meshes.new("PintleColumn")
    bm_c.to_mesh(me_c)
    bm_c.free()
    col = bpy.data.objects.new("PintleColumn", me_c)
    bpy.context.collection.objects.link(col)
    col.location = (col_x, 0.0, bed_floor_z + col_h * 0.5)
    col.data.materials.append(mat_post)

    # Bolted steel base flange on bed deck
    bm_f = bmesh.new()
    bmesh.ops.create_cone(bm_f, cap_ends=True, cap_tris=False, segments=16, radius1=0.22, radius2=0.14, depth=0.12)
    me_f = bpy.data.meshes.new("PintleFlange")
    bm_f.to_mesh(me_f)
    bm_f.free()
    flg = bpy.data.objects.new("PintleFlange", me_f)
    bpy.context.collection.objects.link(flg)
    flg.location = (col_x, 0.0, bed_floor_z + 0.06)
    flg.data.materials.append(mat_trim)

    # 3) Solid cargo-bed/tailgate gunner floor deck (`x = -2.98..-1.35 m`)
    bm_g = bmesh.new()
    bmesh.ops.create_cube(bm_g, size=1.0)
    me_g = bpy.data.meshes.new("TailgatePlatform")
    bm_g.to_mesh(me_g)
    bm_g.free()
    gate = bpy.data.objects.new("TailgatePlatform", me_g)
    bpy.context.collection.objects.link(gate)
    gate.scale = (1.10, 1.12, 0.06)
    gate.location = (-2.38, 0.0, bed_floor_z + 0.02)
    gate.data.materials.append(mat_trim)

    bars = []
    for y_bar in (-0.36, 0.36):
        bm_hb = bmesh.new()
        bmesh.ops.create_cube(bm_hb, size=1.0)
        me_hb = bpy.data.meshes.new(f"HitchBar_{y_bar:.2f}")
        bm_hb.to_mesh(me_hb)
        bm_hb.free()
        hb = bpy.data.objects.new(me_hb.name, me_hb)
        bpy.context.collection.objects.link(hb)
        hb.scale = (0.58, 0.06, 0.06)
        hb.location = (-2.62, y_bar, bed_floor_z - 0.03)
        hb.data.materials.append(mat_trim)
        bars.append(hb)

    tech = _join_objects([truck, col, flg, gate] + bars, "SM_P6_Toyota_AA")
    return _finalize_and_export(
        tech,
        "SM_P6_Toyota_AA",
        max_faces=24000,
        yaw_rot_deg=0.0,
        manifest=manifest,
        record_pivots={
            "turret_pivot_m": (col_x, 0.0, piv_z),
            "gunner_floor_z_m": bed_floor_z + 0.05,
            "bed_x_range_m": (-2.96, -1.42),
            "bed_y_range_m": (-0.50, 0.50),
        },
    )


def build_building_aa(manifest: dict):
    """Stationary AA Tripod Pedestal + Sandbags (`SM_P6_Building_AA`; turret mounts dynamically at `turret_pivot_cm`)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    mat_post = _make_simple_mat("AA_Pintle_SteelColumn", (0.28, 0.29, 0.27, 1.0), metallic=0.76, roughness=0.38)
    mat_dark = _make_simple_mat("Tripod_DarkSteel", (0.14, 0.15, 0.14, 1.0), metallic=0.72, roughness=0.45)

    parts = []
    # Vertical steel column (`z = 0.42..1.32`)
    bm_p = bmesh.new()
    bmesh.ops.create_cone(bm_p, cap_ends=True, cap_tris=False, segments=16, radius1=0.058, radius2=0.048, depth=0.92)
    me_p = bpy.data.meshes.new("RoofCol")
    bm_p.to_mesh(me_p)
    bm_p.free()
    col = bpy.data.objects.new("RoofCol", me_p)
    bpy.context.collection.objects.link(col)
    col.location = (0.0, 0.0, 0.86)
    col.data.materials.append(mat_post)
    parts.append(col)

    # 3 wide steel tripod legs + foot pads down to Z = 0.0
    for deg in (0.0, 120.0, 240.0):
        ang = math.radians(deg + 180.0)
        p_top = Vector((0.0, 0.0, 0.56))
        p_bot = Vector((math.cos(ang) * 0.92, math.sin(ang) * 0.92, 0.03))
        vec = p_bot - p_top
        bm_l = bmesh.new()
        bmesh.ops.create_cone(bm_l, cap_ends=True, cap_tris=False, segments=10, radius1=0.032, radius2=0.028, depth=vec.length)
        me_l = bpy.data.meshes.new(f"Leg_{int(deg)}")
        bm_l.to_mesh(me_l)
        bm_l.free()
        leg = bpy.data.objects.new(me_l.name, me_l)
        bpy.context.collection.objects.link(leg)
        leg.location = 0.5 * (p_top + p_bot)
        leg.rotation_euler = vec.to_track_quat("Z", "Y").to_euler()
        leg.data.materials.append(mat_dark)
        parts.append(leg)

        bm_pd = bmesh.new()
        bmesh.ops.create_cone(bm_pd, cap_ends=True, cap_tris=False, segments=12, radius1=0.11, radius2=0.09, depth=0.04)
        me_pd = bpy.data.meshes.new(f"Pad_{int(deg)}")
        bm_pd.to_mesh(me_pd)
        bm_pd.free()
        pad = bpy.data.objects.new(me_pd.name, me_pd)
        bpy.context.collection.objects.link(pad)
        pad.location = (p_bot.x, p_bot.y, 0.02)
        pad.data.materials.append(mat_dark)
        parts.append(pad)

    # Add 2 ballast Sandbags (`Sandbag.glb`) across rear/front-side legs without shifting center awkwardly
    sb_objs = _import_glb_baked_meshes(OBJA_DIR / "defense_real" / "Sandbag.glb")
    if sb_objs:
        sb = _join_objects(sb_objs, "BallastBag")
        for sl in sb.material_slots:
            if sl.material and (not sl.material.name or sl.material.name.strip().lower().startswith("none")):
                sl.material.name = "Sandbag_Burlap"
        _normalize_ob(sb, "max_xy", 0.58)
        for deg_s in (0.0, 120.0, 240.0):
            ang_s = math.radians(deg_s + 180.0)
            s_c = sb.copy()
            s_c.data = sb.data.copy()
            bpy.context.collection.objects.link(s_c)
            s_c.rotation_euler = (0.0, 0.0, ang_s)
            s_c.location = (math.cos(ang_s) * 0.62, math.sin(ang_s) * 0.62, 0.0)
            parts.append(s_c)
        bpy.data.objects.remove(sb, do_unlink=True)

    comb = _join_objects(parts, "SM_P6_Building_AA")
    return _finalize_and_export(
        comb,
        "SM_P6_Building_AA",
        max_faces=18000,
        yaw_rot_deg=0.0,
        manifest=manifest,
        record_pivots={"turret_pivot_m": (0.0, 0.0, 1.32), "gunner_floor_z_m": 0.0},
    )


def build_aa_turret_head(manifest: dict):
    """Pivot-preserved Open Twin-DShK/ZU-23 AA Turret Head (`SM_P6_AA_TurretHead`) pointing +X at pitch=0."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    aa_head, _ = _build_open_twin_mg_aa_cradle(mount_xyz=(0.0, 0.0, 0.0), elev_deg=0.0)
    aa_head.name = "SM_P6_AA_TurretHead"
    return _export_pivot_preserved(aa_head, "SM_P6_AA_TurretHead", max_faces=14000, manifest=manifest)


def build_vulcan_turret_head(manifest: dict):
    """Pivot-preserved 6-Barrel M134/M61 Vulcan Turret Head (`SM_P6_Vulcan_TurretHead`) pointing +X with twin rear grips."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mg_objs = _import_glb_baked_meshes(RAW_P6_DIR / "minigun_v2.glb")
    mg = _join_objects(mg_objs, "Minigun_Body")
    _normalize_ob(mg, "length_x", 1.38)
    rot_mg = Matrix.Rotation(math.radians(180.0), 4, "Z")
    for v in mg.data.vertices:
        v.co = (rot_mg @ v.co) + Vector((0.10, 0.0, 0.02))
    mg.data.update()

    mat_steel = _make_simple_mat("Vulcan_Grip_Steel", (0.14, 0.15, 0.14, 1.0), metallic=0.72, roughness=0.40)
    parts = [mg]
    for y_g in (-0.11, 0.11):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        me = bpy.data.meshes.new("VulcanGrip")
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new("VulcanGrip", me)
        bpy.context.collection.objects.link(ob)
        ob.scale = (0.05, 0.05, 0.22)
        ob.location = (-0.42, y_g, -0.02)
        ob.data.materials.append(mat_steel)
        parts.append(ob)
    comb = _join_objects(parts, "SM_P6_Vulcan_TurretHead")
    return _export_pivot_preserved(comb, "SM_P6_Vulcan_TurretHead", max_faces=16000, manifest=manifest)


def build_stugna_p(manifest: dict):
    """Authentic Stugna-P (`Стугна-П`) ATGM on tripod + TPK missile tube + PN-I sight + PDU-215 remote console."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # 1) Load crisp tripod + traversing cradle + PN-I optical head from atgm_b.glb
    a_objs = _import_glb_baked_meshes(RAW_P6_DIR / "atgm_b.glb")
    atgm = _join_objects(a_objs, "ATGM_Tripod")
    _normalize_ob(atgm, "height", 1.24)
    # Inspect orientation of atgm_b: in 08_atgm_b.png the two orange endcaps sit along X! Wait -> let's rotate 90 deg so launcher faces +X!
    rot_90 = Matrix.Rotation(math.radians(90.0), 4, "Z")
    for v in atgm.data.vertices:
        v.co = rot_90 @ v.co
    atgm.data.update()

    # 2) Add authentic Stugna-P cylindrical green TPK missile container barrel along top cradle (`x=[-0.55..0.85], z=0.92`)
    bm_t = bmesh.new()
    bmesh.ops.create_cone(bm_t, cap_ends=True, cap_tris=False, segments=22, radius1=0.092, radius2=0.092, depth=1.36)
    m_tpk = bpy.data.meshes.new("Stugna_TPK_Tube")
    bm_t.to_mesh(m_tpk)
    bm_t.free()
    tpk = bpy.data.objects.new("Stugna_TPK_Tube", m_tpk)
    bpy.context.collection.objects.link(tpk)
    tpk.rotation_euler = (0.0, math.radians(86.0), 0.0)
    tpk.location = (0.14, 0.0, 0.96)
    tpk.data.materials.append(_make_simple_mat("Stugna_Olive_TPK", (0.20, 0.25, 0.16, 1.0), metallic=0.18, roughness=0.52))

    # Front flared muzzle cap + rear vent ring on TPK
    bm_r = bmesh.new()
    bmesh.ops.create_cone(bm_r, cap_ends=True, cap_tris=False, segments=22, radius1=0.106, radius2=0.100, depth=0.12)
    m_cap = bpy.data.meshes.new("Stugna_TPK_Cap")
    bm_r.to_mesh(m_cap)
    bm_r.free()
    cap = bpy.data.objects.new("Stugna_TPK_Cap", m_cap)
    bpy.context.collection.objects.link(cap)
    cap.rotation_euler = (0.0, math.radians(86.0), 0.0)
    cap.location = (0.80, 0.0, 1.00)
    cap.data.materials.append(_make_simple_mat("Stugna_Dark_Rim", (0.12, 0.13, 0.12, 1.0), metallic=0.45, roughness=0.40))

    # 3) Add signature Stugna-P PDU-215 remote operator console briefcase (0.40 x 0.30 x 0.26 m) + tactical cable 1.35 m behind-right!
    bm_p = bmesh.new()
    bmesh.ops.create_cube(bm_p, size=1.0)
    m_pdu = bpy.data.meshes.new("Stugna_PDU215_Case")
    bm_p.to_mesh(m_pdu)
    bm_p.free()
    pdu_base = bpy.data.objects.new("Stugna_PDU215_Case", m_pdu)
    bpy.context.collection.objects.link(pdu_base)
    pdu_base.scale = (0.34, 0.42, 0.09)
    pdu_base.location = (-1.15, -0.68, 0.045)
    pdu_base.data.materials.append(_make_simple_mat("Stugna_PDU_OliveCase", (0.18, 0.21, 0.15, 1.0), metallic=0.15, roughness=0.60))

    pdu_lid = bpy.data.objects.new("Stugna_PDU215_Screen", m_pdu.copy())
    bpy.context.collection.objects.link(pdu_lid)
    pdu_lid.scale = (0.04, 0.38, 0.27)
    pdu_lid.rotation_euler = (0.0, math.radians(-22.0), 0.0)
    pdu_lid.location = (-1.28, -0.68, 0.20)
    pdu_lid.data.materials.append(_make_simple_mat("Stugna_PDU_Screen", (0.08, 0.18, 0.10, 1.0), metallic=0.10, roughness=0.25))

    # Ground field wire connecting launcher tripod to PDU-215
    wire = bpy.data.objects.new("Stugna_Wire", m_pdu.copy())
    bpy.context.collection.objects.link(wire)
    wire.scale = (1.35, 0.018, 0.014)
    wire.rotation_euler = (0.0, 0.0, math.atan2(-0.68, -1.15))
    wire.location = (-0.58, -0.34, 0.01)
    wire.data.materials.append(_make_simple_mat("Stugna_Wire_Mat", (0.06, 0.06, 0.06, 1.0), metallic=0.1, roughness=0.7))

    comb = _join_objects([atgm, tpk, cap, pdu_base, pdu_lid, wire], "SM_P6_StugnaP")
    return _finalize_and_export(comb, "SM_P6_StugnaP", max_faces=26000, yaw_rot_deg=0.0, manifest=manifest)


def build_minigun_vulcan(manifest: dict):
    """Stationary heavy tripod + vertical pintle + ammo box (`SM_P6_Minigun_Vulcan`; turret mounts dynamically at `turret_pivot_cm`)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # 1) Folding steel tripod legs (keep only legs & center pintle post z < 0.72 from atgm_b)
    tp_objs = _import_glb_baked_meshes(RAW_P6_DIR / "atgm_b.glb")
    tp = _join_objects(tp_objs, "Vulcan_Tripod")
    _normalize_ob(tp, "height", 1.24)
    _delete_verts_pred(tp, lambda c: c.z > 0.72)
    mat_tr = _make_simple_mat("Vulcan_Tripod_Steel", (0.14, 0.15, 0.14, 1.0), metallic=0.72, roughness=0.45)
    for sl in tp.material_slots:
        sl.material = mat_tr

    # Pintle column rising up to turret yoke pivot (`z = 1.26 m`)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=14, radius1=0.055, radius2=0.045, depth=0.60)
    m_yk = bpy.data.meshes.new("Pintle_Post")
    bm.to_mesh(m_yk)
    bm.free()
    post = bpy.data.objects.new("Pintle_Post", m_yk)
    bpy.context.collection.objects.link(post)
    post.location = (0.0, 0.0, 0.96)
    post.data.materials.append(mat_tr)

    # Heavy external olive-green ammo box beside tripod (`y = -0.34`)
    bm_a = bmesh.new()
    bmesh.ops.create_cube(bm_a, size=1.0)
    m_ab = bpy.data.meshes.new("Vulcan_AmmoBox")
    bm_a.to_mesh(m_ab)
    bm_a.free()
    abox = bpy.data.objects.new("Vulcan_AmmoBox", m_ab)
    bpy.context.collection.objects.link(abox)
    abox.scale = (0.44, 0.24, 0.32)
    abox.location = (-0.12, -0.36, 0.16)
    abox.data.materials.append(_make_simple_mat("Vulcan_Ammo_Olive", (0.17, 0.21, 0.14, 1.0), metallic=0.25, roughness=0.58))

    comb = _join_objects([tp, post, abox], "SM_P6_Minigun_Vulcan")
    return _finalize_and_export(
        comb,
        "SM_P6_Minigun_Vulcan",
        max_faces=18000,
        yaw_rot_deg=0.0,
        manifest=manifest,
        record_pivots={"turret_pivot_m": (0.0, 0.0, 1.26), "gunner_floor_z_m": 0.0},
    )


def render_verification_sheet(manifest: dict):
    """Renders all 5 built FBX meshes side-by-side with unpacked PBR diffuse textures restored."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    names = [
        ("SM_P6_Soldier_Samurai", (-5.8, 0.0, 0.0), 1.45, (0.0, 0.0, math.radians(-35.0))),
        ("SM_P6_Toyota_AA", (-1.8, 0.0, 0.0), 0.72, (0.0, 0.0, math.radians(-32.0))),
        ("SM_P6_Building_AA", (2.2, 0.0, 0.0), 1.30, (0.0, 0.0, math.radians(-38.0))),
        ("SM_P6_StugnaP", (5.5, 0.0, 0.0), 1.30, (0.0, 0.0, math.radians(-30.0))),
        ("SM_P6_Minigun_Vulcan", (8.8, 0.0, 0.0), 1.40, (0.0, 0.0, math.radians(-35.0))),
    ]
    mat_infos = manifest.get("materials", {})
    for nm, loc, sc, rot in names:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.fbx(filepath=str(OUT_DIR / f"{nm}.fbx"))
        for o in bpy.data.objects:
            if o not in before:
                o.location = loc
                o.scale = (sc, sc, sc)
                o.rotation_euler = rot
                for sl in o.material_slots:
                    m = sl.material
                    if not m:
                        continue
                    mi = mat_infos.get(m.name) or mat_infos.get(_clean(m.name)[:48])
                    if mi:
                        m.use_nodes = True
                        nt = m.node_tree
                        nt.nodes.clear()
                        out_n = nt.nodes.new("ShaderNodeOutputMaterial")
                        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
                        nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])
                        bsdf.inputs["Base Color"].default_value = tuple(mi.get("base_rgba", [0.48, 0.50, 0.46, 1.0]))
                        bsdf.inputs["Metallic"].default_value = float(mi.get("metallic", 0.05))
                        bsdf.inputs["Roughness"].default_value = float(mi.get("roughness", 0.68))
                        if "Alpha" in bsdf.inputs:
                            bsdf.inputs["Alpha"].default_value = 1.0
                        if mi.get("diff"):
                            tex_n = nt.nodes.new("ShaderNodeTexImage")
                            tex_n.image = bpy.data.images.load(mi["diff"], check_existing=True)
                            nt.links.new(tex_n.outputs["Color"], bsdf.inputs["Base Color"])
                        if mi.get("nor_gl"):
                            nn = nt.nodes.new("ShaderNodeTexImage")
                            nn.image = bpy.data.images.load(mi["nor_gl"], check_existing=True)
                            nn.image.colorspace_settings.name = "Non-Color"
                            nm = nt.nodes.new("ShaderNodeNormalMap")
                            nm.inputs["Strength"].default_value = 0.65
                            nt.links.new(nn.outputs["Color"], nm.inputs["Color"])
                            nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])

    # Ground plane
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=22.0)
    gm = bpy.data.meshes.new("Floor")
    bm.to_mesh(gm)
    bm.free()
    fo = bpy.data.objects.new("Floor", gm)
    bpy.context.collection.objects.link(fo)
    fo.location = (1.6, 0.0, -0.02)
    fo.data.materials.append(_make_simple_mat("FloorMat", (0.20, 0.21, 0.20, 1.0), metallic=0.0, roughness=0.9))

    cam_d = bpy.data.cameras.new("Cam")
    cam_d.lens = 28.0
    cam_o = bpy.data.objects.new("Cam", cam_d)
    bpy.context.collection.objects.link(cam_o)
    cam_o.location = (1.6, -13.5, 3.6)
    d = Vector((1.6, 0.0, 1.15)) - cam_o.location
    cam_o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = cam_o

    for e_val, rx, rz in ((3.2, 48, 35), (1.4, -35, -140)):
        lit = bpy.data.lights.new("Sun", type="SUN")
        lit.energy = e_val
        lo = bpy.data.objects.new("Sun", lit)
        lo.rotation_euler = (math.radians(rx), 0.0, math.radians(rz))
        bpy.context.collection.objects.link(lo)

    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 12
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.48, 0.50, 0.52, 1.0)
        bg.inputs[1].default_value = 1.2
    sc.render.resolution_x = 1800
    sc.render.resolution_y = 680
    sc.render.filepath = str(PREVIEW_IMG)
    bpy.ops.render.render(write_still=True)

    # Full-height 1.80 m close-ups of Soldier_Samurai front & back/side showing helmet + camo + Ballistic Kilt & MOLLE!
    cam_d.lens = 38.0
    for cloc, sname in [
        ((-5.8 + 2.35, -2.15, 1.70), "p6_soldier_closeup_front.png"),
        ((-5.8 - 2.25, -2.05, 1.70), "p6_soldier_closeup_back.png"),
    ]:
        cam_o.location = cloc
        d2 = Vector((-5.8, 0.0, 1.28)) - cam_o.location
        cam_o.rotation_euler = d2.to_track_quat("-Z", "Y").to_euler()
        sc.render.resolution_x = 760
        sc.render.resolution_y = 760
        sc.render.filepath = str(PREVIEW_IMG.parent / sname)
        bpy.ops.render.render(write_still=True)

    # Side-profile Cycles close-up of L200 Pickup + Open Twin-MG AA matching user's photo angle!
    cam_d.lens = 42.0
    cam_o.location = (-1.8, -5.8, 1.85)
    d3 = Vector((-1.8, 0.0, 1.05)) - cam_o.location
    cam_o.rotation_euler = d3.to_track_quat("-Z", "Y").to_euler()
    sc.render.resolution_x = 960
    sc.render.resolution_y = 540
    sc.render.filepath = str(PREVIEW_IMG.parent / "p6_toyota_aa_closeup.png")
    bpy.ops.render.render(write_still=True)
    print(f"PREVIEW_RENDER_OK -> {PREVIEW_IMG}", flush=True)


def main():
    for old_f in TEX_DIR.glob("SM_P6_*"):
        try:
            old_f.unlink()
        except Exception:
            pass
    manifest = {"meshes": {}, "materials": {}}
    build_soldier_samurai(manifest)
    build_toyota_aa(manifest)
    build_building_aa(manifest)
    build_aa_turret_head(manifest)
    build_stugna_p(manifest)
    build_minigun_vulcan(manifest)
    build_vulcan_turret_head(manifest)

    mf_path = OUT_DIR / "p6_sandbox_manifest.json"
    mf_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"P6_MANIFEST_OK -> {mf_path}", flush=True)


if __name__ == "__main__":
    main()
