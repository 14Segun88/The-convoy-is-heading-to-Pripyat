# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 Importer for `SM_Def_Mothership_Carrier` (`ue4_import_mothership.py`, Python 3.7 safe):
  1. Clears read-only flags on `Content/Pripyat2009/DefenseKit/`.
  2. Reuses compiled `/Game/Pripyat2009/DefenseKit/M_Def_Master_PBR` (no master shader stall!).
  3. Imports textures & creates `MaterialInstanceConstant`s (`MI_*`) from `mothership_manifest.json`.
  4. Deletes any existing `/Game/Pripyat2009/DefenseKit/SM_Def_Mothership_Carrier` first so
     `import_uniform_scale = 100.0` (1 Blender meter -> 100 UE4 cm) applies cleanly.
  5. Saves all assets to disk so `start_pripyat_fps_ak47.bat` loads immediately.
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


def import_mothership():
    _clear_readonly(CONTENT_DEF_DIR)
    if not unreal.EditorAssetLibrary.does_directory_exist(DEF_PKG):
        unreal.EditorAssetLibrary.make_directory(DEF_PKG)

    master_pbr = unreal.EditorAssetLibrary.load_asset("{}/M_Def_Master_PBR".format(DEF_PKG))
    if not master_pbr:
        import ue4_import_defense_kit as _dk
        _dk.import_defense_kit()
        master_pbr = unreal.EditorAssetLibrary.load_asset("{}/M_Def_Master_PBR".format(DEF_PKG))
    if not master_pbr:
        raise RuntimeError("Missing /Game/Pripyat2009/DefenseKit/M_Def_Master_PBR")

    manifest_path = DEF_DIR + "/mothership_manifest.json"
    with open(manifest_path, "r", encoding="utf-8") as f:
        mf = json.load(f)

    tex_cache = {}
    for m_info in mf.get("materials", {}).values():
        dp, np_p, op = m_info.get("diff"), m_info.get("nor_gl"), m_info.get("arm")
        if dp and ("d", dp) not in tex_cache:
            tex_cache[("d", dp)] = _import_texture(dp, is_normal=False, srgb=True)
        if np_p and ("n", np_p) not in tex_cache:
            tex_cache[("n", np_p)] = _import_texture(np_p, is_normal=True, srgb=False)
        if op and ("o", op) not in tex_cache:
            tex_cache[("o", op)] = _import_texture(op, is_normal=False, srgb=False)

    mel = unreal.MaterialEditingLibrary
    mats = {}
    for m_name, m_info in mf.get("materials", {}).items():
        mi_name = "MI_" + _clean(m_name)[:50]
        mic = _make_or_load_mic(DEF_PKG, mi_name, master_pbr)
        dp, np_p, op = m_info.get("diff"), m_info.get("nor_gl"), m_info.get("arm")
        td = tex_cache.get(("d", dp))
        tn = tex_cache.get(("n", np_p))
        to = tex_cache.get(("o", op))
        rgba = m_info.get("base_rgba") or [0.35, 0.37, 0.34, 1.0]
        mel.set_material_instance_vector_parameter_value(
            mic, "Tint", unreal.LinearColor(float(rgba[0]), float(rgba[1]), float(rgba[2]), 1.0)
        )
        mel.set_material_instance_scalar_parameter_value(mic, "RoughnessVal", float(m_info.get("roughness", 0.55)))
        mel.set_material_instance_scalar_parameter_value(mic, "MetallicVal", float(m_info.get("metallic", 0.35)))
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

    entry = mf["meshes"][0]
    asset_name = entry["name"]
    asset_path = "{}/{}".format(DEF_PKG, asset_name)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        unreal.EditorAssetLibrary.delete_asset(asset_path)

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
    t.destination_name = asset_name
    t.automated = True
    t.replace_existing = True
    t.save = False
    t.options = opt
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

    sm = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not sm:
        raise RuntimeError("Failed to load imported {}".format(asset_path))

    def _lookup_mat(name):
        if not name:
            return None
        if name in mats:
            return mats[name]
        base = re.sub(r"[._]\d{3}$", "", name)
        return mats.get(base)

    cur_mats = list(sm.get_editor_property("static_materials"))
    for idx, se in enumerate(cur_mats):
        raw_imp = str(se.get_editor_property("imported_material_slot_name"))
        mf_slot = entry["materials"][idx] if idx < len(entry["materials"]) else None
        m_obj = _lookup_mat(raw_imp) or _lookup_mat(mf_slot) or master_pbr
        if m_obj:
            se.set_editor_property("material_interface", m_obj)
    sm.set_editor_property("static_materials", cur_mats)
    unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    unreal.EditorAssetLibrary.save_directory(DEF_PKG, only_if_is_dirty=False, recursive=False)

    ext = sm.get_bounds().box_extent
    print(
        "MOTHERSHIP_UE4_IMPORTED_OK=1 extent_cm=({:.1f},{:.1f},{:.1f}) mats={}".format(
            float(ext.x), float(ext.y), float(ext.z), len(cur_mats)
        )
    )


if __name__ == "__main__":
    import_mothership()
