# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 Python Editor builder for IndustrialHarborMap.
Runs inside UE4's embedded Python (either live via Remote Execution from VS Code
or offline via UE4Editor-Cmd.exe -ExecutePythonScript=...).

Builds a realistic PBR industrial factory hangar (with open fly-through windows
and bay doors), concrete pier over an ocean bay, moored boats, smokestack, and
tagged targets ready for AirSim MultirotorClient + YOLO/Segmentation training.
"""

import unreal


def _load_mesh(path):
    mesh = unreal.EditorAssetLibrary.load_asset(path)
    if not mesh:
        unreal.log_warning("Missing mesh: {}".format(path))
    return mesh


def _load_mat(path):
    mat = unreal.EditorAssetLibrary.load_asset(path)
    if not mat:
        unreal.log_warning("Missing material: {}".format(path))
    return mat


def _spawn_static_mesh(
    label,
    mesh,
    loc,
    rot=(0.0, 0.0, 0.0),
    scale=(1.0, 1.0, 1.0),
    material=None,
    folder="IndustrialHarbor",
    tag=None,
):
    actor = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.StaticMeshActor,
        unreal.Vector(float(loc[0]), float(loc[1]), float(loc[2])),
        unreal.Rotator(float(rot[0]), float(rot[1]), float(rot[2])),
    )
    if not actor:
        return None
    actor.set_actor_label(label)
    actor.set_folder_path(folder)
    actor.set_mobility(unreal.ComponentMobility.STATIC)

    smc = actor.static_mesh_component
    smc.set_mobility(unreal.ComponentMobility.STATIC)
    if mesh:
        smc.set_static_mesh(mesh)
    smc.set_world_scale3d(unreal.Vector(float(scale[0]), float(scale[1]), float(scale[2])))
    if material:
        num_mats = smc.get_num_materials()
        for idx in range(max(1, num_mats)):
            smc.set_material(idx, material)

    tags = [unreal.Name("GeneratedHarbor"), unreal.Name(label)]
    if tag:
        tags.append(unreal.Name(tag))
    actor.tags = tags
    return actor


def build_industrial_harbor_map(save_as_startup=True):
    base_map = "/Game/FlyingCPP/Maps/FlyingExampleMap"
    unreal.EditorLevelLibrary.load_level(base_map)

    # Remove toy template blocks / text renders / previous GeneratedHarbor actors while keeping Sky, Lights, Fog, PlayerStart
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
    )
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cls_name = act.get_class().get_name()
        lbl = act.get_actor_label()
        if any(k in cls_name for k in keep_classes) or "Sky" in lbl or "Light" in lbl or "Fog" in lbl:
            continue
        if isinstance(act, unreal.StaticMeshActor) or "TextRender" in cls_name:
            unreal.EditorLevelLibrary.destroy_actor(act)

    # Load StarterContent meshes
    m_cube = _load_mesh("/Game/StarterContent/Shapes/Shape_Cube")
    m_cyl = _load_mesh("/Game/StarterContent/Shapes/Shape_Cylinder")
    m_wedge = _load_mesh("/Game/StarterContent/Shapes/Shape_Wedge_A")
    m_caps = _load_mesh("/Game/StarterContent/Shapes/Shape_NarrowCapsule")
    m_pipe = _load_mesh("/Game/StarterContent/Shapes/Shape_Pipe")
    m_wall = _load_mesh("/Game/StarterContent/Architecture/Wall_400x400")
    m_wall_win = _load_mesh("/Game/StarterContent/Architecture/Wall_Window_400x400")
    m_wall_door = _load_mesh("/Game/StarterContent/Architecture/Wall_Door_400x400")
    m_floor = _load_mesh("/Game/StarterContent/Architecture/Floor_400x400")
    m_pillar = _load_mesh("/Game/StarterContent/Architecture/Pillar_50x500")
    m_rock = _load_mesh("/Game/StarterContent/Props/SM_Rock")
    m_bush = _load_mesh("/Game/StarterContent/Props/SM_Bush")

    # Load StarterContent PBR materials
    mat_gravel = _load_mat("/Game/StarterContent/Materials/M_Ground_Gravel")
    mat_grass = _load_mat("/Game/StarterContent/Materials/M_Ground_Grass")
    mat_water = _load_mat("/Game/StarterContent/Materials/M_Water_Ocean")
    mat_concrete = _load_mat("/Game/StarterContent/Materials/M_Concrete_Poured")
    mat_grime = _load_mat("/Game/StarterContent/Materials/M_Concrete_Grime")
    mat_panels = _load_mat("/Game/StarterContent/Materials/M_Concrete_Panels")
    mat_brick = _load_mat("/Game/StarterContent/Materials/M_Brick_Clay_Old")
    mat_rust = _load_mat("/Game/StarterContent/Materials/M_Metal_Rust")
    mat_steel = _load_mat("/Game/StarterContent/Materials/M_Metal_Burnished_Steel")
    mat_wood = _load_mat("/Game/StarterContent/Materials/M_Wood_Walnut")
    mat_slate = _load_mat("/Game/StarterContent/Materials/M_Rock_Slate")

    # Note: Shape_Cube is 100x100x100 cm with pivot at bottom-center (Z=0..100)
    # 1. Shoreline Ground (X: -6000 .. +1200, Y: -8000 .. +8000, top at Z=0)
    _spawn_static_mesh(
        "Shore_Ground_Yard",
        m_cube,
        loc=(-2400, 0, -100),
        scale=(72.0, 160.0, 1.0),
        material=mat_gravel,
        folder="IndustrialHarbor/Terrain",
    )
    _spawn_static_mesh(
        "Shore_Seawall_Embankment",
        m_cube,
        loc=(1150, 0, -220),
        scale=(3.0, 160.0, 2.4),
        material=mat_grime,
        folder="IndustrialHarbor/Terrain",
    )
    # Grass hinterland behind factory
    _spawn_static_mesh(
        "Shore_Grass_Belt",
        m_cube,
        loc=(-5200, 0, -98),
        scale=(24.0, 160.0, 1.0),
        material=mat_grass,
        folder="IndustrialHarbor/Terrain",
    )

    # 2. Ocean Bay Water (X: +1200 .. +15200, Y: -8000 .. +8000, surface at Z=-140)
    _spawn_static_mesh(
        "Harbor_Water_Bay",
        m_cube,
        loc=(8200, 0, -240),
        scale=(140.0, 160.0, 1.0),
        material=mat_water,
        folder="IndustrialHarbor/Water",
    )

    # 3. Concrete Harbor Pier extending into Bay (X: +1200 .. +5200, Y: -450 .. +450, deck top Z=0)
    _spawn_static_mesh(
        "Harbor_Pier_Main",
        m_cube,
        loc=(3200, 0, -60),
        scale=(40.0, 9.0, 0.65),
        material=mat_concrete,
        folder="IndustrialHarbor/Pier",
        tag="Harbor_Pier",
    )
    # Pier support pilings in water
    for px in (1800, 2700, 3600, 4500, 5050):
        for py in (-360, 360):
            _spawn_static_mesh(
                "Pier_Piling_{}_{}".format(px, "L" if py < 0 else "R"),
                m_cyl,
                loc=(px, py, -320),
                scale=(0.55, 0.55, 2.8),
                material=mat_grime,
                folder="IndustrialHarbor/Pier",
            )
    # Mooring bollards along pier edges
    for idx, px in enumerate((1900, 2800, 3700, 4600)):
        _spawn_static_mesh(
            "Pier_Bollard_{}".format(idx + 1),
            m_cyl,
            loc=(px, 390, 5),
            scale=(0.35, 0.35, 0.45),
            material=mat_rust,
            folder="IndustrialHarbor/Pier",
        )

    # 4. Moored Patrol / Cargo Boats beside Pier (Waterline at Z=-140)
    def spawn_boat(name, bx, by, yaw_deg, hull_mat):
        # Main hull (tagged as primary Target_Boat_X actor for AirSim pose + bbox)
        _spawn_static_mesh(
            name,
            m_cube,
            loc=(bx, by, -155),
            rot=(0, yaw_deg, 0),
            scale=(11.5, 3.1, 1.35),
            material=hull_mat,
            folder="IndustrialHarbor/Boats",
            tag="Target_Boat",
        )
        # Bow wedge
        _spawn_static_mesh(
            name + "_Bow",
            m_wedge,
            loc=(bx + (640 if abs(yaw_deg) < 10 else 0), by + (640 if abs(yaw_deg - 90) < 10 else 0), -145),
            rot=(0, yaw_deg, 0),
            scale=(2.8, 3.1, 1.25),
            material=hull_mat,
            folder="IndustrialHarbor/Boats",
        )
        # Wheelhouse / Cabin superstructure
        _spawn_static_mesh(
            name + "_Cabin",
            m_cube,
            loc=(bx - 120, by, -20),
            rot=(0, yaw_deg, 0),
            scale=(3.6, 2.1, 1.55),
            material=mat_panels,
            folder="IndustrialHarbor/Boats",
        )
        # Radar mast
        _spawn_static_mesh(
            name + "_Mast",
            m_cyl,
            loc=(bx - 120, by, 135),
            scale=(0.18, 0.18, 1.4),
            material=mat_rust,
            folder="IndustrialHarbor/Boats",
        )

    spawn_boat("Target_Boat_1", bx=3150, by=720, yaw_deg=0.0, hull_mat=mat_steel)
    spawn_boat("Target_Boat_2", bx=4450, by=-720, yaw_deg=0.0, hull_mat=mat_rust)

    # 5. Industrial Factory Hangar with REAL Fly-Through Windows & Open Bay Gate
    # Footprint: X from -800 to +800 (4 tiles * 400), Y from -2600 to -1000 (4 tiles * 400), Height = 800 cm (2 stories)
    fx0, fy0 = -800, -2600
    _spawn_static_mesh(
        "Factory_Hangar_Main",
        m_cube,
        loc=(0, -1800, -15),
        scale=(17.0, 17.0, 0.2),
        material=mat_concrete,
        folder="IndustrialHarbor/Factory",
        tag="Factory_Hangar",
    )

    # Front facade (facing +Y toward pier/spawn, Y = -1000): 2 wide open truck gates + 2 flyable windows!
    for i in range(4):
        wx = fx0 + i * 400
        # Ground level: middle 2 tiles are open doorways, outer 2 tiles have flyable window openings
        ground_mesh = m_wall_door if i in (1, 2) else m_wall_win
        _spawn_static_mesh(
            "Factory_Front_L1_{}".format(i),
            ground_mesh,
            loc=(wx, -1000, 0),
            rot=(0, 0, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )
        # Upper level: fly-through industrial window bays!
        _spawn_static_mesh(
            "Factory_Front_L2_{}".format(i),
            m_wall_win,
            loc=(wx, -1000, 400),
            rot=(0, 0, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )

    # Back wall (Y = -2600)
    for i in range(4):
        wx = fx0 + i * 400
        _spawn_static_mesh(
            "Factory_Back_L1_{}".format(i),
            m_wall,
            loc=(wx, -2600, 0),
            rot=(0, 0, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )
        _spawn_static_mesh(
            "Factory_Back_L2_{}".format(i),
            m_wall_win,
            loc=(wx, -2600, 400),
            rot=(0, 0, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )

    # East wall facing water/bay (X = +800) & West wall facing drone approach (X = -800)
    for j in range(4):
        wy = fy0 + j * 400
        # West wall (facing drone spawn at X=-2800): wide open doorway + flyable windows!
        west_l1 = m_wall_door if j in (1, 2) else m_wall_win
        _spawn_static_mesh(
            "Factory_West_L1_{}".format(j),
            west_l1,
            loc=(-800, wy + 400, 0),
            rot=(0, -90, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )
        _spawn_static_mesh(
            "Factory_West_L2_{}".format(j),
            m_wall_win,
            loc=(-800, wy + 400, 400),
            rot=(0, -90, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )
        # East wall (facing bay)
        _spawn_static_mesh(
            "Factory_East_L1_{}".format(j),
            m_wall_win if j in (1, 2) else m_wall,
            loc=(800, wy + 400, 0),
            rot=(0, -90, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )
        _spawn_static_mesh(
            "Factory_East_L2_{}".format(j),
            m_wall_win,
            loc=(800, wy + 400, 400),
            rot=(0, -90, 0),
            material=mat_brick,
            folder="IndustrialHarbor/Factory",
        )

    # Factory rusted steel roof + tall industrial smokestack + fuel tanks
    _spawn_static_mesh(
        "Factory_Roof_Deck",
        m_cube,
        loc=(0, -1800, 800),
        scale=(16.8, 16.8, 0.25),
        material=mat_rust,
        folder="IndustrialHarbor/Factory",
    )
    _spawn_static_mesh(
        "Factory_Smokestack_1",
        m_cyl,
        loc=(-550, -2850, 0),
        scale=(1.8, 1.8, 22.0),
        material=mat_brick,
        folder="IndustrialHarbor/Factory",
    )
    for tidx, ty in enumerate((-2350, -1950)):
        _spawn_static_mesh(
            "Factory_FuelTank_{}".format(tidx + 1),
            m_cyl,
            loc=(520, ty, 0),
            scale=(2.4, 2.4, 3.6),
            material=mat_steel,
            folder="IndustrialHarbor/Factory",
        )

    # Second smaller Harbor Warehouse on South side (Y = +1500)
    _spawn_static_mesh(
        "Factory_Warehouse_South",
        m_cube,
        loc=(100, 1750, 0),
        scale=(14.0, 9.0, 5.5),
        material=mat_panels,
        folder="IndustrialHarbor/Factory",
        tag="Factory_Warehouse",
    )

    # Coastal rocks & bushes for natural Pripyat/industrial clutter
    for r_idx, (rx, ry) in enumerate(((1050, -900), (1080, 950), (-1400, -1100), (-1500, 1150))):
        if m_rock:
            _spawn_static_mesh(
                "Shore_Rock_{}".format(r_idx + 1),
                m_rock,
                loc=(rx, ry, -10),
                rot=(0, r_idx * 47.0, 0),
                scale=(1.6, 1.6, 1.3),
                material=mat_slate,
                folder="IndustrialHarbor/Terrain",
            )
    for b_idx, (bx, by) in enumerate(((-1200, -600), (-1350, 520), (-2100, -1400), (-1950, 1300))):
        if m_bush:
            _spawn_static_mesh(
                "Shore_Bush_{}".format(b_idx + 1),
                m_bush,
                loc=(bx, by, 0),
                rot=(0, b_idx * 65.0, 0),
                scale=(1.8, 1.8, 1.8),
                folder="IndustrialHarbor/Terrain",
            )

    # 6. Personnel / Tactical Targets (~180 cm human-scale silhouettes)
    def spawn_soldier_target(name, sx, sy, sz):
        # Torso/body capsule (180 cm tall, ~55 cm shoulder width)
        _spawn_static_mesh(
            name,
            m_caps,
            loc=(sx, sy, sz),
            scale=(1.1, 1.1, 1.8),
            material=mat_slate,
            folder="IndustrialHarbor/Targets",
            tag="Target_Soldier",
        )

    spawn_soldier_target("Target_Soldier_Pier", sx=3350, sy=120, sz=5)
    spawn_soldier_target("Target_Soldier_BoatDeck", sx=3320, sy=720, sz=-20)
    spawn_soldier_target("Target_Soldier_InsideFactory", sx=0, sy=-1800, sz=5)

    # 7. Position PlayerStart for FPV Drone takeoff overlooking BOTH Factory & Pier/Boats
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if act and act.get_class().get_name() == "PlayerStart":
            act.set_actor_location(unreal.Vector(-2600.0, -300.0, 450.0), False, True)
            act.set_actor_rotation(unreal.Rotator(0.0, 8.0, 0.0), True)
            unreal.log("Positioned PlayerStart at (-2600, -300, 450) facing Harbor & Factory")

    unreal.EditorLevelLibrary.save_current_level()
    unreal.log("=== SAVED IndustrialHarborMap SUCCESSFULLY ===")


if __name__ == "__main__":
    build_industrial_harbor_map()
