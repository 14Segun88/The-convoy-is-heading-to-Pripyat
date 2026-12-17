
import math, unreal
rt = globals().get("_DEF_RT")
eng = globals().get("_PRI_ENG")
w_sim = rt.w_sim
arty = rt.fps_player.recon_drone.arty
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

bc94 = eng.all_coords["res_94"]["building_center_ue4_cm"]
cx94, cy94, gz94 = bc94[0] + rt.sx, bc94[1] + rt.sy, bc94[2] + rt.sz

_T1_FRONT = []
for ix_o in (-200.0, 520.0):
    for fl in (6, 7, 8):
        it = {
            "id": f"TEST_94_F_{len(_T1_FRONT)}", "train_cls": "soldier", "surface": "window",
            "x": cx94 + ix_o, "y": cy94 - 1150.0, "z": gz94 + fl * 310.0 + 30.0,
            "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_94",
        }
        rt.p6_placements.append(it)
        _T1_FRONT.append(it)

_T1_BACK = {
    "id": "TEST_94_BACK", "train_cls": "soldier", "surface": "window",
    "x": cx94 + 200.0, "y": cy94 + 1200.0, "z": gz94 + 7 * 310.0 + 30.0,
    "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_94",
}
rt.p6_placements.append(_T1_BACK)

# Unobstructed street camera framing res_94 North face mid-burst
_aim_cam((cx94 + 250.0, cy94 - 3950.0, gz94 + 2500.0), (cx94 + 360.0, cy94 - 1100.0, gz94 + 2320.0))

imp94 = (cx94 + 320.0, cy94 - 1340.0, gz94 + 7.5 * 310.0)
sh94 = {
    "mission_id": None, "act": None, "start_xyz": (cx94, cy94 - 10000.0, gz94 + 8000.0),
    "imp_xyz": imp94, "norm_xyz": (0.0, -1.0, 0.05), "tgt_aim_xyz": imp94, "hit_tup": None,
    "fire_delay": 0.0, "t": 1.0, "dur": 1.0, "shot_played": True, "whistle_played": True,
}
arty._detonate_shell(sh94)
print(f"TEST1_FIRED flips={len(rt.active_arty_flips)} shocks={len(eng.active_shocks)}", flush=True)
assert len(rt.active_arty_flips) >= 2
assert len(eng.active_shocks) == 0
