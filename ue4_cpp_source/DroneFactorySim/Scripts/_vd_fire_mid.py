
import unreal
rt = _DEF_RT
eng = _PRI_ENG
fpv = rt.fps_player.recon_drone.fpv
bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz

from fpv_acro_physics import FpvAcroQuadState, Ue4ImuAcroGuidance
q2 = FpvAcroQuadState(cx85 - 1400.0, cy85 + 1400.0, gz85 + 1500.0, yaw_deg=-90.0, pitch_deg=-10.0)
d2 = {
    "id": 902, "slot_idx": None, "act": None, "quad": q2, "guidance": Ue4ImuAcroGuidance(),
    "target_xyz": (cx85 - 1375.0, cy85 + 798.0, gz85 + 1420.0), "target_item": None,
    "cls": "soldier", "cls_ru": "Солдат", "surface": "window", "win_norm": (0.0, 1.0),
    "auto_homing": True, "aa_threat": False,
}
fpv._detonate_fpv(d2, (cx85 - 1375.0, cy85 + 798.0, gz85 + 1420.0), (0.0, 1.0, 0.0), None, shot_down=False)
print(f"FPV_MID_FIRED total_apt_boxes={len(rt.arch_breach.apt_boxes)}", flush=True)
assert len(rt.arch_breach.apt_boxes) >= 4
