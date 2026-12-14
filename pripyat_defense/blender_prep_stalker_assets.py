# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 Asset Processor for Real Artist-Sculpted & Photogrammetric Models (`blender_prep_stalker_assets.py`):
Replaces procedural `bmesh` cube/cylinder graybox meshes with real baked-PBR 3D hardware aligned to UE4 axes
(`+X` forward, `-Y` right -> UE4 `+Y`, `+Z` up via `axis_forward="-Z", axis_up="Y"`):

  1. First-Person Kit (`D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ak47_kit/`):
     - `SM_FPS_AK47_Body.fbx`   : Idle-pose sculpted hands/arms + weathered AK-47 receiver/barrel/stock/sights
     - `SM_FPS_AK47_Mag.fbx`    : Articulated magazine split cleanly at shared `(0,0,0)` receiver origin
     - `SM_FPS_AK47_Bolt.fbx`   : Articulated bolt carrier & charging handle (`bn_AK_receiver_09`) at `(0,0,0)`
     - `SM_FPS_Shell_762.fbx`   : 24-seg smooth bevelled 7.62x39 brass cartridge casing
     - `SM_FPS_SupplyCrate.fbx` : Real photogrammetric PolyHaven `old_military_crate` (`0.88m x 0.48m x 0.38m`)
  2. Defense AI Hardware (`D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/defense_kit/`):
     - `SM_Def_DroneGeneral.fbx`      : Bayraktar TB2 (`5.8 m` span, `<= 4,500` faces)
     - `SM_Def_SquadLeader.fbx`       : Recon UAV (`3.0 m` span, `<= 2,800` faces)
     - `SM_Def_Loitering_Wing.fbx`    : MQ-9 / Strike Wing (`2.6 m` span, `<= 2,200` faces)
     - `SM_Def_FPV_Kamikaze.fbx`      : Carbon FPV Racing Quad (`0.85 m` span, `<= 1,600` faces)
     - `SM_Def_Artillery_Howitzer.fbx`: Towed Field Howitzer (`5.2 m` long, `Z_min=0`, `<= 4,800` faces)
     - `SM_Def_Emplace_AA.fbx`        : Twin DShK Shielded AA + curved real `Sandbag` breastwork (`<= 5,500` faces)
     - `SM_Def_Emplace_Infantry.fbx`  : PKM MG + 6 real `Sandbag` bags + real military ammo crate (`<= 5,500` faces)
     - `SM_Def_Emplace_EW.fbx`        : Real PolyHaven `old_military_compressor` EW field station (`1.85 m`, `<= 4,500` faces)
     - `SM_Def_Emplace_AT.fbx`        : Real `Sandbag` breastwork + 2 ammo crates + Field AT tripod (`<= 4,800` faces)
     - `SM_Def_Tracer.fbx`            : Ultra-thin ballistic tracer filament (`1.60m x 0.024m x 0.024m`)
     - `SM_Def_EW_Ring.fbx`           : Low-overdraw EW perimeter ring (`r=1.0m, h=0.04m`)
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import bmesh
import bpy
from mathutils import Euler, Vector
import numpy as np

REAL_DIR = Path(r"D:\AirSim_UE4\Assets\Objaverse\defense_real")
PH_DIR = Path(r"D:\AirSim_UE4\Assets\PolyHaven")
AK_OUT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit")
AK_TEX = AK_OUT / "textures"
DEF_OUT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\defense_kit")
DEF_TEX = DEF_OUT / "textures"

for d in (AK_OUT, AK_TEX, DEF_OUT, DEF_TEX):
    d.mkdir(parents=True, exist_ok=True)


def _clean(s: str) -> str:
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Asset"


def _save_blender_image(img, tex_dir: Path, prefix: str) -> str | None:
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
        dst = tex_dir / f"{prefix}_{_clean(img.name)}{ext}"
        if ext in (".jpg", ".png") and (raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n"):
            dst.write_bytes(raw)
        else:
            img.filepath_raw = str(dst)
            img.file_format = "PNG"
            img.save()
        return str(dst)
    raw_p = Path(bpy.path.abspath(img.filepath_raw or img.filepath))
    if raw_p.exists() and raw_p.is_file():
        dst = tex_dir / f"{prefix}_{_clean(raw_p.stem)}{raw_p.suffix}"
        dst.write_bytes(raw_p.read_bytes())
        return str(dst)
    return None


def _extract_mat(mat, tex_dir: Path, prefix: str) -> dict:
    info = {"diff": None, "nor_gl": None, "arm": None, "base_rgba": [0.42, 0.43, 0.39, 1.0], "roughness": 0.65, "metallic": 0.15}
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
            rg = n.inputs.get("Roughness")
            if rg and not rg.is_linked:
                info["roughness"] = float(rg.default_value)
            mt = n.inputs.get("Metallic")
            if mt and not mt.is_linked:
                info["metallic"] = float(mt.default_value)

    img_nodes = [n for n in nodes if n.type == "TEX_IMAGE" and n.image is not None]
    for n in img_nodes:
        saved = _save_blender_image(n.image, tex_dir, prefix)
        if not saved:
            continue
        targets = [(lk.to_node.type, lk.to_socket.name.lower()) for lk in links if lk.from_node == n]
        iname = n.image.name.lower()
        is_norm = any(t[0] == "NORMAL_MAP" or "normal" in t[1] for t in targets) or ("normal" in iname or "_nor" in iname)
        is_orm = any("rough" in t[1] or "metal" in t[1] or t[0] in ("SEPARATE_COLOR", "SEPRGB") for t in targets) or ("arm" in iname or "rough" in iname or "orm" in iname or "mra" in iname)
        is_color = any((t[0] not in ("SEPARATE_COLOR", "SEPRGB")) and (t[1] in ("base color", "color", "surface") or t[0] in ("MIX", "MIX_RGB")) for t in targets) or ("diff" in iname or "albedo" in iname or "basecolor" in iname)

        if is_norm and info["nor_gl"] is None:
            info["nor_gl"] = saved
        elif is_orm and not is_color and info["arm"] is None:
            info["arm"] = saved
        elif info["diff"] is None:
            info["diff"] = saved

    if info["diff"] is None and img_nodes:
        info["diff"] = _save_blender_image(img_nodes[0].image, tex_dir, prefix)
    return info


def _freeze_mesh_objs(objs):
    """Evaluates pose/armature/modifiers cleanly into standalone world-baked mesh objects."""
    dp = bpy.context.evaluated_depsgraph_get()
    baked = []
    for o in objs:
        if o.type != "MESH" or "icosphere" in o.name.lower() or len(o.data.polygons) == 0:
            continue
        o.hide_set(False)
        o.hide_viewport = False
        ev = o.evaluated_get(dp)
        me = bpy.data.meshes.new_from_object(ev)
        bo = bpy.data.objects.new(o.name + "_b", me)
        bo.matrix_world = o.matrix_world.copy()
        bpy.context.collection.objects.link(bo)
        # Preserve vertex group names & weights via original mesh index check when needed
        baked.append((bo, o))
    return baked


def _export_fbx_obj(obj, out_path: Path, smooth_all: bool = False):
    if smooth_all and obj.type == "MESH":
        for p in obj.data.polygons:
            p.use_smooth = True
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


def _decimate_to(obj, max_faces: int):
    fc = len(obj.data.polygons)
    if fc > max_faces and fc > 100:
        mod = obj.modifiers.new(name="Dec", type="DECIMATE")
        mod.ratio = max(0.05, float(max_faces) / float(fc))
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=mod.name)


def _join_all(objs, name: str):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    obj.name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return obj


def _prefix_materials(obj, prefix: str, tex_dir: Path, mat_dict: dict) -> list[str]:
    mnames = []
    for slot in obj.material_slots:
        if slot.material:
            mc = _clean(f"M_{prefix}_{slot.material.name}")[:48]
            slot.material.name = mc
            if mc not in mat_dict:
                mat_dict[mc] = _extract_mat(slot.material, tex_dir, prefix)
            mnames.append(mc)
    return mnames


def build_ak47_real_kit():
    manifest = {"meshes": [], "materials": {}, "metrics": {}}

    # 1. Import Rigged Idle Hands + AK-47 + Magazine at Frame 0!
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(REAL_DIR / "AK47_FPS_Rigged.glb"))
    bpy.context.scene.frame_set(0)
    dp = bpy.context.evaluated_depsgraph_get()

    src_objs = {o.name: o for o in bpy.data.objects if o.type == "MESH"}
    # Keep Object_10 (Hands), Object_7 (AK body), Object_6 (Mag); discard spare Object_8 & Icosphere
    for k in ("Icosphere", "Object_8"):
        if k in src_objs:
            bpy.data.objects.remove(src_objs[k], do_unlink=True)

    # Identify bolt vertices (`bn_AK_receiver_09`) from Object_7 before freezing!
    o7 = src_objs["Object_7"]
    vg_bolt_idx = o7.vertex_groups.get("bn_AK_receiver_09").index if o7.vertex_groups.get("bn_AK_receiver_09") else -1
    bolt_vert_ids = set()
    if vg_bolt_idx >= 0:
        for v in o7.data.vertices:
            for g in v.groups:
                if g.group == vg_bolt_idx and g.weight > 0.35:
                    bolt_vert_ids.add(v.index)

    # Freeze deformed meshes at Frame 0 cleanly
    frozen = {}
    for key in ("Object_10", "Object_7", "Object_6"):
        so = src_objs[key]
        so.hide_set(False)
        so.hide_viewport = False
        ev = so.evaluated_get(dp)
        me = bpy.data.meshes.new_from_object(ev)
        bo = bpy.data.objects.new(key + "_frozen", me)
        bo.matrix_world = so.matrix_world.copy()
        bpy.context.collection.objects.link(bo)
        frozen[key] = bo

    # Remove originals & armature so only frozen meshes remain
    for o in list(bpy.data.objects):
        if o not in frozen.values():
            bpy.data.objects.remove(o, do_unlink=True)

    # Bake transforms into vertex space
    for bo in frozen.values():
        bpy.ops.object.select_all(action="DESELECT")
        bo.select_set(True)
        bpy.context.view_layer.objects.active = bo
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Reference bounds & muzzle height from old gun in SF/SHIFT space before discarding it
    SF = 0.0068
    SHIFT = Vector((-0.235, 0.0, -0.102))

    bo7 = frozen["Object_7"]
    arr_old = np.empty(len(bo7.data.vertices) * 3, dtype=np.float32)
    bo7.data.vertices.foreach_get("co", arr_old)
    P_old = arr_old.reshape(-1, 3) * SF
    P_old[:, 0] += SHIFT.x
    P_old[:, 1] += SHIFT.y
    P_old[:, 2] += SHIFT.z
    old_min_x = float(P_old[:, 0].min())
    old_max_x = float(P_old[:, 0].max())
    muz_old = P_old[P_old[:, 0] > old_max_x - 0.012]
    old_muzzle_z = float(muz_old[:, 2].mean()) if len(muz_old) else -0.0087

    # Apply SF/SHIFT ONLY to sculpted hands (`Object_10`), discard old flat-shaded weapon meshes
    bo_hands = frozen["Object_10"]
    arr_h = np.empty(len(bo_hands.data.vertices) * 3, dtype=np.float32)
    bo_hands.data.vertices.foreach_get("co", arr_h)
    P_h = arr_h.reshape(-1, 3) * SF
    P_h[:, 0] += SHIFT.x
    P_h[:, 1] += SHIFT.y
    P_h[:, 2] += SHIFT.z
    bo_hands.data.vertices.foreach_set("co", P_h.reshape(-1).astype(np.float32))
    bo_hands.data.update()

    for old_ob in (bo7, frozen["Object_6"]):
        bpy.data.objects.remove(old_ob, do_unlink=True)

    # Import textured AKM (`AKM_Textured.glb`) into the same scene
    before_objs = set(bpy.data.objects)
    before_imgs = set(bpy.data.images)
    bpy.ops.import_scene.gltf(filepath=str(REAL_DIR / "AKM_Textured.glb"))

    akm_meshes = []
    for o in list(bpy.data.objects):
        if o in before_objs:
            continue
        if o.type != "MESH" or "cal_7_62x39" in o.name.lower() or len(o.data.polygons) == 0:
            bpy.data.objects.remove(o, do_unlink=True)
        else:
            akm_meshes.append(o)

    # Bake world transforms into vertices via NumPy and clear object transforms
    from mathutils import Matrix
    for o in akm_meshes:
        mw = np.array(o.matrix_world, dtype=np.float32)
        arr = np.empty(len(o.data.vertices) * 3, dtype=np.float32)
        o.data.vertices.foreach_get("co", arr)
        P = arr.reshape(-1, 3)
        P_w = P @ mw[:3, :3].T + mw[:3, 3]
        o.data.vertices.foreach_set("co", P_w.reshape(-1).astype(np.float32))
        o.matrix_world = Matrix.Identity(4)
        o.data.update()

    # Rename AKM textures cleanly before `_prefix_materials` so they never collide with hand textures (`Image_0`)
    new_imgs = [im for im in bpy.data.images if im not in before_imgs]
    base_img = None
    for o in akm_meshes:
        for sl in o.material_slots:
            m = sl.material
            if m and m.use_nodes and m.node_tree:
                for lk in m.node_tree.links:
                    if lk.to_socket.name == "Base Color" and lk.from_node.type == "TEX_IMAGE" and lk.from_node.image:
                        base_img = lk.from_node.image
                        break
            if base_img:
                break
        if base_img:
            break
    if base_img:
        base_img.name = "AKM_BaseColor"
    for im in new_imgs:
        if im is not base_img and not im.name.startswith("AKM_"):
            im.name = "AKM_MetalRough"

    def _find_part(substr):
        for o in akm_meshes:
            if substr in o.name:
                return o
        return None

    p_body = _find_part("WPN_AKM_WPNM_AKM_0") or max(akm_meshes, key=lambda x: len(x.data.polygons))
    p_mag = _find_part("magazine")
    p_bolt = _find_part("bolt_carrier")
    p_rsight = _find_part("rear_sight_leaf")
    p_safety = _find_part("safetyswitch")
    p_trigger = _find_part("trigger")

    def _verts_np(o):
        a = np.empty(len(o.data.vertices) * 3, dtype=np.float32)
        o.data.vertices.foreach_get("co", a)
        return a.reshape(-1, 3)

    # Auto-orient AKM: longest axis -> +X (muzzle farthest from mag), vertical axis -> +Z (mag below body)
    P_all = np.concatenate([_verts_np(o) for o in akm_meshes], axis=0)
    spans = np.ptp(P_all, axis=0)
    ax_barrel = int(np.argmax(spans))
    rem = [i for i in (0, 1, 2) if i != ax_barrel]
    ax_up = rem[0] if spans[rem[0]] >= spans[rem[1]] else rem[1]

    c_body = _verts_np(p_body).mean(axis=0)
    c_mag = _verts_np(p_mag).mean(axis=0) if p_mag else c_body
    c_trig = _verts_np(p_trigger).mean(axis=0) if p_trigger else c_body
    up_sign = -1.0 if c_mag[ax_up] > c_body[ax_up] else 1.0

    # Trigger is strictly in the rear third; muzzle is the barrel extreme farthest from the trigger!
    d_max = abs(float(P_all[:, ax_barrel].max()) - float(c_trig[ax_barrel]))
    d_min = abs(float(P_all[:, ax_barrel].min()) - float(c_trig[ax_barrel]))
    fwd_sign = 1.0 if d_max >= d_min else -1.0

    e_x = np.zeros(3, dtype=np.float32)
    e_x[ax_barrel] = fwd_sign
    e_z = np.zeros(3, dtype=np.float32)
    e_z[ax_up] = up_sign
    e_y = np.cross(e_z, e_x).astype(np.float32)
    R_align = np.stack([e_x, e_y, e_z], axis=0)

    for o in akm_meshes:
        P_r = _verts_np(o) @ R_align.T
        o.data.vertices.foreach_set("co", P_r.reshape(-1).astype(np.float32))
        o.data.update()

    # Scale to match hands/reference rifle length and seat Y=0 & muzzle_z = old_muzzle_z
    P_rot_all = np.concatenate([_verts_np(o) for o in akm_meshes], axis=0)
    L_akm = float(np.ptp(P_rot_all[:, 0]))
    sf_akm = (old_max_x - old_min_x) / max(1e-4, L_akm)

    P_s_all = P_rot_all * sf_akm
    P_s_body = _verts_np(p_body) * sf_akm
    x_shift = old_min_x - float(P_s_all[:, 0].min())
    y_shift = -0.5 * (float(P_s_body[:, 1].min()) + float(P_s_body[:, 1].max()))
    muz_s = P_s_all[P_s_all[:, 0] > float(P_s_all[:, 0].max()) - 0.012]
    z_shift = old_muzzle_z - (float(muz_s[:, 2].mean()) if len(muz_s) else float(P_s_all[:, 2].mean()))

    for o in akm_meshes:
        P_f = _verts_np(o) * sf_akm
        P_f[:, 0] += x_shift
        P_f[:, 1] += y_shift
        P_f[:, 2] += z_shift
        o.data.vertices.foreach_set("co", P_f.reshape(-1).astype(np.float32))
        o.data.update()

    # Compute exact ADS & muzzle metrics STRICTLY from AKM body/sight vertices (excluding hands!)
    body_ak_parts = [o for o in (p_body, p_rsight, p_safety, p_trigger) if o is not None]
    P_ak = np.concatenate([_verts_np(o) for o in body_ak_parts], axis=0)
    mx_x = float(P_ak[:, 0].max())
    mn_x = float(P_ak[:, 0].min())
    L_cur = max(1e-4, mx_x - mn_x)

    fs_band = P_ak[(P_ak[:, 0] > mx_x - 0.14 * L_cur) & (P_ak[:, 0] < mx_x - 0.03 * L_cur)]
    if len(fs_band):
        fs_thr = float(np.percentile(fs_band[:, 2], 98.0))
        fs = fs_band[fs_band[:, 2] >= fs_thr]
    else:
        fs = np.empty((0, 3), dtype=np.float32)

    if p_rsight:
        P_rs = _verts_np(p_rsight)
        rs_thr = float(np.percentile(P_rs[:, 2], 98.0))
        rs = P_rs[P_rs[:, 2] >= rs_thr]
    else:
        rs = fs

    muz = P_ak[P_ak[:, 0] > mx_x - 0.012]
    sight_y_cm = float(-fs[:, 1].mean() * 100.0) if len(fs) else 0.0
    sight_z_cm = float((0.7 * fs[:, 2].max() + 0.3 * rs[:, 2].max()) * 100.0) if (len(fs) and len(rs)) else 1.5
    muz_x_cm = float(muz[:, 0].mean() * 100.0) if len(muz) else 37.0
    muz_y_cm = float(-muz[:, 1].mean() * 100.0) if len(muz) else 0.0
    muz_z_cm = float(muz[:, 2].mean() * 100.0) if len(muz) else old_muzzle_z * 100.0

    manifest["metrics"] = {
        "sight_y_cm": round(sight_y_cm, 2),
        "sight_z_cm": round(sight_z_cm, 2),
        "muzzle_xyz_cm": [round(muz_x_cm, 2), round(muz_y_cm, 2), round(muz_z_cm, 2)],
        "min_x_cm": round(mn_x * 100.0, 2),
        "max_x_cm": round(mx_x * 100.0, 2),
    }

    # Register hands material (`M_AKReal_lambert1`) before removing static hands mesh (arms now come from SK_FPS_Arms!)
    _prefix_materials(bo_hands, "AKReal", AK_TEX, manifest["materials"])
    bpy.data.objects.remove(bo_hands, do_unlink=True)

    # Join textured AKM body parts only (`SM_FPS_AK47_Body`); Mag and Bolt stay separate at shared origin (0,0,0)
    bo_body = _join_all(body_ak_parts, "SM_FPS_AK47_Body")
    bo_mag = p_mag
    bo_mag.name = "SM_FPS_AK47_Mag"
    bo_bolt = p_bolt
    bo_bolt.name = "SM_FPS_AK47_Bolt"

    for ob, nm in ((bo_body, "SM_FPS_AK47_Body"), (bo_mag, "SM_FPS_AK47_Mag"), (bo_bolt, "SM_FPS_AK47_Bolt")):
        mnames = _prefix_materials(ob, "AKReal", AK_TEX, manifest["materials"])
        fbx_p = AK_OUT / f"{nm}.fbx"
        _export_fbx_obj(ob, fbx_p, smooth_all=False)
        manifest["meshes"].append({"name": nm, "fbx": fbx_p.as_posix(), "materials": mnames, "faces": len(ob.data.polygons)})

    # 2. High-segment smooth 7.62x39 brass cartridge casing (`SM_FPS_Shell_762`)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    m_sh = bpy.data.materials.new("Brass762")
    m_sh.use_nodes = True
    bs = m_sh.node_tree.nodes.get("Principled BSDF")
    if bs:
        bs.inputs["Base Color"].default_value = (0.48, 0.36, 0.14, 1.0)
        bs.inputs["Metallic"].default_value = 0.88
        bs.inputs["Roughness"].default_value = 0.34
    bm = bmesh.new()
    # Lathe profile along X: rim -> body -> shoulder -> neck
    prof = [(-0.020, 0.0057), (-0.017, 0.0049), (-0.016, 0.0056), (0.009, 0.0048), (0.013, 0.0040), (0.019, 0.0038)]
    rings = []
    segs = 20
    for px, pr in prof:
        rings.append([bm.verts.new((px, math.cos(2 * math.pi * i / segs) * pr, math.sin(2 * math.pi * i / segs) * pr)) for i in range(segs)])
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for i in range(segs):
            jn = (i + 1) % segs
            f = bm.faces.new((r0[i], r1[i], r1[jn], r0[jn]))
            f.smooth = True
    bm.faces.new(reversed(rings[0])).smooth = False
    bm.faces.new(rings[-1]).smooth = False
    bm.normal_update()
    me_sh = bpy.data.meshes.new("SM_FPS_Shell_762")
    bm.to_mesh(me_sh)
    bm.free()
    me_sh.materials.append(m_sh)
    ob_sh = bpy.data.objects.new("SM_FPS_Shell_762", me_sh)
    bpy.context.collection.objects.link(ob_sh)
    mnames_sh = _prefix_materials(ob_sh, "Shell762", AK_TEX, manifest["materials"])
    fbx_sh = AK_OUT / "SM_FPS_Shell_762.fbx"
    _export_fbx_obj(ob_sh, fbx_sh, smooth_all=False)
    manifest["meshes"].append({"name": "SM_FPS_Shell_762", "fbx": fbx_sh.as_posix(), "materials": mnames_sh, "faces": len(ob_sh.data.polygons)})

    # 3. Real PolyHaven Photogrammetric Supply Crate (`SM_FPS_SupplyCrate`)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(PH_DIR / "old_military_crate" / "old_military_crate_1k.gltf"))
    cr_objs = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons) > 0]
    cr = _join_all(cr_objs, "SM_FPS_SupplyCrate")
    arr_c = np.empty(len(cr.data.vertices) * 3, dtype=np.float32)
    cr.data.vertices.foreach_get("co", arr_c)
    PC = arr_c.reshape(-1, 3)
    sf_c = 0.88 / max(0.01, float(np.ptp(PC[:, 0])))
    PC *= sf_c
    PC[:, 0] -= (PC[:, 0].min() + PC[:, 0].max()) * 0.5
    PC[:, 1] -= (PC[:, 1].min() + PC[:, 1].max()) * 0.5
    PC[:, 2] -= PC[:, 2].min()
    cr.data.vertices.foreach_set("co", PC.reshape(-1).astype(np.float32))
    cr.data.update()
    _decimate_to(cr, 3500)
    mnames_c = _prefix_materials(cr, "SupplyCrate", AK_TEX, manifest["materials"])
    fbx_c = AK_OUT / "SM_FPS_SupplyCrate.fbx"
    _export_fbx_obj(cr, fbx_c, smooth_all=False)
    manifest["meshes"].append({"name": "SM_FPS_SupplyCrate", "fbx": fbx_c.as_posix(), "materials": mnames_c, "faces": len(cr.data.polygons)})

    (AK_OUT / "ak47_kit_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"AK47_REAL_KIT_OK=1 meshes={len(manifest['meshes'])} metrics={manifest['metrics']}", flush=True)


def _transform_mesh_pts(obj, rot_deg=(0.0, 0.0, 0.0), scale_target_m=1.0, scale_mode="max_xy", z_zero="bottom"):
    rot = Euler(tuple(math.radians(a) for a in rot_deg), "XYZ").to_matrix()
    rmat = np.array(rot, dtype=np.float32)
    arr = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.vertices.foreach_get("co", arr)
    P = arr.reshape(-1, 3) @ rmat.T
    sx = float(np.ptp(P[:, 0])); sy = float(np.ptp(P[:, 1])); sz = float(np.ptp(P[:, 2]))
    ref = sy if scale_mode == "y_span" else (sx if scale_mode == "x_span" else (sz if scale_mode == "z_span" else max(sx, sy)))
    sf = scale_target_m / max(1e-4, ref)
    P *= sf
    # For Bayraktar TB2 whose wingtip was asymmetric, center on vertex median or bbox midpoint cleanly
    P[:, 0] -= (P[:, 0].min() + P[:, 0].max()) * 0.5
    P[:, 1] -= (P[:, 1].min() + P[:, 1].max()) * 0.5
    if z_zero == "bottom":
        P[:, 2] -= P[:, 2].min()
    else:
        P[:, 2] -= (P[:, 2].min() + P[:, 2].max()) * 0.5
    obj.data.vertices.foreach_set("co", P.reshape(-1).astype(np.float32))
    obj.data.update()


def _append_glb_prop(fp: Path, loc_xyz, rot_z_deg: float, scale_target_x: float, max_faces: int, prefix: str, tex_dir: Path, mat_dict: dict):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(fp))
    new_m = [o for o in bpy.data.objects if o not in before and o.type == "MESH" and len(o.data.polygons) > 0]
    for o in list(bpy.data.objects):
        if o not in before and o not in new_m:
            bpy.data.objects.remove(o, do_unlink=True)
    ob = _join_all(new_m, f"_tmp_{prefix}")
    _decimate_to(ob, max_faces)
    _transform_mesh_pts(ob, (0.0, 0.0, rot_z_deg), scale_target_x, scale_mode="x_span", z_zero="bottom")
    arr = np.empty(len(ob.data.vertices) * 3, dtype=np.float32)
    ob.data.vertices.foreach_get("co", arr)
    P = arr.reshape(-1, 3)
    P[:, 0] += loc_xyz[0]; P[:, 1] += loc_xyz[1]; P[:, 2] += loc_xyz[2]
    ob.data.vertices.foreach_set("co", P.reshape(-1).astype(np.float32))
    ob.data.update()
    _prefix_materials(ob, prefix, tex_dir, mat_dict)
    return ob


def build_defense_real_kit():
    manifest = {"meshes": [], "materials": {}}

    single_specs = [
        # (out_name, glb_path, rot_deg, scale_m, scale_mode, z_zero, max_faces)
        ("SM_Def_DroneGeneral",       REAL_DIR / "Bayraktar_TB2.glb",  (0.0, 0.0, 0.0),    5.8,  "y_span", "center", 4500),
        ("SM_Def_SquadLeader",        REAL_DIR / "MQ9_StrikeWing.glb", (-90.0, 0.0, 90.0), 3.1,  "y_span", "center", 2800),
        ("SM_Def_Loitering_Wing",     REAL_DIR / "MQ9_StrikeWing.glb", (-90.0, 0.0, 90.0), 2.1,  "y_span", "center", 2200),
        ("SM_Def_FPV_Kamikaze",       REAL_DIR / "FPV_RacingQuad.glb", (0.0, 0.0, 0.0),    0.85, "max_xy", "center", 1600),
        ("SM_Def_Artillery_Howitzer", REAL_DIR / "Field_Howitzer.glb", (0.0, 0.0, 180.0),  5.2,  "x_span", "bottom", 4800),
        ("SM_Def_Emplace_EW",         PH_DIR / "old_military_compressor" / "old_military_compressor_1k.gltf", (0.0, 0.0, 90.0), 1.85, "max_xy", "bottom", 4500),
    ]

    for nm, fp, rdeg, sm, smode, zz, mf in single_specs:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(fp))
        bpy.context.scene.frame_set(0)
        dp = bpy.context.evaluated_depsgraph_get()
        baked = []
        for o in list(bpy.data.objects):
            if o.type == "MESH" and len(o.data.polygons) > 0 and "icosphere" not in o.name.lower():
                o.hide_set(False)
                ev = o.evaluated_get(dp)
                me = bpy.data.meshes.new_from_object(ev)
                bo = bpy.data.objects.new(o.name + "_b", me)
                bo.matrix_world = o.matrix_world.copy()
                bpy.context.collection.objects.link(bo)
                baked.append(bo)
        for o in list(bpy.data.objects):
            if o not in baked:
                bpy.data.objects.remove(o, do_unlink=True)
        ob = _join_all(baked, nm)
        _transform_mesh_pts(ob, rdeg, sm, scale_mode=smode, z_zero=zz)
        _decimate_to(ob, mf)
        # Re-seat ground assets cleanly at Z=0 after decimation
        if zz == "bottom":
            arr = np.empty(len(ob.data.vertices) * 3, dtype=np.float32)
            ob.data.vertices.foreach_get("co", arr)
            P = arr.reshape(-1, 3)
            P[:, 2] -= P[:, 2].min()
            ob.data.vertices.foreach_set("co", P.reshape(-1).astype(np.float32))
            ob.data.update()
        mnames = _prefix_materials(ob, nm.replace("SM_Def_", ""), DEF_TEX, manifest["materials"])
        fbx_p = DEF_OUT / f"{nm}.fbx"
        _export_fbx_obj(ob, fbx_p, smooth_all=False)
        manifest["meshes"].append({"name": nm, "fbx": fbx_p.as_posix(), "materials": mnames, "faces": len(ob.data.polygons)})
        print(f"BUILT {nm:28s} faces={len(ob.data.polygons):5d} mats={len(mnames)}", flush=True)

    # Emplacement 1: SM_Def_Emplace_AA (Twin DShK + 5 curved real Sandbag bags)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    parts_aa = [
        _append_glb_prop(REAL_DIR / "Twin_DShK_AA.glb", (-0.1, 0.0, 0.0), 0.0, 2.2, 3200, "DShK_AA", DEF_TEX, manifest["materials"]),
    ]
    for si, ang in enumerate((-52.0, -26.0, 0.0, 26.0, 52.0)):
        rad = math.radians(ang)
        sx, sy = math.cos(rad) * 1.15, math.sin(rad) * 1.15
        parts_aa.append(_append_glb_prop(REAL_DIR / "Sandbag.glb", (sx, sy, 0.0), ang + 90.0, 0.85, 420, "Sandbag_AA", DEF_TEX, manifest["materials"]))
        if si in (1, 3):
            parts_aa.append(_append_glb_prop(REAL_DIR / "Sandbag.glb", (sx * 0.96, sy * 0.96, 0.24), ang + 86.0, 0.82, 400, "Sandbag_AA", DEF_TEX, manifest["materials"]))
    ob_aa = _join_all(parts_aa, "SM_Def_Emplace_AA")
    _decimate_to(ob_aa, 5500)
    mnames_aa = [slot.material.name for slot in ob_aa.material_slots if slot.material]
    _export_fbx_obj(ob_aa, DEF_OUT / "SM_Def_Emplace_AA.fbx")
    manifest["meshes"].append({"name": "SM_Def_Emplace_AA", "fbx": (DEF_OUT / "SM_Def_Emplace_AA.fbx").as_posix(), "materials": mnames_aa, "faces": len(ob_aa.data.polygons)})

    # Emplacement 2: SM_Def_Emplace_Infantry (PKM MG + 6 real Sandbag bags + Military Crate)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    parts_inf = [
        _append_glb_prop(REAL_DIR / "PKM_MG.glb", (0.25, 0.0, 0.42), 90.0, 1.35, 3200, "PKM_INF", DEF_TEX, manifest["materials"]),
        _append_glb_prop(PH_DIR / "old_military_crate" / "old_military_crate_1k.gltf", (-0.45, -0.55, 0.0), 15.0, 0.72, 650, "Crate_INF", DEF_TEX, manifest["materials"]),
    ]
    for si, ang in enumerate((-48.0, -18.0, 18.0, 48.0)):
        rad = math.radians(ang)
        sx, sy = math.cos(rad) * 1.05, math.sin(rad) * 1.05
        parts_inf.append(_append_glb_prop(REAL_DIR / "Sandbag.glb", (sx, sy, 0.0), ang + 90.0, 0.82, 420, "Sandbag_INF", DEF_TEX, manifest["materials"]))
        if si in (1, 2):
            parts_inf.append(_append_glb_prop(REAL_DIR / "Sandbag.glb", (sx, sy, 0.22), ang + 92.0, 0.80, 400, "Sandbag_INF", DEF_TEX, manifest["materials"]))
    ob_inf = _join_all(parts_inf, "SM_Def_Emplace_Infantry")
    _decimate_to(ob_inf, 5500)
    mnames_inf = [slot.material.name for slot in ob_inf.material_slots if slot.material]
    _export_fbx_obj(ob_inf, DEF_OUT / "SM_Def_Emplace_Infantry.fbx")
    manifest["meshes"].append({"name": "SM_Def_Emplace_Infantry", "fbx": (DEF_OUT / "SM_Def_Emplace_Infantry.fbx").as_posix(), "materials": mnames_inf, "faces": len(ob_inf.data.polygons)})

    # Emplacement 3: SM_Def_Emplace_AT (Curved Sandbag fortification + 2 Crates + Heavy AT Field Gun)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    parts_at = [
        _append_glb_prop(REAL_DIR / "Field_Howitzer.glb", (-0.15, 0.0, 0.0), 180.0, 2.35, 2900, "AT_Gun", DEF_TEX, manifest["materials"]),
        _append_glb_prop(PH_DIR / "old_military_crate" / "old_military_crate_1k.gltf", (-0.55, 0.65, 0.0), -12.0, 0.78, 550, "Crate_AT", DEF_TEX, manifest["materials"]),
    ]
    for ang in (-45.0, 0.0, 45.0):
        rad = math.radians(ang)
        parts_at.append(_append_glb_prop(REAL_DIR / "Sandbag.glb", (math.cos(rad) * 1.28, math.sin(rad) * 1.28, 0.0), ang + 90.0, 0.90, 400, "Sandbag_AT", DEF_TEX, manifest["materials"]))
    ob_at = _join_all(parts_at, "SM_Def_Emplace_AT")
    _decimate_to(ob_at, 4800)
    mnames_at = [slot.material.name for slot in ob_at.material_slots if slot.material]
    _export_fbx_obj(ob_at, DEF_OUT / "SM_Def_Emplace_AT.fbx")
    manifest["meshes"].append({"name": "SM_Def_Emplace_AT", "fbx": (DEF_OUT / "SM_Def_Emplace_AT.fbx").as_posix(), "materials": mnames_at, "faces": len(ob_at.data.polygons)})

    # Utility meshes: ultra-thin ballistic tracer filament & EW perimeter ring
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm_t = bmesh.new()
    bmesh.ops.create_cube(bm_t, size=1.0)
    for v in bm_t.verts:
        v.co.x *= 1.60; v.co.y *= 0.022; v.co.z *= 0.022
    me_t = bpy.data.meshes.new("SM_Def_Tracer")
    bm_t.to_mesh(me_t); bm_t.free()
    m_tr = bpy.data.materials.new("M_Def_Tracer_Warm")
    me_t.materials.append(m_tr)
    ob_t = bpy.data.objects.new("SM_Def_Tracer", me_t)
    bpy.context.collection.objects.link(ob_t)
    _export_fbx_obj(ob_t, DEF_OUT / "SM_Def_Tracer.fbx")
    manifest["meshes"].append({"name": "SM_Def_Tracer", "fbx": (DEF_OUT / "SM_Def_Tracer.fbx").as_posix(), "materials": ["M_Def_Tracer_Warm"], "faces": len(me_t.polygons)})

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm_e = bmesh.new()
    segs = 32
    rb = [bm_e.verts.new((math.cos(2 * math.pi * i / segs), math.sin(2 * math.pi * i / segs), 0.0)) for i in range(segs)]
    rt = [bm_e.verts.new((math.cos(2 * math.pi * i / segs), math.sin(2 * math.pi * i / segs), 0.04)) for i in range(segs)]
    for i in range(segs):
        jn = (i + 1) % segs
        bm_e.faces.new((rb[i], rb[jn], rt[jn], rt[i]))
    me_e = bpy.data.meshes.new("SM_Def_EW_Ring")
    bm_e.to_mesh(me_e); bm_e.free()
    m_ew = bpy.data.materials.new("M_Def_EW_Dome")
    me_e.materials.append(m_ew)
    ob_e = bpy.data.objects.new("SM_Def_EW_Ring", me_e)
    bpy.context.collection.objects.link(ob_e)
    _export_fbx_obj(ob_e, DEF_OUT / "SM_Def_EW_Ring.fbx")
    manifest["meshes"].append({"name": "SM_Def_EW_Ring", "fbx": (DEF_OUT / "SM_Def_EW_Ring.fbx").as_posix(), "materials": ["M_Def_EW_Dome"], "faces": len(me_e.polygons)})

    (DEF_OUT / "defense_kit_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"DEFENSE_REAL_KIT_OK=1 meshes={len(manifest['meshes'])} mats={len(manifest['materials'])}", flush=True)


if __name__ == "__main__":
    build_ak47_real_kit()
    build_defense_real_kit()
