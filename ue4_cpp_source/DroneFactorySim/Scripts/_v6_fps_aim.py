
import math, unreal
rt = _DEF_RT
eng = _PRI_ENG
bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz
_AIM_CAM((cx85 - 3950.0, cy85 + 3350.0, gz85 + 2200.0), (cx85 - 3025.0, cy85 + 350.0, gz85 + 1720.0))
