
import unreal
rt = _DEF_RT
eng = _PRI_ENG
l_dead = sum(1 for it in _L_TARGETS if not it["alive"])
c_alive = [it["alive"] for it in _L_CONTROLS]
print(f"TEST_CORNER_L dead={l_dead}/{len(_L_TARGETS)} controls_alive={c_alive} apt_boxes={len(rt.arch_breach.apt_boxes)}", flush=True)
assert l_dead == len(_L_TARGETS), f"Expected all 3 L-zone soldiers destroyed, got {l_dead}"
assert all(c_alive), f"Expected all control soldiers outside L-zone to survive, got {c_alive}"

bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz
_AIM_CAM((cx85 - 5350.0, cy85 + 2050.0, gz85 + 880.0), (cx85 - 3950.0, cy85 + 420.0, gz85 + 340.0))
unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, 'C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/ue4_fpv_wide_02_corner_L_breach.png')
print("SNAP2_REQ=1", flush=True)
