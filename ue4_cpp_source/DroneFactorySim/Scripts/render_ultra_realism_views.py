# -*- coding: utf-8 -*-
import unreal

with open("D:/AirSim_UE4/Projects/DroneFactorySim/Scripts/ue4_apply_photorealism.py", encoding="utf-8") as f:
    exec(f.read())

# Ensure hero sky & Soviet panelka textures never render blurry Mip-6 at startup!
for tpath in [
    "/Game/RealismPack/Textures/overcast_sky_tonemapped",
    "/Game/RealPripyat/Textures/Soviet_Panel_8K_Image_0",
    "/Game/RealPripyat/Textures/Soviet_PO2_Fence_Image_0",
    "/Game/RealismPack/Textures/aerial_asphalt_01_diff_2k",
    "/Game/RealismPack/Textures/concrete_floor_worn_001_diff_2k",
]:
    tex = unreal.EditorAssetLibrary.load_asset(tpath)
    if tex:
        tex.set_editor_property("never_stream", True)
        unreal.EditorAssetLibrary.save_loaded_asset(tex, False)

w = unreal.EditorLevelLibrary.get_editor_world()
unreal.SystemLibrary.execute_console_command(w, "r.Streaming.FullyLoadUsedTextures 1")

for act in unreal.EditorLevelLibrary.get_all_level_actors():
    if act and act.get_class().get_name() == "SkyLight":
        lc = act.get_component_by_class(unreal.SkyLightComponent)
        if lc:
            lc.recapture_sky()

rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap_actor = unreal.EditorLevelLibrary.spawn_actor_from_class(
    unreal.SceneCapture2D, unreal.Vector(0, 0, 500), unreal.Rotator(0, 0, 0)
)
comp = cap_actor.capture_component2d
comp.texture_target = rt
comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
comp.fov_angle = 80.0
comp.post_process_blend_weight = 1.0
configure_post_process_settings(comp.post_process_settings)
comp.capture_every_frame = False
comp.capture_on_movement = False

shots = [
    ("ultra_1_street_convoy.png", (1450.0, 420.0, 310.0), (-3.0, -166.0, 0.0)),
    ("ultra_2_city_panorama.png", (1950.0, -120.0, 1180.0), (-11.0, -177.0, 0.0)),
    ("ultra_3_scans_closeup.png", (120.0, 120.0, 245.0), (-2.0, -162.0, 0.0)),
    ("ultra_4_river_pier_boats.png", (1850.0, 120.0, 520.0), (-13.0, -2.0, 0.0)),
]

out_dir = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
for fname, loc, (pt, yw, rl) in shots:
    cap_actor.set_actor_location(unreal.Vector(*loc), False, True)
    cap_actor.set_actor_rotation(unreal.Rotator(roll=rl, pitch=pt, yaw=yw), True)
    comp.capture_scene()
    comp.capture_scene()
    unreal.RenderingLibrary.export_render_target(w, rt, out_dir, fname)

unreal.EditorLevelLibrary.destroy_actor(cap_actor)
unreal.EditorLevelLibrary.save_current_level()
unreal.log("=== RENDERED 4 MIP-0 CRISP ULTRA-REALISM VIEWS OK ===")
