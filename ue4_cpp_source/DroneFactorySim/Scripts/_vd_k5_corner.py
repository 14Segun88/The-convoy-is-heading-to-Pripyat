
import unreal
rt = _DEF_RT
eng = _PRI_ENG
fpv = rt.fps_player.recon_drone.fpv
bc92 = eng.all_coords["res_92_ew"]["building_center_ue4_cm"]
cx92, cy92, gz92 = bc92[0] + rt.sx, bc92[1] + rt.sy, bc92[2] + rt.sz

from fpv_acro_physics import FpvAcroQuadState, Ue4ImuAcroGuidance
qk = FpvAcroQuadState(cx92 + 2050.0, cy92 + 1350.0, gz92 + 420.0, yaw_deg=-90.0, pitch_deg=-10.0)
dk = {
    "id": 903, "slot_idx": None, "act": None, "quad": qk, "guidance": Ue4ImuAcroGuidance(),
    "target_xyz": (cx92 + 1980.0, cy92 + 775.0, gz92 + 220.0), "target_item": None,
    "cls": "soldier", "cls_ru": "Солдат", "surface": "window", "win_norm": (0.0, 1.0),
    "auto_homing": True, "aa_threat": False,
}
fpv._detonate_fpv(dk, (cx92 + 1980.0, cy92 + 775.0, gz92 + 220.0), (0.0, 1.0, 0.0), None, shot_down=False)
_AIM_CAM((cx92 + 3750.0, cy92 + 2150.0, gz92 + 950.0), (cx92 + 1650.0, cy92 + 320.0, gz92 + 340.0))
print("K5_CORNER_FIRED=1", flush=True)
