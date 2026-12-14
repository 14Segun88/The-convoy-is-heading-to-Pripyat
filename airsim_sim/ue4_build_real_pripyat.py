# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 Builder for the Authentic Pripyat + UAV Factory + Military Convoy + River Port World.

Imports all real Sketchfab/Objaverse GLB->FBX models & photogrammetry scans:
- Pripyat Palace of Culture "Energetik", Pripyat Ferris Wheel, Azure Swimming Pool scan
- 9-story Soviet Panel Building (8K), Khrushchyovkas, Soviet PO-2 concrete fence scan
- Pix4D UAV Aerial Survey Factory complex + Overhead Crane
- ZIL-131, URAL-4320 Fuel & Cargo trucks, Soviet KUNG scan, BTR-80 APC
- Detailed MK II River Patrol Boats + River Barge + Tactical/Stalker Soldiers
- Properly 45x45 UV-tiled 2K photogrammetry Cracked Asphalt, Grass/Rock, and Worn Pier Concrete!
"""

import json
import os
import unreal

READY_DIR = "D:/AirSim_UE4/Assets/UE4_RealPripyat"
MANIFEST_PATH = READY_DIR + "/real_pripyat_manifest.json"
GROUND_TEX_DIR = "D:/AirSim_UE4/Assets/Objaverse/ground_tex"

PKG_ROOT = "/Game/RealPripyat"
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


def _import_tex(file_path, is_normal=False, is_linear=False):
    if not file_path or not os.path.exists(file_path):
        return None
    clean = _clean(os.path.splitext(os.path.basename(file_path))[0])[:56]
    asset_path = "{}/{}".format(TEX_PKG, clean)

    if not unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        task = unreal.AssetImportTask()
        task.filename = file_path.replace("\\", "/")
        task.destination_path = TEX_PKG
        task.destination_name = clean
        task.automated = True
        task.replace_existing = True
        task.save = True
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    tex = unreal.EditorAssetLibrary.load_asset(asset_path)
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


def _build_tiled_ground_mat(mat_name, diff_file, nor_file, rough_file, u_tile, v_tile):
    asset_path = "{}/{}".format(MAT_PKG, mat_name)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)

    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        mat_name, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    uv = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -720, 0)
    uv.set_editor_property("u_tiling", float(u_tile))
    uv.set_editor_property("v_tiling", float(v_tile))

    d_tex = _import_tex(os.path.join(GROUND_TEX_DIR, diff_file))
    n_tex = _import_tex(os.path.join(GROUND_TEX_DIR, nor_file), is_normal=True)
    r_tex = _import_tex(os.path.join(GROUND_TEX_DIR, rough_file), is_linear=True)

    if d_tex:
        dn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, -220)
        dn.set_editor_property("texture", d_tex)
        mel.connect_material_expressions(uv, "", dn, "UVs")
        mel.connect_material_property(dn, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
    if n_tex:
        nn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 80)
        nn.set_editor_property("texture", n_tex)
        nn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_expressions(uv, "", nn, "UVs")
        mel.connect_material_property(nn, "RGB", unreal.MaterialProperty.MP_NORMAL)
    if r_tex:
        rn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 360)
        rn.set_editor_property("texture", r_tex)
        rn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        mel.connect_material_expressions(uv, "", rn, "UVs")
        mel.connect_material_property(rn, "R", unreal.MaterialProperty.MP_ROUGHNESS)

    sp = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 560)
    sp.set_editor_property("r", 0.22)
    mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _build_asset_mat(mat_name, info):
    clean_m = "M_" + _clean(mat_name)[:52]
    asset_path = "{}/{}".format(MAT_PKG, clean_m)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)

    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        clean_m, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    mat.set_editor_property("two_sided", True)

    d_tex = _import_tex(info.get("diff"))
    n_tex = _import_tex(info.get("nor_gl"), is_normal=True)
    arm_tex = _import_tex(info.get("arm"), is_linear=True)

    if d_tex is not None:
        dn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, -200)
        dn.set_editor_property("texture", d_tex)
        mel.connect_material_property(dn, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
    else:
        rgba = info.get("base_rgba", [0.45, 0.46, 0.44, 1.0])
        cn = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, -420, -200)
        cn.set_editor_property("constant", unreal.LinearColor(rgba[0], rgba[1], rgba[2], 1.0))
        mel.connect_material_property(cn, "", unreal.MaterialProperty.MP_BASE_COLOR)

    if n_tex is not None:
        nn = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 120)
        nn.set_editor_property("texture", n_tex)
        nn.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_property(nn, "RGB", unreal.MaterialProperty.MP_NORMAL)

    if arm_tex is not None:
        an = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 400)
        an.set_editor_property("texture", arm_tex)
        an.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        mel.connect_material_property(an, "G", unreal.MaterialProperty.MP_ROUGHNESS)
        mel.connect_material_property(an, "B", unreal.MaterialProperty.MP_METALLIC)
    else:
        rn = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 400)
        rn.set_editor_property("r", 0.86 if info.get("unlit_scan") else 0.76)
        mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)

    sp = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 540)
    sp.set_editor_property("r", 0.18)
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
        # Import directly at 100.0 uniform scale so 1 meter in Blender = 100 cm in UE4 natively!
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
        unreal.log_warning("Missing StaticMesh: " + asset_path)
        return None

    for idx, mname in enumerate(minfo.get("materials", [])):
        mat = built_mats.get(mname)
        if mat:
            sm.set_material(idx, mat)

    bs = sm.get_editor_property("body_setup")
    if bs:
        bs.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)

    unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    return sm


def _spawn(label, mesh, loc, yaw=0.0, pitch=0.0, roll=0.0, scale=(1.0, 1.0, 1.0), mat_override=None, folder="RealPripyat", tag=None):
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
    # Note: /Game/PripyatScans/ meshes from earlier batch had unit_mul=100; /Game/RealPripyat/ already imported at 100x!
    mul = 100.0 if "/PripyatScans/" in mesh.get_path_name() else 1.0
    smc.set_world_scale3d(unreal.Vector(float(scale[0]) * mul, float(scale[1]) * mul, float(scale[2]) * mul))
    if mat_override:
        for i in range(max(1, smc.get_num_materials())):
            smc.set_material(i, mat_override)
    tags = [unreal.Name("GeneratedHarbor"), unreal.Name(label)]
    if tag:
        tags.append(unreal.Name(tag))
    actor.tags = tags
    return actor


def build_authentic_pripyat():
    unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")
    _ensure_dirs()

    with open(MANIFEST_PATH, "r") as f:
        manifest = json.load(f)

    # 1. Build tiled 2K photogrammetry ground & pier materials
    mat_asphalt = _build_tiled_ground_mat(
        "M_Pripyat_Asphalt_2K",
        "aerial_asphalt_01_diff_2k.jpg",
        "aerial_asphalt_01_nor_gl_2k.jpg",
        "aerial_asphalt_01_rough_2k.jpg",
        48.0,
        48.0,
    )
    mat_grass = _build_tiled_ground_mat(
        "M_Pripyat_GrassRock_2K",
        "aerial_grass_rock_diff_2k.jpg",
        "aerial_grass_rock_nor_gl_2k.jpg",
        "aerial_grass_rock_rough_2k.jpg",
        38.0,
        38.0,
    )
    mat_pier = _build_tiled_ground_mat(
        "M_Pripyat_PierConcrete_2K",
        "concrete_floor_worn_001_diff_2k.jpg",
        "concrete_floor_worn_001_nor_gl_2k.jpg",
        "concrete_floor_worn_001_rough_2k.jpg",
        16.0,
        4.0,
    )
    mat_water = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_Water_Ocean")
    m_cube = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Shapes/Shape_Cube")
    m_cyl = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Shapes/Shape_Cylinder")

    # 2. Build all 120+ asset PBR materials & import all 18 real StaticMeshes
    built_mats = {}
    for mname, minfo in manifest.get("materials", {}).items():
        built_mats[mname] = _build_asset_mat(mname, minfo)

    meshes = {}
    for mesh_name, minfo in manifest.get("meshes", {}).items():
        if not minfo.get("has_diff_tex", True):
            continue
        meshes[mesh_name] = _import_mesh(mesh_name, minfo, built_mats)

    # Also reuse our good laser-scanned props from /Game/PripyatScans/Meshes
    extra_scans = {}
    for ename in ("Coast_Rocks", "Overhead_Crane", "Pripyat_Factory_Hall", "RedForest_Pine", "Concrete_Road_Barrier", "Military_Crate", "Rusted_Barrel", "Power_Pole", "Ocean_Buoy", "River_Workboat"):
        extra_scans[ename] = unreal.EditorAssetLibrary.load_asset("/Game/PripyatScans/Meshes/" + ename)

    # Clear old level StaticMeshActors
    keep_classes = (
        "DirectionalLight",
        "SkyLight",
        "AtmosphericFog",
        "SkyAtmosphere",
        "ExponentialHeightFog",
        "SphereReflectionCapture",
        "PlayerStart",
        "WorldSettings",
        "Brush",
        "PostProcessVolume",
    )
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cls_name = act.get_class().get_name()
        lbl = act.get_actor_label()
        if lbl == "Pripyat_SkyBounce_FillLight":
            unreal.EditorLevelLibrary.destroy_actor(act)
            continue
        if any(k in cls_name for k in keep_classes) or "Sky" in lbl or "Light" in lbl or "Fog" in lbl:
            continue
        if isinstance(act, unreal.StaticMeshActor) or "TextRender" in cls_name:
            unreal.EditorLevelLibrary.destroy_actor(act)

    # 3. Crisp 2K Photogrammetry Terrain + Overgrown Park + River Embankment + Water Bay
    _spawn("Pripyat_Asphalt_Square", m_cube, (-3600, 0, -100), scale=(98.0, 180.0, 1.0), mat_override=mat_asphalt, folder="RealPripyat/Terrain")
    _spawn("Pripyat_Forest_Meadow_West", m_cube, (-10500, 0, -99), scale=(60.0, 220.0, 1.0), mat_override=mat_grass, folder="RealPripyat/Terrain")
    _spawn("Pripyat_Park_Lawn_South", m_cube, (-4800, 4600, -98), scale=(52.0, 56.0, 1.0), mat_override=mat_grass, folder="RealPripyat/Terrain")
    _spawn("Pripyat_Embankment_Wall", m_cube, (1250, 0, -230), scale=(2.5, 180.0, 2.4), mat_override=mat_pier, folder="RealPripyat/Terrain")
    _spawn("Pripyat_River_Bay", m_cube, (9200, 0, -240), scale=(160.0, 220.0, 1.0), mat_override=mat_water, folder="RealPripyat/Water")

    _spawn("Shore_Rocks_North", extra_scans.get("Coast_Rocks"), (1350, -3200, -165), yaw=90.0, folder="RealPripyat/Terrain")
    _spawn("Shore_Rocks_South", extra_scans.get("Coast_Rocks"), (1350, 3200, -165), yaw=-90.0, folder="RealPripyat/Terrain")

    # 4. Iconic Pripyat Landmarks & Real Soviet Panel Apartment Blocks!
    # Palace of Culture "Energetik" facing East down Lenin/Kurchatov Avenue toward the River Port
    _spawn("Pripyat_DK_Energetik", meshes.get("Pripyat_Energetik"), (-6200, -200, 0), yaw=0.0, folder="RealPripyat/Landmarks", tag="Pripyat_Building")
    # Iconic Pripyat Ferris Wheel rising prominently right behind DK Energetik & the 9-story Soviet panel block!
    _spawn("Pripyat_Ferris_Wheel", meshes.get("Pripyat_FerrisWheel"), (-5800, 1250, 0), yaw=65.0, folder="RealPripyat/Landmarks", tag="Pripyat_Landmark")
    # Real Drone Photogrammetry Scan of Azure Swimming Pool ("Лазурный")!
    _spawn("Pripyat_Azure_Pool_Scan", meshes.get("Pripyat_AzurePool"), (-4200, -3300, -25), yaw=0.0, folder="RealPripyat/Landmarks", tag="Pripyat_Building")

    # Authentic Soviet 9-Story Panel Building (8K) & 5-Story Khrushchyovkas!
    _spawn("Soviet_9Story_Panel_1", meshes.get("Soviet_Panel_8K"), (-1950, 1950, 0), yaw=90.0, folder="RealPripyat/SovietBlocks", tag="Pripyat_Building")
    _spawn("Soviet_Khrushchyovka_Arch_1", meshes.get("Khrushchyovka_Arch"), (-2450, -1850, 0), yaw=0.0, folder="RealPripyat/SovietBlocks", tag="Pripyat_Building")
    _spawn("Soviet_Khrushchyovka_2", meshes.get("Khrushchyovka_PostSoviet"), (-1650, -3800, 0), yaw=0.0, folder="RealPripyat/SovietBlocks", tag="Pripyat_Building")
    _spawn("Soviet_Typical_Block_3", meshes.get("Soviet_Typical_Block"), (-150, 2250, 0), yaw=0.0, folder="RealPripyat/SovietBlocks", tag="Pripyat_Building")

    # 5. Industrial Factory Complex: Fly-Through Hangar + Overhead Crane + Soviet PO-2 Concrete Fence!
    _spawn("Factory_Hangar_FlyThrough", extra_scans.get("Pripyat_Factory_Hall"), (150, -1950, 0), yaw=0.0, folder="RealPripyat/FactoryZone", tag="Factory_Hangar")
    _spawn("Factory_Overhead_Crane", extra_scans.get("Overhead_Crane"), (150, -1050, 0), yaw=0.0, folder="RealPripyat/FactoryZone", tag="Factory_Crane")

    # Iconic Soviet PO-2 diamond-pattern concrete fence perimeter along factory yard!
    for idx in range(6):
        _spawn("Soviet_PO2_Fence_{}".format(idx + 1), meshes.get("Soviet_PO2_Fence"), (-880, -3200 + idx * 590, 0), yaw=0.0, folder="RealPripyat/FactoryZone")

    # 6. Soviet & Military Vehicles: ZIL-131, URAL-4320 Fuel & Cargo, Abandoned KUNG Scan, BTR-80!
    _spawn("Target_BTR_80", meshes.get("BTR_80"), (680, -140, 0), yaw=12.0, folder="RealPripyat/MilitaryVehicles", tag="Target_Armor")
    _spawn("Target_ZIL_131", meshes.get("ZIL_131"), (-1450, -820, 0), yaw=76.0, folder="RealPripyat/MilitaryVehicles", tag="Target_Truck")
    _spawn("Target_Ural_FuelTanker", meshes.get("Ural_Fuel_4320"), (-480, -1180, 0), yaw=18.0, folder="RealPripyat/MilitaryVehicles", tag="Target_Truck")
    _spawn("Target_Ural_Cargo", meshes.get("Ural_4320_31"), (520, 860, 0), yaw=-12.0, folder="RealPripyat/MilitaryVehicles", tag="Target_Truck")
    _spawn("Target_Soviet_KUNG_Scan", meshes.get("Soviet_KUNG_Scan"), (-3350, 1150, -10), yaw=28.0, folder="RealPripyat/MilitaryVehicles", tag="Target_Truck")

    # 7. Pripyat River Port Pier & Detailed Military Patrol Boats (MK II, 20 textures!)
    _spawn("Harbor_Pier_Main", m_cube, (3400, 0, -60), scale=(44.0, 9.6, 0.65), mat_override=mat_pier, folder="RealPripyat/RiverPort", tag="Harbor_Pier")
    for px in (1800, 2750, 3700, 4650, 5350):
        for py in (-390, 390):
            _spawn("Pier_Piling_{}_{}".format(px, "L" if py < 0 else "R"), m_cyl, (px, py, -320), scale=(0.55, 0.55, 2.8), mat_override=mat_pier, folder="RealPripyat/RiverPort")

    _spawn("Pier_Barrier_1", extra_scans.get("Concrete_Road_Barrier"), (1480, -230, 5), yaw=84.0, folder="RealPripyat/RiverPort")
    _spawn("Pier_Barrier_2", extra_scans.get("Concrete_Road_Barrier"), (1480, 240, 5), yaw=96.0, folder="RealPripyat/RiverPort")
    _spawn("Pier_Crate_1", extra_scans.get("Military_Crate"), (3350, -190, 5), yaw=12.0, scale=(1.2, 1.2, 1.2), folder="RealPripyat/RiverPort")
    _spawn("Pier_Barrel_1", extra_scans.get("Rusted_Barrel"), (3050, 290, 5), folder="RealPripyat/RiverPort")
    _spawn("Pier_Barrel_2", extra_scans.get("Rusted_Barrel"), (3140, 260, 5), folder="RealPripyat/RiverPort")

    # Real detailed MK II River Patrol Boats moored at the pier (stand removed, clean waterline!)
    _spawn("Target_Boat_1", meshes.get("MK2_Patrol_Boat"), (3250, 780, -175), yaw=90.0, folder="RealPripyat/RiverPort", tag="Target_Boat")
    _spawn("Target_Boat_2", meshes.get("MK2_Patrol_Boat"), (4450, -780, -175), yaw=-90.0, folder="RealPripyat/RiverPort", tag="Target_Boat")
    _spawn("Target_Boat_3", extra_scans.get("River_Workboat"), (2450, -1650, -155), yaw=75.0, folder="RealPripyat/RiverPort", tag="Target_Boat")
    _spawn("Harbor_Buoy_1", extra_scans.get("Ocean_Buoy"), (5950, -1550, -155), folder="RealPripyat/RiverPort")
    _spawn("Harbor_Buoy_2", extra_scans.get("Ocean_Buoy"), (6250, 1750, -155), folder="RealPripyat/RiverPort")

    # 8. Red Forest Pines & Power Lines
    for idx, py in enumerate((-2600, -1300, 0, 1300, 2600)):
        _spawn("Pripyat_PowerPole_{}".format(idx + 1), extra_scans.get("Power_Pole"), (-820, py, 0), yaw=90.0, folder="RealPripyat/Infrastructure")

    pine_spots = [
        (-3600, 1950, 0.42), (-4400, 1650, 0.38), (-4900, 2450, 0.45),
        (-3500, -1100, 0.36), (-1150, -2950, 0.40), (-950, 3250, 0.42),
        (950, -3100, 0.38), (980, 3100, 0.40),
    ]
    for idx, (tx, ty, sc) in enumerate(pine_spots):
        _spawn("RedForest_Pine_{}".format(idx + 1), extra_scans.get("RedForest_Pine"), (tx, ty, 0), yaw=idx * 47.0, scale=(sc, sc, sc), folder="RealPripyat/Forest")

    # 9. Realistic Textured Soldiers (1.80m, 15,570 faces)
    s_tac = meshes.get("Soldier_Tactical")
    _spawn("Target_Soldier_Pier", s_tac, (3550, 110, 5), yaw=180.0, folder="RealPripyat/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_BTR", s_tac, (650, 190, 0), yaw=-45.0, folder="RealPripyat/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_UralFuel", s_tac, (-320, -980, 0), yaw=110.0, folder="RealPripyat/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_Courtyard", s_tac, (-2350, -980, 0), yaw=30.0, folder="RealPripyat/Targets", tag="Target_Soldier")

    # 10. Natural Overcast Chernobyl Daylight + Sky-Bounce Fill Light + PlayerStart
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cname = act.get_class().get_name()
        if cname == "SkyLight":
            lc = act.get_component_by_class(unreal.SkyLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                lc.set_editor_property("intensity", 2.5)
                lc.recapture_sky()
        elif cname == "DirectionalLight":
            lc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                lc.set_editor_property("intensity", 3.6)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=-38.0, yaw=32.0), True)
        elif cname == "PlayerStart":
            act.set_actor_location(unreal.Vector(-1850.0, -150.0, 320.0), False, True)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=0.0, yaw=2.0), True)

    fill_light = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.DirectionalLight,
        unreal.Vector(0.0, 0.0, 900.0),
        unreal.Rotator(roll=0.0, pitch=-30.0, yaw=-148.0),
    )
    if fill_light:
        fill_light.set_actor_label("Pripyat_SkyBounce_FillLight")
        fill_light.set_folder_path("RealPripyat/Lighting")
        flc = fill_light.get_component_by_class(unreal.DirectionalLightComponent)
        if flc:
            flc.set_mobility(unreal.ComponentMobility.MOVABLE)
            flc.set_editor_property("intensity", 1.8)
            flc.set_editor_property("cast_shadows", False)

    unreal.EditorLevelLibrary.set_level_viewport_camera_info(
        unreal.Vector(-4200.0, -300.0, 2100.0),
        unreal.Rotator(roll=0.0, pitch=-18.0, yaw=4.0),
    )

    # Flush EVERY package in /Game/RealPripyat + current level cleanly to disk!
    unreal.EditorAssetLibrary.save_directory(PKG_ROOT, only_if_is_dirty=False, recursive=True)
    unreal.EditorLevelLibrary.save_current_level()
    unreal.log("=== AUTHENTIC PRIPYAT + ZIL/URAL/BTR + MK2 PATROL BOATS WORLD SAVED ===")


if __name__ == "__main__":
    build_authentic_pripyat()
