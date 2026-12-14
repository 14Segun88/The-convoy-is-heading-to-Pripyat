# -*- coding: utf-8 -*-
"""
Headless Blender 5.2 Exporter for FPS Arms Skeletal Mesh + Reload Animation (`blender_prep_fps_reload_anim.py`):
Imports `D:/AirSim_UE4/Assets/Objaverse/defense_real/AK47_FPS_Rigged.glb`, isolates the rigged
95-bone arms armature (`Object_4` -> `FPS_Arms_Rig`) and hands mesh (`Object_10` -> `SK_FPS_Arms`),
keeps `Take 001` (frames 0..96 @ 24 fps -> `Reload_AK`), strips static rifle meshes and wrapper
empties, exports `SK_FPS_Arms.fbx`, and writes `reload_anim_manifest.json`.
"""

from __future__ import annotations

import json
from pathlib import Path
import bpy

SRC_GLB = Path(r"D:\AirSim_UE4\Assets\Objaverse\defense_real\AK47_FPS_Rigged.glb")
OUT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit")
OUT_FBX = OUT_DIR / "SK_FPS_Arms.fbx"
OUT_MANIFEST = OUT_DIR / "reload_anim_manifest.json"


def export_fps_reload_anim():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC_GLB))

    scn = bpy.context.scene
    scn.render.fps = 24
    scn.frame_start = 0
    scn.frame_end = 96
    scn.frame_set(0)

    arm = bpy.data.objects.get("Object_4")
    arms_mesh = bpy.data.objects.get("Object_10")
    if not arm or arm.type != "ARMATURE" or not arms_mesh or arms_mesh.type != "MESH":
        raise RuntimeError(f"Expected Object_4 armature and Object_10 mesh in {SRC_GLB}")

    # Discard gun/unused meshes (`Object_6`, `Object_7`, `Object_8`, `Icosphere`)
    for name in ("Object_6", "Object_7", "Object_8", "Icosphere"):
        ob = bpy.data.objects.get(name)
        if ob:
            bpy.data.objects.remove(ob, do_unlink=True)

    arm.name = "FPS_Arms_Rig"
    arms_mesh.name = "SK_FPS_Arms"

    # Keep action active & named `Reload_AK`
    act = bpy.data.actions.get("Take 001") or (bpy.data.actions[0] if bpy.data.actions else None)
    if act:
        act.name = "Reload_AK"
        if arm.animation_data is None:
            arm.animation_data_create()
        arm.animation_data.action = act

    # Rename hands material consistently with AK47Kit material table
    for sl in arms_mesh.material_slots:
        if sl.material:
            sl.material.name = "M_AKReal_lambert1"

    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    arms_mesh.select_set(True)
    bpy.context.view_layer.objects.active = arm

    bpy.ops.export_scene.fbx(
        filepath=str(OUT_FBX),
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        axis_forward="-Z",
        axis_up="Y",
        apply_scale_options="FBX_SCALE_ALL",
        add_leaf_bones=False,
        use_armature_deform_only=False,
        bake_anim=True,
        bake_anim_use_all_actions=False,
        bake_anim_use_nla_strips=False,
        bake_anim_force_startend_keying=True,
        bake_anim_step=1.0,
        bake_anim_simplify_factor=0.0,
        path_mode="STRIP",
    )

    manifest = {
        "fps": 24,
        "frames": 96,
        "anim_len_s": 4.0,
        "body_bone": "bn_AK_Grip_05",
        "magA_bone": "bn_AK_magazin_055",
        "magB_bone": "bn_AK_magazin1_056",
        "bolt_bone": "bn_AK_receiver_09",
        "magA_visible_frames": [0, 47],
        "magB_visible_frames": [4, 96],
    }
    OUT_MANIFEST.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"FPS_RELOAD_ANIM_EXPORT_OK=1 fbx={OUT_FBX} bones={len(arm.data.bones)}", flush=True)


if __name__ == "__main__":
    export_fps_reload_anim()
