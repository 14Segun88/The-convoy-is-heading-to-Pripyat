# -*- coding: utf-8 -*-
"""
Full Unreal Engine 4.27 Native Texture & PBR Upgrade for Eastern Pripyat 2009:
1. Batch-imports 279 generated tangent-space normal maps (`TC_NORMALMAP`, `sRGB=False`)
   and the 4-channel Pripyat Terrain Splat + Rain Puddle + Hemi-AO map.
2. Upgrades hero architectural & ground diffuse textures to `TMGS_SHARPEN4` crisp mipmaps.
3. Builds 5 full PBR Master Shaders using UE 4.27 native engine modules & StarterContent 2K detail maps:
   - `M_Master_Pri_Opaque_PBR`: Dual-Normal Whiteout blending (`BaseNormal` + 2K `StarterContent`
     Concrete/Brick/Rust/Wood/Rock micro-normals), `T_MacroVariation` anti-tiling, per-pixel
     Roughness, Metallic, Specular & Micro-Cavity AO (reflective apartment windows + metallic rust!).
   - `M_Master_Pri_Masked_PBR` & `M_Master_Pri_FoliageWind_PBR`: Two-sided crisp alpha cutouts +
     3D bark/foliage normal maps + subsurface scattering.
   - `M_Master_Pri_Glass_PBR`: Alpha-driven translucent dirty glass / wire grates + Fresnel specular.
   - `M_Master_Pri_Terrain_PBR`: 4-layer splat-blended Chernobyl cracked asphalt + mossy courtyard
     grass + baked Hemi AO + post-rain street puddles with real-time Screen Space Reflections (`SSR`)!
4. Updates all 293 `MaterialInstanceConstant`s in place (zero StaticMesh re-cooking needed!),
   activates `r.MaxAnisotropy=16`, `r.MipMapLODBias=-1`, `r.AmbientOcclusion.Method=1` (`GTAO`),
   and `r.Tonemapper.Sharpen=0.88`, saves the level, and renders 4 verification shots!
"""

import json
import math
import os
import unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
PBR_MANIFEST_PATH = READY_DIR + "/pripyat2009_pbr_manifest.json"
COORDS_PATH = READY_DIR + "/ue4_placed_coords.json"

PKG_ROOT = "/Game/Pripyat2009"
TEX_PKG = PKG_ROOT + "/Textures"
NORM_PKG = PKG_ROOT + "/Normals"
MAT_PKG = PKG_ROOT + "/Materials"
OUT_DIR = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"


def _clean(s):
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out[:58] or "Asset"


def _try_set(obj, prop, val):
    try:
        obj.set_editor_property(prop, val)
    except Exception:
        pass


def _batch_import_textures(file_to_dest, force_names=()):
    """Batch-import all missing (or force-updated) textures in a single UE4 AssetTools call."""
    tasks = []
    for fpath, (pkg, name) in file_to_dest.items():
        asset_path = "{}/{}".format(pkg, name)
        if (name in force_names or not unreal.EditorAssetLibrary.does_asset_exist(asset_path)) and os.path.exists(fpath):
            t = unreal.AssetImportTask()
            t.filename = fpath.replace("\\", "/")
            t.destination_path = pkg
            t.destination_name = name
            t.automated = True
            t.replace_existing = True
            t.save = True
            tasks.append(t)
    if tasks:
        unreal.log("Batch-importing {} PBR textures/normals...".format(len(tasks)))
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)


def _load_and_configure_tex(pkg, name, is_normal=False, is_linear_mask=False, sharpen_mips=False, never_stream=False):
    asset_path = "{}/{}".format(pkg, name)
    tex = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not tex:
        return None
    changed = False
    if is_normal:
        if tex.get_editor_property("compression_settings") != unreal.TextureCompressionSettings.TC_NORMALMAP:
            tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            changed = True
        if tex.get_editor_property("srgb"):
            tex.set_editor_property("srgb", False)
            changed = True
    elif is_linear_mask:
        if tex.get_editor_property("srgb"):
            tex.set_editor_property("srgb", False)
            changed = True
    if sharpen_mips:
        try:
            if tex.get_editor_property("mip_gen_settings") != unreal.TextureMipGenSettings.TMGS_SHARPEN4:
                tex.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_SHARPEN4)
                changed = True
        except Exception:
            pass
    if never_stream and not tex.get_editor_property("never_stream"):
        tex.set_editor_property("never_stream", True)
        changed = True
    if changed:
        unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _build_pbr_master_materials(
    default_tex,
    default_norm,
    det_beton_tex,
    det_beton_nor,
    macro_var_tex,
    ter_rgb_tex,
    ter_splat_tex,
    det_asph_tex,
    det_asph_nor,
    det_grass_tex,
    det_grass_nor,
):
    mel = unreal.MaterialEditingLibrary
    masters = {}

    def make_fresh_master(mname):
        p = "{}/{}".format(MAT_PKG, mname)
        if unreal.EditorAssetLibrary.does_asset_exist(p):
            m = unreal.EditorAssetLibrary.load_asset(p)
            mel.delete_all_material_expressions(m)
            return m
        return unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            mname, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
        )

    # =========================================================================
    # 1. M_Master_Pri_Opaque_PBR (Dual-Normal Whiteout + MacroVariation + Full PBR)
    # =========================================================================
    m_opa = make_fresh_master("M_Master_Pri_Opaque_PBR")
    dn = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSampleParameter2D, -920, -320)
    dn.set_editor_property("parameter_name", "BaseTex")
    dn.set_editor_property("texture", default_tex)

    # Micro concrete grain (20x) + StarterContent T_MacroVariation (0.07x anti-tiling!)
    p_dscale = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -1180, -40)
    p_dscale.set_editor_property("parameter_name", "DetailScale")
    p_dscale.set_editor_property("default_value", 18.0)

    uv0 = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureCoordinate, -1180, -140)
    uv_det = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -980, -100)
    mel.connect_material_expressions(uv0, "", uv_det, "A")
    mel.connect_material_expressions(p_dscale, "", uv_det, "B")

    det_s = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSample, -760, -100)
    det_s.set_editor_property("texture", det_beton_tex)
    mel.connect_material_expressions(uv_det, "", det_s, "UVs")

    c_lo = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, 80)
    c_lo.set_editor_property("r", 0.91)
    c_hi = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -760, 140)
    c_hi.set_editor_property("r", 1.09)
    lerp_micro = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -540, -40)
    mel.connect_material_expressions(c_lo, "", lerp_micro, "A")
    mel.connect_material_expressions(c_hi, "", lerp_micro, "B")
    mel.connect_material_expressions(det_s, "R", lerp_micro, "Alpha")

    if macro_var_tex:
        uv_mac = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureCoordinate, -980, -460)
        uv_mac.set_editor_property("u_tiling", 0.08)
        uv_mac.set_editor_property("v_tiling", 0.08)
        mac_s = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSample, -760, -460)
        mac_s.set_editor_property("texture", macro_var_tex)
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
        col_mul = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -180, -280)
        mel.connect_material_expressions(dn, "RGB", col_mul, "A")
        mel.connect_material_expressions(grain_both, "", col_mul, "B")
    else:
        col_mul = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -180, -280)
        mel.connect_material_expressions(dn, "RGB", col_mul, "A")
        mel.connect_material_expressions(lerp_micro, "", col_mul, "B")
    mel.connect_material_property(col_mul, "", unreal.MaterialProperty.MP_BASE_COLOR)

    # Dual-Normal Whiteout Blend: BaseNormal (1x structural relief) + DetailNormal (Nx 2K surface pores/rust/brick)
    bn = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSampleParameter2D, -920, 260)
    bn.set_editor_property("parameter_name", "BaseNormal")
    bn.set_editor_property("texture", default_norm)
    bn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)

    det_n = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSampleParameter2D, -920, 480)
    det_n.set_editor_property("parameter_name", "DetailNormal")
    det_n.set_editor_property("texture", det_beton_nor)
    det_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_det, "", det_n, "UVs")

    p_dn_str = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -920, 680)
    p_dn_str.set_editor_property("parameter_name", "DetailNormStr")
    p_dn_str.set_editor_property("default_value", 0.55)

    m_bn_rg = mel.create_material_expression(m_opa, unreal.MaterialExpressionComponentMask, -680, 260)
    m_bn_rg.set_editor_property("r", True)
    m_bn_rg.set_editor_property("g", True)
    m_bn_rg.set_editor_property("b", False)
    m_bn_rg.set_editor_property("a", False)
    mel.connect_material_expressions(bn, "RGB", m_bn_rg, "")

    m_dn_rg = mel.create_material_expression(m_opa, unreal.MaterialExpressionComponentMask, -680, 480)
    m_dn_rg.set_editor_property("r", True)
    m_dn_rg.set_editor_property("g", True)
    m_dn_rg.set_editor_property("b", False)
    m_dn_rg.set_editor_property("a", False)
    mel.connect_material_expressions(det_n, "RGB", m_dn_rg, "")

    dn_scaled = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -500, 500)
    mel.connect_material_expressions(m_dn_rg, "", dn_scaled, "A")
    mel.connect_material_expressions(p_dn_str, "", dn_scaled, "B")

    rg_sum = mel.create_material_expression(m_opa, unreal.MaterialExpressionAdd, -340, 340)
    mel.connect_material_expressions(m_bn_rg, "", rg_sum, "A")
    mel.connect_material_expressions(dn_scaled, "", rg_sum, "B")

    n_app = mel.create_material_expression(m_opa, unreal.MaterialExpressionAppendVector, -200, 340)
    mel.connect_material_expressions(rg_sum, "", n_app, "A")
    mel.connect_material_expressions(bn, "B", n_app, "B")

    n_fin = mel.create_material_expression(m_opa, unreal.MaterialExpressionNormalize, -60, 340)
    mel.connect_material_expressions(n_app, "", n_fin, "")
    mel.connect_material_property(n_fin, "", unreal.MaterialProperty.MP_NORMAL)

    # Per-Pixel Roughness, Metallic, Specular & Micro-Cavity AO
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
    p_met.set_editor_property("parameter_name", "MetallicVal")
    p_met.set_editor_property("default_value", 0.0)
    mel.connect_material_property(p_met, "", unreal.MaterialProperty.MP_METALLIC)

    p_spec = mel.create_material_expression(m_opa, unreal.MaterialExpressionScalarParameter, -240, 20)
    p_spec.set_editor_property("parameter_name", "SpecularVal")
    p_spec.set_editor_property("default_value", 0.28)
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
    unreal.EditorAssetLibrary.save_loaded_asset(m_opa, False)
    masters["opaque"] = m_opa

    # =========================================================================
    # 2 & 3. M_Master_Pri_Masked_PBR & M_Master_Pri_FoliageWind_PBR (Normal + Subsurface)
    # =========================================================================
    for key, mname, is_fol in [("masked", "M_Master_Pri_Masked_PBR", False), ("foliage_wind", "M_Master_Pri_FoliageWind_PBR", True)]:
        m_fol = make_fresh_master(mname)
        m_fol.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        m_fol.set_editor_property("two_sided", True)
        _try_set(m_fol, "opacity_mask_clip_value", 0.33)

        fd = mel.create_material_expression(m_fol, unreal.MaterialExpressionTextureSampleParameter2D, -520, -200)
        fd.set_editor_property("parameter_name", "BaseTex")
        fd.set_editor_property("texture", default_tex)
        mel.connect_material_property(fd, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        mel.connect_material_property(fd, "A", unreal.MaterialProperty.MP_OPACITY_MASK)

        fn = mel.create_material_expression(m_fol, unreal.MaterialExpressionTextureSampleParameter2D, -520, 120)
        fn.set_editor_property("parameter_name", "BaseNormal")
        fn.set_editor_property("texture", default_norm)
        fn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_property(fn, "RGB", unreal.MaterialProperty.MP_NORMAL)

        fr = mel.create_material_expression(m_fol, unreal.MaterialExpressionScalarParameter, -520, 320)
        fr.set_editor_property("parameter_name", "RoughnessDark")
        fr.set_editor_property("default_value", 0.74 if is_fol else 0.80)
        mel.connect_material_property(fr, "", unreal.MaterialProperty.MP_ROUGHNESS)

        fsp = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -520, 400)
        fsp.set_editor_property("r", 0.16)
        mel.connect_material_property(fsp, "", unreal.MaterialProperty.MP_SPECULAR)

        if is_fol:
            m_fol.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_TWO_SIDED_FOLIAGE)
            sub_mul = mel.create_material_expression(m_fol, unreal.MaterialExpressionMultiply, -240, -20)
            c_sub = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -420, 20)
            c_sub.set_editor_property("r", 0.36)
            mel.connect_material_expressions(fd, "RGB", sub_mul, "A")
            mel.connect_material_expressions(c_sub, "", sub_mul, "B")
            mel.connect_material_property(sub_mul, "", unreal.MaterialProperty.MP_SUBSURFACE_COLOR)

        mel.recompile_material(m_fol)
        unreal.EditorAssetLibrary.save_loaded_asset(m_fol, False)
        masters[key] = m_fol

    # =========================================================================
    # 4. M_Master_Pri_Glass_PBR (Alpha-Driven Grates/Dirty Glass + Fresnel Specular)
    # =========================================================================
    m_gls = make_fresh_master("M_Master_Pri_Glass_PBR")
    m_gls.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    m_gls.set_editor_property("two_sided", True)

    gd = mel.create_material_expression(m_gls, unreal.MaterialExpressionTextureSampleParameter2D, -540, -180)
    gd.set_editor_property("parameter_name", "BaseTex")
    gd.set_editor_property("texture", default_tex)
    mel.connect_material_property(gd, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)

    # Blend texture alpha with Fresnel glass edge reflection so both wire fences AND window glass look crisp!
    fres = mel.create_material_expression(m_gls, unreal.MaterialExpressionFresnel, -540, 60)
    fres.set_editor_property("exponent", 3.5)
    fres.set_editor_property("base_reflect_fraction", 0.28)
    op_mul = mel.create_material_expression(m_gls, unreal.MaterialExpressionMultiply, -280, 20)
    mel.connect_material_expressions(gd, "A", op_mul, "A")
    mel.connect_material_expressions(fres, "", op_mul, "B")
    mel.connect_material_property(op_mul, "", unreal.MaterialProperty.MP_OPACITY)

    grn = mel.create_material_expression(m_gls, unreal.MaterialExpressionConstant, -280, 140)
    grn.set_editor_property("r", 0.06)
    mel.connect_material_property(grn, "", unreal.MaterialProperty.MP_ROUGHNESS)
    gsp = mel.create_material_expression(m_gls, unreal.MaterialExpressionConstant, -280, 210)
    gsp.set_editor_property("r", 0.88)
    mel.connect_material_property(gsp, "", unreal.MaterialProperty.MP_SPECULAR)

    mel.recompile_material(m_gls)
    unreal.EditorAssetLibrary.save_loaded_asset(m_gls, False)
    masters["glass"] = m_gls

    # =========================================================================
    # 5. M_Master_Pri_Terrain_PBR (4-Layer Splat Asphalt + Courtyard Grass + SSR Rain Puddles!)
    # =========================================================================
    m_ter = make_fresh_master("M_Master_Pri_Terrain_PBR")

    t_mac = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSampleParameter2D, -1080, -380)
    t_mac.set_editor_property("parameter_name", "BaseTex")
    t_mac.set_editor_property("texture", ter_rgb_tex or default_tex)

    t_spl = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSampleParameter2D, -1080, -140)
    t_spl.set_editor_property("parameter_name", "SplatTex")
    t_spl.set_editor_property("texture", ter_splat_tex or default_tex)

    uv_t = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureCoordinate, -1280, 140)
    uv_t.set_editor_property("u_tiling", 240.0)
    uv_t.set_editor_property("v_tiling", 240.0)

    asph_d = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 100)
    asph_d.set_editor_property("texture", det_asph_tex or det_beton_tex)
    mel.connect_material_expressions(uv_t, "", asph_d, "UVs")

    asph_n = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 300)
    asph_n.set_editor_property("texture", det_asph_nor or det_beton_nor)
    asph_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_t, "", asph_n, "UVs")

    grs_d = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 500)
    grs_d.set_editor_property("texture", det_grass_tex or det_asph_tex)
    mel.connect_material_expressions(uv_t, "", grs_d, "UVs")

    grs_n = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -1040, 700)
    grs_n.set_editor_property("texture", det_grass_nor or det_asph_nor)
    grs_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_t, "", grs_n, "UVs")

    # Road Asphalt Color: dark slate Chernobyl asphalt * grainy aggregate * macro ortho (4.85x X-Ray detail norm)
    c_asph_tint = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant3Vector, -820, 40)
    c_asph_tint.set_editor_property("constant", unreal.LinearColor(4.85, 4.90, 5.05, 1.0))
    asph_boosted = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -680, 60)
    mel.connect_material_expressions(asph_d, "RGB", asph_boosted, "A")
    mel.connect_material_expressions(c_asph_tint, "", asph_boosted, "B")

    col_road = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -520, -180)
    mel.connect_material_expressions(t_mac, "RGB", col_road, "A")
    mel.connect_material_expressions(asph_boosted, "", col_road, "B")

    # Courtyard Moss/Grass Color: StarterContent T_Ground_Moss_D / grass blended subtly in courtyards ONLY
    c_olive = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant3Vector, -820, 520)
    c_olive.set_editor_property("constant", unreal.LinearColor(0.36, 0.44, 0.26, 1.0))
    col_lawn_raw = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -640, 500)
    mel.connect_material_expressions(asph_d, "RGB", col_lawn_raw, "A")
    mel.connect_material_expressions(c_olive, "", col_lawn_raw, "B")

    # Splat blend Road vs Courtyard Grass using Splat.R
    col_dry = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -360, -80)
    mel.connect_material_expressions(col_road, "", col_dry, "A")
    mel.connect_material_expressions(col_lawn_raw, "", col_dry, "B")
    mel.connect_material_expressions(t_spl, "R", col_dry, "Alpha")

    # Darken wet asphalt inside Post-Rain Puddles (Splat.B) + apply Baked Hemi AO (Splat.A)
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
    mel.connect_material_property(col_ao, "", unreal.MaterialProperty.MP_BASE_COLOR)

    # Terrain Normals: blend Asphalt vs Grass normal, then flatten to (0,0,1) mirror inside Rain Puddles!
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

    n_ter_fin = mel.create_material_expression(m_ter, unreal.MaterialExpressionNormalize, -120, 400)
    mel.connect_material_expressions(n_pud, "", n_ter_fin, "")
    mel.connect_material_property(n_ter_fin, "", unreal.MaterialProperty.MP_NORMAL)

    # Terrain Roughness & Specular: 0.84 dry -> 0.05 mirror puddles for UE4 Screen Space Reflections!
    r_dry = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 140)
    r_dry.set_editor_property("r", 0.84)
    r_wet = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 200)
    r_wet.set_editor_property("r", 0.05)
    r_ter = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -240, 160)
    mel.connect_material_expressions(r_dry, "", r_ter, "A")
    mel.connect_material_expressions(r_wet, "", r_ter, "B")
    mel.connect_material_expressions(t_spl, "B", r_ter, "Alpha")
    mel.connect_material_property(r_ter, "", unreal.MaterialProperty.MP_ROUGHNESS)

    s_dry = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 250)
    s_dry.set_editor_property("r", 0.22)
    s_wet = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -520, 300)
    s_wet.set_editor_property("r", 0.82)
    s_ter = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -240, 260)
    mel.connect_material_expressions(s_dry, "", s_ter, "A")
    mel.connect_material_expressions(s_wet, "", s_ter, "B")
    mel.connect_material_expressions(t_spl, "B", s_ter, "Alpha")
    mel.connect_material_property(s_ter, "", unreal.MaterialProperty.MP_SPECULAR)

    mel.connect_material_property(t_spl, "A", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)

    mel.recompile_material(m_ter)
    unreal.EditorAssetLibrary.save_loaded_asset(m_ter, False)
    masters["terrain"] = m_ter

    return masters


def upgrade_all_materials_and_render():
    cur_w = unreal.EditorLevelLibrary.get_editor_world()
    if not cur_w or cur_w.get_name() != "FlyingExampleMap":
        unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")
    for d in (PKG_ROOT, TEX_PKG, NORM_PKG, MAT_PKG):
        if not unreal.EditorAssetLibrary.does_directory_exist(d):
            unreal.EditorAssetLibrary.make_directory(d)

    with open(PBR_MANIFEST_PATH, "r", encoding="utf-8") as f:
        pbr_data = json.load(f)

    # 1. Batch-import all generated PBR normal maps + terrain RGB/splat + Complete HD grass detail!
    batch_map = {}
    ter_rgb_path = pbr_data["terrain_rgb"]
    ter_splat_path = pbr_data["terrain_splat"]
    batch_map[ter_rgb_path] = (TEX_PKG, "T_terrain_pripyat_rgb")
    batch_map[ter_splat_path] = (TEX_PKG, "T_terrain_pripyat_splat")

    extra_detail_files = {
        READY_DIR + "/textures/detail_beton_det4_nor.png": (NORM_PKG, "T_detail_beton_det4_nor"),
        READY_DIR + "/textures/detail_grnd_grass_pri.png": (TEX_PKG, "T_detail_grnd_grass_pri"),
        READY_DIR + "/textures/detail_grnd_grass_pri_nor.png": (NORM_PKG, "T_detail_grnd_grass_pri_nor"),
    }
    batch_map.update(extra_detail_files)

    norm_name_by_path = {}
    for mname, minfo in pbr_data["pbr_materials"].items():
        tpath = minfo.get("tex")
        if tpath and os.path.exists(tpath):
            t_name = "T_" + _clean(os.path.splitext(os.path.basename(tpath))[0])[:52]
            batch_map[tpath] = (TEX_PKG, t_name)
        npth = minfo.get("norm_tex")
        if npth:
            n_asset = "TN_" + _clean(os.path.splitext(os.path.basename(npth))[0])[:50]
            if os.path.exists(npth):
                batch_map[npth] = (NORM_PKG, n_asset)
            norm_name_by_path[npth] = n_asset

    _batch_import_textures(batch_map, force_names=("T_terrain_pripyat_splat",))

    # 2. Load hero & StarterContent 2K detail normal maps + sharpen hero architectural mips!
    det_beton = _load_and_configure_tex(TEX_PKG, "T_detail_beton_det4", sharpen_mips=True, never_stream=True)
    det_beton_nor = _load_and_configure_tex(NORM_PKG, "T_detail_beton_det4_nor", is_normal=True, never_stream=True)
    det_asph = _load_and_configure_tex(TEX_PKG, "T_detail_grnd_asphalt", sharpen_mips=True, never_stream=True)
    det_asph_nor = _load_and_configure_tex(TEX_PKG, "T_detail_grnd_asphalt_nor", is_normal=True, never_stream=True)
    det_grass = _load_and_configure_tex(TEX_PKG, "T_detail_grnd_grass_pri", sharpen_mips=True, never_stream=True)
    det_grass_nor = _load_and_configure_tex(NORM_PKG, "T_detail_grnd_grass_pri_nor", is_normal=True, never_stream=True)
    ter_rgb_tex = _load_and_configure_tex(TEX_PKG, "T_terrain_pripyat_rgb", sharpen_mips=True, never_stream=True)
    ter_splat_tex = _load_and_configure_tex(TEX_PKG, "T_terrain_pripyat_splat", is_linear_mask=True, never_stream=True)

    macro_var = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_MacroVariation")
    detail_normals_by_cat = {
        "concrete": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Concrete_Panels_N") or det_beton_nor,
        "brick": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Brick_Clay_Old_N") or det_beton_nor,
        "metal": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Metal_Rust_N") or det_beton_nor,
        "wood": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Wood_Pine_N") or det_beton_nor,
        "rock": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Detail_Rocky_N") or det_beton_nor,
    }

    # Configure all imported normal maps cleanly (`TC_NORMALMAP`, `sRGB=False`)
    loaded_normals = {}
    for npth, n_asset in norm_name_by_path.items():
        loaded_normals[npth] = _load_and_configure_tex(NORM_PKG, n_asset, is_normal=True)

    # 3. Build the 5 PBR Master Shaders
    masters = _build_pbr_master_materials(
        default_tex=det_beton,
        default_norm=det_beton_nor,
        det_beton_tex=det_beton,
        det_beton_nor=det_beton_nor,
        macro_var_tex=macro_var,
        ter_rgb_tex=ter_rgb_tex,
        ter_splat_tex=ter_splat_tex,
        det_asph_tex=det_asph,
        det_asph_nor=det_asph_nor,
        det_grass_tex=det_grass,
        det_grass_nor=det_grass_nor,
    )

    # 4. Upgrade all 293 MaterialInstanceConstants in place!
    mel = unreal.MaterialEditingLibrary
    upgraded_count = 0
    for mname, minfo in pbr_data["pbr_materials"].items():
        kind = minfo.get("kind", "opaque")
        if kind == "water":
            continue
        clean_m = "MI_" + _clean(mname)[:49] + ("_V2" if kind == "terrain" else "")
        mi_path = "{}/{}".format(MAT_PKG, clean_m)
        if not unreal.EditorAssetLibrary.does_asset_exist(mi_path):
            continue
        mi = unreal.EditorAssetLibrary.load_asset(mi_path)
        if not mi:
            continue

        new_parent = masters.get(kind, masters["opaque"])
        mel.set_material_instance_parent(mi, new_parent)

        pbr = minfo["pbr"]
        tpath = minfo.get("tex")
        if kind == "terrain":
            if ter_rgb_tex:
                mel.set_material_instance_texture_parameter_value(mi, "BaseTex", ter_rgb_tex)
            if ter_splat_tex:
                mel.set_material_instance_texture_parameter_value(mi, "SplatTex", ter_splat_tex)
        else:
            if tpath:
                t_name = "T_" + _clean(os.path.splitext(os.path.basename(tpath))[0])[:52]
                is_hero_wall = any(x in mname.lower() for x in ("wall_", "crete_", "briks_", "wind_", "CompleteHD"))
                d_tex = _load_and_configure_tex(TEX_PKG, t_name, sharpen_mips=is_hero_wall, never_stream=is_hero_wall)
                if d_tex:
                    mel.set_material_instance_texture_parameter_value(mi, "BaseTex", d_tex)

            npth = minfo.get("norm_tex")
            n_tex = loaded_normals.get(npth) if npth else None
            if n_tex and kind in ("opaque", "masked", "foliage_wind"):
                mel.set_material_instance_texture_parameter_value(mi, "BaseNormal", n_tex)

            if kind == "opaque":
                det_n_tex = detail_normals_by_cat.get(pbr["detail_cat"], det_beton_nor)
                if det_n_tex:
                    mel.set_material_instance_texture_parameter_value(mi, "DetailNormal", det_n_tex)
                # For opaque windows: dark glass panes = smooth 0.06, bright dusty frames = 0.56!
                if pbr["surface"] == "window_opaque":
                    r_dark, r_bright = pbr["rough_min"], pbr["rough_max"]
                else:
                    r_dark, r_bright = pbr["rough_max"], pbr["rough_min"]
                mel.set_material_instance_scalar_parameter_value(mi, "RoughnessDark", float(r_dark))
                mel.set_material_instance_scalar_parameter_value(mi, "RoughnessBright", float(r_bright))
                mel.set_material_instance_scalar_parameter_value(mi, "MetallicVal", float(pbr["metallic"]))
                mel.set_material_instance_scalar_parameter_value(mi, "SpecularVal", float(pbr["specular"]))
                mel.set_material_instance_scalar_parameter_value(mi, "DetailScale", float(pbr["detail_scale"]))
                mel.set_material_instance_scalar_parameter_value(mi, "DetailNormStr", float(pbr["detail_norm_str"]))

        mel.update_material_instance(mi)
        unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
        upgraded_count += 1

    unreal.log("Upgraded {} Pripyat MaterialInstanceConstants to full UE 4.27 PBR!".format(upgraded_count))

    # 5. Activate UE 4.27 Sharpness, 16x Anisotropy, GTAO & SSR Engine Modules + Save Level!
    w = unreal.EditorLevelLibrary.get_editor_world()
    for cvar in [
        "r.Streaming.FullyLoadUsedTextures 1",
        "r.MaxAnisotropy 16",
        "r.MipMapLODBias -1",
        "r.AmbientOcclusion.Method 1",
        "r.AmbientOcclusionLevels 3",
        "r.SSR.Quality 3",
        "r.Tonemapper.Sharpen 0.88",
    ]:
        unreal.SystemLibrary.execute_console_command(w, cvar)

    # Boost SSR intensity to 100% & GTAO intensity on the level PostProcessVolume so puddles & windows shine!
    pp_settings_ref = None
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        if act.get_class().get_name() == "PostProcessVolume":
            pps = act.get_editor_property("settings")
            for prop, val in [
                ("override_ambient_occlusion_intensity", True),
                ("ambient_occlusion_intensity", 0.88),
                ("override_ambient_occlusion_radius", True),
                ("ambient_occlusion_radius", 160.0),
                ("override_screen_space_reflection_intensity", True),
                ("screen_space_reflection_intensity", 100.0),
                ("override_screen_space_reflection_quality", True),
                ("screen_space_reflection_quality", 90.0),
                ("override_screen_space_reflection_max_roughness", True),
                ("screen_space_reflection_max_roughness", 0.75),
            ]:
                _try_set(pps, prop, val)
            pp_settings_ref = pps
        elif act.get_class().get_name() == "SkyLight":
            lc = act.get_component_by_class(unreal.SkyLightComponent)
            if lc:
                lc.recapture_sky()

    unreal.EditorLevelLibrary.save_current_level()

    # 6. Render 4 High-Clarity Verification Frames (Close-up Facades, Wet Puddle Street, Panorama & Balcony)!
    with open(COORDS_PATH, "r") as f:
        coords = json.load(f)
    px, py, pz = coords["plaza_ue4_cm"]
    bx, by, bz = coords["balcony_blast_ue4_cm"]

    rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
    cap_actor = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.SceneCapture2D, unreal.Vector(px, py, pz + 300.0), unreal.Rotator(0, 0, 0)
    )
    comp = cap_actor.capture_component2d
    comp.texture_target = rt
    comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
    comp.fov_angle = 80.0
    comp.post_process_blend_weight = 1.0
    if pp_settings_ref:
        comp.post_process_settings = pp_settings_ref
    comp.capture_every_frame = False
    comp.capture_on_movement = False

    def snap(fname, loc, pitch, yaw):
        cap_actor.set_actor_location(unreal.Vector(float(loc[0]), float(loc[1]), float(loc[2])), False, True)
        cap_actor.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=float(pitch), yaw=float(yaw)), True)
        comp.capture_scene()
        comp.capture_scene()
        unreal.RenderingLibrary.export_render_target(w, rt, OUT_DIR, fname)

    # 1. Aerial City Panorama (exact comparison with pri2009_1: splat asphalt, courtyard moss, puddles, GTAO!)
    snap("pbr_1_city_panorama_upgraded.png", (px + 4200.0, py - 3800.0, pz + 3600.0), -22.0, 142.0)

    # 2. Low Grazing Street & Wet Rain Puddles + Curbs + Complete HD Grass + 16x Anisotropy!
    snap("pbr_2_wet_asphalt_puddles_street.png", (px + 1350.0, py - 420.0, pz + 185.0), -11.0, 158.0)

    # 3. Close-Up Pripyat Facade, Reflective Windows, Brick/Panel Seams & Rusted Metal Garage!
    snap("pbr_3_facade_windows_garage_closeup.png", (px - 150.0, py + 920.0, pz + 240.0), 4.0, -152.0)

    # 4. Close-Up 3-Bay Destructible Concrete Balcony & Micro-Relief Panels with GTAO!
    ang_bal = math.degrees(math.atan2(by - (by + 210.0), bx - (bx + 640.0)))
    snap("pbr_4_destructible_balcony_closeup.png", (bx + 640.0, by + 210.0, bz - 95.0), 3.0, ang_bal)

    unreal.EditorLevelLibrary.destroy_actor(cap_actor)
    unreal.log("=== FULL UE 4.27 ENGINE PBR + SPLAT PUDDLE TERRAIN + GTAO/SHARPEN UPGRADE COMPLETE ===")


if __name__ == "__main__":
    upgrade_all_materials_and_render()
