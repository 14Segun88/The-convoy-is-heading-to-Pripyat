# -*- coding: utf-8 -*-
import unreal


def _try_set(obj, prop, val):
    try:
        obj.set_editor_property(prop, val)
    except Exception:
        pass


def configure_post_process_settings(pps):
    for prop, val in [
        ("override_ambient_occlusion_intensity", True),
        ("ambient_occlusion_intensity", 0.82),
        ("override_ambient_occlusion_radius", True),
        ("ambient_occlusion_radius", 150.0),
        ("override_screen_space_reflection_intensity", True),
        ("screen_space_reflection_intensity", 100.0),
        ("override_screen_space_reflection_quality", True),
        ("screen_space_reflection_quality", 85.0),
        ("override_screen_space_reflection_max_roughness", True),
        ("screen_space_reflection_max_roughness", 0.72),
        ("override_auto_exposure_bias", True),
        ("auto_exposure_bias", 0.65),
        ("override_auto_exposure_min_brightness", True),
        ("auto_exposure_min_brightness", 0.75),
        ("override_auto_exposure_max_brightness", True),
        ("auto_exposure_max_brightness", 0.90),
        ("override_bloom_intensity", True),
        ("bloom_intensity", 0.30),
        ("override_vignette_intensity", True),
        ("vignette_intensity", 0.25),
    ]:
        _try_set(pps, prop, val)


unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")
w = unreal.EditorLevelLibrary.get_editor_world()

# Recapture SkyLight once all DDC shaders are warm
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
    # 1. Street-level FPV approach: BTR-80, Scanned IZH-2715 & ZIL-157 KUNG, Wet Asphalt Puddles, 8K Soviet Panelkas & Ferris Wheel under Overcast Cloud Sky!
    ("ultra_1_street_convoy.png", (1450.0, 420.0, 310.0), (-3.0, -166.0, 0.0)),
    # 2. High FPV Panorama: Overcast Clouds, Ferris Wheel, Two 9-Story 8K Soviet Panelkas, Brick Factory,Crane & Wet Avenue!
    ("ultra_2_city_panorama.png", (1950.0, -120.0, 1180.0), (-11.0, -177.0, 0.0)),
    # 3. Close-up of Scanned Soviet IZH-2715 Van + Camo ZIL-157 KUNG + Scanned PO-2 Graffiti Fence + 8K Soviet Panelka & Ferris Wheel!
    ("ultra_3_scans_closeup.png", (120.0, 120.0, 245.0), (-2.0, -162.0, 0.0)),
    # 4. Wet Concrete River Pier + MK II Patrol Boats + Buoys + Overcast Cloud Reflections on Water!
    ("ultra_4_river_pier_boats.png", (1850.0, 120.0, 520.0), (-13.0, -2.0, 0.0)),
]

out_dir = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
for fname, loc, (pt, yw, rl) in shots:
    cap_actor.set_actor_location(unreal.Vector(*loc), False, True)
    cap_actor.set_actor_rotation(unreal.Rotator(roll=rl, pitch=pt, yaw=yw), True)
    # Warm-up capture so streaming & SSR/eye-adaptation settle
    comp.capture_scene()
    comp.capture_scene()
    unreal.RenderingLibrary.export_render_target(w, rt, out_dir, fname)

unreal.EditorLevelLibrary.destroy_actor(cap_actor)
unreal.log("=== RENDERED 4 WARM-DDC ULTRA-REALISM VIEWS OK ===")
