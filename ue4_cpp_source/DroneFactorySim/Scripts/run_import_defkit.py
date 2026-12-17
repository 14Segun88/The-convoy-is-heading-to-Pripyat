# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 (-nullrhi) Defense Kit Importer & PBR Material Compiler:
  1. Imports `T_Def_MilAtlas_D`, `T_Def_MilAtlas_N` (`TC_NORMAL`), `T_Def_MilAtlas_ORM` (`sRGB=False`).
  2. Compiles `M_Def_Military_PBR` (`MSM_DEFAULT_LIT`, BaseColor + Normal + AO + Roughness + Metallic).
  3. Compiles micro indicator strobes (`M_Def_Strobe_Red/Amber/Cyan`), ballistic tracers
     (`M_Def_Tracer_Warm`, `M_Def_Tracer_Enemy`), and subtle low-overdraw `M_Def_EW_Dome`.
  4. Imports all 13 FBX meshes from `defense_kit_manifest.json` into `/Game/Pripyat2009/DefenseKit/`.
"""

import json
import os
import unreal

DEF_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/defense_kit"
DEF_PKG = "/Game/Pripyat2009/DefenseKit"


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


def _import_texture(filename, dest_name, is_normal=False, srgb=True):
    t = unreal.AssetImportTask()
    t.filename = os.path.join(DEF_DIR, filename).replace("\\", "/")
    t.destination_path = DEF_PKG
    t.destination_name = dest_name
    t.automated = True
    t.replace_existing = True
    t.save = True
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

    tex = unreal.EditorAssetLibrary.load_asset("{}/{}".format(DEF_PKG, dest_name))
    if tex:
        if is_normal:
            tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            tex.set_editor_property("srgb", False)
        else:
            tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
            tex.set_editor_property("srgb", bool(srgb))
        unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _build_military_pbr_mat(tex_d, tex_n, tex_orm):
    mel = unreal.MaterialEditingLibrary
    m = _make_or_reset_mat(DEF_PKG, "M_Def_Military_PBR")
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)

    sd = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -420, -240)
    sd.set_editor_property("texture", tex_d)
    sd.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    mel.connect_material_property(sd, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)

    sn = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -420, 20)
    sn.set_editor_property("texture", tex_n)
    sn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_property(sn, "RGB", unreal.MaterialProperty.MP_NORMAL)

    so = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -420, 280)
    so.set_editor_property("texture", tex_orm)
    so.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    mel.connect_material_property(so, "R", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    mel.connect_material_property(so, "G", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(so, "B", unreal.MaterialProperty.MP_METALLIC)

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
    if not unreal.EditorAssetLibrary.does_directory_exist(DEF_PKG):
        unreal.EditorAssetLibrary.make_directory(DEF_PKG)

    tex_d = _import_texture("T_Def_MilAtlas_D.png", "T_Def_MilAtlas_D", is_normal=False, srgb=True)
    tex_n = _import_texture("T_Def_MilAtlas_N.png", "T_Def_MilAtlas_N", is_normal=True, srgb=False)
    tex_orm = _import_texture("T_Def_MilAtlas_ORM.png", "T_Def_MilAtlas_ORM", is_normal=False, srgb=False)

    mats = {
        "M_Def_Military_PBR":   _build_military_pbr_mat(tex_d, tex_n, tex_orm),
        "M_Def_Strobe_Red":     _build_unlit_glow("M_Def_Strobe_Red", (2.8, 0.22, 0.14)),
        "M_Def_Strobe_Amber":   _build_unlit_glow("M_Def_Strobe_Amber", (2.6, 1.4, 0.25)),
        "M_Def_Strobe_Cyan":    _build_unlit_glow("M_Def_Strobe_Cyan", (0.25, 2.2, 3.0)),
        "M_Def_Tracer_Warm":    _build_unlit_glow("M_Def_Tracer_Warm", (4.5, 2.5, 0.55)),
        "M_Def_Tracer_Enemy":   _build_unlit_glow("M_Def_Tracer_Enemy", (4.8, 0.85, 0.35)),
        "M_Def_EW_Dome":        _build_ew_band_mat(),
    }

    with open(DEF_DIR + "/defense_kit_manifest.json", "r", encoding="utf-8") as f:
        mf = json.load(f)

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
        t.save = True
        t.options = opt
        tasks.append(t)

    if tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    for entry in mf["meshes"]:
        sm = unreal.EditorAssetLibrary.load_asset("{}/{}".format(DEF_PKG, entry["name"]))
        if not sm:
            continue
        cur_mats = list(sm.get_editor_property("static_materials"))
        for idx, se in enumerate(cur_mats):
            imp = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
            m_obj = mats.get(imp) or (mats.get(entry["materials"][idx]) if idx < len(entry["materials"]) else mats["M_Def_Military_PBR"])
            if m_obj:
                se.set_editor_property("material_interface", m_obj)
        sm.set_editor_property("static_materials", cur_mats)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)

    unreal.EditorAssetLibrary.save_directory(DEF_PKG, only_if_is_dirty=True, recursive=False)
    print("DEFENSE_KIT_UE4_IMPORTED_OK=1 count={}".format(len(mf["meshes"])))


if __name__ == "__main__":
    import_defense_kit()
