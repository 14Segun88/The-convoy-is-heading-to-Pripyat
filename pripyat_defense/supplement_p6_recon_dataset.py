# -*- coding: utf-8 -*-
r"""
Auto-Supplement & Stage-1 YOLOv8 Trainer for District P6 Recon Drone (`supplement_p6_recon_dataset.py`):
  1. Ingests all manually captured & labeled screenshots from `D:\drone_ai_demos\p6_recon_manual_batch1`
     (oversampling manual labeled frames 3x in `train` so your exact viewpoints dominate).
  2. Launches/attaches to UE 4.27 with District P6 garrison (`p6_sandbox_setup.py`), orbits all 17 P6 buildings
     (houses #1..#13 + 4 pink key landmarks) + roof/ground AA, pick-ups, Stugna-P, Miniguns, Soldiers at
     multi-altitude (24–140 m), multi-azimuth, zoom 1x–10x (Daytime TV + `[F]` FLIR Thermal).
  3. Computes LOS-verified 2D YOLO labels for all 9 Stage-1 classes:
       0: highrise_9, 1: wide_building, 2: key_building, 3: soldier,
       4: aa_system, 5: pickup_aa, 6: minigun, 7: stugna_p, 8: district_p6
  4. Closes `UE4Editor.exe` cleanly BEFORE CUDA training (GTX 1650 VRAM) and trains:
       `D:\drone_ai_demos\models\yolo\pripyat_p6_recon_v1\weights\best.pt`
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time
from typing import Dict, List, Tuple

import cv2
import numpy as np
import torch
import ultralytics

ROOT_DIR = Path(__file__).resolve().parent.parent
DEF_DIR = Path(__file__).resolve().parent
SIM_DIR = ROOT_DIR / "airsim_sim"
for p in (str(DEF_DIR), str(SIM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import launch_defense as ld
import launch_fps_defense as lfd
import strike_pripyat_building as spb
from p6_recon_capture import DEFAULT_MANUAL_DIR, P6_STAGE1_CLASSES

DISTRICTS_JSON = DEF_DIR / "pripyat_districts.json"
BASE_YOLO_PT = ROOT_DIR / "drone_ai" / "yolov8n.pt"
DS_OUT_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_p6_recon_v1")
RAW_CAP_DIR = Path(r"D:\drone_ai_demos\datasets\_pripyat_p6_recon_raw")
OUT_MODEL_PROJECT = Path(r"D:\drone_ai_demos\models\yolo")
RUN_NAME = "pripyat_p6_recon_v1"

SCRATCH_DIR = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch"
)
ART_DIR = SCRATCH_DIR.parent
VAL_PREDS_PNG = SCRATCH_DIR / "p6_stage1_val_predictions.png"
VAL_PREDS_ART_PNG = ART_DIR / "p6_stage1_val_predictions.png"

P6_RU_SHORT = {
    "highrise_9": "9-ЭТАЖКА",
    "wide_building": "ШИРОКОЕ ЗДАНИЕ",
    "key_building": "КЛЮЧЕВОЕ ЗДАНИЕ",
    "soldier": "СОЛДАТ",
    "aa_system": "ПВО",
    "pickup_aa": "ПИКАП ПВО",
    "minigun": "МИНИГАН",
    "stugna_p": "СТУГНА-П",
    "district_p6": "РАЙОН Р6",
}


def _exec_remote(r, name: str, code: str) -> str:
    spb.SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
    p = spb.SCRIPTS_TMP / name
    p.write_text(code, encoding="utf-8")
    res = r.run_command(
        f"with open('{p.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())",
        unattended=True,
        exec_mode=spb.ue_remote.MODE_EXEC_FILE,
        raise_on_failure=True,
    )
    out = [str(o.get("output", "")).strip() for o in res.get("output", []) if str(o.get("output", "")).strip()]
    if not res.get("success", True):
        raise RuntimeError(f"UE4 script {name} failed: {res.get('result')}")
    return "\n".join(out)


def _shutdown_ue4_cleanly() -> int:
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Stop-Process -Name UE4Editor -Force -ErrorAction SilentlyContinue"],
        capture_output=True, timeout=10, check=False,
    )
    for _ in range(12):
        time.sleep(0.4)
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "@(Get-Process UE4Editor -ErrorAction SilentlyContinue).Count"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if int((res.stdout or "0").strip() or 0) == 0:
            return 0
    return 1


def _collect_manual_samples(manual_dir: Path) -> List[Tuple[Path, Path]]:
    pairs: List[Tuple[Path, Path]] = []
    if not manual_dir.exists():
        return pairs
    for img_p in sorted(manual_dir.glob("*.jpg")):
        low = img_p.name.lower()
        if low.startswith("contact_sheet") or low.startswith("_preview"):
            continue
        lbl_p = img_p.with_suffix(".txt")
        if lbl_p.exists():
            pairs.append((img_p, lbl_p))
    return pairs


def _write_data_yaml() -> Path:
    yp = DS_OUT_DIR / "data.yaml"
    lines = [
        f"path: {DS_OUT_DIR.as_posix()}",
        "train: images/train",
        "val: images/val",
        f"nc: {len(P6_STAGE1_CLASSES)}",
        "names:",
    ]
    for i, nm in enumerate(P6_STAGE1_CLASSES):
        lines.append(f"  {i}: {nm}")
    yp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return yp


def capture_p6_supplement(n_day: int = 300, n_therm: int = 160) -> int:
    for d in (RAW_CAP_DIR,):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    r = lfd._ensure_ue4_remote()
    try:
        _exec_remote(
            r,
            "_v_p6s_prep0.py",
            """
import unreal
if unreal.EditorLevelLibrary.get_pie_worlds(False):
    unreal.EditorLevelLibrary.editor_end_play()
""",
        )
        time.sleep(1.5)
        _exec_remote(r, "_v_p6s_prep1.py", ld.PREP_DEFENSE_SIM)
        time.sleep(0.8)
        _exec_remote(
            r,
            "_v_p6s_prep2.py",
            f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import ue4_defense_runtime as _udr
_udr.init_defense_pool_in_editor(fps_mode=False, sandbox_p6_mode=True)
w_ed = unreal.EditorLevelLibrary.get_editor_world()
w_ed.get_world_settings().set_editor_property("default_game_mode", unreal.GameModeBase)
for _cv in {ld.DEFENSE_GPU_CVARS!r}:
    unreal.SystemLibrary.execute_console_command(w_ed, _cv)
unreal.EditorLevelLibrary.editor_set_game_view(True)
unreal.EditorLevelLibrary.editor_play_simulate()
print("P6_SUPP_PIE_STARTED=1")
""",
        )
        for _ in range(25):
            time.sleep(0.4)
            pw = r.run_command(
                "len(__import__('unreal').EditorLevelLibrary.get_pie_worlds(False))",
                unattended=True, exec_mode=spb.ue_remote.MODE_EVAL_STATEMENT, raise_on_failure=False,
            )
            if str(pw.get("result", "")).strip() == "1":
                break

        setup_code = f"""
import json, math, random, sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import ue4_defense_runtime as _udr

w_sim = unreal.EditorLevelLibrary.get_pie_worlds(False)[0]
for _gn in ("_P6S_RT", "_DEF_RT"):
    _old = globals().get(_gn)
    if _old is not None:
        for _sn in ("cmd_sock", "hud_send_sock", "coproc_sock"):
            _sk = getattr(_old, _sn, None)
            if _sk:
                try: _sk.close()
                except Exception: pass
        globals()[_gn] = None

_P6S_RT = _udr.PripyatDefenseRuntime(w_sim, cmd_port=17892, hud_port=17893, fps_mode=False, sandbox_p6_mode=True)
_P6S_RT.apply_time_of_day("DAY", instant=True)
for _cv_s in ("r.ViewDistanceScale 2.40", "r.StaticMeshLODDistanceScale 0.50", "r.ScreenPercentage 100"):
    unreal.SystemLibrary.execute_console_command(w_sim, _cv_s)

with open({DISTRICTS_JSON.as_posix()!r}, "r", encoding="utf-8") as _df:
    _DIST_DATA = json.load(_df)

_P6_DIST = next(d for d in _DIST_DATA["districts"] if d["id"] == "D6_south_market")
_OTHER_DISTS = [d for d in _DIST_DATA["districts"] if d["id"] != "D6_south_market"]
_P6_BLDGS = []
_BLDG_CAT_CLS = {{"highrise_9": 0, "wide_building": 1, "landmark": 2}}
for bk in _P6_DIST["buildings"]:
    bm = _DIST_DATA["buildings"].get(bk)
    if not bm:
        continue
    cls_i = _BLDG_CAT_CLS.get(bm["category"], 1)
    cx, cy, _ = bm["center_ue4_cm"]
    bi_eng = _P6S_RT.destr_eng.all_coords.get(bk)
    gz_b = (float(bi_eng["building_center_ue4_cm"][2]) + _P6S_RT.sz) if bi_eng else (_P6S_RT._fast_ground_z(cx + _P6S_RT.sx, cy + _P6S_RT.sy))
    rz_b = (_P6S_RT.bldg_roof_z.get(bk, gz_b + 2800.0) + _P6S_RT.sz) if bi_eng else (gz_b + float(bm.get("height_m", 24.0)) * 100.0)
    c3 = []
    for poly in bm["wing_polys_ue4_cm"]:
        for px_u, py_u in poly:
            c3.append((px_u + _P6S_RT.sx, py_u + _P6S_RT.sy, gz_b))
            c3.append((px_u + _P6S_RT.sx, py_u + _P6S_RT.sy, rz_b))
    _P6_BLDGS.append({{"key": bk, "cls": cls_i, "center": (cx + _P6S_RT.sx, cy + _P6S_RT.sy, 0.5 * (gz_b + rz_b)), "roof_z": rz_b, "corners": c3}})

_KEY_BLDGS = [b for b in _P6_BLDGS if b["cls"] == 2]
_STRUCT_BLDGS = [b for b in _P6_BLDGS if b["cls"] in (0, 1)]

_TRAIN_CLS_MAP = {{"soldier": 3, "aa_system": 4, "pickup_aa": 5, "minigun": 6, "stugna_p": 7}}
_P6_ACT_UNITS = []
for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.Actor):
    if not a:
        continue
    ts = set(str(t) for t in a.tags)
    if "P6Sandbox" not in ts:
        continue
    if "P6_Soldier" in ts: _P6_ACT_UNITS.append((a, 3))
    elif "P6_BuildingAA" in ts: _P6_ACT_UNITS.append((a, 4))
    elif "P6_ToyotaAA" in ts: _P6_ACT_UNITS.append((a, 5))
    elif "P6_Vulcan" in ts: _P6_ACT_UNITS.append((a, 6))
    elif "P6_StugnaP" in ts: _P6_ACT_UNITS.append((a, 7))

_P6_ACT_UNITS = [(a, c) for a, c in _P6_ACT_UNITS if a.get_actor_location().z > -5000.0]
_UNITS_BY_CLS = {{3: [], 4: [], 5: [], 6: [], 7: []}}
for _a, _c in _P6_ACT_UNITS:
    _UNITS_BY_CLS[_c].append((_a, _c))
_UNIT_FOCUS_CYCLE = [
    item
    for pair_list in zip(
        _UNITS_BY_CLS[5] * 3,
        _UNITS_BY_CLS[4] * 2,
        _UNITS_BY_CLS[6] * 2,
        _UNITS_BY_CLS[7] * 2,
        _UNITS_BY_CLS[3],
    )
    for item in pair_list
] or _P6_ACT_UNITS

_CAP_REC = _P6S_RT.sensor_recon
_RT_REC = unreal.RenderingLibrary.create_render_target2d(w_sim, 960, 540, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
_PP_VOL = next((pv for pv in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.PostProcessVolume) if pv), None)
_PP_BACKUP = {{}}
if _PP_VOL:
    _pps0 = _PP_VOL.get_editor_property("settings")
    for _pr in ("override_color_saturation","color_saturation","override_color_contrast","color_contrast","override_color_gamma","color_gamma","override_scene_color_tint","scene_color_tint","override_auto_exposure_bias","auto_exposure_bias","override_vignette_intensity","vignette_intensity"):
        try: _PP_BACKUP[_pr] = _pps0.get_editor_property(_pr)
        except Exception: pass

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
_THERM_SAVED_MATS = []
_IGNORES = [a for a in _P6S_RT._drone_ignores if a] + [a for a, _ in _P6_ACT_UNITS]
_P6_META = []
print(f"P6_SUPP_READY bldgs={{len(_P6_BLDGS)}} units={{len(_P6_ACT_UNITS)}}")
"""
        print(_exec_remote(r, "_v_p6s_setup.py", setup_code), flush=True)

        helpers = r"""
import math, unreal
import fpv_acro_physics as fpv_phys

ASPECT = 16.0 / 9.0
BASE_HFOV = 78.0

def _hfov_vfov_for_zoom(zoom):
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

def _is_visible(cpos, tgt):
    dx, dy, dz = tgt[0] - cpos[0], tgt[1] - cpos[1], tgt[2] - cpos[2]
    if math.sqrt(dx * dx + dy * dy + dz * dz) < 80.0:
        return True
    en = (cpos[0] + dx * 0.90, cpos[1] + dy * 0.90, cpos[2] + dz * 0.90)
    hw = unreal.SystemLibrary.line_trace_single(
        w_sim, unreal.Vector(*cpos), unreal.Vector(*en),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False, _IGNORES, unreal.DrawDebugTrace.NONE, True,
    )
    return hw is None

def _label_p6_frame(cpos, cf, cr, cu, vfov, zoom):
    boxes = []
    # 1) Building boxes (0=highrise_9, 1=wide_building, 2=key_building) + district_p6 (8)
    d_us, d_vs = [], []
    for be in _P6_BLDGS:
        dist_b = math.sqrt((be["center"][0] - cpos[0])**2 + (be["center"][1] - cpos[1])**2 + (be["center"][2] - cpos[2])**2)
        if dist_b > 52000.0:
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
        if 0.04 <= bw <= 0.92 and 0.04 <= bh <= 0.92:
            if _is_visible(cpos, be["center"]) or _is_visible(cpos, (be["center"][0], be["center"][1], be["roof_z"])):
                boxes.append([be["cls"], round(0.5*(u1+u2), 5), round(0.5*(v1+v2), 5), round(bw, 5), round(bh, 5)])
    if len(d_us) >= 6:
        du1, dv1 = max(0.02, min(0.98, min(d_us))), max(0.02, min(0.98, min(d_vs)))
        du2, dv2 = max(0.02, min(0.98, max(d_us))), max(0.02, min(0.98, max(d_vs)))
        if (du2 - du1) >= 0.22 and (dv2 - dv1) >= 0.22:
            boxes.append([8, round(0.5*(du1+du2), 5), round(0.5*(dv1+dv2), 5), round(du2 - du1, 5), round(dv2 - dv1, 5)])

    # 2) Tactical objects (3=soldier, 4=aa_system, 5=pickup_aa, 6=minigun, 7=stugna_p)
    max_d = 32000.0 if zoom >= 2.2 else 16000.0
    for act, cls_i in _P6_ACT_UNITS:
        if not act:
            continue
        org, ext = act.get_actor_bounds(False)
        ox, oy, oz = float(org.x), float(org.y), float(org.z)
        ex, ey, ez = max(35.0, float(ext.x)), max(35.0, float(ext.y)), max(45.0, float(ext.z))
        if math.sqrt((ox - cpos[0])**2 + (oy - cpos[1])**2 + (oz - cpos[2])**2) > max_d:
            continue
        pc = _project_pt((ox, oy, oz), cpos, cf, cr, cu, vfov)
        if pc is None or not (0.01 <= pc[0] <= 0.99 and 0.01 <= pc[1] <= 0.99):
            continue
        us, vs = [], []
        for sx_c in (-1.0, 1.0):
            for sy_c in (-1.0, 1.0):
                for sz_c in (-1.0, 1.0):
                    pr = _project_pt((ox + sx_c * ex, oy + sy_c * ey, oz + sz_c * ez), cpos, cf, cr, cu, vfov)
                    if pr is not None:
                        us.append(pr[0]); vs.append(pr[1])
        if len(us) < 4:
            continue
        u1, v1 = max(0.005, min(0.995, min(us))), max(0.005, min(0.995, min(vs)))
        u2, v2 = max(0.005, min(0.995, max(us))), max(0.005, min(0.995, max(vs)))
        bw, bh = u2 - u1, v2 - v1
        if 0.012 <= bw <= 0.85 and 0.014 <= bh <= 0.85 and _is_visible(cpos, (ox, oy, oz + 0.15 * ez)):
            boxes.append([cls_i, round(0.5*(u1+u2), 5), round(0.5*(v1+v2), 5), round(bw, 5), round(bh, 5)])
    return boxes

def _apply_thermal(enable):
    if enable:
        th_p = {
            "override_color_saturation": True, "color_saturation": unreal.Vector4(0.0, 0.0, 0.0, 1.0),
            "override_color_contrast": True, "color_contrast": unreal.Vector4(1.18, 1.18, 1.18, 1.0),
            "override_color_gamma": True, "color_gamma": unreal.Vector4(1.12, 1.12, 1.12, 1.0),
            "override_scene_color_tint": True, "scene_color_tint": unreal.LinearColor(0.95, 0.98, 0.96, 1.0),
            "override_auto_exposure_bias": True, "auto_exposure_bias": 1.25,
            "override_vignette_intensity": True, "vignette_intensity": 0.30,
        }
        if _PP_VOL:
            pps = _PP_VOL.get_editor_property("settings")
            for k, v in th_p.items():
                try: pps.set_editor_property(k, v)
                except Exception: pass
            _CAP_REC.capture_component2d.post_process_settings = pps
            _CAP_REC.capture_component2d.post_process_blend_weight = 1.0
        if _WARM_MAT and not _THERM_SAVED_MATS:
            seen = set()
            for act, _ in _P6_ACT_UNITS:
                for cmp_c in act.get_components_by_class(unreal.StaticMeshComponent):
                    if not cmp_c or cmp_c in seen: continue
                    seen.add(cmp_c)
                    for mi in range(int(cmp_c.get_num_materials())):
                        om = cmp_c.get_material(mi)
                        _THERM_SAVED_MATS.append((cmp_c, mi, om))
                        cmp_c.set_material(mi, _WARM_MAT)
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
"""
        _exec_remote(r, "_v_p6s_helpers.py", helpers)

        total = n_day + n_therm
        for st in range(0, total, 90):
            en = min(total, st + 90)
            bcode = f"""
import math, random, unreal
import fpv_acro_physics as fpv_phys
w_sim = unreal.EditorLevelLibrary.get_pie_worlds(False)[0]
rng = random.Random(8800 + {st})
n_day_lim = {n_day}
for idx in range({st}, {en}):
    is_therm = (idx >= n_day_lim)
    if idx == n_day_lim:
        _apply_thermal(True)
    mode_i = idx % 10
    if mode_i in (0, 1) and _KEY_BLDGS:
        # Dedicated post-fix solid-roof Key Building orbits (Химчистка, Гастроном, Светлячок, Универмаг)
        be = _KEY_BLDGS[idx % len(_KEY_BLDGS)]
        tx, ty, tz = be["center"]
        zoom = rng.uniform(1.1, 3.2)
        hor_cm = rng.uniform(3800.0, 11000.0)
        alt_cm = rng.uniform(1800.0, 5800.0)
    elif mode_i in (2, 3) and _STRUCT_BLDGS:
        # Highrise-9 & Wide-Building orbits across houses #1..#13
        be = _STRUCT_BLDGS[idx % len(_STRUCT_BLDGS)]
        tx, ty, tz = be["center"]
        zoom = rng.uniform(1.0, 2.8)
        hor_cm = rng.uniform(5200.0, 13000.0)
        alt_cm = rng.uniform(2400.0, 7200.0)
    elif mode_i in (4, 5, 6) and _UNIT_FOCUS_CYCLE:
        # Roof & ground weapon/soldier close-to-mid zoom frames (2.0x-7.5x)
        act, _ = _UNIT_FOCUS_CYCLE[(idx * 3) % len(_UNIT_FOCUS_CYCLE)]
        loc = act.get_actor_location()
        tx, ty, tz = float(loc.x), float(loc.y), float(loc.z) + 65.0
        zoom = rng.uniform(2.0, 7.5)
        hor_cm = rng.uniform(2200.0, 8000.0)
        alt_cm = rng.uniform(1200.0, 4800.0)
    elif mode_i in (7, 8):
        # District P6 wide overview / zoomed aerial look (1x-4x)
        tx = _P6_DIST["center_ue4_cm"][0] + _P6S_RT.sx + rng.uniform(-6500.0, 6500.0)
        ty = _P6_DIST["center_ue4_cm"][1] + _P6S_RT.sy + rng.uniform(-5500.0, 5500.0)
        tz = _P6S_RT._fast_ground_z(tx, ty) + 1200.0
        zoom = rng.uniform(1.0, 4.0)
        hor_cm = rng.uniform(6000.0, 18500.0)
        alt_cm = rng.uniform(4500.0, 11500.0)
    else:
        # Negative non-P6 districts (R1-R5) so model does not trigger P6 boxes on neighboring quarters
        od = _OTHER_DISTS[idx % len(_OTHER_DISTS)] if _OTHER_DISTS else _P6_DIST
        tx = od["center_ue4_cm"][0] + _P6S_RT.sx + rng.uniform(-5000.0, 5000.0)
        ty = od["center_ue4_cm"][1] + _P6S_RT.sy + rng.uniform(-5000.0, 5000.0)
        tz = _P6S_RT._fast_ground_z(tx, ty) + 1200.0
        zoom = rng.uniform(1.0, 3.5)
        hor_cm = rng.uniform(5500.0, 14500.0)
        alt_cm = rng.uniform(3800.0, 10500.0)

    az = rng.uniform(0.0, 2.0 * math.pi)
    cx = tx + math.cos(az) * hor_cm
    cy = ty + math.sin(az) * hor_cm
    cz = max(_P6S_RT._fast_ground_z(cx, cy) + 2200.0, tz + alt_cm)
    dx, dy, dz = tx - cx, ty - cy, tz - cz
    cp = max(-74.0, min(-16.0, -math.degrees(math.atan2(-dz, max(1.0, math.hypot(dx, dy))))))
    cyaw = math.degrees(math.atan2(dy, dx))
    hfov, vfov = _hfov_vfov_for_zoom(zoom)
    _CAP_REC.capture_component2d.fov_angle = hfov
    cpos = (cx, cy, cz)
    cf, cr, cu = fpv_phys.basis_from_ue4_rpy(0.0, cp, cyaw)
    _CAP_REC.set_actor_location_and_rotation(unreal.Vector(*cpos), unreal.Rotator(0.0, cp, cyaw), False, True)
    _CAP_REC.capture_component2d.capture_scene()
    fn = f"p6s_{{idx:04d}}.png"
    unreal.RenderingLibrary.export_render_target(w_sim, _RT_REC, {RAW_CAP_DIR.as_posix()!r}, fn)
    boxes = _label_p6_frame(cpos, cf, cr, cu, vfov, zoom)
    _P6_META.append({{"file": fn, "thermal": bool(is_therm), "zoom": round(zoom, 2), "boxes": boxes}})
print(f"P6_SUPP_BATCH={{len(_P6_META)}}/{total}")
"""
            print(_exec_remote(r, f"_v_p6s_cap_{st}.py", bcode), flush=True)

        meta_p = RAW_CAP_DIR / "meta.json"
        _exec_remote(
            r,
            "_v_p6s_end.py",
            f"""
import json
_apply_thermal(False)
with open({meta_p.as_posix()!r}, "w", encoding="utf-8") as _f:
    json.dump(_P6_META, _f)
for _sn in ("cmd_sock", "hud_send_sock", "coproc_sock"):
    _sk = getattr(_P6S_RT, _sn, None)
    if _sk:
        try: _sk.close()
        except Exception: pass
_P6S_RT = None
print("P6_SUPP_META_SAVED=1")
""",
        )
    finally:
        r.stop()
        for sp in spb.SCRIPTS_TMP.glob("_v_p6s_*.py"):
            try:
                sp.unlink()
            except Exception:
                pass

    spb.run_reset()
    ue4_procs = _shutdown_ue4_cleanly()
    prd = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Saved\Autosaves\PackageRestoreData.json")
    if prd.exists():
        prd.unlink()
    assert ue4_procs == 0, f"UE4Editor must be closed before CUDA training (UE4_PROCS={ue4_procs})"
    print(f"P6_SUPP_UE4_SHUTDOWN UE4_PROCS={ue4_procs}", flush=True)
    return len(json.loads((RAW_CAP_DIR / "meta.json").read_text(encoding="utf-8")))


def _filter_prefixed_prev_labels(raw_txt: str) -> str:
    """Keep user's highrise/wide/soldier/aa/district/empty annotations while dropping pre-fix hollow key_building (2) & old pickup_aa (5)."""
    kept: List[str] = []
    for line in raw_txt.splitlines():
        s = line.strip()
        if not s:
            continue
        parts = s.split()
        if len(parts) != 5:
            continue
        cid = int(float(parts[0]))
        if cid in (2, 5):
            continue
        kept.append(s)
    return ("\n".join(kept) + "\n") if kept else ""


def _render_val_predictions(mdl: ultralytics.YOLO, val_img_paths: List[Path]) -> Path:
    tiles = []
    for ip in val_img_paths[:6]:
        bgr = cv2.imread(str(ip), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        res = mdl.predict(bgr, imgsz=640, conf=0.25, iou=0.50, device=(0 if torch.cuda.is_available() else "cpu"), verbose=False)
        vis = bgr.copy()
        boxes = res[0].boxes if res else []
        names = getattr(mdl, "names", {}) or {}
        for box in boxes:
            x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
            cls_i = int(box.cls[0])
            cls_nm = str(names.get(cls_i, P6_STAGE1_CLASSES[cls_i] if cls_i < len(P6_STAGE1_CLASSES) else str(cls_i)))
            cf = float(box.conf[0])
            # Draw District-6 Stage-1 RED (#ef4444 -> BGR 68, 68, 239) boxes cleanly
            cv2.rectangle(vis, (x1, y1), (x2, y2), (68, 68, 239), 2)
            lbl = f"{P6_RU_SHORT.get(cls_nm, cls_nm)} {cf:.2f}"
            cv2.putText(vis, lbl, (x1, max(16, y1 - 4)), cv2.FONT_HERSHEY_COMPLEX, 0.45, (68, 68, 239), 1, cv2.LINE_AA)
        tiles.append(cv2.resize(vis, (640, 360), interpolation=cv2.INTER_AREA))
    while len(tiles) < 6:
        tiles.append(np.zeros((360, 640, 3), dtype=np.uint8))
    grid = np.vstack([np.hstack(tiles[:3]), np.hstack(tiles[3:6])])
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(VAL_PREDS_PNG), grid)
    shutil.copy2(VAL_PREDS_PNG, VAL_PREDS_ART_PNG)
    return VAL_PREDS_ART_PNG


def assemble_and_train(manual_dir: Path, epochs: int = 55, dry_run: bool = False) -> int:
    if DS_OUT_DIR.exists():
        shutil.rmtree(DS_OUT_DIR)
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (DS_OUT_DIR / sub).mkdir(parents=True, exist_ok=True)

    manual_pairs = _collect_manual_samples(manual_dir)
    post_fix_manual = [(ip, lp) for ip, lp in manual_pairs if ip.name.startswith("p6_manual_")]
    pre_fix_prev = [(ip, lp) for ip, lp in manual_pairs if ip.name.startswith("prev_rc_")]
    other_manual = [(ip, lp) for ip, lp in manual_pairs if not (ip.name.startswith("p6_manual_") or ip.name.startswith("prev_rc_"))]
    post_fix_manual.extend(other_manual)
    print(f"P6_MANUAL_LABELED_FRAMES total={len(manual_pairs)} post_fix={len(post_fix_manual)} pre_fix={len(pre_fix_prev)} dir={manual_dir}", flush=True)

    if dry_run:
        assert DISTRICTS_JSON.exists(), "Missing pripyat_districts.json"
        ddata = json.loads(DISTRICTS_JSON.read_text(encoding="utf-8"))
        p6d = next(d for d in ddata["districts"] if d["id"] == "D6_south_market")
        assert len(p6d["buildings"]) == 17
        yaml_p = _write_data_yaml()
        print(f"P6_SUPPLEMENT_DRY_RUN_OK=1 classes={len(P6_STAGE1_CLASSES)} p6_bldgs={len(p6d['buildings'])} yaml={yaml_p}", flush=True)
        return 0

    rng = random.Random(2026)
    idx_tr = 0
    idx_va = 0
    val_manual_imgs: List[Path] = []
    val_supp_imgs: List[Path] = []

    # 1a) Post-fix manual frames: ~20% in val, remainder 4x oversampled in train (all 9 classes preserved)
    for mi, (img_p, lbl_p) in enumerate(post_fix_manual):
        txt = lbl_p.read_text(encoding="utf-8", errors="ignore").strip()
        lbl_body = (txt + "\n") if txt else ""
        if (mi % 5 == 0) and (len(post_fix_manual) >= 5):
            dst_i = DS_OUT_DIR / "images/val" / f"man_{idx_va:04d}.jpg"
            dst_l = DS_OUT_DIR / "labels/val" / f"man_{idx_va:04d}.txt"
            shutil.copyfile(img_p, dst_i)
            dst_l.write_text(lbl_body, encoding="utf-8")
            val_manual_imgs.append(dst_i)
            idx_va += 1
        else:
            for rep in range(4):
                dst_i = DS_OUT_DIR / "images/train" / f"man_{idx_tr:04d}.jpg"
                dst_l = DS_OUT_DIR / "labels/train" / f"man_{idx_tr:04d}.txt"
                shutil.copyfile(img_p, dst_i)
                dst_l.write_text(lbl_body, encoding="utf-8")
                idx_tr += 1

    # 1b) Pre-fix prev_rc_* frames: 1x into train only; drop pre-fix hollow key_building (2) & old pickup_aa (5)
    for img_p, lbl_p in pre_fix_prev:
        raw_txt = lbl_p.read_text(encoding="utf-8", errors="ignore")
        lbl_body = _filter_prefixed_prev_labels(raw_txt)
        dst_i = DS_OUT_DIR / "images/train" / f"prev_{idx_tr:04d}.jpg"
        dst_l = DS_OUT_DIR / "labels/train" / f"prev_{idx_tr:04d}.txt"
        shutil.copyfile(img_p, dst_i)
        dst_l.write_text(lbl_body, encoding="utf-8")
        idx_tr += 1

    # 2) Add auto-captured POST-FIX UE4 Stage-1 P6 supplement frames
    meta = json.loads((RAW_CAP_DIR / "meta.json").read_text(encoding="utf-8"))
    rng.shuffle(meta)
    n_val = max(1, int(round(len(meta) * 0.16)))
    for i, item in enumerate(meta):
        bgr = cv2.imread(str(RAW_CAP_DIR / item["file"]), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        if item.get("thermal"):
            g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            bgr = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        is_val = i < n_val
        stem = f"p6s_{idx_va:05d}" if is_val else f"p6s_{idx_tr:05d}"
        sub = "val" if is_val else "train"
        out_img = DS_OUT_DIR / "images" / sub / f"{stem}.jpg"
        if is_val:
            idx_va += 1
            val_supp_imgs.append(out_img)
        else:
            idx_tr += 1
        cv2.imwrite(str(out_img), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        lines = [f"{int(b[0])} {b[1]:.5f} {b[2]:.5f} {b[3]:.5f} {b[4]:.5f}" for b in item.get("boxes", [])]
        (DS_OUT_DIR / "labels" / sub / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    yaml_p = _write_data_yaml()
    print(f"P6_DATASET_BUILT train={idx_tr} val={idx_va} yaml={yaml_p}", flush=True)

    dev = 0 if torch.cuda.is_available() else "cpu"
    mdl = ultralytics.YOLO(str(BASE_YOLO_PT))
    mdl.train(
        data=str(yaml_p),
        epochs=int(epochs),
        imgsz=640,
        batch=8,
        workers=0,
        amp=False,
        device=dev,
        project=str(OUT_MODEL_PROJECT),
        name=RUN_NAME,
        exist_ok=True,
        fliplr=0.0,
        mosaic=0.4,
        close_mosaic=10,
        verbose=True,
    )
    best_pt = OUT_MODEL_PROJECT / RUN_NAME / "weights" / "best.pt"
    best_mdl = ultralytics.YOLO(str(best_pt))
    val_res = best_mdl.val(data=str(yaml_p), imgsz=640, workers=0, device=dev, verbose=True)
    map50 = float(getattr(val_res.box, "map50", 0.0))
    map5095 = float(getattr(val_res.box, "map", 0.0))
    preview_imgs = val_manual_imgs[:3] + val_supp_imgs[:3]
    pred_sheet = _render_val_predictions(best_mdl, preview_imgs)
    print(f"P6_TRAIN_COMPLETE best_pt={best_pt} exists={best_pt.exists()} mAP50={map50:.4f} mAP50_95={map5095:.4f} val_sheet={pred_sheet}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Auto-supplement P6 manual frames & train YOLOv8 Stage-1 model.")
    ap.add_argument("--manual-dir", type=str, default=str(DEFAULT_MANUAL_DIR))
    ap.add_argument("--day", type=int, default=300)
    ap.add_argument("--therm", type=int, default=160)
    ap.add_argument("--epochs", type=int, default=55)
    ap.add_argument("--skip-capture", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if (not args.dry_run) and (not args.skip_capture):
        capture_p6_supplement(n_day=args.day, n_therm=args.therm)
    return assemble_and_train(Path(args.manual_dir), epochs=args.epochs, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
