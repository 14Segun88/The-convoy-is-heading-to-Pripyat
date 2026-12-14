# -*- coding: utf-8 -*-
"""
Live Pixel-Only YOLOv8 Vision Sidecar for Player Recon Drone (`recon_yolo_live.py`):
Runs on host Python 3.13 inside `FPSDefenseHUD` (never imported inside UE4 Python 3.7):
  1. Captures UE 4.27's DWM Direct3D surface cleanly via Win32 `PrintWindow(..., 2)`
     (`PW_RENDERFULLCONTENT`), automatically excluding the topmost Tkinter HUD overlay,
     with an `mss` screen-region fallback if `PrintWindow` returns a black frame.
  2. Uses dedicated 10-class `pripyat_recon_city_v1` YOLOv8 model (districts Р1-Р6 + soldier,
     vehicle, drone, boat across Day & FLIR Thermal) on GTX 1650 CUDA, falling back to
     `NeuralSwarmCoprocessor` models only if `pripyat_recon_city_v1` is unavailable.
  3. Outputs purely pixel-derived normalized `(u1, v1, u2, v2)` bounding boxes, classes,
     active district around crosshair, confidence scores, and latency for `FPSDefenseHUD`.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import threading
import time
from typing import Dict, List, Optional, Tuple

import cv2
import mss
import numpy as np
import torch
import ultralytics

from neural_swarm_coprocessor import FPV_BASE, FPV_FINETUNED, RECON_BASE, RECON_FINETUNED

RECON_P6_STAGE1_MODEL = Path(r"D:\drone_ai_demos\models\yolo\pripyat_p6_recon_v1\weights\best.pt")
FPV_P6_MODEL = Path(r"D:\drone_ai_demos\models\yolo\pripyat_p6_kamikaze_v1\weights\best.pt")
RECON_CITY_MODEL = Path(r"D:\drone_ai_demos\models\yolo\pripyat_recon_city_v1\weights\best.pt")

_PW_RENDERFULLCONTENT = 0x00000002
_BI_RGB = 0
_DIB_RGB_COLORS = 0

_P6_BLDG_CLASSES = {"highrise_9", "wide_building", "key_building"}
_P6_UNIT_CLASSES = {"soldier", "aa_system", "pickup_aa", "minigun", "stugna_p"}

_CLS_STYLE: Dict[str, Tuple[str, str, bool]] = {
    "D1_pier_cafe": ("Р1 ПРИСТАНЬ/КАФЕ", "#38bdf8", True),
    "D2_north_prometey": ("Р2 СЕВЕР/ПРОМЕТЕЙ", "#f59e0b", True),
    "D3_east_hospital": ("Р3 ВОСТОК/МСЧ-126", "#22c55e", True),
    "D4_center_dombyta": ("Р4 ЦЕНТР/ДОМ БЫТА", "#a855f7", True),
    "D5_west_avenue": ("Р5 ЗАПАДНЫЙ ПР.", "#fb923c", True),
    "D6_south_market": ("РАЙОН Р6", "#ef4444", True),
    "district_p6": ("РАЙОН Р6", "#ef4444", True),
    "highrise_9": ("9-ЭТАЖКА", "#38bdf8", False),
    "wide_building": ("ШИРОКОЕ ЗДАНИЕ", "#38bdf8", False),
    "key_building": ("КЛЮЧЕВОЕ ЗДАНИЕ", "#38bdf8", False),
    "soldier": ("СОЛДАТ", "#22c55e", False),
    "aa_system": ("ПВО", "#fbbf24", False),
    "pickup_aa": ("ПИКАП ПВО", "#fbbf24", False),
    "minigun": ("МИНИГАН", "#fbbf24", False),
    "stugna_p": ("СТУГНА-П", "#fbbf24", False),
    "vehicle": ("ПИКАП ПВО", "#fb923c", False),
    "drone": ("БПЛА", "#ef4444", False),
    "boat": ("КАТЕР", "#38bdf8", False),
    "window_opening": ("ОКНО", "#22d3ee", False),
    "building": ("ЗДАНИЕ", "#94a3b8", False),
}


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


_U32 = ctypes.WinDLL("user32", use_last_error=True)
_U32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
_U32.GetWindowRect.restype = wintypes.BOOL
_U32.GetWindowDC.argtypes = [wintypes.HWND]
_U32.GetWindowDC.restype = wintypes.HDC
_U32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_U32.ReleaseDC.restype = ctypes.c_int
_U32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_U32.PrintWindow.restype = wintypes.BOOL

_G32 = ctypes.WinDLL("gdi32", use_last_error=True)
_G32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_G32.CreateCompatibleDC.restype = wintypes.HDC
_G32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_G32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_G32.SelectObject.argtypes = [wintypes.HDC, ctypes.c_void_p]
_G32.SelectObject.restype = ctypes.c_void_p
_G32.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.POINTER(_BITMAPINFO),
    wintypes.UINT,
]
_G32.GetDIBits.restype = ctypes.c_int
_G32.DeleteObject.argtypes = [ctypes.c_void_p]
_G32.DeleteObject.restype = wintypes.BOOL
_G32.DeleteDC.argtypes = [wintypes.HDC]
_G32.DeleteDC.restype = wintypes.BOOL


def _mss_grab_region(left: int, top: int, width: int, height: int) -> Optional[np.ndarray]:
    if width <= 0 or height <= 0:
        return None
    try:
        with mss.mss() as sct:
            shot = sct.grab({"left": int(left), "top": int(top), "width": int(width), "height": int(height)})
            arr = np.asarray(shot, dtype=np.uint8)
            if arr.ndim == 3 and arr.shape[2] >= 3:
                return np.ascontiguousarray(arr[:, :, :3])
    except Exception:
        return None
    return None


_DIB_CACHE: dict = {"w": 0, "h": 0, "buf": None, "hwnd": 0, "mem_dc": None, "bmp": None, "old_obj": None}


def _release_dib_gdi() -> None:
    """Releases cached GDI capture handles when the UE4 window handle or size changes."""
    old_dc = _DIB_CACHE.get("mem_dc")
    old_bmp = _DIB_CACHE.get("bmp")
    old_obj = _DIB_CACHE.get("old_obj")
    if old_dc and old_obj:
        try:
            _G32.SelectObject(old_dc, old_obj)
        except Exception:
            pass
    if old_bmp:
        try:
            _G32.DeleteObject(old_bmp)
        except Exception:
            pass
    if old_dc:
        try:
            _G32.DeleteDC(old_dc)
        except Exception:
            pass
    _DIB_CACHE["mem_dc"] = None
    _DIB_CACHE["bmp"] = None
    _DIB_CACHE["old_obj"] = None
    _DIB_CACHE["hwnd"] = 0


def capture_ue4_client_bgr(hwnd: int) -> Tuple[Optional[np.ndarray], str]:
    """
    Captures UE 4.27's live DWM window content without any HUD overlay using
    `PrintWindow(hwnd, dc, PW_RENDERFULLCONTENT)` and crops to the exact
    `FPSDefenseHUD._sync_overlay_geometry()` client viewport bounds.
    """
    if not hwnd:
        return (None, "none")
    rc = _RECT()
    if not _U32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rc)):
        return (None, "none")

    win_w = int(rc.right - rc.left)
    win_h = int(rc.bottom - rc.top)
    if win_w < 64 or win_h < 64:
        return (None, "none")

    crop_x0 = 8 if win_w > 32 else 0
    crop_x1 = (win_w - 8) if win_w > 32 else win_w
    crop_y0 = 32 if win_h > 48 else 0
    crop_y1 = (win_h - 8) if win_h > 48 else win_h
    crop_w = max(1, crop_x1 - crop_x0)
    crop_h = max(1, crop_y1 - crop_y0)

    wnd_dc = None
    pw_crop = None
    try:
        wnd_dc = _U32.GetWindowDC(wintypes.HWND(hwnd))
        if (
            _DIB_CACHE["mem_dc"] is None
            or _DIB_CACHE["bmp"] is None
            or _DIB_CACHE["hwnd"] != int(hwnd)
            or _DIB_CACHE["w"] != win_w
            or _DIB_CACHE["h"] != win_h
        ):
            _release_dib_gdi()
            mem_dc = _G32.CreateCompatibleDC(wnd_dc) if wnd_dc else None
            bmp = _G32.CreateCompatibleBitmap(wnd_dc, win_w, win_h) if (wnd_dc and mem_dc) else None
            if mem_dc and bmp:
                old_obj = _G32.SelectObject(mem_dc, bmp)
                _DIB_CACHE["hwnd"] = int(hwnd)
                _DIB_CACHE["mem_dc"] = mem_dc
                _DIB_CACHE["bmp"] = bmp
                _DIB_CACHE["old_obj"] = old_obj
                _DIB_CACHE["w"] = win_w
                _DIB_CACHE["h"] = win_h
                _DIB_CACHE["buf"] = (ctypes.c_ubyte * (win_w * win_h * 4))()
            else:
                if bmp:
                    _G32.DeleteObject(bmp)
                if mem_dc:
                    _G32.DeleteDC(mem_dc)

        mem_dc = _DIB_CACHE["mem_dc"]
        bmp = _DIB_CACHE["bmp"]
        buf = _DIB_CACHE["buf"]
        if mem_dc and bmp and buf is not None:
            ok_pw = bool(_U32.PrintWindow(wintypes.HWND(hwnd), mem_dc, _PW_RENDERFULLCONTENT))
            if ok_pw:
                bmi = _BITMAPINFO()
                bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bmi.bmiHeader.biWidth = win_w
                bmi.bmiHeader.biHeight = -win_h  # top-down DIB
                bmi.bmiHeader.biPlanes = 1
                bmi.bmiHeader.biBitCount = 32
                bmi.bmiHeader.biCompression = _BI_RGB
                lines = _G32.GetDIBits(mem_dc, bmp, 0, win_h, buf, ctypes.byref(bmi), _DIB_RGB_COLORS)
                if lines == win_h:
                    bgra = np.frombuffer(buf, dtype=np.uint8).reshape((win_h, win_w, 4))
                    crop = bgra[crop_y0:crop_y1, crop_x0:crop_x1, :3]
                    if crop.size > 0 and float(crop.mean()) >= 1.5:
                        pw_crop = np.ascontiguousarray(crop)
                else:
                    _release_dib_gdi()
            else:
                _release_dib_gdi()
    except Exception:
        _release_dib_gdi()
        pw_crop = None
    finally:
        if wnd_dc:
            try:
                _U32.ReleaseDC(wintypes.HWND(hwnd), wnd_dc)
            except Exception:
                pass

    if pw_crop is not None:
        return (pw_crop, "PrintWindow")

    fb = _mss_grab_region(rc.left + crop_x0, rc.top + crop_y0, crop_w, crop_h)
    if fb is not None:
        return (fb, "mss")
    return (None, "none")


class ReconYoloLiveVision:
    """Asynchronous pixel-only CUDA YOLOv8 object detector for Player Recon Drone."""

    def __init__(self, coprocessor=None, start_worker: bool = True, interval_s: float = 0.165):
        self.coprocessor = coprocessor
        self.interval_s = max(0.05, float(interval_s))
        self._stop_ev = threading.Event()
        self._lock = threading.Lock()
        self._city_lock = threading.Lock()
        self._fallback_lock = threading.Lock()
        self._p6_model = None
        self._p6_warmed = False
        self._fpv_model = None
        self._fpv_warmed = False
        self._city_model = None
        self._city_warmed = False
        self._fb_model_recon = None
        self._fb_model_fpv = None
        self._fb_device = 0 if torch.cuda.is_available() else "cpu"

        self._active = False
        self._hwnd: Optional[int] = None
        self._thermal = False
        self._fpv_mode = False
        self._zoom = 1.0
        self._p6_hold_until = 0.0
        init_tag = (
            "pripyat_p6_recon_v1"
            if RECON_P6_STAGE1_MODEL.exists()
            else ("pripyat_recon_city_v1" if RECON_CITY_MODEL.exists() else "pripyat_kamikaze_rgb")
        )
        self._latest: dict = {
            "boxes": [],
            "model": init_tag,
            "active_district": "",
            "district_conf": 0.0,
            "p6_aimed": False,
            "ms": 0.0,
            "cap": "none",
            "ready": False,
            "thermal": False,
            "ts": 0.0,
        }

        self._thread: Optional[threading.Thread] = None
        if start_worker:
            self._thread = threading.Thread(target=self._worker_loop, daemon=True)
            self._thread.start()

    def update_state(self, active: bool, hwnd: Optional[int], thermal: bool, fpv_mode: bool = False, zoom: float = 1.0) -> None:
        want_active = bool(active)
        want_therm = bool(thermal)
        want_fpv = bool(fpv_mode)
        want_zoom = max(1.0, float(zoom))
        with self._lock:
            mode_changed = (want_therm != self._thermal) or (want_fpv != self._fpv_mode)
            self._active = want_active
            self._hwnd = hwnd
            self._thermal = want_therm
            self._fpv_mode = want_fpv
            self._zoom = want_zoom
            if mode_changed or (not want_active):
                self._latest["boxes"] = []
                self._latest["active_district"] = ""
                self._latest["district_conf"] = 0.0
                self._latest["thermal"] = want_therm
                self._latest["fpv_mode"] = want_fpv
                if not RECON_CITY_MODEL.exists():
                    self._latest["model"] = "pripyat_recon_thermal" if want_therm else "pripyat_kamikaze_rgb"

    def _ensure_p6_model(self) -> None:
        if not RECON_P6_STAGE1_MODEL.exists():
            return
        with self._city_lock:
            if self._p6_model is None:
                self._p6_model = ultralytics.YOLO(str(RECON_P6_STAGE1_MODEL))
            if self._p6_model is not None and (not self._p6_warmed):
                dummy = np.zeros((416, 640, 3), dtype=np.uint8)
                self._p6_model.predict(
                    dummy,
                    imgsz=640,
                    conf=0.25,
                    device=self._fb_device,
                    verbose=False,
                )
                self._p6_warmed = True

    def _ensure_city_model(self) -> None:
        if not RECON_CITY_MODEL.exists():
            return
        with self._city_lock:
            if self._city_model is None:
                self._city_model = ultralytics.YOLO(str(RECON_CITY_MODEL))
            if self._city_model is not None and (not self._city_warmed):
                dummy = np.zeros((288, 512, 3), dtype=np.uint8)
                self._city_model.predict(dummy, imgsz=512, conf=0.25, device=self._fb_device, verbose=False)
                self._city_warmed = True

    def _ensure_fpv_model(self) -> None:
        if not FPV_P6_MODEL.exists():
            return
        with self._city_lock:
            if self._fpv_model is None:
                self._fpv_model = ultralytics.YOLO(str(FPV_P6_MODEL))
            if self._fpv_model is not None and (not self._fpv_warmed):
                dummy = np.zeros((416, 544, 3), dtype=np.uint8)
                self._fpv_model.predict(
                    dummy,
                    imgsz=640,
                    conf=0.25,
                    device=self._fb_device,
                    verbose=False,
                )
                self._fpv_warmed = True

    def _get_active_model(self, thermal: bool, fpv_mode: bool = False):
        if fpv_mode and FPV_P6_MODEL.exists():
            self._ensure_fpv_model()
            if self._fpv_model is not None:
                return (self._fpv_model, self._city_lock, self._fb_device, True, "pripyat_p6_kamikaze_v1")

        if RECON_P6_STAGE1_MODEL.exists():
            self._ensure_p6_model()
            if self._p6_model is not None:
                return (self._p6_model, self._city_lock, self._fb_device, True, "pripyat_p6_recon_v1")

        if RECON_CITY_MODEL.exists():
            self._ensure_city_model()
            if self._city_model is not None:
                return (self._city_model, self._city_lock, self._fb_device, True, "pripyat_recon_city_v1")

        tag = "pripyat_recon_thermal" if thermal else "pripyat_kamikaze_rgb"
        if self.coprocessor is not None:
            m_rec, m_fpv, m_lock, dev, ready = self.coprocessor.get_models_and_lock()
            mdl = m_rec if thermal else m_fpv
            return (mdl, m_lock, dev, bool(ready and mdl is not None), tag)

        with self._fallback_lock:
            if thermal and self._fb_model_recon is None:
                p_rec = RECON_FINETUNED if RECON_FINETUNED.exists() else RECON_BASE
                if p_rec.exists():
                    self._fb_model_recon = ultralytics.YOLO(str(p_rec))
            elif (not thermal) and self._fb_model_fpv is None:
                p_fpv = FPV_FINETUNED if FPV_FINETUNED.exists() else FPV_BASE
                if p_fpv.exists():
                    self._fb_model_fpv = ultralytics.YOLO(str(p_fpv))
            mdl = self._fb_model_recon if thermal else self._fb_model_fpv
        return (mdl, self._fallback_lock, self._fb_device, mdl is not None, tag)

    @staticmethod
    def _box_iou_uv(a: dict, b: dict) -> float:
        ix1 = max(a["u1"], b["u1"])
        iy1 = max(a["v1"], b["v1"])
        ix2 = min(a["u2"], b["u2"])
        iy2 = min(a["v2"], b["v2"])
        iw = max(0.0, ix2 - ix1)
        ih = max(0.0, iy2 - iy1)
        inter = iw * ih
        if inter <= 0.0:
            return 0.0
        area_a = max(1e-7, (a["u2"] - a["u1"]) * (a["v2"] - a["v1"]))
        area_b = max(1e-7, (b["u2"] - b["u1"]) * (b["v2"] - b["v1"]))
        return inter / max(1e-7, area_a + area_b - inter)

    @classmethod
    def _nms_merge_boxes(cls, raw_list: List[dict], iou_thr: float = 0.50) -> List[dict]:
        """Merges overlapping full-frame & center-crop detections per class by highest confidence."""
        ordered = sorted(raw_list, key=lambda b: float(b["conf"]), reverse=True)
        kept: List[dict] = []
        for cand in ordered:
            dup = False
            for prev in kept:
                if prev["cls"] == cand["cls"] and cls._box_iou_uv(prev, cand) >= iou_thr:
                    dup = True
                    break
            if not dup:
                kept.append(cand)
        return kept

    def run_on_bgr(
        self,
        bgr: np.ndarray,
        thermal: bool,
        cap_mode: str = "PrintWindow",
        fpv_mode: bool = False,
        zoom: float = 1.0,
    ) -> dict:
        mdl, lock, dev, ready, tag = self._get_active_model(thermal, fpv_mode=fpv_mode)
        if (not ready) or mdl is None or bgr is None or bgr.size == 0:
            return {
                "boxes": [],
                "model": tag,
                "active_district": "",
                "district_conf": 0.0,
                "ms": 0.0,
                "cap": cap_mode,
                "ready": False,
                "thermal": bool(thermal),
                "fpv_mode": bool(fpv_mode),
                "ts": time.time(),
            }

        h_full, w_full = bgr.shape[:2]
        x_off = 0
        w_crop = w_full
        if fpv_mode and (float(w_full) / float(max(1, h_full))) > 1.38:
            w_crop = min(w_full, max(64, int(round(h_full * (4.0 / 3.0)))))
            x_off = max(0, (w_full - w_crop) // 2)
            bgr_work = bgr[:, x_off : x_off + w_crop]
        else:
            bgr_work = bgr

        h_im, w_im = bgr_work.shape[:2]
        target_w = 640 if tag in ("pripyat_p6_recon_v1", "pripyat_p6_kamikaze_v1") else 512
        if w_im > target_w:
            new_h = max(64, int(round(h_im * (float(target_w) / float(w_im)))))
            bgr_in = cv2.resize(bgr_work, (target_w, new_h), interpolation=cv2.INTER_AREA)
        else:
            new_h = h_im
            bgr_in = bgr_work

        eff_zoom = max(1.0, float(zoom))
        use_reticle_crop = bool((not fpv_mode) and tag == "pripyat_p6_recon_v1" and eff_zoom >= 3.8 and w_im > target_w)
        crop_rect = None
        bgr_reticle = None
        if use_reticle_crop:
            cw = min(w_im, target_w)
            ch = min(h_im, new_h)
            cx0 = max(0, (w_im - cw) // 2)
            cy0 = max(0, (h_im - ch) // 2)
            bgr_reticle = np.ascontiguousarray(bgr_work[cy0 : cy0 + ch, cx0 : cx0 + cw])
            crop_rect = (cx0 / float(max(1, w_im)), cy0 / float(max(1, h_im)), (cx0 + cw) / float(max(1, w_im)), (cy0 + ch) / float(max(1, h_im)))

        def _prep_thermal(img: np.ndarray) -> np.ndarray:
            if not thermal:
                return img
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

        inp_full = _prep_thermal(bgr_in)
        if thermal:
            base_conf = 0.21 if (tag == "pripyat_p6_recon_v1" and eff_zoom >= 3.8) else (
                0.24 if tag in ("pripyat_p6_recon_v1", "pripyat_p6_kamikaze_v1", "pripyat_recon_city_v1") else 0.22
            )
        else:
            base_conf = 0.21 if (tag == "pripyat_p6_recon_v1" and eff_zoom >= 3.8) else (
                0.24 if tag in ("pripyat_p6_recon_v1", "pripyat_p6_kamikaze_v1", "pripyat_recon_city_v1") else 0.18
            )

        inf_imgsz = 640 if tag in ("pripyat_p6_recon_v1", "pripyat_p6_kamikaze_v1") else 512
        pred_inputs = [inp_full, _prep_thermal(bgr_reticle)] if (bgr_reticle is not None) else inp_full
        t0 = time.perf_counter()
        with lock:
            res = mdl.predict(
                pred_inputs,
                imgsz=inf_imgsz,
                conf=base_conf,
                iou=0.50,
                device=dev,
                verbose=False,
            )
        inf_ms = (time.perf_counter() - t0) * 1000.0

        boxes: List[dict] = []
        names = getattr(mdl, "names", {}) or {}
        min_unit_conf = base_conf

        def _collect_from_result(r_obj, sub_uv, cut_top: bool):
            if r_obj is None:
                return
            su0, sv0, su1, sv1 = sub_uv
            sw_r = max(1e-6, su1 - su0)
            sh_r = max(1e-6, sv1 - sv0)
            h_r, w_r = r_obj.orig_shape[:2]
            top_cut = (48.0 * float(h_r) / float(max(1, h_im))) if (cut_top and (not fpv_mode) and h_im > 400) else 0.0
            for box in (r_obj.boxes if r_obj.boxes is not None else []):
                x1, y1, x2, y2 = [float(v) for v in box.xyxy[0].tolist()]
                if top_cut > 0.0 and y2 < top_cut:
                    continue
                cls_id = int(box.cls[0])
                cls_nm = str(names.get(cls_id, str(cls_id)))
                cf = float(box.conf[0])
                ru_lbl, col, is_dist = _CLS_STYLE.get(cls_nm, (cls_nm.upper(), "#38bdf8", False))
                if fpv_mode and is_dist:
                    continue
                if tag in ("pripyat_p6_recon_v1", "pripyat_p6_kamikaze_v1", "pripyat_recon_city_v1"):
                    if is_dist and cf < 0.26:
                        continue
                    if (not is_dist) and cf < min_unit_conf:
                        continue
                u1_loc = max(0.0, min(1.0, x1 / max(1, w_r)))
                u2_loc = max(0.0, min(1.0, x2 / max(1, w_r)))
                v1_loc = max(0.0, min(1.0, y1 / max(1, h_r)))
                v2_loc = max(0.0, min(1.0, y2 / max(1, h_r)))
                u1_c = su0 + u1_loc * sw_r
                u2_c = su0 + u2_loc * sw_r
                v1 = max(0.0, min(1.0, sv0 + v1_loc * sh_r))
                v2 = max(0.0, min(1.0, sv0 + v2_loc * sh_r))
                u1 = max(0.0, min(1.0, (x_off + u1_c * w_crop) / max(1, w_full)))
                u2 = max(0.0, min(1.0, (x_off + u2_c * w_crop) / max(1, w_full)))
                if u2 <= u1 or v2 <= v1:
                    continue
                boxes.append({
                    "u1": round(u1, 4),
                    "v1": round(v1, 4),
                    "u2": round(u2, 4),
                    "v2": round(v2, 4),
                    "ex": round(2.0 * (0.5 * (u1_c + u2_c)) - 1.0, 4),
                    "ey": round(2.0 * (0.5 * (v1 + v2)) - 1.0, 4),
                    "cls": cls_nm,
                    "label": ru_lbl,
                    "conf": round(cf, 3),
                    "color": col,
                    "is_district": bool(is_dist),
                    "is_bldg": (cls_nm in _P6_BLDG_CLASSES),
                })

        if res:
            _collect_from_result(res[0], (0.0, 0.0, 1.0, 1.0), True)
            if len(res) > 1 and crop_rect is not None:
                _collect_from_result(res[1], crop_rect, False)
        if len(boxes) > 1:
            boxes = self._nms_merge_boxes(boxes, iou_thr=0.50)

        now_ts = time.time()
        has_p6_dist = any(
            b["cls"] in ("D6_south_market", "district_p6")
            and (b["u1"] <= 0.68 and b["u2"] >= 0.32 and b["v1"] <= 0.70 and b["v2"] >= 0.30)
            for b in boxes
        )
        _p6_weapons = {"aa_system", "pickup_aa", "minigun", "stugna_p"}
        has_p6_exclusive_weapons = (tag == "pripyat_p6_recon_v1") and any(
            (b["cls"] in _p6_weapons) and (b["conf"] >= 0.28) and (b["u1"] <= 0.78 and b["u2"] >= 0.22)
            for b in boxes
        )
        if has_p6_dist or has_p6_exclusive_weapons:
            self._p6_hold_until = now_ts + 1.25
        p6_aimed = bool(has_p6_dist or has_p6_exclusive_weapons or (now_ts <= self._p6_hold_until))

        # When aiming at District 6, tint EVERY object box in District 6 solid RED (#ef4444)!
        if p6_aimed:
            for b in boxes:
                if (not b["is_district"]) or (b["cls"] in ("D6_south_market", "district_p6")):
                    b["color"] = "#ef4444"

        boxes.sort(key=lambda b: (0 if b["is_district"] else (1 if b["is_bldg"] else 2), -b["conf"]))

        dist_boxes = [b for b in boxes if b["is_district"]]
        act_dist = "Р6 ЮГ / УНИВЕРМАГ" if p6_aimed else ""
        dist_conf = 0.0
        if dist_boxes:
            in_center = [b for b in dist_boxes if b["u1"] <= 0.5 <= b["u2"] and b["v1"] <= 0.5 <= b["v2"]]
            pool_d = in_center if in_center else dist_boxes
            best_d = max(
                pool_d,
                key=lambda b: (b["conf"], -math.hypot(0.5 * (b["u1"] + b["u2"]) - 0.5, 0.5 * (b["v1"] + b["v2"]) - 0.5)),
            )
            act_dist = str(best_d["label"])
            dist_conf = float(best_d["conf"])

        return {
            "boxes": boxes[:28],
            "model": tag,
            "active_district": act_dist,
            "district_conf": round(dist_conf, 3),
            "p6_aimed": bool(p6_aimed),
            "ms": round(inf_ms, 1),
            "cap": cap_mode,
            "ready": True,
            "thermal": bool(thermal),
            "fpv_mode": bool(fpv_mode),
            "ts": now_ts,
        }

    def _worker_loop(self) -> None:
        try:
            self._ensure_p6_model()
            if self._p6_model is not None:
                with self._lock:
                    self._latest["ready"] = True
            else:
                self._ensure_city_model()
                if self._city_model is not None:
                    with self._lock:
                        self._latest["ready"] = True
        except Exception:
            pass
        while not self._stop_ev.is_set():
            with self._lock:
                active = self._active
                hwnd = self._hwnd
                therm = self._thermal
                fpv_m = self._fpv_mode
                zoom_v = self._zoom
            if (not active) or (not hwnd):
                time.sleep(0.08)
                continue

            t_start = time.perf_counter()
            bgr, cap_mode = capture_ue4_client_bgr(hwnd)
            if bgr is not None:
                res = self.run_on_bgr(bgr, thermal=therm, cap_mode=cap_mode, fpv_mode=fpv_m, zoom=zoom_v)
                with self._lock:
                    if self._active and self._thermal == therm and self._fpv_mode == fpv_m:
                        self._latest = res
            elapsed = time.perf_counter() - t_start
            sleep_s = max(0.095, self.interval_s - elapsed)
            time.sleep(sleep_s)

    def get_latest(self, max_age_s: float = 0.70) -> dict:
        now = time.time()
        with self._lock:
            out = dict(self._latest)
            if (out.get("thermal") != self._thermal) or ((now - float(out.get("ts", 0.0))) > max_age_s):
                out["boxes"] = []
            else:
                out["boxes"] = list(out.get("boxes", []))
            return out

    def stop(self) -> None:
        self._stop_ev.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.2)
