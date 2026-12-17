
import unreal
rt = _DEF_RT
eng = _PRI_ENG
arty = rt.fps_player.recon_drone.arty

# Test 2A: Corner wrap-around hit on res_93
bc93 = eng.all_coords["res_93"]["building_center_ue4_cm"]
cx93, cy93, gz93 = bc93[0] + rt.sx, bc93[1] + rt.sy, bc93[2] + rt.sz
obb93 = rt.arch_breach.make_six_apartment_breach(None, (cx93 + 1280.0, cy93 - 1280.0, gz93 + 6.5 * 310.0), (0.7, -0.7, 0.0))
print(f"TEST2A_RES93_CORNER ok={bool(obb93)} is_corner={obb93.get('is_corner') if obb93 else None}", flush=True)
assert obb93 and obb93["is_corner"]

# Test 2B: Wide building res_85 (`P9_88`), front row (+Y) destroyed up to central hallway, back row (-Y) preserved
bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz
_W_FRONT, _W_BACK = [], []
for bx_o in (-520.0, 0.0, 520.0):
    for fl in (4, 5, 6):
        it_f = {
            "id": f"TEST_85_F_{len(_W_FRONT)}", "train_cls": "soldier", "surface": "window",
            "x": cx85 + bx_o, "y": cy85 + 520.0, "z": gz85 + fl * 320.0 + 30.0,
            "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85",
        }
        it_b = {
            "id": f"TEST_85_B_{len(_W_BACK)}", "train_cls": "soldier", "surface": "window",
            "x": cx85 + bx_o, "y": cy85 - 520.0, "z": gz85 + fl * 320.0 + 30.0,
            "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85",
        }
        rt.p6_placements.append(it_f)
        rt.p6_placements.append(it_b)
        _W_FRONT.append(it_f)
        _W_BACK.append(it_b)

imp85 = (cx85 + 150.0, cy85 + 880.0, gz85 + 5.5 * 320.0)
sh85 = {
    "mission_id": None, "act": None, "start_xyz": (cx85, cy85 + 10000.0, gz85 + 8000.0),
    "imp_xyz": imp85, "norm_xyz": (0.0, 1.0, 0.05), "tgt_aim_xyz": imp85, "hit_tup": None,
    "fire_delay": 0.0, "t": 1.0, "dur": 1.0, "shot_played": True, "whistle_played": True,
}
arty._detonate_shell(sh85)
print("TEST2B_FIRED=1", flush=True)
