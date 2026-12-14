# -*- coding: utf-8 -*-
"""
1-Click Launcher (`start_pripyat_fps_ak47.bat`) for Grounded First-Person Soldier + AK-47 Mode:
  1. Connects to running UE 4.27 Editor, clears any stale session, imports/verifies pools
     (`init_defense_pool_in_editor(fps_mode=True)`), hides the flying SpectatorPawn sphere,
     switches viewport to clean Game View + GTX 1650 optimized CVars, and boots
     `PripyatDefenseRuntime(..., fps_mode=True)`.
  2. Opens the click-through on-screen FPS HUD + `[Tab]` Commander Tablet (`FPSDefenseHUD`).
  3. On exit, restores Windows cursor visibility, viewport Game View, default CVars, and resets Pripyat.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEF_DIR = Path(__file__).resolve().parent
SIM_DIR = ROOT_DIR / "airsim_sim"
for p in (str(DEF_DIR), str(SIM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import strike_pripyat_building as spb
import launch_defense as ld
from fps_hud_overlay import FPSDefenseHUD

PREP_FPS_INIT = f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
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
for _cv in {ld.DEFENSE_GPU_CVARS!r}:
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
"""

BOOT_FPS_RUNTIME = f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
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
"""


def _kill_stale_hud_processes() -> None:
    """Terminates any previous launch_defense.py / launch_fps_defense.py process holding UDP ports."""
    own_pid = os.getpid()
    own_ppid = os.getppid()
    ps_cmd = (
        f"Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        f"Where-Object {{ $_.ProcessId -ne {own_pid} -and $_.ProcessId -ne {own_ppid} -and "
        f"($_.CommandLine -like '*launch_defense.py*' -or $_.CommandLine -like '*launch_fps_defense.py*') }} | "
        f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            timeout=6,
            check=False,
        )
    except Exception:
        pass


def _run_dry_check() -> None:
    """Non-destructive check for UE4 remote connection + FPSDefenseHUD overlay creation."""
    _kill_stale_hud_processes()
    r = spb._open_remote()
    try:
        res = r.run_command(
            "1+1",
            unattended=True,
            exec_mode=spb.ue_remote.MODE_EVAL_STATEMENT,
            raise_on_failure=True,
        )
        if str(res.get("result", "")).strip() != "2":
            raise RuntimeError(f"Unexpected UE4 remote eval output: {res!r}")
    finally:
        r.stop()

    hud = FPSDefenseHUD()
    try:
        hud.state["fps_player"] = {
            "hp": 100,
            "max_hp": 100,
            "armor": 50,
            "mag": 30,
            "mag_size": 30,
            "reserve": 180,
            "grenades": 3,
            "medkits": 2,
        }
        hud._apply_clickthrough()
        hud._sync_overlay_geometry()
        hud._draw_fps_hud(960, 540)
        hud.state["fps_player"]["drone_mode"] = True
        hud.state["fps_player"]["recon_drone"] = {
            "active": True,
            "deployed": True,
            "x": 24000,
            "y": -23000,
            "agl_m": 48.0,
            "yaw": 142.0,
            "pitch": -22.0,
            "speed_kmh": 68,
            "climb_mps": 3.4,
            "zoom": 3.2,
            "fov": 26.8,
            "thermal": True,
            "range_m": 185,
            "marked_label": "БТР-80",
            "yolo_override": {
                "ready": True,
                "model": "pripyat_recon_city_v1",
                "active_district": "Р4 ЦЕНТР/ДОМ БЫТА",
                "district_conf": 0.91,
                "ms": 11.2,
                "boxes": [
                    {"u1": 0.14, "v1": 0.18, "u2": 0.86, "v2": 0.88, "cls": "D4_center_dombyta", "label": "Р4 ЦЕНТР/ДОМ БЫТА", "conf": 0.91, "color": "#a855f7", "is_district": True},
                    {"u1": 0.48, "v1": 0.44, "u2": 0.54, "v2": 0.55, "cls": "soldier", "label": "БОЕЦ", "conf": 0.87, "color": "#fde047", "is_district": False},
                ],
            },
        }
        hud.state["fps_player"]["recon_drone"]["fpv"] = {
            "ammo": 7,
            "max_ammo": 8,
            "airborne": 1,
            "goggles_active": False,
            "lead_cls_ru": "Пикап ПВО",
            "lead_dist_m": 120,
            "kills": 1,
            "bda": "ПУСК FPV #1 -> Пикап ПВО (120 м)",
            "markers": [{"id": 1, "u": 0.52, "v": 0.48, "dist_m": 120, "aa_threat": False}],
        }
        hud._draw_fps_hud(960, 540)
        hud.state["fps_player"]["recon_drone"]["fpv"]["goggles_active"] = True
        hud.state["fps_player"]["recon_drone"]["fpv"]["goggles"] = {
            "id": 1,
            "cls": "pickup_aa",
            "cls_ru": "Пикап ПВО",
            "auto_homing": True,
            "speed_kmh": 84,
            "agl_m": 22.0,
            "dist_m": 65,
            "roll": -8.0,
            "pitch": -24.0,
            "batt_v": 16.1,
            "flight_s": 4.2,
            "signal_pct": 92,
            "static_level": 0.08,
            "aa_threat": True,
            "hit_flash": False,
        }
        hud._draw_fps_hud(960, 540)
    finally:
        try:
            if hasattr(hud, "recon_yolo"):
                hud.recon_yolo.stop()
            hud.recv_sock.close()
            hud.send_sock.close()
        except Exception:
            pass
        hud.root.destroy()
    print("FPS_BAT_DRY_RUN_OK=1", flush=True)


def _is_ue4_running() -> bool:
    try:
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq UE4Editor.exe", "/NH"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return "UE4Editor.exe" in (res.stdout or "")
    except Exception:
        return False


def _spawn_ue4_editor() -> None:
    print("[ОБОРОНА ПРИПЯТИ — БОЕЦ С АК-47] UE 4.27 Editor закрыт — автозапуск редактора и карты Припяти...", flush=True)
    prd = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Saved\Autosaves\PackageRestoreData.json")
    try:
        if prd.exists():
            prd.unlink()
    except Exception:
        pass
    ue4_exe = r"D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Binaries\Win64\UE4Editor.exe"
    uproj = r"D:\AirSim_UE4\Projects\DroneFactorySim\DroneFactorySim.uproject"
    env = os.environ.copy()
    env["UE_SDKS_ROOT"] = r"D:\AirSim_UE4\AutoSDK"
    env["UE-LocalDataCachePath"] = r"D:\AirSim_UE4\DerivedDataCache"
    env["UE-SharedDataCachePath"] = r"D:\AirSim_UE4\DerivedDataCache"
    subprocess.Popen([ue4_exe, uproj, "-nop4", "-nosplash", "-unattended"], env=env)


def _ensure_ue4_remote(timeout_s: float = 210.0):
    deadline = time.time() + timeout_s
    spawned = False
    while time.time() < deadline:
        if not _is_ue4_running() and not spawned:
            _spawn_ue4_editor()
            spawned = True
            time.sleep(3.0)
            continue
        r_try = None
        try:
            r_try = spb._open_remote()
            ev = r_try.run_command("1+1", unattended=True, exec_mode=spb.ue_remote.MODE_EVAL_STATEMENT, raise_on_failure=True)
            if str(ev.get("result", "")).strip() == "2":
                return r_try
            r_try.stop()
        except Exception:
            try:
                if r_try:
                    r_try.stop()
            except Exception:
                pass
        time.sleep(2.0)
    raise RuntimeError("UE 4.27 Editor не ответил по Remote Execution в отведённое время.")


def _boot_ue4_fps_session(p1: Path, p2: Path, p3: Path) -> None:
    r = _ensure_ue4_remote()
    booted = False
    try:
        r1 = r.run_command(f"with open('{p1.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        for o in r1.get("output", []):
            if str(o.get("type", "")).lower() == "error":
                print(o.get("output", "").strip(), flush=True)
        time.sleep(0.8)
        r2 = r.run_command(f"with open('{p2.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        for o in r2.get("output", []):
            if str(o.get("type", "")).lower() == "error":
                print(o.get("output", "").strip(), flush=True)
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
            txt = o.get("output", "").strip()
            if txt:
                print(txt, flush=True)
                if "FPS_DEFENSE_RUNTIME_BOOTED_OK=1" in txt:
                    booted = True
        if not booted:
            raise RuntimeError("UE4 PIE/FPS runtime did not report FPS_DEFENSE_RUNTIME_BOOTED_OK=1.")
    finally:
        try:
            r.stop()
        except Exception:
            pass


def main() -> None:
    if os.environ.get("PRIPYAT_FPS_DRY_RUN") == "1":
        _run_dry_check()
        return

    hud_only = ("--hud-only" in sys.argv) or (os.environ.get("PRIPYAT_FPS_HUD_ONLY") == "1")
    print("[ОБОРОНА ПРИПЯТИ — БОЕЦ С АК-47] Очистка старых HUD-процессов и подключение к UE 4.27 Editor...", flush=True)
    _kill_stale_hud_processes()
    time.sleep(0.35)
    if not (hud_only and _is_ue4_running()):
        spb.SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
        p1 = spb.SCRIPTS_TMP / "_fps_prep1.py"
        p2 = spb.SCRIPTS_TMP / "_fps_prep2.py"
        p3 = spb.SCRIPTS_TMP / "_fps_boot.py"
        p1.write_text(ld.PREP_DEFENSE_SIM, encoding="utf-8")
        p2.write_text(PREP_FPS_INIT, encoding="utf-8")
        p3.write_text(BOOT_FPS_RUNTIME, encoding="utf-8")

        for attempt in range(2):
            try:
                _boot_ue4_fps_session(p1, p2, p3)
                break
            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, OSError):
                if attempt == 0:
                    print("[ОБОРОНА ПРИПЯТИ — БОЕЦ С АК-47] Соединение с UE 4.27 прервано (редактор закрывался) — повторное подключение...", flush=True)
                    time.sleep(2.5)
                else:
                    raise

    print("[ОБОРОНА ПРИПЯТИ — БОЕЦ С АК-47] Кликните по окну UE4! ([Tab] освободить мышь)", flush=True)
    try:
        FPSDefenseHUD().run()
    finally:
        print("[ОБОРОНА ПРИПЯТИ — БОЕЦ С АК-47] Завершение сессии и возврат города...", flush=True)
        try:
            ctypes.windll.user32.ShowCursor(True)
        except Exception:
            pass
        try:
            r_c = spb._open_remote()
            try:
                r_c.run_command(
                    "if '_DEF_RT' in globals() and _DEF_RT:\n"
                    "    try:\n"
                    "        if getattr(_DEF_RT, 'match_logger', None): _DEF_RT.match_logger.flush_now(_DEF_RT, sync=True)\n"
                    "        if getattr(_DEF_RT, 'fps_player', None): _DEF_RT.fps_player.cleanup()\n"
                    "        _DEF_RT.cmd_sock.close()\n"
                    "        _DEF_RT.hud_send_sock.close()\n"
                    "        if getattr(_DEF_RT, 'coproc_sock', None): _DEF_RT.coproc_sock.close()\n"
                    "    except Exception: pass\n"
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
                    f"import sys, unreal\n"
                    f"if {DEF_DIR.as_posix()!r} not in sys.path:\n"
                    f"    sys.path.insert(0, {DEF_DIR.as_posix()!r})\n"
                    f"_we = unreal.EditorLevelLibrary.get_editor_world()\n"
                    f"if _we:\n"
                    f"    _we.get_world_settings().set_editor_property('default_game_mode', None)\n"
                    f"    unreal.EditorLevelLibrary.editor_set_game_view(False)\n"
                    f"    for _cv in {ld.RESTORE_EDITOR_CVARS!r}:\n"
                    f"        unreal.SystemLibrary.execute_console_command(_we, _cv)\n"
                    f"    for _act in unreal.EditorLevelLibrary.get_all_level_actors():\n"
                    f"        if _act and any(k in _act.get_name() for k in ('Destr_', 'Pripyat_TargetRoom', 'Target_BTR80', 'Abandoned_IZH2715')):\n"
                    f"            _act.set_actor_hidden_in_game(False)\n"
                    f"            _smc = getattr(_act, 'static_mesh_component', None)\n"
                    f"            if _smc: _smc.set_visibility(True, True)\n"
                    f"try:\n"
                    f"    import recon_drone_player as _rdp\n"
                    f"    _rdp.get_viewport_fov_driver().apply_fov(90.0, update_stored=True)\n"
                    f"except Exception:\n"
                    f"    pass\n",
                    unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False,
                )
            finally:
                r_g.stop()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
