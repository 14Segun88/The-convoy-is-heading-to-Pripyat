# -*- coding: utf-8 -*-
r"""
Merges the user's manual P6 screenshots (`D:\drone_ai_demos\p6_recon_manual_batch1\p6_manual_*.jpg`)
with screenshots from the previous training (`D:\drone_ai_demos\datasets\pripyat_recon_city_v1`),
auto-prelabels the user's manual frames using live UE 4.27 P6 garrison geometry + thermal blob
snapping, remaps previous labels into the 9 Stage-1 P6 classes, and builds a 6-panel visual preview.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

ROOT_DIR = Path(r"c:\Users\123\Desktop\Наталья проф")
DEF_DIR = ROOT_DIR / "pripyat_defense"
SIM_DIR = ROOT_DIR / "airsim_sim"
DRONE_AI_DIR = ROOT_DIR / "drone_ai"
for p in (str(DEF_DIR), str(SIM_DIR), str(DRONE_AI_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import launch_fps_defense as lfd
import strike_pripyat_building as spb
from p6_recon_capture import DEFAULT_MANUAL_DIR, ensure_manual_batch_dir
from src.detection.yolo_labeler import load_classes, load_yolo_boxes, render_labeler_frame

BACKUP_DIR = Path(r"D:\drone_ai_demos\p6_recon_manual_batch1_raw_backup")
PREV_DS_DIR = Path(r"D:\drone_ai_demos\datasets\pripyat_recon_city_v1")
DISTRICTS_JSON = DEF_DIR / "pripyat_districts.json"
ART_DIR = Path(r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864")
SCRATCH_DIR = ART_DIR / "scratch"
PROJ_JSON = SCRATCH_DIR / "p6_manual_ue4_proj.json"
PREVIEW_PNG = SCRATCH_DIR / "merged_p6_batch_preview.png"


def _backup_raw_manual(manual_dir: Path) -> None:
    if BACKUP_DIR.exists():
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    for pat in ("p6_manual_*.jpg", "p6_manual_*.meta.json", "classes.txt"):
        for src in sorted(manual_dir.glob(pat)):
            shutil.copy2(src, BACKUP_DIR / src.name)


def _export_ue4_projections(manual_dir: Path) -> List[dict]:
    meta_records: List[dict] = []
    for img_p in sorted(manual_dir.glob("p6_manual_*.jpg")):
        mp = img_p.with_suffix(".meta.json")
        if not mp.exists():
            continue
        m = json.loads(mp.read_text(encoding="utf-8"))
        m["file"] = img_p.name
        meta_records.append(m)
    if not meta_records:
        raise RuntimeError(f"No p6_manual_*.meta.json found in {manual_dir}")

    stage0_end_pie = """
import unreal
if unreal.EditorLevelLibrary.get_pie_worlds(False):
    unreal.EditorLevelLibrary.editor_end_play()
    print("MERGE_STAGE0_ENDED_PIE=1")
else:
    print("MERGE_STAGE0_NO_PIE=1")
"""

    stage1_boot = f"""
import importlib, sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import pripyat_60hz_core as _p60
import fps_player_ak47 as _fpa
import recon_drone_player as _rdp
import p6_sandbox_setup as _p6s
import ue4_defense_runtime as _udr
for _m in (_p60, _fpa, _rdp, _p6s, _udr):
    importlib.reload(_m)

_p60.init_60hz_pool_in_editor()
_udr.init_defense_pool_in_editor(fps_mode=True, sandbox_p6_mode=True)
w_ed = unreal.EditorLevelLibrary.get_editor_world()
w_ed.get_world_settings().set_editor_property("default_game_mode", unreal.GameModeBase)
unreal.EditorLevelLibrary.editor_set_game_view(True)
unreal.EditorLevelLibrary.editor_play_simulate()
print("MERGE_STAGE1_BOOTED_OK=1")
"""

    stage2_export = f"""
import json, math, unreal
worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
if not worlds:
    raise RuntimeError("No PIE/Simulate world active!")
w_sim = worlds[0]
import ue4_defense_runtime as _udr
_RT = _udr.PripyatDefenseRuntime(w_sim, fps_mode=True, sandbox_p6_mode=True)

with open({DISTRICTS_JSON.as_posix()!r}, "r", encoding="utf-8") as _df:
    _DIST_DATA = json.load(_df)

_P6_DIST = next(d for d in _DIST_DATA["districts"] if d["id"] == "D6_south_market")
_BLDG_CAT_CLS = {{"highrise_9": 0, "wide_building": 1, "landmark": 2}}
_P6_BLDGS = []
for bk in _P6_DIST["buildings"]:
    bm = _DIST_DATA["buildings"].get(bk)
    if not bm:
        continue
    cls_i = _BLDG_CAT_CLS.get(bm["category"], 1)
    cx, cy, _ = bm["center_ue4_cm"]
    bi_eng = _RT.destr_eng.all_coords.get(bk)
    gz_b = (float(bi_eng["building_center_ue4_cm"][2]) + _RT.sz) if bi_eng else _RT._fast_ground_z(cx + _RT.sx, cy + _RT.sy)
    rz_b = (_RT.bldg_roof_z.get(bk, gz_b + 2800.0) + _RT.sz) if bi_eng else (gz_b + float(bm.get("height_m", 24.0)) * 100.0)
    c3 = []
    for poly in bm["wing_polys_ue4_cm"]:
        for px_u, py_u in poly:
            c3.append((px_u + _RT.sx, py_u + _RT.sy, gz_b))
            c3.append((px_u + _RT.sx, py_u + _RT.sy, rz_b))
    _P6_BLDGS.append({{"key": bk, "cls": cls_i, "center": (cx + _RT.sx, cy + _RT.sy, 0.5 * (gz_b + rz_b)), "roof_z": rz_b, "corners": c3}})

_P6_UNITS = []
for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.Actor):
    if not a:
        continue
    ts = set(str(t) for t in a.tags)
    if "P6Sandbox" not in ts:
        continue
    cls_i = -1
    if "P6_Soldier" in ts: cls_i = 3
    elif "P6_BuildingAA" in ts: cls_i = 4
    elif "P6_ToyotaAA" in ts: cls_i = 5
    elif "P6_Vulcan" in ts: cls_i = 6
    elif "P6_StugnaP" in ts: cls_i = 7
    if cls_i < 0:
        continue
    loc = a.get_actor_location()
    if loc.z <= -5000.0:
        continue
    org, ext = a.get_actor_bounds(False)
    _P6_UNITS.append((
        cls_i,
        float(org.x), float(org.y), float(org.z),
        max(35.0, float(ext.x)), max(35.0, float(ext.y)), max(45.0, float(ext.z)),
    ))

_IGNORES = [a for a in _RT._drone_ignores if a]
for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.Actor):
    if a and ("P6Sandbox" in set(str(t) for t in a.tags)):
        _IGNORES.append(a)

def _cam_basis(yaw_d, pitch_d):
    yr = math.radians(yaw_d)
    pr = math.radians(pitch_d)
    cy, sy = math.cos(yr), math.sin(yr)
    cp, sp = math.cos(pr), math.sin(pr)
    fwd = (cy * cp, sy * cp, sp)
    rgt = (-sy, cy, 0.0)
    up = (
        fwd[1] * rgt[2] - fwd[2] * rgt[1],
        fwd[2] * rgt[0] - fwd[0] * rgt[2],
        fwd[0] * rgt[1] - fwd[1] * rgt[0],
    )
    return fwd, rgt, up

def _cam_ratios(pt, cpos, cf, cr, cu):
    rx, ry, rz = pt[0] - cpos[0], pt[1] - cpos[1], pt[2] - cpos[2]
    zf = rx * cf[0] + ry * cf[1] + rz * cf[2]
    if zf < 60.0:
        return None
    xr = rx * cr[0] + ry * cr[1] + rz * cr[2]
    yu = rx * cu[0] + ry * cu[1] + rz * cu[2]
    return [round(xr / zf, 5), round(yu / zf, 5)]

def _is_vis(cpos, tgt):
    dx, dy, dz = tgt[0] - cpos[0], tgt[1] - cpos[1], tgt[2] - cpos[2]
    if math.sqrt(dx * dx + dy * dy + dz * dz) < 90.0:
        return True
    en = (cpos[0] + dx * 0.90, cpos[1] + dy * 0.90, cpos[2] + dz * 0.90)
    hw = unreal.SystemLibrary.line_trace_single(
        w_sim, unreal.Vector(*cpos), unreal.Vector(*en),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False, _IGNORES, unreal.DrawDebugTrace.NONE, True,
    )
    return hw is None

_POSES = json.loads({json.dumps(json.dumps(meta_records, ensure_ascii=False))})
_OUT = []
for pm in _POSES:
    cx = float(pm["x"]) + _RT.sx
    cy = float(pm["y"]) + _RT.sy
    gz = _RT._fast_ground_z(cx, cy)
    cz = gz + float(pm["agl_m"]) * 100.0
    cpos = (cx, cy, cz)
    cf, cr, cu = _cam_basis(float(pm["yaw"]), float(pm["pitch"]))
    hfov = float(pm.get("fov", 78.0))
    zoom = float(pm.get("zoom", 1.0))

    b_items = []
    for be in _P6_BLDGS:
        db = math.sqrt((be["center"][0] - cx)**2 + (be["center"][1] - cy)**2 + (be["center"][2] - cz)**2)
        if db > 62000.0:
            continue
        crs = []
        for c3 in be["corners"]:
            rr = _cam_ratios(c3, cpos, cf, cr, cu)
            if rr is not None:
                crs.append(rr)
        if len(crs) < 4:
            continue
        vis_b = _is_vis(cpos, be["center"]) or _is_vis(cpos, (be["center"][0], be["center"][1], be["roof_z"]))
        b_items.append({{"cls": be["cls"], "key": be["key"], "vis": bool(vis_b), "ratios": crs}})

    u_items = []
    max_ud = 38000.0 if zoom >= 2.0 else 22000.0
    for cls_i, ox, oy, oz, ex, ey, ez in _P6_UNITS:
        du = math.sqrt((ox - cx)**2 + (oy - cy)**2 + (oz - cz)**2)
        if du > max_ud or du < 140.0:
            continue
        c_rat = _cam_ratios((ox, oy, oz), cpos, cf, cr, cu)
        if c_rat is None:
            continue
        th_rough = math.tan(math.radians(0.5 * hfov)) * 1.15
        if abs(c_rat[0]) > th_rough or abs(c_rat[1]) > th_rough:
            continue
        vis_u = _is_vis(cpos, (ox, oy, oz + 0.15 * ez))
        u_rats = []
        for sx_c in (-1.0, 1.0):
            for sy_c in (-1.0, 1.0):
                for sz_c in (-1.0, 1.0):
                    rr = _cam_ratios((ox + sx_c * ex, oy + sy_c * ey, oz + sz_c * ez), cpos, cf, cr, cu)
                    if rr is not None:
                        u_rats.append(rr)
        if len(u_rats) >= 4:
            u_items.append({{"cls": cls_i, "vis": bool(vis_u), "center": c_rat, "ratios": u_rats}})

    _OUT.append({{
        "file": pm["file"],
        "hfov": hfov,
        "zoom": zoom,
        "thermal": bool(pm.get("thermal", False)),
        "bldgs": b_items,
        "units": u_items,
    }})

with open({PROJ_JSON.as_posix()!r}, "w", encoding="utf-8") as _of:
    json.dump(_OUT, _of)

if getattr(_RT, "fps_player", None):
    _RT.fps_player.cleanup()
_RT.cmd_sock.close()
_RT.hud_send_sock.close()
_RT.coproc_sock.close()
unreal.EditorLevelLibrary.editor_end_play()
print("MERGE_STAGE2_EXPORTED_OK=1 poses=" + str(len(_OUT)) + " units=" + str(len(_P6_UNITS)))
"""

    stage3_cleanup = f"""
import sys, unreal
for _p in ({DEF_DIR.as_posix()!r}, {SIM_DIR.as_posix()!r}):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import pripyat_60hz_core as _p60
_p60.reset_all_actors_in_editor()
for a in unreal.EditorLevelLibrary.get_all_level_actors():
    if not a:
        continue
    ts = set(str(t) for t in a.tags)
    if ("DefPool" in ts) or ("DefFPS" in ts) or ("P6Sandbox" in ts) or a.get_name().startswith("Def_"):
        unreal.EditorLevelLibrary.destroy_actor(a)
unreal.EditorLevelLibrary.select_nothing()
print("MERGE_STAGE3_CLEANUP_OK=1")
"""

    spb.SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
    r = lfd._ensure_ue4_remote()
    try:
        for idx, (tag, code) in enumerate([
            ("mr0", stage0_end_pie),
            ("mr1", stage1_boot),
            ("mr2", stage2_export),
            ("mr3", stage3_cleanup),
        ]):
            sp = spb.SCRIPTS_TMP / f"_v_{tag}.py"
            sp.write_text(code, encoding="utf-8")
            res = r.run_command(
                f"with open('{sp.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())",
                unattended=True,
                exec_mode=spb.ue_remote.MODE_EXEC_FILE,
                raise_on_failure=True,
            )
            for o in res.get("output", []):
                txt = o.get("output", "").strip()
                if txt:
                    print(txt, flush=True)
            time.sleep(2.5 if idx <= 1 else 1.2)
    finally:
        r.stop()
        for sp in spb.SCRIPTS_TMP.glob("_v_mr*.py"):
            try:
                sp.unlink()
            except Exception:
                pass

    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Stop-Process -Name UE4Editor -Force -ErrorAction SilentlyContinue"],
        capture_output=True, check=False,
    )
    time.sleep(1.5)
    prd = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Saved\Autosaves\PackageRestoreData.json")
    if prd.exists():
        prd.unlink()

    return json.loads(PROJ_JSON.read_text(encoding="utf-8"))


def _calibrate_projection(proj_frames: List[dict], manual_dir: Path) -> Tuple[float, float]:
    """Finds (aspect, cy_off) that best aligns projected visible units with bright FLIR thermal blobs."""
    pts = []
    for fr in proj_frames:
        if not fr.get("thermal"):
            continue
        im = cv2.imread(str(manual_dir / fr["file"]), cv2.IMREAD_GRAYSCALE)
        if im is None:
            continue
        ih, iw = im.shape
        thh = math.tan(math.radians(0.5 * float(fr["hfov"])))
        for u in fr["units"]:
            if u["vis"]:
                pts.append((im, iw, ih, thh, u["center"][0], u["center"][1]))

    best_aspect = 16.0 / 9.0
    best_cy_off = 0.0
    best_score = -1.0
    for step in range(148, 194, 4):
        asp = step / 100.0
        for cy_i in range(-30, 31, 5):
            cy_off = cy_i / 1000.0
            score = 0.0
            for im, iw, ih, thh, rx_r, ry_r in pts:
                thv = thh / asp
                pu = 0.5 + 0.5 * rx_r / max(1e-5, thh)
                pv = 0.5 + cy_off - 0.5 * ry_r / max(1e-5, thv)
                if not (0.03 <= pu <= 0.97 and 0.03 <= pv <= 0.97):
                    continue
                px, py = int(round(pu * iw)), int(round(pv * ih))
                patch = im[max(0, py - 7) : min(ih, py + 8), max(0, px - 7) : min(iw, px + 8)]
                if patch.size > 0:
                    mx = float(patch.max())
                    if mx >= 218.0:
                        score += 2.0
                    elif mx >= 185.0:
                        score += 0.5
            if score > best_score:
                best_score = score
                best_aspect = asp
                best_cy_off = cy_off
    print(f"CALIBRATED_PROJ aspect={best_aspect:.2f} cy_off={best_cy_off:+.3f} thermal_score={best_score:.1f}", flush=True)
    return best_aspect, best_cy_off


def _find_thermal_blobs(gray: np.ndarray) -> List[Tuple[float, float, int, int, int, int]]:
    mask = (gray >= 214).astype(np.uint8)
    n_lbl, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    blobs = []
    for li in range(1, int(n_lbl)):
        area = int(stats[li, cv2.CC_STAT_AREA])
        if area < 8 or area > 9500:
            continue
        x = int(stats[li, cv2.CC_STAT_LEFT])
        y = int(stats[li, cv2.CC_STAT_TOP])
        bw = int(stats[li, cv2.CC_STAT_WIDTH])
        bh = int(stats[li, cv2.CC_STAT_HEIGHT])
        cx, cy = float(centroids[li][0]), float(centroids[li][1])
        blobs.append((cx, cy, x, y, x + bw, y + bh))
    return blobs


def _write_prelabeled_manual_txts(
    proj_frames: List[dict], manual_dir: Path, aspect: float, cy_off: float = 0.0
) -> Tuple[int, Dict[int, int]]:
    total_boxes = 0
    per_cls: Dict[int, int] = {}
    for fr in proj_frames:
        img_p = manual_dir / fr["file"]
        im = cv2.imread(str(img_p), cv2.IMREAD_GRAYSCALE)
        ih, iw = (im.shape[0], im.shape[1]) if im is not None else (720, 1280)
        blobs = _find_thermal_blobs(im) if (im is not None and fr.get("thermal")) else []

        thh = math.tan(math.radians(0.5 * float(fr["hfov"])))
        thv = thh / aspect

        def _uv(rr_xy):
            return (
                0.5 + 0.5 * rr_xy[0] / max(1e-5, thh),
                0.5 + cy_off - 0.5 * rr_xy[1] / max(1e-5, thv),
            )

        out_lines: List[str] = []
        d_us, d_vs = [], []

        for be in fr["bldgs"]:
            uvs = [_uv(r) for r in be["ratios"]]
            us = [p[0] for p in uvs]
            vs = [p[1] for p in uvs]
            d_us.extend(us)
            d_vs.extend(vs)
            u1, v1 = max(0.01, min(0.99, min(us))), max(0.01, min(0.99, min(vs)))
            u2, v2 = max(0.01, min(0.99, max(us))), max(0.01, min(0.99, max(vs)))
            bw, bh = u2 - u1, v2 - v1
            if be["vis"] and 0.04 <= bw <= 0.92 and 0.04 <= bh <= 0.92:
                cid = int(be["cls"])
                out_lines.append(f"{cid} {0.5*(u1+u2):.5f} {0.5*(v1+v2):.5f} {bw:.5f} {bh:.5f}")
                per_cls[cid] = per_cls.get(cid, 0) + 1
                total_boxes += 1

        if len(d_us) >= 6:
            du1, dv1 = max(0.02, min(0.98, min(d_us))), max(0.02, min(0.98, min(d_vs)))
            du2, dv2 = max(0.02, min(0.98, max(d_us))), max(0.02, min(0.98, max(d_vs)))
            dbw, dbh = du2 - du1, dv2 - dv1
            if dbw >= 0.24 and dbh >= 0.24 and not (dbw >= 0.95 and dbh >= 0.95):
                out_lines.append(f"8 {0.5*(du1+du2):.5f} {0.5*(dv1+dv2):.5f} {dbw:.5f} {dbh:.5f}")
                per_cls[8] = per_cls.get(8, 0) + 1
                total_boxes += 1

        for u in fr["units"]:
            if not u["vis"]:
                continue
            uvs = [_uv(r) for r in u["ratios"]]
            us = [p[0] for p in uvs]
            vs = [p[1] for p in uvs]
            u1, v1 = max(0.005, min(0.995, min(us))), max(0.005, min(0.995, min(vs)))
            u2, v2 = max(0.005, min(0.995, max(us))), max(0.005, min(0.995, max(vs)))
            bw, bh = u2 - u1, v2 - v1
            if not (0.010 <= bw <= 0.85 and 0.012 <= bh <= 0.85):
                continue

            if blobs:
                pcx = 0.5 * (u1 + u2) * iw
                pcy = 0.5 * (v1 + v2) * ih
                best_b = None
                best_d = 26.0
                for b in blobs:
                    dd = math.hypot(b[0] - pcx, b[1] - pcy)
                    if dd < best_d:
                        best_d = dd
                        best_b = b
                if best_b is not None:
                    _, _, bx1, by1, bx2, by2 = best_b
                    bu1 = max(0.005, (bx1 - 4) / float(iw))
                    bv1 = max(0.005, (by1 - 4) / float(ih))
                    bu2 = min(0.995, (bx2 + 4) / float(iw))
                    bv2 = min(0.995, (by2 + 4) / float(ih))
                    if (bu2 - bu1) >= 0.010 and (bv2 - bv1) >= 0.012:
                        u1, v1, u2, v2 = bu1, bv1, bu2, bv2
                        bw, bh = u2 - u1, v2 - v1

            cid = int(u["cls"])
            out_lines.append(f"{cid} {0.5*(u1+u2):.5f} {0.5*(v1+v2):.5f} {bw:.5f} {bh:.5f}")
            per_cls[cid] = per_cls.get(cid, 0) + 1
            total_boxes += 1

        img_p.with_suffix(".txt").write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
    return total_boxes, per_cls


def _merge_previous_training_shots(manual_dir: Path) -> Tuple[int, int]:
    for stale in list(manual_dir.glob("prev_rc_*.jpg")) + list(manual_dir.glob("prev_rc_*.txt")):
        stale.unlink()

    all_d6: List[Tuple[Path, List[str]]] = []
    by_other_dist: Dict[int, List[Tuple[Path, List[str]]]] = {0: [], 1: [], 2: [], 3: [], 4: []}

    for split in ("train", "val"):
        img_dir = PREV_DS_DIR / "images" / split
        lbl_dir = PREV_DS_DIR / "labels" / split
        for img_p in sorted(img_dir.glob("*.jpg")):
            lbl_p = lbl_dir / (img_p.stem + ".txt")
            lines = [l.strip() for l in lbl_p.read_text(encoding="utf-8").splitlines() if l.strip()] if lbl_p.exists() else []
            cids = [int(float(l.split()[0])) for l in lines]
            remapped: List[str] = []
            for l in lines:
                parts = l.split()
                oc = int(float(parts[0]))
                if oc == 5:
                    remapped.append(" ".join(["8"] + parts[1:]))
                elif oc == 6:
                    remapped.append(" ".join(["3"] + parts[1:]))
            if 5 in cids:
                all_d6.append((img_p, remapped))
            else:
                for d_i in (0, 1, 2, 3, 4):
                    if d_i in cids:
                        by_other_dist[d_i].append((img_p, remapped))
                        break

    # Copy all 67 D6 frames from previous training
    for i, (src_img, r_lines) in enumerate(all_d6, start=1):
        bgr = cv2.imread(str(src_img), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        if (bgr.shape[1], bgr.shape[0]) != (1280, 720):
            bgr = cv2.resize(bgr, (1280, 720), interpolation=cv2.INTER_CUBIC)
        dst_img = manual_dir / f"prev_rc_d6_{i:04d}.jpg"
        cv2.imwrite(str(dst_img), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 94])
        dst_img.with_suffix(".txt").write_text("\n".join(r_lines) + ("\n" if r_lines else ""), encoding="utf-8")

    # Copy 25 balanced R1-R5 negative/soldier context frames (5 per district D1..D5)
    neg_idx = 0
    for d_i in (0, 1, 2, 3, 4):
        pool = by_other_dist[d_i]
        step = max(1, len(pool) // 5)
        picked = pool[::step][:5]
        for src_img, r_lines in picked:
            bgr = cv2.imread(str(src_img), cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            if (bgr.shape[1], bgr.shape[0]) != (1280, 720):
                bgr = cv2.resize(bgr, (1280, 720), interpolation=cv2.INTER_CUBIC)
            neg_idx += 1
            dst_img = manual_dir / f"prev_rc_neg_{neg_idx:04d}.jpg"
            cv2.imwrite(str(dst_img), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 94])
            dst_img.with_suffix(".txt").write_text("\n".join(r_lines) + ("\n" if r_lines else ""), encoding="utf-8")

    (manual_dir / ".resume_index.txt").write_text("0", encoding="utf-8")
    return len(all_d6), neg_idx


def _render_preview_sheet(manual_dir: Path) -> Path:
    classes = load_classes(manual_dir / "classes.txt")
    total_all = len(list(manual_dir.glob("*.jpg")))
    sample_names = [
        "p6_manual_0001.jpg",
        "p6_manual_0012.jpg",
        "p6_manual_0025.jpg",
        "p6_manual_0042.jpg",
        "prev_rc_d6_0003.jpg",
        "prev_rc_neg_0001.jpg",
    ]
    tiles = []
    for idx_p, nm in enumerate(sample_names):
        ip = manual_dir / nm
        if not ip.exists():
            continue
        bgr = cv2.imread(str(ip), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        ih, iw = bgr.shape[:2]
        lp = ip.with_suffix(".txt")
        boxes = load_yolo_boxes(lp, iw, ih)
        is_emp = lp.exists() and len(boxes) == 0
        ren = render_labeler_frame(
            bgr, boxes=boxes, classes=classes, active_class_id=(idx_p % len(classes)),
            img_index=idx_p, total_images=total_all, labeled_count=total_all,
            filename=nm, has_empty_marker=is_emp,
        )
        tiles.append(cv2.resize(ren, (640, 387), interpolation=cv2.INTER_AREA))

    while len(tiles) < 6:
        tiles.append(np.zeros((387, 640, 3), dtype=np.uint8))
    row1 = np.hstack(tiles[:3])
    row2 = np.hstack(tiles[3:6])
    grid = np.vstack([row1, row2])
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(PREVIEW_PNG), grid)
    shutil.copy2(PREVIEW_PNG, ART_DIR / PREVIEW_PNG.name)
    return PREVIEW_PNG


def main() -> int:
    reproj_only = ("--reproject-only" in sys.argv)
    manual_dir = ensure_manual_batch_dir(DEFAULT_MANUAL_DIR)
    _backup_raw_manual(manual_dir)
    if reproj_only and PROJ_JSON.exists():
        proj_frames = json.loads(PROJ_JSON.read_text(encoding="utf-8"))
    else:
        proj_frames = _export_ue4_projections(manual_dir)
    aspect, cy_off = _calibrate_projection(proj_frames, manual_dir)
    n_boxes, per_cls = _write_prelabeled_manual_txts(proj_frames, manual_dir, aspect, cy_off=cy_off)
    n_d6, n_neg = _merge_previous_training_shots(manual_dir)
    prev_p = _render_preview_sheet(manual_dir)
    n_tot = len(list(manual_dir.glob("*.jpg")))
    print(f"MERGE_P6_OK=1 manual={len(proj_frames)} manual_boxes={n_boxes} per_cls={per_cls} d6_prev={n_d6} neg_prev={n_neg} total_frames={n_tot} preview={prev_p}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
