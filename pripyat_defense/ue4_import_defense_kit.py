# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 Real Baked-PBR Defense Kit Importer (`ue4_import_defense_kit.py`):
  1. Clears read-only flags on `Content/Pripyat2009/DefenseKit/` `.uasset` files.
  2. Compiles ONE unified physical `MSM_DEFAULT_LIT` master shader (`M_Def_Master_PBR`) supporting
     optional BaseColor/Normal/ORM textures or scalar parameters (zero DXGI TDR shader-compile stalls!).
  3. Imports Chernobyl-graded `diff`, OpenGL->DX normal (`flip_green_channel=True`), and `ORM` textures
     from `defense_kit_manifest.json` and binds 49 fast `MaterialInstanceConstant` (`MI_Def_*`) assets.
  4. Imports all real UAV, Howitzer, AA/MG/EW/AT emplacement, Tracer, and EW_Ring FBX meshes into
     `/Game/Pripyat2009/DefenseKit/`.
"""

import json
import os
import re
import stat
import unreal

DEF_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/defense_kit"
DEF_PKG = "/Game/Pripyat2009/DefenseKit"
CONTENT_DEF_DIR = r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\DefenseKit"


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


def _make_or_load_mic(pkg, name, parent_mat):
    p = "{}/{}".format(pkg, name)
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        mic = unreal.EditorAssetLibrary.load_asset(p)
        mic.set_editor_property("parent", parent_mat)
        return mic
    mic = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, pkg, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew()
    )
    mic.set_editor_property("parent", parent_mat)
    return mic


def _import_texture(file_path, is_normal=False, srgb=True):
    if not file_path or not os.path.exists(file_path):
        return None
    dest_name = "T_Def_" + _clean(os.path.splitext(os.path.basename(file_path))[0])[:48]
    asset_path = "{}/{}".format(DEF_PKG, dest_name)

    t = unreal.AssetImportTask()
    t.filename = file_path.replace("\\", "/")
    t.destination_path = DEF_PKG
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


def _build_master_pbr_mat(default_diff, default_norm, default_orm):
    mel = unreal.MaterialEditingLibrary
    m = _make_or_reset_mat(DEF_PKG, "M_Def_Master_PBR")
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)

    # 1. BaseColor: Lerp(Tint, DiffTex, UseDiffTex)
    p_tint = mel.create_material_expression(m, unreal.MaterialExpressionVectorParameter, -680, -340)
    p_tint.set_editor_property("parameter_name", "Tint")
    p_tint.set_editor_property("default_value", unreal.LinearColor(0.38, 0.40, 0.36, 1.0))

    p_diff = mel.create_material_expression(m, unreal.MaterialExpressionTextureSampleParameter2D, -680, -140)
    p_diff.set_editor_property("parameter_name", "DiffTex")
    p_diff.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    if default_diff:
        p_diff.set_editor_property("texture", default_diff)

    p_use_d = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -680, 60)
    p_use_d.set_editor_property("parameter_name", "UseDiffTex")
    p_use_d.set_editor_property("default_value", 0.0)

    lerp_d = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -320, -200)
    mel.connect_material_expressions(p_tint, "", lerp_d, "A")
    mel.connect_material_expressions(p_diff, "RGB", lerp_d, "B")
    mel.connect_material_expressions(p_use_d, "", lerp_d, "Alpha")
    mel.connect_material_property(lerp_d, "", unreal.MaterialProperty.MP_BASE_COLOR)

    # 2. Normal: Lerp((0,0,1), NormTex, UseNormTex)
    c_flat_n = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -680, 180)
    c_flat_n.set_editor_property("constant", unreal.LinearColor(0.0, 0.0, 1.0, 1.0))

    p_norm = mel.create_material_expression(m, unreal.MaterialExpressionTextureSampleParameter2D, -680, 320)
    p_norm.set_editor_property("parameter_name", "NormTex")
    p_norm.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    if default_norm:
        p_norm.set_editor_property("texture", default_norm)

    p_use_n = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -680, 520)
    p_use_n.set_editor_property("parameter_name", "UseNormTex")
    p_use_n.set_editor_property("default_value", 0.0)

    lerp_n = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -320, 260)
    mel.connect_material_expressions(c_flat_n, "", lerp_n, "A")
    mel.connect_material_expressions(p_norm, "RGB", lerp_n, "B")
    mel.connect_material_expressions(p_use_n, "", lerp_n, "Alpha")
    mel.connect_material_property(lerp_n, "", unreal.MaterialProperty.MP_NORMAL)

    # 3. ORM: AO=Lerp(1.0, R, UseORMTex), Roughness=Lerp(RoughnessVal, G, UseORMTex), Metallic=Lerp(MetallicVal, B, UseORMTex)
    p_orm = mel.create_material_expression(m, unreal.MaterialExpressionTextureSampleParameter2D, -680, 680)
    p_orm.set_editor_property("parameter_name", "ORMTex")
    p_orm.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    if default_orm:
        p_orm.set_editor_property("texture", default_orm)

    p_use_o = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -680, 880)
    p_use_o.set_editor_property("parameter_name", "UseORMTex")
    p_use_o.set_editor_property("default_value", 0.0)

    c_ao1 = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -520, 620)
    c_ao1.set_editor_property("r", 1.0)
    lerp_ao = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -280, 620)
    mel.connect_material_expressions(c_ao1, "", lerp_ao, "A")
    mel.connect_material_expressions(p_orm, "R", lerp_ao, "B")
    mel.connect_material_expressions(p_use_o, "", lerp_ao, "Alpha")
    mel.connect_material_property(lerp_ao, "", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)

    p_rgh = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -520, 720)
    p_rgh.set_editor_property("parameter_name", "RoughnessVal")
    p_rgh.set_editor_property("default_value", 0.62)
    lerp_r = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -280, 740)
    mel.connect_material_expressions(p_rgh, "", lerp_r, "A")
    mel.connect_material_expressions(p_orm, "G", lerp_r, "B")
    mel.connect_material_expressions(p_use_o, "", lerp_r, "Alpha")
    mel.connect_material_property(lerp_r, "", unreal.MaterialProperty.MP_ROUGHNESS)

    p_met = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -520, 840)
    p_met.set_editor_property("parameter_name", "MetallicVal")
    p_met.set_editor_property("default_value", 0.25)
    lerp_m = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -280, 860)
    mel.connect_material_expressions(p_met, "", lerp_m, "A")
    mel.connect_material_expressions(p_orm, "B", lerp_m, "B")
    mel.connect_material_expressions(p_use_o, "", lerp_m, "Alpha")
    mel.connect_material_property(lerp_m, "", unreal.MaterialProperty.MP_METALLIC)

    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def _build_unlit_glow(name, rgb):
    mel = unreal.MaterialEditingLibrary
    m = _make_or_reset_mat(DEF_PKG, name)
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    c = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -300, -40)
    c.set_editor_property("constant", unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1.0))
    mel.connect_material_property(c, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def _build_ew_band_mat():
    mel = unreal.MaterialEditingLibrary
    m = _make_or_reset_mat(DEF_PKG, "M_Def_EW_Dome")
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_ADDITIVE)
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m.set_editor_property("two_sided", True)
    c_rim = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -360, -80)
    c_rim.set_editor_property("constant", unreal.LinearColor(0.06, 0.52, 0.78, 1.0))
    c_mul = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -360, 60)
    c_mul.set_editor_property("r", 0.22)
    m1 = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -140, -20)
    mel.connect_material_expressions(c_rim, "", m1, "A")
    mel.connect_material_expressions(c_mul, "", m1, "B")
    mel.connect_material_property(m1, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def import_defense_kit():
    _clear_readonly(CONTENT_DEF_DIR)
    if not unreal.EditorAssetLibrary.does_directory_exist(DEF_PKG):
        unreal.EditorAssetLibrary.make_directory(DEF_PKG)

    with open(DEF_DIR + "/defense_kit_manifest.json", "r", encoding="utf-8") as f:
        mf = json.load(f)

    # Pre-import all unique textures cleanly
    tex_cache = {}
    def_d = def_n = def_o = None
    for m_info in mf.get("materials", {}).values():
        dp, np_p, op = m_info.get("diff"), m_info.get("nor_gl"), m_info.get("arm")
        if dp and ("d", dp) not in tex_cache:
            tex_cache[("d", dp)] = _import_texture(dp, is_normal=False, srgb=True)
            if def_d is None:
                def_d = tex_cache[("d", dp)]
        if np_p and ("n", np_p) not in tex_cache:
            tex_cache[("n", np_p)] = _import_texture(np_p, is_normal=True, srgb=False)
            if def_n is None:
                def_n = tex_cache[("n", np_p)]
        if op and ("o", op) not in tex_cache:
            tex_cache[("o", op)] = _import_texture(op, is_normal=False, srgb=False)
            if def_o is None:
                def_o = tex_cache[("o", op)]

    master_pbr = _build_master_pbr_mat(def_d, def_n, def_o)
    mel = unreal.MaterialEditingLibrary

    mats = {
        "M_Def_Strobe_Red":   _build_unlit_glow("M_Def_Strobe_Red", (2.8, 0.22, 0.14)),
        "M_Def_Strobe_Amber": _build_unlit_glow("M_Def_Strobe_Amber", (2.6, 1.4, 0.25)),
        "M_Def_Strobe_Cyan":  _build_unlit_glow("M_Def_Strobe_Cyan", (0.25, 2.2, 3.0)),
        "M_Def_Tracer_Warm":  _build_unlit_glow("M_Def_Tracer_Warm", (4.5, 2.5, 0.55)),
        "M_Def_Tracer_Enemy": _build_unlit_glow("M_Def_Tracer_Enemy", (4.8, 0.85, 0.35)),
        "M_Def_EW_Dome":      _build_ew_band_mat(),
    }

    for m_name, m_info in mf.get("materials", {}).items():
        mi_name = "MI_" + _clean(m_name)[:50]
        mic = _make_or_load_mic(DEF_PKG, mi_name, master_pbr)
        dp, np_p, op = m_info.get("diff"), m_info.get("nor_gl"), m_info.get("arm")
        td = tex_cache.get(("d", dp))
        tn = tex_cache.get(("n", np_p))
        to = tex_cache.get(("o", op))
        rgba = m_info.get("base_rgba") or [0.38, 0.40, 0.36, 1.0]
        mel.set_material_instance_vector_parameter_value(mic, "Tint", unreal.LinearColor(float(rgba[0]), float(rgba[1]), float(rgba[2]), 1.0))
        mel.set_material_instance_scalar_parameter_value(mic, "RoughnessVal", float(m_info.get("roughness", 0.62)))
        mel.set_material_instance_scalar_parameter_value(mic, "MetallicVal", float(m_info.get("metallic", 0.25)))
        mel.set_material_instance_scalar_parameter_value(mic, "UseDiffTex", 1.0 if td else 0.0)
        mel.set_material_instance_scalar_parameter_value(mic, "UseNormTex", 1.0 if tn else 0.0)
        mel.set_material_instance_scalar_parameter_value(mic, "UseORMTex", 1.0 if to else 0.0)
        if td:
            mel.set_material_instance_texture_parameter_value(mic, "DiffTex", td)
        if tn:
            mel.set_material_instance_texture_parameter_value(mic, "NormTex", tn)
        if to:
            mel.set_material_instance_texture_parameter_value(mic, "ORMTex", to)
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)
        mats[m_name] = mic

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
        opt.static_mesh_import_data.auto_generate_collision = False
        opt.static_mesh_import_data.generate_lightmap_u_vs = False
        opt.static_mesh_import_data.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
        opt.static_mesh_import_data.import_uniform_scale = 100.0

        t = unreal.AssetImportTask()
        t.filename = entry["fbx"]
        t.destination_path = DEF_PKG
        t.destination_name = entry["name"]
        t.automated = True
        t.replace_existing = True
        t.save = False
        t.options = opt
        tasks.append(t)

    if tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    def _lookup_mat(name):
        if not name:
            return None
        if name in mats:
            return mats[name]
        base = re.sub(r"[._]\d{3}$", "", name)
        return mats.get(base)

    fallback_m = master_pbr
    for entry in mf["meshes"]:
        sm = unreal.EditorAssetLibrary.load_asset("{}/{}".format(DEF_PKG, entry["name"]))
        if not sm:
            continue
        cur_mats = list(sm.get_editor_property("static_materials"))
        for idx, se in enumerate(cur_mats):
            raw_imp = str(se.get_editor_property("imported_material_slot_name"))
            mf_slot = entry["materials"][idx] if idx < len(entry["materials"]) else None
            m_obj = _lookup_mat(raw_imp) or _lookup_mat(mf_slot) or fallback_m
            if m_obj:
                se.set_editor_property("material_interface", m_obj)
        sm.set_editor_property("static_materials", cur_mats)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)

    unreal.EditorAssetLibrary.save_directory(DEF_PKG, only_if_is_dirty=True, recursive=False)
    print("DEFENSE_REAL_UE4_IMPORTED_OK=1 meshes={} mats={}".format(len(mf["meshes"]), len(mats)))


if __name__ == "__main__":
    import_defense_kit()
