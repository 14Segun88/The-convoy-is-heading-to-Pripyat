# -*- coding: utf-8 -*-
"""
1-Click Launcher (`start_pripyat_defense.bat`):
  1. Connects to running UE 4.27 Editor, calls `init_defense_pool_in_editor()`, enters `Simulate`,
     boots `PripyatDefenseRuntime` on the native 60-Hz Slate tick (preserving WASD + RMB camera flight!),
     and frames an elevated tactical overlook over Central Pripyat & the Pripyat River!
  2. Launches the `Stick War` style Tactical Commander & Manual Control HUD (`commander_hud.py`).
  3. On HUD close, cleans up Simulate back to intact Pripyat cleanly.
"""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEF_DIR = Path(__file__).resolve().parent
SIM_DIR = ROOT_DIR / "airsim_sim"
for p in (str(DEF_DIR), str(SIM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import strike_pripyat_building as spb
from commander_hud import CommanderHUD

PREP_DEFENSE_SIM = f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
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
"""

DEFENSE_GPU_CVARS = (
    "t.IdleWhenNotForeground 0",
    "t.MaxFPS 60",
    "r.VSync 0",
    "r.VSyncEditor 0",
    "sg.ShadowQuality 1",
    "sg.FoliageQuality 1",
    "sg.EffectsQuality 1",
    "sg.PostProcessQuality 1",
    "sg.AntiAliasingQuality 2",
    "r.MipMapLODBias 0",
    "r.SSR.Quality 0",
    "r.AmbientOcclusionLevels 0",
    "r.ContactShadows 0",
    "r.MotionBlurQuality 0",
    "r.DepthOfFieldQuality 0",
    "r.LightShaftQuality 0",
    "r.HZBOcclusion 1",
    "r.Shadow.CSM.MaxCascades 1",
    "r.Shadow.MaxCSMResolution 1024",
    "r.Shadow.DistanceScale 0.32",
    "r.ScreenPercentage 90",
)

RESTORE_EDITOR_CVARS = (
    "sg.ShadowQuality 3",
    "sg.FoliageQuality 3",
    "sg.EffectsQuality 3",
    "sg.PostProcessQuality 3",
    "r.MipMapLODBias -1",
    "r.SSR.Quality 3",
    "r.AmbientOcclusionLevels 3",
    "r.ContactShadows 1",
    "r.MotionBlurQuality 3",
    "r.DepthOfFieldQuality 2",
    "r.LightShaftQuality 1",
    "r.Shadow.CSM.MaxCascades 3",
    "r.Shadow.MaxCSMResolution 2048",
    "r.Shadow.DistanceScale 1.0",
    "r.ViewDistanceScale 1.0",
    "r.StaticMeshLODDistanceScale 1.0",
    "foliage.LODDistanceScale 1.0",
    "r.ScreenPercentage 100",
)

PREP_DEFENSE_INIT = f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import ue4_defense_runtime as _udr
_udr.init_defense_pool_in_editor()
w_ed = unreal.EditorLevelLibrary.get_editor_world()
w_ed.get_world_settings().set_editor_property("default_game_mode", unreal.GameModeBase)
for _cv in {DEFENSE_GPU_CVARS!r}:
    unreal.SystemLibrary.execute_console_command(w_ed, _cv)
unreal.EditorLevelLibrary.editor_play_simulate()
print("DEFENSE_SIM_STARTED_OK=1")
"""

BOOT_DEFENSE_RUNTIME = f"""
import math, sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import ue4_defense_runtime as _udr

worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
if worlds:
    w_sim = worlds[0]
    _DEF_RT = _udr.PripyatDefenseRuntime(w_sim)
    _PRI_ENG = _DEF_RT.destr_eng
    # Frame panoramic overview showing Central Pripyat, Pripyat River & Cafe Pripyat Pier!
    _pan_l = unreal.Vector(-25500.0 + _DEF_RT.sx, 31000.0 + _DEF_RT.sy, 15500.0 + _DEF_RT.sz)
    _dx, _dy, _dz = (3500.0 + _DEF_RT.sx) - _pan_l.x, (-4500.0 + _DEF_RT.sy) - _pan_l.y, (500.0 + _DEF_RT.sz) - _pan_l.z
    _pan_r = unreal.Rotator(roll=0.0, pitch=math.degrees(math.atan2(_dz, math.hypot(_dx, _dy))), yaw=math.degrees(math.atan2(_dy, _dx)))
    unreal.EditorLevelLibrary.set_level_viewport_camera_info(_pan_l, _pan_r)

    if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
        try:
            unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
        except Exception:
            pass
    _PRI_TICK_HANDLE = unreal.register_slate_post_tick_callback(_DEF_RT.tick)
    print("DEFENSE_RUNTIME_BOOTED_OK=1")
"""


def main() -> None:
    print("[ОБОРОНА ПРИПЯТИ] Подключение к открытому UE 4.27 Editor...", flush=True)
    spb.SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
    r = spb._open_remote()
    try:
        p1 = spb.SCRIPTS_TMP / "_def_prep1.py"
        p2 = spb.SCRIPTS_TMP / "_def_prep2.py"
        p3 = spb.SCRIPTS_TMP / "_def_boot.py"
        p1.write_text(PREP_DEFENSE_SIM, encoding="utf-8")
        p2.write_text(PREP_DEFENSE_INIT, encoding="utf-8")
        p3.write_text(BOOT_DEFENSE_RUNTIME, encoding="utf-8")

        r.run_command(f"with open('{p1.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        time.sleep(0.8)
        r.run_command(f"with open('{p2.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        for _ in range(15):
            time.sleep(0.5)
            pw_res = r.run_command(
                "len(__import__('unreal').EditorLevelLibrary.get_pie_worlds(False))",
                unattended=True, exec_mode=spb.ue_remote.MODE_EVAL_STATEMENT, raise_on_failure=False,
            )
            if str(pw_res.get("result", "")).strip() == "1":
                break
        rb = r.run_command(f"with open('{p3.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        for o in rb.get("output", []):
            print(o.get("output", "").strip(), flush=True)
    finally:
        r.stop()

    print("[ОБОРОНА ПРИПЯТИ] Запуск Тактического Командного HUD (Stick War Hybrid)...", flush=True)
    try:
        CommanderHUD().run()
    finally:
        print("[ОБОРОНА ПРИПЯТИ] Завершение сессии и возврат города в исходное состояние...", flush=True)
        try:
            r_c = spb._open_remote()
            try:
                r_c.run_command(
                    "if '_DEF_RT' in globals() and _DEF_RT:\n"
                    "    try:\n        _DEF_RT.cmd_sock.close()\n        _DEF_RT.hud_send_sock.close()\n        if getattr(_DEF_RT, 'coproc_sock', None): _DEF_RT.coproc_sock.close()\n    except Exception: pass\n"
                    "    _DEF_RT = None\n",
                    unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False,
                )
            finally:
                r_c.stop()
            spb.run_reset()
            time.sleep(0.8)
            r_g = spb._open_remote()
            try:
                r_g.run_command(
                    f"import unreal\n_we = unreal.EditorLevelLibrary.get_editor_world()\nif _we:\n    _we.get_world_settings().set_editor_property('default_game_mode', None)\n    for _cv in {RESTORE_EDITOR_CVARS!r}:\n        unreal.SystemLibrary.execute_console_command(_we, _cv)",
                    unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False,
                )
            finally:
                r_g.stop()
        except Exception:
            pass


if __name__ == "__main__":
    main()
