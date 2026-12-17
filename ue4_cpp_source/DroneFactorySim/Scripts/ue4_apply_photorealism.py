# -*- coding: utf-8 -*-
"""
UE 4.27 Photorealism & 60-FPS Optimization Builder (DroneFactorySim).

Upgrades the entire world to real-camera UAV visual quality:
1. Real 32-bit Overcast Sky HDRI Cubemap lighting (SkyLight SLS_SPECIFIED_CUBEMAP) +
   seamless 360° Overcast Cloud Sky Dome (replaces flat blue gradient sky & removes AtmosphericFog washout).
2. Wet Rain-Puddled Chernobyl Asphalt & Pier Concrete (dual-scale UV puddle mask + SSR reflections).
3. Volumetric Chernobyl River Mist (ExponentialHeightFog + VolumetricFog, fog_max_opacity=0.42 so real clouds shine).
4. Authentic Pripyat & post-Soviet photorealistic architecture and vehicles:
   - Photographed 8K 9-story Soviet Concrete Panelkas (Soviet_Panel_8K) lining the main Pripyat avenue
   - 4K PBR Ruined 5-Story Brick/Plaster Apartment Block & Fly-Through Factory Hall
   - Iconic Pripyat Ferris Wheel & Scanned "Lazurny" Swimming Pool
   - Scanned Soviet PO-2 Concrete Fence with real weathered concrete & graffiti
   - Real Camera Scans: Rusty Soviet IZH-2715 Van, Camo ZIL-157 KUNG, Soviet Military KUNG,
     plus BTR-80 APC, Ural-4320 Fuel Tanker, ZIL-131, 4K PBR Military Compressor, and MK II Patrol Boats!
5. Applies UAV CMOS camera PostProcess (ACES Filmic Tonemapper, SSR=100%, SSAO=0.85, balanced exposure).
"""

import json
import os
import unreal

PACK_DIR = "D:/AirSim_UE4/Assets/UE4_RealismPack"
MANIFEST_PATH = PACK_DIR + "/realism_manifest.json"
HDR_FILE = "D:/AirSim_UE4/Assets/RealismPack/overcast_sky_2k.hdr"
GROUND_TEX_DIR = "D:/AirSim_UE4/Assets/Objaverse/ground_tex"

PKG_ROOT = "/Game/RealismPack"
TEX_PKG = PKG_ROOT + "/Textures"
MAT_PKG = PKG_ROOT + "/Materials"
MESH_PKG = PKG_ROOT + "/Meshes"


def _clean(s):
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "Asset"


def _ensure_dirs():
    for d in (PKG_ROOT, TEX_PKG, MAT_PKG, MESH_PKG):
        if not unreal.EditorAssetLibrary.does_directory_exist(d):
            unreal.EditorAssetLibrary.make_directory(d)


def _import_asset_file(file_path, dest_pkg, dest_name):
    asset_path = "{}/{}".format(dest_pkg, dest_name)
    if not unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        task = unreal.AssetImportTask()
        task.filename = file_path.replace("\\", "/")
        task.destination_path = dest_pkg
        task.destination_name = dest_name
        task.automated = True
        task.replace_existing = True
        task.save = True
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    return unreal.EditorAssetLibrary.load_asset(asset_path)


def _import_tex(file_path, is_normal=False, is_linear=False):
    if not file_path or not os.path.exists(file_path):
        return None
    clean = _clean(os.path.splitext(os.path.basename(file_path))[0])[:56]
    asset_path = "{}/{}".format(TEX_PKG, clean)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)
    tex = _import_asset_file(file_path, TEX_PKG, clean)
    if not tex:
        return None
    if is_normal:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        tex.set_editor_property("srgb", False)
        tex.set_editor_property("flip_green_channel", True)
    elif is_linear:
        tex.set_editor_property("srgb", False)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _build_wet_puddle_material(mat_name, diff_file, nor_file, rough_file, fine_tile, macro_tile, wet_bias=0.48):
    """Build wet post-rain asphalt/concrete with dual-scale puddle reflections (SSR) at 60 FPS."""
    asset_path = "{}/{}".format(MAT_PKG, mat_name)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)

    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        mat_name, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )

    uv_fine = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -860, -180)
    uv_fine.set_editor_property("u_tiling", float(fine_tile))
    uv_fine.set_editor_property("v_tiling", float(fine_tile))

    uv_macro = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -860, 260)
    uv_macro.set_editor_property("u_tiling", float(macro_tile))
    uv_macro.set_editor_property("v_tiling", float(macro_tile))

    d_tex = _import_tex(os.path.join(GROUND_TEX_DIR, diff_file))
    n_tex = _import_tex(os.path.join(GROUND_TEX_DIR, nor_file), is_normal=True)
    r_tex = _import_tex(os.path.join(GROUND_TEX_DIR, rough_file), is_linear=True)

    puddle_samp = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -620, 260)
    puddle_samp.set_editor_property("texture", r_tex)
    puddle_samp.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    mel.connect_material_expressions(uv_macro, "", puddle_samp, "UVs")

    pow_node = mel.create_material_expression(mat, unreal.MaterialExpressionPower, -380, 260)
    pow_node.set_editor_property("const_exponent", 3.6)
    mel.connect_material_expressions(puddle_samp, "R", pow_node, "Base")

    dn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -620, -220)
    dn.set_editor_property("texture", d_tex)
    mel.connect_material_expressions(uv_fine, "", dn, "UVs")

    c_wet_tint = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -620, -40)
    c_wet_tint.set_editor_property("r", float(wet_bias))
    c_dry_tint = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -620, 40)
    c_dry_tint.set_editor_property("r", 0.94)
    lerp_tint = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -380, -80)
    mel.connect_material_expressions(c_wet_tint, "", lerp_tint, "A")
    mel.connect_material_expressions(c_dry_tint, "", lerp_tint, "B")
    mel.connect_material_expressions(pow_node, "", lerp_tint, "Alpha")

    mul_col = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -180, -180)
    mel.connect_material_expressions(dn, "RGB", mul_col, "A")
    mel.connect_material_expressions(lerp_tint, "", mul_col, "B")
    mel.connect_material_property(mul_col, "", unreal.MaterialProperty.MP_BASE_COLOR)

    nn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -620, 520)
    nn.set_editor_property("texture", n_tex)
    nn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    mel.connect_material_expressions(uv_fine, "", nn, "UVs")
    mel.connect_material_property(nn, "RGB", unreal.MaterialProperty.MP_NORMAL)

    # Roughness: 0.10 wet puddles (reflects buildings & clouds via SSR) -> 0.85 matte dry asphalt
    r_wet = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -380, 420)
    r_wet.set_editor_property("r", 0.10)
    r_dry = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -380, 500)
    r_dry.set_editor_property("r", 0.85)
    lerp_rough = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -180, 360)
    mel.connect_material_expressions(r_wet, "", lerp_rough, "A")
    mel.connect_material_expressions(r_dry, "", lerp_rough, "B")
    mel.connect_material_expressions(pow_node, "", lerp_rough, "Alpha")
    mel.connect_material_property(lerp_rough, "", unreal.MaterialProperty.MP_ROUGHNESS)

    sp = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -180, 480)
    sp.set_editor_property("r", 0.35)
    mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _build_scan_mat(mat_name, info):
    suffix = "_SkyV3" if info.get("is_sky_unlit") else "_CleanV2"
    clean_m = "M_" + _clean(mat_name)[:46] + suffix
    asset_path = "{}/{}".format(MAT_PKG, clean_m)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)

    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        clean_m, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    mat.set_editor_property("two_sided", True)
    d_tex = _import_tex(info.get("diff"))

    if info.get("is_sky_unlit"):
        mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
        dn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -520, 0)
        dn.set_editor_property("texture", d_tex)
        pw = mel.create_material_expression(mat, unreal.MaterialExpressionPower, -320, 0)
        pw.set_editor_property("const_exponent", 1.45)
        mel.connect_material_expressions(dn, "RGB", pw, "Base")
        mul = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -140, 0)
        c = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -320, 180)
        c.set_editor_property("r", 0.58)
        mel.connect_material_expressions(pw, "", mul, "A")
        mel.connect_material_expressions(c, "", mul, "B")
        mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    else:
        # Clean diffuse-driven photogrammetry shading (avoids decimated tangent-normal confetti noise!)
        if d_tex:
            dn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, -180)
            dn.set_editor_property("texture", d_tex)
            mel.connect_material_property(dn, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        rn = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 240)
        rn.set_editor_property("r", 0.84)
        mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)
        sp = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 340)
        sp.set_editor_property("r", 0.12)
        mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _build_clean_po2_fence_mat():
    """Ensure Soviet PO-2 concrete fence uses clean photographic concrete+graffiti without grazing normal speckles."""
    asset_path = "{}/M_Soviet_PO2_Clean".format(MAT_PKG)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)
    d_tex = unreal.EditorAssetLibrary.load_asset("/Game/RealPripyat/Textures/Soviet_PO2_Fence_Image_0")
    if not d_tex:
        return None
    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_Soviet_PO2_Clean", MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    mat.set_editor_property("two_sided", True)
    dn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, -120)
    dn.set_editor_property("texture", d_tex)
    mel.connect_material_property(dn, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
    rn = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 160)
    rn.set_editor_property("r", 0.88)
    mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)
    sp = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 260)
    sp.set_editor_property("r", 0.10)
    mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _import_mesh(mesh_name, minfo, built_mats):
    asset_path = "{}/{}".format(MESH_PKG, mesh_name)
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
        options.static_mesh_import_data.import_uniform_scale = 100.0

        task = unreal.AssetImportTask()
        task.filename = minfo["fbx"].replace("\\", "/")
        task.destination_path = MESH_PKG
        task.destination_name = mesh_name
        task.automated = True
        task.replace_existing = True
        task.save = True
        task.options = options
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    sm = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not sm:
        return None
    for idx, mname in enumerate(minfo.get("materials", [])):
        mat = built_mats.get(mname)
        if mat:
            sm.set_material(idx, mat)
    if mesh_name != "HDRI_Sky_Dome":
        bs = sm.get_editor_property("body_setup")
        if bs:
            bs.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
    unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    return sm


def _spawn(label, mesh, loc, yaw=0.0, pitch=0.0, roll=0.0, scale=(1.0, 1.0, 1.0), mat_override=None, folder="PripyatUltra", tag=None, no_collision=False):
    if not mesh:
        return None
    actor = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.StaticMeshActor,
        unreal.Vector(float(loc[0]), float(loc[1]), float(loc[2])),
        unreal.Rotator(roll=float(roll), pitch=float(pitch), yaw=float(yaw)),
    )
    if not actor:
        return None
    actor.set_actor_label(label)
    actor.set_folder_path(folder)
    actor.set_mobility(unreal.ComponentMobility.STATIC)
    smc = actor.static_mesh_component
    smc.set_mobility(unreal.ComponentMobility.STATIC)
    smc.set_static_mesh(mesh)
    mul = 100.0 if "/PripyatScans/" in mesh.get_path_name() else 1.0
    smc.set_world_scale3d(unreal.Vector(float(scale[0]) * mul, float(scale[1]) * mul, float(scale[2]) * mul))
    if no_collision:
        smc.set_editor_property("cast_shadow", False)
        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
    if mat_override:
        for i in range(max(1, smc.get_num_materials())):
            smc.set_material(i, mat_override)
    tags = [unreal.Name("GeneratedHarbor"), unreal.Name(label)]
    if tag:
        tags.append(unreal.Name(tag))
    actor.tags = tags
    return actor


def _try_set(obj, prop, val):
    try:
        obj.set_editor_property(prop, val)
    except Exception:
        pass


def configure_post_process_settings(pps):
    """Apply real-camera ACES Filmic, SSAO, SSR Wet Puddle Reflections, and bright balanced exposure."""
    for prop, val in [
        ("override_color_saturation", False),
        ("override_color_contrast", False),
        ("override_color_gamma", False),
        ("override_ambient_occlusion_intensity", True),
        ("ambient_occlusion_intensity", 0.78),
        ("override_ambient_occlusion_radius", True),
        ("ambient_occlusion_radius", 140.0),
        ("override_screen_space_reflection_intensity", True),
        ("screen_space_reflection_intensity", 100.0),
        ("override_screen_space_reflection_quality", True),
        ("screen_space_reflection_quality", 85.0),
        ("override_screen_space_reflection_max_roughness", True),
        ("screen_space_reflection_max_roughness", 0.72),
        ("override_auto_exposure_bias", True),
        ("auto_exposure_bias", 1.15),
        ("override_auto_exposure_min_brightness", True),
        ("auto_exposure_min_brightness", 0.95),
        ("override_auto_exposure_max_brightness", True),
        ("auto_exposure_max_brightness", 1.05),
        ("override_bloom_intensity", True),
        ("bloom_intensity", 0.25),
        ("override_vignette_intensity", True),
        ("vignette_intensity", 0.22),
    ]:
        _try_set(pps, prop, val)


def build_ultra_realistic_world():
    unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")
    _ensure_dirs()

    with open(MANIFEST_PATH, "r") as f:
        manifest = json.load(f)

    # 1. Import 32-bit Overcast Sky HDRI Cubemap
    hdri_cube = _import_asset_file(HDR_FILE, PKG_ROOT, "T_OvercastSky_Cubemap")

    # 2. Build Wet Rain-Puddled Asphalt & Pier Concrete (V2 with soft puddle specular)
    mat_wet_asphalt = _build_wet_puddle_material(
        "M_Wet_Chernobyl_Asphalt_V2",
        "aerial_asphalt_01_diff_2k.jpg",
        "aerial_asphalt_01_nor_gl_2k.jpg",
        "aerial_asphalt_01_rough_2k.jpg",
        fine_tile=48.0,
        macro_tile=5.0,
        wet_bias=0.50,
    )
    mat_wet_pier = _build_wet_puddle_material(
        "M_Wet_Pier_Concrete_V2",
        "concrete_floor_worn_001_diff_2k.jpg",
        "concrete_floor_worn_001_nor_gl_2k.jpg",
        "concrete_floor_worn_001_rough_2k.jpg",
        fine_tile=16.0,
        macro_tile=3.0,
        wet_bias=0.55,
    )
    mat_po2_clean = _build_clean_po2_fence_mat()
    mat_grass = unreal.EditorAssetLibrary.load_asset("/Game/RealPripyat/Materials/M_Pripyat_GrassRock_2K")
    mat_water = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_Water_Ocean")
    m_cube = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Shapes/Shape_Cube")
    m_cyl = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Shapes/Shape_Cylinder")

    # 3. Import Photogrammetry Scans & Overcast Cloud Sky Dome
    built_mats = {}
    for mname, minfo in manifest.get("materials", {}).items():
        built_mats[mname] = _build_scan_mat(mname, minfo)

    scans = {}
    for mesh_name in ("HDRI_Sky_Dome", "Scan_ZIL157_KUNG", "Scan_IZH2715_SovietVan", "Scan_Abandoned_Building"):
        if mesh_name in manifest.get("meshes", {}):
            scans[mesh_name] = _import_mesh(mesh_name, manifest["meshes"][mesh_name], built_mats)

    # Load crisp, high-resolution Soviet & Pripyat assets
    kept = {}
    for path, key in [
        ("/Game/RealPripyat/Meshes/Soviet_Panel_8K", "Soviet_Panel_8K"),
        ("/Game/PripyatScans/Meshes/Pripyat_Apartment_Block", "Brick_Apartment_4K"),
        ("/Game/RealPripyat/Meshes/Pripyat_FerrisWheel", "FerrisWheel"),
        ("/Game/RealPripyat/Meshes/Pripyat_AzurePool", "AzurePool"),
        ("/Game/RealPripyat/Meshes/Soviet_PO2_Fence", "PO2_Fence"),
        ("/Game/RealPripyat/Meshes/Soviet_KUNG_Scan", "KUNG_Scan"),
        ("/Game/RealPripyat/Meshes/BTR_80", "BTR_80"),
        ("/Game/RealPripyat/Meshes/Ural_Fuel_4320", "Ural_Fuel"),
        ("/Game/RealPripyat/Meshes/ZIL_131", "ZIL_131"),
        ("/Game/RealPripyat/Meshes/MK2_Patrol_Boat", "MK2_Boat"),
        ("/Game/RealPripyat/Meshes/Soldier_Tactical", "Soldier"),
        ("/Game/PripyatScans/Meshes/Pripyat_Factory_Hall", "Factory_Hall"),
        ("/Game/PripyatScans/Meshes/Overhead_Crane", "Crane"),
        ("/Game/PripyatScans/Meshes/Military_Compressor", "Compressor"),
        ("/Game/PripyatScans/Meshes/Covered_Car", "Covered_Car"),
        ("/Game/PripyatScans/Meshes/Coast_Rocks", "Coast_Rocks"),
        ("/Game/PripyatScans/Meshes/RedForest_Pine", "Pine"),
        ("/Game/PripyatScans/Meshes/Dead_Tree_Trunk", "Dead_Trunk"),
        ("/Game/PripyatScans/Meshes/Power_Pole", "Power_Pole"),
        ("/Game/PripyatScans/Meshes/Street_Lamp", "Street_Lamp"),
        ("/Game/PripyatScans/Meshes/Concrete_Road_Barrier", "Barrier"),
        ("/Game/PripyatScans/Meshes/Military_Crate", "Crate"),
        ("/Game/PripyatScans/Meshes/Rusted_Barrel", "Barrel"),
        ("/Game/PripyatScans/Meshes/Ocean_Buoy", "Buoy"),
        ("/Game/PripyatScans/Meshes/River_Workboat", "River_Barge"),
    ]:
        kept[key] = unreal.EditorAssetLibrary.load_asset(path)

    # Clear old StaticMeshActors, AtmosphericFog, ExponentialHeightFog, and cartoon BP_Sky_Sphere
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cls_name = act.get_class().get_name()
        lbl = act.get_actor_label()
        if (
            "BP_Sky_Sphere" in cls_name
            or "SkySphere" in lbl
            or "AtmosphericFog" in cls_name
            or "ExponentialHeightFog" in cls_name
            or "PostProcessVolume" in cls_name
            or lbl == "Pripyat_SkyBounce_FillLight"
        ):
            unreal.EditorLevelLibrary.destroy_actor(act)
            continue
        if isinstance(act, unreal.StaticMeshActor) or "TextRender" in cls_name:
            unreal.EditorLevelLibrary.destroy_actor(act)

    # 4. Spawn Real 360° Overcast Cloud Sky Dome (radius ~300m enclosing city & river bay!)
    _spawn("Real_Overcast_SkyDome", scans.get("HDRI_Sky_Dome"), (1500, 0, -1200), yaw=40.0, scale=(0.68, 0.68, 0.68), folder="PripyatUltra/Atmosphere", no_collision=True)

    # 5. Wet Rain-Puddled Asphalt Yard, Overgrown Meadow, Scanned Rocky Shore & River Bay
    _spawn("Pripyat_Wet_Asphalt", m_cube, (-3200, 0, -100), scale=(92.0, 180.0, 1.0), mat_override=mat_wet_asphalt, folder="PripyatUltra/Terrain")
    _spawn("Pripyat_Outer_Meadow", m_cube, (-10200, 0, -99), scale=(60.0, 220.0, 1.0), mat_override=mat_grass, folder="PripyatUltra/Terrain")
    _spawn("Pripyat_Embankment_Wall", m_cube, (1250, 0, -230), scale=(2.5, 180.0, 2.4), mat_override=mat_wet_pier, folder="PripyatUltra/Terrain")
    _spawn("Pripyat_River_Bay", m_cube, (9500, 0, -240), scale=(170.0, 240.0, 1.0), mat_override=mat_water, folder="PripyatUltra/Water")
    _spawn("Shore_Rocks_North", kept.get("Coast_Rocks"), (1350, -3000, -165), yaw=90.0, folder="PripyatUltra/Terrain")
    _spawn("Shore_Rocks_South", kept.get("Coast_Rocks"), (1350, 3000, -165), yaw=-90.0, folder="PripyatUltra/Terrain")

    # 6. AUTHENTIC PRIPYAT AVENUE ARCHITECTURE (8K Photographed Soviet Concrete Panelkas + 4K Brick Buildings + Landmarks!)
    # Left of avenue (+Y): 9-story Soviet Concrete Panelka (40m long facade facing street!) + 4K Ruined Brick Block
    _spawn("Pripyat_Panelka_9F_East1", kept.get("Soviet_Panel_8K"), (-1650, 2150, 0), yaw=-90.0, folder="PripyatUltra/Buildings", tag="Pripyat_Building")
    _spawn("Pripyat_RuinedBrick_East2", kept.get("Brick_Apartment_4K"), (-4450, 1950, 0), yaw=180.0, folder="PripyatUltra/Buildings", tag="Pripyat_Building")
    _spawn("Scan_Classical_Ruins_Back", scans.get("Scan_Abandoned_Building"), (-6350, 1950, -15), yaw=180.0, folder="PripyatUltra/Buildings", tag="Pripyat_Building")

    # Right of avenue (-Y): Waterfront Fly-Through Brick Factory + Gantry Crane + 9-story Soviet Concrete Panelka + 4K Ruined Brick Block!
    _spawn("Factory_Hangar_FlyThrough", kept.get("Factory_Hall"), (180, -1950, 0), yaw=0.0, folder="PripyatUltra/FactoryZone", tag="Factory_Hangar")
    _spawn("Factory_Overhead_Crane", kept.get("Crane"), (180, -1050, 0), yaw=0.0, folder="PripyatUltra/FactoryZone", tag="Factory_Crane")
    _spawn("Pripyat_Panelka_9F_West1", kept.get("Soviet_Panel_8K"), (-2850, -2150, 0), yaw=90.0, folder="PripyatUltra/Buildings", tag="Pripyat_Building")
    _spawn("Pripyat_RuinedBrick_West2", kept.get("Brick_Apartment_4K"), (-5150, -1950, 0), yaw=0.0, folder="PripyatUltra/Buildings", tag="Pripyat_Building")

    # Iconic Pripyat Ferris Wheel rising at the end of the central avenue!
    _spawn("Pripyat_Ferris_Wheel", kept.get("FerrisWheel"), (-5750, 120, 0), yaw=75.0, folder="PripyatUltra/Buildings", tag="Pripyat_Landmark")

    # Iconic Scanned Soviet PO-2 Concrete Diamond-Panel Fence enclosing the factory yard
    for idx in range(4):
        _spawn(
            "Soviet_PO2_Fence_{}".format(idx + 1),
            kept.get("PO2_Fence"),
            (-860, -2650 + idx * 590, 0),
            yaw=0.0,
            mat_override=mat_po2_clean,
            folder="PripyatUltra/FactoryZone",
        )

    # 7. SOVIET MILITARY & ABANDONED VEHICLES ON WET RAIN-PUDDLED ASPHALT
    _spawn("Target_BTR80_APC", kept.get("BTR_80"), (520, -140, 0), yaw=162.0, folder="PripyatUltra/SovietVehicles", tag="Target_Armor")
    _spawn("Target_IZH2715_Scan", scans.get("Scan_IZH2715_SovietVan"), (-680, -480, -6), yaw=58.0, folder="PripyatUltra/SovietVehicles", tag="Target_Truck")
    _spawn("Target_ZIL157_KUNG_Scan", scans.get("Scan_ZIL157_KUNG"), (-1350, 560, -8), yaw=-22.0, folder="PripyatUltra/SovietVehicles", tag="Target_Truck")
    _spawn("Target_Soviet_KUNG_Scan", kept.get("KUNG_Scan"), (-3250, 680, -10), yaw=32.0, folder="PripyatUltra/SovietVehicles", tag="Target_Truck")
    _spawn("Target_Ural_FuelTanker", kept.get("Ural_Fuel"), (-420, -1180, 0), yaw=18.0, folder="PripyatUltra/SovietVehicles", tag="Target_Truck")
    _spawn("Target_ZIL_131", kept.get("ZIL_131"), (540, 920, 0), yaw=-82.0, folder="PripyatUltra/SovietVehicles", tag="Target_Truck")
    _spawn("Factory_Military_Compressor", kept.get("Compressor"), (-260, -780, 2), yaw=42.0, folder="PripyatUltra/FactoryZone")
    _spawn("Abandoned_Covered_Car", kept.get("Covered_Car"), (-2350, -980, 2), yaw=-15.0, folder="PripyatUltra/SovietVehicles")

    # 8. Wet Concrete River Pier + Detailed MK II Patrol Boats + River Barge + Soldiers
    _spawn("Harbor_Pier_Main", m_cube, (3400, 0, -60), scale=(44.0, 9.6, 0.65), mat_override=mat_wet_pier, folder="PripyatUltra/RiverPort", tag="Harbor_Pier")
    for px in (1800, 2750, 3700, 4650, 5350):
        for py in (-390, 390):
            _spawn("Pier_Piling_{}_{}".format(px, "L" if py < 0 else "R"), m_cyl, (px, py, -320), scale=(0.55, 0.55, 2.8), mat_override=mat_wet_pier, folder="PripyatUltra/RiverPort")

    _spawn("Pier_Barrier_1", kept.get("Barrier"), (1480, -230, 5), yaw=84.0, folder="PripyatUltra/RiverPort")
    _spawn("Pier_Barrier_2", kept.get("Barrier"), (1480, 240, 5), yaw=96.0, folder="PripyatUltra/RiverPort")
    _spawn("Pier_Crate_1", kept.get("Crate"), (3350, -190, 5), yaw=12.0, scale=(1.2, 1.2, 1.2), folder="PripyatUltra/RiverPort")
    _spawn("Pier_Barrel_1", kept.get("Barrel"), (3050, 290, 5), folder="PripyatUltra/RiverPort")
    _spawn("Pier_Barrel_2", kept.get("Barrel"), (3140, 260, 5), folder="PripyatUltra/RiverPort")

    _spawn("Target_Boat_1", kept.get("MK2_Boat"), (3250, 780, -175), yaw=90.0, folder="PripyatUltra/RiverPort", tag="Target_Boat")
    _spawn("Target_Boat_2", kept.get("MK2_Boat"), (4450, -780, -175), yaw=-90.0, folder="PripyatUltra/RiverPort", tag="Target_Boat")
    _spawn("Target_Boat_3", kept.get("River_Barge"), (2450, -1650, -155), yaw=75.0, folder="PripyatUltra/RiverPort", tag="Target_Boat")
    _spawn("Harbor_Buoy_1", kept.get("Buoy"), (5950, -1550, -155), folder="PripyatUltra/RiverPort")
    _spawn("Harbor_Buoy_2", kept.get("Buoy"), (6250, 1750, -155), folder="PripyatUltra/RiverPort")

    # 9. Power Lines, Street Lamps, Pines & Tactical Soldiers
    for idx, py in enumerate((-2100, -850, 450, 1650)):
        _spawn("Pripyat_PowerPole_{}".format(idx + 1), kept.get("Power_Pole"), (-780, py, 0), yaw=90.0, folder="PripyatUltra/Infrastructure")
        _spawn("Pripyat_StreetLamp_{}".format(idx + 1), kept.get("Street_Lamp"), (-1550, py + 220, 0), yaw=0.0, folder="PripyatUltra/Infrastructure")

    pine_spots = [
        (-3300, 1450, 0.42), (-4100, -1250, 0.38), (-3750, -3350, 0.42),
        (-950, 2650, 0.40), (-1150, -3350, 0.42), (920, 2650, 0.38),
        (950, -2950, 0.36), (-5100, 1450, 0.44),
    ]
    for idx, (tx, ty, sc) in enumerate(pine_spots):
        _spawn("RedForest_Pine_{}".format(idx + 1), kept.get("Pine"), (tx, ty, 0), yaw=idx * 47.0, scale=(sc, sc, sc), folder="PripyatUltra/Forest")

    sol = kept.get("Soldier")
    _spawn("Target_Soldier_Pier", sol, (3550, 110, 5), yaw=180.0, folder="PripyatUltra/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_BTR", sol, (480, 140, 0), yaw=-45.0, folder="PripyatUltra/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_ZIL157", sol, (-1120, 360, 0), yaw=140.0, folder="PripyatUltra/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_InsideFactory", sol, (180, -1550, 5), yaw=90.0, folder="PripyatUltra/Targets", tag="Target_Soldier")

    # 10. HDRI Cubemap SkyLight + Soft Overcast Sun (no harsh road hotspot!) + Volumetric Mist + PostProcessVolume!
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cname = act.get_class().get_name()
        if cname == "SkyLight":
            lc = act.get_component_by_class(unreal.SkyLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                if hdri_cube:
                    _try_set(lc, "source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
                    _try_set(lc, "cubemap", hdri_cube)
                _try_set(lc, "intensity", 3.25)
                _try_set(lc, "lower_hemisphere_is_black", False)
                lc.recapture_sky()
        elif cname == "DirectionalLight":
            lc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                _try_set(lc, "intensity", 2.95)
                _try_set(lc, "light_source_angle", 4.5)
                _try_set(lc, "specular_scale", 0.10)
                _try_set(lc, "light_color", unreal.Color(r=248, g=249, b=255, a=255))
                _try_set(lc, "contact_shadow_length", 0.02)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=-44.0, yaw=-152.0), True)
        elif cname == "PlayerStart":
            act.set_actor_location(unreal.Vector(1350.0, 420.0, 320.0), False, True)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=0.0, yaw=-162.0), True)

    # Spawn clean unbound PostProcessVolume (zero leftover desaturation!)
    ppv = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.PostProcessVolume, unreal.Vector(0, 0, 200), unreal.Rotator(0, 0, 0)
    )
    if ppv:
        ppv.set_actor_label("Pripyat_Camera_PostProcess")
        ppv.set_folder_path("PripyatUltra/Atmosphere")
        _try_set(ppv, "unbound", True)
        configure_post_process_settings(ppv.get_editor_property("settings"))

    # Soft overcast sky-bounce fill from opposite side so both sides of the street are richly lit!
    fill_light = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.DirectionalLight,
        unreal.Vector(0.0, 0.0, 900.0),
        unreal.Rotator(roll=0.0, pitch=-32.0, yaw=45.0),
    )
    if fill_light:
        fill_light.set_actor_label("Pripyat_SkyBounce_FillLight")
        fill_light.set_folder_path("PripyatUltra/Atmosphere")
        flc = fill_light.get_component_by_class(unreal.DirectionalLightComponent)
        if flc:
            flc.set_mobility(unreal.ComponentMobility.MOVABLE)
            _try_set(flc, "intensity", 1.65)
            _try_set(flc, "specular_scale", 0.0)
            _try_set(flc, "cast_shadows", False)
            _try_set(flc, "light_color", unreal.Color(r=220, g=230, b=245, a=255))

    # Volumetric Chernobyl River Mist (fog_max_opacity=0.42 lets real overcast clouds shine cleanly!)
    fog = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.ExponentialHeightFog, unreal.Vector(0, 0, 80), unreal.Rotator(0, 0, 0)
    )
    if fog:
        fog.set_actor_label("Chernobyl_Atmospheric_Mist")
        fog.set_folder_path("PripyatUltra/Atmosphere")
        fc = fog.get_component_by_class(unreal.ExponentialHeightFogComponent)
        if fc:
            _try_set(fc, "fog_density", 0.0045)
            _try_set(fc, "fog_height_falloff", 0.22)
            _try_set(fc, "start_distance", 2200.0)
            _try_set(fc, "fog_max_opacity", 0.42)
            _try_set(fc, "fog_inscattering_color", unreal.LinearColor(0.55, 0.60, 0.66, 1.0))
            _try_set(fc, "volumetric_fog", True)

    unreal.EditorLevelLibrary.set_level_viewport_camera_info(
        unreal.Vector(1350.0, 420.0, 340.0),
        unreal.Rotator(roll=0.0, pitch=-4.0, yaw=-162.0),
    )

    unreal.EditorLevelLibrary.save_current_level()
    unreal.log("=== ULTRA-REALISTIC PRIPYAT V2 SAVED (SHADERS FLUSHING ON EXIT) ===")


if __name__ == "__main__":
    build_ultra_realistic_world()
