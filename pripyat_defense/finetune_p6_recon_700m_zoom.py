# -*- coding: utf-8 -*-
"""
700m 10x Standoff Capture & YOLOv8 Fine-Tuning (`finetune_p6_recon_700m_zoom.py`, Host Python 3.13):
  1. Reclaims disk space by deleting stale raw folder `_pripyat_p6_recon_raw` and backs up
     Stage-1 weights (`best.pt` -> `best_stage1_backup.pt`).
  2. Launches UE 4.27 PIE (`sandbox_p6_mode=True, fps_mode=True`), fast-forwards Stage-2 infantry
     dispersal, and captures 240 Day + 120 Thermal 1280x720 frames via `SceneCapture2D` in
     batches of 45 from the 680-708 m Southern standoff arc (85% at 7.5x-10.0x zoom, 15% at
     4.2x-6.5x zoom). Uses union 3D bounds (`item["act"]` + `item["turret_act"]`) + occlusion traces,
     immediately converts PNG -> JPEG q=93 (applying `BGR2GRAY -> GRAY2BGR` on thermal frames)
     and deletes temporary PNGs after every batch.
  3. Cleanly shuts down `UE4Editor.exe` (`UE4_PROCS == 0`) to free GTX 1650 VRAM.
  4. Merges `s700_*` full frames (640x360) AND `s700c_*` native unresized 640x360 center crops
     into `D:\\drone_ai_demos\\datasets\\pripyat_p6_recon_v1` while preserving existing close/manual
     samples (`man_*`, `prev_*`, `p6s_*`).
  5. Fine-tunes `pripyat_p6_recon_v1/weights/best.pt` for 24 epochs on CUDA and saves visual
     validation predictions (`p6_700m_10x_val_predictions.png`).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import List, Tuple

import cv2
import numpy as np
import torch
import ultralytics

ROOT_DIR = Path(r"c:\Users\123\Desktop\Наталья проф")
DEF_DIR = ROOT_DIR / "pripyat_defense"
SIM_DIR = ROOT_DIR / "airsim_sim"
ART_DIR = Path(r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864")
SCRATCH_DIR = ART_DIR / "scratch"

for _p in (str(DEF_DIR), str(SIM_DIR), str(SCRATCH_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import launch_defense as ld  # noqa: E402
import launch_fps_defense as lfd  # noqa: E402
import strike_pripyat_building as spb  # noqa: E402
import fps_ab_p6_infantry as ab  # noqa: E402
from p6_recon_capture import P6_STAGE1_CLASSES  # noqa: E402

DS_OUT_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_p6_recon_v1")
STALE_RAW_DIR = Path(r"D:\drone_ai_demos\datasets\_pripyat_p6_recon_raw")
TMP_RAW_DIR = Path(r"D:\drone_ai_demos\datasets\_pripyat_p6_700m_raw")

MODEL_RUN_DIR = Path(r"D:\drone_ai_demos\models\yolo\pripyat_p6_recon_v1")
BEST_PT = MODEL_RUN_DIR / "weights" / "best.pt"
BACKUP_PT = MODEL_RUN_DIR / "weights" / "best_stage1_backup.pt"
FT_NAME = "pripyat_p6_recon_v1_700m_ft"
FT_RUN_DIR = Path(r"D:\drone_ai_demos\models\yolo") / FT_NAME

VAL_PREDS_SCRATCH = SCRATCH_DIR / "p6_700m_10x_val_predictions.png"
VAL_PREDS_ART = ART_DIR / "p6_700m_10x_val_predictions.png"

RU_SHORT = {
    "highrise_9": "9-ET",
    "wide_building": "SHIR",
    "key_building": "KLYUCH",
    "soldier": "SOLD",
    "aa_system": "PVO",
    "pickup_aa": "PIKAP",
    "minigun": "MINIG",
    "stugna_p": "STUGN",
    "district_p6": "R6",
}


def _ue4_proc_count() -> int:
    ps = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "@(Get-Process UE4Editor -ErrorAction SilentlyContinue).Count"],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return int((ps.stdout or "0").strip() or "0")
    except Exception:
        return 0


def _shutdown_ue4_cleanly() -> int:
    try:
        ab._eval_short(
            "import unreal\n"
            "if '_DEF_RT' in globals() and _DEF_RT:\n"
            "    try:\n"
            "        if getattr(_DEF_RT, 'fps_player', None): _DEF_RT.fps_player.cleanup()\n"
            "    except Exception: pass\n"
            "    _DEF_RT = None\n"
            "unreal.EditorLevelLibrary.editor_end_play()\n"
        )
    except Exception:
        pass
    time.sleep(1.5)
    try:
        ab._eval_short("import unreal; unreal.SystemLibrary.quit_editor()\n")
    except Exception:
        pass
    time.sleep(6.0)
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Process UE4Editor -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"],
        check=False,
    )
    time.sleep(2.0)
    return _ue4_proc_count()


def _reclaim_disk_and_backup() -> None:
    for p in (STALE_RAW_DIR, TMP_RAW_DIR, FT_RUN_DIR):
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
    if BEST_PT.exists() and (not BACKUP_PT.exists()):
        shutil.copy2(BEST_PT, BACKUP_PT)
        print(f"BACKUP_STAGE1_WEIGHTS={BACKUP_PT}", flush=True)


def _exec_remote_file(tag: str, code: str) -> str:
    spb.SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
    fp = spb.SCRIPTS_TMP / f"_ft700_{tag}.py"
    fp.write_text(code, encoding="utf-8")
    r = spb._open_remote()
    try:
        res = r.run_command(
            f"with open('{fp.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())",
            unattended=True,
            exec_mode=spb.ue_remote.MODE_EXEC_FILE,
            raise_on_failure=True,
        )
        for o in res.get("output", []):
            if str(o.get("type", "")).lower() == "error":
                raise RuntimeError(f"UE4 Error ({tag}): {o.get('output')}")
        return "\n".join(str(o.get("output", "")).strip() for o in res.get("output", []) if o.get("output"))
    finally:
        try:
            r.stop()
        except Exception:
            pass
        try:
            fp.unlink()
        except Exception:
            pass


def capture_700m_frames(n_day: int, n_therm: int) -> List[dict]:
    TMP_RAW_DIR.mkdir(parents=True, exist_ok=True)
    spb.SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)

    pkg_rest = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Saved\Autosaves\PackageRestoreData.json")
    if pkg_rest.exists():
        try:
            pkg_rest.unlink()
        except Exception:
            pass

    lfd._kill_stale_hud_processes()
    p1 = spb.SCRIPTS_TMP / "_ft700_p1.py"
    p2 = spb.SCRIPTS_TMP / "_ft700_p2.py"
    p3 = spb.SCRIPTS_TMP / "_ft700_p3.py"
    p1.write_text(ld.PREP_DEFENSE_SIM, encoding="utf-8")
    p2.write_text(lfd.PREP_FPS_INIT, encoding="utf-8")
    p3.write_text(lfd.BOOT_FPS_RUNTIME, encoding="utf-8")
    lfd._boot_ue4_fps_session(p1, p2, p3)
    time.sleep(1.5)

    setup_code = r"""
import json, math, random, unreal
import p6_sandbox_setup as _p6s
import fpv_acro_physics as fpv_phys

w_sim = unreal.EditorLevelLibrary.get_pie_worlds(False)[0]
_DEF_RT.sandbox_p6_mode = True
_DEF_RT.stage2_seed = 20261214
_DEF_RT.reset_match()

fp = getattr(_DEF_RT, "fps_player", None)
rd = getattr(fp, "recon_drone", None) if fp else None
_NORTH_YAW = float(getattr(rd, "yaw", -90.0)) if rd else -90.0
if rd:
    rd.deployed = False
    rd.active = False

# Fast-forward Stage-2 infantry dispersal across rooftops/windows/AA mounts
for _ in range(140):
    try:
        _DEF_RT.infantry.tick(0.25)
        _DEF_RT.air_defense.tick(0.25)
    except Exception:
        pass

for _cv in (
    "r.VSync 0",
    "r.EarlyZPass 0",
    "r.EarlyZPassMovable 0",
    "sg.ShadowQuality 0",
    "r.Shadow.DistanceScale 0.0",
    "r.ViewDistanceScale 1.25",
    "r.StaticMeshLODDistanceScale 0.55",
):
    unreal.SystemLibrary.execute_console_command(w_sim, _cv)

_CAP_REC = _DEF_RT.sensor_recon
_RT_REC = unreal.RenderingLibrary.create_render_target2d(w_sim, 1280, 720, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
_PP_VOL = next((pv for pv in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.PostProcessVolume) if pv), None)
_PP_BACKUP = {}
if _PP_VOL:
    _pps0 = _PP_VOL.get_editor_property("settings")
    for _pr in (
        "override_color_saturation", "color_saturation",
        "override_color_contrast", "color_contrast",
        "override_color_gamma", "color_gamma",
        "override_scene_color_tint", "scene_color_tint",
        "override_auto_exposure_bias", "auto_exposure_bias",
        "override_vignette_intensity", "vignette_intensity",
    ):
        try:
            _PP_BACKUP[_pr] = _pps0.get_editor_property(_pr)
        except Exception:
            pass

_cm = _CAP_REC.capture_component2d
_cm.texture_target = _RT_REC
_cm.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
_cm.capture_every_frame = False
_cm.capture_on_movement = False
_cm.fov_angle = 78.0
if _PP_VOL:
    _cm.post_process_settings = _PP_VOL.get_editor_property("settings")
    _cm.post_process_blend_weight = 1.0

_WARM_MAT = unreal.load_asset("/Game/Pripyat2009/DefenseKit/M_Def_Tracer_Warm")
if _WARM_MAT and (not _WARM_MAT.get_editor_property("used_with_skeletal_mesh")):
    _WARM_MAT.set_editor_property("used_with_skeletal_mesh", True)

_CLS_MAP = {
    "highrise_9": 0, "wide_building": 1, "key_building": 2,
    "soldier": 3, "aa_system": 4, "pickup_aa": 5, "minigun": 6, "stugna_p": 7, "district_p6": 8,
}
_SX, _SY, _SZ = float(_DEF_RT.sx), float(_DEF_RT.sy), float(_DEF_RT.sz)
with open(r"c:\Users\123\Desktop\Наталья проф\pripyat_defense\pripyat_districts.json", "r", encoding="utf-8") as _f:
    _DIST_DATA = json.load(_f)
_P6_DIST = next(d for d in _DIST_DATA["districts"] if d["id"] == "D6_south_market")
_KEY_SET = {str(r[0]) for r in _p6s.P6_KEY_LANDMARKS}
_ALL_C = getattr(_DEF_RT.destr_eng, "all_coords", {}) or {}

_CAP_BLDGS = []
for _bk in _P6_DIST["buildings"]:
    _bi = _ALL_C.get(_bk)
    if not _bi:
        continue
    _acts = _bi.get("actors") or []
    _xs = [float(a["ue4_loc_cm"][0]) + _SX for a in _acts if a.get("ue4_loc_cm")]
    _ys = [float(a["ue4_loc_cm"][1]) + _SY for a in _acts if a.get("ue4_loc_cm")]
    _cx, _cy, _gz_b = [float(v) for v in _bi["building_center_ue4_cm"]]
    _rz = float(_DEF_RT.bldg_roof_z.get(_bk, _gz_b + 2400.0)) + _SZ
    _bz0 = float(_gz_b) + _SZ
    _bx0 = min(_xs) - 550.0 if _xs else (_cx + _SX - 1600.0)
    _bx1 = max(_xs) + 550.0 if _xs else (_cx + _SX + 1600.0)
    _by0 = min(_ys) - 550.0 if _ys else (_cy + _SY - 900.0)
    _by1 = max(_ys) + 550.0 if _ys else (_cy + _SY + 900.0)
    _bcls = 2 if (_bk in _KEY_SET) else (0 if (_rz - _bz0) >= 3400.0 else 1)
    _corners = [
        (_bx0, _by0, _bz0), (_bx1, _by0, _bz0), (_bx1, _by1, _bz0), (_bx0, _by1, _bz0),
        (_bx0, _by0, _rz),  (_bx1, _by0, _rz),  (_bx1, _by1, _rz),  (_bx0, _by1, _rz),
    ]
    _CAP_BLDGS.append({"key": _bk, "cls": _bcls, "center": (0.5*(_bx0+_bx1), 0.5*(_by0+_by1), 0.5*(_bz0+_rz)), "roof_z": _rz, "corners": _corners})

_P6_IGNORES = [a for a in getattr(_DEF_RT, "_drone_ignores", []) if a]
for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.Actor):
    if not a:
        continue
    ts = {str(t) for t in a.tags}
    nm = a.get_name()
    if (ts & {"P6Sandbox", "P6_SoldierSK", "DefPool", "DefFPS"}) or nm.startswith("Pripyat_Trees_") or nm.startswith("Pripyat_Grass_"):
        _P6_IGNORES.append(a)

_THERM_SAVED_MATS = []
def _apply_thermal(enable):
    if enable:
        th_p = {
            "override_color_saturation": True, "color_saturation": unreal.Vector4(0.0, 0.0, 0.0, 1.0),
            "override_color_contrast": True, "color_contrast": unreal.Vector4(1.24, 1.24, 1.24, 1.0),
            "override_color_gamma": True, "color_gamma": unreal.Vector4(0.95, 0.95, 0.95, 1.0),
            "override_scene_color_tint": True, "scene_color_tint": unreal.LinearColor(0.94, 0.98, 0.96, 1.0),
            "override_auto_exposure_bias": True, "auto_exposure_bias": 0.95,
            "override_vignette_intensity": True, "vignette_intensity": 0.35,
        }
        if _PP_VOL:
            pps = _PP_VOL.get_editor_property("settings")
            for k, v in th_p.items():
                try: pps.set_editor_property(k, v)
                except Exception: pass
            _CAP_REC.capture_component2d.post_process_settings = pps
            _CAP_REC.capture_component2d.post_process_blend_weight = 1.0
        if _WARM_MAT and (not _THERM_SAVED_MATS):
            seen = set()
            for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.Actor):
                if not a:
                    continue
                if not ({str(t) for t in a.tags} & {"P6Sandbox", "P6_SoldierSK"}):
                    continue
                for cmp_c in a.get_components_by_class(unreal.StaticMeshComponent):
                    if not cmp_c or cmp_c in seen: continue
                    seen.add(cmp_c)
                    for mi in range(int(cmp_c.get_num_materials())):
                        om = cmp_c.get_material(mi)
                        _THERM_SAVED_MATS.append((cmp_c, mi, om))
                        cmp_c.set_material(mi, _WARM_MAT)
                for cmp_s in a.get_components_by_class(unreal.SkeletalMeshComponent):
                    if not cmp_s or cmp_s in seen: continue
                    seen.add(cmp_s)
                    for mi in range(int(cmp_s.get_num_materials())):
                        om = cmp_s.get_material(mi)
                        _THERM_SAVED_MATS.append((cmp_s, mi, om))
                        cmp_s.set_material(mi, _WARM_MAT)
    else:
        for cmp_c, mi, om in _THERM_SAVED_MATS:
            try:
                if cmp_c and om: cmp_c.set_material(mi, om)
            except Exception: pass
        _THERM_SAVED_MATS.clear()
        if _PP_VOL and _PP_BACKUP:
            pps = _PP_VOL.get_editor_property("settings")
            for k, v in _PP_BACKUP.items():
                try: pps.set_editor_property(k, v)
                except Exception: pass
            _CAP_REC.capture_component2d.post_process_settings = pps

ASPECT = 16.0 / 9.0
BASE_HFOV = 78.0

def _hfov_vfov(zoom):
    th = math.tan(math.radians(0.5 * BASE_HFOV)) / max(1.0, float(zoom))
    return 2.0 * math.degrees(math.atan(th)), 2.0 * math.degrees(math.atan(th / ASPECT))

def _project_pt(pt, cpos, cf, cr, cu, vfov):
    rx, ry, rz = pt[0] - cpos[0], pt[1] - cpos[1], pt[2] - cpos[2]
    zf = rx * cf[0] + ry * cf[1] + rz * cf[2]
    if zf < 40.0:
        return None
    xr = rx * cr[0] + ry * cr[1] + rz * cr[2]
    yu = rx * cu[0] + ry * cu[1] + rz * cu[2]
    thv = math.tan(math.radians(0.5 * vfov))
    thh = thv * ASPECT
    return (0.5 + 0.5 * (xr / zf) / max(1e-5, thh), 0.5 - 0.5 * (yu / zf) / max(1e-5, thv), zf)

def _is_visible_92(cpos, tgt):
    dx, dy, dz = tgt[0] - cpos[0], tgt[1] - cpos[1], tgt[2] - cpos[2]
    if math.sqrt(dx * dx + dy * dy + dz * dz) < 100.0:
        return True
    en = (cpos[0] + dx * 0.92, cpos[1] + dy * 0.92, cpos[2] + dz * 0.92)
    hw = unreal.SystemLibrary.line_trace_single(
        w_sim, unreal.Vector(*cpos), unreal.Vector(*en),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False, _P6_IGNORES, unreal.DrawDebugTrace.NONE, True,
    )
    return hw is None

def _label_p6_frame(cpos, cf, cr, cu, vfov):
    boxes = []
    d_us, d_vs = [], []
    for be in _CAP_BLDGS:
        dist_b = math.sqrt((be["center"][0] - cpos[0])**2 + (be["center"][1] - cpos[1])**2 + (be["center"][2] - cpos[2])**2)
        if dist_b > 155000.0:
            continue
        us, vs = [], []
        for c3 in be["corners"]:
            pr = _project_pt(c3, cpos, cf, cr, cu, vfov)
            if pr is not None:
                us.append(pr[0]); vs.append(pr[1])
                d_us.append(pr[0]); d_vs.append(pr[1])
        if len(us) < 4:
            continue
        u1, v1 = max(0.01, min(0.99, min(us))), max(0.01, min(0.99, min(vs)))
        u2, v2 = max(0.01, min(0.99, max(us))), max(0.01, min(0.99, max(vs)))
        bw, bh = u2 - u1, v2 - v1
        if 0.035 <= bw <= 0.92 and 0.035 <= bh <= 0.92:
            if _is_visible_92(cpos, be["center"]) or _is_visible_92(cpos, (be["center"][0], be["center"][1], be["roof_z"])):
                boxes.append([be["cls"], round(0.5*(u1+u2), 5), round(0.5*(v1+v2), 5), round(bw, 5), round(bh, 5)])
    if len(d_us) >= 6:
        du1, dv1 = max(0.02, min(0.98, min(d_us))), max(0.02, min(0.98, min(d_vs)))
        du2, dv2 = max(0.02, min(0.98, max(d_us))), max(0.02, min(0.98, max(d_vs)))
        if 0.22 <= (du2 - du1) <= 0.95 and 0.22 <= (dv2 - dv1) <= 0.95:
            boxes.append([8, round(0.5*(du1+du2), 5), round(0.5*(dv1+dv2), 5), round(du2 - du1, 5), round(dv2 - dv1, 5)])

    for it in (getattr(_DEF_RT, "p6_placements", None) or []):
        if not it.get("alive", True):
            continue
        tcls = str(it.get("train_cls", ""))
        cid = _CLS_MAP.get(tcls)
        act = it.get("act")
        if cid is None or (not act):
            continue
        org, ext = act.get_actor_bounds(False)
        x0 = float(org.x) - max(35.0, float(ext.x))
        x1 = float(org.x) + max(35.0, float(ext.x))
        y0 = float(org.y) - max(35.0, float(ext.y))
        y1 = float(org.y) + max(35.0, float(ext.y))
        z0 = float(org.z) - max(45.0, float(ext.z))
        z1 = float(org.z) + max(45.0, float(ext.z))
        t_act = it.get("turret_act")
        if t_act:
            try:
                to, te = t_act.get_actor_bounds(False)
                x0 = min(x0, float(to.x) - max(25.0, float(te.x)))
                x1 = max(x1, float(to.x) + max(25.0, float(te.x)))
                y0 = min(y0, float(to.y) - max(25.0, float(te.y)))
                y1 = max(y1, float(to.y) + max(25.0, float(te.y)))
                z0 = min(z0, float(to.z) - max(25.0, float(te.z)))
                z1 = max(z1, float(to.z) + max(25.0, float(te.z)))
            except Exception:
                pass
        ox, oy, oz = 0.5*(x0+x1), 0.5*(y0+y1), 0.5*(z0+z1)
        ex, ey, ez = 0.5*(x1-x0), 0.5*(y1-y0), 0.5*(z1-z0)
        if math.sqrt((ox - cpos[0])**2 + (oy - cpos[1])**2 + (oz - cpos[2])**2) > 155000.0:
            continue
        pc = _project_pt((ox, oy, oz), cpos, cf, cr, cu, vfov)
        if pc is None or not (0.015 <= pc[0] <= 0.985 and 0.04 <= pc[1] <= 0.96):
            continue
        us, vs = [], []
        for cx3 in (x0, x1):
            for cy3 in (y0, y1):
                for cz3 in (z0, z1):
                    pr = _project_pt((cx3, cy3, cz3), cpos, cf, cr, cu, vfov)
                    if pr is not None:
                        us.append(pr[0]); vs.append(pr[1])
        if len(us) < 4:
            continue
        u1, v1 = max(0.005, min(0.995, min(us))), max(0.005, min(0.995, min(vs)))
        u2, v2 = max(0.005, min(0.995, max(us))), max(0.005, min(0.995, max(vs)))
        bw, bh = u2 - u1, v2 - v1
        if 0.005 <= bw <= 0.85 and 0.009 <= bh <= 0.85 and _is_visible_92(cpos, (ox, oy, oz + 0.15 * ez)):
            boxes.append([cid, round(0.5*(u1+u2), 5), round(0.5*(v1+v2), 5), round(bw, 5), round(bh, 5)])
    return boxes

_BY_CLS = {3: [], 4: [], 5: [], 6: [], 7: []}
for _it in (getattr(_DEF_RT, "p6_placements", None) or []):
    if not _it.get("alive", True):
        continue
    _cid = _CLS_MAP.get(str(_it.get("train_cls", "")))
    if _cid in _BY_CLS:
        _BY_CLS[_cid].append(_it)
_UNIT_CYCLE = [
    x
    for tup in zip(_BY_CLS[3] + _BY_CLS[4], _BY_CLS[4] * 2, _BY_CLS[5] * 3, _BY_CLS[6] * 2, _BY_CLS[7] * 2)
    for x in tup
]
if not _UNIT_CYCLE:
    _UNIT_CYCLE = [it for it in (_DEF_RT.p6_placements or []) if it.get("alive", True)]

_P6_GZ = float(_DEF_RT._fast_ground_z(-8960.0 + _SX, 25887.0 + _SY))
print(f"CAP_700M_READY north_yaw={_NORTH_YAW:.1f} units_cycle={len(_UNIT_CYCLE)} counts={{k:len(v) for k,v in _BY_CLS.items()}}")
"""
    print(_exec_remote_file("setup", setup_code), flush=True)

    total = int(n_day) + int(n_therm)
    batch_sz = 45
    records: List[dict] = []

    for st in range(0, total, batch_sz):
        en = min(total, st + batch_sz)
        b_meta_p = TMP_RAW_DIR / f"batch_{st:04d}.json"
        bcode = f"""
import json, math, random, unreal
import fpv_acro_physics as fpv_phys

w_sim = unreal.EditorLevelLibrary.get_pie_worlds(False)[0]
rng = random.Random(20261214 + {st})
north_rad = math.radians(_NORTH_YAW)
south_x, south_y = -math.cos(north_rad), -math.sin(north_rad)
b_recs = []

for idx in range({st}, {en}):
    is_therm = (idx >= {int(n_day)})
    if idx == {int(n_day)}:
        _apply_thermal(True)
    it = _UNIT_CYCLE[(idx * 3 + (idx // 5)) % len(_UNIT_CYCLE)]
    tx, ty, tz = float(it["x"]), float(it["y"]), float(it["z"]) + 90.0

    az_off = rng.uniform(math.radians(-38.0), math.radians(38.0))
    ca, sa = math.cos(az_off), math.sin(az_off)
    ux = south_x * ca - south_y * sa
    uy = south_x * sa + south_y * ca
    dist_cm = rng.uniform(68000.0, 70800.0)
    cx = tx + ux * dist_cm
    cy = ty + uy * dist_cm
    cz = max(_DEF_RT._fast_ground_z(cx, cy) + 7500.0, _P6_GZ + rng.uniform(7500.0, 14500.0))

    aim_x = tx + rng.uniform(-600.0, 600.0)
    aim_y = ty + rng.uniform(-600.0, 600.0)
    aim_z = tz + rng.uniform(-220.0, 260.0)
    dx, dy, dz = aim_x - cx, aim_y - cy, aim_z - cz
    cyaw = math.degrees(math.atan2(dy, dx)) + rng.uniform(-0.7, 0.7)
    cp = max(-22.0, min(-3.5, -math.degrees(math.atan2(-dz, max(1.0, math.hypot(dx, dy)))) + rng.uniform(-0.35, 0.35)))
    zoom_v = rng.choice([7.5, 8.2, 9.0, 9.5, 10.0, 10.0, 10.0]) if rng.random() < 0.85 else rng.choice([4.2, 5.5, 6.5])

    hfov, vfov = _hfov_vfov(zoom_v)
    _CAP_REC.capture_component2d.fov_angle = hfov
    cpos = (cx, cy, cz)
    cf, cr, cu = fpv_phys.basis_from_ue4_rpy(0.0, cp, cyaw)
    _CAP_REC.set_actor_location_and_rotation(unreal.Vector(*cpos), unreal.Rotator(0.0, cp, cyaw), False, True)
    _CAP_REC.capture_component2d.capture_scene()
    fn_png = f"s700_{{idx:04d}}.png"
    unreal.RenderingLibrary.export_render_target(w_sim, _RT_REC, {TMP_RAW_DIR.as_posix()!r}, fn_png)
    boxes = _label_p6_frame(cpos, cf, cr, cu, vfov)
    b_recs.append({{"idx": idx, "png": fn_png, "thermal": bool(is_therm), "zoom": round(zoom_v, 2), "boxes": boxes}})

with open({b_meta_p.as_posix()!r}, "w", encoding="utf-8") as _f:
    json.dump(b_recs, _f)
print(f"BATCH_CAPTURED={{len(b_recs)}} range=({st}..{en - 1})")
"""
        print(_exec_remote_file(f"b{st:04d}", bcode), flush=True)
        b_recs = json.loads(b_meta_p.read_text(encoding="utf-8"))
        b_meta_p.unlink(missing_ok=True)
        for rec in b_recs:
            png_p = TMP_RAW_DIR / rec["png"]
            if not png_p.exists():
                continue
            bgr = cv2.imread(str(png_p), cv2.IMREAD_COLOR)
            png_p.unlink(missing_ok=True)
            if bgr is None or bgr.size == 0:
                continue
            if (bgr.shape[1], bgr.shape[0]) != (1280, 720):
                bgr = cv2.resize(bgr, (1280, 720), interpolation=cv2.INTER_AREA)
            if rec["thermal"]:
                gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
            jpg_nm = f"s700_{int(rec['idx']):04d}.jpg"
            cv2.imwrite(str(TMP_RAW_DIR / jpg_nm), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 93])
            records.append({
                "idx": int(rec["idx"]),
                "jpg": jpg_nm,
                "thermal": bool(rec["thermal"]),
                "zoom": float(rec["zoom"]),
                "labels": rec["boxes"],
            })
        print(f"700M_CAPTURE_PROGRESS {en}/{total} saved_jpg={len(records)}", flush=True)

    _exec_remote_file("endcap", "_apply_thermal(False)\nprint('THERMAL_RESTORED=1')\n")
    (TMP_RAW_DIR / "meta_700m.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
    return records


def _remap_crop_labels(labels: list, crop_uv=(0.25, 0.25, 0.75, 0.75)) -> List[tuple]:
    cu0, cv0, cu1, cv1 = crop_uv
    cw = cu1 - cu0
    ch = cv1 - cv0
    out = []
    for cid, cx, cy, bw, bh in labels:
        x1, y1 = cx - 0.5 * bw, cy - 0.5 * bh
        x2, y2 = cx + 0.5 * bw, cy + 0.5 * bh
        ix1, iy1 = max(cu0, x1), max(cv0, y1)
        ix2, iy2 = min(cu1, x2), min(cv1, y2)
        if ix2 <= ix1 or iy2 <= iy1:
            continue
        area_orig = max(1e-7, bw * bh)
        frac = ((ix2 - ix1) * (iy2 - iy1)) / area_orig
        min_frac = 0.45 if cid >= 3 else 0.35
        if frac < min_frac:
            continue
        nu1 = max(0.0, min(1.0, (ix1 - cu0) / cw))
        nv1 = max(0.0, min(1.0, (iy1 - cv0) / ch))
        nu2 = max(0.0, min(1.0, (ix2 - cu0) / cw))
        nv2 = max(0.0, min(1.0, (iy2 - cv0) / ch))
        nw, nh = nu2 - nu1, nv2 - nv1
        if nw * 640.0 < 6.0 or nh * 360.0 < 6.0:
            continue
        out.append((int(cid), 0.5 * (nu1 + nu2), 0.5 * (nv1 + nv2), nw, nh))
    return out


def _fmt_yolo(rows: list) -> str:
    return "\n".join(f"{int(c)} {x:.6f} {y:.6f} {w:.6f} {h:.6f}" for c, x, y, w, h in rows) + ("\n" if rows else "")


def assemble_merged_dataset() -> Tuple[Path, List[Path]]:
    meta_p = TMP_RAW_DIR / "meta_700m.json"
    if not meta_p.exists():
        raise RuntimeError(f"Missing {meta_p}")
    records = json.loads(meta_p.read_text(encoding="utf-8"))

    # Remove only older s700_* / s700c_* files while preserving man_*, prev_*, p6s_*
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        d = DS_OUT_DIR / sub
        d.mkdir(parents=True, exist_ok=True)
        for old_p in d.glob("s700*.*"):
            old_p.unlink()

    val_700_crops: List[Path] = []
    n_tr_700 = 0
    n_va_700 = 0
    for r in records:
        jpg_p = TMP_RAW_DIR / r["jpg"]
        if not jpg_p.exists():
            continue
        bgr = cv2.imread(str(jpg_p), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        lbls = r.get("labels", [])
        if not lbls:
            continue

        split = "val" if (int(r["idx"]) % 6 == 0) else "train"
        stem_f = f"s700_{int(r['idx']):04d}"
        out_img_f = DS_OUT_DIR / "images" / split / f"{stem_f}.jpg"
        out_lbl_f = DS_OUT_DIR / "labels" / split / f"{stem_f}.txt"
        bgr_640 = cv2.resize(bgr, (640, 360), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out_img_f), bgr_640, [int(cv2.IMWRITE_JPEG_QUALITY), 93])
        out_lbl_f.write_text(_fmt_yolo(lbls), encoding="utf-8")

        crop_lbls = _remap_crop_labels(lbls)
        if crop_lbls:
            stem_c = f"s700c_{int(r['idx']):04d}"
            out_img_c = DS_OUT_DIR / "images" / split / f"{stem_c}.jpg"
            out_lbl_c = DS_OUT_DIR / "labels" / split / f"{stem_c}.txt"
            crop_bgr = np.ascontiguousarray(bgr[180:540, 320:960])
            cv2.imwrite(str(out_img_c), crop_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 93])
            out_lbl_c.write_text(_fmt_yolo(crop_lbls), encoding="utf-8")
            if split == "val" and any(c >= 3 for c, *_ in crop_lbls):
                val_700_crops.append(out_img_c)

        if split == "train":
            n_tr_700 += 1
        else:
            n_va_700 += 1

    shutil.rmtree(TMP_RAW_DIR, ignore_errors=True)

    yaml_p = DS_OUT_DIR / "data.yaml"
    yaml_lines = [
        f"path: {DS_OUT_DIR.as_posix()}",
        "train: images/train",
        "val: images/val",
        f"nc: {len(P6_STAGE1_CLASSES)}",
        "names:",
    ] + [f"  {i}: {nm}" for i, nm in enumerate(P6_STAGE1_CLASSES)]
    yaml_p.write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")

    tr_total = len(list((DS_OUT_DIR / "images/train").glob("*.jpg")))
    va_total = len(list((DS_OUT_DIR / "images/val").glob("*.jpg")))
    print(f"MERGED_DATASET train={tr_total} val={va_total} added_700m=(tr:{n_tr_700},va:{n_va_700})", flush=True)
    return yaml_p, val_700_crops


def _render_val_grid(mdl: ultralytics.YOLO, sample_imgs: List[Path]) -> None:
    if not sample_imgs:
        return
    day_s = [p for p in sample_imgs if int(p.stem.split("_")[1]) < 240]
    th_s = [p for p in sample_imgs if int(p.stem.split("_")[1]) >= 240]
    chosen = (day_s[:3] + th_s[:3]) if (day_s and th_s) else sample_imgs[:6]
    if len(chosen) < 6:
        for p in sample_imgs:
            if p not in chosen:
                chosen.append(p)
            if len(chosen) >= 6:
                break

    tiles = []
    for p in chosen[:6]:
        im = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if im is None:
            continue
        res = mdl.predict(im, imgsz=640, conf=0.21, iou=0.50, device=0 if torch.cuda.is_available() else "cpu", verbose=False)
        names = getattr(mdl, "names", {}) or {}
        if res and res[0].boxes is not None:
            for b in res[0].boxes:
                x1, y1, x2, y2 = [int(round(v)) for v in b.xyxy[0].tolist()]
                cid = int(b.cls[0])
                cf = float(b.conf[0])
                cnm = str(names.get(cid, str(cid)))
                col = (40, 230, 80) if cid >= 3 else (250, 175, 45)
                cv2.rectangle(im, (x1, y1), (x2, y2), col, 2)
                cv2.putText(im, f"{RU_SHORT.get(cnm, cnm)} {cf:.2f}", (x1, max(16, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.50, col, 2)
        tiles.append(cv2.resize(im, (640, 360)))
    if not tiles:
        return
    while len(tiles) % 2 != 0:
        tiles.append(np.zeros((360, 640, 3), dtype=np.uint8))
    rows = [np.hstack([tiles[k], tiles[k + 1]]) for k in range(0, len(tiles), 2)]
    sheet = np.vstack(rows)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(VAL_PREDS_SCRATCH), sheet)
    cv2.imwrite(str(VAL_PREDS_ART), sheet)
    print(f"VAL_PREDS_SAVED={VAL_PREDS_ART}", flush=True)


def run_finetune(yaml_p: Path, val_700_crops: List[Path], epochs: int) -> int:
    ue4_procs = _ue4_proc_count()
    if ue4_procs != 0:
        raise RuntimeError(f"Expected UE4_PROCS == 0 before CUDA training, got {ue4_procs}")

    src_weights = BEST_PT if BEST_PT.exists() else BACKUP_PT
    if not src_weights.exists():
        raise RuntimeError(f"Missing weights at {src_weights}")

    if FT_RUN_DIR.exists():
        shutil.rmtree(FT_RUN_DIR, ignore_errors=True)

    mdl = ultralytics.YOLO(str(src_weights))
    dev = 0 if torch.cuda.is_available() else "cpu"
    mdl.train(
        data=str(yaml_p),
        epochs=int(epochs),
        imgsz=640,
        batch=12,
        lr0=0.0025,
        lrf=0.08,
        mosaic=0.35,
        scale=0.35,
        mixup=0.0,
        device=dev,
        workers=2,
        project="D:/drone_ai_demos/models/yolo",
        name=FT_NAME,
        exist_ok=True,
        verbose=True,
    )
    ft_best = FT_RUN_DIR / "weights" / "best.pt"
    if not ft_best.exists():
        raise RuntimeError(f"Fine-tuned weights not produced: {ft_best}")
    shutil.copy2(ft_best, BEST_PT)
    shutil.rmtree(FT_RUN_DIR, ignore_errors=True)

    mdl_final = ultralytics.YOLO(str(BEST_PT))
    val_res = mdl_final.val(data=str(yaml_p), imgsz=640, batch=8, device=dev, verbose=False)
    map50 = float(getattr(val_res.box, "map50", 0.0))
    map5095 = float(getattr(val_res.box, "map", 0.0))
    _render_val_grid(mdl_final, val_700_crops)

    print(
        f"FINETUNE_700M_COMPLETE best_pt={BEST_PT} mAP50={map50:.4f} mAP50_95={map5095:.4f} UE4_PROCS={_ue4_proc_count()}",
        flush=True,
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Capture 680-700m 10x Day+Thermal frames and fine-tune pripyat_p6_recon_v1")
    ap.add_argument("--day", type=int, default=240)
    ap.add_argument("--therm", type=int, default=120)
    ap.add_argument("--epochs", type=int, default=24)
    ap.add_argument("--skip-capture", action="store_true")
    args = ap.parse_args()

    if not args.skip_capture:
        _reclaim_disk_and_backup()
        capture_700m_frames(n_day=args.day, n_therm=args.therm)
        ue4_cnt = _shutdown_ue4_cleanly()
        print(f"POST_CAPTURE_UE4_PROCS={ue4_cnt}", flush=True)

    yaml_p, val_crops = assemble_merged_dataset()
    return run_finetune(yaml_p, val_crops, epochs=args.epochs)


if __name__ == "__main__":
    raise SystemExit(main())
