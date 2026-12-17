import unreal
OUT_DIR = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
w = unreal.EditorLevelLibrary.get_editor_world()
# In diag_both_buildings.png (camera at -1500,-3500,12500 yaw=-135 looking toward -X,-Y):
# Top-left was (-X,+Y? no: yaw=-135 looks toward -X,-Y, so right of image is -X,+Y or +X,-Y).
# Let's snap wide ortho-like top-down at (-8000, -12000, 18000) pitch -85 yaw 45!
rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(-9500.0, -13500.0, 11000.0), unreal.Rotator(0.0, -52.0, 55.0))
c = cap.capture_component2d
c.texture_target = rt
c.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
c.fov_angle = 90.0
c.capture_every_frame = False
c.capture_scene()
c.capture_scene()
unreal.RenderingLibrary.export_render_target(w, rt, OUT_DIR, "diag_from_sw_high.png")
unreal.EditorLevelLibrary.destroy_actor(cap)
print("SNAP_SW_HIGH_OK")
