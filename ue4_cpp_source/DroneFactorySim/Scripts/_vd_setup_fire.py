
import math, unreal
rt = globals().get("_DEF_RT")
eng = globals().get("_PRI_ENG")
w_sim = rt.w_sim
rd = rt.fps_player.recon_drone
fpv = rd.fpv

rt.fps_player.overview_mode = True
rt.fps_player.ensure_camera_pilot(False)
rt.fps_player._show_viewmodel(False)
unreal.SystemLibrary.execute_console_command(w_sim, "t.IdleWhenNotForeground 0")
unreal.SystemLibrary.execute_console_command(w_sim, "t.MaxFPS 120")

def _aim_cam(cam_xyz, tgt_xyz):
    dx, dy, dz = tgt_xyz[0] - cam_xyz[0], tgt_xyz[1] - cam_xyz[1], tgt_xyz[2] - cam_xyz[2]
    pitch = math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy))))
    yaw = math.degrees(math.atan2(dy, dx))
    unreal.EditorLevelLibrary.set_level_viewport_camera_info(unreal.Vector(*cam_xyz), unreal.Rotator(0.0, pitch, yaw))
    unreal.EditorLevelLibrary.editor_set_game_view(True)

_AIM_CAM = _aim_cam

bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz

# 3 test soldiers INSIDE the stepped L-zone:
#   S0: Bay 0, Floor 1 (Front row +Y)
#   S1: Bay 0, Floor 2 (Front row +Y)
#   S2: Bay 1 balcony, Floor 2 (Front row +Y)
# 3 control soldiers OUTSIDE the stepped L-zone:
#   C0: Bay 1, Floor 1 (directly under blown Floor 2 balcony! placed at interior/window edge > 8m from S0? wait bay 1 center is 5.5m away from bay 0! Wait: Floor 2 wall hit (imp_xyz) is at z=350, bay 0 (-4125) vs bay 1 Floor 1 (-3575, y=+480, z=20) -> d_m = hypot(5.5, 3.2) = 6.3m, let's verify wall LOS blocks frag while direct L-OBB keeps it outside!)
#   C1: Bay 0, Floor 3 (directly above Floor 2 -> Z=660)
#   C2: Bay 0 Back row across central hallway (-Y = -480, Floor 2)
_L_TARGETS = [
    {"id": "D_L_0", "train_cls": "soldier", "surface": "window", "x": cx85 - 4125.0, "y": cy85 + 520.0, "z": gz85 + 20.0, "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85"},
    {"id": "D_L_1", "train_cls": "soldier", "surface": "window", "x": cx85 - 4125.0, "y": cy85 + 520.0, "z": gz85 + 340.0, "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85"},
    {"id": "D_L_2", "train_cls": "soldier", "surface": "window", "x": cx85 - 3575.0, "y": cy85 + 830.0, "z": gz85 + 340.0, "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85"},
]
_L_CONTROLS = [
    {"id": "D_C_F1_UNDER_BALK", "train_cls": "soldier", "surface": "window", "x": cx85 - 3575.0, "y": cy85 + 420.0, "z": gz85 + 20.0, "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85"},
    {"id": "D_C_F3_ABOVE", "train_cls": "soldier", "surface": "window", "x": cx85 - 4125.0, "y": cy85 + 520.0, "z": gz85 + 660.0, "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85"},
    {"id": "D_C_BACK_ROW", "train_cls": "soldier", "surface": "window", "x": cx85 - 4125.0, "y": cy85 - 520.0, "z": gz85 + 340.0, "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85"},
]
rt.p6_placements.extend(_L_TARGETS + _L_CONTROLS)

# Frame the exact 3/4 gable-front corner unobstructed by trees, matching the user's screenshot!
_aim_cam((cx85 - 5350.0, cy85 + 2050.0, gz85 + 880.0), (cx85 - 3950.0, cy85 + 420.0, gz85 + 340.0))

from fpv_acro_physics import FpvAcroQuadState, Ue4ImuAcroGuidance
q_test = FpvAcroQuadState(cx85 - 4200.0, cy85 + 1400.0, gz85 + 480.0, yaw_deg=-90.0, pitch_deg=-10.0)
d_fake = {
    "id": 901, "slot_idx": None, "act": None, "quad": q_test, "guidance": Ue4ImuAcroGuidance(),
    "target_xyz": (cx85 - 4125.0, cy85 + 798.0, gz85 + 360.0), "target_item": _L_TARGETS[1],
    "cls": "soldier", "cls_ru": "Солдат", "surface": "window", "win_norm": (0.0, 1.0),
    "auto_homing": True, "aa_threat": False,
}
# Detonate with hit_tup=None (proves proximity-fused window strike also creates structural L-breach!)
fpv._detonate_fpv(d_fake, (cx85 - 4125.0, cy85 + 790.0, gz85 + 360.0), (0.0, 1.0, 0.0), None, shot_down=False)
print(f"FPV_CORNER_FIRED flips={len(rt.active_arty_flips)} shocks={len(eng.active_shocks)}", flush=True)
assert len(rt.active_arty_flips) >= 2
assert len(eng.active_shocks) == 0
