# -*- coding: utf-8 -*-
r"""
Automated UE4 Pripyat Dataset Capture + Dual YOLOv8 CUDA Fine-Tuning (`finetune_pripyat_drones_yolo.py`):
  1. Boots Pripyat Defense in UE 4.27 with S.T.A.L.K.E.R. A-Life defenders (rooftops,
     window bays, interiors), armored vehicles (BTR-80, ZIL-131), river boats, and
     breached Pripyat residential arches across Morning / Day / Night lighting.
  2. Uses 3D-to-2D camera projection + occlusion `line_trace_single` to auto-label:
       - `D:\drone_ai_demos\datasets\pripyat_ue4_recon_thermal`: 260 train + 55 val (`512x288` FLIR White-Hot, `{0: soldier}`)
       - `D:\drone_ai_demos\datasets\pripyat_ue4_kamikaze_rgb`:  320 train + 65 val (`512x384` 4:3 analog FPV, 5 classes matching `kamikaze_rgb_v5`)
  3. Fine-tunes both existing models on GTX 1650 CUDA (`workers=0`):
       - Base `thermal_soldier_4floors/weights/best.pt` -> `D:\drone_ai_demos\models\yolo\pripyat_recon_thermal\weights\best.pt`
       - Base `kamikaze_rgb_v5/weights/best.pt`         -> `D:\drone_ai_demos\models\yolo\pripyat_kamikaze_rgb\weights\best.pt`
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import shutil
import sys
import time
from typing import Dict, List, Tuple

import cv2
import numpy as np
import ultralytics

ROOT_DIR = Path(__file__).resolve().parent.parent
DEF_DIR = Path(__file__).resolve().parent
SIM_DIR = ROOT_DIR / "airsim_sim"
DRONE_AI_DIR = ROOT_DIR / "drone_ai" / "src" / "detection"
for p in (str(DEF_DIR), str(SIM_DIR), str(DRONE_AI_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import launch_defense as ld
import launch_fps_defense as lfd
import strike_pripyat_building as spb
from fpv_augment import make_analog_fpv_copy

BASE_RECON_PT = Path(r"D:\drone_ai_demos\models\yolo\thermal_soldier_4floors\weights\best.pt")
BASE_FPV_PT = Path(r"D:\drone_ai_demos\models\yolo\kamikaze_rgb_v5\weights\best.pt")

DS_RECON_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_ue4_recon_thermal")
DS_FPV_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_ue4_kamikaze_rgb")

RAW_CAP_DIR = Path(r"D:\drone_ai_demos\datasets\_pripyat_raw_cap")
OUT_MODEL_PROJECT = Path(r"D:\drone_ai_demos\models\yolo")


def apply_flir_white_hot(
    bgr: np.ndarray,
    hot_boxes: List[Tuple[float, float, float, float]],
    rng: np.random.Generator,
) -> np.ndarray:
    """Converts daytime/nighttime Pripyat BGR capture into realistic FLIR White-Hot imagery."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    # Cool down cold concrete/sky/ground (28..115 range)
    cold = np.clip(gray * 0.42 + 18.0, 12.0, 125.0)
    heat = np.zeros_like(cold)
    h, w = cold.shape
    for xc, yc, bw, bh in hot_boxes:
        cx = int(round(xc * w))
        cy = int(round(yc * h))
        rx = max(2, int(round(bw * w * 0.46)))
        ry = max(3, int(round(bh * h * 0.48)))
        cv2.ellipse(heat, (cx, cy), (rx, ry), 0, 0, 360, 235.0, -1)
        # Head hot-spot
        cv2.circle(heat, (cx, max(0, cy - int(ry * 0.55))), max(1, min(rx, ry // 2)), 255.0, -1)
    if hot_boxes:
        heat = cv2.GaussianBlur(heat, (5, 5), 1.1)
    combined = np.clip(np.maximum(cold, heat), 0.0, 255.0)
    noise = rng.normal(0.0, 5.5, size=combined.shape).astype(np.float32)
    u8 = np.clip(combined + noise, 0.0, 255.0).astype(np.uint8)
    return cv2.cvtColor(u8, cv2.COLOR_GRAY2BGR)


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
    out = []
    for o in res.get("output", []):
        txt = str(o.get("output", "")).strip()
        if txt:
            out.append(txt)
    if not res.get("success", True):
        raise RuntimeError(f"UE4 script {name} failed: {res.get('result')}")
    return "\n".join(out)


def capture_datasets_in_ue4() -> Tuple[int, int]:
    for d in (RAW_CAP_DIR, DS_RECON_DIR, DS_FPV_DIR):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (DS_RECON_DIR / sub).mkdir(parents=True, exist_ok=True)
        (DS_FPV_DIR / sub).mkdir(parents=True, exist_ok=True)

    r = lfd._ensure_ue4_remote()
    try:
        # Clean reset and boot runtime pools
        _exec_remote(r, "_v_ds_prep1.py", ld.PREP_DEFENSE_SIM)
        time.sleep(0.8)
        _exec_remote(
            r,
            "_v_ds_prep2.py",
            f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path: sys.path.insert(0, _p)
import ue4_defense_runtime as _udr
_udr.init_defense_pool_in_editor(fps_mode=False)
w_ed = unreal.EditorLevelLibrary.get_editor_world()
for _cv in {ld.DEFENSE_GPU_CVARS!r}:
    unreal.SystemLibrary.execute_console_command(w_ed, _cv)
unreal.EditorLevelLibrary.editor_set_game_view(True)
unreal.EditorLevelLibrary.editor_play_simulate()
print("DS_PIE_STARTED=1")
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

        setup_scene = f"""
import json, math, os, random, sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path: sys.path.insert(0, _p)
import ue4_defense_runtime as _udr
import fpv_acro_physics as fpv_phys

worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
w_sim = worlds[0]
for _gname in ("_DS_RT", "_DEF_RT"):
    _old = globals().get(_gname)
    if _old is not None:
        for _sn in ("cmd_sock", "hud_send_sock", "coproc_sock"):
            _sk = getattr(_old, _sn, None)
            if _sk is not None:
                try: _sk.close()
                except Exception: pass
        globals()[_gname] = None
_DS_RT = _udr.PripyatDefenseRuntime(w_sim, cmd_port=17888, hud_port=17889, fps_mode=False)
_DS_RT.apply_time_of_day("DAY", instant=True)

# Add extra frontline defenders + vehicles + boat + arch holes so all 5 YOLO classes are well represented!
extra_defs = [("res_62", "INFANTRY", "WINDOW"), ("res_63", "AA_ROOF", "ROOF"), ("res_45", "INFANTRY", "WINDOW")]
for bk, rl, cov in extra_defs:
    _DS_RT.deploy_defender(bk, rl, free=True, is_alife=True, cover_mode=cov)

# Spawn showcase visible BTRs, UGVs, and Naval boats near roads/river for class 'vehicle' & 'boat'
_DS_VEHICLES = []
veh_spots = [
    ("BTR", _DS_RT.pool_btr, (12500.0, 14500.0, 25.0), _udr.REAL_ASSET_SPECS["BTR_APC"]),
    ("BTR", _DS_RT.pool_btr, (-11500.0, 16500.0, 130.0), _udr.REAL_ASSET_SPECS["BTR_APC"]),
    ("UGV", _DS_RT.pool_ugv, (6200.0, 22500.0, 65.0), _udr.REAL_ASSET_SPECS["UGV_GROUND"]),
    ("UGV", _DS_RT.pool_ugv, (21500.0, -18500.0, -40.0), _udr.REAL_ASSET_SPECS["UGV_GROUND"]),
    ("BOAT", _DS_RT.pool_usv, (35600.0, -25200.0, 180.0), _udr.REAL_ASSET_SPECS["USV_NAVAL"]),
    ("BOAT", _DS_RT.pool_boat, (34250.0, -25500.0, 210.0), _udr.REAL_ASSET_SPECS["SUPPLY_BOAT"]),
]
used_v = set()
for k_v, pool_v, (rx, ry, vyaw), spec in veh_spots:
    act = next((a for a in pool_v if a not in used_v), None)
    if not act: continue
    used_v.add(act)
    wx, wy = rx + _DS_RT.sx, ry + _DS_RT.sy
    wz = (_udr.RIVER_Z_CM + _DS_RT.sz + spec["z_offset_cm"]) if k_v == "BOAT" else (_DS_RT._fast_ground_z(wx, wy) + spec["z_offset_cm"])
    _DS_RT._show(act)
    act.set_actor_location_and_rotation(unreal.Vector(wx, wy, wz), unreal.Rotator(0.0, 0.0, vyaw + spec["yaw_offset_deg"]), False, True)
    _DS_VEHICLES.append({{"kind": k_v, "act": act, "x": wx, "y": wy, "z": wz, "bkey": ""}})

# Breach 3 exterior arches so 'window_opening' includes real Pripyat wall breaches
_DS_WINDOWS = []
for bk in ("res_29", "res_75", "res_12", "res_26"):
    ux, uy, uz, oyaw = _DS_RT.alife.compute_tactical_slot(bk, "room", 1, "WINDOW")
    _DS_WINDOWS.append({{"bkey": bk, "x": ux, "y": uy, "z": uz + 100.0, "yaw": oyaw}})
    ox, oy = math.cos(math.radians(oyaw)), math.sin(math.radians(oyaw))
    _DS_RT.destr_eng.breach_facade_at_point(bk, (ux + ox * 120.0, uy + oy * 120.0, uz + 90.0), max_panels=1)

# Re-use scene captures with training resolutions (512x288 Recon 16:9, 512x384 FPV 4:3)
_CAP_REC = _DS_RT.sensor_recon
_RT_REC = unreal.RenderingLibrary.create_render_target2d(w_sim, 512, 288, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
_CAP_FPV = _DS_RT.sensor_fpv
_RT_FPV = unreal.RenderingLibrary.create_render_target2d(w_sim, 512, 384, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
_pp = next((pv.settings for pv in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.PostProcessVolume) if pv), None)
for ca, rt_o, fov in ((_CAP_REC, _RT_REC, 65.0), (_CAP_FPV, _RT_FPV, 78.0)):
    cm = ca.capture_component2d
    cm.texture_target = rt_o
    cm.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
    cm.capture_every_frame = False
    cm.capture_on_movement = False
    cm.fov_angle = fov
    if _pp:
        cm.post_process_settings = _pp
        cm.post_process_blend_weight = 1.0

_DS_META = {{"recon": [], "fpv": []}}
_IGNORES = [a for a in (_DS_RT._drone_ignores + [v["act"] for v in _DS_VEHICLES]) if a]
print(f"DS_SCENE_READY=1 defs={{len(_DS_RT.defenders)}} vehs={{len(_DS_VEHICLES)}} wins={{len(_DS_WINDOWS)}}")
"""
        print(_exec_remote(r, "_v_ds_setup.py", setup_scene), flush=True)

        # Capture Recon Thermal (315 frames) + Kamikaze FPV RGB (385 frames) in batches
        cap_helper = r"""
import math, os, random, unreal
import fpv_acro_physics as fpv_phys

def _is_visible(cpos, tgt_pos, extra_ignore=None):
    ign = _IGNORES + ([extra_ignore] if extra_ignore else [])
    dx, dy, dz = tgt_pos[0]-cpos[0], tgt_pos[1]-cpos[1], tgt_pos[2]-cpos[2]
    d = max(1.0, math.sqrt(dx*dx + dy*dy + dz*dz))
    en = (cpos[0] + dx * 0.90, cpos[1] + dy * 0.90, cpos[2] + dz * 0.90)
    hw = unreal.SystemLibrary.line_trace_single(
        w_sim, unreal.Vector(*cpos), unreal.Vector(*en),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False, ign, unreal.DrawDebugTrace.NONE, True
    )
    if not hw:
        return True
    hp = hw.to_tuple()[5]
    ab = getattr(_DS_RT, "arch_breach", None)
    if ab and ab.passable(hp.x, hp.y, hp.z):
        return True
    return False

def _proj_bbox(center, half_wh_d_cm, cpos, cf, cr, cu, vfov, aspect):
    p = fpv_phys.Ue4ImuAcroGuidance.project_world_to_cam(center, cpos, cf, cr, cu, vfov_deg=vfov, aspect=aspect)
    if p is None:
        return None
    ex, ey, dist_m = p
    uc, vc = 0.5 + 0.5 * ex, 0.5 + 0.5 * ey
    if not (0.04 <= uc <= 0.96 and 0.04 <= vc <= 0.96):
        return None
    tan_hv = math.tan(math.radians(0.5 * vfov))
    tan_hh = tan_hv * aspect
    dist_cm = max(120.0, dist_m * 100.0)
    bw = min(0.85, max(0.022, half_wh_d_cm[0] / (dist_cm * tan_hh)))
    bh = min(0.85, max(0.028, half_wh_d_cm[1] / (dist_cm * tan_hv)))
    return (round(uc, 5), round(vc, 5), round(bw, 5), round(bh, 5))
"""
        _exec_remote(r, "_v_ds_helpers.py", cap_helper)

        # Capture 315 Recon Thermal frames (chunks of 80)
        n_recon_tot = 315
        for st in range(0, n_recon_tot, 80):
            en = min(n_recon_tot, st + 80)
            batch_rec = f"""
import math, random, unreal
import fpv_acro_physics as fpv_phys
w_sim = unreal.EditorLevelLibrary.get_pie_worlds(False)[0]
rng = random.Random(1000 + {st})
defs = _DS_RT.defenders
tods = ["MORNING", "DAY", "NIGHT"]
for idx in range({st}, {en}):
    _DS_RT.apply_time_of_day(tods[idx % 3], instant=True)
    # 85% aimed at defender clusters (roof/window/pier), 15% empty Pripyat hard negatives
    if (idx % 7) != 6 and defs:
        d_ref = defs[idx % len(defs)]
        tx, ty, tz = d_ref["x"] + rng.uniform(-900, 900), d_ref["y"] + rng.uniform(-900, 900), d_ref["z"] + 120.0
    else:
        tx, ty, tz = rng.uniform(-22000, 26000) + _DS_RT.sx, rng.uniform(-22000, 28000) + _DS_RT.sy, _DS_RT.sz + 400.0
    az = rng.uniform(0.0, 2.0 * math.pi)
    hor = rng.uniform(2800.0, 7200.0)
    alt = rng.uniform(3200.0, 6600.0)
    cx, cy, cz = tx + math.cos(az) * hor, ty + math.sin(az) * hor, tz + alt
    dx, dy, dz = tx - cx, ty - cy, tz - cz
    cp = max(-72.0, min(-22.0, -math.degrees(math.atan2(-dz, max(1.0, math.hypot(dx, dy))))))
    cyaw = math.degrees(math.atan2(dy, dx))
    croll = rng.uniform(-6.0, 6.0)
    cpos = (cx, cy, cz)
    cf, cr, cu = fpv_phys.basis_from_ue4_rpy(croll, cp, cyaw)
    _CAP_REC.set_actor_location_and_rotation(unreal.Vector(*cpos), unreal.Rotator(croll, cp, cyaw), False, True)
    _CAP_REC.capture_component2d.capture_scene()
    fn = f"rec_{{idx:04d}}.png"
    unreal.RenderingLibrary.export_render_target(w_sim, _RT_REC, {RAW_CAP_DIR.as_posix()!r}, fn)
    boxes = []
    for d in defs:
        if d.get("cover_mode") == "DEEP_COVER":
            continue
        p_h = (d["x"], d["y"], d["z"] + 95.0)
        bb = _proj_bbox(p_h, (130.0, 190.0), cpos, cf, cr, cu, 65.0, 16.0 / 9.0)
        if bb and _is_visible(cpos, p_h, d.get("act")):
            boxes.append([0, bb[0], bb[1], bb[2], bb[3]])
    _DS_META["recon"].append({{"file": fn, "boxes": boxes}})
print(f"CAP_RECON_BATCH={{len(_DS_META['recon'])}}/{n_recon_tot}")
"""
            print(_exec_remote(r, f"_v_ds_rec_{st}.py", batch_rec), flush=True)

        # Capture 385 FPV RGB frames (chunks of 80)
        n_fpv_tot = 385
        for st in range(0, n_fpv_tot, 80):
            en = min(n_fpv_tot, st + 80)
            batch_fpv = f"""
import math, random, unreal
import fpv_acro_physics as fpv_phys
w_sim = unreal.EditorLevelLibrary.get_pie_worlds(False)[0]
rng = random.Random(2000 + {st})
defs = _DS_RT.defenders
tods = ["DAY", "MORNING", "NIGHT"]
for idx in range({st}, {en}):
    _DS_RT.apply_time_of_day(tods[idx % 3], instant=True)
    m = idx % 10
    if m in (0, 1, 2, 3) and defs:
        tgt = defs[idx % len(defs)]
        tx, ty, tz = tgt["x"], tgt["y"], tgt["z"] + 95.0
        az = math.radians(tgt["yaw"]) + rng.uniform(-0.85, 0.85)
        dist_h = rng.uniform(750.0, 3800.0)
        dz_o = rng.uniform(120.0, 2200.0) if tgt.get("cover_mode") != "WINDOW" else rng.uniform(-120.0, 650.0)
    elif m in (4, 5) and _DS_VEHICLES:
        v = _DS_VEHICLES[idx % len(_DS_VEHICLES)]
        tx, ty, tz = v["x"], v["y"], v["z"] + 110.0
        az = rng.uniform(0.0, 2.0 * math.pi)
        dist_h = rng.uniform(950.0, 4200.0)
        dz_o = rng.uniform(350.0, 1800.0)
    elif m in (6, 7) and _DS_WINDOWS:
        wn = _DS_WINDOWS[idx % len(_DS_WINDOWS)]
        tx, ty, tz = wn["x"], wn["y"], wn["z"]
        az = math.radians(wn["yaw"]) + rng.uniform(-0.55, 0.55)
        dist_h = rng.uniform(850.0, 3400.0)
        dz_o = rng.uniform(-80.0, 480.0)
    else:
        # Building panorama / empty hard negative
        bk = list(_DS_RT.destr_eng.all_coords.keys())[idx % len(_DS_RT.destr_eng.all_coords)]
        bcx, bcy, bgz = _DS_RT.destr_eng.all_coords[bk]["building_center_ue4_cm"]
        tx, ty, tz = bcx + _DS_RT.sx, bcy + _DS_RT.sy, bgz + _DS_RT.sz + 1100.0
        az = rng.uniform(0.0, 2.0 * math.pi)
        dist_h = rng.uniform(4200.0, 7500.0)
        dz_o = rng.uniform(900.0, 2600.0)

    cx = tx + math.cos(az) * dist_h
    cy = ty + math.sin(az) * dist_h
    cz = max(_DS_RT._fast_ground_z(cx, cy) + 220.0, tz + dz_o)
    dx, dy, dz = tx - cx, ty - cy, tz - cz
    cp = max(-55.0, min(18.0, -math.degrees(math.atan2(-dz, max(1.0, math.hypot(dx, dy)))) + rng.uniform(-4.0, 4.0)))
    cyaw = math.degrees(math.atan2(dy, dx)) + rng.uniform(-6.0, 6.0)
    croll = rng.uniform(-18.0, 18.0)
    cpos = (cx, cy, cz)
    cf, cr, cu = fpv_phys.basis_from_ue4_rpy(croll, cp, cyaw)
    _CAP_FPV.set_actor_location_and_rotation(unreal.Vector(*cpos), unreal.Rotator(croll, cp, cyaw), False, True)
    _CAP_FPV.capture_component2d.capture_scene()
    fn = f"fpv_{{idx:04d}}.png"
    unreal.RenderingLibrary.export_render_target(w_sim, _RT_FPV, {RAW_CAP_DIR.as_posix()!r}, fn)

    boxes = []
    # Class 0: soldier
    for d in defs:
        if d.get("cover_mode") == "DEEP_COVER":
            continue
        ph = (d["x"], d["y"], d["z"] + 95.0)
        bb = _proj_bbox(ph, (125.0, 185.0), cpos, cf, cr, cu, 78.0, 4.0 / 3.0)
        if bb and math.hypot(ph[0]-cx, ph[1]-cy) < 6200.0 and _is_visible(cpos, ph, d.get("act")):
            boxes.append([0, bb[0], bb[1], bb[2], bb[3]])
    # Class 1: window_opening
    for wn in _DS_WINDOWS:
        pw = (wn["x"], wn["y"], wn["z"])
        bb = _proj_bbox(pw, (240.0, 220.0), cpos, cf, cr, cu, 78.0, 4.0 / 3.0)
        if bb and math.hypot(pw[0]-cx, pw[1]-cy) < 5500.0 and _is_visible(cpos, pw):
            boxes.append([1, bb[0], bb[1], bb[2], bb[3]])
    # Class 2: boat & Class 4: vehicle
    for v in _DS_VEHICLES:
        loc_v = v["act"].get_actor_location()
        pv = (loc_v.x, loc_v.y, loc_v.z + 115.0)
        if v["kind"] == "BOAT":
            bb = _proj_bbox(pv, (520.0, 260.0), cpos, cf, cr, cu, 78.0, 4.0 / 3.0)
            if bb and _is_visible(cpos, pv, v["act"]):
                boxes.append([2, bb[0], bb[1], bb[2], bb[3]])
        else:
            bb = _proj_bbox(pv, (440.0, 280.0), cpos, cf, cr, cu, 78.0, 4.0 / 3.0)
            if bb and _is_visible(cpos, pv, v["act"]):
                boxes.append([4, bb[0], bb[1], bb[2], bb[3]])
    # Class 3: building (visible target building center within medium distance)
    for wn in _DS_WINDOWS:
        bcx, bcy, bgz = _DS_RT.destr_eng.all_coords[wn["bkey"]]["building_center_ue4_cm"]
        pb = (bcx + _DS_RT.sx, bcy + _DS_RT.sy, bgz + _DS_RT.sz + 850.0)
        db = math.hypot(pb[0]-cx, pb[1]-cy)
        if 2500.0 <= db <= 14000.0:
            bb = _proj_bbox(pb, (1400.0, 950.0), cpos, cf, cr, cu, 78.0, 4.0 / 3.0)
            if bb:
                boxes.append([3, bb[0], bb[1], bb[2], bb[3]])
    _DS_META["fpv"].append({{"file": fn, "boxes": boxes}})
print(f"CAP_FPV_BATCH={{len(_DS_META['fpv'])}}/{n_fpv_tot}")
"""
            print(_exec_remote(r, f"_v_ds_fpv_{st}.py", batch_fpv), flush=True)

        # Save metadata json & clean PIE
        meta_path = RAW_CAP_DIR / "meta.json"
        _exec_remote(
            r,
            "_v_ds_save_meta.py",
            f"""
import json, unreal
with open({meta_path.as_posix()!r}, "w", encoding="utf-8") as _f:
    json.dump(_DS_META, _f)
try:
    _DS_RT.cmd_sock.close()
    _DS_RT.hud_send_sock.close()
    if getattr(_DS_RT, "coproc_sock", None): _DS_RT.coproc_sock.close()
except Exception:
    pass
_DS_RT = None
print("DS_META_SAVED_OK=1")
""",
        )
    finally:
        r.stop()

    spb.run_reset()
    time.sleep(0.6)

    meta = json.loads((RAW_CAP_DIR / "meta.json").read_text(encoding="utf-8"))
    rng = np.random.default_rng(42)

    # Convert raw PNGs -> FLIR White-Hot (Recon) + Analog FPV augmented RGB (Kamikaze)
    rec_items = meta["recon"]
    fpv_items = meta["fpv"]
    for i, item in enumerate(rec_items):
        split = "val" if i % 6 == 5 else "train"
        bgr = cv2.imread(str(RAW_CAP_DIR / item["file"]), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        hot_boxes = [(b[1], b[2], b[3], b[4]) for b in item["boxes"]]
        therm = apply_flir_white_hot(bgr, hot_boxes, rng)
        stem = Path(item["file"]).stem
        cv2.imwrite(str(DS_RECON_DIR / "images" / split / f"{stem}.jpg"), therm, [cv2.IMWRITE_JPEG_QUALITY, 90])
        lbl_txt = "\n".join(f"{int(b[0])} {b[1]:.5f} {b[2]:.5f} {b[3]:.5f} {b[4]:.5f}" for b in item["boxes"])
        (DS_RECON_DIR / "labels" / split / f"{stem}.txt").write_text(lbl_txt, encoding="utf-8")

    for i, item in enumerate(fpv_items):
        split = "val" if i % 6 == 5 else "train"
        bgr = cv2.imread(str(RAW_CAP_DIR / item["file"]), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        if i % 3 == 0:
            rgb = make_analog_fpv_copy(rgb, seed=i)
        out_bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        stem = Path(item["file"]).stem
        cv2.imwrite(str(DS_FPV_DIR / "images" / split / f"{stem}.jpg"), out_bgr, [cv2.IMWRITE_JPEG_QUALITY, 88])
        lbl_txt = "\n".join(f"{int(b[0])} {b[1]:.5f} {b[2]:.5f} {b[3]:.5f} {b[4]:.5f}" for b in item["boxes"])
        (DS_FPV_DIR / "labels" / split / f"{stem}.txt").write_text(lbl_txt, encoding="utf-8")

    (DS_RECON_DIR / "data.yaml").write_text(
        f"path: {DS_RECON_DIR.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n  0: soldier\n",
        encoding="utf-8",
    )
    (DS_FPV_DIR / "data.yaml").write_text(
        f"path: {DS_FPV_DIR.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n"
        "  0: soldier\n  1: window_opening\n  2: boat\n  3: building\n  4: vehicle\n",
        encoding="utf-8",
    )
    shutil.rmtree(RAW_CAP_DIR, ignore_errors=True)
    return len(rec_items), len(fpv_items)


def finetune_models() -> Tuple[float, float]:
    for nm in ("pripyat_recon_thermal", "pripyat_kamikaze_rgb"):
        out_run = OUT_MODEL_PROJECT / nm
        if out_run.exists():
            shutil.rmtree(out_run, ignore_errors=True)

    print("[TRAIN] Fine-tuning Recon Thermal YOLOv8 on Pripyat UE4 FLIR dataset...", flush=True)
    m_rec = ultralytics.YOLO(str(BASE_RECON_PT))
    res_rec = m_rec.train(
        data=str(DS_RECON_DIR / "data.yaml"),
        epochs=16,
        imgsz=512,
        batch=8,
        lr0=0.002,
        device=0,
        workers=0,
        project=str(OUT_MODEL_PROJECT),
        name="pripyat_recon_thermal",
        exist_ok=True,
        verbose=False,
    )
    rec_map50 = float(getattr(getattr(res_rec, "box", None), "map50", 0.0) or 0.0)
    if rec_map50 <= 0.0 and getattr(m_rec, "trainer", None) is not None:
        rec_map50 = float(getattr(m_rec.trainer, "metrics", {}).get("metrics/mAP50(B)", 0.0) or 0.0)

    print("[TRAIN] Fine-tuning Kamikaze 4:3 RGB FPV YOLOv8 on Pripyat UE4 dataset...", flush=True)
    m_fpv = ultralytics.YOLO(str(BASE_FPV_PT))
    res_fpv = m_fpv.train(
        data=str(DS_FPV_DIR / "data.yaml"),
        epochs=16,
        imgsz=512,
        batch=8,
        lr0=0.002,
        device=0,
        workers=0,
        project=str(OUT_MODEL_PROJECT),
        name="pripyat_kamikaze_rgb",
        exist_ok=True,
        verbose=False,
    )
    fpv_map50 = float(getattr(getattr(res_fpv, "box", None), "map50", 0.0) or 0.0)
    if fpv_map50 <= 0.0 and getattr(m_fpv, "trainer", None) is not None:
        fpv_map50 = float(getattr(m_fpv.trainer, "metrics", {}).get("metrics/mAP50(B)", 0.0) or 0.0)
    return rec_map50, fpv_map50


def main() -> None:
    n_rec, n_fpv = capture_datasets_in_ue4()
    print(f"CAPTURE_OK=1 recon_frames={n_rec} fpv_frames={n_fpv}", flush=True)
    rec_map50, fpv_map50 = finetune_models()
    pt_rec = OUT_MODEL_PROJECT / "pripyat_recon_thermal" / "weights" / "best.pt"
    pt_fpv = OUT_MODEL_PROJECT / "pripyat_kamikaze_rgb" / "weights" / "best.pt"
    assert pt_rec.exists() and pt_fpv.exists(), "Fine-tuned weights missing!"
    print(f"PRIPYAT_DUAL_YOLO_FINETUNE_OK=1 recon_map50={rec_map50:.3f} fpv_map50={fpv_map50:.3f}", flush=True)


if __name__ == "__main__":
    main()
