# -*- coding: utf-8 -*-
from __future__ import annotations
"""
UE 4.27 Importer for District P6 (`D6_south_market`) Open-Source StaticMeshes & PBR Materials:
  Uses 1 compiled Parent Master PBR Material (`M_P6_PBR_Master`) + lightweight `MaterialInstanceConstant`s,
  assigns FBX StaticMesh slots via `imported_material_slot_name`, and batch-saves via `save_directory`
  (safe under headless `UE4Editor-Cmd.exe -NullRHI` as well as in-editor).

Note: Must remain Python 3.7.7 compatible (UE 4.27 embedded Python — do NOT use `:=`).
"""

import json
import math
import os
import stat
import struct
import zlib
import unreal

READY_DIR = "D:/AirSim_UE4/Assets/UE4_P6Sandbox"
MANIFEST_PATH = READY_DIR + "/p6_sandbox_manifest.json"
CONTENT_P6_DIR = r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\P6Sandbox"

PKG_ROOT = "/Game/Pripyat2009/P6Sandbox"
TEX_PKG = PKG_ROOT + "/Textures"
MAT_PKG = PKG_ROOT + "/Materials"
MESH_PKG = PKG_ROOT + "/Meshes"
MASTER_MAT_PATH = MAT_PKG + "/M_P6_PBR_Master"
DECAL_MAT_PATH = MAT_PKG + "/M_Battle_Scorch_Decal"
CRATER_PNG_PATH = READY_DIR + "/textures/T_Battle_Scorch_Crater.png"
CRATER_NORM_PNG_PATH = READY_DIR + "/textures/T_Battle_Scorch_Crater_N.png"
CRATER_VER_TAG = READY_DIR + "/textures/scorch_v2_stalker.tag"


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
    return out or "Asset"


def _ensure_dirs():
    for d in ("/Game/Pripyat2009", PKG_ROOT, TEX_PKG, MAT_PKG, MESH_PKG):
        if not unreal.EditorAssetLibrary.does_directory_exist(d):
            unreal.EditorAssetLibrary.make_directory(d)


def _cleanup_legacy_full_materials():
    """Deletes leftover `M_SM_P6_*` full materials from earlier GUI run so only MICs remain."""
    ar = unreal.AssetRegistryHelpers.get_asset_registry()
    for a in ar.get_assets_by_path(MAT_PKG, recursive=False):
        anm = str(a.asset_name)
        if anm.startswith("M_SM_P6_"):
            ap = str(a.package_name)
            try:
                unreal.EditorAssetLibrary.delete_asset(ap)
            except Exception:
                pass


def _import_tex(file_path, is_normal=False, is_linear=False, force_reimport=False):
    if not file_path or not os.path.exists(file_path):
        return None
    clean = _clean(os.path.splitext(os.path.basename(file_path))[0])[:56]
    asset_path = "{}/{}".format(TEX_PKG, clean)

    if force_reimport or (not unreal.EditorAssetLibrary.does_asset_exist(asset_path)):
        task = unreal.AssetImportTask()
        task.filename = file_path.replace("\\", "/")
        task.destination_path = TEX_PKG
        task.destination_name = clean
        task.automated = True
        task.replace_existing = True
        task.save = False
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    tex = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not tex:
        return None

    if is_normal and tex.get_editor_property("compression_settings") != unreal.TextureCompressionSettings.TC_NORMALMAP:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        tex.set_editor_property("srgb", False)
        tex.set_editor_property("flip_green_channel", True)
    elif is_linear and tex.get_editor_property("srgb"):
        tex.set_editor_property("srgb", False)
    tex.set_editor_property("never_stream", True)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _ensure_master_material(force_rebuild=False):
    if unreal.EditorAssetLibrary.does_asset_exist(MASTER_MAT_PATH):
        if not force_rebuild:
            return unreal.EditorAssetLibrary.load_asset(MASTER_MAT_PATH)
        unreal.EditorAssetLibrary.delete_asset(MASTER_MAT_PATH)

    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_P6_PBR_Master", MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    mat.set_editor_property("two_sided", True)

    white_tex = unreal.EditorAssetLibrary.load_asset("/Engine/EngineResources/WhiteSquareTexture")
    flat_nrm = _import_tex("D:/AirSim_UE4/Assets/UE4_P6Sandbox/textures/T_P6_TacCamo_Kilt_Norm.png", is_normal=True)

    p_tint = mel.create_material_expression(mat, unreal.MaterialExpressionVectorParameter, -720, -320)
    p_tint.set_editor_property("parameter_name", unreal.Name("TintColor"))
    p_tint.set_editor_property("default_value", unreal.LinearColor(1.0, 1.0, 1.0, 1.0))

    p_tex = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameter2D, -720, -100)
    p_tex.set_editor_property("parameter_name", unreal.Name("BaseColorTex"))
    if white_tex:
        p_tex.set_editor_property("texture", white_tex)

    p_use = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -720, 120)
    p_use.set_editor_property("parameter_name", unreal.Name("UseColorTex"))
    p_use.set_editor_property("default_value", 0.0)

    n_mul = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -440, -140)
    mel.connect_material_expressions(p_tex, "RGB", n_mul, "A")
    mel.connect_material_expressions(p_tint, "", n_mul, "B")

    n_lerp = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -240, -200)
    mel.connect_material_expressions(p_tint, "", n_lerp, "A")
    mel.connect_material_expressions(n_mul, "", n_lerp, "B")
    mel.connect_material_expressions(p_use, "", n_lerp, "Alpha")
    mel.connect_material_property(n_lerp, "", unreal.MaterialProperty.MP_BASE_COLOR)

    p_nrm = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameter2D, -720, 260)
    p_nrm.set_editor_property("parameter_name", unreal.Name("NormalTex"))
    p_nrm.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    if flat_nrm:
        p_nrm.set_editor_property("texture", flat_nrm)

    p_usen = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -720, 460)
    p_usen.set_editor_property("parameter_name", unreal.Name("UseNormal"))
    p_usen.set_editor_property("default_value", 0.0)

    c_flat = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, -480, 220)
    c_flat.set_editor_property("constant", unreal.LinearColor(0.0, 0.0, 1.0, 1.0))

    n_lerp_n = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -240, 260)
    mel.connect_material_expressions(c_flat, "", n_lerp_n, "A")
    mel.connect_material_expressions(p_nrm, "RGB", n_lerp_n, "B")
    mel.connect_material_expressions(p_usen, "", n_lerp_n, "Alpha")
    mel.connect_material_property(n_lerp_n, "", unreal.MaterialProperty.MP_NORMAL)

    p_met = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -260, 440)
    p_met.set_editor_property("parameter_name", unreal.Name("Metallic"))
    p_met.set_editor_property("default_value", 0.12)
    mel.connect_material_property(p_met, "", unreal.MaterialProperty.MP_METALLIC)

    p_rgh = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -260, 540)
    p_rgh.set_editor_property("parameter_name", unreal.Name("Roughness"))
    p_rgh.set_editor_property("default_value", 0.68)
    mel.connect_material_property(p_rgh, "", unreal.MaterialProperty.MP_ROUGHNESS)

    sp = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -260, 640)
    sp.set_editor_property("r", 0.22)
    mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _build_asset_mic(master_mat, mat_name, info, force_rebuild=False):
    clean_m = "MIC_" + _clean(mat_name)[:50]
    asset_path = "{}/{}".format(MAT_PKG, clean_m)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        if not force_rebuild:
            return unreal.EditorAssetLibrary.load_asset(asset_path)
        unreal.EditorAssetLibrary.delete_asset(asset_path)

    mel = unreal.MaterialEditingLibrary
    mic = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        clean_m, MAT_PKG, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew()
    )
    mel.set_material_instance_parent(mic, master_mat)

    d_tex = _import_tex(info.get("diff"))
    n_tex = _import_tex(info.get("nor_gl"), is_normal=True)

    if d_tex is not None:
        mel.set_material_instance_texture_parameter_value(mic, unreal.Name("BaseColorTex"), d_tex)
        mel.set_material_instance_scalar_parameter_value(mic, unreal.Name("UseColorTex"), 1.0)
        mel.set_material_instance_vector_parameter_value(
            mic, unreal.Name("TintColor"), unreal.LinearColor(1.0, 1.0, 1.0, 1.0)
        )
        mel.set_material_instance_scalar_parameter_value(
            mic, unreal.Name("Metallic"), float(info.get("metallic", 0.10))
        )
    else:
        rgba = list(info.get("base_rgba", [0.45, 0.46, 0.44, 1.0]))
        mt_val = float(info.get("metallic", 0.12))
        if max(float(rgba[0]), float(rgba[1]), float(rgba[2])) < 0.04 and "black" not in mat_name.lower():
            rgba = [0.14, 0.15, 0.16, 1.0]
            mt_val = max(mt_val, 0.55)
        mel.set_material_instance_scalar_parameter_value(mic, unreal.Name("UseColorTex"), 0.0)
        mel.set_material_instance_vector_parameter_value(
            mic, unreal.Name("TintColor"), unreal.LinearColor(float(rgba[0]), float(rgba[1]), float(rgba[2]), 1.0)
        )
        mel.set_material_instance_scalar_parameter_value(mic, unreal.Name("Metallic"), mt_val)

    if n_tex is not None:
        mel.set_material_instance_texture_parameter_value(mic, unreal.Name("NormalTex"), n_tex)
        mel.set_material_instance_scalar_parameter_value(mic, unreal.Name("UseNormal"), 1.0)
    else:
        mel.set_material_instance_scalar_parameter_value(mic, unreal.Name("UseNormal"), 0.0)

    mel.set_material_instance_scalar_parameter_value(
        mic, unreal.Name("Roughness"), float(info.get("roughness", 0.68))
    )
    mel.update_material_instance(mic)
    return mic


def _import_mesh(mesh_name, minfo, built_mats, force_reimport=True):
    asset_path = "{}/{}".format(MESH_PKG, mesh_name)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path) and force_reimport:
        unreal.EditorAssetLibrary.delete_asset(asset_path)

    if not unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        options = unreal.FbxImportUI()
        options.import_mesh = True
        options.import_as_skeletal = False
        options.import_materials = False
        options.import_textures = False
        options.automated_import_should_detect_type = False
        options.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
        options.static_mesh_import_data.combine_meshes = True
        options.static_mesh_import_data.auto_generate_collision = False
        options.static_mesh_import_data.generate_lightmap_u_vs = False
        options.static_mesh_import_data.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
        options.static_mesh_import_data.import_uniform_scale = 100.0

        task = unreal.AssetImportTask()
        task.filename = minfo["fbx"].replace("\\", "/")
        task.destination_path = MESH_PKG
        task.destination_name = mesh_name
        task.automated = True
        task.replace_existing = True
        task.save = False
        task.options = options
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    sm = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not sm:
        unreal.log_warning("Missing P6 StaticMesh: " + asset_path)
        return None

    # Exact slot assignment matching imported FBX material slot names (`ue4_import_ak47_kit.py` pattern)
    mat_list = list(minfo.get("materials", []))
    clean_map = {_clean(k): v for k, v in built_mats.items()}
    cur_mats = list(sm.get_editor_property("static_materials"))
    for idx, se in enumerate(cur_mats):
        imp = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
        m_obj = (
            built_mats.get(imp)
            or clean_map.get(_clean(imp))
            or built_mats.get("{}_{}".format(mesh_name, imp))
            or clean_map.get(_clean("{}_{}".format(mesh_name, imp)))
            or (built_mats.get(mat_list[idx]) if idx < len(mat_list) else None)
        )
        if m_obj:
            se.set_editor_property("material_interface", m_obj)
    sm.set_editor_property("static_materials", cur_mats)

    bs = sm.get_editor_property("body_setup")
    if bs:
        bs.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)

    _apply_mesh_lods_4tier(sm)
    unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    return sm


def import_p6_sandbox_assets(force_rebuild=False, force_reimport_meshes=True):
    _clear_readonly(CONTENT_P6_DIR)
    _ensure_dirs()
    _cleanup_legacy_full_materials()
    if force_rebuild:
        mat_assets = list(unreal.EditorAssetLibrary.list_assets(MAT_PKG, recursive=False))
        for ap in mat_assets:
            if "M_P6_PBR_Master" in str(ap):
                continue
            try:
                unreal.EditorAssetLibrary.delete_asset(ap)
            except Exception:
                pass
        if unreal.EditorAssetLibrary.does_asset_exist(MASTER_MAT_PATH):
            try:
                unreal.EditorAssetLibrary.delete_asset(MASTER_MAT_PATH)
            except Exception:
                pass
        for ap in list(unreal.EditorAssetLibrary.list_assets(TEX_PKG, recursive=False)):
            try:
                unreal.EditorAssetLibrary.delete_asset(ap)
            except Exception:
                pass
    if not os.path.exists(MANIFEST_PATH):
        raise RuntimeError("Missing P6 manifest: " + MANIFEST_PATH)
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    master_mat = _ensure_master_material(force_rebuild=force_rebuild)
    built_mats = {}
    for mname, minfo in manifest.get("materials", {}).items():
        built_mats[mname] = _build_asset_mic(master_mat, mname, minfo, force_rebuild=force_rebuild)

    meshes = {}
    for mesh_name, minfo in manifest.get("meshes", {}).items():
        sm = _import_mesh(mesh_name, minfo, built_mats, force_reimport=force_reimport_meshes)
        if sm:
            meshes[mesh_name] = sm

    unreal.EditorAssetLibrary.save_directory(PKG_ROOT, only_if_is_dirty=True, recursive=True)
    print(
        "P6_ASSETS_IMPORTED_OK meshes={} mics={}".format(len(meshes), len(built_mats))
    )
    return meshes


def _apply_mesh_lods_4tier(sm):
    """Generates 4-level Quadric LODs (LOD0..LOD3) so zoom 3x-10x keeps LOD0 while mid/far P6 units drop 8-15x tris."""
    if not sm:
        return False
    try:
        cur_cnt = int(unreal.EditorStaticMeshLibrary.get_lod_count(sm))
    except Exception:
        return False
    if cur_cnt >= 4:
        return False
    try:
        specs = (
            (1.00, 1.00),
            (0.36, 0.22),
            (0.14, 0.08),
            (0.05, 0.025),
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
        unreal.log_warning("P6 LOD build warning: {}".format(exc))
        return False


def _write_rgba_png(out_path, w, h, rows):
    def _chunk(ctype, data):
        body = ctype + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 6)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    with open(out_path, "wb") as pf:
        pf.write(png_bytes)


def _ensure_scorch_crater_png(out_path=CRATER_PNG_PATH, norm_path=CRATER_NORM_PNG_PATH):
    """Generates upgraded 512x512 S.T.A.L.K.E.R.-palette crater diffuse + normal PNGs if needed."""
    if os.path.exists(CRATER_VER_TAG) and os.path.exists(out_path) and os.path.exists(norm_path):
        return out_path, norm_path
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    os.makedirs(os.path.dirname(norm_path), exist_ok=True)
    w, h = 512, 512
    rows = bytearray()
    hfield = [0.0] * (w * h)
    for y in range(h):
        rows.append(0)
        dy = (y + 0.5) / (h * 0.5) - 1.0
        for x in range(w):
            dx = (x + 0.5) / (w * 0.5) - 1.0
            r = math.hypot(dx, dy)
            ang = math.atan2(dy, dx)
            rays = (
                0.085 * math.cos(3.0 * ang + 0.4)
                - 0.065 * math.sin(5.0 * ang - 0.9)
                + 0.045 * math.cos(8.0 * ang + 1.7)
            )
            re = r / max(0.35, 0.90 + rays)
            hv = ((x * 73856093) ^ (y * 19349663)) & 255
            jitter = hv / 255.0
            clod = 0.5 + 0.5 * math.sin(24.0 * dx + 3.1 * math.cos(19.0 * dy)) * math.cos(22.0 * dy)
            furrow = 0.5 + 0.5 * math.cos(18.0 * ang + 4.0 * r + 2.0 * jitter)
            bowl_h = -0.36 * max(0.0, 1.0 - (re / 0.65) ** 2) + 0.28 * math.exp(-((re - 0.70) / 0.14) ** 2)
            hfield[y * w + x] = bowl_h + 0.16 * (clod - 0.5) + 0.10 * (furrow - 0.5)

            if re < 0.30:
                red = int(18.0 + 7.0 * jitter)
                grn = int(18.0 + 7.0 * jitter)
                blu = int(15.0 + 6.0 * jitter)
                alp = int(242.0 * (0.94 + 0.06 * jitter))
            elif re < 0.72:
                u = (re - 0.30) / 0.42
                shade = 0.85 + 0.30 * clod + 0.10 * (jitter - 0.5)
                red = int((42.0 + 22.0 * u) * shade)
                grn = int((41.0 + 21.0 * u) * shade)
                blu = int((34.0 + 16.0 * u) * shade)
                alp = int(225.0 - 50.0 * u)
            elif re < 1.0 and r < 0.99:
                u = (re - 0.72) / 0.28
                ray_mod = 0.45 + 0.55 * furrow
                red = int(26.0 + 12.0 * jitter)
                grn = int(25.0 + 11.0 * jitter)
                blu = int(22.0 + 8.0 * jitter)
                alp = int(205.0 * ((1.0 - u) ** 2) * ray_mod)
            else:
                red, grn, blu, alp = 26, 25, 22, 0
            rows.extend((
                max(0, min(255, red)),
                max(0, min(255, grn)),
                max(0, min(255, blu)),
                max(0, min(255, alp)),
            ))

    _write_rgba_png(out_path, w, h, rows)

    nrows = bytearray()
    strength = 6.8
    for y in range(h):
        nrows.append(0)
        ym = max(0, y - 1)
        yp = min(h - 1, y + 1)
        for x in range(w):
            xm = max(0, x - 1)
            xp = min(w - 1, x + 1)
            hx = hfield[y * w + xp] - hfield[y * w + xm]
            hy = hfield[yp * w + x] - hfield[ym * w + x]
            nx = -hx * strength
            ny = hy * strength
            nz = 1.0
            inv_l = 1.0 / math.sqrt(nx * nx + ny * ny + nz * nz)
            nrows.extend((
                max(0, min(255, int((nx * inv_l * 0.5 + 0.5) * 255.0))),
                max(0, min(255, int((ny * inv_l * 0.5 + 0.5) * 255.0))),
                max(0, min(255, int((nz * inv_l * 0.5 + 0.5) * 255.0))),
                255,
            ))

    _write_rgba_png(norm_path, w, h, nrows)
    with open(CRATER_VER_TAG, "w", encoding="utf-8") as tf:
        tf.write("scorch_v2_stalker\n")
    return out_path, norm_path


def ensure_battle_decal_material(force_rebuild=False):
    """Creates & saves zero-polygon normal-mapped DeferredDecal crater material `M_Battle_Scorch_Decal`."""
    _clear_readonly(CONTENT_P6_DIR)
    norm_asset = "{}/T_Battle_Scorch_Crater_N".format(TEX_PKG)
    need_rebuild = bool(force_rebuild or (not unreal.EditorAssetLibrary.does_asset_exist(norm_asset)))
    if unreal.EditorAssetLibrary.does_asset_exist(DECAL_MAT_PATH):
        if not need_rebuild:
            return unreal.EditorAssetLibrary.load_asset(DECAL_MAT_PATH)
        unreal.EditorAssetLibrary.delete_asset(DECAL_MAT_PATH)

    _ensure_dirs()
    png_path, norm_path = _ensure_scorch_crater_png(CRATER_PNG_PATH, CRATER_NORM_PNG_PATH)
    tex = _import_tex(png_path, is_normal=False, is_linear=False, force_reimport=need_rebuild)
    tex_n = _import_tex(norm_path, is_normal=True, is_linear=True, force_reimport=need_rebuild)

    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_Battle_Scorch_Decal", MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    mat.set_editor_property("material_domain", unreal.MaterialDomain.MD_DEFERRED_DECAL)
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    mat.set_editor_property("decal_blend_mode", unreal.DecalBlendMode.DBM_TRANSLUCENT)

    t_node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -360, -140)
    if tex:
        t_node.set_editor_property("texture", tex)
    mel.connect_material_property(t_node, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(t_node, "A", unreal.MaterialProperty.MP_OPACITY)

    if tex_n:
        n_node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -360, 120)
        n_node.set_editor_property("texture", tex_n)
        n_node.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_property(n_node, "RGB", unreal.MaterialProperty.MP_NORMAL)

    r_node = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -320, 320)
    r_node.set_editor_property("r", 0.94)
    mel.connect_material_property(r_node, "", unreal.MaterialProperty.MP_ROUGHNESS)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def optimize_p6_assets_lods_and_culling():
    """Enables backface culling on closed opaque P6 meshes and builds 4-tier LOD0..LOD3 on all 5 P6 StaticMeshes."""
    _clear_readonly(CONTENT_P6_DIR)
    ensure_battle_decal_material(force_rebuild=False)
    changed_any = False

    master = unreal.EditorAssetLibrary.load_asset(MASTER_MAT_PATH)
    if master:
        try:
            if bool(master.get_editor_property("two_sided")):
                master.set_editor_property("two_sided", False)
                unreal.MaterialEditingLibrary.recompile_material(master)
                unreal.EditorAssetLibrary.save_loaded_asset(master, False)
                changed_any = True
        except Exception as exc:
            unreal.log_warning("Master mat backface toggle warn: {}".format(exc))

    two_sided_tokens = ("kilt", "sight", "glass", "screen", "wire")
    ar = unreal.AssetRegistryHelpers.get_asset_registry()
    for a in ar.get_assets_by_path(MAT_PKG, recursive=False):
        anm = str(a.asset_name).lower()
        if any(tok in anm for tok in two_sided_tokens):
            mic = unreal.EditorAssetLibrary.load_asset(str(a.object_path))
            if mic and isinstance(mic, unreal.MaterialInstanceConstant):
                try:
                    bpo = mic.get_editor_property("base_property_overrides")
                    if (not bool(bpo.get_editor_property("override_two_sided"))) or (not bool(bpo.get_editor_property("two_sided"))):
                        bpo.set_editor_property("override_two_sided", True)
                        bpo.set_editor_property("two_sided", True)
                        mic.set_editor_property("base_property_overrides", bpo)
                        unreal.MaterialEditingLibrary.update_material_instance(mic)
                        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)
                        changed_any = True
                except Exception:
                    pass

    p6_mesh_names = (
        "SM_P6_Soldier_Samurai",
        "SM_P6_Toyota_AA",
        "SM_P6_Building_AA",
        "SM_P6_StugnaP",
        "SM_P6_Minigun_Vulcan",
    )
    lods_built = 0
    for mn in p6_mesh_names:
        sm = unreal.EditorAssetLibrary.load_asset("{}/{}".format(MESH_PKG, mn))
        if _apply_mesh_lods_4tier(sm):
            lods_built += 1
            changed_any = True

    if changed_any:
        unreal.EditorAssetLibrary.save_directory(PKG_ROOT, only_if_is_dirty=True, recursive=True)
    return lods_built


if __name__ == "__main__":
    import_p6_sandbox_assets(force_rebuild=False, force_reimport_meshes=True)
