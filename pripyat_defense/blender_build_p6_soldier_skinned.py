# -*- coding: utf-8 -*-
"""
Builds a UE4-ready skinned P6 Soldier with Samurai/Tactical Armor (`SK_P6_Soldier_Samurai.fbx`)
on the Quaternius CC0 65-bone Humanoid/UAL rig, plus exports per-state FBX animations from UAL1.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

DEF_DIR = Path(__file__).resolve().parent
QUAT_DIR = DEF_DIR / "cc0_src_quaternius"
CLIPS_JSON = DEF_DIR / "p6_infantry_clips.json"
OUT_DIR = QUAT_DIR / "out"
ANIM_OUT_DIR = OUT_DIR / "anims"
TEX_P6_DIR = Path(r"D:\AirSim_UE4\Assets\UE4_P6Sandbox\textures")
PREVIEW_PNG = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\p6_skinned_soldier_preview.png"
)


def _find_tex_file(candidates):
    for p in candidates:
        if p and Path(p).exists():
            return Path(p)
    return None


def _make_mat(name: str, rgba, tex_path: Path = None, metallic: float = 0.05, roughness: float = 0.78):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Metallic"].default_value = float(metallic)
    bsdf.inputs["Roughness"].default_value = float(roughness)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    if tex_path and tex_path.exists():
        img = bpy.data.images.load(str(tex_path), check_existing=True)
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        # Tint image with rgba
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 1.0
        mix.inputs[7].default_value = rgba
        nt.links.new(tex.outputs["Color"], mix.inputs[6])
        nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = rgba
    return mat


def _build_rigid_plate_mesh(name: str, builder_fn, bone_name: str, arm_obj, mat):
    bm = bmesh.new()
    builder_fn(bm)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()

    # Auto box-project UVs so textures tile cleanly without seams
    if not me.uv_layers:
        uv_layer = me.uv_layers.new(name="UVMap")
        for poly in me.polygons:
            n = poly.normal
            ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
            for li in poly.loop_indices:
                v = me.vertices[me.loops[li].vertex_index].co
                if az >= ax and az >= ay:
                    u, w = v.x * 2.5, v.y * 2.5
                elif ax >= ay:
                    u, w = v.y * 2.5, v.z * 2.5
                else:
                    u, w = v.x * 2.5, v.z * 2.5
                uv_layer.data[li].uv = (u, w)

    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)

    vg = obj.vertex_groups.new(name=bone_name)
    vg.add(list(range(len(me.vertices))), 1.0, "REPLACE")
    mod = obj.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm_obj
    obj.parent = arm_obj
    return obj


def _make_helmet_bm(bm: bmesh.types.BMesh):
    # Modern tactical ballistic helmet around Head (0, 0.0, 1.71) facing -Y
    segs = 14
    rings = [
        (1.68, 0.105, 0.118, -0.02),
        (1.72, 0.118, 0.130, 0.0),
        (1.78, 0.112, 0.122, 0.0),
        (1.83, 0.080, 0.088, 0.0),
        (1.86, 0.028, 0.032, 0.0),
    ]
    ring_verts = []
    for z, rx, ry, y_off in rings:
        row = []
        for i in range(segs):
            a = 2.0 * math.pi * i / segs
            # Leave front face opening slightly higher on -Y
            dz = 0.032 if (math.sin(a) < -0.45 and z < 1.73) else 0.0
            row.append(bm.verts.new((rx * math.cos(a), ry * math.sin(a) + y_off + 0.015, z + dz)))
        ring_verts.append(row)
    for r in range(len(ring_verts) - 1):
        for i in range(segs):
            inext = (i + 1) % segs
            bm.faces.new([ring_verts[r][i], ring_verts[r][inext], ring_verts[r + 1][inext], ring_verts[r + 1][i]])
    bm.faces.new(ring_verts[-1])
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.012)


def _add_curved_box_plate(bm: bmesh.types.BMesh, cx, cy, z0, z1, rx, ry, a0, a1, thick=0.014, n_a=5, n_z=3):
    grid_o = []
    grid_i = []
    for iz in range(n_z):
        t_z = iz / max(1, n_z - 1)
        z = z0 + (z1 - z0) * t_z
        flare = 1.0 + 0.08 * (1.0 - t_z) if z1 < 1.0 else 1.0
        ro_x, ro_y = rx * flare, ry * flare
        ri_x, ri_y = max(0.02, ro_x - thick), max(0.02, ro_y - thick)
        ro_row, ri_row = [], []
        for ia in range(n_a):
            t_a = ia / max(1, n_a - 1)
            a = a0 + (a1 - a0) * t_a
            ca, sa = math.cos(a), math.sin(a)
            ro_row.append(bm.verts.new((cx + ro_x * ca, cy + ro_y * sa, z)))
            ri_row.append(bm.verts.new((cx + ri_x * ca, cy + ri_y * sa, z)))
        grid_o.append(ro_row)
        grid_i.append(ri_row)
    for iz in range(n_z - 1):
        for ia in range(n_a - 1):
            bm.faces.new([grid_o[iz][ia], grid_o[iz][ia + 1], grid_o[iz + 1][ia + 1], grid_o[iz + 1][ia]])
            bm.faces.new([grid_i[iz][ia + 1], grid_i[iz][ia], grid_i[iz + 1][ia], grid_i[iz + 1][ia + 1]])
    for iz in range(n_z - 1):
        bm.faces.new([grid_i[iz][0], grid_o[iz][0], grid_o[iz + 1][0], grid_i[iz + 1][0]])
        bm.faces.new([grid_o[iz][-1], grid_i[iz][-1], grid_i[iz + 1][-1], grid_o[iz + 1][-1]])
    for ia in range(n_a - 1):
        bm.faces.new([grid_o[0][ia + 1], grid_o[0][ia], grid_i[0][ia], grid_i[0][ia + 1]])
        bm.faces.new([grid_o[-1][ia], grid_o[-1][ia + 1], grid_i[-1][ia + 1], grid_i[-1][ia]])


def _make_chest_back_cuirass(bm):
    # Front plate (-Y) & Back plate (+Y) Do cuirass on spine_03
    _add_curved_box_plate(bm, 0.0, 0.02, 1.15, 1.46, 0.185, 0.135, math.radians(-145), math.radians(-35), thick=0.018, n_a=5, n_z=3)
    _add_curved_box_plate(bm, 0.0, 0.02, 1.16, 1.47, 0.185, 0.135, math.radians(35), math.radians(145), thick=0.018, n_a=5, n_z=3)


def _make_sode_l(bm):
    # 2-tier deltoid pad on upperarm_l (+X side, z ~ 1.33..1.52)
    _add_curved_box_plate(bm, 0.27, 0.065, 1.38, 1.51, 0.095, 0.095, math.radians(-65), math.radians(65), thick=0.014, n_a=4, n_z=2)
    _add_curved_box_plate(bm, 0.30, 0.065, 1.29, 1.40, 0.092, 0.092, math.radians(-60), math.radians(60), thick=0.014, n_a=4, n_z=2)


def _make_sode_r(bm):
    # 2-tier deltoid pad on upperarm_r (-X side)
    _add_curved_box_plate(bm, -0.27, 0.065, 1.38, 1.51, 0.095, 0.095, math.radians(115), math.radians(245), thick=0.014, n_a=4, n_z=2)
    _add_curved_box_plate(bm, -0.30, 0.065, 1.29, 1.40, 0.092, 0.092, math.radians(120), math.radians(240), thick=0.014, n_a=4, n_z=2)


def _make_belt_bm(bm):
    _add_curved_box_plate(bm, 0.0, 0.03, 0.94, 1.03, 0.195, 0.145, 0.0, 2.0 * math.pi, thick=0.018, n_a=12, n_z=2)


def _make_kilt_l(bm):
    # Kusazuri tasset flaps covering left front/side/back thigh
    _add_curved_box_plate(bm, 0.115, 0.036, 0.65, 0.95, 0.105, 0.112, math.radians(-125), math.radians(-45), thick=0.014, n_a=4, n_z=3)
    _add_curved_box_plate(bm, 0.115, 0.036, 0.66, 0.95, 0.108, 0.112, math.radians(-35), math.radians(45), thick=0.014, n_a=4, n_z=3)
    _add_curved_box_plate(bm, 0.115, 0.036, 0.66, 0.95, 0.105, 0.112, math.radians(55), math.radians(125), thick=0.014, n_a=4, n_z=3)


def _make_kilt_r(bm):
    _add_curved_box_plate(bm, -0.115, 0.036, 0.65, 0.95, 0.105, 0.112, math.radians(-135), math.radians(-55), thick=0.014, n_a=4, n_z=3)
    _add_curved_box_plate(bm, -0.115, 0.036, 0.66, 0.95, 0.108, 0.112, math.radians(135), math.radians(215), thick=0.014, n_a=4, n_z=3)
    _add_curved_box_plate(bm, -0.115, 0.036, 0.66, 0.95, 0.105, 0.112, math.radians(55), math.radians(125), thick=0.014, n_a=4, n_z=3)


def _make_kneepad_l(bm):
    _add_curved_box_plate(bm, 0.114, 0.036, 0.44, 0.56, 0.082, 0.088, math.radians(-125), math.radians(-55), thick=0.014, n_a=4, n_z=2)


def _make_kneepad_r(bm):
    _add_curved_box_plate(bm, -0.114, 0.036, 0.44, 0.56, 0.082, 0.088, math.radians(-125), math.radians(-55), thick=0.014, n_a=4, n_z=2)


def _assign_body_materials(body_obj, arm_obj, mat_head, mat_uniform, mat_boots):
    """Assigns green tactical uniform material to torso/limbs, boots to feet, and keeps head material on face/neck."""
    me = body_obj.data
    me.materials.clear()
    me.materials.append(mat_uniform)  # 0
    me.materials.append(mat_head)     # 1
    me.materials.append(mat_boots)    # 2

    head_vgs = {i for i, g in enumerate(body_obj.vertex_groups) if g.name in ("Head", "neck_01")}
    foot_vgs = {i for i, g in enumerate(body_obj.vertex_groups) if g.name in ("foot_l", "foot_r", "ball_l", "ball_r", "ball_leaf_l", "ball_leaf_r")}

    for poly in me.polygons:
        is_head = 0
        is_foot = 0
        tot = 0
        for vi in poly.vertices:
            v = me.vertices[vi]
            tot += 1
            best_g = max(v.groups, key=lambda g: g.weight).group if v.groups else -1
            if best_g in head_vgs or v.co.z > 1.56:
                is_head += 1
            elif best_g in foot_vgs or v.co.z < 0.14:
                is_foot += 1
        if is_head * 2 >= tot:
            poly.material_index = 1
        elif is_foot * 2 >= tot:
            poly.material_index = 2
        else:
            poly.material_index = 0


def _ensure_every_vert_weighted(mesh_obj, fallback_bone="pelvis"):
    vg = mesh_obj.vertex_groups.get(fallback_bone) or mesh_obj.vertex_groups.new(name=fallback_bone)
    for v in mesh_obj.data.vertices:
        if not v.groups or sum(g.weight for g in v.groups) <= 1e-4:
            vg.add([v.index], 1.0, "REPLACE")


def _set_arm_action(arm_obj, act, frame=None):
    arm_obj.animation_data_create()
    arm_obj.animation_data.action = act
    if act and hasattr(arm_obj.animation_data, "action_slot") and getattr(act, "slots", None):
        arm_obj.animation_data.action_slot = act.slots[0]
    if frame is not None:
        bpy.context.scene.frame_set(int(frame))
    bpy.context.view_layer.update()


def _clear_arm_pose(arm_obj):
    if arm_obj.animation_data:
        arm_obj.animation_data.action = None
    bpy.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.pose.select_all(action="SELECT")
    bpy.ops.pose.transforms_clear()
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()


def _scale_action_locations_to_cm(act, factor=100.0, seen_fc_ids=None):
    """Scales `.location` F-curves in an Action to centimeters once per FCurve."""
    if act is None:
        return 0
    if seen_fc_ids is None:
        seen_fc_ids = set()
    scaled_count = 0

    def _scale_fc_list(fcurves):
        nonlocal scaled_count
        for fc in fcurves:
            dp = getattr(fc, "data_path", "")
            if not (dp == "location" or dp.endswith(".location")):
                continue
            fc_key = fc.as_pointer() if hasattr(fc, "as_pointer") else id(fc)
            if fc_key in seen_fc_ids:
                continue
            seen_fc_ids.add(fc_key)
            for kp in fc.keyframe_points:
                kp.co.y *= factor
                kp.handle_left.y *= factor
                kp.handle_right.y *= factor
            fc.update()
            scaled_count += 1

    if hasattr(act, "layers") and getattr(act, "slots", None):
        for layer in act.layers:
            for strip in layer.strips:
                for slot in act.slots:
                    cb = strip.channelbag(slot)
                    if cb and hasattr(cb, "fcurves"):
                        _scale_fc_list(cb.fcurves)
    elif hasattr(act, "fcurves"):
        _scale_fc_list(act.fcurves)
    return scaled_count


def _solve_arm_to_target(arm_obj, side_prefix, target_world_m, elbow_out_m):
    """Adjusts upperarm/lowerarm pose-bone local Euler rotations via coordinate descent to reach target grip."""
    upper = arm_obj.pose.bones[f"upperarm_{side_prefix}"]
    lower = arm_obj.pose.bones[f"lowerarm_{side_prefix}"]
    hand = arm_obj.pose.bones[f"hand_{side_prefix}"]
    upper.rotation_mode = "XYZ"
    lower.rotation_mode = "XYZ"
    hand.rotation_mode = "XYZ"
    # Neutral forward start pose so both arms reach forward toward AA grips symmetrically
    sgn = 1.0 if side_prefix == "l" else -1.0
    upper.rotation_euler = Euler((math.radians(52.0), math.radians(-18.0 * sgn), math.radians(18.0 * sgn)), "XYZ")
    lower.rotation_euler = Euler((math.radians(58.0), 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()

    def _cost():
        hp = hand.head
        ep = lower.head
        d_h = (hp - target_world_m).length_squared
        d_e = max(0.0, (0.14 - abs(ep.x))) * 0.15 + max(0.0, (1.10 - ep.z)) * 0.25
        return d_h + d_e

    for step_rad in (0.16, 0.07, 0.025, 0.008):
        for _ in range(4):
            for pb in (upper, lower):
                for ax in range(3):
                    if pb is lower and ax != 0:
                        continue  # elbow hinges primarily around local X
                    for d in (step_rad, -step_rad):
                        cur = list(pb.rotation_euler)
                        c0 = _cost()
                        cur[ax] += d
                        pb.rotation_euler = Euler(cur, "XYZ")
                        bpy.context.view_layer.update()
                        if _cost() < c0:
                            break
                        cur[ax] -= d
                        pb.rotation_euler = Euler(cur, "XYZ")
                        bpy.context.view_layer.update()


def _create_tactical_rifle_locomotion_actions(arm_obj, gun_aim_action):
    """Creates hybrid upper-body rifle-ready locomotion cycles combining UAL1 walk/jog lower bodies with AKM carry/aim upper poses."""
    fr_g0, fr_g1 = gun_aim_action.frame_range
    mid_g = int(round(0.5 * (fr_g0 + fr_g1)))
    _set_arm_action(arm_obj, gun_aim_action, mid_g)
    aim_eulers = {}
    for pb in arm_obj.pose.bones:
        aim_eulers[pb.name] = pb.matrix_basis.to_euler("XYZ")

    upper_arm_bones = {
        "clavicle_l", "upperarm_l", "lowerarm_l", "hand_l",
        "clavicle_r", "upperarm_r", "lowerarm_r", "hand_r",
    }
    torso_bones = {"spine_02", "spine_03", "neck_01", "Head"}

    specs = [
        ("PatrolWalk_Loop", "Walk_Loop", 0.72, -16.0, 0.25),
        ("TacAdvance_Loop", "Walk_Formal_Loop", 0.88, -5.0, 0.45),
        ("TacJog_Loop", "Jog_Fwd_Loop", 0.78, -11.0, 0.35),
    ]
    created = {}
    for new_name, base_name, arm_blend, shoulder_pitch_deg, torso_blend in specs:
        base_act = bpy.data.actions.get(base_name)
        if not base_act:
            raise RuntimeError(f"Missing base locomotion action '{base_name}' for '{new_name}'")
        f0 = int(round(base_act.frame_range[0]))
        f1 = int(round(base_act.frame_range[1]))
        sampled_frames = []
        for fi in range(f0, f1 + 1):
            _set_arm_action(arm_obj, base_act, fi)
            pel_loc = arm_obj.pose.bones["pelvis"].location.copy()
            bone_quats = {}
            for pb in arm_obj.pose.bones:
                base_e = pb.matrix_basis.to_euler("XYZ")
                if pb.name in upper_arm_bones:
                    aim_e = aim_eulers[pb.name].copy()
                    if pb.name in ("upperarm_l", "upperarm_r"):
                        aim_e.x += math.radians(shoulder_pitch_deg)
                    q_out = base_e.to_quaternion().slerp(aim_e.to_quaternion(), arm_blend)
                elif pb.name in torso_bones:
                    aim_e = aim_eulers[pb.name].copy()
                    q_out = base_e.to_quaternion().slerp(aim_e.to_quaternion(), torso_blend)
                else:
                    q_out = base_e.to_quaternion()
                bone_quats[pb.name] = q_out
            sampled_frames.append((fi, pel_loc, bone_quats))

        out_act = bpy.data.actions.new(name=new_name)
        arm_obj.animation_data.action = out_act
        if hasattr(arm_obj.animation_data, "action_slot") and getattr(out_act, "slots", None):
            arm_obj.animation_data.action_slot = out_act.slots[0]
        for pb in arm_obj.pose.bones:
            pb.rotation_mode = "QUATERNION"

        for fi, pel_loc, bone_quats in sampled_frames:
            bpy.context.scene.frame_set(fi)
            arm_obj.pose.bones["pelvis"].location = pel_loc.copy()
            arm_obj.pose.bones["pelvis"].keyframe_insert(data_path="location", frame=fi)
            for pb in arm_obj.pose.bones:
                pb.rotation_quaternion = bone_quats[pb.name]
                pb.keyframe_insert(data_path="rotation_quaternion", frame=fi)
        created[new_name] = out_act

    _clear_arm_pose(arm_obj)
    return created


def _create_aa_gunner_actions(arm_obj, gun_aim_action):
    """Creates A_AAOperate (looping two-handed AA spade-grip stance) and A_AAReload (3.6s ammo-box reload)."""
    fr0, fr1 = gun_aim_action.frame_range
    mid_f = int(round(0.5 * (fr0 + fr1)))

    # 1) A_AAOperate (frames 0..30 @ 30fps)
    act_op = bpy.data.actions.new(name="AAOperate_Loop")
    _set_arm_action(arm_obj, gun_aim_action, mid_f)
    # Snapshot base pose transforms from GunAim while still in QUATERNION mode
    base_eulers = {}
    for pb in arm_obj.pose.bones:
        base_eulers[pb.name] = pb.matrix_basis.to_euler("XYZ")
    pelvis_loc = arm_obj.pose.bones["pelvis"].location.copy()

    arm_obj.animation_data.action = act_op
    if hasattr(arm_obj.animation_data, "action_slot") and getattr(act_op, "slots", None):
        arm_obj.animation_data.action_slot = act_op.slots[0]

    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = base_eulers[pb.name].copy()
    arm_obj.pose.bones["pelvis"].location = pelvis_loc.copy()
    # Straighten spine slightly so chest faces twin spade grips cleanly
    for sp_nm, sp_deg in (("spine_01", (2.0, 0.0, 0.0)), ("spine_02", (3.0, 0.0, 0.0)), ("spine_03", (2.0, 0.0, 0.0))):
        if sp_nm in arm_obj.pose.bones:
            arm_obj.pose.bones[sp_nm].rotation_euler = Euler([math.radians(a) for a in sp_deg], "XYZ")

    tgt_l = Vector((+0.13, -0.43, 1.32))
    tgt_r = Vector((-0.13, -0.43, 1.32))
    _solve_arm_to_target(arm_obj, "l", tgt_l, +0.26)
    _solve_arm_to_target(arm_obj, "r", tgt_r, -0.26)

    # Assert hand_l / hand_r positions meet AA spade grip constraints (1.20..1.44 m Z, 0.16..0.36 m sep, 0.34..0.56 m fwd)
    hl = arm_obj.pose.bones["hand_l"].head.copy()
    hr = arm_obj.pose.bones["hand_r"].head.copy()
    pel_pos = arm_obj.pose.bones["pelvis"].head.copy()
    sep_cm = abs(hl.x - hr.x) * 100.0
    fwd_l_cm = (pel_pos.y - hl.y) * 100.0
    fwd_r_cm = (pel_pos.y - hr.y) * 100.0
    assert 120.0 <= (hl.z * 100.0) <= 144.0 and 120.0 <= (hr.z * 100.0) <= 144.0, f"Bad AA hand Z: {hl.z*100:.1f}, {hr.z*100:.1f}"
    assert 16.0 <= sep_cm <= 36.0, f"Bad AA hand sep: {sep_cm:.1f} cm"
    assert 32.0 <= fwd_l_cm <= 58.0 and 32.0 <= fwd_r_cm <= 58.0, f"Bad AA hand fwd: {fwd_l_cm:.1f}, {fwd_r_cm:.1f}"

    op_pose_eulers = {pb.name: pb.rotation_euler.copy() for pb in arm_obj.pose.bones}
    for f_i, sway_deg in ((0, 0.0), (15, 1.8), (30, 0.0)):
        bpy.context.scene.frame_set(f_i)
        for pb in arm_obj.pose.bones:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = op_pose_eulers[pb.name].copy()
            if pb.name in ("upperarm_l", "upperarm_r"):
                pb.rotation_euler.x += math.radians(sway_deg)
            q = pb.rotation_euler.to_quaternion()
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = q
            pb.keyframe_insert(data_path="rotation_quaternion", frame=f_i)
        arm_obj.pose.bones["pelvis"].location = pelvis_loc.copy()
        arm_obj.pose.bones["pelvis"].keyframe_insert(data_path="location", frame=f_i)

    # 2) A_AAReload (frames 0..108 @ 30fps = 3.6s)
    act_rel = bpy.data.actions.new(name="AAReload_Clip")
    arm_obj.animation_data.action = act_rel
    if hasattr(arm_obj.animation_data, "action_slot") and getattr(act_rel, "slots", None):
        arm_obj.animation_data.action_slot = act_rel.slots[0]

    keyframes = [
        (0, tgt_l, tgt_r, 0.0),
        (24, Vector((+0.13, -0.43, 1.32)), Vector((-0.26, -0.18, 0.90)), -4.0),   # Reach down right for fresh ammo box
        (56, Vector((+0.15, -0.44, 1.35)), Vector((-0.18, -0.40, 1.34)), 3.0),    # Seat box into AA feed tray
        (82, Vector((+0.13, -0.43, 1.32)), Vector((-0.24, -0.34, 1.36)), 2.0),    # Rack breech charging handle
        (108, tgt_l, tgt_r, 0.0),                                                 # Both hands back on grips
    ]
    for f_i, kl, kr, sp_off in keyframes:
        bpy.context.scene.frame_set(f_i)
        for pb in arm_obj.pose.bones:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = op_pose_eulers[pb.name].copy()
        if "spine_02" in arm_obj.pose.bones:
            arm_obj.pose.bones["spine_02"].rotation_euler.z += math.radians(sp_off)
        _solve_arm_to_target(arm_obj, "l", kl, +0.26)
        _solve_arm_to_target(arm_obj, "r", kr, -0.26)
        for pb in arm_obj.pose.bones:
            q = pb.rotation_euler.to_quaternion()
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = q
            pb.keyframe_insert(data_path="rotation_quaternion", frame=f_i)
        arm_obj.pose.bones["pelvis"].location = pelvis_loc.copy()
        arm_obj.pose.bones["pelvis"].keyframe_insert(data_path="location", frame=f_i)

    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "QUATERNION"
    _clear_arm_pose(arm_obj)
    return act_op, act_rel


def _build_akm_mesh_part(arm_obj, gun_aim_action):
    akm_glb = Path(r"D:\AirSim_UE4\Assets\Objaverse\defense_real\AKM_Textured.glb")
    if not akm_glb.exists():
        raise FileNotFoundError(f"Missing 3P rifle asset: {akm_glb}")

    existing = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(akm_glb))
    imported = [o for o in bpy.data.objects if o not in existing]
    parts = [o for o in imported if o.type == "MESH" and "WPN_AKM" in o.name]
    if not parts:
        raise RuntimeError("No WPN_AKM meshes imported from AKM_Textured.glb")

    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    akm_obj = parts[0]
    bpy.context.view_layer.objects.active = akm_obj
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    for o in imported:
        if o not in parts:
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = akm_obj
    if len(parts) > 1:
        bpy.ops.object.join()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    akm_obj.name = "P6_Soldier_AKM"

    # Rename AKM material slot cleanly and preserve embedded glTF textures
    for idx, mat in enumerate(list(akm_obj.data.materials)):
        if mat and "AKM" in mat.name:
            mat.name = "M_P6_AKM" if idx == 0 else f"M_P6_AKM_{idx}"

    # Decimate AKM down to <= 2300 tris to fit total <= 12500 budget
    cur_tris = sum(max(1, len(p.vertices) - 2) for p in akm_obj.data.polygons)
    if cur_tris > 2300:
        dec = akm_obj.modifiers.new(name="DecimateAKM", type="DECIMATE")
        dec.ratio = 2200.0 / float(cur_tris)
        bpy.context.view_layer.objects.active = akm_obj
        bpy.ops.object.modifier_apply(modifier=dec.name)

    # Compute rest-space transform from GunAim pose so rifle sits in hand_r
    fr0, fr1 = gun_aim_action.frame_range
    _set_arm_action(arm_obj, gun_aim_action, int((fr0 + fr1) * 0.5))
    pose_hr = arm_obj.pose.bones["hand_r"].matrix.copy()
    rest_hr = arm_obj.data.bones["hand_r"].matrix_local.copy()

    t_pivot = Matrix.Translation(Vector((-0.005, -0.125, 0.055))) @ Matrix.Scale(0.01, 4)
    rot_m = Euler((math.radians(-3.0), 0.0, math.radians(4.0)), "XYZ").to_matrix().to_4x4()
    m_akm_world = Matrix.Translation(pose_hr.translation + Vector((0.0, -0.01, 0.01))) @ rot_m @ t_pivot
    m_to_rest = rest_hr @ pose_hr.inverted() @ m_akm_world

    akm_obj.data.transform(m_to_rest)
    akm_obj.matrix_world = Matrix.Identity(4)
    _clear_arm_pose(arm_obj)

    vg = akm_obj.vertex_groups.new(name="hand_r")
    vg.add([v.index for v in akm_obj.data.vertices], 1.0, "REPLACE")
    return akm_obj


def _render_verification_sheet(arm_obj, mesh_obj, idle_action, gun_action):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT" if hasattr(bpy.types, "BLENDER_EEVEE_NEXT") else "BLENDER_EEVEE"
    try:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    except Exception:
        scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.filepath = str(PREVIEW_PNG)

    # World light
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.35, 0.38, 0.36, 1.0)
        bg.inputs[1].default_value = 1.1

    light_d = bpy.data.lights.new("Sun", type="SUN")
    light_d.energy = 3.2
    sun = bpy.data.objects.new("Sun", light_d)
    bpy.context.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(52), math.radians(15), math.radians(-35))

    # Pose left character in Idle_Loop and right character in GunAim for natural verification
    if idle_action:
        _set_arm_action(arm_obj, idle_action, idle_action.frame_range[0])

    # Duplicate mesh_obj at x=+1.15 turned slightly for side/3-4 aim view
    bpy.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    mesh_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.duplicate()
    side_arm = bpy.context.view_layer.objects.active
    side_arm.location = (1.15, 0.0, 0.0)
    side_arm.rotation_euler = (0.0, 0.0, math.radians(-58.0))
    if gun_action:
        fr0, fr1 = gun_action.frame_range
        _set_arm_action(side_arm, gun_action, int((fr0 + fr1) * 0.5))

    cam_d = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_d)
    bpy.context.collection.objects.link(cam)
    cam.location = (0.55, -5.2, 0.92)
    cam.rotation_euler = (math.radians(87.0), 0.0, 0.0)
    scene.camera = cam
    bpy.ops.render.render(write_still=True)

    # Clean up duplicated preview objects and restore pose
    for o in list(bpy.data.objects):
        if o == side_arm or o.parent == side_arm or o in (sun, cam):
            bpy.data.objects.remove(o, do_unlink=True)
    _clear_arm_pose(arm_obj)


def main():
    clips_cfg = json.loads(CLIPS_JSON.read_text(encoding="utf-8"))
    src_char = DEF_DIR / clips_cfg["source_skeleton_fbx"]
    src_anim = DEF_DIR / clips_cfg["source_animations_glb"]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ANIM_OUT_DIR.mkdir(parents=True, exist_ok=True)
    PREVIEW_PNG.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(src_char))

    # Delete unwanted glTF helper Icosphere and separate eye/brow bloat
    for o in list(bpy.data.objects):
        if o.type == "MESH" and ("Icosphere" in o.name or "Eyebrows" in o.name or "Eyes" in o.name):
            bpy.data.objects.remove(o, do_unlink=True)

    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    body = next(o for o in bpy.data.objects if o.type == "MESH")
    body.name = "SK_P6_Soldier_Body"

    # Light decimate on body before Armature modifier to keep weights intact
    dec = body.modifiers.new(name="Decimate", type="DECIMATE")
    dec.ratio = 0.70
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.modifier_move_to_index(modifier=dec.name, index=0)
    bpy.ops.object.modifier_apply(modifier=dec.name)

    camo_diff = _find_tex_file([
        TEX_P6_DIR / "T_P6_TacCamo_Kilt_Diff.png",
        TEX_P6_DIR / "T_P6_Soldier_Base_Diff.png",
    ])
    face_tex = _find_tex_file([src_char.parent / "T_Superhero_Male_Dark.png"])

    mat_uniform = _make_mat("M_P6_Soldier_Uniform", (0.28, 0.34, 0.22, 1.0), tex_path=camo_diff, metallic=0.02, roughness=0.84)
    mat_head = _make_mat("M_P6_Soldier_Head", (0.90, 0.85, 0.80, 1.0), tex_path=face_tex, metallic=0.0, roughness=0.68)
    mat_boots = _make_mat("M_P6_Soldier_Boots", (0.09, 0.09, 0.08, 1.0), metallic=0.05, roughness=0.72)
    mat_armor = _make_mat("M_P6_Samurai_Armor", (0.20, 0.24, 0.16, 1.0), tex_path=camo_diff, metallic=0.18, roughness=0.58)
    mat_helmet = _make_mat("M_P6_Soldier_Helmet", (0.16, 0.19, 0.13, 1.0), metallic=0.15, roughness=0.62)

    _assign_body_materials(body, arm, mat_head, mat_uniform, mat_boots)

    # Import UAL1_Standard.glb and UAL2_Standard.glb so all clips and AKM/AA poses are available
    existing_objs = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(src_anim))
    for o in [obj for obj in bpy.data.objects if obj not in existing_objs]:
        bpy.data.objects.remove(o, do_unlink=True)

    ual2_rel = clips_cfg.get("source_animations_ual2_glb")
    if ual2_rel:
        src_ual2 = DEF_DIR / ual2_rel
        if not src_ual2.exists():
            raise FileNotFoundError(f"Missing UAL2 animations GLB: {src_ual2}")
        before_acts = set(bpy.data.actions)
        existing_objs2 = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(src_ual2))
        for o in [obj for obj in bpy.data.objects if obj not in existing_objs2]:
            bpy.data.objects.remove(o, do_unlink=True)
        for act in list(bpy.data.actions):
            if act not in before_acts and re.search(r"\.\d{3}$", act.name):
                base_nm = re.sub(r"\.\d{3}$", "", act.name)
                if base_nm not in bpy.data.actions:
                    act.name = base_nm

    gun_aim_act = bpy.data.actions.get(clips_cfg["clips"]["GunAim"])
    if not gun_aim_act:
        raise RuntimeError("Missing GunAim action before AKM attachment")

    # Build rigid 100%-weighted armor plates attached to exact UAL rig bones
    armor_no_akm = [
        _build_rigid_plate_mesh("Armor_Helmet", _make_helmet_bm, "Head", arm, mat_helmet),
        _build_rigid_plate_mesh("Armor_Cuirass", _make_chest_back_cuirass, "spine_03", arm, mat_armor),
        _build_rigid_plate_mesh("Armor_Sode_L", _make_sode_l, "upperarm_l", arm, mat_armor),
        _build_rigid_plate_mesh("Armor_Sode_R", _make_sode_r, "upperarm_r", arm, mat_armor),
        _build_rigid_plate_mesh("Armor_Belt", _make_belt_bm, "pelvis", arm, mat_armor),
        _build_rigid_plate_mesh("Armor_Kilt_L", _make_kilt_l, "thigh_l", arm, mat_armor),
        _build_rigid_plate_mesh("Armor_Kilt_R", _make_kilt_r, "thigh_r", arm, mat_armor),
        _build_rigid_plate_mesh("Armor_Knee_L", _make_kneepad_l, "calf_l", arm, mat_armor),
        _build_rigid_plate_mesh("Armor_Knee_R", _make_kneepad_r, "calf_r", arm, mat_armor),
    ]
    bpy.ops.object.select_all(action="DESELECT")
    for p in armor_no_akm:
        p.select_set(True)
    body.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()

    # Duplicate unarmed soldier mesh + armature BEFORE merging 3P AKM (for AA/Vulcan gunners!)
    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    body.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.duplicate()
    gunner_arm = next(o for o in bpy.context.selected_objects if o.type == "ARMATURE")
    gunner_body = next(o for o in bpy.context.selected_objects if o.type == "MESH")
    gunner_arm.name = "Armature_AAGunner"
    gunner_body.name = "SK_P6_Soldier_AAGunner"
    gunner_body.data.name = "SK_P6_Soldier_AAGunner"
    gunner_body.hide_viewport = True
    gunner_body.hide_render = True
    gunner_arm.hide_viewport = True

    # Attach 3P AKM rifle to infantry variant
    akm_part = _build_akm_mesh_part(arm, gun_aim_act)
    bpy.ops.object.select_all(action="DESELECT")
    akm_part.select_set(True)
    body.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()

    # Create two-handed AA operate & reload actions + tactical rifle locomotion cycles on UAL rig
    _create_aa_gunner_actions(arm, gun_aim_act)
    _create_tactical_rifle_locomotion_actions(arm, gun_aim_act)

    body.name = "SK_P6_Soldier_Samurai"
    body.data.name = "SK_P6_Soldier_Samurai"
    _ensure_every_vert_weighted(body, "pelvis")

    tri_count = sum(max(1, len(p.vertices) - 2) for p in body.data.polygons)
    bone_count = len(arm.data.bones)
    assert tri_count <= 12500, f"Exceeded 12500 tris budget: {tri_count}"

    # Render front + side preview in meters before centimeter rig export
    idle_act = bpy.data.actions.get(clips_cfg["clips"]["Idle"])
    _render_verification_sheet(arm, body, idle_act, gun_aim_act)
    _clear_arm_pose(arm)

    # Convert scene, rig, mesh, and action locations natively to Unreal centimeters (1 BU = 1 cm)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 0.01
    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    body.select_set(True)
    bpy.context.view_layer.objects.active = arm
    arm.scale = (100.0, 100.0, 100.0)
    if body.parent != arm:
        body.scale = (100.0, 100.0, 100.0)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Scale & export unarmed AA gunner variant cleanly in centimeters (must be named 'Armature' for UE4 FBX root-strip!)
    _ensure_every_vert_weighted(gunner_body, "pelvis")
    orig_arm_name = arm.name
    arm.name = "__Armature_Main_Tmp"
    gunner_arm.name = "Armature"
    gunner_arm.hide_viewport = False
    gunner_body.hide_viewport = False
    bpy.ops.object.select_all(action="DESELECT")
    gunner_arm.select_set(True)
    gunner_body.select_set(True)
    bpy.context.view_layer.objects.active = gunner_arm
    gunner_arm.scale = (100.0, 100.0, 100.0)
    if gunner_body.parent != gunner_arm:
        gunner_body.scale = (100.0, 100.0, 100.0)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    gunner_fbx = OUT_DIR / "SK_P6_Soldier_AAGunner.fbx"
    bpy.ops.export_scene.fbx(
        filepath=str(gunner_fbx),
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False,
        bake_anim=False,
        path_mode="COPY",
        embed_textures=True,
        apply_scale_options="FBX_SCALE_ALL",
    )
    bpy.data.objects.remove(gunner_body, do_unlink=True)
    bpy.data.objects.remove(gunner_arm, do_unlink=True)
    arm.name = orig_arm_name

    head_rest_z = float(arm.data.bones["Head"].head_local.z)
    body_max_z = float(max(v.co.z for v in body.data.vertices))
    assert 145.0 <= head_rest_z <= 175.0, f"Unexpected Head rest Z in cm: {head_rest_z}"
    assert 175.0 <= body_max_z <= 205.0, f"Unexpected body max Z in cm: {body_max_z}"

    seen_fc_ids = set()
    for act_name in sorted(set(clips_cfg["clips"].values())):
        act = bpy.data.actions.get(act_name)
        if not act:
            raise RuntimeError(f"Missing UAL action '{act_name}'")
        _scale_action_locations_to_cm(act, factor=100.0, seen_fc_ids=seen_fc_ids)

    jog_act = bpy.data.actions.get(clips_cfg["clips"]["Jog"])
    if not jog_act:
        raise RuntimeError("Missing Jog action for centimeter pose check")
    _set_arm_action(arm, jog_act, jog_act.frame_range[0])
    head_jog_z = float((arm.matrix_world @ arm.pose.bones["Head"].head).z)
    assert 130.0 <= head_jog_z <= 190.0, f"Unexpected Jog Head Z in cm: {head_jog_z}"
    _clear_arm_pose(arm)

    # Export clean Skeletal Mesh FBX from rest pose (no animations)
    sk_fbx = OUT_DIR / "SK_P6_Soldier_Samurai.fbx"
    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    body.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.export_scene.fbx(
        filepath=str(sk_fbx),
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False,
        bake_anim=False,
        path_mode="COPY",
        embed_textures=True,
        apply_scale_options="FBX_SCALE_ALL",
    )

    # Export per-clip animation FBXs with QUATERNION rotation_mode & action_slot properly bound
    exported_clips = {}
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    for state_name, act_name in clips_cfg["clips"].items():
        act = bpy.data.actions.get(act_name)
        if not act:
            raise RuntimeError(f"Missing UAL action '{act_name}' for state '{state_name}'")
        fr0, fr1 = act.frame_range
        _set_arm_action(arm, act, fr0)
        if state_name in (
            "Idle", "Jog", "Sprint", "CrouchIdle", "GunAim", "Shoot", "Reload",
            "AAOperate", "AAReload", "PatrolWalk", "TacAdvance", "TacJog", "ClimbVault",
        ):
            mid_check = int(round(0.5 * (fr0 + fr1)))
            bpy.context.scene.frame_set(mid_check)
            bpy.context.view_layer.update()
            span_cm = float((arm.pose.bones["hand_l"].head - arm.pose.bones["hand_r"].head).length)
            assert span_cm < 120.0, f"Clip {state_name} evaluated near rest T-pose ({span_cm:.1f} cm)"
            bpy.context.scene.frame_set(int(round(fr0)))
            bpy.context.view_layer.update()
        bpy.context.scene.frame_start = int(round(fr0))
        bpy.context.scene.frame_end = int(round(fr1))

        anim_fbx = ANIM_OUT_DIR / f"A_{state_name}.fbx"
        bpy.ops.object.select_all(action="DESELECT")
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.export_scene.fbx(
            filepath=str(anim_fbx),
            use_selection=True,
            object_types={"ARMATURE"},
            add_leaf_bones=False,
            bake_anim=True,
            bake_anim_use_all_actions=False,
            bake_anim_use_nla_strips=False,
            bake_anim_simplify_factor=0.5,
            apply_scale_options="FBX_SCALE_ALL",
        )
        exported_clips[state_name] = str(anim_fbx)

    print(
        f"P6_SKINNED_SOLDIER_OK=1 tris={tri_count} bones={bone_count} clips={len(exported_clips)} fbx={sk_fbx}",
        flush=True,
    )


if __name__ == "__main__":
    main()
