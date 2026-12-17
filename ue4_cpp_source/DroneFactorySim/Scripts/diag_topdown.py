import unreal
OUT_DIR = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
w = unreal.EditorLevelLibrary.get_editor_world()
loc, rot = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
print("USER_VIEWPORT:", loc, rot)
rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, loc, rot)
c = cap.capture_component2d
c.texture_target = rt
c.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
c.fov_angle = 90.0
c.capture_every_frame = False
c.capture_on_movement = False
c.capture_scene()
c.capture_scene()
unreal.RenderingLibrary.export_render_target(w, rt, OUT_DIR, "diag_user_view.png")
cap.set_actor_location(unreal.Vector(-6500.0, -7500.0, 9500.0), False, True)
cap.set_actor_rotation(unreal.Rotator(0.0, -75.0, -135.0), True)
c.capture_scene()
c.capture_scene()
unreal.RenderingLibrary.export_render_target(w, rt, OUT_DIR, "diag_wide_birdseye.png")
unreal.EditorLevelLibrary.destroy_actor(cap)
print("DIAG_SNAP_OK")
