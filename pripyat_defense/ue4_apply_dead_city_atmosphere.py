# -*- coding: utf-8 -*-
"""
Headless UE 4.27 Dead-City Atmosphere, Shaders & HISM Overgrowth Builder (`ue4_apply_dead_city_atmosphere.py`):
Must remain Python 3.7.7 compatible (UE 4.27 embedded Python).
  1. Re-imports 12 upgraded `trees_trees_*` foliage/needle textures + DirectX normals into Pripyat2009.
  2. Imports DeadCityKit textures (`BirchBranch`, `WildShrub`, `PineBranch`, `WildSedgeGrass`, `CloudShadow_Tile`)
     and 4 Blender FBX overgrowth meshes (`YoungBirch`, `PineSapling`, `WildShrub`, `AsphaltGrass`) with 3-tier LODs.
  3. Rebuilds `M_Master_Pri_FoliageWind_PBR` (`MSM_TWO_SIDED_FOLIAGE`, subsurface glow, macro tint, 0-38m GPU breeze)
     and updates tree/grass/deadcity MaterialInstanceConstants.
  4. Rebuilds dynamic 2-layer `M_Zone_SkyDome` + `M_Zone_CloudLightFunc`.
  5. Opens `/Game/FlyingCPP/Maps/PripyatP6NativeMap`, restores P6 roof foliage & tree shadows, spawns
     `APripyatOvergrowthActor` (`Pripyat_P6_DeadCity_Overgrowth`) with 5 HISM components across P6 courtyards,
     asphalt cracks, and building roofs, and saves the map.
"""
import json
import math
import os
import random
import stat
import unreal

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
TEX_DIR = os.path.join(READY_DIR, "textures")
NORM_DIR = os.path.join(READY_DIR, "normals")
KIT_DIR = os.path.join(READY_DIR, "dead_city_kit")
KIT_TEX_DIR = os.path.join(KIT_DIR, "textures")
KIT_AUDIO_DIR = os.path.join(READY_DIR, "ak47_kit")
BREACH_AUDIO_DIR = os.path.join(READY_DIR, "audio")
SCENARIO_JSON = r"D:\AirSim_UE4\Projects\DroneFactorySim\Configs\PripyatP6\p6_garrison_and_buildings.json"

TEX_PKG = "/Game/Pripyat2009/Textures"
NORM_PKG = "/Game/Pripyat2009/Normals"
MAT_PKG = "/Game/Pripyat2009/Materials"
AK_AUDIO_PKG = "/Game/Pripyat2009/AK47Kit"
AUDIO_PKG = "/Game/Pripyat2009/Audio"

KIT_PKG = "/Game/Pripyat2009/DeadCityKit"
KIT_TEX_PKG = KIT_PKG + "/Textures"
KIT_MAT_PKG = KIT_PKG + "/Materials"
KIT_MESH_PKG = KIT_PKG + "/Meshes"

FLORA_12 = [
    "trees_trees_vetkagreen1_dead.png",
    "trees_trees_vetkagreen3_dead.png",
    "trees_trees_vetkagreen5_dead.png",
    "trees_trees_vetkabig_dead.png",
    "trees_trees_dub_dead.png",
    "trees_trees_sosna_dead.png",
    "trees_trees_sosna_low_dead.png",
    "trees_trees_elka_dead.png",
    "trees_trees_vetkasux2_dead.png",
    "trees_trees_elka_sux_dead.png",
    "trees_trees_sosna_sux_dead.png",
    "trees_trees_sosna_sux_low_dead.png",
]


def _clean(s):
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Tex"


def _try_set(obj, prop, val):
    try:
        obj.set_editor_property(prop, val)
        return True
    except Exception:
        return False


def _clear_readonly(folder):
    if not os.path.isdir(folder):
        return
    for root, _, files in os.walk(folder):
        for fn in files:
            try:
                os.chmod(os.path.join(root, fn), stat.S_IWRITE | stat.S_IREAD)
            except Exception:
                pass


def _make_import_task(src_path, pkg_dir, asset_name):
    t = unreal.AssetImportTask()
    t.filename = src_path.replace("\\", "/")
    t.destination_path = pkg_dir
    t.destination_name = asset_name
    t.automated = True
    t.replace_existing = True
    t.save = False
    return t


def _custom_in(name):
    ci = unreal.CustomInput()
    ci.set_editor_property("input_name", name)
    return ci


def _apply_3tier_foliage_lods(sm):
    try:
        specs = ((1.0, 1.0), (0.48, 0.28), (0.22, 0.10))
        reds = []
        for pct, scr in specs:
            rs = unreal.EditorScriptingMeshReductionSettings()
            rs.percent_triangles = float(pct)
            rs.screen_size = float(scr)
            reds.append(rs)
        opts = unreal.EditorScriptingMeshReductionOptions()
        opts.auto_compute_lod_screen_size = False
        opts.reduction_settings = reds
        unreal.EditorStaticMeshLibrary.set_lods(sm, opts)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
        return True
    except Exception as exc:
        unreal.log_warning("[DeadCity] LOD setup warning on %s: %s" % (sm.get_name(), exc))
        return False


def _import_all_flora_and_kit():
    eal = unreal.EditorAssetLibrary
    for d in (KIT_PKG, KIT_TEX_PKG, KIT_MAT_PKG, KIT_MESH_PKG):
        if not eal.does_directory_exist(d):
            eal.make_directory(d)

    tasks = []
    srgb_tex = []
    norm_tex = []
    lin_tex = []

    # 1. Re-import upgraded 12 Pripyat branch/needle textures & normals
    for fn in FLORA_12:
        stem = os.path.splitext(fn)[0]
        sd = os.path.join(TEX_DIR, fn)
        tn = "T_" + _clean(stem)[:52]
        if os.path.exists(sd):
            tasks.append(_make_import_task(sd, TEX_PKG, tn))
            srgb_tex.append((TEX_PKG, tn))
        sn = os.path.join(NORM_DIR, stem + "_pbr_n.png")
        nn = "TN_" + _clean(stem + "_pbr_n")[:50]
        if os.path.exists(sn):
            tasks.append(_make_import_task(sn, NORM_PKG, nn))
            norm_tex.append((NORM_PKG, nn))

    # 2. Import DeadCityKit botanical atlases + seamless cloud tile
    kit_pairs = [
        ("T_Pri_BirchBranch_Atlas_D.png", "T_Pri_BirchBranch_Atlas_N.png"),
        ("T_Pri_WildShrub_Atlas_D.png", "T_Pri_WildShrub_Atlas_N.png"),
        ("T_Pri_PineBranch_Atlas_D.png", "T_Pri_PineBranch_Atlas_N.png"),
        ("T_Pri_WildSedgeGrass_D.png", "T_Pri_WildSedgeGrass_N.png"),
        ("T_Pri_FallenLeaves_D.png", "T_Pri_FallenLeaves_N.png"),
    ]
    for d_fn, n_fn in kit_pairs:
        sd = os.path.join(KIT_TEX_DIR, d_fn)
        dn = os.path.splitext(d_fn)[0]
        if os.path.exists(sd):
            tasks.append(_make_import_task(sd, KIT_TEX_PKG, dn))
            srgb_tex.append((KIT_TEX_PKG, dn))
        sn = os.path.join(KIT_TEX_DIR, n_fn)
        nn = os.path.splitext(n_fn)[0]
        if os.path.exists(sn):
            tasks.append(_make_import_task(sn, KIT_TEX_PKG, nn))
            norm_tex.append((KIT_TEX_PKG, nn))

    cld_path = os.path.join(KIT_TEX_DIR, "T_Pri_CloudShadow_Tile.png")
    if os.path.exists(cld_path):
        tasks.append(_make_import_task(cld_path, KIT_TEX_PKG, "T_Pri_CloudShadow_Tile"))
        lin_tex.append((KIT_TEX_PKG, "T_Pri_CloudShadow_Tile"))

    pano_path = os.path.join(KIT_TEX_DIR, "T_Pri_OvercastSoil_PureSky_4K.png")
    if os.path.exists(pano_path):
        tasks.append(_make_import_task(pano_path, KIT_TEX_PKG, "T_Pri_OvercastSoil_PureSky_4K"))
        srgb_tex.append((KIT_TEX_PKG, "T_Pri_OvercastSoil_PureSky_4K"))

    hdr_path = os.path.join(KIT_TEX_DIR, "T_Pri_OvercastSoil_Cube.hdr")
    if os.path.exists(hdr_path):
        tasks.append(_make_import_task(hdr_path, KIT_TEX_PKG, "T_Pri_OvercastSoil_Cube"))

    unreal.log("[DeadCity] Importing %d foliage & cloud textures..." % len(tasks))
    if tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    cube_asset = eal.load_asset("%s/T_Pri_OvercastSoil_Cube" % KIT_TEX_PKG)
    if cube_asset:
        _try_set(cube_asset, "never_stream", False)
        eal.save_loaded_asset(cube_asset, False)

    for pkg, nm in srgb_tex:
        t = eal.load_asset("%s/%s" % (pkg, nm))
        if t:
            t.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
            t.set_editor_property("srgb", True)
            t.set_editor_property("never_stream", False)
            if nm == "T_Pri_OvercastSoil_PureSky_4K":
                _try_set(t, "address_x", unreal.TextureAddress.TA_WRAP)
                _try_set(t, "address_y", unreal.TextureAddress.TA_CLAMP)
            else:
                _try_set(t, "mip_gen_settings", unreal.TextureMipGenSettings.TMGS_SHARPEN4)
            eal.save_loaded_asset(t, False)

    for pkg, nm in norm_tex:
        t = eal.load_asset("%s/%s" % (pkg, nm))
        if t:
            t.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            t.set_editor_property("srgb", False)
            t.set_editor_property("never_stream", False)
            eal.save_loaded_asset(t, False)

    for pkg, nm in lin_tex:
        t = eal.load_asset("%s/%s" % (pkg, nm))
        if t:
            t.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
            t.set_editor_property("srgb", False)
            t.set_editor_property("never_stream", False)
            eal.save_loaded_asset(t, False)

    # 3. Import 5 Blender FBX meshes preserving custom spherical canopy normals + 3-tier LODs + CPU access
    mesh_names = [
        "SM_Pri_YoungBirch",
        "SM_Pri_PineSapling",
        "SM_Pri_WildShrub",
        "SM_Pri_AsphaltGrass",
        "SM_Pri_FallenLeafCluster",
    ]
    meshes = {}
    for mname in mesh_names:
        fbx = os.path.join(KIT_DIR, mname + ".fbx")
        if not os.path.exists(fbx):
            raise RuntimeError("Missing FBX: " + fbx)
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
        opt.static_mesh_import_data.import_uniform_scale = 1.0

        t = unreal.AssetImportTask()
        t.filename = fbx.replace("\\", "/")
        t.destination_path = KIT_MESH_PKG
        t.destination_name = mname
        t.automated = True
        t.replace_existing = True
        t.save = False
        t.options = opt
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

        sm = eal.load_asset("%s/%s" % (KIT_MESH_PKG, mname))
        if sm:
            if mname != "SM_Pri_FallenLeafCluster":
                _apply_3tier_foliage_lods(sm)
            try:
                unreal.EditorStaticMeshLibrary.set_allow_cpu_access(sm, True)
            except Exception:
                pass
            _try_set(sm, "allow_cpu_access", True)
            eal.save_loaded_asset(sm, False)
            meshes[mname] = sm
    unreal.log("[DeadCity] Imported & LOD-baked %d foliage/leaf meshes." % len(meshes))
    return meshes


def _reimport_volumetric_audio():
    eal = unreal.EditorAssetLibrary
    loop_names = set([
        "SFX_War_City_Ambience_Loop",
        "SFX_FPV_Acro_Loop",
        "SFX_FPV_Terrifying_Loop",
        "SFX_Mothership_Heavy_Loop",
        "SFX_Recon_Flight_Loop",
        "SFX_Recon_Hover_Loop",
    ])
    ak_existing = set()
    if eal.does_directory_exist(AK_AUDIO_PKG):
        for ap in eal.list_assets(AK_AUDIO_PKG, recursive=False):
            ak_existing.add(ap.split("/")[-1].split(".")[0])

    tasks = []
    targets = []
    for folder in (KIT_AUDIO_DIR, BREACH_AUDIO_DIR):
        if not os.path.isdir(folder):
            continue
        for fn in sorted(os.listdir(folder)):
            if not fn.lower().endswith(".wav"):
                continue
            stem = os.path.splitext(fn)[0]
            pkg = AK_AUDIO_PKG if (stem in ak_existing) else AUDIO_PKG
            src = os.path.join(folder, fn).replace("\\", "/")
            t = unreal.AssetImportTask()
            t.filename = src
            t.destination_path = pkg
            t.destination_name = stem
            t.automated = True
            t.replace_existing = True
            t.save = False
            tasks.append(t)
            targets.append((pkg, stem))

    if tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)
    saved = 0
    for pkg, stem in targets:
        sw = eal.load_asset("%s/%s" % (pkg, stem))
        if sw:
            if stem in loop_names:
                _try_set(sw, "looping", True)
            eal.save_loaded_asset(sw, False)
            saved += 1
    unreal.log("[DeadCity] Re-imported & saved %d volumetric 3D/wide-stereo SoundWaves." % saved)


def _ensure_blast_mpc_and_hdr_tracers():
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary

    # 1. MaterialParameterCollection MPC_PripyatBlastWave (4 simultaneous 15m blast waves)
    mpc_path = "%s/MPC_PripyatBlastWave" % MAT_PKG
    if eal.does_asset_exist(mpc_path):
        mpc = eal.load_asset(mpc_path)
    else:
        mpc = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            "MPC_PripyatBlastWave",
            MAT_PKG,
            unreal.MaterialParameterCollection,
            unreal.MaterialParameterCollectionFactoryNew(),
        )
    sp_time = unreal.CollectionScalarParameter()
    sp_time.set_editor_property("parameter_name", unreal.Name("BlastTime"))
    sp_time.set_editor_property("default_value", 0.0)
    mpc.set_editor_property("scalar_parameters", [sp_time])

    vec_params = []
    for nm in ("Blast0", "Blast1", "Blast2", "Blast3"):
        vp = unreal.CollectionVectorParameter()
        vp.set_editor_property("parameter_name", unreal.Name(nm))
        vp.set_editor_property("default_value", unreal.LinearColor(0.0, 0.0, 0.0, -100.0))
        vec_params.append(vp)
    vp_pw = unreal.CollectionVectorParameter()
    vp_pw.set_editor_property("parameter_name", unreal.Name("BlastPowers"))
    vp_pw.set_editor_property("default_value", unreal.LinearColor(0.0, 0.0, 0.0, 0.0))
    vec_params.append(vp_pw)
    mpc.set_editor_property("vector_parameters", vec_params)
    eal.save_loaded_asset(mpc, False)

    # 2. High-Visibility Unlit HDR Emissive Tracers (bloom threshold = 1.35)
    tracer_specs = [
        ("M_VFX_Tracer_AK_HDR", unreal.LinearColor(4.5, 24.0, 5.2, 1.0)),
        ("M_VFX_Tracer_AA_HDR", unreal.LinearColor(28.0, 14.5, 2.8, 1.0)),
    ]
    for m_name, hdr_col in tracer_specs:
        mp = "%s/%s" % (MAT_PKG, m_name)
        if eal.does_asset_exist(mp):
            mt = eal.load_asset(mp)
        else:
            mt = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
                m_name, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
            )
        mel.delete_all_material_expressions(mt)
        mt.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
        mt.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
        unreal.PripyatOvergrowthActor.enable_material_instanced_usage(mt)
        ce = mel.create_material_expression(mt, unreal.MaterialExpressionConstant3Vector, -360, 0)
        ce.set_editor_property("constant", hdr_col)
        mel.connect_material_property(ce, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
        mel.recompile_material(mt)
        eal.save_loaded_asset(mt, False)

    unreal.log("[DeadCity] Built MPC_PripyatBlastWave + M_VFX_Tracer_AK_HDR & M_VFX_Tracer_AA_HDR.")
    return mpc


def _create_mpc_node(mat, mpc, param_name, x, y):
    expr = unreal.MaterialEditingLibrary.create_material_expression(
        mat, unreal.MaterialExpressionCollectionParameter, x, y
    )
    expr.set_editor_property("collection", mpc)
    expr.set_editor_property("parameter_name", unreal.Name(param_name))
    return expr


def _rebuild_foliage_wind_master(mpc):
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary

    mpath = "%s/M_Master_Pri_FoliageWind_PBR" % MAT_PKG
    if eal.does_asset_exist(mpath):
        m = eal.load_asset(mpath)
        mel.delete_all_material_expressions(m)
    else:
        m = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            "M_Master_Pri_FoliageWind_PBR", MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
        )

    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_TWO_SIDED_FOLIAGE)
    m.set_editor_property("two_sided", True)
    _try_set(m, "opacity_mask_clip_value", 0.32)

    def_tex = eal.load_asset("%s/T_Pri_BirchBranch_Atlas_D" % KIT_TEX_PKG) or eal.load_asset("%s/T_trees_trees_vetkagreen1_dead" % TEX_PKG)
    def_nor = eal.load_asset("%s/T_Pri_BirchBranch_Atlas_N" % KIT_TEX_PKG) or eal.load_asset("%s/TN_trees_trees_vetkagreen1_dead_pbr_n" % NORM_PKG)
    macro_var = eal.load_asset("/Game/StarterContent/Textures/T_MacroVariation")

    fd = mel.create_material_expression(m, unreal.MaterialExpressionTextureSampleParameter2D, -900, -260)
    fd.set_editor_property("parameter_name", "BaseTex")
    if def_tex:
        fd.set_editor_property("texture", def_tex)

    p_tint = mel.create_material_expression(m, unreal.MaterialExpressionVectorParameter, -900, -40)
    p_tint.set_editor_property("parameter_name", "FoliageTint")
    p_tint.set_editor_property("default_value", unreal.LinearColor(1.0, 1.0, 1.0, 1.0))

    col_tinted = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -560, -220)
    mel.connect_material_expressions(fd, "RGB", col_tinted, "A")
    mel.connect_material_expressions(p_tint, "", col_tinted, "B")

    wp = mel.create_material_expression(m, unreal.MaterialExpressionWorldPosition, -1240, 540)
    cam = mel.create_material_expression(m, unreal.MaterialExpressionCameraPositionWS, -1240, 660)

    if macro_var:
        c_wuv = mel.create_material_expression(m, unreal.MaterialExpressionCustom, -1020, -460)
        c_wuv.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT2)
        c_wuv.set_editor_property("inputs", [_custom_in("WP")])
        c_wuv.set_editor_property("code", "return WP.xy * 0.00045;")
        mel.connect_material_expressions(wp, "", c_wuv, "WP")

        mac_s = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -820, -460)
        mac_s.set_editor_property("texture", macro_var)
        mel.connect_material_expressions(c_wuv, "", mac_s, "UVs")

        c_a = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -820, -640)
        c_a.set_editor_property("constant", unreal.LinearColor(0.82, 0.92, 0.78, 1.0))
        c_b = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -820, -560)
        c_b.set_editor_property("constant", unreal.LinearColor(1.02, 0.88, 0.72, 1.0))
        mac_lp = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -600, -500)
        mel.connect_material_expressions(c_a, "", mac_lp, "A")
        mel.connect_material_expressions(c_b, "", mac_lp, "B")
        mel.connect_material_expressions(mac_s, "R", mac_lp, "Alpha")

        col_fin = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -340, -260)
        mel.connect_material_expressions(col_tinted, "", col_fin, "A")
        mel.connect_material_expressions(mac_lp, "", col_fin, "B")
    else:
        col_fin = col_tinted

    mel.connect_material_property(col_fin, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(fd, "A", unreal.MaterialProperty.MP_OPACITY_MASK)

    # Warm translucent subsurface glow so canopy backsides are vibrant, never black
    p_sub = mel.create_material_expression(m, unreal.MaterialExpressionVectorParameter, -560, -20)
    p_sub.set_editor_property("parameter_name", "SubsurfaceTint")
    p_sub.set_editor_property("default_value", unreal.LinearColor(0.32, 0.38, 0.15, 1.0))
    sub_mul = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -240, -60)
    mel.connect_material_expressions(col_fin, "", sub_mul, "A")
    mel.connect_material_expressions(p_sub, "", sub_mul, "B")
    mel.connect_material_property(sub_mul, "", unreal.MaterialProperty.MP_SUBSURFACE_COLOR)

    # Soft upward canopy normal blend (0.42 tangent perturbation + flat Z)
    fn = mel.create_material_expression(m, unreal.MaterialExpressionTextureSampleParameter2D, -900, 180)
    fn.set_editor_property("parameter_name", "BaseNormal")
    fn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    if def_nor:
        fn.set_editor_property("texture", def_nor)

    fn_rg = mel.create_material_expression(m, unreal.MaterialExpressionComponentMask, -660, 180)
    fn_rg.set_editor_property("r", True); fn_rg.set_editor_property("g", True)
    fn_rg.set_editor_property("b", False); fn_rg.set_editor_property("a", False)
    mel.connect_material_expressions(fn, "RGB", fn_rg, "")

    c_nstr = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -660, 290)
    c_nstr.set_editor_property("r", 0.42)
    fn_sc = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -480, 210)
    mel.connect_material_expressions(fn_rg, "", fn_sc, "A")
    mel.connect_material_expressions(c_nstr, "", fn_sc, "B")

    c_nz = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -480, 310)
    c_nz.set_editor_property("r", 1.0)
    fn_app = mel.create_material_expression(m, unreal.MaterialExpressionAppendVector, -300, 220)
    mel.connect_material_expressions(fn_sc, "", fn_app, "A")
    mel.connect_material_expressions(c_nz, "", fn_app, "B")

    fn_norm = mel.create_material_expression(m, unreal.MaterialExpressionNormalize, -140, 220)
    mel.connect_material_expressions(fn_app, "", fn_norm, "")
    mel.connect_material_property(fn_norm, "", unreal.MaterialProperty.MP_NORMAL)

    fr = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -340, 40)
    fr.set_editor_property("parameter_name", "RoughnessDark")
    fr.set_editor_property("default_value", 0.72)
    mel.connect_material_property(fr, "", unreal.MaterialProperty.MP_ROUGHNESS)

    fsp = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -340, 110)
    fsp.set_editor_property("r", 0.16)
    mel.connect_material_property(fsp, "", unreal.MaterialProperty.MP_SPECULAR)

    # Distance-gated vertex breeze (0-38m only) + 15m artillery/FPV shockwave shake up to 450m from camera
    tm = mel.create_material_expression(m, unreal.MaterialExpressionTime, -1240, 760)
    uv = mel.create_material_expression(m, unreal.MaterialExpressionTextureCoordinate, -1240, 840)
    p_wstr = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -1240, 920)
    p_wstr.set_editor_property("parameter_name", "WindIntensity")
    p_wstr.set_editor_property("default_value", 0.28)
    p_shk = mel.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -1240, 1000)
    p_shk.set_editor_property("parameter_name", "ShockwaveScale")
    p_shk.set_editor_property("default_value", 1.0)

    n_bt = _create_mpc_node(m, mpc, "BlastTime", -1240, 1080)
    n_b0 = _create_mpc_node(m, mpc, "Blast0", -1240, 1160)
    n_b1 = _create_mpc_node(m, mpc, "Blast1", -1240, 1240)
    n_b2 = _create_mpc_node(m, mpc, "Blast2", -1240, 1320)
    n_b3 = _create_mpc_node(m, mpc, "Blast3", -1240, 1400)
    n_bp = _create_mpc_node(m, mpc, "BlastPowers", -1240, 1480)

    c_wind = mel.create_material_expression(m, unreal.MaterialExpressionCustom, -820, 880)
    c_wind.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    c_wind.set_editor_property(
        "inputs",
        [
            _custom_in("WP"), _custom_in("CamWS"), _custom_in("T"), _custom_in("UV"),
            _custom_in("WStr"), _custom_in("Scl"), _custom_in("BT"),
            _custom_in("B0"), _custom_in("B1"), _custom_in("B2"), _custom_in("B3"), _custom_in("BP"),
        ],
    )
    c_wind.set_editor_property(
        "code",
        "float d = distance(CamWS, WP);\n"
        "float3 wpo = float3(0.0, 0.0, 0.0);\n"
        "float fade = saturate((3800.0 - d) / 1300.0);\n"
        "if (fade > 0.001 && WStr > 0.001) {\n"
        "  float tip = saturate(1.0 - UV.y);\n"
        "  float ph = T * 1.85 + (WP.x * 0.007 + WP.y * 0.005);\n"
        "  float gust = sin(ph) + 0.45 * sin(ph * 2.3 + 1.3);\n"
        "  float amp = fade * (tip * tip) * WStr * 18.0;\n"
        "  wpo += float3(gust * amp, gust * 0.65 * amp, -abs(gust) * 0.18 * amp);\n"
        "}\n"
        "if (Scl > 0.001 && d < 55000.0) {\n"
        "  float4 bl[4] = { B0, B1, B2, B3 };\n"
        "  float pw[4] = { BP.x, BP.y, BP.z, BP.w };\n"
        "  float rootLock = (WP.z > 2400.0) ? saturate((WP.z - 2900.0) / 220.0) : saturate((WP.z + 40.0) / 460.0);\n"
        "  float hLev = 0.36 + 0.64 * rootLock;\n"
        "  for (int k = 0; k < 4; ++k) {\n"
        "    float pk = pw[k];\n"
        "    float age = BT.x - bl[k].w;\n"
        "    if (pk > 0.01 && age >= 0.0 && age < 3.8) {\n"
        "      float d2 = length(WP.xy - bl[k].xy);\n"
        "      float dz = abs(WP.z - bl[k].z);\n"
        "      if (d2 < 1650.0 && dz < 3200.0) {\n"
        "        float rT = saturate((1650.0 - d2) / 1400.0);\n"
        "        float rFall = rT * rT * (3.0 - 2.0 * rT);\n"
        "        float zFall = saturate((3200.0 - dz) / 1600.0);\n"
        "        float falloff = rFall * zFall;\n"
        "        float2 dir = (d2 > 1.0) ? ((WP.xy - bl[k].xy) / d2) : float2(1.0, 0.0);\n"
        "        float swayEnv = exp(-age * 1.05) * pk * Scl * hLev;\n"
        "        float shove = max(0.0, 1.0 - age * 2.1) * 92.0;\n"
        "        float trunkWhip = sin(age * 21.36 - d2 * 0.006) * 84.0;\n"
        "        float rustle = sin(age * 86.0 + WP.x * 0.045 + WP.y * 0.045) * exp(-age * 1.65) * 26.0;\n"
        "        float ampXY = falloff * swayEnv * (shove + trunkWhip + rustle);\n"
        "        float ampZ = falloff * swayEnv * (-abs(shove + trunkWhip) * 0.16 + rustle * 0.45);\n"
        "        wpo += float3(dir.x * ampXY, dir.y * ampXY, ampZ);\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "}\n"
        "return wpo;",
    )
    mel.connect_material_expressions(wp, "", c_wind, "WP")
    mel.connect_material_expressions(cam, "", c_wind, "CamWS")
    mel.connect_material_expressions(tm, "", c_wind, "T")
    mel.connect_material_expressions(uv, "", c_wind, "UV")
    mel.connect_material_expressions(p_wstr, "", c_wind, "WStr")
    mel.connect_material_expressions(p_shk, "", c_wind, "Scl")
    mel.connect_material_expressions(n_bt, "", c_wind, "BT")
    mel.connect_material_expressions(n_b0, "", c_wind, "B0")
    mel.connect_material_expressions(n_b1, "", c_wind, "B1")
    mel.connect_material_expressions(n_b2, "", c_wind, "B2")
    mel.connect_material_expressions(n_b3, "", c_wind, "B3")
    mel.connect_material_expressions(n_bp, "", c_wind, "BP")
    unreal.PripyatOvergrowthActor.connect_material_wpo(m, c_wind)

    mel.recompile_material(m)
    eal.save_loaded_asset(m, False)
    unreal.log("[DeadCity] Rebuilt M_Master_Pri_FoliageWind_PBR with TwoSidedFoliage, GPU breeze & 15m blast shake.")
    return m


def _rebuild_tree_bark_master(mpc):
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary
    opa_path = "%s/M_Master_Pri_Opaque_PBR" % MAT_PKG
    bark_path = "%s/M_Master_Pri_TreeBark_PBR" % MAT_PKG
    if eal.does_asset_exist(bark_path):
        eal.delete_asset(bark_path)
    mb = eal.duplicate_asset(opa_path, bark_path)
    unreal.PripyatOvergrowthActor.enable_material_instanced_usage(mb)
    # Remove any prior blast-WPO nodes on re-run without deleting existing MIC parent refs
    try:
        for ex in list(mb.get_editor_property("expressions")):
            if isinstance(ex, (unreal.MaterialExpressionWorldPosition, unreal.MaterialExpressionCameraPositionWS, unreal.MaterialExpressionCollectionParameter, unreal.MaterialExpressionCustom)):
                mel.delete_material_expression(mb, ex)
    except Exception:
        pass

    wp = mel.create_material_expression(mb, unreal.MaterialExpressionWorldPosition, -920, 820)
    cam = mel.create_material_expression(mb, unreal.MaterialExpressionCameraPositionWS, -920, 900)
    n_bt = _create_mpc_node(mb, mpc, "BlastTime", -920, 980)
    n_b0 = _create_mpc_node(mb, mpc, "Blast0", -920, 1060)
    n_b1 = _create_mpc_node(mb, mpc, "Blast1", -920, 1140)
    n_b2 = _create_mpc_node(mb, mpc, "Blast2", -920, 1220)
    n_b3 = _create_mpc_node(mb, mpc, "Blast3", -920, 1300)
    n_bp = _create_mpc_node(mb, mpc, "BlastPowers", -920, 1380)

    c_bark = mel.create_material_expression(mb, unreal.MaterialExpressionCustom, -520, 960)
    c_bark.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    c_bark.set_editor_property(
        "inputs",
        [
            _custom_in("WP"), _custom_in("CamWS"), _custom_in("BT"),
            _custom_in("B0"), _custom_in("B1"), _custom_in("B2"), _custom_in("B3"), _custom_in("BP"),
        ],
    )
    c_bark.set_editor_property(
        "code",
        "if (distance(CamWS, WP) > 55000.0) return float3(0.0, 0.0, 0.0);\n"
        "float rootLock = (WP.z > 2400.0) ? saturate((WP.z - 2900.0) / 220.0) : saturate((WP.z + 40.0) / 460.0);\n"
        "if (rootLock <= 0.005) return float3(0.0, 0.0, 0.0);\n"
        "float3 wpo = float3(0.0, 0.0, 0.0);\n"
        "float4 bl[4] = { B0, B1, B2, B3 };\n"
        "float pw[4] = { BP.x, BP.y, BP.z, BP.w };\n"
        "for (int k = 0; k < 4; ++k) {\n"
        "  float pk = pw[k];\n"
        "  float age = BT.x - bl[k].w;\n"
        "  if (pk > 0.01 && age >= 0.0 && age < 3.8) {\n"
        "    float d2 = length(WP.xy - bl[k].xy);\n"
        "    float dz = abs(WP.z - bl[k].z);\n"
        "    if (d2 < 1650.0 && dz < 3200.0) {\n"
        "      float rT = saturate((1650.0 - d2) / 1400.0);\n"
        "      float rFall = rT * rT * (3.0 - 2.0 * rT);\n"
        "      float zFall = saturate((3200.0 - dz) / 1600.0);\n"
        "      float falloff = rFall * zFall;\n"
        "      float2 dir = (d2 > 1.0) ? ((WP.xy - bl[k].xy) / d2) : float2(1.0, 0.0);\n"
        "      float swayEnv = exp(-age * 1.05) * pk * rootLock;\n"
        "      float shove = max(0.0, 1.0 - age * 2.1) * 72.0;\n"
        "      float trunkWhip = sin(age * 21.36 - d2 * 0.006) * 66.0;\n"
        "      float ampXY = falloff * swayEnv * (shove + trunkWhip);\n"
        "      wpo += float3(dir.x * ampXY, dir.y * ampXY, -abs(ampXY) * 0.08);\n"
        "    }\n"
        "  }\n"
        "}\n"
        "return wpo;",
    )
    mel.connect_material_expressions(wp, "", c_bark, "WP")
    mel.connect_material_expressions(cam, "", c_bark, "CamWS")
    mel.connect_material_expressions(n_bt, "", c_bark, "BT")
    mel.connect_material_expressions(n_b0, "", c_bark, "B0")
    mel.connect_material_expressions(n_b1, "", c_bark, "B1")
    mel.connect_material_expressions(n_b2, "", c_bark, "B2")
    mel.connect_material_expressions(n_b3, "", c_bark, "B3")
    mel.connect_material_expressions(n_bp, "", c_bark, "BP")
    unreal.PripyatOvergrowthActor.connect_material_wpo(mb, c_bark)

    mel.recompile_material(mb)
    eal.save_loaded_asset(mb, False)
    unreal.log("[DeadCity] Built M_Master_Pri_TreeBark_PBR with 15m blast trunk flex.")
    return mb


def _update_existing_flora_mics(m_fol, m_bark):
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary
    updated = 0
    for ap in eal.list_assets(MAT_PKG, recursive=False):
        nm = ap.split("/")[-1].split(".")[0]
        if not (nm.startswith("MI_M_Pri_trees_trees_") or nm == "MI_M_Pri_CompleteHD_Grass_fol"):
            continue
        mi = eal.load_asset(ap)
        if not isinstance(mi, unreal.MaterialInstanceConstant):
            continue
        is_bark = ("bark" in nm) or ("spil" in nm) or ("tina" in nm)
        if is_bark:
            mel.set_material_instance_parent(mi, m_bark)
            mel.update_material_instance(mi)
            eal.save_loaded_asset(mi, False)
            updated += 1
            continue
        mel.set_material_instance_parent(mi, m_fol)
        # Resolve matching normal map if available
        if nm.startswith("MI_M_Pri_trees_trees_") and nm.endswith("_fol"):
            stem = nm[len("MI_M_Pri_"):-len("_fol")]
            ntex = eal.load_asset("%s/TN_%s_pbr_n" % (NORM_PKG, _clean(stem)[:42]))
            if not ntex:
                # Try un-truncated match via FLORA_12 stems
                for fn in FLORA_12:
                    fstem = os.path.splitext(fn)[0]
                    if fstem == stem:
                        ntex = eal.load_asset("%s/TN_%s" % (NORM_PKG, _clean(fstem + "_pbr_n")[:50]))
                        break
            if ntex:
                mel.set_material_instance_texture_parameter_value(mi, "BaseNormal", ntex)
            # Subtle sway on large baked sector tree canopies so limbs never pull apart
            mel.set_material_instance_scalar_parameter_value(mi, "WindIntensity", 0.14)
            if "sux" in nm:
                mel.set_material_instance_vector_parameter_value(mi, "FoliageTint", unreal.LinearColor(0.92, 0.90, 0.86, 1.0))
                mel.set_material_instance_vector_parameter_value(mi, "SubsurfaceTint", unreal.LinearColor(0.22, 0.20, 0.16, 1.0))
            else:
                mel.set_material_instance_vector_parameter_value(mi, "FoliageTint", unreal.LinearColor(0.86, 0.90, 0.80, 1.0))
                mel.set_material_instance_vector_parameter_value(mi, "SubsurfaceTint", unreal.LinearColor(0.32, 0.38, 0.15, 1.0))
        elif nm == "MI_M_Pri_CompleteHD_Grass_fol":
            gtex = eal.load_asset("%s/T_Pri_WildSedgeGrass_D" % KIT_TEX_PKG)
            gnor = eal.load_asset("%s/T_Pri_WildSedgeGrass_N" % KIT_TEX_PKG)
            if gtex:
                mel.set_material_instance_texture_parameter_value(mi, "BaseTex", gtex)
            if gnor:
                mel.set_material_instance_texture_parameter_value(mi, "BaseNormal", gnor)
            mel.set_material_instance_vector_parameter_value(mi, "FoliageTint", unreal.LinearColor(0.84, 0.86, 0.76, 1.0))
            mel.set_material_instance_vector_parameter_value(mi, "SubsurfaceTint", unreal.LinearColor(0.30, 0.35, 0.14, 1.0))
            mel.set_material_instance_scalar_parameter_value(mi, "WindIntensity", 0.24)
        mel.update_material_instance(mi)
        eal.save_loaded_asset(mi, False)
        updated += 1
    unreal.log("[DeadCity] Updated %d existing tree/grass MICs." % updated)


def _create_kit_mics_and_assign(m_fol, m_bark, meshes):
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary

    def make_mic(name, parent, tex_map=None, vec_map=None, scal_map=None):
        p = "%s/%s" % (KIT_MAT_PKG, name)
        if eal.does_asset_exist(p):
            mi = eal.load_asset(p)
        else:
            mi = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
                name, KIT_MAT_PKG, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew()
            )
        mel.set_material_instance_parent(mi, parent)
        if tex_map:
            for k, tp in tex_map.items():
                tx = eal.load_asset(tp)
                if tx:
                    mel.set_material_instance_texture_parameter_value(mi, k, tx)
        if vec_map:
            for k, col in vec_map.items():
                mel.set_material_instance_vector_parameter_value(mi, k, col)
        if scal_map:
            for k, val in scal_map.items():
                mel.set_material_instance_scalar_parameter_value(mi, k, float(val))
        mel.update_material_instance(mi)
        eal.save_loaded_asset(mi, False)
        return mi

    mi_birch_bark = make_mic(
        "MI_DC_BirchBark", m_bark,
        tex_map={"BaseTex": "%s/T_trees_trees_bark_a_01" % TEX_PKG, "BaseNormal": "%s/TN_trees_trees_bark_a_01_pbr_n" % NORM_PKG},
        scal_map={"DetailScale": 6.0, "DetailNormStr": 0.4, "RoughnessDark": 0.90, "RoughnessBright": 0.78},
    )
    mi_pine_bark = make_mic(
        "MI_DC_PineBark", m_bark,
        tex_map={"BaseTex": "%s/T_trees_trees_bark_sosna_01" % TEX_PKG, "BaseNormal": "%s/TN_trees_trees_bark_sosna_01_pbr_n" % NORM_PKG},
        scal_map={"DetailScale": 6.0, "DetailNormStr": 0.4, "RoughnessDark": 0.92, "RoughnessBright": 0.80},
    )
    mi_birch_lvs = make_mic(
        "MI_DC_BirchLeaves", m_fol,
        tex_map={"BaseTex": "%s/T_Pri_BirchBranch_Atlas_D" % KIT_TEX_PKG, "BaseNormal": "%s/T_Pri_BirchBranch_Atlas_N" % KIT_TEX_PKG},
        vec_map={"FoliageTint": unreal.LinearColor(0.88, 0.92, 0.82, 1.0), "SubsurfaceTint": unreal.LinearColor(0.34, 0.40, 0.16, 1.0)},
        scal_map={"WindIntensity": 0.30},
    )
    mi_pine_ndl = make_mic(
        "MI_DC_PineNeedles", m_fol,
        tex_map={"BaseTex": "%s/T_Pri_PineBranch_Atlas_D" % KIT_TEX_PKG, "BaseNormal": "%s/T_Pri_PineBranch_Atlas_N" % KIT_TEX_PKG},
        vec_map={"FoliageTint": unreal.LinearColor(0.84, 0.90, 0.82, 1.0), "SubsurfaceTint": unreal.LinearColor(0.24, 0.34, 0.14, 1.0)},
        scal_map={"WindIntensity": 0.24},
    )
    mi_shrub_sp = make_mic(
        "MI_DC_WildShrub_Spring", m_fol,
        tex_map={"BaseTex": "%s/T_Pri_WildShrub_Atlas_D" % KIT_TEX_PKG, "BaseNormal": "%s/T_Pri_WildShrub_Atlas_N" % KIT_TEX_PKG},
        vec_map={"FoliageTint": unreal.LinearColor(0.85, 0.92, 0.78, 1.0), "SubsurfaceTint": unreal.LinearColor(0.32, 0.38, 0.15, 1.0)},
        scal_map={"WindIntensity": 0.32},
    )
    mi_shrub_oc = make_mic(
        "MI_DC_WildShrub_Ochre", m_fol,
        tex_map={"BaseTex": "%s/T_Pri_WildShrub_Atlas_D" % KIT_TEX_PKG, "BaseNormal": "%s/T_Pri_WildShrub_Atlas_N" % KIT_TEX_PKG},
        vec_map={"FoliageTint": unreal.LinearColor(1.04, 0.82, 0.60, 1.0), "SubsurfaceTint": unreal.LinearColor(0.38, 0.30, 0.13, 1.0)},
        scal_map={"WindIntensity": 0.32},
    )
    mi_grass = make_mic(
        "MI_DC_WildSedgeGrass", m_fol,
        tex_map={"BaseTex": "%s/T_Pri_WildSedgeGrass_D" % KIT_TEX_PKG, "BaseNormal": "%s/T_Pri_WildSedgeGrass_N" % KIT_TEX_PKG},
        vec_map={"FoliageTint": unreal.LinearColor(0.86, 0.88, 0.76, 1.0), "SubsurfaceTint": unreal.LinearColor(0.30, 0.34, 0.14, 1.0)},
        scal_map={"WindIntensity": 0.38},
    )
    mi_fallen_leaves = make_mic(
        "MI_DC_FallenLeaves", m_fol,
        tex_map={"BaseTex": "%s/T_Pri_FallenLeaves_D" % KIT_TEX_PKG, "BaseNormal": "%s/T_Pri_FallenLeaves_N" % KIT_TEX_PKG},
        vec_map={"FoliageTint": unreal.LinearColor(0.95, 0.94, 0.90, 1.0), "SubsurfaceTint": unreal.LinearColor(0.28, 0.30, 0.14, 1.0)},
        scal_map={"WindIntensity": 0.0, "ShockwaveScale": 0.0},
    )

    slot_map = {
        "SM_Pri_YoungBirch": {"M_BirchBark": mi_birch_bark, "M_BirchLeaves": mi_birch_lvs},
        "SM_Pri_PineSapling": {"M_PineBark": mi_pine_bark, "M_PineNeedles": mi_pine_ndl},
        "SM_Pri_WildShrub": {"M_WildShrub": mi_shrub_sp},
        "SM_Pri_AsphaltGrass": {"M_WildGrass": mi_grass},
        "SM_Pri_FallenLeafCluster": {"M_FallenLeaves": mi_fallen_leaves},
    }
    for mname, sm in meshes.items():
        smap = slot_map.get(mname, {})
        cur = list(sm.get_editor_property("static_materials"))
        for idx, se in enumerate(cur):
            imp = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
            mat_pick = smap.get(imp)
            if not mat_pick and smap:
                mat_pick = list(smap.values())[min(idx, len(smap) - 1)]
            if mat_pick:
                se.set_editor_property("material_interface", mat_pick)
        sm.set_editor_property("static_materials", cur)
        eal.save_loaded_asset(sm, False)

    return {
        "mi_shrub_sp": mi_shrub_sp,
        "mi_shrub_oc": mi_shrub_oc,
        "mi_grass": mi_grass,
        "mi_birch_lvs": mi_birch_lvs,
        "mi_pine_ndl": mi_pine_ndl,
    }


def _rebuild_dynamic_sky_and_cloud_lightfunc():
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary

    cloud_tex = eal.load_asset("%s/T_Pri_CloudShadow_Tile" % KIT_TEX_PKG)
    sky_tex = eal.load_asset("%s/T_Pri_OvercastSoil_PureSky_4K" % KIT_TEX_PKG) or unreal.load_asset("/Game/RealismPack/Textures/overcast_sky_tonemapped")

    # 1. Dynamic 2-layer M_Zone_SkyDome
    sky_path = "%s/M_Zone_SkyDome" % MAT_PKG
    if eal.does_asset_exist(sky_path):
        ms = eal.load_asset(sky_path)
        mel.delete_all_material_expressions(ms)
    else:
        ms = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            "M_Zone_SkyDome", MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
        )
    ms.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    ms.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    ms.set_editor_property("two_sided", True)

    wp = mel.create_material_expression(ms, unreal.MaterialExpressionWorldPosition, -1380, 120)
    cam = mel.create_material_expression(ms, unreal.MaterialExpressionCameraPositionWS, -1380, 240)
    tm = mel.create_material_expression(ms, unreal.MaterialExpressionTime, -1380, 350)
    p_spd = mel.create_material_expression(ms, unreal.MaterialExpressionScalarParameter, -1380, 440)
    p_spd.set_editor_property("parameter_name", "CloudSpeed")
    p_spd.set_editor_property("default_value", 1.0)

    c_uv = mel.create_material_expression(ms, unreal.MaterialExpressionCustom, -1060, 220)
    c_uv.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT4)
    c_uv.set_editor_property("inputs", [_custom_in("WP"), _custom_in("CamWS"), _custom_in("T"), _custom_in("CSpd")])
    c_uv.set_editor_property(
        "code",
        "float3 v = normalize(WP - CamWS);\n"
        "float invz = 1.0 / max(0.16, abs(v.z) + 0.16);\n"
        "float2 p = v.xy * invz;\n"
        "return float4(p * 0.42 + float2(0.0055, 0.0032) * T * CSpd, p * 0.19 + float2(0.0022, -0.0014) * T * CSpd);",
    )
    mel.connect_material_expressions(wp, "", c_uv, "WP")
    mel.connect_material_expressions(cam, "", c_uv, "CamWS")
    mel.connect_material_expressions(tm, "", c_uv, "T")
    mel.connect_material_expressions(p_spd, "", c_uv, "CSpd")

    m_uv1 = mel.create_material_expression(ms, unreal.MaterialExpressionComponentMask, -840, 160)
    m_uv1.set_editor_property("r", True); m_uv1.set_editor_property("g", True)
    m_uv1.set_editor_property("b", False); m_uv1.set_editor_property("a", False)
    mel.connect_material_expressions(c_uv, "", m_uv1, "")

    m_uv2 = mel.create_material_expression(ms, unreal.MaterialExpressionComponentMask, -840, 280)
    m_uv2.set_editor_property("r", False); m_uv2.set_editor_property("g", False)
    m_uv2.set_editor_property("b", True); m_uv2.set_editor_property("a", True)
    mel.connect_material_expressions(c_uv, "", m_uv2, "")

    to_base = mel.create_material_expression(ms, unreal.MaterialExpressionTextureObject, -640, -140)
    if sky_tex:
        to_base.set_editor_property("texture", sky_tex)

    ts_c1 = mel.create_material_expression(ms, unreal.MaterialExpressionTextureSample, -640, 120)
    ts_c2 = mel.create_material_expression(ms, unreal.MaterialExpressionTextureSample, -640, 320)
    if cloud_tex:
        ts_c1.set_editor_property("texture", cloud_tex)
        ts_c1.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        ts_c2.set_editor_property("texture", cloud_tex)
        ts_c2.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    mel.connect_material_expressions(m_uv1, "", ts_c1, "UVs")
    mel.connect_material_expressions(m_uv2, "", ts_c2, "UVs")

    p_sundir = mel.create_material_expression(ms, unreal.MaterialExpressionVectorParameter, -640, 520)
    p_sundir.set_editor_property("parameter_name", "SunDir")
    p_sundir.set_editor_property("default_value", unreal.LinearColor(0.48, 0.62, 0.46, 1.0))

    p_skytint = mel.create_material_expression(ms, unreal.MaterialExpressionVectorParameter, -640, 680)
    p_skytint.set_editor_property("parameter_name", "SkyTint")
    p_skytint.set_editor_property("default_value", unreal.LinearColor(0.42, 0.44, 0.46, 1.0))

    p_hortint = mel.create_material_expression(ms, unreal.MaterialExpressionVectorParameter, -640, 840)
    p_hortint.set_editor_property("parameter_name", "HorizonTint")
    p_hortint.set_editor_property("default_value", unreal.LinearColor(0.30, 0.32, 0.34, 1.0))

    p_crim = mel.create_material_expression(ms, unreal.MaterialExpressionScalarParameter, -640, 990)
    p_crim.set_editor_property("parameter_name", "CrimsonMix")
    p_crim.set_editor_property("default_value", 0.0)

    c_sky = mel.create_material_expression(ms, unreal.MaterialExpressionCustom, -220, 260)
    c_sky.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    c_sky.set_editor_property(
        "inputs",
        [
            _custom_in("SkyTex"),
            _custom_in("CLow"),
            _custom_in("CHigh"),
            _custom_in("WP"),
            _custom_in("CamWS"),
            _custom_in("SunDir"),
            _custom_in("SkyTint"),
            _custom_in("HorizonTint"),
            _custom_in("CrimsonMix"),
            _custom_in("T"),
            _custom_in("CSpd"),
        ],
    )
    c_sky.set_editor_property(
        "code",
        "float3 v = normalize(WP - CamWS);\n"
        "float u = frac(atan2(v.y, v.x) * 0.15915494 + 0.5 + T * CSpd * 0.0012);\n"
        "float v_uv = clamp(acos(clamp(v.z, -0.10, 0.9999)) * 0.31830989, 0.001, 0.494);\n"
        "float3 pano = Texture2DSampleLevel(SkyTex, SkyTexSampler, float2(u, v_uv), 0.0).rgb;\n"
        "float cloudD = saturate(CLow.r * 0.62 + CHigh.g * 0.38 + (CLow.b - 0.5) * 0.14);\n"
        "float cloudBody = smoothstep(0.28, 0.78, cloudD);\n"
        "float driftMod = lerp(0.93, 1.07, cloudBody);\n"
        "float3 sd = normalize(SunDir.xyz);\n"
        "float veiledGlow = pow(max(0.0, dot(v, sd)), 6.0) * 0.05;\n"
        "float3 skyMix = pano * driftMod + float3(0.55, 0.57, 0.59) * veiledGlow;\n"
        "skyMix *= lerp(SkyTint.rgb, float3(0.95, 0.30, 0.20), saturate(CrimsonMix) * (0.35 + 0.65 * cloudBody));\n"
        "float hBlend = smoothstep(-0.02, 0.16, v.z);\n"
        "return lerp(HorizonTint.rgb * 0.96, skyMix, hBlend);",
    )
    mel.connect_material_expressions(to_base, "", c_sky, "SkyTex")
    mel.connect_material_expressions(ts_c1, "RGB", c_sky, "CLow")
    mel.connect_material_expressions(ts_c2, "RGB", c_sky, "CHigh")
    mel.connect_material_expressions(wp, "", c_sky, "WP")
    mel.connect_material_expressions(cam, "", c_sky, "CamWS")
    mel.connect_material_expressions(p_sundir, "", c_sky, "SunDir")
    mel.connect_material_expressions(p_skytint, "", c_sky, "SkyTint")
    mel.connect_material_expressions(p_hortint, "", c_sky, "HorizonTint")
    mel.connect_material_expressions(p_crim, "", c_sky, "CrimsonMix")
    mel.connect_material_expressions(tm, "", c_sky, "T")
    mel.connect_material_expressions(p_spd, "", c_sky, "CSpd")
    mel.connect_material_property(c_sky, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    mel.recompile_material(ms)
    eal.save_loaded_asset(ms, False)

    # 2. Moving Cloud Shadow Light Function (`M_Zone_CloudLightFunc`)
    lf_path = "%s/M_Zone_CloudLightFunc" % MAT_PKG
    if eal.does_asset_exist(lf_path):
        mlf = eal.load_asset(lf_path)
        mel.delete_all_material_expressions(mlf)
    else:
        mlf = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            "M_Zone_CloudLightFunc", MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
        )
    mlf.set_editor_property("material_domain", unreal.MaterialDomain.MD_LIGHT_FUNCTION)

    l_wp = mel.create_material_expression(mlf, unreal.MaterialExpressionWorldPosition, -1100, 0)
    l_tm = mel.create_material_expression(mlf, unreal.MaterialExpressionTime, -1100, 120)
    l_uv = mel.create_material_expression(mlf, unreal.MaterialExpressionCustom, -860, 40)
    l_uv.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT4)
    l_uv.set_editor_property("inputs", [_custom_in("WP"), _custom_in("T")])
    l_uv.set_editor_property(
        "code",
        "return float4(WP.xy / 26000.0 + float2(0.0085, 0.0048) * T, WP.xy / 58000.0 + float2(0.0038, -0.0022) * T);",
    )
    mel.connect_material_expressions(l_wp, "", l_uv, "WP")
    mel.connect_material_expressions(l_tm, "", l_uv, "T")

    lu1 = mel.create_material_expression(mlf, unreal.MaterialExpressionComponentMask, -660, -20)
    lu1.set_editor_property("r", True); lu1.set_editor_property("g", True)
    lu1.set_editor_property("b", False); lu1.set_editor_property("a", False)
    mel.connect_material_expressions(l_uv, "", lu1, "")

    lu2 = mel.create_material_expression(mlf, unreal.MaterialExpressionComponentMask, -660, 90)
    lu2.set_editor_property("r", False); lu2.set_editor_property("g", False)
    lu2.set_editor_property("b", True); lu2.set_editor_property("a", True)
    mel.connect_material_expressions(l_uv, "", lu2, "")

    lt1 = mel.create_material_expression(mlf, unreal.MaterialExpressionTextureSample, -440, -60)
    lt2 = mel.create_material_expression(mlf, unreal.MaterialExpressionTextureSample, -440, 120)
    if cloud_tex:
        lt1.set_editor_property("texture", cloud_tex)
        lt1.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        lt2.set_editor_property("texture", cloud_tex)
        lt2.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    mel.connect_material_expressions(lu1, "", lt1, "UVs")
    mel.connect_material_expressions(lu2, "", lt2, "UVs")

    l_out = mel.create_material_expression(mlf, unreal.MaterialExpressionCustom, -180, 40)
    l_out.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    l_out.set_editor_property("inputs", [_custom_in("C1"), _custom_in("C2")])
    l_out.set_editor_property(
        "code",
        "float c = C1.r * 0.65 + C2.g * 0.35;\n"
        "float m = lerp(0.78, 1.00, saturate((c - 0.24) / 0.52));\n"
        "return float3(m, m, m);",
    )
    mel.connect_material_expressions(lt1, "RGB", l_out, "C1")
    mel.connect_material_expressions(lt2, "RGB", l_out, "C2")
    mel.connect_material_property(l_out, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    mel.recompile_material(mlf)
    eal.save_loaded_asset(mlf, False)
    unreal.log("[DeadCity] Rebuilt M_Zone_SkyDome (2-layer clouds) & M_Zone_CloudLightFunc.")


def _trace_vertical(world, x, y, z0, z1, ignore_list):
    h = unreal.SystemLibrary.line_trace_single(
        world,
        unreal.Vector(float(x), float(y), float(z0)),
        unreal.Vector(float(x), float(y), float(z1)),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
        True,
        ignore_list,
        unreal.DrawDebugTrace.NONE,
        True,
        unreal.LinearColor.RED,
        unreal.LinearColor.GREEN,
        0.0,
    )
    if h is None:
        return None
    tup = h.to_tuple()
    # tup[4]=location, tup[5]=impact_point, tup[6]=impact_normal, tup[9]=actor
    return tup[5], tup[6], tup[9]


def _populate_p6_overgrowth_and_save(meshes, kit_mics):
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/FlyingCPP/Maps/PripyatP6NativeMap")
    world = unreal.EditorLevelLibrary.get_editor_world()

    # Clean previous overgrowth actor (idempotent re-runs)
    for act in list(unreal.EditorLevelLibrary.get_all_level_actors()):
        if not act:
            continue
        tags = set(str(t) for t in act.tags)
        if ("Tag_DeadCityOvergrowth" in tags) or act.get_actor_label() == "Pripyat_P6_DeadCity_Overgrowth":
            unreal.EditorLevelLibrary.destroy_actor(act)

    # Restore P6 roof foliage & enable directional sun shadow on nearby P6 trees
    sky_cube = unreal.EditorAssetLibrary.load_asset("%s/T_Pri_OvercastSoil_Cube" % KIT_TEX_PKG)
    restored_roof = 0
    shadow_trees = 0
    grass_tuned = 0
    tree_cpu_meshes = set()
    tree_and_grass_ignore = []
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        nm = act.get_name()
        tags = set(str(t) for t in act.tags)
        if ("Tag_FarCityBuilding" in tags) or ("Tag_FarCityTrees" in tags):
            if "Tag_FarCityTrees" in tags:
                tree_and_grass_ignore.append(act)
            continue

        if isinstance(act, unreal.DirectionalLight):
            lbl = act.get_actor_label()
            lc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if "FillLight_A" in lbl:
                act.tags = [unreal.Name("Tag_FillLight")]
                if lc:
                    lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                    lc.set_intensity(1.05)
                    lc.set_editor_property("cast_shadows", False)
                    lc.set_light_color(unreal.LinearColor(0.62, 0.66, 0.70, 1.0), True)
            elif "FillLight" in lbl:
                act.tags = []
                if lc:
                    lc.set_intensity(0.0)
                    lc.set_editor_property("cast_shadows", False)
            else:
                kept = [t for t in act.tags if str(t) != "Tag_FillLight"]
                if not any(str(t) == "Tag_SunLight" for t in kept):
                    kept.append(unreal.Name("Tag_SunLight"))
                act.tags = kept
                if lc:
                    lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                    lc.set_intensity(1.25)
                    lc.set_light_color(unreal.LinearColor(0.74, 0.77, 0.80, 1.0), True)
                    lc.set_editor_property("cast_shadows", True)
            continue

        if isinstance(act, unreal.SkyLight):
            sc = act.get_component_by_class(unreal.SkyLightComponent)
            if sc:
                if sky_cube:
                    _try_set(sc, "source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
                    _try_set(sc, "cubemap", sky_cube)
                sc.set_intensity(2.35)
                sc.set_light_color(unreal.LinearColor(0.76, 0.79, 0.82, 1.0))
            continue

        if isinstance(act, unreal.PostProcessVolume):
            _try_set(act, "unbound", True)
            s = act.get_editor_property("settings")
            for prop, val in [
                ("override_auto_exposure_min_brightness", True),
                ("auto_exposure_min_brightness", 1.0),
                ("override_auto_exposure_max_brightness", True),
                ("auto_exposure_max_brightness", 1.0),
                ("override_auto_exposure_bias", True),
                ("auto_exposure_bias", 0.12),
                ("override_color_saturation", True),
                ("color_saturation", unreal.Vector4(0.76, 0.77, 0.80, 1.0)),
                ("override_color_contrast", True),
                ("color_contrast", unreal.Vector4(0.97, 0.97, 0.98, 1.0)),
                ("override_vignette_intensity", True),
                ("vignette_intensity", 0.30),
            ]:
                _try_set(s, prop, val)
            act.set_editor_property("settings", s)
            continue

        is_roof_f = ("TIER_roof_foliage" in tags) or ("Roof_Bush" in nm) or ("Roof_Tree" in nm)
        if is_roof_f:
            act.set_actor_hidden_in_game(False)
            for smc in act.get_components_by_class(unreal.StaticMeshComponent):
                smc.set_visibility(True, True)
                smc.set_editor_property("cast_shadow", False)
                smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                smc.set_cull_distance(45000.0)
            restored_roof += 1
        elif nm.startswith("Pripyat_Trees_S"):
            act.set_actor_hidden_in_game(False)
            for smc in act.get_components_by_class(unreal.StaticMeshComponent):
                smc.set_visibility(True, True)
                smc.set_editor_property("cast_shadow", True)
                smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                smc.set_cull_distance(95000.0)
                sm_tree = smc.get_editor_property("static_mesh")
                if sm_tree:
                    tree_cpu_meshes.add(sm_tree)
            tree_and_grass_ignore.append(act)
            shadow_trees += 1
        elif nm.startswith("Pripyat_Grass_S"):
            act.set_actor_hidden_in_game(False)
            for smc in act.get_components_by_class(unreal.StaticMeshComponent):
                smc.set_visibility(True, True)
                smc.set_editor_property("cast_shadow", False)
                smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                smc.set_cull_distance(16000.0)
            tree_and_grass_ignore.append(act)
            grass_tuned += 1

    # Load P6 buildings & combat exclusion zones
    with open(SCENARIO_JSON, "r") as f:
        scen = json.load(f)

    bldgs = scen.get("buildings", [])
    units = scen.get("units", [])
    crates = scen.get("crates", [])
    spawns = scen.get("player_spawns", [])

    avoid_pts = []
    for u in units:
        sl = u.get("spawn_loc")
        if sl:
            avoid_pts.append((float(sl[0]), float(sl[1]), float(sl[2]), 220.0))
    for c in crates:
        cl = c.get("loc")
        if cl:
            avoid_pts.append((float(cl[0]), float(cl[1]), float(cl[2]), 250.0))
    for sp in spawns:
        sl = sp.get("xyz")
        if sl:
            avoid_pts.append((float(sl[0]), float(sl[1]), float(sl[2]), 950.0))
    avoid_pts.append((-15670.0, 17340.0, -45.0, 650.0))
    # Exclude northern panorama viewpoint edge on res_72 (-5700, 14501) so rooftop bushes frame left/right instead of blocking the camera
    avoid_pts.append((-5700.0, 14501.0, 2919.0, 380.0))

    def _near_avoid(x, y, z, extra_r=0.0):
        for ax, ay, az, ar in avoid_pts:
            if abs(z - az) < 420.0:
                dx = x - ax
                dy = y - ay
                rr = ar + extra_r
                if dx * dx + dy * dy < rr * rr:
                    return True
        return False

    bldg_boxes = []
    for b in bldgs:
        bmn = b["box_min"]
        bmx = b["box_max"]
        bldg_boxes.append((b, float(bmn[0]), float(bmn[1]), float(bmx[0]), float(bmx[1])))

    def _in_any_bldg_xy(x, y, pad=140.0):
        for _b, x0, y0, x1, y1 in bldg_boxes:
            if (x >= x0 - pad) and (x <= x1 + pad) and (y >= y0 - pad) and (y <= y1 + pad):
                return True
        return False

    def _near_bldg_skirt(x, y, skirt=920.0):
        for _b, x0, y0, x1, y1 in bldg_boxes:
            if (x >= x0 - skirt) and (x <= x1 + skirt) and (y >= y0 - skirt) and (y <= y1 + skirt):
                return True
        return False

    # Spawn APripyatOvergrowthActor
    ov_cls = unreal.load_class(None, "/Script/Blocks.PripyatOvergrowthActor")
    if not ov_cls:
        raise RuntimeError("Could not load /Script/Blocks.PripyatOvergrowthActor!")
    ov_act = unreal.EditorLevelLibrary.spawn_actor_from_class(ov_cls, unreal.Vector(0.0, 0.0, 0.0), unreal.Rotator(0.0, 0.0, 0.0))
    ov_act.set_actor_label("Pripyat_P6_DeadCity_Overgrowth")

    h_birch = ov_act.get_editor_property("birch_hism")
    h_pine = ov_act.get_editor_property("pine_hism")
    h_sh_sp = ov_act.get_editor_property("shrub_spring_hism")
    h_sh_oc = ov_act.get_editor_property("shrub_ochre_hism")
    h_grass = ov_act.get_editor_property("grass_hism")

    h_birch.set_static_mesh(meshes["SM_Pri_YoungBirch"])
    h_pine.set_static_mesh(meshes["SM_Pri_PineSapling"])
    h_sh_sp.set_static_mesh(meshes["SM_Pri_WildShrub"])
    h_sh_oc.set_static_mesh(meshes["SM_Pri_WildShrub"])
    h_grass.set_static_mesh(meshes["SM_Pri_AsphaltGrass"])

    h_sh_sp.set_material(0, kit_mics["mi_shrub_sp"])
    h_sh_oc.set_material(0, kit_mics["mi_shrub_oc"])

    rng = random.Random(19860426)
    min_x = min(b[1] for b in bldg_boxes) - 2200.0
    max_x = max(b[3] for b in bldg_boxes) + 2200.0
    min_y = min(b[2] for b in bldg_boxes) - 2200.0
    max_y = max(b[4] for b in bldg_boxes) + 2200.0

    placed_trees = []

    def _too_close_tree(x, y, min_d):
        md2 = min_d * min_d
        for tx, ty in placed_trees:
            dx = x - tx
            dy = y - ty
            if dx * dx + dy * dy < md2:
                return True
        return False

    cnt_birch, cnt_pine, cnt_sh_sp, cnt_sh_oc, cnt_grass = 0, 0, 0, 0, 0

    def _add_inst(hism, x, y, z, yaw_deg, sx, sy, sz, tilt=3.0):
        tr = unreal.Transform(
            unreal.Vector(float(x), float(y), float(z)),
            unreal.Rotator(rng.uniform(-tilt, tilt), float(yaw_deg), rng.uniform(-tilt, tilt)),
            unreal.Vector(float(sx), float(sy), float(sz)),
        )
        hism.add_instance(tr)

    # A. Street / Courtyard / Perimeter Young Birches & Pine Saplings
    tries = 0
    while (cnt_birch + cnt_pine) < 300 and tries < 4200:
        tries += 1
        x = rng.uniform(min_x, max_x)
        y = rng.uniform(min_y, max_y)
        if _in_any_bldg_xy(x, y, pad=180.0):
            continue
        if _too_close_tree(x, y, 420.0):
            continue
        hit = _trace_vertical(world, x, y, 600.0, -400.0, tree_and_grass_ignore)
        if not hit:
            continue
        imp, norm, _hact = hit
        if float(norm.z) < 0.88 or float(imp.z) < -180.0 or float(imp.z) > 85.0:
            continue
        if _near_avoid(float(imp.x), float(imp.y), float(imp.z), 70.0):
            continue
        placed_trees.append((float(imp.x), float(imp.y)))
        sc = rng.uniform(0.72, 1.42)
        if cnt_birch < 210:
            _add_inst(h_birch, imp.x, imp.y, imp.z - 6.0, rng.uniform(0.0, 360.0), sc, sc, sc * rng.uniform(0.92, 1.14), tilt=4.0)
            cnt_birch += 1
        else:
            _add_inst(h_pine, imp.x, imp.y, imp.z - 6.0, rng.uniform(0.0, 360.0), sc, sc, sc * rng.uniform(0.95, 1.12), tilt=3.0)
            cnt_pine += 1

    # B. Courtyard & Building-Skirt Bushes (Spring + Ochre)
    tries = 0
    while (cnt_sh_sp + cnt_sh_oc) < 470 and tries < 5200:
        tries += 1
        x = rng.uniform(min_x, max_x)
        y = rng.uniform(min_y, max_y)
        # Prefer courtyard/building perimeter skirts
        if (tries % 3 != 0) and (not _near_bldg_skirt(x, y, skirt=1250.0)):
            continue
        if _in_any_bldg_xy(x, y, pad=95.0):
            continue
        hit = _trace_vertical(world, x, y, 600.0, -400.0, tree_and_grass_ignore)
        if not hit:
            continue
        imp, norm, _hact = hit
        if float(norm.z) < 0.85 or float(imp.z) < -180.0 or float(imp.z) > 95.0:
            continue
        if _near_avoid(float(imp.x), float(imp.y), float(imp.z), 20.0):
            continue
        sc = rng.uniform(0.72, 1.35)
        if (cnt_sh_sp * 0.5) <= cnt_sh_oc:
            _add_inst(h_sh_sp, imp.x, imp.y, imp.z - 5.0, rng.uniform(0.0, 360.0), sc, sc, sc * rng.uniform(0.88, 1.15), tilt=5.0)
            cnt_sh_sp += 1
        else:
            _add_inst(h_sh_oc, imp.x, imp.y, imp.z - 5.0, rng.uniform(0.0, 360.0), sc, sc, sc * rng.uniform(0.88, 1.15), tilt=5.0)
            cnt_sh_oc += 1

    # C. Asphalt-Crack & Building-Skirt Sedge Grass Clumps
    tries = 0
    while cnt_grass < 640 and tries < 5600:
        tries += 1
        x = rng.uniform(min_x, max_x)
        y = rng.uniform(min_y, max_y)
        if (tries % 4 != 0) and (not _near_bldg_skirt(x, y, skirt=1450.0)):
            continue
        if _in_any_bldg_xy(x, y, pad=55.0):
            continue
        hit = _trace_vertical(world, x, y, 600.0, -400.0, tree_and_grass_ignore)
        if not hit:
            continue
        imp, norm, _hact = hit
        if float(norm.z) < 0.88 or float(imp.z) < -180.0 or float(imp.z) > 95.0:
            continue
        if _near_avoid(float(imp.x), float(imp.y), float(imp.z), 0.0):
            continue
        sc = rng.uniform(0.76, 1.35)
        _add_inst(h_grass, imp.x, imp.y, imp.z - 4.0, rng.uniform(0.0, 360.0), sc, sc, sc * rng.uniform(0.85, 1.25), tilt=5.0)
        cnt_grass += 1

    # D. Rooftop Overgrowth on 9-story / 5-story / Landmark Roofs (matching Pripyat School #1 photos)
    roof_birch, roof_shrub, roof_grass = 0, 0, 0
    roof_targets = [
        b for b in bldgs
        if b.get("key") not in ("res_93", "res_94", "res_100")  # 9-story / 5-story / low landmarks (not 16-story towers)
    ]
    for b in roof_targets:
        bmn = b["box_min"]
        bmx = b["box_max"]
        rz = float(b.get("roof_z_world", 2900.0))
        x0, x1 = float(bmn[0]) + 160.0, float(bmx[0]) - 160.0
        y0, y1 = float(bmn[1]) + 160.0, float(bmx[1]) - 160.0
        if x1 <= x0 or y1 <= y0:
            continue

        # Target ~6 birch saplings, ~11 bushes, ~13 grass tufts per roof
        n_b, n_s, n_g = 0, 0, 0
        for _t in range(140):
            if n_b >= 6 and n_s >= 11 and n_g >= 13:
                break
            rx = rng.uniform(x0, x1)
            ry = rng.uniform(y0, y1)
            hit = _trace_vertical(world, rx, ry, rz + 360.0, rz - 70.0, tree_and_grass_ignore)
            if not hit:
                continue
            imp, norm, _hact = hit
            if float(norm.z) < 0.94 or abs(float(imp.z) - rz) > 45.0:
                continue
            if _near_avoid(float(imp.x), float(imp.y), float(imp.z), 40.0):
                continue
            if n_b < 6:
                sc = rng.uniform(0.36, 0.66)
                _add_inst(h_birch, imp.x, imp.y, imp.z - 4.0, rng.uniform(0.0, 360.0), sc, sc, sc, tilt=5.0)
                n_b += 1
                roof_birch += 1
                cnt_birch += 1
            elif n_s < 11:
                sc = rng.uniform(0.48, 0.92)
                target_h = h_sh_sp if (roof_shrub % 3 != 0) else h_sh_oc
                _add_inst(target_h, imp.x, imp.y, imp.z - 4.0, rng.uniform(0.0, 360.0), sc, sc, sc, tilt=5.0)
                if target_h == h_sh_sp:
                    cnt_sh_sp += 1
                else:
                    cnt_sh_oc += 1
                n_s += 1
                roof_shrub += 1
            elif n_g < 13:
                sc = rng.uniform(0.55, 0.95)
                _add_inst(h_grass, imp.x, imp.y, imp.z - 3.0, rng.uniform(0.0, 360.0), sc, sc, sc, tilt=5.0)
                n_g += 1
                roof_grass += 1
                cnt_grass += 1

    saved = unreal.EditorLoadingAndSavingUtils.save_current_level()
    if not saved:
        saved = unreal.EditorLoadingAndSavingUtils.save_map(world, "/Game/FlyingCPP/Maps/PripyatP6NativeMap")

    for sm_t in tree_cpu_meshes:
        try:
            unreal.EditorStaticMeshLibrary.set_allow_cpu_access(sm_t, True)
        except Exception:
            pass
        _try_set(sm_t, "allow_cpu_access", True)
        unreal.EditorAssetLibrary.save_loaded_asset(sm_t, False)

    unreal.log(
        "DEAD_CITY_MAP_SAVED=%s birch=%d(roof=%d) pine=%d shrub_sp=%d shrub_oc=%d(roof=%d) grass=%d(roof=%d) restored_roof=%d shadow_trees=%d cpu_tree_meshes=%d grass_tuned=%d"
        % (
            str(saved), cnt_birch, roof_birch, cnt_pine, cnt_sh_sp, cnt_sh_oc, roof_shrub,
            cnt_grass, roof_grass, restored_roof, shadow_trees, len(tree_cpu_meshes), grass_tuned,
        )
    )


def main():
    _clear_readonly(r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009")
    _clear_readonly(r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\FlyingCPP\Maps")
    meshes = _import_all_flora_and_kit()
    _reimport_volumetric_audio()
    mpc = _ensure_blast_mpc_and_hdr_tracers()
    m_fol = _rebuild_foliage_wind_master(mpc)
    m_bark = _rebuild_tree_bark_master(mpc)
    _update_existing_flora_mics(m_fol, m_bark)
    kit_mics = _create_kit_mics_and_assign(m_fol, m_bark, meshes)
    _rebuild_dynamic_sky_and_cloud_lightfunc()
    _populate_p6_overgrowth_and_save(meshes, kit_mics)


if __name__ == "__main__":
    main()
