import json, unreal
OUT_DIR = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
with open("D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ue4_placed_coords.json") as f:
    px, py, pz = json.load(f)["plaza_ue4_cm"]
w = unreal.EditorLevelLibrary.get_editor_world()
pp_ref = None
for a in unreal.EditorLevelLibrary.get_all_level_actors():
    if a and a.get_class().get_name() == "PostProcessVolume":
        pp_ref = a.get_editor_property("settings")
rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(px + 1950.0, py - 1650.0, pz + 240.0), unreal.Rotator(0.0, -12.0, 125.0))
c = cap.capture_component2d
c.texture_target = rt
c.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
c.fov_angle = 80.0
c.post_process_blend_weight = 1.0
if pp_ref:
    c.post_process_settings = pp_ref
c.capture_every_frame = False
c.capture_on_movement = False
c.capture_scene()
c.capture_scene()
unreal.RenderingLibrary.export_render_target(w, rt, OUT_DIR, "pbr_2_wet_asphalt_puddles_street.png")
unreal.EditorLevelLibrary.destroy_actor(cap)
print("STREET_SNAP_OK")
