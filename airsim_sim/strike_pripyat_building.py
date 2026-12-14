# -*- coding: utf-8 -*-
r"""
Unified Native 60-Hz Pripyat Destruction Controller (`0.00 ms` PhysX, `0.00 ms` Translucent Overdraw,
Voronoi-Rebar Ballistics, Pyroclastic Blasts, and Wind-Advected Dispersing Smoke that rises & drifts off-map).
Supports 1 single strike OR 100 simultaneous strikes across all 48 Pripyat buildings!
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

UE4_PYTHON_DIR = Path(
    r"D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Plugins\Experimental\PythonScriptPlugin\Content\Python"
)
if str(UE4_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(UE4_PYTHON_DIR))

import remote_execution as ue_remote  # type: ignore

_orig_loads = json.loads
ue_remote._json.loads = lambda s, *a, **kw: _orig_loads(s, *a, **{k: v for k, v in kw.items() if k != "encoding"})

SCRIPTS_TMP = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Scripts")
AIRSIM_SIM_DIR = Path(__file__).resolve().parent.as_posix()

LANDMARK_BUILDINGS = [
    "dom_byta",
    "school",
    "detsad",
    "prometey",
    "kafe_pripyat",
    "poliklinika",
    "knigi",
    "svetlyachok",
    "univermag",
    "himchistka",
    "kbo",
    "berizka",
    "gastronom",
]

RESIDENTIAL_BUILDINGS = [
    "res_12", "res_14", "res_18_nw", "res_18_se", "res_20", "res_23", "res_26", "res_29",
    "res_42", "res_45", "res_46", "res_48", "res_50", "res_52", "res_62", "res_63",
    "res_66", "res_69_w", "res_69_e", "res_70", "res_72", "res_75", "res_76", "res_78",
    "res_81_w", "res_81_e", "res_82", "res_85", "res_90", "res_92_ns", "res_92_ew",
    "res_93", "res_94", "res_95", "res_100",
]

ALL_BUILDINGS = LANDMARK_BUILDINGS + RESIDENTIAL_BUILDINGS


PREP_60HZ_SIM = f"""
import sys, unreal
if {AIRSIM_SIM_DIR!r} not in sys.path:
    sys.path.insert(0, {AIRSIM_SIM_DIR!r})
import importlib, pripyat_60hz_core as _p60
importlib.reload(_p60)

if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
    try:
        unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
    except Exception:
        pass
    _PRI_TICK_HANDLE = None

_PRE_CAM_LOC, _PRE_CAM_ROT = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
_p60.init_60hz_pool_in_editor()

w_ed = unreal.EditorLevelLibrary.get_editor_world()
unreal.SystemLibrary.execute_console_command(w_ed, "t.MaxFPS 60")
unreal.EditorLevelLibrary.editor_play_simulate()
print("PREP_60HZ_SIM_OK=1")
"""


BOOT_60HZ_RUNTIME = f"""
import sys, unreal
if {AIRSIM_SIM_DIR!r} not in sys.path:
    sys.path.insert(0, {AIRSIM_SIM_DIR!r})
import pripyat_60hz_core as _p60

worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
if worlds:
    w_sim = worlds[0]
    if not globals().get("_STAT_FPS_ENABLED", False):
        unreal.SystemLibrary.execute_console_command(w_sim, "stat fps")
        _STAT_FPS_ENABLED = True
    _PRI_ENG = _p60.Pripyat60HzEngine(w_sim)
    if "_PRE_CAM_LOC" in globals():
        new_cam = unreal.Vector(_PRE_CAM_LOC.x + _PRI_ENG.sx, _PRE_CAM_LOC.y + _PRI_ENG.sy, _PRE_CAM_LOC.z + _PRI_ENG.sz)
        unreal.EditorLevelLibrary.set_level_viewport_camera_info(new_cam, _PRE_CAM_ROT)
    if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
        try:
            unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
        except Exception:
            pass
    _PRI_TICK_HANDLE = unreal.register_slate_post_tick_callback(_PRI_ENG.tick)
    print(f"BOOT_60HZ_ENGINE_OK=1 bldgs={{len(_PRI_ENG.all_coords)}} smoke_pool={{len(_PRI_ENG.pool_smoke)}} shard_pool={{len(_PRI_ENG.pool_shard)}}")
"""


DISPATCH_60HZ_STRIKE = r"""
import math, unreal

_CAM_OFFSETS = {
    "dom_byta":     ( 2350.0,  8200.0, 2450.0, 1250.0),
    "school":       (-6800.0,  6200.0, 3600.0,  650.0),
    "detsad":       ( 5800.0, -5200.0, 2600.0,  500.0),
    "prometey":     ( 1200.0,  6800.0, 2900.0,  650.0),
    "kafe_pripyat": (-6400.0,  1200.0, 2700.0,  550.0),
    "poliklinika":  (-6200.0,  6200.0, 4000.0,  850.0),
    "knigi":        (-3000.0,  5400.0, 2600.0,  550.0),
    "svetlyachok":  ( -800.0,  4800.0, 2100.0,  350.0),
    "univermag":    ( 4200.0,  3600.0, 2200.0,  380.0),
    "himchistka":   ( 4200.0, -4000.0, 2400.0,  450.0),
    "kbo":          ( -800.0, -4600.0, 2400.0,  450.0),
    "berizka":      (-4200.0, -3400.0, 2200.0,  380.0),
    "gastronom":    ( 4400.0, -2400.0, 2100.0,  380.0),
}

_cam_l, _cam_r = unreal.EditorLevelLibrary.get_level_viewport_camera_info()

if _TARGET_BLDG == "nearest_res":
    _lb = _PRI_ENG.last_res_breached
    if _REQ_MODE == "artillery" and _lb in _PRI_ENG.all_coords and len(_PRI_ENG.bldg_state[_lb]["collapsed_wings"]) < int(_PRI_ENG.all_coords[_lb].get("num_wings", 1)):
        _TARGET_BLDG = _lb
    else:
        _yr_c, _pr_c = math.radians(_cam_r.yaw), math.radians(_cam_r.pitch)
        _fxc, _fyc, _fzc = math.cos(_yr_c) * math.cos(_pr_c), math.sin(_yr_c) * math.cos(_pr_c), math.sin(_pr_c)
        _best_res, _best_sc = None, 1e18
        for _rk, _ri in _PRI_ENG.all_coords.items():
            if not _ri.get("is_residential"):
                continue
            _done_pen = 35000.0 if len(_PRI_ENG.bldg_state[_rk]["collapsed_wings"]) >= int(_ri.get("num_wings", 1)) else 0.0
            _rx = _ri["building_center_ue4_cm"][0] + _PRI_ENG.sx - _cam_l.x
            _ry = _ri["building_center_ue4_cm"][1] + _PRI_ENG.sy - _cam_l.y
            _rz = (_ri["building_center_ue4_cm"][2] + _PRI_ENG.sz + 1200.0) - _cam_l.z
            _tp = max(0.0, _rx * _fxc + _ry * _fyc + _rz * _fzc)
            _ppx, _ppy, _ppz = _rx - _fxc * _tp, _ry - _fyc * _tp, _rz - _fzc * _tp
            _perp = math.sqrt(_ppx * _ppx + _ppy * _ppy + _ppz * _ppz)
            _behind = 25000.0 if (_rx * _fxc + _ry * _fyc) < 0.0 else 0.0
            _sc = _perp + 0.28 * math.hypot(_rx, _ry) + _behind + _done_pen
            if _sc < _best_sc:
                _best_sc = _sc
                _best_res = _rk
        _TARGET_BLDG = _best_res or "res_29"

_bi = _PRI_ENG.all_coords[_TARGET_BLDG]
_bcx = _bi["building_center_ue4_cm"][0] + _PRI_ENG.sx
_bcy = _bi["building_center_ue4_cm"][1] + _PRI_ENG.sy
_bgz = _bi["building_center_ue4_cm"][2] + _PRI_ENG.sz

if _bi.get("is_residential") and _TARGET_BLDG not in _CAM_OFFSETS:
    _yaw_r = math.radians(float(_bi.get("yaw_ue4_deg", 0.0)))
    _nfx, _nfy = -math.sin(_yaw_r), math.cos(_yaw_r)
    _nw = int(_bi.get("num_wings", 1))
    _dist_f = 6200.0 if _nw == 1 else 6800.0
    _CAM_OFFSETS[_TARGET_BLDG] = (_nfx * _dist_f + _nfy * 1200.0, _nfy * _dist_f - _nfx * 1200.0, 3400.0 if _nw == 1 else 2600.0, 2100.0 if _nw == 1 else 1250.0)

if _FORCE_FRAME or math.hypot(_cam_l.x - _bcx, _cam_l.y - _bcy) > 16500.0:
    _ox_c, _oy_c, _oz_c, _aim_z = _CAM_OFFSETS.get(_TARGET_BLDG, (-5000.0, 5000.0, 2800.0, 500.0))
    _cam_l = unreal.Vector(_bcx + _ox_c, _bcy + _oy_c, _bgz + _oz_c)
    _dx, _dy, _dz = _bcx - _cam_l.x, _bcy - _cam_l.y, (_bgz + _aim_z) - _cam_l.z
    _cam_r = unreal.Rotator(0.0, math.degrees(math.atan2(_dz, math.hypot(_dx, _dy))), math.degrees(math.atan2(_dy, _dx)))
    unreal.EditorLevelLibrary.set_level_viewport_camera_info(_cam_l, _cam_r)

_msg = _HUD_BANNER or (f"{_bi.get('title', _TARGET_BLDG)} — {'FPV-дрон' if _REQ_MODE == 'drone' else 'Залп артиллерии'}")
unreal.SystemLibrary.print_string(_PRI_ENG.w_sim, _msg, True, False, unreal.LinearColor(1.0, 0.88, 0.25, 1.0), 6.0)

_PRI_ENG.enqueue_strike(_TARGET_BLDG, mode=_REQ_MODE, req_wing=_REQ_WING, delay_s=0.0, auto_reset_done=True)
print(f"ENQUEUED_60HZ bldg={_TARGET_BLDG} mode={_REQ_MODE}")
"""


RESET_60HZ_PRE = r"""
import unreal

if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
    try:
        unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
    except Exception:
        pass
    _PRI_TICK_HANDLE = None

_worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
_was_sim = bool(_worlds)
_sx, _sy, _sz = 0.0, 0.0, 0.0
_sim_cam_loc, _sim_cam_rot = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
if _was_sim:
    for _a in unreal.GameplayStatics.get_all_actors_of_class(_worlds[0], unreal.StaticMeshActor):
        if _a and _a.get_actor_label() == "Pripyat_City_S12":
            _l = _a.get_actor_location()
            _sx, _sy, _sz = _l.x, _l.y, _l.z
            break
    unreal.EditorLevelLibrary.editor_end_play()
"""


RESET_60HZ_POST = f"""
import sys, unreal
if {AIRSIM_SIM_DIR!r} not in sys.path:
    sys.path.insert(0, {AIRSIM_SIM_DIR!r})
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
"""


def _open_remote():
    cfg = ue_remote.RemoteExecutionConfig()
    cfg.multicast_group_endpoint = ("239.0.0.1", 6766)
    cfg.multicast_bind_address = "127.0.0.1"
    cfg.command_endpoint = ("127.0.0.1", 6776)
    remote = ue_remote.RemoteExecution(cfg)
    remote.start()
    deadline = time.time() + 10.0
    while time.time() < deadline and not remote.remote_nodes:
        time.sleep(0.2)
    if not remote.remote_nodes:
        remote.stop()
        raise RuntimeError(
            "Редактор UE4 не запущен! Сначала запустите start_airsim_editor.bat и дождитесь открытия карты Припяти."
        )
    remote.open_command_connection(remote.remote_nodes[0]["node_id"])
    return remote


def ensure_60hz_engine_ready(remote) -> None:
    SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
    p_prep = SCRIPTS_TMP / "_p60_prep.py"
    p_boot = SCRIPTS_TMP / "_p60_boot.py"
    p_rst1 = SCRIPTS_TMP / "_p60_rst1.py"
    p_rst2 = SCRIPTS_TMP / "_p60_rst2.py"

    chk = remote.run_command(
        "import unreal\n"
        "_ws = unreal.EditorLevelLibrary.get_pie_worlds(False)\n"
        "_ok = bool(_ws) and ('_PRI_ENG' in globals()) and (_PRI_ENG is not None) and (_PRI_ENG.w_sim == _ws[0])\n"
        "print(f'IS_SIM={bool(_ws)} ENG_OK={_ok}')\n",
        unattended=True,
        exec_mode=ue_remote.MODE_EXEC_FILE,
        raise_on_failure=False,
    )
    out_s = " ".join(o.get("output", "") for o in chk.get("output", []))
    is_sim = "IS_SIM=True" in out_s
    eng_ok = "ENG_OK=True" in out_s

    if is_sim and not eng_ok:
        p_rst1.write_text(RESET_60HZ_PRE, encoding="utf-8")
        p_rst2.write_text(RESET_60HZ_POST, encoding="utf-8")
        remote.run_command(f"with open('{p_rst1.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        time.sleep(1.1)
        remote.run_command(f"with open('{p_rst2.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        is_sim = False

    if not is_sim:
        p_prep.write_text(PREP_60HZ_SIM, encoding="utf-8")
        p_boot.write_text(BOOT_60HZ_RUNTIME, encoding="utf-8")
        remote.run_command(f"with open('{p_prep.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        time.sleep(1.25)
        rb = remote.run_command(f"with open('{p_boot.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        for o in rb.get("output", []):
            print(o.get("output", "").strip())


def _wait_strike_idle(remote, timeout_s: float = 12.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        time.sleep(0.25)
        r = remote.run_command(
            "print('BUSY=' + str(bool('_PRI_ENG' in globals() and _PRI_ENG and _PRI_ENG.is_busy_striking())))",
            unattended=True,
            exec_mode=ue_remote.MODE_EXEC_FILE,
            raise_on_failure=False,
        )
        txt = " ".join(o.get("output", "") for o in r.get("output", []))
        if "BUSY=False" in txt:
            break


def _dispatch(building: str, mode: str, wing: int = 0, force_frame: bool = False, hud_banner: str = "", wait: bool = True) -> None:
    remote = _open_remote()
    try:
        ensure_60hz_engine_ready(remote)
        p_disp = SCRIPTS_TMP / "_p60_disp.py"
        hdr = (
            f"_TARGET_BLDG = {building!r}\n"
            f"_REQ_MODE = {mode!r}\n"
            f"_REQ_WING = {wing!r}\n"
            f"_FORCE_FRAME = {bool(force_frame)!r}\n"
            f"_HUD_BANNER = {hud_banner!r}\n"
        )
        p_disp.write_text(hdr + DISPATCH_60HZ_STRIKE, encoding="utf-8")
        res = remote.run_command(f"with open('{p_disp.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        for o in res.get("output", []):
            print(o.get("output", "").strip())
        if wait:
            _wait_strike_idle(remote, timeout_s=10.0)
    finally:
        remote.stop()


def run_drone(building: str, wing: int = 0, force_frame: bool = False, hud_banner: str = "") -> None:
    _dispatch(building, "drone", wing=wing, force_frame=force_frame, hud_banner=hud_banner, wait=True)


def run_artillery(building: str, wing: int = 0, force_frame: bool = False, hud_banner: str = "") -> None:
    _dispatch(building, "artillery", wing=wing, force_frame=force_frame, hud_banner=hud_banner, wait=True)


def run_reset() -> None:
    SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
    p_rst1 = SCRIPTS_TMP / "_p60_rst1.py"
    p_rst2 = SCRIPTS_TMP / "_p60_rst2.py"
    p_rst1.write_text(RESET_60HZ_PRE, encoding="utf-8")
    p_rst2.write_text(RESET_60HZ_POST, encoding="utf-8")
    remote = _open_remote()
    try:
        remote.run_command(f"with open('{p_rst1.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        time.sleep(1.1)
        res = remote.run_command(f"with open('{p_rst2.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())", unattended=True, exec_mode=ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
        for o in res.get("output", []):
            print(o.get("output", "").strip())
    finally:
        remote.stop()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Native 60-Hz Pripyat Destruction Controller")
    ap.add_argument("--building", choices=ALL_BUILDINGS + ["nearest_res", "all"], default="all")
    ap.add_argument("--mode", choices=["drone", "artillery", "reset"], required=True)
    ap.add_argument("--wing", type=int, choices=[0, 1, 2], default=0)
    ap.add_argument("--force-frame", action="store_true")
    args = ap.parse_args()

    if args.mode == "reset":
        run_reset()
    elif args.building == "all":
        raise SystemExit("Specify --building <name|nearest_res> or use strike_100_simultaneous.py for mass strike.")
    elif args.mode == "drone":
        run_drone(args.building, args.wing, force_frame=args.force_frame)
    else:
        run_artillery(args.building, args.wing, force_frame=args.force_frame)
