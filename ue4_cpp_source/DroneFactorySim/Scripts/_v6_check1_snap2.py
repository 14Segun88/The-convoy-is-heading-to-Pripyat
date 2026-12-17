
import unreal
rt = _DEF_RT
eng = _PRI_ENG
bc94 = eng.all_coords["res_94"]["building_center_ue4_cm"]
cx94, cy94, gz94 = bc94[0] + rt.sx, bc94[1] + rt.sy, bc94[2] + rt.sz

t1_dead = sum(1 for it in _T1_FRONT if not it["alive"])
print(f"TEST1_RES94 front_dead={t1_dead}/{len(_T1_FRONT)} back_alive={_T1_BACK['alive']} live_fps={rt.live_fps:.2f}", flush=True)
assert t1_dead == len(_T1_FRONT)
assert _T1_BACK["alive"]

_AIM_CAM((cx94 + 250.0, cy94 - 4150.0, gz94 + 2550.0), (cx94 + 420.0, cy94 - 850.0, gz94 + 2250.0))
unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, 'C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/ue4_arty_6apt_02_highrise_6apt_breach.png')
print("SNAP2_REQ=1", flush=True)
