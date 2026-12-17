
import unreal
rt = _DEF_RT
eng = _PRI_ENG
bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz

# Look straight through the -4400 cm gable hallway window down the open central corridor (`X = -4400..-2200`)
_AIM_CAM((cx85 - 4560.0, cy85, gz85 + 5 * 320.0 + 155.0), (cx85 - 2450.0, cy85 + 40.0, gz85 + 5 * 320.0 + 145.0))
unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, 'C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/ue4_arty_6apt_04_wide_corridor_one_row.png')
print("SNAP4_REQ=1", flush=True)
