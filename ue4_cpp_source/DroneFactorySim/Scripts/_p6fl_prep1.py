
import sys, unreal
for _p in ('C:/Users/123/Desktop/Наталья проф/pripyat_defense', 'C:/Users/123/Desktop/Наталья проф/airsim_sim'):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import importlib, defense_config as _dc, pripyat_60hz_core as _p60, drone_general_ai as _dg, fpv_acro_physics as _fpvp, pripyat_alife as _pal, recon_drone_player as _rdp, ue4_defense_runtime as _udr
importlib.reload(_dc)
importlib.reload(_p60)
importlib.reload(_dg)
importlib.reload(_fpvp)
importlib.reload(_pal)
importlib.reload(_rdp)
importlib.reload(_udr)

if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
    try:
        unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
    except Exception:
        pass
    _PRI_TICK_HANDLE = None

_ws = unreal.EditorLevelLibrary.get_pie_worlds(False)
if _ws:
    unreal.EditorLevelLibrary.editor_end_play()
