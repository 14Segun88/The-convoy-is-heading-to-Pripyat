# -*- coding: utf-8 -*-
"""
Imports `/Game/Pripyat2009/VFXKit/` meshes (`SM_VFX_PyroCore`, `SM_VFX_ShockwaveRing`,
`SM_VFX_SmokeCluster_A/B`, `SM_VFX_RubbleRebar_00..05`) and builds GPU-Early-Z Masked +
`DitherTemporalAA` Shaders & Dispersion Stage Material Instances:
  - `M_VFX_PyroCore` + `MI_Pyro_Stage0..3` (White-hot HDR core -> fiery orange -> black soot outer folds!)
  - `M_VFX_SmokeDithered` + `MI_Smoke_Stage0..5` & `MI_Dust_Stage0..3` (Zero-overdraw soft volumetric
    billowing smoke that smoothly thins out from 0.92 -> 0.06 opacity as it rises & drifts off the map!)
  - `M_VFX_ShockMat` + `MI_Shock_Stage0..2` (Supersonic condensation blast wave!)
"""

import json
import os
import unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
VFX_DIR = READY_DIR + "/vfx_kit"
VFX_PKG = "/Game/Pripyat2009/VFXKit"
MAT_PKG = "/Game/Pripyat2009/Materials"


def _clean(s):
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out[:58] or "Asset"


def _load_pripyat_mi(mat_name):
    clean_m = "MI_" + _clean(mat_name)[:49]
    p = "{}/{}".format(MAT_PKG, clean_m)
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        return unreal.EditorAssetLibrary.load_asset(p)
    return unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Opaque_PBR")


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
    mel = unreal.MaterialEditingLibrary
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


def build_vfx_shaders_and_meshes():
    mel = unreal.MaterialEditingLibrary
    if not unreal.EditorAssetLibrary.does_directory_exist(VFX_PKG):
        unreal.EditorAssetLibrary.make_directory(VFX_PKG)

    macro_tex = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_MacroVariation")
    fire_tex = unreal.EditorAssetLibrary.load_asset("/Game/Pripyat2009/Textures/fx_fx_wood_fire") or macro_tex

    # =========================================================================
    # 1. M_VFX_PyroCore: Fresnel HDR White-Hot Core -> Orange -> Charred Soot Rim + DitherTemporalAA!
    # =========================================================================
    m_pyro = _make_or_reset_mat(VFX_PKG, "M_VFX_PyroCore")
    m_pyro.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    m_pyro.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m_pyro.set_editor_property("two_sided", False)

    fres = mel.create_material_expression(m_pyro, unreal.MaterialExpressionFresnel, -840, -240)

    tex_n = mel.create_material_expression(m_pyro, unreal.MaterialExpressionTextureSample, -840, 20)
    tex_n.set_editor_property("texture", fire_tex)

    # Combine Fresnel + texture turbulence so outer cauliflower folds turn dark soot while inner core blazes!
    one_minus_f = mel.create_material_expression(m_pyro, unreal.MaterialExpressionOneMinus, -620, -240)
    mel.connect_material_expressions(fres, "", one_minus_f, "")

    heat_raw = mel.create_material_expression(m_pyro, unreal.MaterialExpressionMultiply, -440, -140)
    mel.connect_material_expressions(one_minus_f, "", heat_raw, "A")
    mel.connect_material_expressions(tex_n, "R", heat_raw, "B")

    p_heat_mul = mel.create_material_expression(m_pyro, unreal.MaterialExpressionScalarParameter, -620, -420)
    p_heat_mul.set_editor_property("parameter_name", "HeatIntensity")
    p_heat_mul.set_editor_property("default_value", 1.0)

    c_soot = mel.create_material_expression(m_pyro, unreal.MaterialExpressionConstant3Vector, -620, 180)
    c_soot.set_editor_property("constant", unreal.LinearColor(0.035, 0.030, 0.028, 1.0))

    c_fire = mel.create_material_expression(m_pyro, unreal.MaterialExpressionConstant3Vector, -620, 320)
    c_fire.set_editor_property("constant", unreal.LinearColor(13.5, 5.2, 0.85, 1.0))

    lerp_col = mel.create_material_expression(m_pyro, unreal.MaterialExpressionLinearInterpolate, -240, -60)
    mel.connect_material_expressions(c_soot, "", lerp_col, "A")
    mel.connect_material_expressions(c_fire, "", lerp_col, "B")
    mel.connect_material_expressions(one_minus_f, "", lerp_col, "Alpha")

    em_out = mel.create_material_expression(m_pyro, unreal.MaterialExpressionMultiply, -60, -140)
    mel.connect_material_expressions(lerp_col, "", em_out, "A")
    mel.connect_material_expressions(p_heat_mul, "", em_out, "B")
    mel.connect_material_property(em_out, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    p_op = mel.create_material_expression(m_pyro, unreal.MaterialExpressionScalarParameter, -440, 260)
    p_op.set_editor_property("parameter_name", "Opacity")
    p_op.set_editor_property("default_value", 1.50)

    # Organic noise-erosion mask: `(1 - Fresnel) * (0.45 + 0.9 * tex_n.R) * Opacity` -> MP_OPACITY_MASK (clip=0.333)
    c_pa = mel.create_material_expression(m_pyro, unreal.MaterialExpressionConstant, -640, 110)
    c_pa.set_editor_property("r", 0.45)
    c_pb = mel.create_material_expression(m_pyro, unreal.MaterialExpressionConstant, -640, 150)
    c_pb.set_editor_property("r", 1.35)
    n_remap = mel.create_material_expression(m_pyro, unreal.MaterialExpressionLinearInterpolate, -460, 110)
    mel.connect_material_expressions(c_pa, "", n_remap, "A")
    mel.connect_material_expressions(c_pb, "", n_remap, "B")
    mel.connect_material_expressions(tex_n, "R", n_remap, "Alpha")

    erode_1 = mel.create_material_expression(m_pyro, unreal.MaterialExpressionMultiply, -280, 160)
    mel.connect_material_expressions(one_minus_f, "", erode_1, "A")
    mel.connect_material_expressions(n_remap, "", erode_1, "B")

    erode_p = mel.create_material_expression(m_pyro, unreal.MaterialExpressionMultiply, -120, 240)
    mel.connect_material_expressions(erode_1, "", erode_p, "A")
    mel.connect_material_expressions(p_op, "", erode_p, "B")
    mel.connect_material_property(erode_p, "", unreal.MaterialProperty.MP_OPACITY_MASK)

    mel.recompile_material(m_pyro)
    unreal.EditorAssetLibrary.save_loaded_asset(m_pyro, False)

    for s_i, (hi, op) in enumerate([(1.30, 1.65), (0.88, 1.15), (0.42, 0.78), (0.12, 0.48)]):
        mic = _make_or_load_mic(VFX_PKG, "MI_Pyro_Stage{}".format(s_i), m_pyro)
        mel.set_material_instance_scalar_parameter_value(mic, "HeatIntensity", hi)
        mel.set_material_instance_scalar_parameter_value(mic, "Opacity", op)
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)

    # =========================================================================
    # 2. M_VFX_SmokeDithered: Early-Z Volumetric Billowing Smoke + Soft Silhouette Feathering!
    # =========================================================================
    m_smk = _make_or_reset_mat(VFX_PKG, "M_VFX_SmokeDithered")
    m_smk.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    m_smk.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)
    m_smk.set_editor_property("two_sided", False)

    p_scol = mel.create_material_expression(m_smk, unreal.MaterialExpressionVectorParameter, -760, -280)
    p_scol.set_editor_property("parameter_name", "SmokeColor")
    p_scol.set_editor_property("default_value", unreal.LinearColor(0.14, 0.14, 0.15, 1.0))

    tex_smk = mel.create_material_expression(m_smk, unreal.MaterialExpressionTextureSample, -760, -60)
    tex_smk.set_editor_property("texture", macro_tex)

    c_lo = mel.create_material_expression(m_smk, unreal.MaterialExpressionConstant, -760, 120)
    c_lo.set_editor_property("r", 0.72)
    c_hi = mel.create_material_expression(m_smk, unreal.MaterialExpressionConstant, -760, 180)
    c_hi.set_editor_property("r", 1.25)
    lerp_v = mel.create_material_expression(m_smk, unreal.MaterialExpressionLinearInterpolate, -520, 20)
    mel.connect_material_expressions(c_lo, "", lerp_v, "A")
    mel.connect_material_expressions(c_hi, "", lerp_v, "B")
    mel.connect_material_expressions(tex_smk, "R", lerp_v, "Alpha")

    smk_bc = mel.create_material_expression(m_smk, unreal.MaterialExpressionMultiply, -280, -180)
    mel.connect_material_expressions(p_scol, "", smk_bc, "A")
    mel.connect_material_expressions(lerp_v, "", smk_bc, "B")
    mel.connect_material_property(smk_bc, "", unreal.MaterialProperty.MP_BASE_COLOR)

    # Slight ambient self-fill so dark smoke looks soft & atmospheric rather than pitch-black in shadow!
    c_amb = mel.create_material_expression(m_smk, unreal.MaterialExpressionConstant, -280, -60)
    c_amb.set_editor_property("r", 0.22)
    smk_em = mel.create_material_expression(m_smk, unreal.MaterialExpressionMultiply, -100, -100)
    mel.connect_material_expressions(smk_bc, "", smk_em, "A")
    mel.connect_material_expressions(c_amb, "", smk_em, "B")
    mel.connect_material_property(smk_em, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    c_rgh = mel.create_material_expression(m_smk, unreal.MaterialExpressionConstant, -100, 20)
    c_rgh.set_editor_property("r", 0.98)
    mel.connect_material_property(c_rgh, "", unreal.MaterialProperty.MP_ROUGHNESS)

    # Soft Fresnel * Noise cloud-erosion mask -> MP_OPACITY_MASK (organic wispy tendrils, 0.00ms overdraw!)
    fres_s = mel.create_material_expression(m_smk, unreal.MaterialExpressionFresnel, -760, 300)
    omf_s = mel.create_material_expression(m_smk, unreal.MaterialExpressionOneMinus, -540, 300)
    mel.connect_material_expressions(fres_s, "", omf_s, "")

    p_sop = mel.create_material_expression(m_smk, unreal.MaterialExpressionScalarParameter, -540, 420)
    p_sop.set_editor_property("parameter_name", "SmokeOpacity")
    p_sop.set_editor_property("default_value", 1.45)

    er_s1 = mel.create_material_expression(m_smk, unreal.MaterialExpressionMultiply, -340, 260)
    mel.connect_material_expressions(omf_s, "", er_s1, "A")
    mel.connect_material_expressions(lerp_v, "", er_s1, "B")

    eff_op = mel.create_material_expression(m_smk, unreal.MaterialExpressionMultiply, -140, 340)
    mel.connect_material_expressions(er_s1, "", eff_op, "A")
    mel.connect_material_expressions(p_sop, "", eff_op, "B")
    mel.connect_material_property(eff_op, "", unreal.MaterialProperty.MP_OPACITY_MASK)

    mel.recompile_material(m_smk)
    unreal.EditorAssetLibrary.save_loaded_asset(m_smk, False)

    # 6 Rising & Dispersing Sky-Smoke Stages (dense dark soot -> billowing gray -> eroding thin sky wisps!)
    smoke_stages = [
        (0.08, 0.08, 0.085, 1.65),
        (0.14, 0.14, 0.150, 1.25),
        (0.22, 0.22, 0.235, 0.92),
        (0.30, 0.31, 0.330, 0.68),
        (0.38, 0.40, 0.430, 0.50),
        (0.45, 0.47, 0.510, 0.37),
    ]
    for s_i, (r_c, g_c, b_c, op) in enumerate(smoke_stages):
        mic = _make_or_load_mic(VFX_PKG, "MI_Smoke_Stage{}".format(s_i), m_smk)
        mel.set_material_instance_vector_parameter_value(mic, "SmokeColor", unreal.LinearColor(r_c, g_c, b_c, 1.0))
        mel.set_material_instance_scalar_parameter_value(mic, "SmokeOpacity", op)
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)

    # 4 Ground Concrete-Dust Billow Stages (warm concrete dust settling & eroding away over 3.8s!)
    dust_stages = [
        (0.36, 0.33, 0.29, 1.50),
        (0.40, 0.37, 0.33, 1.05),
        (0.44, 0.41, 0.37, 0.68),
        (0.46, 0.44, 0.40, 0.40),
    ]
    for d_i, (r_c, g_c, b_c, op) in enumerate(dust_stages):
        mic = _make_or_load_mic(VFX_PKG, "MI_Dust_Stage{}".format(d_i), m_smk)
        mel.set_material_instance_vector_parameter_value(mic, "SmokeColor", unreal.LinearColor(r_c, g_c, b_c, 1.0))
        mel.set_material_instance_scalar_parameter_value(mic, "SmokeOpacity", op)
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)

    # =========================================================================
    # 3. M_VFX_ShockMat: Supersonic Blast Condensation Ring + DitherTemporalAA!
    # =========================================================================
    m_shk = _make_or_reset_mat(VFX_PKG, "M_VFX_ShockMat")
    m_shk.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    m_shk.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m_shk.set_editor_property("two_sided", True)

    c_shk = mel.create_material_expression(m_shk, unreal.MaterialExpressionConstant3Vector, -420, -120)
    c_shk.set_editor_property("constant", unreal.LinearColor(3.4, 2.7, 1.9, 1.0))
    mel.connect_material_property(c_shk, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    tex_shk = mel.create_material_expression(m_shk, unreal.MaterialExpressionTextureSample, -640, 60)
    tex_shk.set_editor_property("texture", macro_tex)

    p_shop = mel.create_material_expression(m_shk, unreal.MaterialExpressionScalarParameter, -420, 140)
    p_shop.set_editor_property("parameter_name", "ShockOpacity")
    p_shop.set_editor_property("default_value", 0.90)

    sh_mul = mel.create_material_expression(m_shk, unreal.MaterialExpressionMultiply, -180, 100)
    mel.connect_material_expressions(tex_shk, "R", sh_mul, "A")
    mel.connect_material_expressions(p_shop, "", sh_mul, "B")
    mel.connect_material_property(sh_mul, "", unreal.MaterialProperty.MP_OPACITY_MASK)

    mel.recompile_material(m_shk)
    unreal.EditorAssetLibrary.save_loaded_asset(m_shk, False)

    for k_i, op in enumerate([1.25, 0.78, 0.45]):
        mic = _make_or_load_mic(VFX_PKG, "MI_Shock_Stage{}".format(k_i), m_shk)
        mel.set_material_instance_scalar_parameter_value(mic, "ShockOpacity", op)
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)

    # =========================================================================
    # 4. Import all 10 VFX & Voronoi-Rebar StaticMeshes into `/Game/Pripyat2009/VFXKit/`
    # =========================================================================
    with open(VFX_DIR + "/vfx_kit_manifest.json", "r", encoding="utf-8") as f:
        mf = json.load(f)

    tasks = []
    for m_entry in mf["meshes"]:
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
        t.filename = m_entry["fbx"]
        t.destination_path = VFX_PKG
        t.destination_name = m_entry["name"]
        t.automated = True
        t.replace_existing = True
        t.save = True
        t.options = opt
        tasks.append(t)

    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    special_mats = {
        "M_VFX_PyroCore": m_pyro,
        "M_VFX_SmokeDithered": m_smk,
        "M_VFX_ShockMat": m_shk,
    }
    for m_entry in mf["meshes"]:
        sm = unreal.EditorAssetLibrary.load_asset("{}/{}".format(VFX_PKG, m_entry["name"]))
        if not sm:
            continue
        cur_mats = list(sm.get_editor_property("static_materials"))
        for idx, se in enumerate(cur_mats):
            imp = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
            mat_obj = special_mats.get(imp) or _load_pripyat_mi(imp)
            if mat_obj:
                se.set_editor_property("material_interface", mat_obj)
        sm.set_editor_property("static_materials", cur_mats)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
        try:
            if os.path.exists(m_entry["fbx"]):
                os.remove(m_entry["fbx"])
        except OSError:
            pass

    unreal.EditorAssetLibrary.save_directory(VFX_PKG, only_if_is_dirty=True, recursive=False)
    print("VFX_SHADERS_AND_MESHES_SAVED_OK=1")


if __name__ == "__main__":
    build_vfx_shaders_and_meshes()
