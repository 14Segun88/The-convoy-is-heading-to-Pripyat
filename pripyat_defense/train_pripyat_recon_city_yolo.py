# -*- coding: utf-8 -*-
r"""
UE 4.27 Multi-Altitude / Multi-Zoom (1x-10x) Day + FLIR Thermal Dataset Capture &
10-Class YOLOv8 CUDA Training for Pripyat Recon Drone (`train_pripyat_recon_city_yolo.py`):
  - Classes (10):
      0..5: Six Pripyat city districts from `pripyat_districts.json`
            (D1_pier_cafe, D2_north_prometey, D3_east_hospital,
             D4_center_dombyta, D5_west_avenue, D6_south_market)
      6..9: soldier, vehicle, drone, boat
  - Captures 720 640x360 (16:9) frames in live UE 4.27 Simulate (432 Daytime TV +
    288 authentic `[F]` FLIR Thermal with `M_Def_Tracer_Warm` material swap), spanning
    altitudes 28-155 m, gimbal pitches -16..-76 deg, and optical zooms 1.0x-10.0x.
  - Cleanly shuts down UE4Editor BEFORE PyTorch CUDA training so the GTX 1650 (4 GB VRAM)
    has full memory available, trains `yolov8n` with `fliplr=0.0` (preserving Pripyat East/West
    geography), and saves weights to:
      `D:\drone_ai_demos\models\yolo\pripyat_recon_city_v1\weights\best.pt`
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

DISTRICTS_JSON = DEF_DIR / "pripyat_districts.json"
BASE_YOLO_PT = ROOT_DIR / "drone_ai" / "yolov8n.pt"
DS_OUT_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_recon_city_v1")
RAW_CAP_DIR = Path(r"D:\drone_ai_demos\datasets\_pripyat_recon_city_raw")
OUT_MODEL_PROJECT = Path(r"D:\drone_ai_demos\models\yolo")
RUN_NAME = "pripyat_recon_city_v1"

SCRATCH_DIR = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch"
)
SANITY_PNG = SCRATCH_DIR / "dataset_label_sanity.png"
VAL_PREDS_PNG = SCRATCH_DIR / "recon_val_predictions.png"

CLASS_NAMES = [
    "D1_pier_cafe",
    "D2_north_prometey",
    "D3_east_hospital",
    "D4_center_dombyta",
    "D5_west_avenue",
    "D6_south_market",
    "soldier",
    "vehicle",
    "drone",
    "boat",
]

CLS_COLORS_BGR = {
    0: (248, 189, 56),
    1: (11, 158, 245),
    2: (94, 197, 34),
    3: (247, 85, 168),
    4: (60, 146, 251),
    5: (94, 63, 244),
    6: (80, 240, 80),
    7: (60, 175, 255),
    8: (68, 68, 239),
    9: (250, 195, 56),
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
    out = []
    for o in res.get("output", []):
        txt = str(o.get("output", "")).strip()
        if txt:
            out.append(txt)
    if not res.get("success", True):
        raise RuntimeError(f"UE4 script {name} failed: {res.get('result')}")
    return "\n".join(out)


def _shutdown_ue4_cleanly() -> int:
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Stop-Process -Name UE4Editor -Force -ErrorAction SilentlyContinue"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except Exception:
        pass
    for _ in range(10):
        time.sleep(0.5)
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "@(Get-Process UE4Editor -ErrorAction SilentlyContinue).Count"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            cnt = int((res.stdout or "0").strip() or 0)
            if cnt == 0:
                return 0
        except Exception:
            pass
    return 1


def _draw_gt_montage(items: List[dict], img_root: Path, lbl_root: Path, out_path: Path, title_prefix: str = "GT") -> None:
    if not items:
        return
    tiles = []
    for item in items[:6]:
        ip = img_root / item["rel_img"]
        lp = lbl_root / item["rel_lbl"]
        im = cv2.imread(str(ip), cv2.IMREAD_COLOR)
        if im is None:
            continue
        h, w = im.shape[:2]
        if lp.exists():
            for ln in lp.read_text(encoding="utf-8").splitlines():
                parts = ln.strip().split()
                if len(parts) != 5:
                    continue
                cid = int(parts[0])
                xc, yc, bw, bh = [float(x) for x in parts[1:]]
                x1, y1 = int(round((xc - 0.5 * bw) * w)), int(round((yc - 0.5 * bh) * h))
                x2, y2 = int(round((xc + 0.5 * bw) * w)), int(round((yc + 0.5 * bh) * h))
                col = CLS_COLORS_BGR.get(cid, (255, 255, 255))
                thick = 1 if cid < 6 else 2
                cv2.rectangle(im, (x1, y1), (x2, y2), col, thick)
                lbl = CLASS_NAMES[cid] if cid < len(CLASS_NAMES) else str(cid)
                ty = max(14, y1 + 14 if cid < 6 else y1 - 4)
                cv2.putText(im, lbl, (max(2, x1 + 3), ty), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1)
        tag = f"{title_prefix} {item.get('mode', '')} z={item.get('zoom', 1.0):.1f}x {item.get('tod', '')}"
        cv2.putText(im, tag, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (240, 240, 240), 1)
        tiles.append(cv2.resize(im, (480, 270)))
    while len(tiles) < 6:
        tiles.append(np.zeros((270, 480, 3), dtype=np.uint8))
    row1 = np.hstack(tiles[:3])
    row2 = np.hstack(tiles[3:6])
    grid = np.vstack((row1, row2))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), grid)


def capture_dataset(n_day: int = 432, n_therm: int = 288) -> Tuple[int, int]:
    for d in (RAW_CAP_DIR, DS_OUT_DIR):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (DS_OUT_DIR / sub).mkdir(parents=True, exist_ok=True)

    r = lfd._ensure_ue4_remote()
    try:
        _exec_remote(r, "_v_rc_prep1.py", ld.PREP_DEFENSE_SIM)
        time.sleep(0.8)
        _exec_remote(
            r,
            "_v_rc_prep2.py",
            f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import ue4_defense_runtime as _udr
_udr.init_defense_pool_in_editor(fps_mode=False)
w_ed = unreal.EditorLevelLibrary.get_editor_world()
w_ed.get_world_settings().set_editor_property("default_game_mode", unreal.GameModeBase)
for _cv in {ld.DEFENSE_GPU_CVARS!r}:
    unreal.SystemLibrary.execute_console_command(w_ed, _cv)
unreal.EditorLevelLibrary.editor_set_game_view(True)
unreal.EditorLevelLibrary.editor_play_simulate()
print("RC_PIE_STARTED=1")
""",
        )
        for _ in range(25):
            time.sleep(0.4)
            pw = r.run_command(
                "len(__import__('unreal').EditorLevelLibrary.get_pie_worlds(False))",
                unattended=True,
                exec_mode=spb.ue_remote.MODE_EVAL_STATEMENT,
                raise_on_failure=False,
            )
            if str(pw.get("result", "")).strip() == "1":
                break

        setup_scene = f"""
import json, math, os, random, sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import ue4_defense_runtime as _udr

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

with open({DISTRICTS_JSON.as_posix()!r}, "r", encoding="utf-8") as _df:
    _DIST_DATA = json.load(_df)

# Deploy outdoor/rooftop defenders + street patrols (cls=6) across all 6 Pripyat districts
def_spots = [
    ("kafe_pripyat", "AT_PIER", "GROUND"), ("res_18_nw", "AA_ROOF", "ROOF"), ("res_26", "AA_ROOF", "ROOF"),
    ("prometey", "AA_ROOF", "ROOF"), ("school", "EW_JAMMER", "ROOF"), ("res_12", "AA_ROOF", "ROOF"), ("res_14", "AT_PIER", "GROUND"),
    ("poliklinika", "AA_ROOF", "ROOF"), ("berizka", "AT_PIER", "GROUND"), ("res_75", "AT_PIER", "GROUND"), ("res_90", "AA_ROOF", "ROOF"),
    ("dom_byta", "EW_JAMMER", "ROOF"), ("detsad", "AA_ROOF", "ROOF"), ("res_29", "AA_ROOF", "ROOF"), ("res_63", "AT_PIER", "GROUND"),
    ("gastronom", "AA_ROOF", "ROOF"), ("res_50", "AT_PIER", "GROUND"), ("res_76", "AA_ROOF", "ROOF"),
    ("univermag", "AA_ROOF", "ROOF"), ("himchistka", "AT_PIER", "GROUND"), ("res_93", "AA_ROOF", "ROOF"),
]
for bk, rl, cov in def_spots:
    _DS_RT.deploy_defender(bk, rl, free=True, is_alife=True, cover_mode=cov)

_DS_SOLDIER_ACTS = []
for d in _DS_RT.defenders:
    for sa in d.get("soldiers", []):
        if sa:
            _DS_SOLDIER_ACTS.append(sa)

# Add visible street-level patrols along avenues & intersections in all 6 districts
_used_sol = set(_DS_SOLDIER_ACTS)
street_patrol_xy = [
    (29800.0, -25200.0, 140.0), (27500.0, -22500.0, 90.0),
    (2500.0, -32000.0, -90.0), (-5500.0, -29500.0, 45.0),
    (18000.0, 2000.0, 180.0), (22000.0, 17500.0, -45.0),
    (-3500.0, 2000.0, 30.0), (-8500.0, -6500.0, 110.0),
    (-26500.0, 4500.0, 0.0), (-25800.0, 16500.0, 75.0),
    (-11000.0, 29000.0, -30.0), (-16500.0, 34500.0, 160.0),
]
for sx_p, sy_p, syaw_p in street_patrol_xy:
    sa = next((s for s in _DS_RT.pool_soldier if s not in _used_sol), None)
    if not sa:
        continue
    _used_sol.add(sa)
    wx, wy = sx_p + _DS_RT.sx, sy_p + _DS_RT.sy
    wz = _DS_RT._fast_ground_z(wx, wy)
    _DS_RT._show(sa)
    sa.set_actor_location_and_rotation(unreal.Vector(wx, wy, wz), unreal.Rotator(0.0, 0.0, syaw_p), False, True)
    _DS_SOLDIER_ACTS.append(sa)

# Deploy vehicles (cls=7) on avenues across districts
_DS_VEHICLES = []
veh_specs = [
    (_DS_RT.pool_btr, (-26200.0,  2200.0,  90.0), _udr.REAL_ASSET_SPECS["BTR_APC"]),
    (_DS_RT.pool_btr, (-10500.0,  2800.0,  50.0), _udr.REAL_ASSET_SPECS["BTR_APC"]),
    (_DS_RT.pool_btr, ( 18500.0,  8500.0, -90.0), _udr.REAL_ASSET_SPECS["BTR_APC"]),
    (_DS_RT.pool_btr, ( -6500.0, 33800.0,   0.0), _udr.REAL_ASSET_SPECS["BTR_APC"]),
    (_DS_RT.pool_ugv, ( -4000.0,-31200.0, 180.0), _udr.REAL_ASSET_SPECS["UGV_GROUND"]),
    (_DS_RT.pool_ugv, ( 13500.0,-16500.0, 135.0), _udr.REAL_ASSET_SPECS["UGV_GROUND"]),
    (_DS_RT.pool_ugv, (  4500.0, 16500.0,  45.0), _udr.REAL_ASSET_SPECS["UGV_GROUND"]),
    (_DS_RT.pool_arty_truck, (22500.0, -21500.0, 130.0), _udr.REAL_ASSET_SPECS["ARTY_TRUCK"]),
]
used_v = set()
for pool_v, (rx, ry, vyaw), spec in veh_specs:
    act = next((a for a in pool_v if a not in used_v), None)
    if not act:
        continue
    used_v.add(act)
    wx, wy = rx + _DS_RT.sx, ry + _DS_RT.sy
    wz = _DS_RT._fast_ground_z(wx, wy) + spec["z_offset_cm"]
    _DS_RT._show(act)
    act.set_actor_location_and_rotation(unreal.Vector(wx, wy, wz), unreal.Rotator(0.0, 0.0, vyaw + spec["yaw_offset_deg"]), False, True)
    _DS_VEHICLES.append(act)

# Deploy airborne enemy drones (cls=8) across districts
_DS_DRONES = []
drone_spots = [
    (_DS_RT.pool_general, (  1500.0,  -4500.0, 5200.0, 45.0)),
    (_DS_RT.pool_leader,  ( 21000.0, -19500.0, 3400.0, 120.0)),
    (_DS_RT.pool_leader,  (-16500.0,   8500.0, 3200.0, -40.0)),
    (_DS_RT.pool_leader,  ( -6000.0,  28500.0, 3100.0, 25.0)),
    (_DS_RT.pool_loiter,  (  6500.0, -28000.0, 3600.0, -110.0)),
    (_DS_RT.pool_loiter,  ( 16500.0,   5500.0, 2900.0, 15.0)),
    (_DS_RT.pool_loiter,  ( -5000.0, -10500.0, 2700.0, 75.0)),
    (_DS_RT.pool_fpv,     ( 26500.0, -23500.0, 2100.0, -150.0)),
    (_DS_RT.pool_fpv,     (-22500.0,  16000.0, 2200.0, 10.0)),
    (_DS_RT.pool_fpv,     (  9500.0,  19500.0, 2000.0, -60.0)),
]
used_dr = set()
for pool_d, (rx, ry, rz, dyaw) in drone_spots:
    act = next((a for a in pool_d if a not in used_dr), None)
    if not act:
        continue
    used_dr.add(act)
    wx, wy = rx + _DS_RT.sx, ry + _DS_RT.sy
    wz = _DS_RT._fast_ground_z(wx, wy) + rz
    _DS_RT._show(act)
    act.set_actor_location_and_rotation(unreal.Vector(wx, wy, wz), unreal.Rotator(4.0, -6.0, dyaw), False, True)
    _DS_DRONES.append(act)

# Deploy boats (cls=9) in Pripyat River Bay (D1)
_DS_BOATS = []
boat_spots = [
    (_DS_RT.pool_boat, (34250.0, -25500.0, 185.0), _udr.REAL_ASSET_SPECS["SUPPLY_BOAT"]),
    (_DS_RT.pool_usv,  (36200.0, -23200.0, 220.0), _udr.REAL_ASSET_SPECS["USV_NAVAL"]),
    (_DS_RT.pool_usv,  (38400.0, -27800.0, 155.0), _udr.REAL_ASSET_SPECS["USV_NAVAL"]),
]
used_bt = set()
for pool_b, (rx, ry, byaw), spec in boat_spots:
    act = next((a for a in pool_b if a not in used_bt), None)
    if not act:
        continue
    used_bt.add(act)
    wx, wy = rx + _DS_RT.sx, ry + _DS_RT.sy
    wz = _udr.RIVER_Z_CM + _DS_RT.sz + spec["z_offset_cm"]
    _DS_RT._show(act)
    act.set_actor_location_and_rotation(unreal.Vector(wx, wy, wz), unreal.Rotator(0.0, 0.0, byaw + spec["yaw_offset_deg"]), False, True)
    _DS_BOATS.append(act)

# Precompute 3D building corner lists per district for accurate clipped 2D district bboxes
_DIST_BLDGS = {{}}
for d_idx, ds in enumerate(_DIST_DATA["districts"]):
    b_entries = []
    for bk in ds["buildings"]:
        bm = _DIST_DATA["buildings"][bk]
        bcx, bcy, bgz = bm["center_ue4_cm"]
        w_cx, w_cy = bcx + _DS_RT.sx, bcy + _DS_RT.sy
        gz_b = bgz + _DS_RT.sz
        rz_b = _DS_RT.bldg_roof_z.get(bk, bgz + 1800.0) + _DS_RT.sz
        corners_3d = []
        for poly in bm["wing_polys_ue4_cm"]:
            for px_u, py_u in poly:
                corners_3d.append((px_u + _DS_RT.sx, py_u + _DS_RT.sy, gz_b))
                corners_3d.append((px_u + _DS_RT.sx, py_u + _DS_RT.sy, rz_b))
        b_entries.append({{"center": (w_cx, w_cy, 0.5 * (gz_b + rz_b)), "corners": corners_3d}})
    _DIST_BLDGS[d_idx] = b_entries

_CAP_REC = _DS_RT.sensor_recon
_RT_REC = unreal.RenderingLibrary.create_render_target2d(w_sim, 640, 360, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
_PP_VOL = next((pv for pv in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.PostProcessVolume) if pv), None)
_PP_BACKUP = {{}}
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
_THERM_SAVED_MATS = []
_ALL_COMBAT = (
    [(a, 6) for a in _DS_SOLDIER_ACTS]
    + [(a, 7) for a in _DS_VEHICLES]
    + [(a, 8) for a in _DS_DRONES]
    + [(a, 9) for a in _DS_BOATS]
)
_IGNORES = [a for a in (_DS_RT._drone_ignores + _DS_SOLDIER_ACTS + _DS_VEHICLES + _DS_DRONES + _DS_BOATS) if a]
_DS_META = []
print(f"RC_SCENE_READY=1 soldiers={{len(_DS_SOLDIER_ACTS)}} vehs={{len(_DS_VEHICLES)}} drones={{len(_DS_DRONES)}} boats={{len(_DS_BOATS)}}")
"""
        print(_exec_remote(r, "_v_rc_setup.py", setup_scene), flush=True)

        cap_helpers = r"""
import math, unreal
import fpv_acro_physics as fpv_phys

ASPECT = 16.0 / 9.0
BASE_HFOV = 78.0

def _hfov_vfov_for_zoom(zoom):
    th = math.tan(math.radians(0.5 * BASE_HFOV)) / max(1.0, float(zoom))
    hfov = 2.0 * math.degrees(math.atan(th))
    vfov = 2.0 * math.degrees(math.atan(th / ASPECT))
    return hfov, vfov

def _project_pt_raw(pt, cpos, cf, cr, cu, vfov, aspect):
    rx = pt[0] - cpos[0]
    ry = pt[1] - cpos[1]
    rz = pt[2] - cpos[2]
    zf = rx * cf[0] + ry * cf[1] + rz * cf[2]
    if zf < 30.0:
        return None
    xr = rx * cr[0] + ry * cr[1] + rz * cr[2]
    yu = rx * cu[0] + ry * cu[1] + rz * cu[2]
    tan_hv = math.tan(math.radians(0.5 * vfov))
    tan_hh = tan_hv * aspect
    ex = (xr / zf) / max(1e-5, tan_hh)
    ey = -(yu / zf) / max(1e-5, tan_hv)
    u = 0.5 + 0.5 * ex
    v = 0.5 + 0.5 * ey
    return (u, v, zf)

def _is_visible(cpos, tgt_pos, extra_ignore=None):
    ign = _IGNORES
    dx, dy, dz = tgt_pos[0] - cpos[0], tgt_pos[1] - cpos[1], tgt_pos[2] - cpos[2]
    d = math.sqrt(dx * dx + dy * dy + dz * dz)
    if d < 50.0:
        return True
    # Trace from camera to 92% of distance toward target center
    en = (cpos[0] + dx * 0.92, cpos[1] + dy * 0.92, cpos[2] + dz * 0.92)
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

def _label_frame(cpos, cf, cr, cu, vfov, zoom):
    boxes = []
    # 1) District labels (cls 0..5)
    for d_idx, b_entries in _DIST_BLDGS.items():
        us, vs = [], []
        centers_in = 0
        for be in b_entries:
            c3 = be["center"]
            dist_c = math.sqrt((c3[0] - cpos[0]) ** 2 + (c3[1] - cpos[1]) ** 2 + (c3[2] - cpos[2]) ** 2)
            if dist_c > 68000.0:
                continue
            pc = _project_pt_raw(c3, cpos, cf, cr, cu, vfov, ASPECT)
            if pc is None:
                continue
            if -0.08 <= pc[0] <= 1.08 and -0.08 <= pc[1] <= 1.08:
                centers_in += 1
            for cn in be["corners"]:
                p2 = _project_pt_raw(cn, cpos, cf, cr, cu, vfov, ASPECT)
                if p2 is not None:
                    us.append(p2[0])
                    vs.append(p2[1])
        if centers_in >= 1 and len(us) >= 4:
            u1 = max(0.01, min(0.99, min(us)))
            v1 = max(0.01, min(0.99, min(vs)))
            u2 = max(0.01, min(0.99, max(us)))
            v2 = max(0.01, min(0.99, max(vs)))
            bw = u2 - u1
            bh = v2 - v1
            if bw >= 0.14 and bh >= 0.14 and (bw * bh) >= 0.025:
                boxes.append([int(d_idx), round(0.5 * (u1 + u2), 5), round(0.5 * (v1 + v2), 5), round(bw, 5), round(bh, 5)])

    # 2) Combat objects (cls 6..9) via exact 3D UE4 ActorBounds 8 corners
    max_obj_dist = 42000.0 if zoom >= 2.5 else 24000.0
    for act, cls_id in _ALL_COMBAT:
        if not act:
            continue
        org, ext = act.get_actor_bounds(False)
        ox, oy, oz = float(org.x), float(org.y), float(org.z)
        ex, ey, ez = max(35.0, float(ext.x)), max(35.0, float(ext.y)), max(45.0, float(ext.z))
        dist_a = math.sqrt((ox - cpos[0]) ** 2 + (oy - cpos[1]) ** 2 + (oz - cpos[2]) ** 2)
        if dist_a > max_obj_dist or dist_a < 180.0:
            continue
        pc_o = _project_pt_raw((ox, oy, oz), cpos, cf, cr, cu, vfov, ASPECT)
        if pc_o is None or not (0.01 <= pc_o[0] <= 0.99 and 0.01 <= pc_o[1] <= 0.99):
            continue
        us, vs = [], []
        for sx_c in (-1.0, 1.0):
            for sy_c in (-1.0, 1.0):
                for sz_c in (-1.0, 1.0):
                    p8 = _project_pt_raw((ox + sx_c * ex, oy + sy_c * ey, oz + sz_c * ez), cpos, cf, cr, cu, vfov, ASPECT)
                    if p8 is not None:
                        us.append(p8[0])
                        vs.append(p8[1])
        if len(us) < 4:
            continue
        u1 = max(0.005, min(0.995, min(us)))
        v1 = max(0.005, min(0.995, min(vs)))
        u2 = max(0.005, min(0.995, max(us)))
        v2 = max(0.005, min(0.995, max(vs)))
        bw = u2 - u1
        bh = v2 - v1
        if bw < 0.012 or bh < 0.014 or bw > 0.85 or bh > 0.85:
            continue
        if not _is_visible(cpos, (ox, oy, oz + 0.15 * ez)):
            continue
        boxes.append([int(cls_id), round(0.5 * (u1 + u2), 5), round(0.5 * (v1 + v2), 5), round(bw, 5), round(bh, 5)])
    return boxes

def _apply_thermal_mode(enable):
    if enable:
        th_props = {{
            "override_color_saturation": True,
            "color_saturation": unreal.Vector4(0.0, 0.0, 0.0, 1.0),
            "override_color_contrast": True,
            "color_contrast": unreal.Vector4(1.18, 1.18, 1.18, 1.0),
            "override_color_gamma": True,
            "color_gamma": unreal.Vector4(1.12, 1.12, 1.12, 1.0),
            "override_scene_color_tint": True,
            "scene_color_tint": unreal.LinearColor(0.95, 0.98, 0.96, 1.0),
            "override_auto_exposure_bias": True,
            "auto_exposure_bias": 1.25,
            "override_vignette_intensity": True,
            "vignette_intensity": 0.30,
        }}
        if _PP_VOL:
            pps = _PP_VOL.get_editor_property("settings")
            for k, v in th_props.items():
                try: pps.set_editor_property(k, v)
                except Exception: pass
            _CAP_REC.capture_component2d.post_process_settings = pps
            _CAP_REC.capture_component2d.post_process_blend_weight = 1.0
        if _WARM_MAT and not _THERM_SAVED_MATS:
            seen = set()
            for act, _ in _ALL_COMBAT:
                if not act: continue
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
            except Exception:
                pass
        _THERM_SAVED_MATS.clear()
        if _PP_VOL and _PP_BACKUP:
            pps = _PP_VOL.get_editor_property("settings")
            for k, v in _PP_BACKUP.items():
                try: pps.set_editor_property(k, v)
                except Exception: pass
            _CAP_REC.capture_component2d.post_process_settings = pps
"""
        # Fix double-braces in cap_helpers since cap_helpers wasn't an f-string!
        cap_helpers = cap_helpers.replace("{{", "{").replace("}}", "}")
        _exec_remote(r, "_v_rc_helpers.py", cap_helpers)

        total_frames = n_day + n_therm
        for st in range(0, total_frames, 90):
            en = min(total_frames, st + 90)
            batch_code = f"""
import math, random, unreal
import fpv_acro_physics as fpv_phys
w_sim = unreal.EditorLevelLibrary.get_pie_worlds(False)[0]
rng = random.Random(5500 + {st})
n_day_lim = {n_day}
dist_list = _DIST_DATA["districts"]
comb_list = [x for x in _ALL_COMBAT if x[0] is not None]

# Slightly jitter drone altitudes/yaws periodically so drone poses vary naturally
for idx in range({st}, {en}):
    is_therm = (idx >= n_day_lim)
    if idx == n_day_lim:
        _apply_thermal_mode(True)
    if is_therm:
        tod = "DAY"
    else:
        r_tod = idx % 20
        tod = "DAY" if r_tod < 12 else ("MORNING" if r_tod < 17 else "NIGHT")
    _DS_RT.apply_time_of_day(tod, instant=True)

    # Choose camera framing regime: 45% overview (1.0-2.5x), 35% mid-zoom (2.0-5.5x), 20% high-zoom (5.0-10.0x)
    reg = idx % 20
    if reg < 9:
        # District/street panorama covering 1-3 neighborhoods
        ds = dist_list[idx % len(dist_list)]
        tx = ds["center_ue4_cm"][0] + _DS_RT.sx + rng.uniform(-5500.0, 5500.0)
        ty = ds["center_ue4_cm"][1] + _DS_RT.sy + rng.uniform(-5500.0, 5500.0)
        tz = _DS_RT._fast_ground_z(tx, ty) + rng.uniform(300.0, 1400.0)
        zoom = rng.uniform(1.0, 2.45)
        alt_cm = rng.uniform(5800.0, 15500.0)
        hor_cm = rng.uniform(4500.0, 14500.0)
    elif reg < 16:
        # Mid-zoom tactical over combat units + district landmarks
        if (idx % 3 != 0) and comb_list:
            tgt_a, _ = comb_list[idx % len(comb_list)]
            org, _ = tgt_a.get_actor_bounds(False)
            tx, ty, tz = float(org.x) + rng.uniform(-1600.0, 1600.0), float(org.y) + rng.uniform(-1600.0, 1600.0), float(org.z)
        else:
            ds = dist_list[idx % len(dist_list)]
            tx = ds["center_ue4_cm"][0] + _DS_RT.sx + rng.uniform(-3500.0, 3500.0)
            ty = ds["center_ue4_cm"][1] + _DS_RT.sy + rng.uniform(-3500.0, 3500.0)
            tz = _DS_RT._fast_ground_z(tx, ty) + rng.uniform(200.0, 1200.0)
        zoom = rng.uniform(2.0, 5.5)
        alt_cm = rng.uniform(3600.0, 9800.0)
        hor_cm = rng.uniform(3800.0, 11500.0)
    else:
        # High-zoom optical 5.0x-10.0x locked on combat unit or landmark
        if comb_list:
            tgt_a, _ = comb_list[(idx * 7) % len(comb_list)]
            org, _ = tgt_a.get_actor_bounds(False)
            tx, ty, tz = float(org.x) + rng.uniform(-450.0, 450.0), float(org.y) + rng.uniform(-450.0, 450.0), float(org.z)
        else:
            ds = dist_list[idx % len(dist_list)]
            tx = ds["center_ue4_cm"][0] + _DS_RT.sx
            ty = ds["center_ue4_cm"][1] + _DS_RT.sy
            tz = _DS_RT._fast_ground_z(tx, ty) + 800.0
        zoom = rng.uniform(5.0, 10.0)
        alt_cm = rng.uniform(3000.0, 10500.0)
        hor_cm = rng.uniform(6500.0, 19500.0)

    az = rng.uniform(0.0, 2.0 * math.pi)
    cx = max(-34000.0 + _DS_RT.sx, min(46000.0 + _DS_RT.sx, tx + math.cos(az) * hor_cm))
    cy = max(-42000.0 + _DS_RT.sy, min(45000.0 + _DS_RT.sy, ty + math.sin(az) * hor_cm))
    cz = max(_DS_RT._fast_ground_z(cx, cy) + 2600.0, min(16800.0 + _DS_RT.sz, tz + alt_cm))

    dx, dy, dz = tx - cx, ty - cy, tz - cz
    cp = max(-76.0, min(-16.0, -math.degrees(math.atan2(-dz, max(1.0, math.hypot(dx, dy))))))
    cyaw = math.degrees(math.atan2(dy, dx))
    croll = rng.uniform(-2.0, 2.0)

    hfov, vfov = _hfov_vfov_for_zoom(zoom)
    _CAP_REC.capture_component2d.fov_angle = hfov
    cpos = (cx, cy, cz)
    cf, cr, cu = fpv_phys.basis_from_ue4_rpy(croll, cp, cyaw)
    _CAP_REC.set_actor_location_and_rotation(unreal.Vector(*cpos), unreal.Rotator(croll, cp, cyaw), False, True)
    _CAP_REC.capture_component2d.capture_scene()
    fn = f"rc_{{idx:04d}}.png"
    unreal.RenderingLibrary.export_render_target(w_sim, _RT_REC, {RAW_CAP_DIR.as_posix()!r}, fn)
    boxes = _label_frame(cpos, cf, cr, cu, vfov, zoom)
    _DS_META.append({{"file": fn, "thermal": bool(is_therm), "tod": tod, "zoom": round(zoom, 2), "boxes": boxes}})

print(f"RC_CAP_BATCH={{len(_DS_META)}}/{total_frames}")
"""
            print(_exec_remote(r, f"_v_rc_cap_{st}.py", batch_code), flush=True)

        meta_path = RAW_CAP_DIR / "meta.json"
        _exec_remote(
            r,
            "_v_rc_finish.py",
            f"""
import json
_apply_thermal_mode(False)
with open({meta_path.as_posix()!r}, "w", encoding="utf-8") as _f:
    json.dump(_DS_META, _f)
try:
    _DS_RT.cmd_sock.close()
    _DS_RT.hud_send_sock.close()
    if getattr(_DS_RT, "coproc_sock", None): _DS_RT.coproc_sock.close()
except Exception:
    pass
_DS_RT = None
print("RC_META_SAVED_OK=1")
""",
        )
    finally:
        r.stop()

    spb.run_reset()
    time.sleep(0.6)
    r_g = spb._open_remote()
    try:
        r_g.run_command(
            f"import unreal\n_we = unreal.EditorLevelLibrary.get_editor_world()\nif _we:\n"
            f"    _we.get_world_settings().set_editor_property('default_game_mode', None)\n"
            f"    unreal.EditorLevelLibrary.editor_set_game_view(False)\n"
            f"    for _cv in {ld.RESTORE_EDITOR_CVARS!r}:\n        unreal.SystemLibrary.execute_console_command(_we, _cv)",
            unattended=True,
            exec_mode=spb.ue_remote.MODE_EXEC_FILE,
            raise_on_failure=False,
        )
    finally:
        r_g.stop()

    ue4_procs = _shutdown_ue4_cleanly()
    print(f"RC_UE4_SHUTDOWN UE4_PROCS={ue4_procs}", flush=True)

    meta = json.loads((RAW_CAP_DIR / "meta.json").read_text(encoding="utf-8"))
    day_items = [m for m in meta if not m["thermal"]]
    therm_items = [m for m in meta if m["thermal"]]

    cls_counts = [0] * len(CLASS_NAMES)
    sanity_day = []
    sanity_therm = []

    def _export_items(items: List[dict], rng_seed: int, is_th: bool) -> Tuple[int, int]:
        n_tr = n_va = 0
        rng_loc = random.Random(rng_seed)
        indices = list(range(len(items)))
        rng_loc.shuffle(indices)
        n_val_target = max(1, int(round(len(items) * 0.17)))
        val_set = set(indices[:n_val_target])
        for i, item in enumerate(items):
            split = "val" if i in val_set else "train"
            if split == "val":
                n_va += 1
            else:
                n_tr += 1
            bgr = cv2.imread(str(RAW_CAP_DIR / item["file"]), cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            if is_th:
                # Match `recon_yolo_live.py` thermal preprocessing 1-to-1 (neutral 3-ch grayscale)
                gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
            stem = Path(item["file"]).stem
            rel_img = Path(split) / f"{stem}.jpg"
            rel_lbl = Path(split) / f"{stem}.txt"
            cv2.imwrite(str(DS_OUT_DIR / "images" / rel_img), bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
            lines = []
            for b in item["boxes"]:
                cid = int(b[0])
                cls_counts[cid] += 1
                lines.append(f"{cid} {b[1]:.5f} {b[2]:.5f} {b[3]:.5f} {b[4]:.5f}")
            (DS_OUT_DIR / "labels" / rel_lbl).write_text("\n".join(lines), encoding="utf-8")

            rec = {
                "rel_img": rel_img,
                "rel_lbl": rel_lbl,
                "mode": "FLIR" if is_th else "DAY",
                "zoom": item["zoom"],
                "tod": item["tod"],
            }
            if is_th and len(sanity_therm) < 3 and len(item["boxes"]) >= 2:
                sanity_therm.append(rec)
            elif (not is_th) and len(sanity_day) < 3 and len(item["boxes"]) >= 2:
                sanity_day.append(rec)
        return n_tr, n_va

    tr_d, va_d = _export_items(day_items, 101, False)
    tr_t, va_t = _export_items(therm_items, 202, True)

    names_yaml = "\n".join(f"  {i}: {nm}" for i, nm in enumerate(CLASS_NAMES))
    (DS_OUT_DIR / "data.yaml").write_text(
        f"path: {DS_OUT_DIR.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n{names_yaml}\n",
        encoding="utf-8",
    )

    _draw_gt_montage(sanity_day + sanity_therm, DS_OUT_DIR / "images", DS_OUT_DIR / "labels", SANITY_PNG, title_prefix="GT")
    shutil.rmtree(RAW_CAP_DIR, ignore_errors=True)
    for sc_f in spb.SCRIPTS_TMP.glob("_v_rc_*.py"):
        try:
            sc_f.unlink()
        except Exception:
            pass

    print("CLASS_COUNTS:", {CLASS_NAMES[i]: cls_counts[i] for i in range(len(CLASS_NAMES))}, flush=True)
    print(f"PRIPYAT_RECON_CITY_CAPTURE_OK=1 train={tr_d + tr_t} val={va_d + va_t} sanity={SANITY_PNG}", flush=True)
    return (tr_d + tr_t, va_d + va_t)


def train_model(epochs: int = 35, batch: int = 8) -> float:
    ue4_procs = _shutdown_ue4_cleanly()
    assert ue4_procs == 0, f"Close UE4Editor before CUDA training (UE4_PROCS={ue4_procs})"
    assert BASE_YOLO_PT.exists(), f"Missing base model {BASE_YOLO_PT}"
    assert (DS_OUT_DIR / "data.yaml").exists(), f"Missing dataset {DS_OUT_DIR / 'data.yaml'}"

    out_run = OUT_MODEL_PROJECT / RUN_NAME
    if out_run.exists():
        shutil.rmtree(out_run, ignore_errors=True)

    print(f"[TRAIN] Training 10-class Recon City YOLOv8 on {'CUDA' if torch.cuda.is_available() else 'CPU'} (fliplr=0.0)...", flush=True)
    model = ultralytics.YOLO(str(BASE_YOLO_PT))
    res = model.train(
        data=str(DS_OUT_DIR / "data.yaml"),
        epochs=int(epochs),
        imgsz=512,
        batch=int(batch),
        device=0 if torch.cuda.is_available() else "cpu",
        workers=0,
        patience=15,
        project=str(OUT_MODEL_PROJECT),
        name=RUN_NAME,
        exist_ok=True,
        fliplr=0.0,
        flipud=0.0,
        hsv_h=0.015,
        hsv_s=0.35,
        hsv_v=0.35,
        verbose=False,
    )

    best_pt = OUT_MODEL_PROJECT / RUN_NAME / "weights" / "best.pt"
    assert best_pt.exists(), f"Trained weights missing at {best_pt}"

    best_mdl = ultralytics.YOLO(str(best_pt))
    val_res = best_mdl.val(
        data=str(DS_OUT_DIR / "data.yaml"),
        split="val",
        imgsz=512,
        batch=int(batch),
        device=0 if torch.cuda.is_available() else "cpu",
        workers=0,
        verbose=False,
    )
    box_m = getattr(val_res, "box", None)
    map50 = float(getattr(box_m, "map50", 0.0) or 0.0)
    map50_95 = float(getattr(box_m, "map", 0.0) or 0.0)
    raw_ap = getattr(box_m, "ap50", None)
    ap_cls = list(raw_ap) if raw_ap is not None else []
    raw_ci = getattr(box_m, "ap_class_index", None)
    cls_idxs = list(raw_ci) if raw_ci is not None else list(range(len(ap_cls)))
    per_cls = {CLASS_NAMES[int(ci)]: round(float(ap), 3) for ci, ap in zip(cls_idxs, ap_cls) if int(ci) < len(CLASS_NAMES)}
    print("PER_CLASS_MAP50:", per_cls, flush=True)

    # Render 2x3 unseen validation predictions (3 Day + 3 FLIR)
    val_imgs = sorted((DS_OUT_DIR / "images" / "val").glob("*.jpg"))
    day_vals = [p for p in val_imgs if int(p.stem.split("_")[1]) < 432]
    th_vals = [p for p in val_imgs if int(p.stem.split("_")[1]) >= 432]
    pick = (day_vals[:: max(1, len(day_vals) // 3)][:3] + th_vals[:: max(1, len(th_vals) // 3)][:3])[:6]
    pred_tiles = []
    for p in pick:
        im = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if im is None:
            continue
        pr = best_mdl.predict(im, imgsz=512, conf=0.25, iou=0.50, device=0 if torch.cuda.is_available() else "cpu", verbose=False)
        for bx in (pr[0].boxes if pr else []):
            x1, y1, x2, y2 = [int(round(v)) for v in bx.xyxy[0].tolist()]
            cid = int(bx.cls[0])
            cf = float(bx.conf[0])
            col = CLS_COLORS_BGR.get(cid, (255, 255, 255))
            cv2.rectangle(im, (x1, y1), (x2, y2), col, 1 if cid < 6 else 2)
            lbl = f"{CLASS_NAMES[cid]} {cf:.2f}" if cid < len(CLASS_NAMES) else f"{cid} {cf:.2f}"
            cv2.putText(im, lbl, (max(2, x1 + 3), max(14, y1 + 14 if cid < 6 else y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1)
        pred_tiles.append(cv2.resize(im, (480, 270)))
    while len(pred_tiles) < 6:
        pred_tiles.append(np.zeros((270, 480, 3), dtype=np.uint8))
    grid_p = np.vstack((np.hstack(pred_tiles[:3]), np.hstack(pred_tiles[3:6])))
    VAL_PREDS_PNG.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(VAL_PREDS_PNG), grid_p)

    print(f"PRIPYAT_RECON_CITY_TRAIN_OK=1 map50={map50:.3f} map50_95={map50_95:.3f} best={best_pt}", flush=True)
    return map50


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--capture-only", action="store_true")
    ap.add_argument("--train-only", action="store_true")
    ap.add_argument("--epochs", type=int, default=35)
    ap.add_argument("--batch", type=int, default=8)
    args = ap.parse_args()

    if args.capture_only:
        capture_dataset()
    elif args.train_only:
        train_model(epochs=args.epochs, batch=args.batch)
    else:
        capture_dataset()
        train_model(epochs=args.epochs, batch=args.batch)


if __name__ == "__main__":
    main()
