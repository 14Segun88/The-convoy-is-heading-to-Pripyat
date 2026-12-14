# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 Builder for Heavy VTOL Twin-Boom Mothership Carrier UAV (`SM_Def_Mothership_Carrier`):
  - Uses open-source `Bayraktar_TB2.glb` fuselage & twin-boom wing airframe scaled to 5.40 m wingspan.
  - Adds 4 heavy VTOL quad-plane lift booms + coaxial brushless lift rotors + rotor guards (for stationary hover).
  - Adds ventral EO/IR FLIR turret ball + twin 5.8 GHz / C2 swarm repeater antennas.
  - Adds 2 x 6 under-wing tubular electromagnetic FPV release racks (12 exact hardpoints) matching
    `MOTHERSHIP_HARDPOINTS_CM` in `recon_fpv_kamikaze.py`.
  - Exports `D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/defense_kit/SM_Def_Mothership_Carrier.fbx`
    and `mothership_manifest.json`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
import numpy as np

REAL_DIR = Path(r"D:\AirSim_UE4\Assets\Objaverse\defense_real")
DEF_OUT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\defense_kit")
DEF_TEX = DEF_OUT / "textures"
DEF_OUT.mkdir(parents=True, exist_ok=True)
DEF_TEX.mkdir(parents=True, exist_ok=True)

# Exact 12 hardpoints in UE4 cm (+X forward, +Y right, +Z up).
# In Blender (+X forward, -Y right -> UE4 +Y, +Z up): xb = hx*0.01, yb = -hy*0.01, zb = hz*0.01
MOTHERSHIP_HARDPOINTS_CM = [
    ( 34.0, -212.0, -30.0),  # 0: Front-Left Outer
    ( 34.0,  212.0, -30.0),  # 1: Front-Right Outer
    ( 34.0, -152.0, -30.0),  # 2: Front-Left Mid
    ( 34.0,  152.0, -30.0),  # 3: Front-Right Mid
    ( 34.0,  -92.0, -30.0),  # 4: Front-Left Inner
    ( 34.0,   92.0, -30.0),  # 5: Front-Right Inner
    (-38.0, -212.0, -30.0),  # 6: Rear-Left Outer
    (-38.0,  212.0, -30.0),  # 7: Rear-Right Outer
    (-38.0, -152.0, -30.0),  # 8: Rear-Left Mid
    (-38.0,  152.0, -30.0),  # 9: Rear-Right Mid
    (-38.0,  -92.0, -30.0),  # 10: Rear-Left Inner
    (-38.0,   92.0, -30.0),  # 11: Rear-Right Inner
]


def _clean(s: str) -> str:
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Asset"


def _save_blender_image(img, tex_dir: Path, prefix: str):
    if img is None:
        return None
    if img.packed_file is not None:
        raw = bytes(img.packed_file.data)
        ext = ".jpg" if raw[:3] == b"\xff\xd8\xff" else ".png"
        dst = tex_dir / f"{prefix}_{_clean(img.name)}{ext}"
        if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n":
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
    info = {"diff": None, "nor_gl": None, "arm": None, "base_rgba": [0.35, 0.37, 0.34, 1.0], "roughness": 0.62, "metallic": 0.22}
    if not mat:
        return info
    if not mat.use_nodes or not mat.node_tree:
        info["base_rgba"] = [float(x) for x in list(mat.diffuse_color)]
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


def _decimate_to(obj, max_faces: int):
    fc = len(obj.data.polygons)
    if fc > max_faces and fc > 100:
        mod = obj.modifiers.new(name="Dec", type="DECIMATE")
        mod.ratio = max(0.06, float(max_faces) / float(fc))
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=mod.name)


def _prefix_materials(obj, prefix: str, tex_dir: Path, mat_dict: dict) -> list[str]:
    mnames = []
    for slot in obj.material_slots:
        if slot.material:
            raw_nm = slot.material.name
            if raw_nm.startswith("M_Mothership_"):
                mc = _clean(raw_nm)[:48]
            else:
                mc = _clean(f"M_{prefix}_{raw_nm}")[:48]
            slot.material.name = mc
            if mc not in mat_dict:
                mat_dict[mc] = _extract_mat(slot.material, tex_dir, prefix)
            mnames.append(mc)
    return mnames


def _make_pbr_mat(name: str, rgba, roughness: float, metallic: float):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (rgba[0], rgba[1], rgba[2], 1.0)
        bsdf.inputs["Roughness"].default_value = float(roughness)
        bsdf.inputs["Metallic"].default_value = float(metallic)
    return mat


def _bm_add_cyl_between(bm, p0, p1, r0: float, r1: float, segs: int = 10, mat_idx: int = 0):
    v0 = Vector(p0)
    v1 = Vector(p1)
    dv = v1 - v0
    length = dv.length
    if length < 1e-4:
        return
    z_ax = dv.normalized()
    ref = Vector((0.0, 0.0, 1.0)) if abs(z_ax.z) < 0.92 else Vector((1.0, 0.0, 0.0))
    x_ax = ref.cross(z_ax).normalized()
    y_ax = z_ax.cross(x_ax).normalized()

    ring0 = []
    ring1 = []
    for i in range(segs):
        ang = 2.0 * math.pi * float(i) / float(segs)
        ca, sa = math.cos(ang), math.sin(ang)
        off0 = (x_ax * ca + y_ax * sa) * r0
        off1 = (x_ax * ca + y_ax * sa) * r1
        ring0.append(bm.verts.new(v0 + off0))
        ring1.append(bm.verts.new(v1 + off1))

    for i in range(segs):
        ni = (i + 1) % segs
        f = bm.faces.new((ring0[i], ring0[ni], ring1[ni], ring1[i]))
        f.material_index = mat_idx
        f.smooth = True
    f0 = bm.faces.new(list(reversed(ring0)))
    f0.material_index = mat_idx
    f1 = bm.faces.new(ring1)
    f1.material_index = mat_idx


def _bm_add_box(bm, center, half_xyz, mat_idx: int = 0, rot_euler=(0.0, 0.0, 0.0)):
    rot_m = Euler(rot_euler, "XYZ").to_matrix().to_4x4()
    trn_m = Matrix.Translation(Vector(center))
    scl_m = Matrix.Diagonal((half_xyz[0] * 2.0, half_xyz[1] * 2.0, half_xyz[2] * 2.0, 1.0))
    res = bmesh.ops.create_cube(bm, size=1.0, matrix=trn_m @ rot_m @ scl_m)
    verts = res["verts"]
    for f in bm.faces:
        if all(v in verts for v in f.verts):
            f.material_index = mat_idx
            f.smooth = False


def _bm_add_rotor_ring(bm, center_xyz, radius: float, tube_r: float = 0.013, segs: int = 18, mat_idx: int = 0):
    cx, cy, cz = center_xyz
    for i in range(segs):
        a0 = 2.0 * math.pi * float(i) / float(segs)
        a1 = 2.0 * math.pi * float(i + 1) / float(segs)
        p0 = (cx + math.cos(a0) * radius, cy + math.sin(a0) * radius, cz)
        p1 = (cx + math.cos(a1) * radius, cy + math.sin(a1) * radius, cz)
        _bm_add_cyl_between(bm, p0, p1, tube_r, tube_r, segs=6, mat_idx=mat_idx)


def build_mothership_carrier():
    manifest = {
        "meshes": [],
        "materials": {},
        "hardpoints_cm": [list(hp) for hp in MOTHERSHIP_HARDPOINTS_CM],
    }

    bpy.ops.wm.read_factory_settings(use_empty=True)
    tb2_path = REAL_DIR / "Bayraktar_TB2.glb"
    if not tb2_path.exists():
        raise FileNotFoundError(f"Missing {tb2_path}")

    bpy.ops.import_scene.gltf(filepath=str(tb2_path))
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

    airframe = _join_all(baked, "Airframe_TB2")

    arr = np.empty(len(airframe.data.vertices) * 3, dtype=np.float32)
    airframe.data.vertices.foreach_get("co", arr)
    P = arr.reshape(-1, 3)

    # Scale wingspan (Y) cleanly to 5.40 m and center around wing root
    sy = float(np.ptp(P[:, 1]))
    sf = 5.40 / max(1e-4, sy)
    P *= sf
    P[:, 0] -= (P[:, 0].min() + P[:, 0].max()) * 0.5
    P[:, 1] -= (P[:, 1].min() + P[:, 1].max()) * 0.5
    P[:, 2] -= (P[:, 2].min() + P[:, 2].max()) * 0.5

    # Verify nose orientation (+X vs -X): nose pod has narrow |Y|, twin-boom tail is wider in |Y|
    x_min, x_max = float(P[:, 0].min()), float(P[:, 0].max())
    front_y = np.abs(P[P[:, 0] > (x_max - 0.55), 1])
    rear_y = np.abs(P[P[:, 0] < (x_min + 0.55), 1])
    front_spread = float(np.percentile(front_y, 90)) if len(front_y) > 0 else 0.0
    rear_spread = float(np.percentile(rear_y, 90)) if len(rear_y) > 0 else 0.0
    flipped_180 = False
    if front_spread > rear_spread + 0.12:
        P[:, 0] = -P[:, 0]
        P[:, 1] = -P[:, 1]
        flipped_180 = True

    # Raise airframe slightly so wing underside sits cleanly at Z ~= -0.02..0.0 m
    z_wing_band = P[np.abs(P[:, 1]) > 0.75, 2]
    if len(z_wing_band) > 0:
        z_shift = -float(np.median(z_wing_band)) + 0.02
        P[:, 2] += z_shift

    airframe.data.vertices.foreach_set("co", P.reshape(-1).astype(np.float32))
    airframe.data.update()
    _decimate_to(airframe, 2800)

    print(
        f"AIRFRAME TB2 bounds X=[{P[:,0].min():.2f},{P[:,0].max():.2f}] "
        f"Y=[{P[:,1].min():.2f},{P[:,1].max():.2f}] Z=[{P[:,2].min():.2f},{P[:,2].max():.2f}] "
        f"flipped180={flipped_180} faces={len(airframe.data.polygons)}",
        flush=True,
    )

    # Create carrier hardware mesh in Blender meters (+X nose, -Y right, +Z up)
    m_rack = _make_pbr_mat("M_Mothership_RackGunmetal", (0.14, 0.15, 0.16, 1.0), 0.42, 0.78)
    m_carbon = _make_pbr_mat("M_Mothership_CarbonVTOL", (0.09, 0.10, 0.11, 1.0), 0.34, 0.25)
    m_flir = _make_pbr_mat("M_Mothership_FLIROptics", (0.04, 0.07, 0.09, 1.0), 0.14, 0.85)
    m_accent = _make_pbr_mat("M_Mothership_RotorTip", (0.72, 0.54, 0.18, 1.0), 0.45, 0.20)

    bm = bmesh.new()
    MAT_RACK = 0
    MAT_CARBON = 1
    MAT_FLIR = 2
    MAT_TIP = 3

    # 1) 4 Heavy VTOL Quad-Plane Lift Booms + Brushless Motors + Twin Rotor Blades + Guard Rings
    vtol_y = 1.26
    for sy_sign in (-1.0, 1.0):
        yb = sy_sign * vtol_y
        _bm_add_cyl_between(bm, (-0.98, yb, 0.08), (1.00, yb, 0.08), 0.032, 0.032, segs=10, mat_idx=MAT_CARBON)
        # Brace struts down to wing spar
        _bm_add_cyl_between(bm, (-0.18, yb, 0.08), (-0.06, yb, -0.02), 0.022, 0.022, segs=8, mat_idx=MAT_RACK)
        _bm_add_cyl_between(bm, (0.20, yb, 0.08), (0.08, yb, -0.02), 0.022, 0.022, segs=8, mat_idx=MAT_RACK)

        for rx in (-0.94, 0.96):
            # Brushless motor pod + shaft
            _bm_add_cyl_between(bm, (rx, yb, 0.06), (rx, yb, 0.16), 0.058, 0.052, segs=12, mat_idx=MAT_RACK)
            _bm_add_cyl_between(bm, (rx, yb, 0.16), (rx, yb, 0.21), 0.024, 0.020, segs=10, mat_idx=MAT_CARBON)
            # Protective rotor shroud ring
            _bm_add_rotor_ring(bm, (rx, yb, 0.19), radius=0.41, tube_r=0.012, segs=18, mat_idx=MAT_CARBON)
            # Spokes from motor pod to shroud ring
            for sa in (0.0, math.pi * 0.5, math.pi, math.pi * 1.5):
                _bm_add_cyl_between(
                    bm,
                    (rx, yb, 0.13),
                    (rx + math.cos(sa) * 0.40, yb + math.sin(sa) * 0.40, 0.185),
                    0.009, 0.009, segs=6, mat_idx=MAT_RACK,
                )
            # 2 crossed rotor blades (~0.76 m diameter)
            blade_ang = 0.42 if (rx > 0) else -0.42
            _bm_add_box(bm, (rx, yb, 0.195), (0.37, 0.024, 0.005), mat_idx=MAT_CARBON, rot_euler=(0.06, 0.0, blade_ang))
            _bm_add_box(bm, (rx, yb, 0.195), (0.024, 0.37, 0.005), mat_idx=MAT_CARBON, rot_euler=(0.0, -0.06, blade_ang))
            # Wingtip/rotor safety tip markers
            for tdir in (-1.0, 1.0):
                tx_b = rx + math.cos(blade_ang) * 0.35 * tdir
                ty_b = yb + math.sin(blade_ang) * 0.35 * tdir
                _bm_add_box(bm, (tx_b, ty_b, 0.196), (0.032, 0.022, 0.006), mat_idx=MAT_TIP, rot_euler=(0.0, 0.0, blade_ang))

    # 2) Ventral EO/IR FLIR Turret Ball + C2 Swarm Repeater Antennas
    _bm_add_cyl_between(bm, (0.88, 0.0, -0.06), (0.88, 0.0, -0.18), 0.065, 0.085, segs=12, mat_idx=MAT_RACK)
    res_sph = bmesh.ops.create_uvsphere(
        bm,
        u_segments=14,
        v_segments=10,
        radius=0.125,
        matrix=Matrix.Translation(Vector((0.88, 0.0, -0.24))),
    )
    for v in res_sph["verts"]:
        for f in v.link_faces:
            f.material_index = MAT_CARBON
            f.smooth = True
    # Forward-downward optical lens housing
    _bm_add_cyl_between(bm, (0.94, 0.0, -0.26), (1.01, 0.0, -0.29), 0.058, 0.048, segs=12, mat_idx=MAT_FLIR)
    # Twin C2 5.8 GHz repeater dipole antennas under belly
    for ay in (-0.20, 0.20):
        _bm_add_cyl_between(bm, (0.48, ay, -0.06), (0.44, ay, -0.34), 0.014, 0.007, segs=6, mat_idx=MAT_CARBON)

    # 3) 2 x 6 Under-Wing Tubular Electromagnetic FPV Release Racks (matching MOTHERSHIP_HARDPOINTS_CM)
    # Note YB_Blender = -HY_UE4 * 0.01
    for wing_sign in (-1.0, 1.0):
        y_list = [wing_sign * d for d in (0.92, 1.52, 2.12)]
        y_min = min(y_list) - 0.10
        y_max = max(y_list) + 0.10
        # 2 transverse carrier rails (front x=+0.34m, rear x=-0.38m)
        for rx_rail in (0.34, -0.38):
            _bm_add_cyl_between(bm, (rx_rail, y_min, -0.19), (rx_rail, y_max, -0.19), 0.022, 0.022, segs=10, mat_idx=MAT_RACK)
        # 3 fore-aft wing pylons + spreader bars at |y| in (0.92, 1.52, 2.12)
        for yp in y_list:
            # Wing-root attachment pylon down to carrier rail
            _bm_add_cyl_between(bm, (0.04, yp, 0.03), (0.04, yp, -0.19), 0.026, 0.020, segs=8, mat_idx=MAT_RACK)
            _bm_add_cyl_between(bm, (-0.18, yp, 0.02), (-0.18, yp, -0.19), 0.022, 0.018, segs=8, mat_idx=MAT_RACK)
            # Fore-aft longitudinal beam connecting front & rear rail
            _bm_add_box(bm, (-0.02, yp, -0.19), (0.42, 0.026, 0.020), mat_idx=MAT_CARBON)

    # 12 electromagnetic U-clamps directly above each MOTHERSHIP_HARDPOINTS_CM docking center
    for hx_cm, hy_cm, hz_cm in MOTHERSHIP_HARDPOINTS_CM:
        xb = hx_cm * 0.01
        yb = -hy_cm * 0.01
        zb = hz_cm * 0.01
        # Vertical drop bracket + top saddle resting right above the quadrotor frame (zb + 0.05..0.11m)
        _bm_add_box(bm, (xb, yb, zb + 0.09), (0.065, 0.055, 0.022), mat_idx=MAT_RACK)
        _bm_add_cyl_between(bm, (xb, yb - 0.042, zb + 0.08), (xb, yb - 0.042, zb + 0.025), 0.010, 0.008, segs=6, mat_idx=MAT_TIP)
        _bm_add_cyl_between(bm, (xb, yb + 0.042, zb + 0.08), (xb, yb + 0.042, zb + 0.025), 0.010, 0.008, segs=6, mat_idx=MAT_TIP)

    bm.normal_update()
    me_hw = bpy.data.meshes.new("Mothership_CarrierHardware")
    bm.to_mesh(me_hw)
    bm.free()
    for m in (m_rack, m_carbon, m_flir, m_accent):
        me_hw.materials.append(m)
    ob_hw = bpy.data.objects.new("Mothership_CarrierHardware", me_hw)
    bpy.context.collection.objects.link(ob_hw)

    carrier = _join_all([airframe, ob_hw], "SM_Def_Mothership_Carrier")
    # Re-verify total faces <= 6,500
    if len(carrier.data.polygons) > 6500:
        _decimate_to(carrier, 6400)

    mnames = _prefix_materials(carrier, "Mothership", DEF_TEX, manifest["materials"])
    fbx_path = DEF_OUT / "SM_Def_Mothership_Carrier.fbx"
    bpy.ops.object.select_all(action="DESELECT")
    carrier.select_set(True)
    bpy.context.view_layer.objects.active = carrier
    bpy.ops.export_scene.fbx(
        filepath=str(fbx_path),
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

    arr2 = np.empty(len(carrier.data.vertices) * 3, dtype=np.float32)
    carrier.data.vertices.foreach_get("co", arr2)
    P2 = arr2.reshape(-1, 3)
    manifest["meshes"].append({
        "name": "SM_Def_Mothership_Carrier",
        "fbx": fbx_path.as_posix(),
        "materials": mnames,
        "faces": len(carrier.data.polygons),
        "bounds_m": {
            "x": [round(float(P2[:, 0].min()), 3), round(float(P2[:, 0].max()), 3)],
            "y": [round(float(P2[:, 1].min()), 3), round(float(P2[:, 1].max()), 3)],
            "z": [round(float(P2[:, 2].min()), 3), round(float(P2[:, 2].max()), 3)],
        },
    })
    (DEF_OUT / "mothership_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(
        f"MOTHERSHIP_BLENDER_OK=1 faces={len(carrier.data.polygons)} mats={len(mnames)} "
        f"bounds_m={manifest['meshes'][0]['bounds_m']}",
        flush=True,
    )


if __name__ == "__main__":
    build_mothership_carrier()
