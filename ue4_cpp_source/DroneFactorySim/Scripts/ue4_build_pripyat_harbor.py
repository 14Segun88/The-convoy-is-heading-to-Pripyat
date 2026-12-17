# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 Python Editor Importer & World Builder for the Photorealistic
Pripyat River-Port + Jupiter Factory Sandbox.

Automatically:
1. Safely exits Play-In-Editor (PIE) if currently running.
2. Imports all converted CC0 photogrammetry textures & creates full PBR Materials
   (BaseColor + DirectX-flipped Normal + ARM [AO/Roughness/Metallic] + Masked Foliage Alpha).
3. Imports all 17 StaticMesh .fbx models with per-triangle complex collision
   (CTF_USE_COMPLEX_AS_SIMPLE) so open windows, factory gates, and skylights are 100% flyable!
4. Assembles the Pripyat apartment blocks, Jupiter brick factory + overhead crane,
   power line avenue, roadblock checkpoint, Red Forest pines, rocky riverbank,
   concrete pier, river barge, patrol boats, buoys, and 4 human soldier targets.
"""

import json
import os
import unreal

READY_DIR = "D:/AirSim_UE4/Assets/UE4_Ready"
MANIFEST_PATH = READY_DIR + "/export_manifest.json"
PKG_ROOT = "/Game/PripyatScans"
TEX_PKG = PKG_ROOT + "/Textures"
MAT_PKG = PKG_ROOT + "/Materials"
MESH_PKG = PKG_ROOT + "/Meshes"


def _ensure_dirs():
    for d in (PKG_ROOT, TEX_PKG, MAT_PKG, MESH_PKG):
        if not unreal.EditorAssetLibrary.does_directory_exist(d):
            unreal.EditorAssetLibrary.make_directory(d)


def _import_texture(file_path, is_normal=False, is_linear=False):
    if not file_path or not os.path.exists(file_path):
        return None
    base = os.path.splitext(os.path.basename(file_path))[0]
    clean = "".join(c if (c.isalnum() or c == "_") else "_" for c in base)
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

    changed = False
    if is_normal:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        tex.set_editor_property("srgb", False)
        tex.set_editor_property("flip_green_channel", True)
        changed = True
    elif is_linear:
        tex.set_editor_property("srgb", False)
        changed = True

    if changed:
        unreal.EditorAssetLibrary.save_loaded_asset(tex)
    return tex


def _build_pbr_material(mat_name, info):
    asset_path = "{}/M_{}".format(MAT_PKG, mat_name)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    mat = asset_tools.create_asset("M_" + mat_name, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew())
    mel = unreal.MaterialEditingLibrary

    diff_tex = _import_texture(info.get("diff"), is_normal=False, is_linear=False)
    alpha_tex = _import_texture(info.get("alpha"), is_normal=False, is_linear=True)
    nor_tex = _import_texture(info.get("nor_gl"), is_normal=True, is_linear=True)
    arm_tex = _import_texture(info.get("arm"), is_normal=False, is_linear=True)

    is_glass = "glass" in mat_name.lower()
    if alpha_tex is not None:
        mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        mat.set_editor_property("two_sided", True)
        a_node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 60)
        a_node.set_editor_property("texture", alpha_tex)
        a_node.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        mel.connect_material_property(a_node, "R", unreal.MaterialProperty.MP_OPACITY_MASK)
    elif "twig" in mat_name.lower() or "leaf" in mat_name.lower() or "sapling" in mat_name.lower():
        mat.set_editor_property("two_sided", True)

    if diff_tex is not None:
        d_node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, -220)
        d_node.set_editor_property("texture", diff_tex)
        mel.connect_material_property(d_node, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        if alpha_tex is None and ("twig" in mat_name.lower() or "branch" in mat_name.lower()):
            mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
            mat.set_editor_property("two_sided", True)
            mel.connect_material_property(d_node, "A", unreal.MaterialProperty.MP_OPACITY_MASK)
    else:
        rgba = info.get("base_rgba", [0.45, 0.47, 0.48, 1.0])
        c_node = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, -420, -220)
        c_node.set_editor_property("constant", unreal.LinearColor(rgba[0], rgba[1], rgba[2], 1.0))
        mel.connect_material_property(c_node, "", unreal.MaterialProperty.MP_BASE_COLOR)

    if nor_tex is not None:
        n_node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 260)
        n_node.set_editor_property("texture", nor_tex)
        n_node.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_property(n_node, "RGB", unreal.MaterialProperty.MP_NORMAL)

    if arm_tex is not None:
        arm_node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, 500)
        arm_node.set_editor_property("texture", arm_tex)
        arm_node.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        mel.connect_material_property(arm_node, "R", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
        mel.connect_material_property(arm_node, "G", unreal.MaterialProperty.MP_ROUGHNESS)
        mel.connect_material_property(arm_node, "B", unreal.MaterialProperty.MP_METALLIC)
    else:
        r_node = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -420, 500)
        r_node.set_editor_property("r", 0.25 if is_glass else 0.72)
        mel.connect_material_property(r_node, "", unreal.MaterialProperty.MP_ROUGHNESS)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)
    return mat


def _import_static_mesh(mesh_name, mesh_info, built_mats):
    asset_path = "{}/{}".format(MESH_PKG, mesh_name)
    is_new = not unreal.EditorAssetLibrary.does_asset_exist(asset_path)
    if is_new:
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

        task = unreal.AssetImportTask()
        task.filename = mesh_info["fbx"].replace("\\", "/")
        task.destination_path = MESH_PKG
        task.destination_name = mesh_name
        task.automated = True
        task.replace_existing = True
        task.save = True
        task.options = options
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    sm = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not sm:
        unreal.log_warning("Failed to load mesh: " + asset_path)
        return None

    # Only assign materials & save when newly imported or missing material slot 0!
    cur_m0 = sm.get_material(0)
    needs_setup = is_new or (cur_m0 is None) or ("WorldGridMaterial" in cur_m0.get_name())
    if needs_setup:
        slot_names = mesh_info.get("materials", [])
        for idx, mname in enumerate(slot_names):
            mat = built_mats.get(mname)
            if mat:
                sm.set_material(idx, mat)
        bs = sm.get_editor_property("body_setup")
        if bs:
            bs.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
        unreal.EditorAssetLibrary.save_loaded_asset(sm)
    return sm


def _spawn(label, mesh, loc, rot=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0), mat_override=None, folder="PripyatHarbor", tag=None):
    if not mesh:
        return None
    # rot tuple is (pitch, yaw, roll); unreal.Rotator positional args are (roll, pitch, yaw)!
    actor = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.StaticMeshActor,
        unreal.Vector(float(loc[0]), float(loc[1]), float(loc[2])),
        unreal.Rotator(roll=float(rot[2]), pitch=float(rot[0]), yaw=float(rot[1])),
    )
    if not actor:
        return None
    actor.set_actor_label(label)
    actor.set_folder_path(folder)
    actor.set_mobility(unreal.ComponentMobility.STATIC)
    smc = actor.static_mesh_component
    smc.set_mobility(unreal.ComponentMobility.STATIC)
    smc.set_static_mesh(mesh)
    # Blender exported 1 meter = 1 FBX unit -> multiply /Game/PripyatScans/ meshes by 100 for exact UE centimeters!
    unit_mul = 100.0 if "/PripyatScans/" in mesh.get_path_name() else 1.0
    smc.set_world_scale3d(
        unreal.Vector(float(scale[0]) * unit_mul, float(scale[1]) * unit_mul, float(scale[2]) * unit_mul)
    )
    if mat_override:
        for i in range(max(1, smc.get_num_materials())):
            smc.set_material(i, mat_override)
    tags = [unreal.Name("GeneratedHarbor"), unreal.Name(label)]
    if tag:
        tags.append(unreal.Name(tag))
    actor.tags = tags
    return actor


def build_pripyat_world():
    # Stop PIE safely if currently running, then ensure FlyingExampleMap is loaded!
    try:
        unreal.EditorLevelLibrary.editor_end_play()
    except Exception:
        pass

    unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")
    _ensure_dirs()
    with open(MANIFEST_PATH, "r") as f:
        manifest = json.load(f)

    built_mats = {}
    for mname, minfo in manifest.get("materials", {}).items():
        built_mats[mname] = _build_pbr_material(mname, minfo)

    meshes = {}
    for mesh_name, minfo in manifest.get("meshes", {}).items():
        meshes[mesh_name] = _import_static_mesh(mesh_name, minfo, built_mats)

    # Clear previous GeneratedHarbor / StaticMesh actors while keeping Sky, Lights, Fog, PlayerStart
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
        if any(k in cls_name for k in keep_classes) or "Sky" in lbl or "Light" in lbl or "Fog" in lbl:
            continue
        if isinstance(act, unreal.StaticMeshActor) or "TextRender" in cls_name or lbl == "Pripyat_SkyBounce_FillLight":
            unreal.EditorLevelLibrary.destroy_actor(act)

    # StarterContent base ground/water/pier slabs
    m_cube = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Shapes/Shape_Cube")
    m_cyl = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Shapes/Shape_Cylinder")
    mat_gravel = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_Ground_Gravel")
    mat_moss = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_Ground_Moss")
    mat_water = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_Water_Ocean")
    mat_concrete = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_Concrete_Grime")
    mat_asphalt = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_CobbleStone_Smooth")
    mat_brick = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Materials/M_Brick_Clay_Old")

    # 1. Terrain, Pripyat Avenue Road, Embankment & Dnieper River Bay
    _spawn("Shore_Ground_Yard", m_cube, (-2600, 0, -100), scale=(76.0, 160.0, 1.0), mat_override=mat_gravel, folder="PripyatHarbor/Terrain")
    _spawn("Shore_Moss_ForestBelt", m_cube, (-5400, 0, -98), scale=(32.0, 160.0, 1.0), mat_override=mat_moss, folder="PripyatHarbor/Terrain")
    for r_seg in range(-5, 6):
        _spawn("Pripyat_Main_Road_{}".format(r_seg + 5), m_cube, (-950, r_seg * 1000, -96), scale=(7.5, 10.0, 1.0), mat_override=mat_concrete, folder="PripyatHarbor/Terrain")
    _spawn("Pripyat_Pier_AccessRoad", m_cube, (150, 0, -95), scale=(22.0, 7.5, 1.0), mat_override=mat_concrete, folder="PripyatHarbor/Terrain")
    _spawn("Shore_Seawall", m_cube, (1150, 0, -220), scale=(3.0, 160.0, 2.4), mat_override=mat_concrete, folder="PripyatHarbor/Terrain")
    _spawn("Harbor_Water_Bay", m_cube, (8200, 0, -240), scale=(140.0, 160.0, 1.0), mat_override=mat_water, folder="PripyatHarbor/Water")

    # Real laser-scanned rocky riverbanks flanking the pier
    _spawn("Shore_ScannedRocks_North", meshes.get("Coast_Rocks"), (1250, -2500, -165), rot=(0, 90, 0), folder="PripyatHarbor/Terrain")
    _spawn("Shore_ScannedRocks_South", meshes.get("Coast_Rocks"), (1250, 2500, -165), rot=(0, -90, 0), folder="PripyatHarbor/Terrain")

    # 2. Concrete River-Port Pier + pilings + roadblocks + military cargo
    _spawn("Harbor_Pier_Main", m_cube, (3200, 0, -60), scale=(40.0, 9.5, 0.65), mat_override=mat_concrete, folder="PripyatHarbor/Pier", tag="Harbor_Pier")
    for px in (1800, 2700, 3600, 4500, 5050):
        for py in (-380, 380):
            _spawn("Pier_Piling_{}_{}".format(px, "L" if py < 0 else "R"), m_cyl, (px, py, -320), scale=(0.55, 0.55, 2.8), mat_override=mat_concrete, folder="PripyatHarbor/Pier")

    # Scanned concrete roadblocks, barrels & military crates on pier
    _spawn("Pier_Barrier_1", meshes.get("Concrete_Road_Barrier"), (1450, -220, 5), rot=(0, 82, 0), folder="PripyatHarbor/Pier")
    _spawn("Pier_Barrier_2", meshes.get("Concrete_Road_Barrier"), (1450, 240, 5), rot=(0, 96, 0), folder="PripyatHarbor/Pier")
    _spawn("Pier_Crate_1", meshes.get("Military_Crate"), (3150, -180, 5), rot=(0, 14, 0), scale=(1.2, 1.2, 1.2), folder="PripyatHarbor/Pier")
    _spawn("Pier_Crate_2", meshes.get("Military_Crate"), (3150, -180, 42), rot=(0, -8, 0), scale=(1.2, 1.2, 1.2), folder="PripyatHarbor/Pier")
    _spawn("Pier_Barrel_1", meshes.get("Rusted_Barrel"), (2880, 290, 5), folder="PripyatHarbor/Pier")
    _spawn("Pier_Barrel_2", meshes.get("Rusted_Barrel"), (2960, 260, 5), folder="PripyatHarbor/Pier")

    # 3. Boats & Channel Buoys in the River Port Bay
    _spawn("Target_Boat_1", meshes.get("Patrol_Boat"), (3050, 620, -142), rot=(0, 90, 0), scale=(0.65, 0.65, 0.65), folder="PripyatHarbor/Boats", tag="Target_Boat")
    _spawn("Target_Boat_2", meshes.get("River_Workboat"), (4150, -760, -155), rot=(0, 90, 0), folder="PripyatHarbor/Boats", tag="Target_Boat")
    _spawn("Target_Boat_3", meshes.get("Patrol_Boat"), (5450, 1150, -142), rot=(0, 68, 0), scale=(0.65, 0.65, 0.65), folder="PripyatHarbor/Boats", tag="Target_Boat")
    _spawn("Harbor_Buoy_1", meshes.get("Ocean_Buoy"), (5650, -1450, -155), folder="PripyatHarbor/Water")
    _spawn("Harbor_Buoy_2", meshes.get("Ocean_Buoy"), (6100, 1850, -155), folder="PripyatHarbor/Water")

    # 4. Jupiter-Style Industrial Brick Factory Hall + Overhead Gantry Crane + Smokestack
    _spawn("Factory_Hangar_Main", meshes.get("Pripyat_Factory_Hall"), (150, -1950, 0), rot=(0, 0, 0), folder="PripyatHarbor/Factory", tag="Factory_Hangar")
    _spawn("Factory_Overhead_Crane", meshes.get("Overhead_Crane"), (150, -1050, 0), rot=(0, 0, 0), folder="PripyatHarbor/Factory", tag="Factory_Crane")
    _spawn("Factory_Smokestack_1", m_cyl, (-550, -2950, 0), scale=(1.9, 1.9, 24.0), mat_override=mat_brick, folder="PripyatHarbor/Factory")
    _spawn("Factory_Military_Compressor", meshes.get("Military_Compressor"), (-350, -920, 0), rot=(0, 32, 0), folder="PripyatHarbor/Factory")
    _spawn("Factory_Covered_Car", meshes.get("Covered_Car"), (650, -820, 0), rot=(0, -75, 0), folder="PripyatHarbor/Factory")
    for b_i, (bx, by) in enumerate(((-680, -1150), (-740, -1080), (420, -1650))):
        _spawn("Factory_Barrel_{}".format(b_i + 1), meshes.get("Rusted_Barrel"), (bx, by, 0), folder="PripyatHarbor/Factory")

    # 5. Pripyat 5-Story Residential Apartment Blocks ("Микрорайон Припяти")
    # Block 1: West side of Pripyat Avenue facing East (+X) toward river & factory (rot Yaw=-90 puts front y=0 facing +X!)
    _spawn("Pripyat_Apartment_Block_1", meshes.get("Pripyat_Apartment_Block"), (-2250, -1650, 0), rot=(0, -90, 0), folder="PripyatHarbor/PripyatCity", tag="Pripyat_Building")
    # Block 2: South-East overlooking the Harbor Pier & Bay (facing North -Y, rot Yaw=180)
    _spawn("Pripyat_Apartment_Block_2", meshes.get("Pripyat_Apartment_Block"), (150, 1650, 0), rot=(0, 0, 0), folder="PripyatHarbor/PripyatCity", tag="Pripyat_Building")
    # Block 3: South-West Courtyard corner (creating a true Soviet courtyard!)
    _spawn("Pripyat_Apartment_Block_3", meshes.get("Pripyat_Apartment_Block"), (-2250, 1450, 0), rot=(0, -90, 0), folder="PripyatHarbor/PripyatCity", tag="Pripyat_Building")

    # Abandoned vehicle & roadblock checkpoint on Pripyat Avenue
    _spawn("Pripyat_Avenue_Car", meshes.get("Covered_Car"), (-1120, -680, 0), rot=(0, 12, 0), folder="PripyatHarbor/PripyatCity")
    _spawn("Pripyat_Checkpoint_1", meshes.get("Concrete_Road_Barrier"), (-980, 380, 0), rot=(0, 18, 0), folder="PripyatHarbor/PripyatCity")
    _spawn("Pripyat_Checkpoint_2", meshes.get("Concrete_Road_Barrier"), (-780, 430, 0), rot=(0, -15, 0), folder="PripyatHarbor/PripyatCity")

    # Power line poles & street lamps along Pripyat Avenue
    for idx, py in enumerate((-2400, -1200, 0, 1200, 2400)):
        _spawn("Pripyat_PowerPole_{}".format(idx + 1), meshes.get("Power_Pole"), (-620, py, 0), rot=(0, 90, 0), folder="PripyatHarbor/PripyatCity")
        _spawn("Pripyat_StreetLamp_{}".format(idx + 1), meshes.get("Street_Lamp"), (-1280, py + 450, 0), rot=(0, 0, 0), folder="PripyatHarbor/PripyatCity")

    # 6. Chernobyl "Red Forest" Pines & Dead Trunks
    pine_coords = [
        (-1650, -2850, 0.38), (-2950, -2550, 0.44), (-3200, -950, 0.40),
        (-3100, 650, 0.45), (-2950, 2450, 0.38), (-1550, 2650, 0.36),
        (850, -2850, 0.35), (920, 2450, 0.42),
    ]
    for idx, (tx, ty, sc) in enumerate(pine_coords):
        _spawn("RedForest_Pine_{}".format(idx + 1), meshes.get("RedForest_Pine"), (tx, ty, 0), rot=(0, idx * 43.0, 0), scale=(sc, sc, sc), folder="PripyatHarbor/Forest")

    for idx, (dx, dy) in enumerate(((-1500, -2300), (-1650, 950), (780, 1050))):
        _spawn("RedForest_DeadTrunk_{}".format(idx + 1), meshes.get("Dead_Tree_Trunk"), (dx, dy, 0), rot=(0, idx * 71.0, 0), folder="PripyatHarbor/Forest")

    # 7. Four Human-Silhouette Tactical Soldier Targets!
    soldier_mesh = meshes.get("Soldier_Target")
    _spawn("Target_Soldier_Pier", soldier_mesh, (3350, 110, 5), rot=(0, 180, 0), folder="PripyatHarbor/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_BoatDeck", soldier_mesh, (4150, -780, -35), rot=(0, -90, 0), folder="PripyatHarbor/Targets", tag="Target_Soldier")
    _spawn("Target_Soldier_InsideFactory", soldier_mesh, (-350, -1850, 5), rot=(0, 90, 0), folder="PripyatHarbor/Targets", tag="Target_Soldier")
    # 2nd-floor open broken window in Pripyat_Apartment_Block_1!
    _spawn("Target_Soldier_PripyatWindow", soldier_mesh, (-1920, -1650, 315), rot=(0, 0, 0), folder="PripyatHarbor/Targets", tag="Target_Soldier")

    # 8. Enable Real-Time Dynamic SkyLight & Sun Illumination (eliminates black unbaked shadows!) + Position PlayerStart
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cname = act.get_class().get_name()
        if cname == "SkyLight":
            lc = act.get_component_by_class(unreal.SkyLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                lc.set_editor_property("intensity", 2.4)
                lc.recapture_sky()
        elif cname == "DirectionalLight":
            lc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                lc.set_editor_property("intensity", 4.0)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=-42.0, yaw=35.0), True)
        elif cname == "PlayerStart":
            act.set_actor_location(unreal.Vector(-1050.0, -150.0, 260.0), False, True)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=0.0, yaw=4.0), True)

    # Add a shadowless sky-bounce fill DirectionalLight from opposite azimuth so shaded facades & factory interiors are clearly visible!
    fill_light = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.DirectionalLight,
        unreal.Vector(0.0, 0.0, 900.0),
        unreal.Rotator(roll=0.0, pitch=-32.0, yaw=-145.0),
    )
    if fill_light:
        fill_light.set_actor_label("Pripyat_SkyBounce_FillLight")
        fill_light.set_folder_path("PripyatHarbor/Lighting")
        fill_light.tags = [unreal.Name("GeneratedHarbor")]
        flc = fill_light.get_component_by_class(unreal.DirectionalLightComponent)
        if flc:
            flc.set_mobility(unreal.ComponentMobility.MOVABLE)
            flc.set_editor_property("intensity", 1.65)
            flc.set_editor_property("cast_shadows", False)
            flc.set_editor_property("light_color", unreal.Color(b=255, g=238, r=220, a=255))

    unreal.EditorLevelLibrary.set_level_viewport_camera_info(
        unreal.Vector(-3500.0, -250.0, 1950.0),
        unreal.Rotator(roll=0.0, pitch=-20.0, yaw=3.0),
    )
    unreal.EditorLevelLibrary.save_current_level()
    print("=== PRIPYAT RIVER-PORT & JUPITER FACTORY WORLD BUILT & SAVED SUCCESSFULLY ===")


if __name__ == "__main__":
    build_pripyat_world()
