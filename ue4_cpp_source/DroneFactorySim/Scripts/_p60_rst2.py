
import sys, unreal
if 'C:/Users/123/Desktop/Наталья проф/airsim_sim' not in sys.path:
    sys.path.insert(0, 'C:/Users/123/Desktop/Наталья проф/airsim_sim')
import importlib, pripyat_60hz_core as _p60
importlib.reload(_p60)

if "_was_sim" in globals() and _was_sim:
    unreal.EditorLevelLibrary.set_level_viewport_camera_info(
        unreal.Vector(_sim_cam_loc.x - _sx, _sim_cam_loc.y - _sy, _sim_cam_loc.z - _sz),
        _sim_cam_rot,
    )

_p60.reset_all_actors_in_editor()
_PRI_ENG = None
print("PRIPYAT_ALL_48_RESET_OK=1")
