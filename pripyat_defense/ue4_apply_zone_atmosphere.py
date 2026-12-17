# -*- coding: utf-8 -*-
"""
Headless UE4 Zone Atmosphere & Facade Re-Import (`ue4_apply_zone_atmosphere.py`):
Run ONLY via `UE4Editor-Cmd.exe ... -nullrhi -nop4 -nosplash -unattended` (never in GUI mode).
  1. Loads `/Game/FlyingCPP/Maps/FlyingExampleMap`.
  2. Re-imports graded facade textures (`wall_*`, `briks_*`, `crete_*`, `roof_*`, `tile_*`)
     into `/Game/Pripyat2009/Textures/T_<stem>`.
  3. Builds `/Game/Pripyat2009/Materials/M_Zone_SkyDome` (desaturated overcast sky)
     and assigns it to `Pripyat2009_Overcast_SkyDome`.
  4. Applies dense Chernobyl mist (`Pripyat2009_Mist`), desaturated filmic PostProcessVolume
     (`Pripyat2009_Camera_PostProcess`), and overcast sun/fill lighting.
"""

from __future__ import annotations

import os
import unreal

TEX_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\textures"
TEX_PKG = "/Game/Pripyat2009/Textures"
MAT_PKG = "/Game/Pripyat2009/Materials"
PREFIXES = ("wall_", "briks_", "crete_", "roof_", "tile_")


def _clean(s: str) -> str:
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Tex"


def _try_set(obj, prop: str, val) -> bool:
    try:
        obj.set_editor_property(prop, val)
        return True
    except Exception:
        return False


def _reimport_graded_facades() -> int:
    files = sorted(
        fn for fn in os.listdir(TEX_DIR)
        if fn.lower().endswith(".png") and fn.startswith(PREFIXES)
    )
    tasks = []
    dest_names = []
    for fn in files:
        stem = os.path.splitext(fn)[0]
        dest_name = "T_" + _clean(stem)[:52]
        t = unreal.AssetImportTask()
        t.filename = os.path.join(TEX_DIR, fn).replace("\\", "/")
        t.destination_path = TEX_PKG
        t.destination_name = dest_name
        t.automated = True
        t.replace_existing = True
        t.save = False
        tasks.append(t)
        dest_names.append(dest_name)

    if tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    ok = 0
    for dn in dest_names:
        ap = "{}/{}".format(TEX_PKG, dn)
        tex = unreal.EditorAssetLibrary.load_asset(ap)
        if tex:
            _try_set(tex, "compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
            _try_set(tex, "srgb", True)
            unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
            ok += 1
    unreal.EditorAssetLibrary.save_directory(TEX_PKG, only_if_is_dirty=True, recursive=False)
    return ok


def _build_zone_skydome_mat():
    mel = unreal.MaterialEditingLibrary
    mat_path = "{}/M_Zone_SkyDome".format(MAT_PKG)
    if unreal.EditorAssetLibrary.does_asset_exist(mat_path):
        m = unreal.EditorAssetLibrary.load_asset(mat_path)
        mel.delete_all_material_expressions(m)
    else:
        m = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            "M_Zone_SkyDome", MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
        )

    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m.set_editor_property("two_sided", True)

    sky_tex = unreal.load_asset("/Game/RealismPack/Textures/overcast_sky_tonemapped")
    ts = mel.create_material_expression(m, unreal.MaterialExpressionTextureSample, -620, -60)
    if sky_tex:
        ts.set_editor_property("texture", sky_tex)
        ts.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)

    c_frac = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -620, 140)
    c_frac.set_editor_property("r", 0.85)

    lum_w = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -620, 60)
    lum_w.set_editor_property("constant", unreal.LinearColor(0.30, 0.59, 0.11, 1.0))

    dot = mel.create_material_expression(m, unreal.MaterialExpressionDotProduct, -460, 0)
    mel.connect_material_expressions(ts, "RGB", dot, "A")
    mel.connect_material_expressions(lum_w, "", dot, "B")

    lerp = mel.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -300, -10)
    mel.connect_material_expressions(ts, "RGB", lerp, "A")
    mel.connect_material_expressions(dot, "", lerp, "B")
    mel.connect_material_expressions(c_frac, "", lerp, "Alpha")

    c_tint = mel.create_material_expression(m, unreal.MaterialExpressionVectorParameter, -360, 160)
    c_tint.set_editor_property("parameter_name", "SkyTint")
    c_tint.set_editor_property("default_value", unreal.LinearColor(0.68, 0.70, 0.67, 1.0))

    mul = mel.create_material_expression(m, unreal.MaterialExpressionMultiply, -140, 20)
    mel.connect_material_expressions(lerp, "", mul, "A")
    mel.connect_material_expressions(c_tint, "", mul, "B")
    mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    unreal.EditorAssetLibrary.save_directory(MAT_PKG, only_if_is_dirty=True, recursive=False)
    return m


def apply_zone_atmosphere():
    unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")

    n_tex = _reimport_graded_facades()
    sky_mat = _build_zone_skydome_mat()

    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        lbl = act.get_actor_label()
        if lbl == "Pripyat2009_Overcast_SkyDome":
            smc = act.get_component_by_class(unreal.StaticMeshComponent)
            if smc and sky_mat:
                for idx in range(smc.get_num_materials()):
                    smc.set_material(idx, sky_mat)
        elif lbl == "Pripyat2009_Mist":
            fc = act.get_component_by_class(unreal.ExponentialHeightFogComponent)
            if fc:
                fc.set_fog_density(0.0085)
                fc.set_fog_height_falloff(0.14)
                fc.set_start_distance(800.0)
                fc.set_fog_max_opacity(0.62)
                fc.set_fog_inscattering_color(unreal.LinearColor(0.48, 0.50, 0.46, 1.0))
        elif lbl == "Pripyat2009_Camera_PostProcess":
            s = act.get_editor_property("settings")
            for prop, val in [
                ("override_color_saturation", True),
                ("color_saturation", unreal.Vector4(0.78, 0.78, 0.78, 1.0)),
                ("override_color_contrast", True),
                ("color_contrast", unreal.Vector4(1.06, 1.06, 1.06, 1.0)),
                ("override_color_gain", True),
                ("color_gain", unreal.Vector4(1.0, 1.0, 0.94, 1.0)),
                ("override_scene_color_tint", True),
                ("scene_color_tint", unreal.LinearColor(0.97, 1.0, 0.92, 1.0)),
                ("override_grain_intensity", True),
                ("grain_intensity", 0.12),
                ("override_vignette_intensity", True),
                ("vignette_intensity", 0.35),
                ("override_bloom_intensity", True),
                ("bloom_intensity", 0.14),
            ]:
                _try_set(s, prop, val)
            act.set_editor_property("settings", s)
        elif lbl == "Light Source":
            lc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if lc:
                lc.set_intensity(2.8)
                lc.set_light_color(unreal.LinearColor(0.90, 0.90, 0.85, 1.0), True)
                _try_set(lc, "light_source_angle", 8.0)
        elif lbl == "Pripyat_SkyBounce_FillLight_A":
            fc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if fc:
                fc.set_intensity(1.05)
        elif lbl == "Pripyat_SkyBounce_FillLight_B":
            fc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if fc:
                fc.set_intensity(0.0)

    unreal.EditorLevelLibrary.save_current_level()
    print("ZONE_ATMOSPHERE_APPLIED_OK=1 textures={}".format(n_tex))


if __name__ == "__main__":
    apply_zone_atmosphere()
