# -*- coding: utf-8 -*-
"""
Lightweight, zero-recompression live PBR Material Instance binder & verification renderer
for the open UE 4.27 Editor (`PID 18640`).
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from ue4_editor_bridge import run_in_live_editor

LIVE_BIND_AND_RENDER = r"""
import json, math, os, unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
PBR_MANIFEST_PATH = READY_DIR + "/pripyat2009_pbr_manifest.json"
COORDS_PATH = READY_DIR + "/ue4_placed_coords.json"
OUT_DIR = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"

TEX_PKG = "/Game/Pripyat2009/Textures"
NORM_PKG = "/Game/Pripyat2009/Normals"
MAT_PKG = "/Game/Pripyat2009/Materials"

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

with open(PBR_MANIFEST_PATH, "r", encoding="utf-8") as f:
    pbr_data = json.load(f)

# Load the 5 already-compiled PBR Master Shaders from disk (zero shader recompilation!)
masters = {
    "opaque": unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Opaque_PBR"),
    "masked": unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Masked_PBR"),
    "foliage_wind": unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_FoliageWind_PBR"),
    "glass": unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Glass_PBR"),
    "terrain": unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Terrain_PBR"),
}

det_beton_nor = unreal.EditorAssetLibrary.load_asset(NORM_PKG + "/T_detail_beton_det4_nor")
ter_rgb_tex = unreal.EditorAssetLibrary.load_asset(TEX_PKG + "/T_terrain_pripyat_rgb")
ter_splat_tex = unreal.EditorAssetLibrary.load_asset(TEX_PKG + "/T_terrain_pripyat_splat")

detail_normals_by_cat = {
    "concrete": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Concrete_Panels_N") or det_beton_nor,
    "brick": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Brick_Clay_Old_N") or det_beton_nor,
    "metal": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Metal_Rust_N") or det_beton_nor,
    "wood": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Wood_Pine_N") or det_beton_nor,
    "rock": unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Detail_Rocky_N") or det_beton_nor,
}

mel = unreal.MaterialEditingLibrary
updated_count = 0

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
    cur_parent = mi.get_editor_property("parent")
    if cur_parent == new_parent and kind != "terrain" and not mname.startswith("M_Destr_"):
        continue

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
            t_full = TEX_PKG + "/" + t_name
            if not unreal.EditorAssetLibrary.does_asset_exist(t_full) and os.path.exists(tpath):
                it = unreal.AssetImportTask()
                it.filename = tpath.replace("\\", "/")
                it.destination_path = TEX_PKG
                it.destination_name = t_name
                it.automated = True
                it.save = True
                unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([it])
            d_tex = unreal.EditorAssetLibrary.load_asset(t_full)
            if d_tex:
                mel.set_material_instance_texture_parameter_value(mi, "BaseTex", d_tex)

        npth = minfo.get("norm_tex")
        if npth and kind in ("opaque", "masked", "foliage_wind"):
            n_asset = "TN_" + _clean(os.path.splitext(os.path.basename(npth))[0])[:50]
            n_tex = unreal.EditorAssetLibrary.load_asset(NORM_PKG + "/" + n_asset)
            if n_tex:
                mel.set_material_instance_texture_parameter_value(mi, "BaseNormal", n_tex)

        if kind == "opaque":
            det_n_tex = detail_normals_by_cat.get(pbr["detail_cat"], det_beton_nor)
            if det_n_tex:
                mel.set_material_instance_texture_parameter_value(mi, "DetailNormal", det_n_tex)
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
    updated_count += 1

# Save all dirty Material Instances in one clean directory call!
unreal.EditorAssetLibrary.save_directory(MAT_PKG, only_if_is_dirty=True, recursive=False)
print(f"LIVE_PBR_UPDATED_COUNT={updated_count}")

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

snap("pbr_1_city_panorama_upgraded.png", (px + 4200.0, py - 3800.0, pz + 3600.0), -22.0, 142.0)
snap("pbr_2_wet_asphalt_puddles_street.png", (px + 1350.0, py - 420.0, pz + 185.0), -11.0, 158.0)
snap("pbr_3_facade_windows_garage_closeup.png", (px - 150.0, py + 920.0, pz + 240.0), 4.0, -152.0)
ang_bal = math.degrees(math.atan2(by - (by + 210.0), bx - (bx + 640.0)))
snap("pbr_4_destructible_balcony_closeup.png", (bx + 640.0, by + 210.0, bz - 95.0), 3.0, ang_bal)

unreal.EditorLevelLibrary.destroy_actor(cap_actor)
print("LIVE_PBR_RENDER_AND_SAVE_COMPLETE=1")
"""


def main():
    res = run_in_live_editor(LIVE_BIND_AND_RENDER, timeout_s=120.0)
    print("Bridge success:", res.get("success"), "result:", res.get("result"))
    for item in res.get("output", []):
        print(item.get("output", "").rstrip())


if __name__ == "__main__":
    main()
