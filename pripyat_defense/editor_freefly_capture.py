# -*- coding: utf-8 -*-
"""
UE 4.27 Editor Free-Flight Capture (`editor_freefly_capture.py`):
  - Connects to running UE4Editor.exe (or launches it directly on PripyatP6NativeMap).
  - Unhides all building exteriors & interior floors/stairwells in the Editor viewport
    so the user can fly around in normal Editor free flight (`RMB + WASD + Q/E`).
  - `[F8]` (or `[F7]`): captures clean 1600x900 3D scene frame WITHOUT Editor UI/gizmos
    via temporary SceneCapture2D + sibling `.meta.json` (building, floor, 3D pose).
  - `[F1]` / `[F2]` / `[F3]`: instant jump to the 3 building archetypes:
      F1 -> key_building (Blue)  : univermag
      F2 -> highrise_9 (Red)     : res_94
      F3 -> wide_building (Yellow): res_78
  - `[F10]`: exit capture watcher cleanly.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback
from typing import Dict, List, Optional, Tuple
import winsound

import cv2
import numpy as np


def _configure_console_utf8() -> None:
    try:
        k32 = ctypes.windll.kernel32
        k32.SetConsoleOutputCP(65001)
        k32.SetConsoleCP(65001)
    except Exception:
        pass
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


_configure_console_utf8()

DEF_DIR = Path(__file__).resolve().parent
ROOT_DIR = DEF_DIR.parent
SIM_DIR = ROOT_DIR / "airsim_sim"
PACKAGE_RESTORE_PATH = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Saved\Autosaves\PackageRestoreData.json")
CFG_BUILDINGS_PATH = ROOT_DIR / "configs" / "p6_garrison_and_buildings.json"
UE4_EDITOR_EXE = Path(r"D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Binaries\Win64\UE4Editor.exe")
UPROJECT_PATH = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\DroneFactorySim.uproject")
DEFAULT_OUT_DIR = Path(r"D:\drone_ai_demos\pripyat_p6_indoor_nav_batch1")
SELFTEST_PREVIEW_PATH = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch\editor_capture_selftest_preview.png"
)
SELFTEST_REPORT_PATH = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch\editor_capture_selftest.json"
)

INDOOR_CLASSES = [
    "highrise_9",
    "wide_building",
    "key_building",
    "window",
    "room",
    "staircase",
    "entrance",
]

for _p in (str(DEF_DIR), str(SIM_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import strike_pripyat_building as spb  # noqa: E402

_U32 = ctypes.WinDLL("user32", use_last_error=True)
_U32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_U32.GetAsyncKeyState.restype = ctypes.c_short


def _key_down(vk: int) -> bool:
    return bool(_U32.GetAsyncKeyState(vk) & 0x8000)


def _is_ue4_editor_foreground() -> bool:
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        title = (win32gui.GetWindowText(hwnd) or "").lower()
        return any(k in title for k in ("unreal", "dronefactorysim", "pripyatp6", "flyingexample"))
    except Exception:
        return True


def _ue4_editor_running() -> bool:
    ps = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "@(Get-Process UE4Editor -ErrorAction SilentlyContinue).Count"],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return int((ps.stdout or "0").strip() or "0") > 0
    except Exception:
        return False


def ensure_out_dir_and_classes(out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    cls_path = out_dir / "classes.txt"
    want = "\n".join(INDOOR_CLASSES) + "\n"
    if not cls_path.exists():
        cls_path.write_text(want, encoding="utf-8")

    max_idx = 0
    for p in out_dir.iterdir():
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg") and p.stem.startswith("rgb_"):
            tail = p.stem[4:]
            if tail.isdigit():
                max_idx = max(max_idx, int(tail))
    return max_idx + 1


def load_buildings_meta() -> Tuple[Tuple[float, float, float], List[dict]]:
    if not CFG_BUILDINGS_PATH.exists():
        return ((0.0, 0.0, 0.0), [])
    data = json.loads(CFG_BUILDINGS_PATH.read_text(encoding="utf-8"))
    off = data.get("city_offset", [0.0, 0.0, 0.0])
    off_t = (float(off[0]), float(off[1]), float(off[2]))
    bldgs = list(data.get("buildings", []))
    return off_t, bldgs


def classify_pose(cam_loc: List[float], city_offset: Tuple[float, float, float], bldgs: List[dict]) -> dict:
    cx, cy, cz = float(cam_loc[0]), float(cam_loc[1]), float(cam_loc[2])
    ox, oy, _ = city_offset
    best = None
    best_d = 1800.0
    for b in bldgs:
        bmin = b.get("box_min", [0, 0, 0])
        bmax = b.get("box_max", [0, 0, 0])
        x0, x1 = float(bmin[0]) + ox, float(bmax[0]) + ox
        y0, y1 = float(bmin[1]) + oy, float(bmax[1]) + oy
        dx = max(x0 - cx, 0.0, cx - x1)
        dy = max(y0 - cy, 0.0, cy - y1)
        d = math.hypot(dx, dy)
        if d < best_d:
            best_d = d
            best = b

    if best is None:
        return {
            "building_key": "",
            "building_title_ru": "Улица / двор Р6",
            "building_class": "street",
            "floor_index": 0,
            "indoors": False,
        }

    is_res = bool(best.get("is_residential", False))
    wings = int(best.get("num_wings", 1))
    b_cls = "key_building" if (not is_res) else ("highrise_9" if wings <= 1 else "wide_building")
    bmin = best.get("box_min", [0, 0, 0])
    bmax = best.get("box_max", [0, 0, 0])
    c_w = best.get("center_world", [0, 0, 0])
    gz = float(c_w[2])
    roof_z = float(best.get("roof_z_world", gz + 1200.0))
    inside_fp = (
        (float(bmin[0]) + ox - 220.0) <= cx <= (float(bmax[0]) + ox + 220.0)
        and (float(bmin[1]) + oy - 220.0) <= cy <= (float(bmax[1]) + oy + 220.0)
    )
    rel_h = cz - gz
    est_floors = max(1, min(12, int(round((roof_z - gz) / 300.0))))
    if (not inside_fp) and rel_h < 240.0:
        floor_idx = 0
    elif rel_h >= (roof_z - gz - 95.0):
        floor_idx = max(2, est_floors + 1)
    else:
        floor_idx = max(1, min(est_floors, 1 + int(math.floor((rel_h + 75.0) / 300.0))))

    return {
        "building_key": str(best.get("key", "")),
        "building_title_ru": str(best.get("title_ru", best.get("key", ""))),
        "building_class": b_cls,
        "floor_index": int(floor_idx),
        "indoors": bool(inside_fp and 0 < floor_idx <= est_floors),
    }


def compute_jump_pose(bkey: str, city_offset: Tuple[float, float, float], bldgs: List[dict]) -> Optional[Tuple[List[float], List[float], str]]:
    b = next((x for x in bldgs if x.get("key") == bkey), None)
    if b is None:
        return None
    ox, oy, oz = city_offset
    cw = b.get("center_world", [0, 0, 0])
    bx, by, bz = float(cw[0]) + ox, float(cw[1]) + oy, float(cw[2]) + oz
    bmin = b.get("box_min", [0, 0, 0])
    bmax = b.get("box_max", [0, 0, 0])
    span = max(float(bmax[0]) - float(bmin[0]), float(bmax[1]) - float(bmin[1])) * 0.5
    yaw_rad = math.radians(float(b.get("yaw_deg", 0.0)) + 90.0)
    out_x, out_y = math.cos(yaw_rad), math.sin(yaw_rad)
    dist = max(1800.0, min(5200.0, span + 1850.0))
    cam_x = bx + out_x * dist
    cam_y = by + out_y * dist
    roof_z = float(b.get("roof_z_world", bz + 900.0)) + oz
    cam_z = max(bz + 480.0, min(bz + 1400.0, 0.55 * (bz + roof_z)))
    aim_z = 0.5 * (bz + min(roof_z, bz + 1500.0))
    dx, dy, dz = bx - cam_x, by - cam_y, aim_z - cam_z
    look_yaw = math.degrees(math.atan2(dy, dx))
    look_pitch = max(-35.0, min(15.0, math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy))))))
    return ([cam_x, cam_y, cam_z], [look_pitch, look_yaw, 0.0], str(b.get("title_ru", bkey)))


def open_or_launch_editor(wait_s: float = 150.0):
    launched_proc = None
    if not _ue4_editor_running():
        try:
            if PACKAGE_RESTORE_PATH.exists():
                PACKAGE_RESTORE_PATH.unlink()
        except Exception:
            pass
        print("[1/3] UE4Editor.exe не запущен — запускаю редактор на карте PripyatP6NativeMap...", flush=True)
        env = os.environ.copy()
        env["UE_SDKS_ROOT"] = r"D:\AirSim_UE4\AutoSDK"
        env["UE-LocalDataCachePath"] = r"D:\AirSim_UE4\DerivedDataCache"
        env["UE-SharedDataCachePath"] = r"D:\AirSim_UE4\DerivedDataCache"
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        launched_proc = subprocess.Popen(
            [
                str(UE4_EDITOR_EXE),
                str(UPROJECT_PATH),
                "/Game/FlyingCPP/Maps/PripyatP6NativeMap",
                "-nop4",
            ],
            cwd=str(UPROJECT_PATH.parent),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    else:
        print("[1/3] UE4Editor.exe уже запущен — подключаюсь...", flush=True)

    t_start = time.time()
    deadline = t_start + wait_s
    last_err = None
    last_report = -10.0
    while time.time() < deadline:
        if launched_proc is not None and launched_proc.poll() is not None:
            raise RuntimeError(
                f"UE4Editor.exe завершился преждевременно с кодом {launched_proc.returncode}."
            )
        try:
            r = spb._open_remote()
            res = r.run_command(
                "__import__('unreal').EditorLevelLibrary.get_editor_world().get_name()",
                unattended=True,
                exec_mode=spb.ue_remote.MODE_EVAL_STATEMENT,
                raise_on_failure=True,
            )
            if res.get("success", True):
                return r
        except Exception as exc:
            last_err = exc
        elapsed = time.time() - t_start
        if elapsed - last_report >= 6.0:
            last_report = elapsed
            print(
                f"[2/3] Ожидание загрузки карты PripyatP6NativeMap в UE4Editor... ({elapsed:.0f}с)",
                flush=True,
            )
        time.sleep(2.0)
    raise RuntimeError(f"Не удалось подключиться к UE4Editor Python remote bridge за {wait_s}с: {last_err}")


def exec_editor_file(r, tag: str, code: str) -> str:
    spb.SCRIPTS_TMP.mkdir(parents=True, exist_ok=True)
    fp = spb.SCRIPTS_TMP / f"_edcap_{tag}.py"
    fp.write_text(code, encoding="utf-8")
    try:
        res = r.run_command(
            f"with open('{fp.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())",
            unattended=True,
            exec_mode=spb.ue_remote.MODE_EXEC_FILE,
            raise_on_failure=True,
        )
        for o in res.get("output", []):
            if str(o.get("type", "")).lower() == "error":
                raise RuntimeError(f"UE4 Editor error ({tag}): {o.get('output')}")
        return "\n".join(str(o.get("output", "")).strip() for o in res.get("output", []) if o.get("output"))
    finally:
        try:
            fp.unlink()
        except Exception:
            pass


PREP_EDITOR_CODE = r"""
import unreal

if unreal.EditorLevelLibrary.get_pie_worlds(False):
    unreal.EditorLevelLibrary.editor_end_play()

w_ed = unreal.EditorLevelLibrary.get_editor_world()
map_name = w_ed.get_name() if w_ed else ""
if "PripyatP6NativeMap" not in map_name:
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/FlyingCPP/Maps/PripyatP6NativeMap")
    w_ed = unreal.EditorLevelLibrary.get_editor_world()

# Keep Editor responsive in background & set clean Game View free-flight
try:
    ep_cfg = unreal.get_default_object(unreal.EditorPerformanceSettings)
    if ep_cfg:
        ep_cfg.set_editor_property("throttle_cpu_when_not_foreground", False)
except Exception:
    pass

# Reveal all building exterior + interior meshes cleanly while keeping parked placeholder actors hidden
unhidden_bldg = 0
for act in unreal.EditorLevelLibrary.get_all_level_actors():
    if not act:
        continue
    nm = act.get_name()
    tags = [str(t) for t in getattr(act, "tags", [])]
    loc = act.get_actor_location()
    if loc.z < -9000.0 or ("P6_SoldierSK" in tags) or ("DefPool" in tags):
        act.set_is_temporarily_hidden_in_editor(True)
        continue
    is_bldg = any(k in nm for k in ("_Core", "_Apt_", "_Facade", "_Roof", "K5_", "P9_", "T16_", "DB_", "SC_", "DS_", "PR_", "KP_", "PK_", "KN_", "SV_", "UN_", "HM_", "KB_", "BR_", "GS_"))
    if is_bldg:
        try:
            act.set_is_temporarily_hidden_in_editor(False)
            act.set_actor_hidden_in_game(False)
            for cmp_s in act.get_components_by_class(unreal.StaticMeshComponent):
                cmp_s.set_visibility(True, True)
            unhidden_bldg += 1
        except Exception:
            pass

unreal.EditorLevelLibrary.select_nothing()
unreal.EditorLevelLibrary.editor_set_game_view(True)
print(f"EDITOR_FREEFLY_READY map={w_ed.get_name()} bldg_actors={unhidden_bldg}")
"""


def capture_editor_viewport_shot(r, out_dir: Path, img_idx: int, city_offset: Tuple[float, float, float], bldgs: List[dict]) -> Optional[Tuple[Path, dict]]:
    fname = f"rgb_{img_idx:04d}.png"
    meta_json_out = out_dir / f"rgb_{img_idx:04d}.meta.json"
    cap_code = f"""
import json, unreal

w_ed = unreal.EditorLevelLibrary.get_editor_world()
cam_loc, cam_rot = unreal.EditorLevelLibrary.get_level_viewport_camera_info()

if "_ED_CAP_RT" not in globals() or _ED_CAP_RT is None:
    _ED_CAP_RT = unreal.RenderingLibrary.create_render_target2d(
        w_ed, 1600, 900, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB
    )

pp_vol = next((pv for pv in unreal.GameplayStatics.get_all_actors_of_class(w_ed, unreal.PostProcessVolume) if pv), None)
sc = None
try:
    sc = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, cam_loc, cam_rot, True)
    comp = sc.capture_component2d
    comp.texture_target = _ED_CAP_RT
    comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
    comp.capture_every_frame = False
    comp.capture_on_movement = False
    comp.fov_angle = 90.0
    if pp_vol:
        comp.post_process_settings = pp_vol.get_editor_property("settings")
        comp.post_process_blend_weight = 1.0
    pps = comp.post_process_settings
    pps.set_editor_property("override_auto_exposure_min_brightness", True)
    pps.set_editor_property("auto_exposure_min_brightness", 1.0)
    pps.set_editor_property("override_auto_exposure_max_brightness", True)
    pps.set_editor_property("auto_exposure_max_brightness", 1.0)
    pps.set_editor_property("override_auto_exposure_bias", True)
    pps.set_editor_property("auto_exposure_bias", 0.15)
    comp.capture_scene()
    unreal.RenderingLibrary.export_render_target(w_ed, _ED_CAP_RT, {out_dir.as_posix()!r}, {fname!r})
finally:
    if sc is not None:
        unreal.EditorLevelLibrary.destroy_actor(sc)

print("ED_SHOT_POSE=" + json.dumps({{
    "cam_loc_cm": [round(float(cam_loc.x), 2), round(float(cam_loc.y), 2), round(float(cam_loc.z), 2)],
    "cam_rot_deg": [round(float(cam_rot.pitch), 2), round(float(cam_rot.yaw), 2), round(float(cam_rot.roll), 2)],
}}))
"""
    raw_out = exec_editor_file(r, "shot", cap_code)
    pose = {"cam_loc_cm": [0.0, 0.0, 0.0], "cam_rot_deg": [0.0, 0.0, 0.0]}
    for line in raw_out.splitlines():
        if "ED_SHOT_POSE=" in line:
            pose = json.loads(line.split("ED_SHOT_POSE=", 1)[1].strip())

    fpath = out_dir / fname
    for _ in range(20):
        if fpath.exists() and fpath.stat().st_size > 0:
            break
        time.sleep(0.05)
    if not fpath.exists():
        return None

    # Re-save as opaque 24-bit RGB PNG so alpha=0 quirks from RTF_RGBA8 never make frames transparent
    bgr = cv2.imread(str(fpath), cv2.IMREAD_COLOR)
    if bgr is None or bgr.size == 0:
        return None
    if (bgr.shape[1], bgr.shape[0]) != (1600, 900):
        bgr = cv2.resize(bgr, (1600, 900), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(fpath), bgr)

    b_info = classify_pose(pose["cam_loc_cm"], city_offset, bldgs)
    meta = {
        "image": fname,
        "source": "ue4_editor_freefly",
        **b_info,
        "fov_deg": 90.0,
        "cam_loc_cm": pose["cam_loc_cm"],
        "cam_rot_deg": pose["cam_rot_deg"],
        "mean_luma": round(float(np.mean(bgr)), 2),
    }
    meta_json_out.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return fpath, meta


def jump_editor_camera(r, pose: Tuple[List[float], List[float], str], tag_ru: str) -> None:
    loc, rot, title_ru = pose
    code = f"""
import unreal
unreal.EditorLevelLibrary.set_level_viewport_camera_info(
    unreal.Vector({loc[0]:.2f}, {loc[1]:.2f}, {loc[2]:.2f}),
    unreal.Rotator(roll={rot[2]:.2f}, pitch={rot[0]:.2f}, yaw={rot[1]:.2f}),
)
"""
    exec_editor_file(r, "jump", code)
    print(f"  [ПЕРЕХОД] {tag_ru}: {title_ru} -> (x={loc[0]:.0f}, y={loc[1]:.0f}, z={loc[2]:.0f})", flush=True)


def run_selftest(out_dir: Path, next_idx: int, city_offset: Tuple[float, float, float], bldgs: List[dict]) -> int:
    r = open_or_launch_editor()
    try:
        print(exec_editor_file(r, "prep", PREP_EDITOR_CODE), flush=True)
        jump_res78 = compute_jump_pose("res_78", city_offset, bldgs)
        if jump_res78 is not None:
            jump_editor_camera(r, jump_res78, "ТЕСТ • ЖЁЛТОЕ ШИРОКОЕ")
            time.sleep(0.35)

        cap_res = capture_editor_viewport_shot(r, out_dir, next_idx, city_offset, bldgs)
        if cap_res is None:
            raise RuntimeError("Self-test capture returned None")
        fpath, meta = cap_res
        bgr = cv2.imread(str(fpath), cv2.IMREAD_COLOR)
        h, w = int(bgr.shape[0]), int(bgr.shape[1])
        mean_luma = float(np.mean(bgr))
        SELFTEST_PREVIEW_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(fpath, SELFTEST_PREVIEW_PATH)

        meta_file = fpath.with_suffix(".meta.json")
        meta_exists = meta_file.exists()
        # Clean temporary self-test frame so user starts cleanly at rgb_0001.png
        fpath.unlink(missing_ok=True)
        meta_file.unlink(missing_ok=True)

        # Position Editor nicely in front of Building #1 (univermag) for the user's flight
        jump_u = compute_jump_pose("univermag", city_offset, bldgs)
        if jump_u is not None:
            jump_editor_camera(r, jump_u, "СТАРТ #1 • СИНЕЕ ГЛАВНОЕ")

        report = {
            "width": w,
            "height": h,
            "mean_luma": round(mean_luma, 2),
            "meta_exists": bool(meta_exists),
            "classes_txt_exists": (out_dir / "classes.txt").exists(),
            "building_key": meta.get("building_key"),
            "building_class": meta.get("building_class"),
            "floor_index": meta.get("floor_index"),
            "preview_png": str(SELFTEST_PREVIEW_PATH),
        }
        SELFTEST_REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("EDITOR_SELFTEST_OK=" + json.dumps(report, ensure_ascii=False), flush=True)
        if w != 1600 or h != 900 or mean_luma < 15.0 or not meta_exists:
            return 2
        return 0
    finally:
        try:
            r.stop()
        except Exception:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="UE 4.27 Editor Free-Flight Capture for P6 buildings/floors.")
    parser.add_argument("--out", type=str, default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--selftest", action="store_true", help="Run automated Editor capture self-test and exit cleanly.")
    args = parser.parse_args()

    out_dir = Path(args.out)
    next_idx = ensure_out_dir_and_classes(out_dir)
    city_offset, bldgs = load_buildings_meta()

    if args.selftest:
        return run_selftest(out_dir, next_idx, city_offset, bldgs)

    existing_total = next_idx - 1
    print("============================================================", flush=True)
    print("  ПРИПЯТЬ Р6 — СВОБОДНЫЙ ПОЛЁТ И СЪЁМКА В РЕДАКТОРЕ UE 4.27", flush=True)
    print(f"  Папка кадров: {out_dir} (уже есть кадров: {existing_total})", flush=True)
    print("  Полёт в окне редактора: ПКМ (зажать) + WASD + Q/E, колесо мыши = скорость", flush=True)
    print("  [F8] / [F7] - Снять чистый скриншот (без UI редактора) + 3D-координаты", flush=True)
    print("  [F1] - Перелёт к ГЛАВНОМУ (Синий: Универмаг)", flush=True)
    print("  [F2] - Перелёт к ВЫСОТКЕ (Красный: Дом №3)", flush=True)
    print("  [F3] - Перелёт к ШИРОКОМУ (Жёлтый: Дом №7)", flush=True)
    print("  [F10] - Завершить съёмку", flush=True)
    print("============================================================", flush=True)
    print("[1/3] Проверка/запуск UE4Editor.exe...", flush=True)

    r = open_or_launch_editor()
    try:
        print(exec_editor_file(r, "prep", PREP_EDITOR_CODE), flush=True)
        # Position cleanly at Building #1 if camera starts below ground
        jump_u = compute_jump_pose("univermag", city_offset, bldgs)
        if jump_u is not None:
            jump_editor_camera(r, jump_u, "СИНЕЕ ГЛАВНОЕ")
        print("[3/3] ГОТОВО — РЕДАКТОР ОТКРЫТ, СВОБОДНЫЙ ПОЛЁТ АКТИВЕН", flush=True)

        def _reconnect_and_retry(fn, *fn_args):
            nonlocal r
            try:
                return fn(r, *fn_args)
            except Exception as exc:
                print(f"[СВЯЗЬ] Потеряно соединение с редактором ({exc}), переподключаюсь...", flush=True)
                try:
                    r.stop()
                except Exception:
                    pass
                r = open_or_launch_editor(wait_s=25.0)
                return fn(r, *fn_args)

        saved_session = 0
        prev_keys = {k: False for k in (0x70, 0x71, 0x72, 0x76, 0x77, 0x79)}
        while True:
            edges = {}
            for vk in prev_keys:
                now = _key_down(vk)
                edges[vk] = now and (not prev_keys[vk])
                prev_keys[vk] = now

            if edges[0x79]:  # F10
                print(f"\n[ГОТОВО] Снято в этой сессии: {saved_session} кадров. Всего в папке: {next_idx - 1}.", flush=True)
                print("Для разметки откройте start_pripyat_p6_indoor_labeler.bat", flush=True)
                break

            if not _is_ue4_editor_foreground():
                time.sleep(0.05)
                continue

            if edges[0x70]:  # F1
                p = compute_jump_pose("univermag", city_offset, bldgs)
                if p:
                    _reconnect_and_retry(jump_editor_camera, p, "СИНЕЕ ГЛАВНОЕ")
            elif edges[0x71]:  # F2
                p = compute_jump_pose("res_94", city_offset, bldgs)
                if p:
                    _reconnect_and_retry(jump_editor_camera, p, "КРАСНАЯ ВЫСОТКА")
            elif edges[0x72]:  # F3
                p = compute_jump_pose("res_78", city_offset, bldgs)
                if p:
                    _reconnect_and_retry(jump_editor_camera, p, "ЖЁЛТОЕ ШИРОКОЕ")

            if edges[0x77] or edges[0x76]:  # F8 or F7
                cap_res = _reconnect_and_retry(capture_editor_viewport_shot, out_dir, next_idx, city_offset, bldgs)
                if cap_res is not None:
                    fpath, meta = cap_res
                    next_idx += 1
                    saved_session += 1
                    try:
                        winsound.Beep(1320, 80)
                    except Exception:
                        pass
                    left_12 = max(0, 12 - saved_session)
                    print(
                        f"  [КАДР #{saved_session} СОХРАНЁН] {fpath.name} | "
                        f"{meta['building_class']} ({meta['building_title_ru']}) | Этаж: {meta['floor_index']} | "
                        f"Осталось до 12: {left_12}",
                        flush=True,
                    )

            time.sleep(0.04)
        return 0
    finally:
        try:
            r.stop()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n[ОСТАНОВЛЕНО ПОЛЬЗОВАТЕЛЕМ]", flush=True)
        raise SystemExit(0)
    except Exception:
        print("\n[ОШИБКА ЗАПУСКА СЪЁМКИ В РЕДАКТОРЕ]", flush=True)
        traceback.print_exc()
        raise SystemExit(1)
