# -*- coding: utf-8 -*-
"""
Headless UE 4.27 Asset, Shader & Map Upgrade:
1. Force-reimports the 36 2K hero diffuse + 2K normal maps and the 512x512 4K micro-detail pair.
2. Enables mip streaming (`never_stream = False`) on all 2K/1K city/breach textures (keeps 512x512 micro always loaded).
3. Upgrades Master PBR shaders (`Opaque`, `Masked`, `FoliageWind`, `Terrain`) with 0-8.5 m 4K micro-detail
   and 0-24 m detail-normal distance fade, then rebuilds `*_Breach` masters (`M_Master_Pri_Opaque_PBR_Breach`,
   `M_Master_Pri_Masked_PBR_Breach`).
4. Prepares `PripyatP6NativeMap`: keeps P6 actors & mechanics intact, generates 4-tier geometric LODs on
   out-of-P6 exterior building meshes & far trees (districts P1-P5), sets them MOVABLE/NO_COLLISION/hidden-on-start
   with `Tag_FarCityBuilding` / `Tag_FarCityTrees` for instant C++ rooftop 6-district panorama switching.
"""
from __future__ import annotations

import os
import stat
import sys
import unreal

ROOT_DIR = r"c:\Users\123\Desktop\Наталья проф"
DEF_DIR = os.path.join(ROOT_DIR, "pripyat_defense")
SIM_DIR = os.path.join(ROOT_DIR, "airsim_sim")
for _p in (DEF_DIR, SIM_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ue4_prep_native_p6_map as prep_map
import ue4_upgrade_pripyat_pbr as upg_pbr
import ue4_build_arch_breach as build_breach
import ue4_defense_runtime as udr
import pripyat_60hz_core as p60

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
TEX_DIR = os.path.join(READY_DIR, "textures")
NORM_DIR = os.path.join(READY_DIR, "normals")
BREACH_TEX_DIR = os.path.join(READY_DIR, "breach_kit", "textures")

TEX_PKG = "/Game/Pripyat2009/Textures"
NORM_PKG = "/Game/Pripyat2009/Normals"
BREACH_TEX_PKG = "/Game/Pripyat2009/BreachKit/Textures"
MAT_PKG = "/Game/Pripyat2009/Materials"

HERO_33 = [
    "wall_wall_pripyat_houses.png",
    "wall_wall_house_white_01.png",
    "wall_wall_house_white_02.png",
    "wall_wall_house_red_01.png",
    "wall_wall_house_red_02.png",
    "wall_wall_stucco_01.png",
    "wall_wall_stucco_05.png",
    "wall_wall_stucco_06.png",
    "wall_wall_stena_01.png",
    "wall_wall_ceiling_01.png",
    "tile_tile_white_01.png",
    "tile_tile_white_blasted_01.png",
    "crete_crete_beton_lom.png",
    "crete_crete_walls_02.png",
    "crete_crete_walls_old_01.png",
    "crete_crete_beton_4.png",
    "crete_crete_beton_8.png",
    "crete_crete_dirt_4.png",
    "crete_crete_stupeni_a.png",
    "briks_briks_br3.png",
    "briks_briks_br4.png",
    "briks_briks_stucco.png",
    "briks_briks_inside_02.png",
    "roof_roof_smola.png",
    "trees_trees_bark_a_01.png",
    "trees_trees_bark_a_02.png",
    "trees_trees_bark_sosna_01.png",
    "trees_trees_bark_sosna_02.png",
    "trees_trees_bark_sux_mox.png",
    "detail_grnd_asphalt.png",
    "detail_grnd_grass_pri.png",
    "grnd_grnd_dirt_dark.png",
    "grnd_grnd_land_01.png",
]

BREACH_3 = [
    ("T_Arty_ConcreteRubble_D.png", "T_Arty_ConcreteRubble_N.png"),
    ("T_Arty_BldgCavity_D.png", "T_Arty_BldgCavity_N.png"),
    ("T_Arty_EarthCrater_D.png", "T_Arty_EarthCrater_N.png"),
]


def _clear_readonly(folder: str) -> None:
    if not os.path.isdir(folder):
        return
    for root, _, files in os.walk(folder):
        for fn in files:
            try:
                os.chmod(os.path.join(root, fn), stat.S_IWRITE | stat.S_IREAD)
            except Exception:
                pass


def _make_import_task(src_path: str, pkg_dir: str, asset_name: str) -> unreal.AssetImportTask:
    t = unreal.AssetImportTask()
    t.filename = src_path.replace("\\", "/")
    t.destination_path = pkg_dir
    t.destination_name = asset_name
    t.automated = True
    t.replace_existing = True
    t.save = False
    return t


def _import_2k_and_micro_textures():
    tasks = []
    micro_d_path = os.path.join(TEX_DIR, "micro_concrete_4k_512_d.png")
    micro_n_path = os.path.join(TEX_DIR, "micro_concrete_4k_512_n.png")
    tasks.append(_make_import_task(micro_d_path, TEX_PKG, "T_Pri_MicroConcrete_512_D"))
    tasks.append(_make_import_task(micro_n_path, NORM_PKG, "T_Pri_MicroConcrete_512_N"))

    diffuse_targets = []
    normal_targets = []
    for fn in HERO_33:
        stem = os.path.splitext(fn)[0]
        src_d = os.path.join(TEX_DIR, fn)
        t_name = "T_" + upg_pbr._clean(stem)[:52]
        if os.path.exists(src_d):
            tasks.append(_make_import_task(src_d, TEX_PKG, t_name))
            diffuse_targets.append((TEX_PKG, t_name, fn))

        nor_in_tex = os.path.join(TEX_DIR, stem + "_nor.png")
        pbr_in_nrm = os.path.join(NORM_DIR, stem + "_pbr_n.png")
        if os.path.exists(nor_in_tex):
            # Asphalt diffuse normal lives in TEX_PKG under T_detail_grnd_asphalt_nor, grass lives in NORM_PKG
            if "asphalt" in stem:
                n_pkg, n_name = TEX_PKG, "T_detail_grnd_asphalt_nor"
            else:
                n_pkg, n_name = NORM_PKG, "T_" + upg_pbr._clean(stem + "_nor")[:52]
            tasks.append(_make_import_task(nor_in_tex, n_pkg, n_name))
            normal_targets.append((n_pkg, n_name))
        elif os.path.exists(pbr_in_nrm):
            n_name = "TN_" + upg_pbr._clean(stem + "_pbr_n")[:50]
            tasks.append(_make_import_task(pbr_in_nrm, NORM_PKG, n_name))
            normal_targets.append((NORM_PKG, n_name))

    for d_fn, n_fn in BREACH_3:
        sd = os.path.join(BREACH_TEX_DIR, d_fn)
        sn = os.path.join(BREACH_TEX_DIR, n_fn)
        dn = os.path.splitext(d_fn)[0]
        nn = os.path.splitext(n_fn)[0]
        if os.path.exists(sd):
            tasks.append(_make_import_task(sd, BREACH_TEX_PKG, dn))
            diffuse_targets.append((BREACH_TEX_PKG, dn, d_fn))
        if os.path.exists(sn):
            tasks.append(_make_import_task(sn, BREACH_TEX_PKG, nn))
            normal_targets.append((BREACH_TEX_PKG, nn))

    unreal.log("[2KUpgrade] Batch-reimporting %d 2K/micro textures..." % len(tasks))
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    eal = unreal.EditorAssetLibrary
    micro_d = eal.load_asset(f"{TEX_PKG}/T_Pri_MicroConcrete_512_D")
    micro_n = eal.load_asset(f"{NORM_PKG}/T_Pri_MicroConcrete_512_N")
    if micro_d:
        micro_d.set_editor_property("srgb", False)
        micro_d.set_editor_property("never_stream", True)
        upg_pbr._try_set(micro_d, "mip_gen_settings", unreal.TextureMipGenSettings.TMGS_SHARPEN4)
        eal.save_loaded_asset(micro_d, False)
    if micro_n:
        micro_n.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        micro_n.set_editor_property("srgb", False)
        micro_n.set_editor_property("never_stream", True)
        eal.save_loaded_asset(micro_n, False)

    for pkg, name, _ in diffuse_targets:
        tex = eal.load_asset(f"{pkg}/{name}")
        if tex:
            tex.set_editor_property("srgb", True)
            tex.set_editor_property("never_stream", False)
            upg_pbr._try_set(tex, "mip_gen_settings", unreal.TextureMipGenSettings.TMGS_SHARPEN4)
            eal.save_loaded_asset(tex, False)

    for pkg, name in normal_targets:
        tex = eal.load_asset(f"{pkg}/{name}")
        if tex:
            tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            tex.set_editor_property("srgb", False)
            tex.set_editor_property("never_stream", False)
            if pkg == BREACH_TEX_PKG:
                tex.set_editor_property("flip_green_channel", True)
            eal.save_loaded_asset(tex, False)

    # Enable streaming on ALL remaining city/breach textures so VRAM fits cleanly in 4GB GTX 1650
    streamed_cnt = 0
    for scan_pkg in (TEX_PKG, NORM_PKG, BREACH_TEX_PKG):
        if not eal.does_directory_exist(scan_pkg):
            continue
        for ap in eal.list_assets(scan_pkg, recursive=False):
            nm = ap.split("/")[-1].split(".")[0]
            if nm.startswith("T_Pri_MicroConcrete_512"):
                continue
            obj = eal.load_asset(ap)
            if isinstance(obj, unreal.Texture2D):
                if obj.get_editor_property("never_stream"):
                    obj.set_editor_property("never_stream", False)
                    eal.save_loaded_asset(obj, False)
                    streamed_cnt += 1
    unreal.log("[2KUpgrade] Configured streaming (never_stream=False) across %d additional textures" % streamed_cnt)
    return micro_d, micro_n


def _add_dist_fade(mat, mel, base_x=-1420, base_y=640):
    wp = mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, base_x - 240, base_y)
    cam = mel.create_material_expression(mat, unreal.MaterialExpressionCameraPositionWS, base_x - 240, base_y + 110)

    ci_wp = unreal.CustomInput()
    ci_wp.set_editor_property("input_name", "WP")
    ci_cam = unreal.CustomInput()
    ci_cam.set_editor_property("input_name", "CamWS")

    cust = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, base_x, base_y)
    cust.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT2)
    cust.set_editor_property("inputs", [ci_wp, ci_cam])
    cust.set_editor_property("code", "float d = distance(CamWS, WP); return float2(saturate((850.0 - d) / 450.0), saturate((2400.0 - d) / 1100.0));")

    mel.connect_material_expressions(wp, "", cust, "WP")
    mel.connect_material_expressions(cam, "", cust, "CamWS")

    m_micro = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, base_x + 190, base_y - 20)
    m_micro.set_editor_property("r", True)
    m_micro.set_editor_property("g", False)
    m_micro.set_editor_property("b", False)
    m_micro.set_editor_property("a", False)
    mel.connect_material_expressions(cust, "", m_micro, "")

    m_med = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, base_x + 190, base_y + 70)
    m_med.set_editor_property("r", False)
    m_med.set_editor_property("g", True)
    m_med.set_editor_property("b", False)
    m_med.set_editor_property("a", False)
    mel.connect_material_expressions(cust, "", m_med, "")
    return m_micro, m_med


def _rebuild_pbr_masters_with_micro_detail(micro_d, micro_n):
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary

    # Load base references used as default parameters (exact same defaults as ue4_upgrade_pripyat_pbr.py)
    det_beton = eal.load_asset(f"{TEX_PKG}/T_detail_beton_det4")
    det_beton_nor = eal.load_asset(f"{NORM_PKG}/T_detail_beton_det4_nor")
    macro_var = eal.load_asset("/Game/StarterContent/Textures/T_MacroVariation")
    ter_rgb_tex = eal.load_asset(f"{TEX_PKG}/T_terrain_pripyat_rgb")
    ter_splat_tex = eal.load_asset(f"{TEX_PKG}/T_terrain_pripyat_splat")
    det_asph = eal.load_asset(f"{TEX_PKG}/T_detail_grnd_asphalt")
    det_asph_nor = eal.load_asset(f"{TEX_PKG}/T_detail_grnd_asphalt_nor")
    det_grass = eal.load_asset(f"{TEX_PKG}/T_detail_grnd_grass_pri")
    det_grass_nor = eal.load_asset(f"{NORM_PKG}/T_detail_grnd_grass_pri_nor")

    def reset_master(mname):
        p = f"{MAT_PKG}/{mname}"
        m = eal.load_asset(p) if eal.does_asset_exist(p) else unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            mname, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
        )
        mel.delete_all_material_expressions(m)
        return m

    # 1. M_Master_Pri_Opaque_PBR + 0-8.5m 4K micro-detail + 0-24m DetailNormal fade
    m_opa = reset_master("M_Master_Pri_Opaque_PBR")
    dn = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSampleParameter2D, -920, -320)
    dn.set_editor_property("parameter_name", "BaseTex")
    dn.set_editor_property("texture", det_beton)

    p_dscale = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -1240, -40)
    p_dscale.set_editor_property("parameter_name", "DetailScale")
    p_dscale.set_editor_property("default_value", 18.0)

    uv0 = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureCoordinate, -1240, -140)
    uv_det = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -980, -100)
    mel.connect_material_expressions(uv0, "", uv_det, "A")
    mel.connect_material_expressions(p_dscale, "", uv_det, "B")

    det_s = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSample, -760, -100)
    det_s.set_editor_property("texture", det_beton)
    mel.connect_material_expressions(uv_det, "", det_s, "UVs")

    c_lo = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, 80)
    c_lo.set_editor_property("r", 0.91)
    c_hi = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, 140)
    c_hi.set_editor_property("r", 1.09)
    lerp_micro = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -540, -40)
    mel.connect_material_expressions(c_lo, "", lerp_micro, "A")
    mel.connect_material_expressions(c_hi, "", lerp_micro, "B")
    mel.connect_material_expressions(det_s, "R", lerp_micro, "Alpha")

    if macro_var:
        uv_mac = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureCoordinate, -980, -460)
        uv_mac.set_editor_property("u_tiling", 0.08)
        uv_mac.set_editor_property("v_tiling", 0.08)
        mac_s = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSample, -760, -460)
        mac_s.set_editor_property("texture", macro_var)
        mel.connect_material_expressions(uv_mac, "", mac_s, "UVs")
        cm0 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, -560)
        cm0.set_editor_property("r", 0.89)
        cm1 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, -510)
        cm1.set_editor_property("r", 1.11)
        lerp_mac = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -540, -460)
        mel.connect_material_expressions(cm0, "", lerp_mac, "A")
        mel.connect_material_expressions(cm1, "", lerp_mac, "B")
        mel.connect_material_expressions(mac_s, "R", lerp_mac, "Alpha")
        grain_both = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -360, -240)
        mel.connect_material_expressions(lerp_micro, "", grain_both, "A")
        mel.connect_material_expressions(lerp_mac, "", grain_both, "B")
        col_mul_base = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -200, -280)
        mel.connect_material_expressions(dn, "RGB", col_mul_base, "A")
        mel.connect_material_expressions(grain_both, "", col_mul_base, "B")
    else:
        col_mul_base = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -200, -280)
        mel.connect_material_expressions(dn, "RGB", col_mul_base, "A")
        mel.connect_material_expressions(lerp_micro, "", col_mul_base, "B")

    # Distance fade + 4K micro diffuse & normal
    m_micro, m_med = _add_dist_fade(m_opa, mel, base_x=-1420, base_y=740)
    c_uvm = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -1180, 720)
    c_uvm.set_editor_property("r", 2.35)
    uv_micro = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -980, 720)
    mel.connect_material_expressions(uv_det, "", uv_micro, "A")
    mel.connect_material_expressions(c_uvm, "", uv_micro, "B")

    mic_ds = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSample, -760, 720)
    mic_ds.set_editor_property("texture", micro_d)
    mic_ds.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    mel.connect_material_expressions(uv_micro, "", mic_ds, "UVs")

    c_md0 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, 860)
    c_md0.set_editor_property("r", 0.84)
    c_md1 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, 910)
    c_md1.set_editor_property("r", 1.16)
    mic_mod = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -540, 820)
    mel.connect_material_expressions(c_md0, "", mic_mod, "A")
    mel.connect_material_expressions(c_md1, "", mic_mod, "B")
    mel.connect_material_expressions(mic_ds, "R", mic_mod, "Alpha")

    c_one_m = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -540, 940)
    c_one_m.set_editor_property("r", 1.0)
    mic_d_faded = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -340, 840)
    mel.connect_material_expressions(c_one_m, "", mic_d_faded, "A")
    mel.connect_material_expressions(mic_mod, "", mic_d_faded, "B")
    mel.connect_material_expressions(m_micro, "", mic_d_faded, "Alpha")

    col_final = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -60, -280)
    mel.connect_material_expressions(col_mul_base, "", col_final, "A")
    mel.connect_material_expressions(mic_d_faded, "", col_final, "B")
    mel.connect_material_property(col_final, "", unreal.MaterialProperty.MP_BASE_COLOR)

    # Normal: BaseNormal + DetailNormal * MedW + MicroConcreteNormal * 0.72 * MicroW
    bn = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSampleParameter2D, -920, 260)
    bn.set_editor_property("parameter_name", "BaseNormal")
    bn.set_editor_property("texture", det_beton_nor)
    bn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)

    det_n = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSampleParameter2D, -920, 480)
    det_n.set_editor_property("parameter_name", "DetailNormal")
    det_n.set_editor_property("texture", det_beton_nor)
    det_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_det, "", det_n, "UVs")

    p_dn_str = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -920, 640)
    p_dn_str.set_editor_property("parameter_name", "DetailNormStr")
    p_dn_str.set_editor_property("default_value", 0.55)

    m_bn_rg = mel.create_material_expression(m_opa, unreal.MaterialExpressionComponentMask, -680, 260)
    m_bn_rg.set_editor_property("r", True); m_bn_rg.set_editor_property("g", True)
    m_bn_rg.set_editor_property("b", False); m_bn_rg.set_editor_property("a", False)
    mel.connect_material_expressions(bn, "RGB", m_bn_rg, "")

    m_dn_rg = mel.create_material_expression(m_opa, unreal.MaterialExpressionComponentMask, -680, 480)
    m_dn_rg.set_editor_property("r", True); m_dn_rg.set_editor_property("g", True)
    m_dn_rg.set_editor_property("b", False); m_dn_rg.set_editor_property("a", False)
    mel.connect_material_expressions(det_n, "RGB", m_dn_rg, "")

    dn_w = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -560, 580)
    mel.connect_material_expressions(p_dn_str, "", dn_w, "A")
    mel.connect_material_expressions(m_med, "", dn_w, "B")

    dn_scaled = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -440, 480)
    mel.connect_material_expressions(m_dn_rg, "", dn_scaled, "A")
    mel.connect_material_expressions(dn_w, "", dn_scaled, "B")

    mic_ns = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSample, -760, 1040)
    mic_ns.set_editor_property("texture", micro_n)
    mic_ns.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_micro, "", mic_ns, "UVs")

    m_mn_rg = mel.create_material_expression(m_opa, unreal.MaterialExpressionComponentMask, -560, 1040)
    m_mn_rg.set_editor_property("r", True); m_mn_rg.set_editor_property("g", True)
    m_mn_rg.set_editor_property("b", False); m_mn_rg.set_editor_property("a", False)
    mel.connect_material_expressions(mic_ns, "RGB", m_mn_rg, "")

    c_mn_str = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -560, 1140)
    c_mn_str.set_editor_property("r", 0.72)
    mn_w = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -430, 1120)
    mel.connect_material_expressions(c_mn_str, "", mn_w, "A")
    mel.connect_material_expressions(m_micro, "", mn_w, "B")

    mn_scaled = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -300, 1040)
    mel.connect_material_expressions(m_mn_rg, "", mn_scaled, "A")
    mel.connect_material_expressions(mn_w, "", mn_scaled, "B")

    rg_sum0 = mel.create_material_expression(m_opa, unreal.MaterialExpressionAdd, -300, 340)
    mel.connect_material_expressions(m_bn_rg, "", rg_sum0, "A")
    mel.connect_material_expressions(dn_scaled, "", rg_sum0, "B")

    rg_sum = mel.create_material_expression(m_opa, unreal.MaterialExpressionAdd, -210, 420)
    mel.connect_material_expressions(rg_sum0, "", rg_sum, "A")
    mel.connect_material_expressions(mn_scaled, "", rg_sum, "B")

    n_app = mel.create_material_expression(m_opa, unreal.MaterialExpressionAppendVector, -120, 360)
    mel.connect_material_expressions(rg_sum, "", n_app, "A")
    mel.connect_material_expressions(bn, "B", n_app, "B")
    n_fin = mel.create_material_expression(m_opa, unreal.MaterialExpressionNormalize, -20, 360)
    mel.connect_material_expressions(n_app, "", n_fin, "")
    mel.connect_material_property(n_fin, "", unreal.MaterialProperty.MP_NORMAL)

    p_rdark = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -540, 80)
    p_rdark.set_editor_property("parameter_name", "RoughnessDark")
    p_rdark.set_editor_property("default_value", 0.92)
    p_rbright = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -540, 160)
    p_rbright.set_editor_property("parameter_name", "RoughnessBright")
    p_rbright.set_editor_property("default_value", 0.64)
    r_lerp = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -240, 80)
    mel.connect_material_expressions(p_rdark, "", r_lerp, "A")
    mel.connect_material_expressions(p_rbright, "", r_lerp, "B")
    mel.connect_material_expressions(dn, "G", r_lerp, "Alpha")
    mel.connect_material_property(r_lerp, "", unreal.MaterialProperty.MP_ROUGHNESS)

    p_met = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -240, -40)
    p_met.set_editor_property("parameter_name", "MetallicVal"); p_met.set_editor_property("default_value", 0.0)
    mel.connect_material_property(p_met, "", unreal.MaterialProperty.MP_METALLIC)
    p_spec = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -240, 20)
    p_spec.set_editor_property("parameter_name", "SpecularVal"); p_spec.set_editor_property("default_value", 0.28)
    mel.connect_material_property(p_spec, "", unreal.MaterialProperty.MP_SPECULAR)

    ao_c0 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -440, -140)
    ao_c0.set_editor_property("r", 0.72)
    ao_c1 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -440, -90)
    ao_c1.set_editor_property("r", 1.0)
    ao_lp = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -220, -140)
    mel.connect_material_expressions(ao_c0, "", ao_lp, "A")
    mel.connect_material_expressions(ao_c1, "", ao_lp, "B")
    mel.connect_material_expressions(det_s, "R", ao_lp, "Alpha")
    mel.connect_material_property(ao_lp, "", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)

    mel.recompile_material(m_opa)
    eal.save_loaded_asset(m_opa, False)

    # 2 & 3. M_Master_Pri_Masked_PBR & M_Master_Pri_FoliageWind_PBR + close-up MicroConcreteNormal
    for mname, is_fol in [("M_Master_Pri_Masked_PBR", False), ("M_Master_Pri_FoliageWind_PBR", True)]:
        m_fol = reset_master(mname)
        m_fol.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        m_fol.set_editor_property("two_sided", True)
        upg_pbr._try_set(m_fol, "opacity_mask_clip_value", 0.33)

        fd = mel.create_material_expression(m_fol, unreal.MaterialExpressionTextureSampleParameter2D, -520, -200)
        fd.set_editor_property("parameter_name", "BaseTex"); fd.set_editor_property("texture", det_beton)
        mel.connect_material_property(fd, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        mel.connect_material_property(fd, "A", unreal.MaterialProperty.MP_OPACITY_MASK)

        fn = mel.create_material_expression(m_fol, unreal.MaterialExpressionTextureSampleParameter2D, -520, 120)
        fn.set_editor_property("parameter_name", "BaseNormal"); fn.set_editor_property("texture", det_beton_nor)
        fn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)

        m_fmic, _ = _add_dist_fade(m_fol, mel, base_x=-1100, base_y=520)
        uv_fm = mel.create_material_expression(m_fol, unreal.MaterialExpressionTextureCoordinate, -920, 320)
        uv_fm.set_editor_property("u_tiling", 28.0); uv_fm.set_editor_property("v_tiling", 28.0)
        mn_f = mel.create_material_expression(m_fol, unreal.MaterialExpressionTextureSample, -720, 320)
        mn_f.set_editor_property("texture", micro_n)
        mn_f.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_expressions(uv_fm, "", mn_f, "UVs")

        fn_rg = mel.create_material_expression(m_fol, unreal.MaterialExpressionComponentMask, -320, 120)
        fn_rg.set_editor_property("r", True); fn_rg.set_editor_property("g", True)
        fn_rg.set_editor_property("b", False); fn_rg.set_editor_property("a", False)
        mel.connect_material_expressions(fn, "RGB", fn_rg, "")

        mn_rg = mel.create_material_expression(m_fol, unreal.MaterialExpressionComponentMask, -500, 320)
        mn_rg.set_editor_property("r", True); mn_rg.set_editor_property("g", True)
        mn_rg.set_editor_property("b", False); mn_rg.set_editor_property("a", False)
        mel.connect_material_expressions(mn_f, "RGB", mn_rg, "")

        c_fstr = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -500, 440)
        c_fstr.set_editor_property("r", 0.45)
        f_w = mel.create_material_expression(m_fol, unreal.MaterialExpressionMultiply, -360, 440)
        mel.connect_material_expressions(c_fstr, "", f_w, "A")
        mel.connect_material_expressions(m_fmic, "", f_w, "B")
        mn_f_sc = mel.create_material_expression(m_fol, unreal.MaterialExpressionMultiply, -240, 320)
        mel.connect_material_expressions(mn_rg, "", mn_f_sc, "A")
        mel.connect_material_expressions(f_w, "", mn_f_sc, "B")

        fn_sum = mel.create_material_expression(m_fol, unreal.MaterialExpressionAdd, -140, 200)
        mel.connect_material_expressions(fn_rg, "", fn_sum, "A")
        mel.connect_material_expressions(mn_f_sc, "", fn_sum, "B")
        fn_app = mel.create_material_expression(m_fol, unreal.MaterialExpressionAppendVector, -40, 200)
        mel.connect_material_expressions(fn_sum, "", fn_app, "A")
        mel.connect_material_expressions(fn, "B", fn_app, "B")
        fn_norm = mel.create_material_expression(m_fol, unreal.MaterialExpressionNormalize, 60, 200)
        mel.connect_material_expressions(fn_app, "", fn_norm, "")
        mel.connect_material_property(fn_norm, "", unreal.MaterialProperty.MP_NORMAL)

        fr = mel.create_material_expression(m_fol, unreal.MaterialExpressionScalarParameter, -520, -20)
        fr.set_editor_property("parameter_name", "RoughnessDark"); fr.set_editor_property("default_value", 0.74 if is_fol else 0.80)
        mel.connect_material_property(fr, "", unreal.MaterialProperty.MP_ROUGHNESS)
        fsp = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -520, 40)
        fsp.set_editor_property("r", 0.16)
        mel.connect_material_property(fsp, "", unreal.MaterialProperty.MP_SPECULAR)

        if is_fol:
            m_fol.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_TWO_SIDED_FOLIAGE)
            sub_mul = mel.create_material_expression(m_fol, unreal.MaterialExpressionMultiply, -240, -60)
            c_sub = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -420, -60)
            c_sub.set_editor_property("r", 0.36)
            mel.connect_material_expressions(fd, "RGB", sub_mul, "A")
            mel.connect_material_expressions(c_sub, "", sub_mul, "B")
            mel.connect_material_property(sub_mul, "", unreal.MaterialProperty.MP_SUBSURFACE_COLOR)

        mel.recompile_material(m_fol)
        eal.save_loaded_asset(m_fol, False)

    # 4. M_Master_Pri_Terrain_PBR + 0-8.5m 4K asphalt/concrete micro-detail (masked out on wet puddles)
    m_ter = reset_master("M_Master_Pri_Terrain_PBR")
    t_mac = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSampleParameter2D, -1080, -380)
    t_mac.set_editor_property("parameter_name", "BaseTex"); t_mac.set_editor_property("texture", ter_rgb_tex or det_beton)
    t_spl = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSampleParameter2D, -1080, -140)
    t_spl.set_editor_property("parameter_name", "SplatTex"); t_spl.set_editor_property("texture", ter_splat_tex or det_beton)

    uv_t = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureCoordinate, -1280, 140)
    uv_t.set_editor_property("u_tiling", 240.0); uv_t.set_editor_property("v_tiling", 240.0)

    asph_d = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 100)
    asph_d.set_editor_property("texture", det_asph or det_beton)
    mel.connect_material_expressions(uv_t, "", asph_d, "UVs")
    asph_n = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 300)
    asph_n.set_editor_property("texture", det_asph_nor or det_beton_nor)
    asph_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_t, "", asph_n, "UVs")

    grs_d = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 500)
    grs_d.set_editor_property("texture", det_grass or det_asph)
    mel.connect_material_expressions(uv_t, "", grs_d, "UVs")
    grs_n = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 700)
    grs_n.set_editor_property("texture", det_grass_nor or det_asph_nor)
    grs_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_t, "", grs_n, "UVs")

    c_asph_tint = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant3Vector, -820, 40)
    c_asph_tint.set_editor_property("constant", unreal.LinearColor(4.85, 4.90, 5.05, 1.0))
    asph_boosted = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -680, 60)
    mel.connect_material_expressions(asph_d, "RGB", asph_boosted, "A")
    mel.connect_material_expressions(c_asph_tint, "", asph_boosted, "B")
    col_road = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -520, -180)
    mel.connect_material_expressions(t_mac, "RGB", col_road, "A")
    mel.connect_material_expressions(asph_boosted, "", col_road, "B")

    c_olive = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant3Vector, -820, 520)
    c_olive.set_editor_property("constant", unreal.LinearColor(0.36, 0.44, 0.26, 1.0))
    col_lawn_raw = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -640, 500)
    mel.connect_material_expressions(asph_d, "RGB", col_lawn_raw, "A")
    mel.connect_material_expressions(c_olive, "", col_lawn_raw, "B")

    col_dry = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -360, -80)
    mel.connect_material_expressions(col_road, "", col_dry, "A")
    mel.connect_material_expressions(col_lawn_raw, "", col_dry, "B")
    mel.connect_material_expressions(t_spl, "R", col_dry, "Alpha")

    c_dry_m = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, -320)
    c_dry_m.set_editor_property("r", 1.0)
    c_wet_m = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, -270)
    c_wet_m.set_editor_property("r", 0.44)
    wet_fac = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -360, -280)
    mel.connect_material_expressions(c_dry_m, "", wet_fac, "A")
    mel.connect_material_expressions(c_wet_m, "", wet_fac, "B")
    mel.connect_material_expressions(t_spl, "B", wet_fac, "Alpha")

    col_wetted = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -180, -160)
    mel.connect_material_expressions(col_dry, "", col_wetted, "A")
    mel.connect_material_expressions(wet_fac, "", col_wetted, "B")
    col_ao = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -40, -160)
    mel.connect_material_expressions(col_wetted, "", col_ao, "A")
    mel.connect_material_expressions(t_spl, "A", col_ao, "B")

    m_tmic, _ = _add_dist_fade(m_ter, mel, base_x=-1480, base_y=900)
    uv_tm = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureCoordinate, -1280, 900)
    uv_tm.set_editor_property("u_tiling", 564.0); uv_tm.set_editor_property("v_tiling", 564.0)

    tmic_d = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 880)
    tmic_d.set_editor_property("texture", micro_d)
    tmic_d.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    mel.connect_material_expressions(uv_tm, "", tmic_d, "UVs")
    c_td0 = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -840, 840); c_td0.set_editor_property("r", 0.86)
    c_td1 = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -840, 890); c_td1.set_editor_property("r", 1.14)
    tmic_mod = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -680, 880)
    mel.connect_material_expressions(c_td0, "", tmic_mod, "A")
    mel.connect_material_expressions(c_td1, "", tmic_mod, "B")
    mel.connect_material_expressions(tmic_d, "R", tmic_mod, "Alpha")

    c_tone = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -680, 980); c_tone.set_editor_property("r", 1.0)
    tmic_faded = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -420, 900)
    mel.connect_material_expressions(c_tone, "", tmic_faded, "A")
    mel.connect_material_expressions(tmic_mod, "", tmic_faded, "B")
    mel.connect_material_expressions(m_tmic, "", tmic_faded, "Alpha")

    col_ter_fin = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, 120, -160)
    mel.connect_material_expressions(col_ao, "", col_ter_fin, "A")
    mel.connect_material_expressions(tmic_faded, "", col_ter_fin, "B")
    mel.connect_material_property(col_ter_fin, "", unreal.MaterialProperty.MP_BASE_COLOR)

    n_dry = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -520, 360)
    mel.connect_material_expressions(asph_n, "RGB", n_dry, "A")
    mel.connect_material_expressions(grs_n, "RGB", n_dry, "B")
    mel.connect_material_expressions(t_spl, "R", n_dry, "Alpha")
    n_up = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant3Vector, -520, 500)
    n_up.set_editor_property("constant", unreal.LinearColor(0.0, 0.0, 1.0, 1.0))
    n_pud = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -300, 400)
    mel.connect_material_expressions(n_dry, "", n_pud, "A")
    mel.connect_material_expressions(n_up, "", n_pud, "B")
    mel.connect_material_expressions(t_spl, "B", n_pud, "Alpha")

    tmic_n = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 1080)
    tmic_n.set_editor_property("texture", micro_n)
    tmic_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_tm, "", tmic_n, "UVs")
    tmn_rg = mel.create_material_expression(m_ter, unreal.MaterialExpressionComponentMask, -820, 1080)
    tmn_rg.set_editor_property("r", True); tmn_rg.set_editor_property("g", True)
    tmn_rg.set_editor_property("b", False); tmn_rg.set_editor_property("a", False)
    mel.connect_material_expressions(tmic_n, "RGB", tmn_rg, "")

    np_rg = mel.create_material_expression(m_ter, unreal.MaterialExpressionComponentMask, -160, 400)
    np_rg.set_editor_property("r", True); np_rg.set_editor_property("g", True)
    np_rg.set_editor_property("b", False); np_rg.set_editor_property("a", False)
    mel.connect_material_expressions(n_pud, "", np_rg, "")

    np_b = mel.create_material_expression(m_ter, unreal.MaterialExpressionComponentMask, -160, 500)
    np_b.set_editor_property("r", False); np_b.set_editor_property("g", False)
    np_b.set_editor_property("b", True); np_b.set_editor_property("a", False)
    mel.connect_material_expressions(n_pud, "", np_b, "")

    c_dryp = mel.create_material_expression(m_ter, unreal.MaterialExpressionOneMinus, -640, 1140)
    mel.connect_material_expressions(t_spl, "B", c_dryp, "")
    c_tstr = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -640, 1220); c_tstr.set_editor_property("r", 0.65)
    tmn_w0 = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -480, 1140)
    mel.connect_material_expressions(m_tmic, "", tmn_w0, "A")
    mel.connect_material_expressions(c_dryp, "", tmn_w0, "B")
    tmn_w = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -340, 1160)
    mel.connect_material_expressions(tmn_w0, "", tmn_w, "A")
    mel.connect_material_expressions(c_tstr, "", tmn_w, "B")
    tmn_sc = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -200, 1080)
    mel.connect_material_expressions(tmn_rg, "", tmn_sc, "A")
    mel.connect_material_expressions(tmn_w, "", tmn_sc, "B")

    t_rg_sum = mel.create_material_expression(m_ter, unreal.MaterialExpressionAdd, -20, 420)
    mel.connect_material_expressions(np_rg, "", t_rg_sum, "A")
    mel.connect_material_expressions(tmn_sc, "", t_rg_sum, "B")
    t_app = mel.create_material_expression(m_ter, unreal.MaterialExpressionAppendVector, 80, 440)
    mel.connect_material_expressions(t_rg_sum, "", t_app, "A")
    mel.connect_material_expressions(np_b, "", t_app, "B")
    n_ter_fin = mel.create_material_expression(m_ter, unreal.MaterialExpressionNormalize, 180, 440)
    mel.connect_material_expressions(t_app, "", n_ter_fin, "")
    mel.connect_material_property(n_ter_fin, "", unreal.MaterialProperty.MP_NORMAL)

    r_dry = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 140); r_dry.set_editor_property("r", 0.84)
    r_wet = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 200); r_wet.set_editor_property("r", 0.05)
    r_ter = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -240, 160)
    mel.connect_material_expressions(r_dry, "", r_ter, "A"); mel.connect_material_expressions(r_wet, "", r_ter, "B")
    mel.connect_material_expressions(t_spl, "B", r_ter, "Alpha")
    mel.connect_material_property(r_ter, "", unreal.MaterialProperty.MP_ROUGHNESS)

    s_dry = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 250); s_dry.set_editor_property("r", 0.22)
    s_wet = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 300); s_wet.set_editor_property("r", 0.82)
    s_ter = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -240, 260)
    mel.connect_material_expressions(s_dry, "", s_ter, "A"); mel.connect_material_expressions(s_wet, "", s_ter, "B")
    mel.connect_material_expressions(t_spl, "B", s_ter, "Alpha")
    mel.connect_material_property(s_ter, "", unreal.MaterialProperty.MP_SPECULAR)
    mel.connect_material_property(t_spl, "A", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)

    mel.recompile_material(m_ter)
    eal.save_loaded_asset(m_ter, False)

    # Ensure all terrain MaterialInstanceConstants (MI_*terrain_pripyat*) use M_Master_Pri_Terrain_PBR
    for ap in eal.list_assets(MAT_PKG, recursive=False):
        if "terrain_pripyat" not in ap.lower():
            continue
        ter_mi = eal.load_asset(ap)
        if isinstance(ter_mi, unreal.MaterialInstanceConstant):
            mel.set_material_instance_parent(ter_mi, m_ter)
            if ter_rgb_tex:
                mel.set_material_instance_texture_parameter_value(ter_mi, "BaseTex", ter_rgb_tex)
            if ter_splat_tex:
                mel.set_material_instance_texture_parameter_value(ter_mi, "SplatTex", ter_splat_tex)
            mel.update_material_instance(ter_mi)
            eal.save_loaded_asset(ter_mi, False)
            unreal.log("[2KUpgrade] Updated terrain MI: %s" % ap)

    # Rebuild Breach masters so holes & collapsed sections inherit the exact 4K micro-detail + 2K sharpness!
    for src_m in (f"{MAT_PKG}/M_Master_Pri_Opaque_PBR", f"{MAT_PKG}/M_Master_Pri_Masked_PBR"):
        dst_m = build_breach._build_breach_master(src_m)
        unreal.log("[2KUpgrade] Rebuilt Breach master: %s" % str(dst_m))


def _apply_4tier_city_lods(sm) -> bool:
    try:
        if unreal.EditorStaticMeshLibrary.get_lod_count(sm) >= 3:
            return False
        specs = (
            (1.00, 1.00),
            (0.42, 0.30),
            (0.18, 0.12),
            (0.08, 0.04),
        )
        red_list = []
        for pct, scr in specs:
            rs = unreal.EditorScriptingMeshReductionSettings()
            rs.percent_triangles = float(pct)
            rs.screen_size = float(scr)
            red_list.append(rs)
        opts = unreal.EditorScriptingMeshReductionOptions()
        opts.auto_compute_lod_screen_size = False
        opts.reduction_settings = red_list
        unreal.EditorStaticMeshLibrary.set_lods(sm, opts)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
        return True
    except Exception as exc:
        unreal.log_warning("[2KUpgrade] LOD skip on %s: %s" % (sm.get_name(), exc))
        return False


def _prepare_map_with_far_6districts(run_base_prep: bool = True):
    # Run the standard P6 native map prep first (saves PripyatP6NativeMap & exports p6_garrison_and_buildings.json)
    if run_base_prep:
        prep_map.main()

    unreal.EditorLoadingAndSavingUtils.load_map("/Game/FlyingCPP/Maps/PripyatP6NativeMap")
    world = unreal.EditorLevelLibrary.get_editor_world()
    all_b = p60._load_all_48_buildings()
    p6_keys = set(p60.Pripyat60HzEngine.P6_BUILDING_KEYS)
    rec_map = {}
    for bk, bi in all_b.items():
        for rec in bi.get("actors", []):
            rec_map[rec["label"]] = (bk, bool(bi.get("is_residential")), rec)

    sx_e, sy_e = 0.0, 0.0
    all_ed_actors = list(unreal.EditorLevelLibrary.get_all_level_actors())
    for a0 in all_ed_actors:
        if a0 and a0.get_actor_label() == "Pripyat_City_S12":
            l0 = a0.get_actor_location()
            sx_e, sy_e = float(l0.x), float(l0.y)
            break

    p6_xs, p6_ys = [], []
    for bk, bi in all_b.items():
        if bk in p6_keys and bi.get("building_center_ue4_cm"):
            bc = bi["building_center_ue4_cm"]
            p6_xs.append(float(bc[0]) + sx_e)
            p6_ys.append(float(bc[1]) + sy_e)
    p6_x0, p6_x1 = min(p6_xs) - 7500.0, max(p6_xs) + 7500.0
    p6_y0, p6_y1 = min(p6_ys) - 7500.0, max(p6_ys) + 7500.0

    def _overlaps_p6(act_obj) -> bool:
        try:
            org, ext = act_obj.get_actor_bounds(False)
            ox, oy, ex, ey = float(org.x), float(org.y), float(ext.x), float(ext.y)
            return (ox + ex >= p6_x0) and (ox - ex <= p6_x1) and (oy + ey >= p6_y0) and (oy - ey <= p6_y1)
        except Exception:
            return True

    lod_meshes_done = set()
    lod_built_cnt = 0
    far_bldg_cnt = 0
    far_tree_cnt = 0

    for act in all_ed_actors:
        if not act:
            continue
        tags_str = [str(t) for t in act.tags if not str(t).startswith("Tag_FarCity")]
        tags_set = set(tags_str)
        nm = act.get_name()

        far_tag = None
        cull_dist = 260000.0

        rec_hit = p60._match_actor_rec(act, rec_map)
        if rec_hit is not None:
            bk, _is_res, rec = rec_hit
            tier = str(rec.get("tier", "facade"))
            if (bk not in p6_keys) and (tier not in ("core", "roof_foliage")):
                far_tag = "Tag_FarCityBuilding"
                cull_dist = 260000.0
        elif (("LMChunk" in tags_set) or ("SDChunk" in tags_set) or ("DBChunk" in tags_set)) and (not _overlaps_p6(act)):
            if ("_Core" not in nm) and ("Core_" not in nm) and ("Roof_Bush" not in nm) and ("Roof_Tree" not in nm):
                far_tag = "Tag_FarCityBuilding"
                cull_dist = 260000.0
        elif nm.startswith("Pripyat_Trees_S") and (not _overlaps_p6(act)):
            far_tag = "Tag_FarCityTrees"
            cull_dist = 175000.0

        if not far_tag:
            continue

        prep_map._set_actor_mobility(act, unreal.ComponentMobility.MOVABLE)
        act.set_actor_hidden_in_game(True)
        for smc in act.get_components_by_class(unreal.StaticMeshComponent):
            smc.set_mobility(unreal.ComponentMobility.MOVABLE)
            smc.set_visibility(False, True)
            smc.set_editor_property("cast_shadow", False)
            smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            smc.set_cull_distance(cull_dist)
            sm = smc.get_editor_property("static_mesh")
            if sm:
                sm_path = sm.get_path_name()
                if sm_path not in lod_meshes_done:
                    lod_meshes_done.add(sm_path)
                    if _apply_4tier_city_lods(sm):
                        lod_built_cnt += 1

        tags_str.append(far_tag)
        act.tags = [unreal.Name(t) for t in tags_str]
        if far_tag == "Tag_FarCityBuilding":
            far_bldg_cnt += 1
        else:
            far_tree_cnt += 1

    saved = unreal.EditorLoadingAndSavingUtils.save_current_level()
    if not saved:
        saved = unreal.EditorLoadingAndSavingUtils.save_map(world, "/Game/FlyingCPP/Maps/PripyatP6NativeMap")
    unreal.log(
        "FAR_CITY_TAGGED_COUNT=%d far_bldgs=%d far_trees=%d lod_meshes_built=%d saved=%s"
        % (far_bldg_cnt + far_tree_cnt, far_bldg_cnt, far_tree_cnt, lod_built_cnt, str(saved))
    )


def main():
    _clear_readonly(r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009")
    _clear_readonly(r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\FlyingCPP\Maps")
    micro_d, micro_n = _import_2k_and_micro_textures()
    _rebuild_pbr_masters_with_micro_detail(micro_d, micro_n)
    _prepare_map_with_far_6districts()


if __name__ == "__main__":
    main()
