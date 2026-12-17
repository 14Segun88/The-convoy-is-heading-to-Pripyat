
import unreal
rt = _DEF_RT
eng = _PRI_ENG
bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz
_AIM_CAM((cx85 - 4950.0, cy85 + 3650.0, gz85 + 1950.0), (cx85 - 2450.0, cy85 + 320.0, gz85 + 950.0))
unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, 'C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/ue4_fpv_wide_03_mid_facade_L_breach.png')
print("SNAP3_REQ=1", flush=True)
