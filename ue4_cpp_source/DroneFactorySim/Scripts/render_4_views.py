# -*- coding: utf-8 -*-
import unreal

exec(open("D:/AirSim_UE4/Projects/DroneFactorySim/Scripts/ue4_build_pripyat_harbor.py", encoding="utf-8").read())

w = unreal.EditorLevelLibrary.get_editor_world()
rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap_actor = unreal.EditorLevelLibrary.spawn_actor_from_class(
    unreal.SceneCapture2D, unreal.Vector(0, 0, 500), unreal.Rotator(0, 0, 0)
)
comp = cap_actor.capture_component2d
comp.texture_target = rt
comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR
comp.fov_angle = 85.0
comp.capture_every_frame = False
comp.capture_on_movement = False

shots = [
    ("pripyat_1_panorama.png", (-3900.0, -150.0, 2250.0), (-22.0, 2.0, 0.0)),
    ("pripyat_2_factory_crane.png", (-950.0, -350.0, 520.0), (-8.0, -52.0, 0.0)),
    ("pripyat_3_apartments_avenue.png", (-650.0, 450.0, 560.0), (-4.0, -138.0, 0.0)),
    ("pripyat_4_river_port_boats.png", (1650.0, -60.0, 660.0), (-15.0, 4.0, 0.0)),
]

out_dir = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
for fname, loc, (pt, yw, rl) in shots:
    cap_actor.set_actor_location(unreal.Vector(*loc), False, True)
    cap_actor.set_actor_rotation(unreal.Rotator(roll=rl, pitch=pt, yaw=yw), True)
    comp.capture_scene()
    unreal.RenderingLibrary.export_render_target(w, rt, out_dir, fname)

unreal.EditorLevelLibrary.destroy_actor(cap_actor)
unreal.EditorLevelLibrary.save_current_level()
unreal.log("=== LIT PRIPYAT WORLD SAVED & 4 VIEWS RENDERED ===")
