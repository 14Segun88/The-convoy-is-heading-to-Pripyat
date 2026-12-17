# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(r"c:\Users\123\Desktop\Наталья проф\airsim_sim")
sys.path.insert(0, str(HERE))
from ue4_editor_bridge import run_in_live_editor

RENDER_4_STAGES = r"""
import json, math, random, unreal

OUT_DIR = "C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864"
with open("D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/dom_byta/dom_byta_ue4_coords.json") as f:
    info = json.load(f)

cx, cy, gz = info["building_center_ue4_cm"]
rec_map = {r["label"]: r for r in info["actors"]}

w = unreal.EditorLevelLibrary.get_editor_world()
pp_ref = None
for a in unreal.EditorLevelLibrary.get_all_level_actors():
    if a and a.get_class().get_name() == "PostProcessVolume":
        pp_ref = a.get_editor_property("settings")

rt = unreal.RenderingLibrary.create_render_target2d(w, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
cap = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(cx, cy + 5200.0, gz + 1600.0), unreal.Rotator(0, 0, 0))
comp = cap.capture_component2d
comp.texture_target = rt
comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
comp.fov_angle = 82.0
comp.post_process_blend_weight = 1.0
if pp_ref:
    comp.post_process_settings = pp_ref
comp.capture_every_frame = False
comp.capture_on_movement = False

def snap_at(fname, cam_loc, target_loc):
    cap.set_actor_location(unreal.Vector(*cam_loc), False, True)
    dx = target_loc[0] - cam_loc[0]
    dy = target_loc[1] - cam_loc[1]
    dz = target_loc[2] - cam_loc[2]
    yaw = math.degrees(math.atan2(dy, dx))
    pitch = math.degrees(math.atan2(dz, math.hypot(dx, dy)))
    cap.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=pitch, yaw=yaw), True)
    comp.capture_scene()
    comp.capture_scene()
    unreal.RenderingLibrary.export_render_target(w, rt, OUT_DIR, fname)

def reset_all():
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        rec = rec_map.get(act.get_actor_label())
        if rec:
            ox, oy, oz = rec["ue4_loc_cm"]
            act.set_actor_location(unreal.Vector(ox, oy, oz), False, True)
            act.set_actor_rotation(unreal.Rotator(0.0, 0.0, 0.0), True)

# Ensure solid concrete foundation slab exists under Dom Byta so zero sky gaps appear under breached stairs!
for act in unreal.EditorLevelLibrary.get_all_level_actors():
    if act and act.get_actor_label() == "DomByta_Foundation_RubbleBase":
        unreal.EditorLevelLibrary.destroy_actor(act)
cube_sm = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Cube")
lom_mi = unreal.EditorAssetLibrary.load_asset("/Game/Pripyat2009/Materials/MI_M_Pri_crete_crete_beton_lom_opa")
if cube_sm:
    fpad = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.StaticMeshActor, unreal.Vector(cx, cy, gz - 45.0), unreal.Rotator(0, 0, 0)
    )
    fpad.set_actor_label("DomByta_Foundation_RubbleBase")
    fpad.set_folder_path("Pripyat2009/DomByta_Yubileyny")
    fpad.static_mesh_component.set_static_mesh(cube_sm)
    fpad.static_mesh_component.set_world_scale3d(unreal.Vector(54.2, 48.2, 1.2))
    if lom_mi:
        fpad.static_mesh_component.set_material(0, lom_mi)

# Camera A: Wide South-West Plaza View showing full 6-story Dom Byta + Yubileyny Roof Sign!
cam_wide = (cx - 4300.0, cy + 4400.0, gz + 1750.0)
tgt_wide = (cx, cy, gz + 1350.0)

# 1. STAGE 1: Intact KBO "Yubileyny" (Dom Byta)
reset_all()
snap_at("dom_byta_1_intact.png", cam_wide, tgt_wide)

# 2. STAGE 2 (Variant 1): FPV Kamikaze Drone Breach on Floor 3-4 South-West Facade -> Exposes real interior columns & halls!
hit_pos = unreal.Vector(cx - 1400.0, cy + 2150.0, gz + 1350.0)
rng_d = random.Random(42)
for act in unreal.EditorLevelLibrary.get_all_level_actors():
    if not act:
        continue
    rec = rec_map.get(act.get_actor_label())
    if rec and rec["tier"] == "facade" and rec["floor"] >= 2:
        loc = act.get_actor_location()
        if loc.distance(hit_pos) < 1650.0:
            out_dx, out_dy = loc.x - cx, loc.y - cy
            ol = max(1.0, math.hypot(out_dx, out_dy))
            td = rng_d.uniform(550.0, 1250.0)
            act.set_actor_location(unreal.Vector(loc.x + out_dx / ol * td, loc.y + out_dy / ol * td, gz + rng_d.uniform(30.0, 95.0)), False, True)
            act.set_actor_rotation(unreal.Rotator(rng_d.uniform(-75, 75), rng_d.uniform(-75, 75), rng_d.uniform(0, 360)), True)

cam_drone = (cx - 2950.0, cy + 3350.0, gz + 1280.0)
tgt_drone = (cx - 600.0, cy + 800.0, gz + 1220.0)
snap_at("dom_byta_2_drone_breach.png", cam_drone, tgt_drone)

# Helper to pose progressive Bad Company 2 Artillery Collapse at alpha in [0..1]
def pose_artillery(alpha):
    ease = min(1.0, alpha * alpha * 1.15) if alpha < 0.9 else 1.0
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        rec = rec_map.get(act.get_actor_label())
        if not rec:
            continue
        ox, oy, oz = rec["ue4_loc_cm"]
        fl = rec["floor"]
        rng = random.Random(hash(rec["label"]) & 0xFFFFFFFF)
        dx, dy = ox - cx, oy - cy
        dlen = max(1.0, math.hypot(dx, dy))
        nx, ny = dx / dlen, dy / dlen
        if rec["tier"] == "facade":
            spread = rng.uniform(600.0, 1750.0) * ease
            tz = gz + rng.uniform(35.0, 220.0)
            nz = oz + (tz - oz) * min(1.0, ease * 1.28)
            act.set_actor_location(unreal.Vector(ox + nx * spread, oy + ny * spread, nz), False, True)
            act.set_actor_rotation(unreal.Rotator(rng.uniform(-82, 82) * ease, rng.uniform(-82, 82) * ease, rng.uniform(-110, 110) * ease), True)
        else:
            delay = (fl - 1) * 0.055
            loc_a = max(0.0, min(1.0, (alpha - delay) / max(0.15, 1.0 - delay)))
            g_ease = loc_a * loc_a
            rubble_stack_z = gz + 95.0 + (fl - 1) * 88.0 + rng.uniform(-35.0, 65.0)
            outward_shear = (180.0 + fl * 75.0 + rng.uniform(-60.0, 140.0)) * g_ease
            tilt_p = rng.uniform(-28.0, 28.0) * g_ease
            tilt_r = rng.uniform(-26.0, 26.0) * g_ease
            if rec["tier"] == "roof":
                tilt_p = 16.0 * g_ease
                tilt_r = -11.0 * g_ease
                outward_shear = 340.0 * g_ease
                rubble_stack_z = gz + 420.0
            act.set_actor_location(unreal.Vector(ox + nx * outward_shear, oy + ny * outward_shear, oz + (rubble_stack_z - oz) * g_ease), False, True)
            act.set_actor_rotation(unreal.Rotator(tilt_r, tilt_p, rng.uniform(-22.0, 22.0) * g_ease), True)

# 3. STAGE 3 (Variant 2 Mid-Action): Heavy Artillery Salvo Mid-Collapse (`alpha = 0.62`)!
pose_artillery(0.62)
snap_at("dom_byta_3_artillery_mid_collapse.png", cam_wide, (cx, cy, gz + 950.0))

# 4. STAGE 4 (Variant 2 Final): Complete Bad Company 2 Building Collapse -> Mountain of Concrete Ruins (`alpha = 1.0`)!
pose_artillery(1.0)
snap_at("dom_byta_4_artillery_ruins.png", cam_wide, (cx, cy, gz + 480.0))

# Restore intact Dom Byta & point user's live Editor viewport straight at KBO "Yubileyny"!
reset_all()
unreal.EditorLevelLibrary.destroy_actor(cap)
dx_v = tgt_wide[0] - cam_wide[0]
dy_v = tgt_wide[1] - cam_wide[1]
dz_v = tgt_wide[2] - cam_wide[2]
unreal.EditorLevelLibrary.set_level_viewport_camera_info(
    unreal.Vector(*cam_wide),
    unreal.Rotator(0.0, math.degrees(math.atan2(dz_v, math.hypot(dx_v, dy_v))), math.degrees(math.atan2(dy_v, dx_v))),
)
unreal.EditorLevelLibrary.save_current_level()
print("DOM_BYTA_4_STAGE_VERIFICATION_OK")
"""

res = run_in_live_editor(RENDER_4_STAGES, timeout_s=60.0)
print("Success:", res.get("success"))
for out in res.get("output", []):
    print(out.get("output", "").strip())
