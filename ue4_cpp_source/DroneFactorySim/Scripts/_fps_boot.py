
import sys, unreal
for _p in ('C:/Users/123/Desktop/Наталья проф/pripyat_defense', 'C:/Users/123/Desktop/Наталья проф/airsim_sim'):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import ue4_defense_runtime as _udr

worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
if worlds:
    w_sim = worlds[0]
    _DEF_RT = _udr.PripyatDefenseRuntime(w_sim, fps_mode=True, sandbox_p6_mode=True)
    _PRI_ENG = _DEF_RT.destr_eng
    try:
        ep_cfg = unreal.get_default_object(unreal.EditorPerformanceSettings)
        if ep_cfg:
            ep_cfg.set_editor_property("throttle_cpu_when_not_foreground", False)
    except Exception:
        pass
    try:
        unreal.EditorLevelLibrary.select_nothing()
    except Exception:
        pass
    unreal.EditorLevelLibrary.editor_set_game_view(True)
    unreal.SystemLibrary.execute_console_command(w_sim, "stat fps")
    if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
        try:
            unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
        except Exception:
            pass
    _PRI_TICK_HANDLE = unreal.register_slate_post_tick_callback(_DEF_RT.tick)
    print("FPS_DEFENSE_RUNTIME_BOOTED_OK=1")
