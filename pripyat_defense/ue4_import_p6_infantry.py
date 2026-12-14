# -*- coding: utf-8 -*-
"""
Headless UE 4.27 Importer for P6 Skinned Soldier & UAL Animations (`ue4_import_p6_infantry.py`).
Note: Must remain Python 3.7.7 compatible (no `:=`, no `X | Y` type unions).
"""

from __future__ import annotations

import json
import os
import stat
import unreal

PRI_DIR = r"c:\Users\123\Desktop\Наталья проф\pripyat_defense"
OUT_DIR = PRI_DIR + r"\cc0_src_quaternius\out"
ANIM_DIR = OUT_DIR + r"\anims"
SK_FBX = OUT_DIR + r"\SK_P6_Soldier_Samurai.fbx"
GUNNER_FBX = OUT_DIR + r"\SK_P6_Soldier_AAGunner.fbx"
CLIPS_JSON = PRI_DIR + r"\p6_infantry_clips.json"
ASSETS_JSON = PRI_DIR + r"\p6_infantry_assets.json"

CONTENT_INF_DIR = r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\P6Infantry"
PKG_ROOT = "/Game/Pripyat2009/P6Infantry"
ANIM_PKG = PKG_ROOT + "/Anims"
MAP_PKG = "/Game/FlyingCPP/Maps/FlyingExampleMap"
MAX_SK_POOL = 72


def _clear_readonly(folder):
    if not os.path.isdir(folder):
        return
    for root, _, files in os.walk(folder):
        for fn in files:
            p = os.path.join(root, fn)
            try:
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            except Exception:
                pass


def _ensure_dirs():
    for d in ("/Game/Pripyat2009", PKG_ROOT, ANIM_PKG):
        if not unreal.EditorAssetLibrary.does_directory_exist(d):
            unreal.EditorAssetLibrary.make_directory(d)


def _import_skeletal_mesh(uniform_scale=1.0, fbx_path=None, asset_name="SK_P6_Soldier_Samurai", skeleton=None):
    sk_pkg = PKG_ROOT + "/" + asset_name
    if unreal.EditorAssetLibrary.does_asset_exist(sk_pkg):
        unreal.EditorAssetLibrary.delete_asset(sk_pkg)
    if skeleton is None:
        sk_skel_pkg = PKG_ROOT + "/" + asset_name + "_Skeleton"
        if unreal.EditorAssetLibrary.does_asset_exist(sk_skel_pkg):
            unreal.EditorAssetLibrary.delete_asset(sk_skel_pkg)

    opt = unreal.FbxImportUI()
    opt.import_mesh = True
    opt.import_as_skeletal = True
    opt.mesh_type_to_import = unreal.FBXImportType.FBXIT_SKELETAL_MESH
    opt.import_animations = False
    opt.create_physics_asset = False
    opt.import_materials = bool(skeleton is None)
    opt.import_textures = bool(skeleton is None)
    opt.automated_import_should_detect_type = False
    opt.skeleton = skeleton
    opt.skeletal_mesh_import_data.convert_scene_unit = True
    opt.skeletal_mesh_import_data.import_uniform_scale = float(uniform_scale)

    t = unreal.AssetImportTask()
    t.filename = fbx_path or SK_FBX
    t.destination_path = PKG_ROOT
    t.destination_name = asset_name
    t.automated = True
    t.replace_existing = True
    t.save = False
    t.options = opt
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

    sk = unreal.EditorAssetLibrary.load_asset(sk_pkg)
    if not sk:
        raise RuntimeError("Failed to import %s from %s" % (asset_name, t.filename))
    if skeleton is not None:
        # Assign exact compiled infantry materials to the unarmed gunner mesh slots
        slot_mats = {}
        for mn in ("M_P6_Soldier_Uniform", "M_P6_Samurai_Armor", "M_P6_Soldier_Helmet", "M_P6_Soldier_Head", "M_P6_Soldier_Boots"):
            mo = unreal.EditorAssetLibrary.load_asset(PKG_ROOT + "/" + mn)
            if mo:
                slot_mats[mn] = mo
        cur_mats = list(sk.get_editor_property("materials"))
        for se in cur_mats:
            sn = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
            if sn in slot_mats:
                se.set_editor_property("material_interface", slot_mats[sn])
        sk.set_editor_property("materials", cur_mats)
    return sk


def _build_p6_soldier_materials():
    mel = unreal.MaterialEditingLibrary
    td_camo = unreal.EditorAssetLibrary.load_asset(
        "/Game/Pripyat2009/P6Sandbox/Textures/SM_P6_Soldier_Samurai_T_P6_TacCamo_Kilt_Diff"
    )
    tn_camo = unreal.EditorAssetLibrary.load_asset(
        "/Game/Pripyat2009/P6Sandbox/Textures/SM_P6_Soldier_Samurai_T_P6_TacCamo_Kilt_Norm"
    )

    face_src = (
        PRI_DIR
        + r"\cc0_src_quaternius\unpacked\ubc\Universal Base Characters[Standard]\Base Characters\Godot - UE\T_Superhero_Male_Dark.png"
    )
    td_face = None
    if os.path.isfile(face_src):
        ft = unreal.AssetImportTask()
        ft.filename = face_src
        ft.destination_path = PKG_ROOT
        ft.destination_name = "T_P6_Soldier_Face"
        ft.automated = True
        ft.replace_existing = True
        ft.save = False
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([ft])
        td_face = unreal.EditorAssetLibrary.load_asset(PKG_ROOT + "/T_P6_Soldier_Face")
        if td_face:
            td_face.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
            td_face.set_editor_property("srgb", True)
            unreal.EditorAssetLibrary.save_loaded_asset(td_face, False)

    def _get_or_make_mat(mat_name):
        mp = PKG_ROOT + "/" + mat_name
        if unreal.EditorAssetLibrary.does_asset_exist(mp):
            m = unreal.EditorAssetLibrary.load_asset(mp)
        else:
            m = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
                mat_name, PKG_ROOT, unreal.Material, unreal.MaterialFactoryNew()
            )
        return m

    def _configure_pbr(mat_name, color_rgba, td=None, tn=None, roughness=0.75, metallic=0.05):
        m = _get_or_make_mat(mat_name)
        mel.delete_all_material_expressions(m)
        m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
        m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)
        c_node = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -420, -260)
        c_node.set_editor_property(
            "constant", unreal.LinearColor(color_rgba[0], color_rgba[1], color_rgba[2], color_rgba[3])
        )
        if td:
            sd = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -420, -80)
            sd.set_editor_property("texture", td)
            sd.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
            if color_rgba[:3] == (1.0, 1.0, 1.0):
                mel.connect_material_property(sd, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
            else:
                mul = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -160, -160)
                mel.connect_material_expressions(sd, "RGB", mul, "A")
                mel.connect_material_expressions(c_node, "", mul, "B")
                mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_BASE_COLOR)
        else:
            mel.connect_material_property(c_node, "", unreal.MaterialProperty.MP_BASE_COLOR)

        if tn:
            sn = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -420, 140)
            sn.set_editor_property("texture", tn)
            sn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
            mel.connect_material_property(sn, "RGB", unreal.MaterialProperty.MP_NORMAL)

        cr = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -220, 280)
        cr.set_editor_property("r", float(roughness))
        mel.connect_material_property(cr, "", unreal.MaterialProperty.MP_ROUGHNESS)

        cm = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -220, 380)
        cm.set_editor_property("r", float(metallic))
        mel.connect_material_property(cm, "", unreal.MaterialProperty.MP_METALLIC)
        mel.recompile_material(m)
        unreal.EditorAssetLibrary.save_loaded_asset(m, False)

    _configure_pbr("M_P6_Soldier_Uniform", (0.55, 0.65, 0.44, 1.0), td=td_camo, tn=tn_camo, roughness=0.84, metallic=0.02)
    _configure_pbr("M_P6_Samurai_Armor", (0.30, 0.37, 0.23, 1.0), td=td_camo, tn=tn_camo, roughness=0.50, metallic=0.24)
    _configure_pbr("M_P6_Soldier_Helmet", (0.24, 0.30, 0.19, 1.0), td=td_camo, tn=tn_camo, roughness=0.58, metallic=0.18)
    _configure_pbr(
        "M_P6_Soldier_Head",
        (1.0, 1.0, 1.0, 1.0) if td_face else (0.68, 0.48, 0.36, 1.0),
        td=td_face,
        tn=None,
        roughness=0.68,
        metallic=0.0,
    )
    _configure_pbr("M_P6_Soldier_Boots", (0.045, 0.045, 0.04, 1.0), td=None, tn=None, roughness=0.72, metallic=0.05)

    m_akm = unreal.EditorAssetLibrary.load_asset(PKG_ROOT + "/M_P6_AKM")
    if m_akm and mel.get_num_material_expressions(m_akm) == 0:
        td_akm = unreal.EditorAssetLibrary.load_asset(PKG_ROOT + "/Image_0")
        _configure_pbr(
            "M_P6_AKM",
            (1.0, 1.0, 1.0, 1.0) if td_akm else (0.14, 0.12, 0.10, 1.0),
            td=td_akm,
            tn=None,
            roughness=0.48,
            metallic=0.35,
        )
    print("P6_SOLDIER_MATS_BUILT=1")


def _import_all_animations(skeleton, clips_cfg, uniform_scale=1.0):
    ar = unreal.AssetRegistryHelpers.get_asset_registry()
    clip_paths = {}
    clip_lengths = {}
    for state_name in clips_cfg["clips"]:
        anim_fbx = os.path.join(ANIM_DIR, "A_%s.fbx" % state_name)
        if not os.path.isfile(anim_fbx):
            raise FileNotFoundError("Missing animation FBX: " + anim_fbx)
        dst_name = "A_P6_%s" % state_name
        dst_pkg = "%s/%s" % (ANIM_PKG, dst_name)
        if unreal.EditorAssetLibrary.does_asset_exist(dst_pkg):
            unreal.EditorAssetLibrary.delete_asset(dst_pkg)

        before = set(
            str(a.package_name)
            for a in ar.get_assets_by_path(ANIM_PKG, recursive=False)
            if str(a.asset_class) == "AnimSequence"
        )

        aopt = unreal.FbxImportUI()
        aopt.import_mesh = False
        aopt.import_as_skeletal = True
        aopt.mesh_type_to_import = unreal.FBXImportType.FBXIT_ANIMATION
        aopt.import_animations = True
        aopt.create_physics_asset = False
        aopt.import_materials = False
        aopt.import_textures = False
        aopt.automated_import_should_detect_type = False
        aopt.skeleton = skeleton
        aopt.anim_sequence_import_data.convert_scene_unit = True
        aopt.anim_sequence_import_data.import_uniform_scale = float(uniform_scale)

        t = unreal.AssetImportTask()
        t.filename = anim_fbx
        t.destination_path = ANIM_PKG
        t.destination_name = dst_name
        t.automated = True
        t.replace_existing = True
        t.save = False
        t.options = aopt
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

        after = [
            a
            for a in ar.get_assets_by_path(ANIM_PKG, recursive=False)
            if str(a.asset_class) == "AnimSequence"
        ]
        target = None
        for a in after:
            if str(a.package_name) not in before:
                target = a
                break
        if target is None and after:
            for a in after:
                if str(a.package_name) == dst_pkg:
                    target = a
                    break
        if target is None:
            raise RuntimeError("No AnimSequence produced for " + anim_fbx)

        cur_pkg = str(target.object_path).split(".")[0]
        if cur_pkg != dst_pkg:
            unreal.EditorAssetLibrary.rename_asset(cur_pkg, dst_pkg)

        anim = unreal.EditorAssetLibrary.load_asset(dst_pkg)
        if not anim:
            raise RuntimeError("Failed to load renamed AnimSequence: " + dst_pkg)
        seq_len = float(anim.get_editor_property("sequence_length"))
        if seq_len <= 0.0:
            raise RuntimeError("Zero-length AnimSequence: %s (%.4f)" % (dst_pkg, seq_len))
        clip_paths[state_name] = dst_pkg
        clip_lengths[state_name] = round(seq_len, 4)
        print("ANIM_OK %s len=%.3fs path=%s" % (state_name, seq_len, dst_pkg))
    return clip_paths, clip_lengths


def _configure_sk_pool(sk):
    cur_world = unreal.EditorLevelLibrary.get_editor_world()
    if not cur_world or "FlyingExampleMap" not in str(cur_world.get_path_name()):
        unreal.EditorLevelLibrary.load_level(MAP_PKG)

    all_actors = unreal.EditorLevelLibrary.get_all_level_actors()
    existing_sk = []
    static_nav_disabled = 0
    for a in all_actors:
        if not a:
            continue
        ts = set(str(t) for t in a.tags)
        if "P6_SoldierSK" in ts:
            existing_sk.append(a)
        elif ("P6_Soldier" in ts) or ("Def_Soldier" in ts):
            unreal.EditorLevelLibrary.destroy_actor(a)
            static_nav_disabled += 1

    # Remove surplus if any
    while len(existing_sk) > MAX_SK_POOL:
        extra = existing_sk.pop()
        unreal.EditorLevelLibrary.destroy_actor(extra)

    # Spawn missing up to MAX_SK_POOL
    while len(existing_sk) < MAX_SK_POOL:
        idx = len(existing_sk)
        loc = unreal.Vector(idx * 220.0, 2200.0, -18200.0)
        a = unreal.EditorLevelLibrary.spawn_actor_from_class(
            unreal.SkeletalMeshActor, loc, unreal.Rotator(0.0, 0.0, 0.0)
        )
        existing_sk.append(a)

    for idx, a in enumerate(existing_sk):
        loc = unreal.Vector(idx * 220.0, 2200.0, -18200.0)
        a.set_actor_label("P6_SoldierSK_%02d" % idx)
        a.tags = [unreal.Name("DefPool"), unreal.Name("P6Sandbox"), unreal.Name("P6_SoldierSK")]
        a.set_actor_location(loc, False, False)
        a.set_actor_rotation(unreal.Rotator(0.0, 0.0, 0.0), False)
        a.set_actor_scale3d(unreal.Vector(1.04, 1.04, 1.04))
        a.set_actor_hidden_in_game(True)
        smc = a.skeletal_mesh_component
        smc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        smc.set_skeletal_mesh(sk)
        smc.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
        smc.set_collision_enabled(unreal.CollisionEnabled.QUERY_ONLY)
        smc.set_collision_response_to_all_channels(unreal.CollisionResponseType.ECR_IGNORE)
        smc.set_collision_response_to_channel(
            unreal.CollisionChannel.ECC_VISIBILITY, unreal.CollisionResponseType.ECR_BLOCK
        )
        smc.set_editor_property("can_ever_affect_navigation", False)
        smc.set_cast_shadow(False)
        smc.set_cull_distance(185000.0)
        smc.set_editor_property(
            "visibility_based_anim_tick_option",
            unreal.VisibilityBasedAnimTickOption.ONLY_TICK_POSE_WHEN_RENDERED,
        )
        smc.set_editor_property("enable_update_rate_optimizations", True)

    return len(existing_sk), static_nav_disabled


def import_p6_infantry():
    _clear_readonly(CONTENT_INF_DIR)
    _ensure_dirs()
    with open(CLIPS_JSON, "r", encoding="utf-8") as f:
        clips_cfg = json.load(f)

    used_scale = 1.0
    sk = _import_skeletal_mesh(uniform_scale=used_scale)
    ext = sk.get_bounds().box_extent
    print("SK_BOUNDS_HALF_CM=(%.2f, %.2f, %.2f)" % (ext.x, ext.y, ext.z))
    if ext.z < 10.0:
        print("SK_TOO_SMALL_REIMPORTING_100X")
        used_scale = 100.0
        sk = _import_skeletal_mesh(uniform_scale=used_scale)
        ext = sk.get_bounds().box_extent
        print("SK_BOUNDS_100X_CM=(%.2f, %.2f, %.2f)" % (ext.x, ext.y, ext.z))
    if ext.z < 65.0 or ext.z > 125.0:
        raise RuntimeError("Unexpected SK_P6_Soldier_Samurai half-height: %.2f cm" % ext.z)

    _build_p6_soldier_materials()

    skeleton = sk.get_editor_property("skeleton")
    skel_path = str(skeleton.get_path_name()).split(".")[0]
    sk_gunner = _import_skeletal_mesh(
        uniform_scale=used_scale, fbx_path=GUNNER_FBX, asset_name="SK_P6_Soldier_AAGunner", skeleton=skeleton
    )
    mats = list(sk.get_editor_property("materials"))
    mat_names = [
        str(m.get_editor_property("material_interface").get_name())
        if m.get_editor_property("material_interface")
        else "NONE"
        for m in mats
    ]
    print("SK_MATS=%d %r gunner_ok=%s" % (len(mats), mat_names, bool(sk_gunner)))

    clip_paths, clip_lengths = _import_all_animations(skeleton, clips_cfg, uniform_scale=used_scale)
    unreal.EditorAssetLibrary.save_directory(PKG_ROOT, only_if_is_dirty=False, recursive=True)

    sk_pool_cnt = MAX_SK_POOL
    static_nav_disabled = 0
    out_assets = {
        "skeletal_mesh": PKG_ROOT + "/SK_P6_Soldier_Samurai",
        "skeletal_mesh_gunner": PKG_ROOT + "/SK_P6_Soldier_AAGunner",
        "skeleton": skel_path,
        "bounds_half_cm": [round(float(ext.x), 2), round(float(ext.y), 2), round(float(ext.z), 2)],
        "materials": mat_names,
        "clips": clip_paths,
        "lengths_sec": clip_lengths,
        "looping": clips_cfg.get("looping", {}),
        "reference_speeds_cm_s": clips_cfg.get("reference_speeds_cm_s", {}),
        "pool_tag": "P6_SoldierSK",
        "pool_count": sk_pool_cnt,
    }
    with open(ASSETS_JSON, "w", encoding="utf-8") as f:
        json.dump(out_assets, f, indent=2, ensure_ascii=False)

    cur_w = unreal.EditorLevelLibrary.get_editor_world()
    if cur_w is not None and "FlyingExampleMap" in str(cur_w.get_path_name()):
        sk_pool_cnt, static_nav_disabled = _configure_sk_pool(sk)
        ok_save = unreal.EditorLevelLibrary.save_current_level()
        if not ok_save:
            raise RuntimeError("save_current_level returned False")

    print(
        "P6_INFANTRY_IMPORT_OK=1 clips=%d sk_pool=%d static_nav_disabled=%d"
        % (len(clip_paths), sk_pool_cnt, static_nav_disabled)
    )


if __name__ == "__main__":
    import_p6_infantry()
