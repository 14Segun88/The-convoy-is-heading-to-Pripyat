
import unreal
rt = _DEF_RT
eng = _PRI_ENG
bc93 = eng.all_coords["res_93"]["building_center_ue4_cm"]
cx93, cy93, gz93 = bc93[0] + rt.sx, bc93[1] + rt.sy, bc93[2] + rt.sz
obb93 = rt.arch_breach.make_six_apartment_breach(None, (cx93 + 1280.0, cy93 - 1280.0, gz93 + 6.5 * 310.0), (0.7, -0.7, 0.0))
print(f"TEST2A_RES93_CORNER ok={bool(obb93)} is_corner={obb93.get('is_corner') if obb93 else None}", flush=True)
assert obb93 and obb93["is_corner"]

_AIM_CAM((cx93 + 3550.0, cy93 - 3550.0, gz93 + 2450.0), (cx93 + 650.0, cy93 - 650.0, gz93 + 2015.0))
unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, 'C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/ue4_arty_6apt_02b_highrise_corner_6apt.png')
print("SNAP2B_REQ=1", flush=True)
