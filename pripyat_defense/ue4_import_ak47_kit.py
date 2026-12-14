# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 Real Baked-PBR AK-47 First-Person Kit Importer (`ue4_import_ak47_kit.py`):
  1. Clears any read-only flags on existing Content `.uasset` files.
  2. Imports Chernobyl-graded `diff`, OpenGL->DX normal (`flip_green_channel=True`), and `ORM`
     textures from `ak47_kit_manifest.json`.
  3. Compiles physical `MSM_DEFAULT_LIT` PBR materials (`M_AKReal_*`, `M_SupplyCrate_*`, `M_Shell762_*`)
     with ZERO fake emissive glow (`MP_EMISSIVE_COLOR` disconnected) so the weapon & hands
     integrate natively into Pripyat's lighting, fog, and SkyLight reflections.
  4. Imports `SM_FPS_AK47_Body`, `SM_FPS_AK47_Mag`, `SM_FPS_AK47_Bolt`, `SM_FPS_Shell_762`,
     and photogrammetric `SM_FPS_SupplyCrate` into `/Game/Pripyat2009/AK47Kit/`.
"""

import json
import os
import stat
import unreal

AK_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ak47_kit"
AK_PKG = "/Game/Pripyat2009/AK47Kit"
CONTENT_AK_DIR = r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\AK47Kit"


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


def _clean(s):
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Tex"


def _make_or_reset_mat(pkg, name):
    mel = unreal.MaterialEditingLibrary
    p = "{}/{}".format(pkg, name)
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        m = unreal.EditorAssetLibrary.load_asset(p)
        mel.delete_all_material_expressions(m)
        return m
    return unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, pkg, unreal.Material, unreal.MaterialFactoryNew()
    )


def _import_texture(file_path, is_normal=False, srgb=True):
    if not file_path or not os.path.exists(file_path):
        return None
    dest_name = "T_" + _clean(os.path.splitext(os.path.basename(file_path))[0])[:52]
    asset_path = "{}/{}".format(AK_PKG, dest_name)

    t = unreal.AssetImportTask()
    t.filename = file_path.replace("\\", "/")
    t.destination_path = AK_PKG
    t.destination_name = dest_name
    t.automated = True
    t.replace_existing = True
    t.save = False
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

    tex = unreal.EditorAssetLibrary.load_asset(asset_path)
    if tex:
        if is_normal:
            tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            tex.set_editor_property("srgb", False)
            tex.set_editor_property("flip_green_channel", True)
        else:
            tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
            tex.set_editor_property("srgb", bool(srgb))
        unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _build_real_pbr_mat(mat_name, info):
    mel = unreal.MaterialEditingLibrary
    m = _make_or_reset_mat(AK_PKG, mat_name)
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)

    if "AK_Wood" in mat_name:
        td = unreal.load_asset("/Game/StarterContent/Textures/T_Wood_Walnut_D")
        tn = unreal.load_asset("/Game/StarterContent/Textures/T_Wood_Walnut_N")
        c_tint = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -460, -320)
        c_tint.set_editor_property("constant", unreal.LinearColor(0.46, 0.22, 0.11, 1.0))
        if td:
            sd = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, -140)
            sd.set_editor_property("texture", td)
            sd.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
            mul = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -200, -220)
            mel.connect_material_expressions(sd, "RGB", mul, "A")
            mel.connect_material_expressions(c_tint, "", mul, "B")
            mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_BASE_COLOR)
        else:
            mel.connect_material_property(c_tint, "", unreal.MaterialProperty.MP_BASE_COLOR)
        if tn:
            sn = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, 120)
            sn.set_editor_property("texture", tn)
            sn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
            mel.connect_material_property(sn, "RGB", unreal.MaterialProperty.MP_NORMAL)
        cr = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -260, 280)
        cr.set_editor_property("r", 0.54)
        mel.connect_material_property(cr, "", unreal.MaterialProperty.MP_ROUGHNESS)
        cm = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -260, 380)
        cm.set_editor_property("r", 0.0)
        mel.connect_material_property(cm, "", unreal.MaterialProperty.MP_METALLIC)
    elif "AK_Steel" in mat_name or "lambert3" in mat_name:
        td = unreal.load_asset("/Game/StarterContent/Textures/T_Metal_Steel_D")
        tn = unreal.load_asset("/Game/StarterContent/Textures/T_Metal_Steel_N")
        c_tint = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -460, -320)
        c_tint.set_editor_property("constant", unreal.LinearColor(0.11, 0.115, 0.12, 1.0))
        if td:
            sd = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, -140)
            sd.set_editor_property("texture", td)
            sd.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
            mul = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -200, -220)
            mel.connect_material_expressions(sd, "RGB", mul, "A")
            mel.connect_material_expressions(c_tint, "", mul, "B")
            mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_BASE_COLOR)
            ca = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -460, 260)
            ca.set_editor_property("r", 0.32)
            cb = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -460, 340)
            cb.set_editor_property("r", 0.58)
            lrp = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -200, 280)
            mel.connect_material_expressions(ca, "", lrp, "A")
            mel.connect_material_expressions(cb, "", lrp, "B")
            mel.connect_material_expressions(sd, "R", lrp, "Alpha")
            mel.connect_material_property(lrp, "", unreal.MaterialProperty.MP_ROUGHNESS)
        else:
            mel.connect_material_property(c_tint, "", unreal.MaterialProperty.MP_BASE_COLOR)
            cr = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -260, 280)
            cr.set_editor_property("r", 0.45)
            mel.connect_material_property(cr, "", unreal.MaterialProperty.MP_ROUGHNESS)
        if tn:
            sn = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, 80)
            sn.set_editor_property("texture", tn)
            sn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
            mel.connect_material_property(sn, "RGB", unreal.MaterialProperty.MP_NORMAL)
        cm = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -260, 400)
        cm.set_editor_property("r", 0.68)
        mel.connect_material_property(cm, "", unreal.MaterialProperty.MP_METALLIC)
    elif "lambert1" in mat_name:
        td = _import_texture(info.get("diff"), is_normal=False, srgb=True)
        tn = _import_texture(info.get("nor_gl"), is_normal=True, srgb=False)
        c_tint = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -460, -340)
        c_tint.set_editor_property("constant", unreal.LinearColor(0.32, 0.33, 0.28, 1.0))
        if td:
            sd = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, -140)
            sd.set_editor_property("texture", td)
            sd.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
            mul = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -200, -220)
            mel.connect_material_expressions(sd, "RGB", mul, "A")
            mel.connect_material_expressions(c_tint, "", mul, "B")
            mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_BASE_COLOR)
        else:
            mel.connect_material_property(c_tint, "", unreal.MaterialProperty.MP_BASE_COLOR)
        if tn:
            sn = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, 80)
            sn.set_editor_property("texture", tn)
            sn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
            mel.connect_material_property(sn, "RGB", unreal.MaterialProperty.MP_NORMAL)
        cr = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -260, 240)
        cr.set_editor_property("r", 0.64)
        mel.connect_material_property(cr, "", unreal.MaterialProperty.MP_ROUGHNESS)
        cm = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -260, 320)
        cm.set_editor_property("r", 0.0)
        mel.connect_material_property(cm, "", unreal.MaterialProperty.MP_METALLIC)
        cs = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -260, 400)
        cs.set_editor_property("r", 0.28)
        mel.connect_material_property(cs, "", unreal.MaterialProperty.MP_SPECULAR)
    else:
        td = _import_texture(info.get("diff"), is_normal=False, srgb=True)
        tn = _import_texture(info.get("nor_gl"), is_normal=True, srgb=False)
        to = _import_texture(info.get("arm"), is_normal=False, srgb=False)

        if td:
            sd = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, -240)
            sd.set_editor_property("texture", td)
            sd.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
            if "WPNM_AKM" in mat_name:
                c_boost = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -460, -80)
                c_boost.set_editor_property("r", 1.35)
                mul_bc = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -200, -200)
                mel.connect_material_expressions(sd, "RGB", mul_bc, "A")
                mel.connect_material_expressions(c_boost, "", mul_bc, "B")
                mel.connect_material_property(mul_bc, "", unreal.MaterialProperty.MP_BASE_COLOR)
            else:
                mel.connect_material_property(sd, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        else:
            rgba = info.get("base_rgba") or [0.42, 0.43, 0.39, 1.0]
            c = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -420, -240)
            c.set_editor_property("constant", unreal.LinearColor(float(rgba[0]), float(rgba[1]), float(rgba[2]), 1.0))
            mel.connect_material_property(c, "", unreal.MaterialProperty.MP_BASE_COLOR)

        if tn:
            sn = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -420, 20)
            sn.set_editor_property("texture", tn)
            sn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
            mel.connect_material_property(sn, "RGB", unreal.MaterialProperty.MP_NORMAL)

        if to:
            so = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -460, 280)
            so.set_editor_property("texture", to)
            so.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
            mel.connect_material_property(so, "R", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
            if "WPNM_AKM" in mat_name:
                c_rg = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -460, 440)
                c_rg.set_editor_property("r", 0.58)
                mul_rg = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -200, 320)
                mel.connect_material_expressions(so, "G", mul_rg, "A")
                mel.connect_material_expressions(c_rg, "", mul_rg, "B")
                mel.connect_material_property(mul_rg, "", unreal.MaterialProperty.MP_ROUGHNESS)

                c_mt = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -460, 520)
                c_mt.set_editor_property("r", 0.42)
                mul_mt = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -200, 440)
                mel.connect_material_expressions(so, "B", mul_mt, "A")
                mel.connect_material_expressions(c_mt, "", mul_mt, "B")
                mel.connect_material_property(mul_mt, "", unreal.MaterialProperty.MP_METALLIC)
            else:
                mel.connect_material_property(so, "G", unreal.MaterialProperty.MP_ROUGHNESS)
                mel.connect_material_property(so, "B", unreal.MaterialProperty.MP_METALLIC)
        else:
            cr = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -420, 280)
            cr.set_editor_property("r", float(info.get("roughness", 0.58)))
            mel.connect_material_property(cr, "", unreal.MaterialProperty.MP_ROUGHNESS)
            cm = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -420, 380)
            cm.set_editor_property("r", float(info.get("metallic", 0.25)))
            mel.connect_material_property(cm, "", unreal.MaterialProperty.MP_METALLIC)

    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def _import_wav(filename, dest_name):
    p = os.path.join(AK_DIR, filename).replace("\\", "/")
    if not os.path.exists(p):
        return None
    t = unreal.AssetImportTask()
    t.filename = p
    t.destination_path = AK_PKG
    t.destination_name = dest_name
    t.automated = True
    t.replace_existing = True
    t.save = False
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])
    return unreal.EditorAssetLibrary.load_asset("{}/{}".format(AK_PKG, dest_name))


def import_ak47_kit(skip_wavs: bool = True):
    _clear_readonly(CONTENT_AK_DIR)
    if not unreal.EditorAssetLibrary.does_directory_exist(AK_PKG):
        unreal.EditorAssetLibrary.make_directory(AK_PKG)

    with open(AK_DIR + "/ak47_kit_manifest.json", "r", encoding="utf-8") as f:
        mf = json.load(f)

    mats = {}
    for m_name, m_info in mf.get("materials", {}).items():
        mats[m_name] = _build_real_pbr_mat(m_name, m_info)

    tasks = []
    for entry in mf["meshes"]:
        if not os.path.exists(entry["fbx"]):
            continue
        opt = unreal.FbxImportUI()
        opt.import_mesh = True
        opt.import_as_skeletal = False
        opt.import_materials = False
        opt.import_textures = False
        opt.automated_import_should_detect_type = False
        opt.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
        opt.static_mesh_import_data.combine_meshes = True
        opt.static_mesh_import_data.auto_generate_collision = (entry["name"] == "SM_FPS_SupplyCrate")
        opt.static_mesh_import_data.generate_lightmap_u_vs = False
        opt.static_mesh_import_data.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
        opt.static_mesh_import_data.import_uniform_scale = 100.0

        t = unreal.AssetImportTask()
        t.filename = entry["fbx"]
        t.destination_path = AK_PKG
        t.destination_name = entry["name"]
        t.automated = True
        t.replace_existing = True
        t.save = False
        t.options = opt
        tasks.append(t)

    if tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    fallback_m = next(iter(mats.values()), None)
    for entry in mf["meshes"]:
        sm = unreal.EditorAssetLibrary.load_asset("{}/{}".format(AK_PKG, entry["name"]))
        if not sm:
            continue
        cur_mats = list(sm.get_editor_property("static_materials"))
        for idx, se in enumerate(cur_mats):
            imp = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
            m_obj = mats.get(imp) or (mats.get(entry["materials"][idx]) if idx < len(entry["materials"]) else fallback_m)
            if m_obj:
                se.set_editor_property("material_interface", m_obj)
        sm.set_editor_property("static_materials", cur_mats)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)

    imported_w = 0
    if not skip_wavs:
        wavs = (
            "SFX_AK47_Shot", "SFX_AK47_Shot_1", "SFX_AK47_Shot_2", "SFX_AK47_Shot_3",
            "SFX_AK47_Tail", "SFX_AK47_Reload", "SFX_AK47_Empty", "SFX_GP25_Launch",
            "SFX_GP25_Boom", "SFX_Footstep_1", "SFX_Footstep_2", "SFX_Footstep_3",
            "SFX_Footstep_4", "SFX_Bullet_Hit", "SFX_Medkit_Resupply", "SFX_Player_Hurt",
        )
        for w_name in wavs:
            if _import_wav(w_name + ".wav", w_name):
                imported_w += 1

    unreal.EditorAssetLibrary.save_directory(AK_PKG, only_if_is_dirty=True, recursive=False)
    import_fps_arms_anim(mats)
    sm_body = unreal.EditorAssetLibrary.load_asset(AK_PKG + "/SM_FPS_AK47_Body")
    bb = sm_body.get_bounds() if sm_body else None
    print("AK47_REAL_UE4_IMPORTED_OK=1 meshes={} mats={} wavs={} body_ext={}".format(
        len(mf["meshes"]), len(mats), imported_w, bb.box_extent if bb else None
    ))


def import_fps_arms_anim(mats=None):
    fbx_path = os.path.join(AK_DIR, "SK_FPS_Arms.fbx").replace("\\", "/")
    if not os.path.exists(fbx_path):
        raise RuntimeError("Missing skeletal arms FBX: {}".format(fbx_path))

    _clear_readonly(CONTENT_AK_DIR)
    anim_dst_path = "{}/A_FPS_Reload_AK".format(AK_PKG)
    if unreal.EditorAssetLibrary.does_asset_exist(anim_dst_path):
        unreal.EditorAssetLibrary.delete_asset(anim_dst_path)

    ar = unreal.AssetRegistryHelpers.get_asset_registry()
    before_anims = {
        str(a.package_name)
        for a in ar.get_assets_by_path(AK_PKG, recursive=False)
        if str(a.asset_class) == "AnimSequence"
    }

    opt = unreal.FbxImportUI()
    opt.import_mesh = True
    opt.import_as_skeletal = True
    opt.mesh_type_to_import = unreal.FBXImportType.FBXIT_SKELETAL_MESH
    opt.import_animations = True
    opt.create_physics_asset = False
    opt.import_materials = False
    opt.import_textures = False
    opt.automated_import_should_detect_type = False

    sk_d = opt.skeletal_mesh_import_data
    sk_d.import_uniform_scale = 0.68
    sk_d.import_translation = unreal.Vector(-23.5, 0.0, -10.2)

    an_d = opt.anim_sequence_import_data
    an_d.import_uniform_scale = 0.68
    an_d.import_translation = unreal.Vector(-23.5, 0.0, -10.2)

    t = unreal.AssetImportTask()
    t.filename = fbx_path
    t.destination_path = AK_PKG
    t.destination_name = "SK_FPS_Arms"
    t.automated = True
    t.replace_existing = True
    t.save = False
    t.options = opt
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

    # Find newly imported AnimSequence and rename to A_FPS_Reload_AK
    after_assets = ar.get_assets_by_path(AK_PKG, recursive=False)
    anim_assets = [a for a in after_assets if str(a.asset_class) == "AnimSequence"]
    target_anim = None
    for a in anim_assets:
        if str(a.package_name) not in before_anims:
            target_anim = a
            break
    if target_anim is None and anim_assets:
        target_anim = anim_assets[0]
    if target_anim is not None and str(target_anim.object_path).split(".")[0] != anim_dst_path:
        unreal.EditorAssetLibrary.rename_asset(str(target_anim.object_path).split(".")[0], anim_dst_path)

    sk = unreal.EditorAssetLibrary.load_asset("{}/SK_FPS_Arms".format(AK_PKG))
    anim = unreal.EditorAssetLibrary.load_asset(anim_dst_path)
    m_hands = (mats or {}).get("M_AKReal_lambert1") or unreal.EditorAssetLibrary.load_asset("{}/M_AKReal_lambert1".format(AK_PKG))
    if sk and m_hands:
        sk_mats = list(sk.get_editor_property("materials"))
        for smat in sk_mats:
            smat.set_editor_property("material_interface", m_hands)
        sk.set_editor_property("materials", sk_mats)
        unreal.EditorAssetLibrary.save_loaded_asset(sk, False)

    unreal.EditorAssetLibrary.save_directory(AK_PKG, only_if_is_dirty=True, recursive=False)
    seq_len = float(anim.get_editor_property("sequence_length")) if anim else 0.0
    print("FPS_ARMS_SK_IMPORTED_OK=1 anim_len={:.3f}".format(seq_len))


if __name__ == "__main__":
    import_ak47_kit(skip_wavs=True)
