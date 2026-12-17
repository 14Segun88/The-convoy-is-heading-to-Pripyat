import unreal
OUT_DIR = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
w = unreal.EditorLevelLibrary.get_editor_world()
rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(-1500.0, -3500.0, 12500.0), unreal.Rotator(0.0, -56.0, -135.0))
c = cap.capture_component2d
c.texture_target = rt
c.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
c.fov_angle = 90.0
c.capture_every_frame = False
c.capture_on_movement = False
c.capture_scene()
c.capture_scene()
unreal.RenderingLibrary.export_render_target(w, rt, OUT_DIR, "diag_both_buildings.png")
unreal.EditorLevelLibrary.destroy_actor(cap)
print("BOTH_OK")
