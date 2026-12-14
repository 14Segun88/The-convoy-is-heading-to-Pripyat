# -*- coding: utf-8 -*-
"""
Manual Recon Drone Screenshot Capture (`p6_recon_capture.py`, Host Python 3.13):
  - Captures clean 1280x720 HUD-free RGB/FLIR frames directly from UE 4.27's viewport
    via `capture_ue4_client_bgr(hwnd)` into `D:\\drone_ai_demos\\p6_recon_manual_batch1\\`.
  - `[F7]` (0x76): save 1 frame immediately (`p6_manual_XXXX.jpg` + `.meta.json`).
  - `[F8]` (0x77): toggle continuous orbit auto-capture every 0.8s while flying around houses.
  - Writes `classes.txt` with Stage-1 Recon classes:
      0: highrise_9       (9/16-этажка)
      1: wide_building    (широкое здание)
      2: key_building     (ключевое здание)
      3: soldier          (солдат)
      4: aa_system        (ПВО)
      5: pickup_aa        (пикап ПВО)
      6: minigun          (миниган)
      7: stugna_p         (Стугна-П)
      8: district_p6      (район Р6)
"""

from __future__ import annotations

import argparse
import ctypes
import json
from pathlib import Path
import time
from typing import Optional
import winsound

import cv2

from recon_yolo_live import capture_ue4_client_bgr

DEFAULT_MANUAL_DIR = Path(r"D:\drone_ai_demos\p6_recon_manual_batch1")

P6_STAGE1_CLASSES = [
    "highrise_9",
    "wide_building",
    "key_building",
    "soldier",
    "aa_system",
    "pickup_aa",
    "minigun",
    "stugna_p",
    "district_p6",
]

_U32 = ctypes.WinDLL("user32", use_last_error=True)
_U32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_U32.GetAsyncKeyState.restype = ctypes.c_short


def _key_down(vk: int) -> bool:
    return bool(_U32.GetAsyncKeyState(vk) & 0x8000)


def ensure_manual_batch_dir(out_dir: Path = DEFAULT_MANUAL_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    cls_p = out_dir / "classes.txt"
    want = "\n".join(P6_STAGE1_CLASSES) + "\n"
    if (not cls_p.exists()) or (cls_p.read_text(encoding="utf-8", errors="ignore").strip() != want.strip()):
        cls_p.write_text(want, encoding="utf-8")
    return out_dir


def _next_frame_index(out_dir: Path) -> int:
    max_i = 0
    if out_dir.exists():
        for p in out_dir.glob("p6_manual_*.jpg"):
            stem = p.stem.replace("p6_manual_", "")
            if stem.isdigit():
                max_i = max(max_i, int(stem))
    return max_i + 1


class P6ManualCaptureController:
    """Monitors `[F7]` single shot & `[F8]` 0.8s continuous orbit capture in Recon Drone mode."""

    def __init__(self, out_dir: Path = DEFAULT_MANUAL_DIR, size_wh=(1280, 720), auto_interval_s: float = 0.80):
        self.out_dir = ensure_manual_batch_dir(Path(out_dir))
        self.size_wh = (int(size_wh[0]), int(size_wh[1]))
        self.auto_interval_s = max(0.35, float(auto_interval_s))
        self.next_idx = _next_frame_index(self.out_dir)
        self.saved_count = len(list(self.out_dir.glob("p6_manual_*.jpg")))
        self.auto_active = False
        self.last_auto_ts = 0.0
        self.last_saved_name = ""
        self._prev_f7 = False
        self._prev_f8 = False

    def _beep(self, freq: int, ms: int) -> None:
        try:
            winsound.Beep(freq, ms)
        except Exception:
            pass

    def capture_once(self, hwnd: Optional[int], meta: Optional[dict] = None) -> Optional[Path]:
        if not hwnd:
            return None
        bgr, cap_mode = capture_ue4_client_bgr(hwnd)
        if bgr is None or bgr.size == 0:
            return None
        if (bgr.shape[1], bgr.shape[0]) != self.size_wh:
            bgr = cv2.resize(bgr, self.size_wh, interpolation=cv2.INTER_AREA)

        fname = f"p6_manual_{self.next_idx:04d}.jpg"
        fpath = self.out_dir / fname
        cv2.imwrite(str(fpath), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        if meta is not None:
            m_out = dict(meta)
            m_out["cap_mode"] = cap_mode
            m_out["ts"] = round(time.time(), 3)
            fpath.with_suffix(".meta.json").write_text(json.dumps(m_out, ensure_ascii=False, indent=2), encoding="utf-8")
        self.next_idx += 1
        self.saved_count += 1
        self.last_saved_name = fname
        return fpath

    def poll_tick(self, hwnd: Optional[int], active: bool, rd_dict: Optional[dict] = None) -> dict:
        f7_now = _key_down(0x76)
        f8_now = _key_down(0x77)
        f7_edge = f7_now and (not self._prev_f7)
        f8_edge = f8_now and (not self._prev_f8)
        self._prev_f7 = f7_now
        self._prev_f8 = f8_now

        if not active:
            self.auto_active = False
            return self.status_dict()

        if f8_edge:
            self.auto_active = not self.auto_active
            self.last_auto_ts = 0.0
            self._beep(1080 if self.auto_active else 620, 90)

        now = time.time()
        should_cap = f7_edge or (self.auto_active and ((now - self.last_auto_ts) >= self.auto_interval_s))
        if should_cap and hwnd:
            p = self.capture_once(hwnd, meta=rd_dict or {})
            if p is not None:
                if f7_edge:
                    self._beep(1320, 75)
                if self.auto_active:
                    self.last_auto_ts = now

        return self.status_dict()

    def status_dict(self) -> dict:
        return {
            "count": int(self.saved_count),
            "auto": bool(self.auto_active),
            "last": self.last_saved_name,
            "dir": str(self.out_dir),
        }


def _find_ue4_hwnd() -> Optional[int]:
    try:
        import win32gui
        found = []

        def _cb(h, _):
            if win32gui.IsWindowVisible(h):
                t = (win32gui.GetWindowText(h) or "").lower()
                if ("dronefactorysim" in t) or ("flyingexamplemap" in t) or ("unreal" in t):
                    found.append(int(h))

        win32gui.EnumWindows(_cb, None)
        return found[0] if found else None
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Standalone P6 Recon Drone manual screenshot capture tool.")
    parser.add_argument("--out", type=str, default=str(DEFAULT_MANUAL_DIR))
    parser.add_argument("--interval", type=float, default=0.80)
    args = parser.parse_args()

    ctrl = P6ManualCaptureController(out_dir=Path(args.out), auto_interval_s=args.interval)
    print("============================================================")
    print("  P6 RECON DRONE MANUAL CAPTURE (Stage 1)")
    print(f"  Output: {ctrl.out_dir}")
    print("  [F7]  Save single HUD-free 1280x720 screenshot")
    print("  [F8]  Toggle continuous orbit auto-capture (0.8s)")
    print("  [F10] Stop & exit")
    print("============================================================", flush=True)

    while True:
        if _key_down(0x79):  # F10
            print(f"STOPPED. Total saved screenshots: {ctrl.saved_count}", flush=True)
            break
        hwnd = _find_ue4_hwnd()
        prev_c = ctrl.saved_count
        st = ctrl.poll_tick(hwnd, active=True, rd_dict={"source": "standalone_f7_f8"})
        if st["count"] != prev_c:
            print(f"  [SAVED #{st['count']}] {st['last']} (auto={st['auto']})", flush=True)
        time.sleep(0.05)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
