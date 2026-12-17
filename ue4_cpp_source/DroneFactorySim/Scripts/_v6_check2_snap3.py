
import unreal
rt = _DEF_RT
eng = _PRI_ENG
bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz

wf_dead = sum(1 for it in _W_FRONT if not it["alive"])
wb_alive = sum(1 for it in _W_BACK if it["alive"])
print(f"TEST2B_RES85 front_dead={wf_dead}/{len(_W_FRONT)} back_alive={wb_alive}/{len(_W_BACK)} real_fps={rt.live_fps:.2f}", flush=True)
assert wf_dead == len(_W_FRONT)
assert wb_alive == len(_W_BACK)

_AIM_CAM((cx85 - 3950.0, cy85 + 3350.0, gz85 + 2200.0), (cx85 - 3025.0, cy85 + 350.0, gz85 + 1720.0))
unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, 'C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/ue4_arty_6apt_03_wide_facade_6apt.png')
print("SNAP3_REQ=1", flush=True)
