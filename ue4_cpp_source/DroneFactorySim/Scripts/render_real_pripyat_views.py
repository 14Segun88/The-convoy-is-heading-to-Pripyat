# -*- coding: utf-8 -*-
import unreal

# Force re-import of the 2 polished meshes (stand-free MK2_Patrol_Boat + natural-stance Soldier_Tactical)
for m in ("/Game/RealPripyat/Meshes/MK2_Patrol_Boat", "/Game/RealPripyat/Meshes/Soldier_Tactical"):
    if unreal.EditorAssetLibrary.does_asset_exist(m):
        unreal.EditorAssetLibrary.delete_asset(m)

with open("D:/AirSim_UE4/Projects/DroneFactorySim/Scripts/ue4_build_real_pripyat.py", encoding="utf-8") as f:
    exec(f.read())

w = unreal.EditorLevelLibrary.get_editor_world()
rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap_actor = unreal.EditorLevelLibrary.spawn_actor_from_class(
    unreal.SceneCapture2D, unreal.Vector(0, 0, 500), unreal.Rotator(0, 0, 0)
)
comp = cap_actor.capture_component2d
comp.texture_target = rt
comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR
comp.fov_angle = 82.0
comp.capture_every_frame = False
comp.capture_on_movement = False

shots = [
    # 1. Main Boulevard Skyline: 9-story Soviet Panel Block, Khrushchyovka, DK Energetik & Pripyat Ferris Wheel!
    ("real_pripyat_1_city_skyline.png", (1950.0, -220.0, 1250.0), (-11.0, -176.0, 0.0)),
    # 2. Street-level FPV approach: BTR-80, natural-stance Tactical Soldier, URAL-4320, PO-2 concrete fence & Soviet blocks!
    ("real_pripyat_2_vehicles_street.png", (1350.0, 420.0, 340.0), (-4.0, -162.0, 0.0)),
    # 3. Pripyat Ferris Wheel + Palace of Culture "Energetik" + Abandoned Soviet KUNG Scan + Pines!
    ("real_pripyat_3_ferris_energetik.png", (-2450.0, 420.0, 620.0), (-4.0, 166.0, 0.0)),
    # 4. River Port Pier close-up: Stand-free MK II Military Patrol Boats + Natural-stance Soldier + Crates!
    ("real_pripyat_4_mk2_boats_pier.png", (1850.0, 120.0, 560.0), (-14.0, -2.0, 0.0)),
]

out_dir = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
for fname, loc, (pt, yw, rl) in shots:
    cap_actor.set_actor_location(unreal.Vector(*loc), False, True)
    cap_actor.set_actor_rotation(unreal.Rotator(roll=rl, pitch=pt, yaw=yw), True)
    comp.capture_scene()
    unreal.RenderingLibrary.export_render_target(w, rt, out_dir, fname)

unreal.EditorLevelLibrary.destroy_actor(cap_actor)
unreal.EditorLevelLibrary.save_current_level()
unreal.log("=== POLISHED PRIPYAT VIEWS RENDERED OK ===")
