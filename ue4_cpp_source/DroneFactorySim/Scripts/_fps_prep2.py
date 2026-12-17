
import sys, unreal
for _p in ('C:/Users/123/Desktop/Наталья проф/pripyat_defense', 'C:/Users/123/Desktop/Наталья проф/airsim_sim'):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import importlib, pripyat_60hz_core as _p60, bfbc2_wartapes_audio as _bwa, kill_feed_tracker as _kft, recon_artillery_fire_control as _rafc, recon_fpv_kamikaze as _rfpv, mothership_bot_ai as _mbai, recon_drone_player as _rdp, fps_player_ak47 as _fpa, ue4_import_p6_assets as _imp_p6, p6_sandbox_setup as _p6s, p6_infantry_ai as _p6inf, p6_air_defense as _p6ad, arch_breach as _ab, ue4_defense_runtime as _udr
importlib.reload(_p60)
importlib.reload(_bwa)
importlib.reload(_kft)
importlib.reload(_p6s)
importlib.reload(_p6inf)
importlib.reload(_p6ad)
importlib.reload(_ab)
importlib.reload(_rafc)
importlib.reload(_rfpv)
importlib.reload(_mbai)
importlib.reload(_rdp)
importlib.reload(_fpa)
importlib.reload(_imp_p6)
importlib.reload(_udr)
_udr.init_defense_pool_in_editor(fps_mode=True, sandbox_p6_mode=True)
w_ed = unreal.EditorLevelLibrary.get_editor_world()
w_ed.get_world_settings().set_editor_property("default_game_mode", unreal.GameModeBase)
for _cv in ('t.IdleWhenNotForeground 0', 't.MaxFPS 60', 'r.VSync 0', 'r.VSyncEditor 0', 'sg.ShadowQuality 1', 'sg.FoliageQuality 1', 'sg.EffectsQuality 1', 'sg.PostProcessQuality 1', 'sg.AntiAliasingQuality 2', 'r.MipMapLODBias 0', 'r.SSR.Quality 0', 'r.AmbientOcclusionLevels 0', 'r.ContactShadows 0', 'r.MotionBlurQuality 0', 'r.DepthOfFieldQuality 0', 'r.LightShaftQuality 0', 'r.HZBOcclusion 1', 'r.Shadow.CSM.MaxCascades 1', 'r.Shadow.MaxCSMResolution 1024', 'r.Shadow.DistanceScale 0.32', 'r.ScreenPercentage 90'):
    unreal.SystemLibrary.execute_console_command(w_ed, _cv)
try:
    ep_cfg = unreal.get_default_object(unreal.EditorPerformanceSettings)
    if ep_cfg:
        try:
            ep_cfg.set_editor_property("throttle_cpu_when_not_foreground", False)
        except Exception:
            pass
        try:
            ep_cfg.set_editor_property("use_less_cpu_when_in_background", False)
        except Exception:
            pass
except Exception:
    pass
try:
    unreal.EditorLevelLibrary.select_nothing()
except Exception:
    pass
unreal.EditorLevelLibrary.editor_set_game_view(True)
unreal.EditorLevelLibrary.editor_play_simulate()
print("FPS_DEFENSE_SIM_STARTED_OK=1")
