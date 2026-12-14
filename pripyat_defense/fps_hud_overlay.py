# -*- coding: utf-8 -*-
"""
Click-Through Transparent On-Screen FPS HUD Overlay (`fps_hud_overlay.py`):
Extends `CommanderHUD` (which serves as the `[Tab]` Tactical Tablet & Exit window) with a
borderless, Win32 click-through (`WS_EX_TRANSPARENT | WS_EX_LAYERED`) Tkinter `Toplevel`
anchored directly over the active `UE4Editor` window.

Displays:
  - Dynamic 4-line Crosshair (automatically hidden in 3D AK-47 iron-sight ADS) + Hit/Kill X-marker
  - Red Damage Vignette on hit or critical HP
  - Bottom-Left Vitals: `ЗДОРОВЬЕ`, `БРОНЯ`, `[H] Аптечка`
  - Bottom-Right Weapon: `АК-47 7.62x39 [АВТ/ОД]`, `Магазин / Запас`, `[G] ГП-25`, `[R] Перезарядка`
  - Top Tactical Status + Supply Crate `[E]` prompt + Bottom Controls Legend
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import os
import random
import time
import tkinter as tk
from typing import Optional

from commander_hud import CommanderHUD
from p6_recon_capture import P6ManualCaptureController
from recon_yolo_live import ReconYoloLiveVision

_ARTY_ALLOWED_CLASSES = {"soldier", "aa_system", "pickup_aa", "minigun", "stugna_p"}
_FPV_TRACK_CLASSES = _ARTY_ALLOWED_CLASSES | {"window_opening", "vehicle"}
_ARTY_CLS_RU = {
    "soldier": "СОЛДАТ",
    "aa_system": "ПВО",
    "pickup_aa": "ПИКАП ПВО",
    "minigun": "МИНИГАН",
    "stugna_p": "СТУГНА-П",
    "window_opening": "ОКНО",
    "vehicle": "ТЕХНИКА",
}

_U32 = ctypes.WinDLL("user32", use_last_error=True)
_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_LAYERED = 0x00080000
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_SW_RESTORE = 9
_KEY_BG = "#010203"


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_U32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
_U32.EnumWindows.restype = wintypes.BOOL
_U32.IsWindow.argtypes = [wintypes.HWND]
_U32.IsWindow.restype = wintypes.BOOL
_U32.IsWindowVisible.argtypes = [wintypes.HWND]
_U32.IsWindowVisible.restype = wintypes.BOOL
_U32.GetForegroundWindow.argtypes = []
_U32.GetForegroundWindow.restype = wintypes.HWND
_U32.GetParent.argtypes = [wintypes.HWND]
_U32.GetParent.restype = wintypes.HWND
_U32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_U32.GetWindowTextLengthW.restype = ctypes.c_int
_U32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_U32.GetWindowTextW.restype = ctypes.c_int
_U32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
_U32.GetWindowRect.restype = wintypes.BOOL
_U32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_U32.ShowWindow.restype = wintypes.BOOL
_U32.SetForegroundWindow.argtypes = [wintypes.HWND]
_U32.SetForegroundWindow.restype = wintypes.BOOL
_U32.IsIconic.argtypes = [wintypes.HWND]
_U32.IsIconic.restype = wintypes.BOOL

_LONG_PTR = ctypes.c_ssize_t
_get_win_long_ptr = getattr(_U32, "GetWindowLongPtrW", None)
if _get_win_long_ptr is not None:
    _get_win_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
    _get_win_long_ptr.restype = _LONG_PTR
else:
    _get_win_long_ptr = _U32.GetWindowLongW
    _get_win_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
    _get_win_long_ptr.restype = ctypes.c_long

_set_win_long_ptr = getattr(_U32, "SetWindowLongPtrW", None)
if _set_win_long_ptr is not None:
    _set_win_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int, _LONG_PTR]
    _set_win_long_ptr.restype = _LONG_PTR
else:
    _set_win_long_ptr = _U32.SetWindowLongW
    _set_win_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _set_win_long_ptr.restype = ctypes.c_long


def _find_ue4_window() -> Optional[int]:
    result = []

    def _cb(hwnd, _lp):
        if not _U32.IsWindowVisible(hwnd):
            return True
        n = _U32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        _U32.GetWindowTextW(hwnd, buf, n + 1)
        t = buf.value
        if "DroneFactorySim" in t or "Unreal Editor" in t:
            result.append(hwnd)
        return True

    _U32.EnumWindows(_WNDENUMPROC(_cb), 0)
    return result[0] if result else None


class FPSDefenseHUD(CommanderHUD):
    """Dual-Window Hybrid: Companion Commander Tablet + Click-Through UE4 Viewport FPS HUD."""

    def __init__(self, cmd_port: int = 17788, hud_port: int = 17789):
        self._ue4_hwnd: Optional[int] = None
        self._last_geom = None
        self._overlay_visible = False
        super().__init__(cmd_port=cmd_port, hud_port=hud_port)
        self.root.title("ОБОРОНА ПРИПЯТИ [АК-47 FPS] — Планшет Командира ([Tab] курсор, закрыть — выход)")
        self.btn_enter_manual.config(text="К выбранному дому [F]")
        self.lbl_map_legend.config(
            text="★ Генерал ◆ Рук. ● ВЫ [АК-47] | ЛКМ дом, 2×ЛКМ перебросить бойца, ПКМ обзор [V]"
        )
        self.canvas.bind("<Double-Button-1>", self._on_map_double_lmb)
        self.root.bind("<KeyPress>", self._on_tablet_keypress)

        self.overlay = tk.Toplevel(self.root)
        self.overlay.overrideredirect(True)
        self.overlay.configure(bg=_KEY_BG)
        self.overlay.wm_attributes("-transparentcolor", _KEY_BG)
        self.overlay.wm_attributes("-topmost", True)
        self.ov_canvas = tk.Canvas(self.overlay, bg=_KEY_BG, highlightthickness=0, bd=0)
        self.ov_canvas.pack(fill=tk.BOTH, expand=True)
        self.overlay.update_idletasks()
        self._apply_clickthrough()
        self.overlay.withdraw()
        self.recon_yolo = ReconYoloLiveVision(
            coprocessor=self.coprocessor,
            start_worker=(os.environ.get("PRIPYAT_FPS_DRY_RUN") != "1"),
        )
        self.p6_capture = P6ManualCaptureController()
        self._last_arty_lock: Optional[dict] = None
        self._last_arty_targets: list[dict] = []
        self._last_arty_lock_ts = 0.0
        self._last_arty_udp_ts = 0.0
        self._last_arty_udp_key = None
        self._last_fpv_udp_ts = 0.0
        self._last_fpv_udp_key = None
        self._fpv_static_rng = random.Random(202612)
        self._kf_seen_ts: dict[int, float] = {}
        if os.environ.get("PRIPYAT_FPS_DRY_RUN") != "1":
            self.root.after(250, self._focus_ue4_window)

    def _collect_artillery_targets(self, y_boxes: list) -> tuple[Optional[dict], list[dict]]:
        """Collects ALL tactical YOLOv8 targets on screen (soldier/aa/pickup/minigun/stugna_p) for battery sheaf fire."""
        prio_map = {"pickup_aa": 0, "aa_system": 1, "stugna_p": 2, "minigun": 3, "soldier": 4}
        cands: list[tuple[tuple, dict]] = []
        for b in y_boxes or ():
            cls_nm = str(b.get("cls", ""))
            if cls_nm not in _ARTY_ALLOWED_CLASSES:
                continue
            conf = float(b.get("conf", 0.0))
            if conf < 0.18:
                continue
            u1 = float(b.get("u1", 0.0))
            v1 = float(b.get("v1", 0.0))
            u2 = float(b.get("u2", 0.0))
            v2 = float(b.get("v2", 0.0))
            if u2 <= u1 or v2 <= v1:
                continue
            uc = 0.5 * (u1 + u2)
            vc = 0.5 * (v1 + v2)
            inside = ((u1 - 0.032) <= 0.5 <= (u2 + 0.032)) and ((v1 - 0.032) <= 0.5 <= (v2 + 0.032))
            d = math.hypot(uc - 0.5, vc - 0.5)
            near_center = inside or (d <= 0.072)
            prio = prio_map.get(cls_nm, 5)
            sort_key = (0 if near_center else 1, prio, d - conf * 0.05)
            cands.append((
                sort_key,
                {
                    "locked": True,
                    "is_primary": False,
                    "cls": cls_nm,
                    "label": _ARTY_CLS_RU.get(cls_nm, str(b.get("label", cls_nm))),
                    "conf": round(conf, 3),
                    "u_cx": round(uc, 4),
                    "v_cy": round(vc, 4),
                    "u1": round(u1, 4),
                    "v1": round(v1, 4),
                    "u2": round(u2, 4),
                    "v2": round(v2, 4),
                },
            ))

        cands.sort(key=lambda pair: pair[0])
        targets = [pair[1] for pair in cands[:12]]
        now = time.monotonic()
        if targets:
            targets[0]["is_primary"] = True
            self._last_arty_lock = targets[0]
            self._last_arty_targets = targets
            self._last_arty_lock_ts = now
            return targets[0], targets
        if self._last_arty_lock is not None and self._last_arty_targets and (now - self._last_arty_lock_ts) <= 0.95:
            return self._last_arty_lock, self._last_arty_targets
        self._last_arty_lock = None
        self._last_arty_targets = []
        return None, []

    def _select_reticle_artillery_target(self, y_boxes: list) -> Optional[dict]:
        """Returns the primary tactical YOLOv8 box under/closest to crosshair (0.5, 0.5)."""
        primary, _ = self._collect_artillery_targets(y_boxes)
        return primary

    def run(self) -> None:
        try:
            super().run()
        finally:
            self.recon_yolo.stop()

    def _focus_ue4_window(self) -> None:
        if not self._ue4_hwnd or not _U32.IsWindow(self._ue4_hwnd):
            self._ue4_hwnd = _find_ue4_window()
        if self._ue4_hwnd:
            try:
                if _U32.IsIconic(self._ue4_hwnd):
                    _U32.ShowWindow(self._ue4_hwnd, _SW_RESTORE)
                _U32.SetForegroundWindow(self._ue4_hwnd)
            except Exception:
                pass

    def _on_tablet_keypress(self, ev) -> None:
        if getattr(ev, "keycode", 0) in (87, 65, 83, 68, 37, 38, 39, 40):
            self._focus_ue4_window()

    def _on_map_double_lmb(self, ev) -> None:
        wx, wy = self._canvas_to_world(ev.x, ev.y)
        self.send_cmd({"cmd": "teleport_player", "x": round(wx, 1), "y": round(wy, 1)})

    def send_cmd(self, payload: dict) -> None:
        super().send_cmd(payload)
        if payload.get("cmd") in ("enter_manual", "teleport_player", "toggle_recon_drone"):
            self.root.after(50, self._focus_ue4_window)

    def _apply_clickthrough(self) -> None:
        try:
            raw = self.overlay.winfo_id()
            hwnd = _U32.GetParent(raw) or raw
            style = _get_win_long_ptr(hwnd, _GWL_EXSTYLE)
            new_style = style | _WS_EX_LAYERED | _WS_EX_TRANSPARENT | _WS_EX_TOPMOST | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE
            _set_win_long_ptr(hwnd, _GWL_EXSTYLE, new_style)
        except Exception:
            pass

    def _sync_overlay_geometry(self) -> Optional[tuple[int, int]]:
        if not self._ue4_hwnd or not _U32.IsWindow(self._ue4_hwnd):
            self._ue4_hwnd = _find_ue4_window()
        if not self._ue4_hwnd:
            if self._overlay_visible:
                self.overlay.withdraw()
                self._overlay_visible = False
            return None

        fg = _U32.GetForegroundWindow()
        if fg != self._ue4_hwnd:
            if self._overlay_visible:
                self.overlay.withdraw()
                self._overlay_visible = False
            return None

        rc = _RECT()
        if not _U32.GetWindowRect(self._ue4_hwnd, ctypes.byref(rc)):
            return None
        w = max(320, (rc.right - rc.left) - 16)
        h = max(240, (rc.bottom - rc.top) - 40)
        x = rc.left + 8
        y = rc.top + 32
        geom = (w, h, x, y)
        if geom != self._last_geom:
            self.overlay.geometry(f"{w}x{h}+{x}+{y}")
            self._last_geom = geom
        if not self._overlay_visible:
            self.overlay.deiconify()
            self._apply_clickthrough()
            self._overlay_visible = True
        return w, h

    def _draw_recon_drone_hud(self, w: int, h: int, st: dict, fps: dict, rd: dict) -> None:
        c = self.ov_canvas
        cx, cy = w / 2.0, h / 2.0
        therm = bool(rd.get("thermal", False))
        ink = "#d9f99d" if therm else "#38bdf8"
        sub_ink = "#f8fafc" if therm else "#bae6fd"
        bg_box = "#071310" if therm else "#08121c"

        # 1) Outer EO/IR Camera Corners
        m = 26
        clen = 34
        for sx, sy, px, py in ((1, 1, m, m), (-1, 1, w - m, m), (1, -1, m, h - m), (-1, -1, w - m, h - m)):
            c.create_line(px, py, px + sx * clen, py, fill=ink, width=2)
            c.create_line(px, py, px, py + sy * clen, fill=ink, width=2)

        # 2) Top Tactical Bar
        cx, cy = w / 2.0, h / 2.0
        if st.get("sandbox_p6") or st.get("phase") == "P6_SANDBOX":
            top_txt = (
                "БПЛА-МАТКА (НОСИТЕЛЬ РОЯ FPV)  •  РАЙОН Р6  •  "
                "[F9] След. дом Р6  •  [F7] Снимок  •  [F8] Авто-серия"
            )
            if st.get("p6_stage2"):
                t_s = max(0, int(round(float(st.get("p6_timer_s", 300.0)))))
                mm, ss = divmod(t_s, 60)
                s2 = st.get("p6_stage2") or {}
                d_m = int(rd.get("p6_dist_m", 0))
                min_bm = int(rd.get("min_bot_m", d_m))
                fl_n = int(s2.get("flares_active", 0))
                cued_n = int(s2.get("inf_flare_cued", 0)) + int(s2.get("aa_flare_cued", 0))
                if fl_n > 0:
                    zone_s = f"🚨 РАКЕТА-ТРЕВОГА ({fl_n}) • ЦЕЛЕУКАЗАНИЕ:{cued_n}"
                elif min_bm <= 680:
                    zone_s = f"⚠ ОБНАРУЖЕНИЕ <=680м (БОТ {min_bm}м)"
                elif d_m <= 1500:
                    zone_s = f"СКРЫТНО • БОТ {min_bm}м (>680м)"
                elif d_m <= 3500:
                    zone_s = f"СКРЫТНО • БОТ {min_bm}м • ПВО 3.5км"
                else:
                    zone_s = f"БЕЗОПАСНО • БОТ {min_bm}м"
                top_txt = (
                    f"⏱ ЭТАП 2 Р6 {mm:02d}:{ss:02d}  •  ДО Р6: {d_m / 1000.0:.2f}км [{zone_s}]  •  "
                    f"HP:{int(round(float(rd.get('hp', 240))))}/{int(round(float(rd.get('max_hp', 240))))}  •  "
                    f"ПВО:{int(s2.get('aa_operational', 0))}  •  [ЛКМ] Арта • [K] FPV"
                )
            if rd.get("under_fire") or rd.get("hit_flash"):
                uf_w = min(420.0, max(280.0, w - 780.0)) if w >= 920 else 360.0
                uf_cx = 0.5 * (342.0 + max(780.0, w - 455.0)) if w < 1440 else cx
                c.create_rectangle(uf_cx - 0.5 * uf_w, 48, uf_cx + 0.5 * uf_w, 74, fill="#450a0a", outline="#ef4444", width=2)
                c.create_text(
                    uf_cx, 61,
                    text=f"⚠ ВНИМАНИЕ: ОБСТРЕЛ ({rd.get('attacker_ru') or 'ПВО / АК'})!"[:52],
                    fill="#fecaca", font=("Consolas", 9 if uf_w < 390 else 10, "bold"),
                )
        else:
            ph_ru = {"MORNING_SUPPLY": "УТРО (Снабжение)", "WAVE_COMBAT": f"ВОЛНА {st.get('wave', 1)}", "GAME_OVER": "ПОРАЖЕНИЕ"}.get(st.get("phase", ""), "")
            top_txt = (
                f"БПЛА-МАТКА (НОСИТЕЛЬ РОЯ FPV)  •  День {st.get('day', 1)} | {ph_ru} ({st.get('phase_timer', 0):.0f}с)  •  "
                f"Врагов: {len(st.get('enemies', []))}  •  Штаб: {st.get('pier_hp', 0)}/{st.get('pier_max_hp', 1500)} HP"
            )
        tw = min(w - 40, 860)
        c.create_rectangle((w - tw) / 2, 10, (w + tw) / 2, 38, fill=bg_box, outline=ink, width=1)
        c.create_text(w / 2, 24, text=top_txt, fill=sub_ink, font=("Segoe UI", 10, "bold"))

        # 3) Top-Left Sensor Mode Badge + Live CUDA YOLOv8 Status Badge
        c.create_rectangle(18, 48, 336, 92, fill=bg_box, outline=ink, width=1)
        mode_lbl = "ТЕПЛОВИЗОР ИК (БГ) [F]" if therm else "ДНЕВНАЯ КАМЕРА ТВ [F]"
        c.create_text(28, 62, anchor="w", text=f"● REC   {mode_lbl}", fill=("#4ade80" if therm else "#38bdf8"), font=("Consolas", 10, "bold"))
        c.create_text(28, 80, anchor="w", text=f"FOV {rd.get('fov', 78.0):.1f}°  •  [C] К бойцу", fill="#cbd5e1", font=("Consolas", 9))

        yres = rd.get("yolo_override") if isinstance(rd.get("yolo_override"), dict) else self.recon_yolo.get_latest()
        y_boxes = list(yres.get("boxes", []))
        y_model = str(yres.get("model", "pripyat_p6_recon_v1"))
        y_ready = bool(yres.get("ready", False))
        act_dist = str(yres.get("active_district", ""))
        act_conf = float(yres.get("district_conf", 0.0))
        p6_aimed = bool(yres.get("p6_aimed", False))
        if st.get("sandbox_p6") and (-27500.0 <= float(rd.get("x", 99999.0)) <= 12500.0) and (11000.0 <= float(rd.get("y", -99999.0)) <= 41000.0):
            if not act_dist:
                act_dist = "РАЙОН Р6"
            if y_boxes:
                p6_aimed = True
        if p6_aimed:
            for yb in y_boxes:
                if (not yb.get("is_district")) or (yb.get("cls") in ("D6_south_market", "district_p6")):
                    yb = dict(yb)
        dist_boxes = [b for b in y_boxes if b.get("is_district")]
        obj_boxes = [b for b in y_boxes if not b.get("is_district")]

        c.create_rectangle(18, 98, 412, 162, fill=bg_box, outline=("#ef4444" if p6_aimed else ("#22c55e" if y_ready else "#f59e0b")), width=(2 if p6_aimed else 1))
        c.create_text(28, 111, anchor="w", text=f"ИИ ЗРЕНИЕ: {y_model} [CUDA]", fill=("#f87171" if p6_aimed else ("#86efac" if y_ready else "#fde047")), font=("Consolas", 9, "bold"))
        if y_ready:
            if p6_aimed:
                dist_line = f"● РАЙОН №6 НАВЕДЁН — ОБЪЕКТЫ Р6 КРАСНЫМ ({act_conf:.2f})"
            else:
                dist_line = f"РАЙОН: {act_dist} ({act_conf:.2f})" if act_dist else "РАЙОН: поиск ориентиров..."
            c.create_text(28, 129, anchor="w", text=dist_line, fill=("#ef4444" if p6_aimed else ("#fde047" if act_dist else "#94a3b8")), font=("Consolas", 9, "bold"))
            c.create_text(
                28, 147, anchor="w",
                text=f"Районов: {len(dist_boxes)}  •  Объектов: {len(obj_boxes)}  •  {float(yres.get('ms', 0.0)):.1f} мс",
                fill="#cbd5e1", font=("Consolas", 8, "bold"),
            )
        else:
            c.create_text(28, 129, anchor="w", text="Ожидание обучения Stage-1 Р6 [F7/F8 -> start_p6_supplement_and_train.bat]", fill="#fbbf24", font=("Consolas", 8, "bold"))
            c.create_text(28, 147, anchor="w", text="Р6: 9-этажка, широкое, ключевое, солдат, ПВО, пикап, миниган, Стугна-П", fill="#94a3b8", font=("Consolas", 8))

        if st.get("sandbox_p6"):
            cap_st = self.p6_capture.status_dict()
            c.create_rectangle(18, 168, 412, 194, fill=bg_box, outline=("#4ade80" if cap_st["auto"] else "#38bdf8"), width=1)
            auto_tag = " [АВТО-СЪЁМКА ВКЛ]" if cap_st["auto"] else ""
            c.create_text(
                28, 181, anchor="w",
                text=f"[F7] Снимок | [F8] Авто | [F9] След. дом Р6 — Кадров: {cap_st['count']}{auto_tag}",
                fill=("#4ade80" if cap_st["auto"] else "#7dd3fc"),
                font=("Consolas", 8, "bold"),
            )

        # 4) Central Gimbal Crosshair & Mil-Dot Reticle + Zoom Frame
        zoom = float(rd.get("zoom", 1.0))
        bw = max(55.0, min(210.0, 220.0 / (zoom ** 0.45)))
        bh = bw * 0.65
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            kx, ky = cx + sx * bw, cy + sy * bh
            c.create_line(kx, ky, kx - sx * 18, ky, fill=ink, width=2)
            c.create_line(kx, ky, kx, ky - sy * 14, fill=ink, width=2)

        gap = 10
        arm = 44
        c.create_line(cx - gap - arm, cy, cx - gap, cy, fill=ink, width=2)
        c.create_line(cx + gap, cy, cx + gap + arm, cy, fill=ink, width=2)
        c.create_line(cx, cy - gap - arm, cx, cy - gap, fill=ink, width=2)
        c.create_line(cx, cy + gap, cx, cy + gap + arm, fill=ink, width=2)
        c.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill="#ef4444" if therm else "#fde047", outline="")
        for t_i in (1, 2, 3):
            off = gap + t_i * 11
            c.create_line(cx - off, cy - 3, cx - off, cy + 3, fill=ink, width=1)
            c.create_line(cx + off, cy - 3, cx + off, cy + 3, fill=ink, width=1)
            c.create_line(cx - 3, cy + off, cx + 3, cy + off, fill=ink, width=1)

        c.create_rectangle(cx - 158, cy + bh + 12, cx + 158, cy + bh + 34, fill=bg_box, outline=ink, width=1)
        p_mode = "[НАКЛОН]" if rd.get("gimbal_tilting") else "[ПКМ / ↑↓ / Z·X]"
        c.create_text(
            cx, cy + bh + 23,
            text=f"ДАЛЬН: {rd.get('range_m', 0)} м  |  НАКЛОН: {rd.get('pitch', 0.0):+.0f}° {p_mode}",
            fill=sub_ink, font=("Consolas", 9, "bold"),
        )
        mlbl = rd.get("marked_label", "")
        if mlbl:
            c.create_text(cx, cy - bh - 16, text=f"✦ ЦЕЛЬ ОТМЕЧЕНА: {mlbl}", fill="#f87171", font=("Segoe UI", 10, "bold"))

        # 5) Zoom Gauge below reticle
        z_pct = max(0.0, min(1.0, (zoom - 1.0) / 9.0))
        c.create_rectangle(cx - 110, cy + bh + 40, cx + 110, cy + bh + 64, fill=bg_box, outline="#334155")
        c.create_rectangle(cx - 102, cy + bh + 55, cx - 102 + 204 * z_pct, cy + bh + 60, fill=ink, outline="")
        c.create_text(cx, cy + bh + 48, text=f"[Q] -   ЗУМ {zoom:.1f}×   + [E]", fill="#fde047", font=("Consolas", 9, "bold"))

        # 6) Flight Telemetry (Left Alt & Right Speed/Heading)
        c.create_rectangle(18, h * 0.44, 154, h * 0.56, fill=bg_box, outline=ink, width=1)
        c.create_text(28, h * 0.48, anchor="w", text=f"ВЫС: {rd.get('agl_m', 0.0):.1f} м", fill=sub_ink, font=("Consolas", 11, "bold"))
        cl = float(rd.get("climb_mps", 0.0))
        arr = "▲" if cl > 0.4 else ("▼" if cl < -0.4 else "●")
        c.create_text(28, h * 0.525, anchor="w", text=f"{arr} {cl:+.1f} м/с", fill=("#4ade80" if cl >= -0.4 else "#fb923c"), font=("Consolas", 10, "bold"))

        # 7) Real Pixel-Only YOLOv8 Detections Overlay (Districts first dashed, Targets on top)
        for b in dist_boxes:
            x1 = float(b["u1"]) * w
            y1 = float(b["v1"]) * h
            x2 = float(b["u2"]) * w
            y2 = float(b["v2"]) * h
            if x2 <= x1 + 6 or y2 <= y1 + 6:
                continue
            col = "#ef4444" if (p6_aimed and b.get("cls") in ("D6_south_market", "district_p6")) else str(b.get("color", "#38bdf8"))
            c.create_rectangle(x1, y1, x2, y2, outline=col, width=2, dash=(8, 5))
            d_txt = f"{b.get('label', b.get('cls', ''))} {float(b.get('conf', 0.0)):.2f}"
            ty0 = min(h - 20.0, max(2.0, y1 + 2.0))
            tx1 = min(w - 2.0, x1 + max(110.0, len(d_txt) * 7.2 + 12.0))
            c.create_rectangle(x1 + 2.0, ty0, tx1, ty0 + 16.0, fill=bg_box, outline=col, width=1)
            c.create_text(x1 + 6.0, ty0 + 8.0, anchor="w", text=d_txt, fill=col, font=("Consolas", 8, "bold"))

        # Render buildings first (2px outline), then tactical units on top (3px bold brackets); RED when p6_aimed!
        bldg_cls_set = {"highrise_9", "wide_building", "key_building"}
        ordered_objs = sorted(obj_boxes, key=lambda b: 0 if (b.get("is_bldg") or b.get("cls") in bldg_cls_set) else 1)
        lock_box, lock_targets = self._collect_artillery_targets(y_boxes)
        for b in ordered_objs:
            x1 = float(b["u1"]) * w
            y1 = float(b["v1"]) * h
            x2 = float(b["u2"]) * w
            y2 = float(b["v2"]) * h
            if x2 <= x1 + 2 or y2 <= y1 + 2:
                continue
            is_bldg = bool(b.get("is_bldg") or b.get("cls") in bldg_cls_set)
            matched_t = None
            for lt in lock_targets:
                if (
                    b.get("cls") == lt.get("cls")
                    and abs(float(b.get("u1", 0.0)) - float(lt.get("u1", -9.0))) < 0.012
                    and abs(float(b.get("v1", 0.0)) - float(lt.get("v1", -9.0))) < 0.012
                ):
                    matched_t = lt
                    break
            is_locked = bool(matched_t is not None)
            is_primary = bool(matched_t and matched_t.get("is_primary"))
            col = "#fde047" if is_primary else ("#fb923c" if is_locked else ("#ef4444" if p6_aimed else str(b.get("color", "#22c55e"))))
            c.create_rectangle(x1, y1, x2, y2, outline=col, width=(3 if is_locked else 2))
            if not is_bldg:
                bl_x = min(14.0, max(5.0, (x2 - x1) * 0.22))
                bl_y = min(14.0, max(5.0, (y2 - y1) * 0.22))
                for sx, sy, px, py in ((1, 1, x1, y1), (-1, 1, x2, y1), (1, -1, x1, y2), (-1, -1, x2, y2)):
                    c.create_line(px, py, px + sx * bl_x, py, fill=col, width=(4 if is_locked else 3))
                    c.create_line(px, py, px, py + sy * bl_y, fill=col, width=(4 if is_locked else 3))
            tag_txt = f"🎯 {b.get('label', b.get('cls', ''))} {float(b.get('conf', 0.0)):.2f}" if is_locked else f"{b.get('label', b.get('cls', ''))} {float(b.get('conf', 0.0)):.2f}"
            ty0 = max(2.0, y1 - 16.0)
            tx1 = min(w - 2.0, x1 + max(84.0, len(tag_txt) * 6.9 + 10.0))
            c.create_rectangle(x1, ty0, tx1, ty0 + 15.0, fill=bg_box, outline=col, width=1)
            c.create_text(x1 + 4.0, ty0 + 7.5, anchor="w", text=tag_txt, fill=col, font=("Consolas", 8, "bold"))

        # 7a-bis) Projected 3D Signal Flare Tactical Markers (RSP-30)
        for fl_m in (rd.get("flares") or []):
            fx = float(fl_m.get("u", -1.0)) * w
            fy = float(fl_m.get("v", -1.0)) * h
            if fx < 10.0 or fx > w - 10.0 or fy < 10.0 or fy > h - 10.0:
                continue
            r_d = 12.0
            pts = (fx, fy - r_d, fx + r_d, fy, fx, fy + r_d, fx - r_d, fy)
            c.create_polygon(*pts, outline="#ff4500", fill="", width=2)
            c.create_text(
                fx, fy - 18.0,
                text=f"РАКЕТА #{int(fl_m.get('id', 0))} • {int(fl_m.get('dist_m', 0))}м ({float(fl_m.get('ttl_left', 0.0)):.0f}с)",
                fill="#fb923c", font=("Consolas", 8, "bold"),
            )

        # 7b) Artillery D-30 Fire-Control & BDA Panel (Left)
        arty = rd.get("arty") or {}
        fpv_d = rd.get("fpv") or {}
        fpv_air = int(fpv_d.get("airborne", 0))
        fpv_ammo = int(fpv_d.get("ammo", 12))
        fpv_max = int(fpv_d.get("max_ammo", 12))
        fpv_rel = float(fpv_d.get("reload_s", 0.0))
        salvo_ready_n = min(len(lock_targets), fpv_ammo)
        if lock_targets:
            cnt_by_cls: dict[str, int] = {}
            for lt in lock_targets:
                lbl_lt = str(lt.get("label", lt.get("cls", "")))
                cnt_by_cls[lbl_lt] = cnt_by_cls.get(lbl_lt, 0) + 1
            summary_ru = ", ".join(f"{k}×{v}" if v > 1 else k for k, v in cnt_by_cls.items())
            salvo_hint = f"  •  [K] ЗАЛП РОЯ FPV ({salvo_ready_n} шт.)" if salvo_ready_n > 0 else ""
            c.create_text(
                cx, cy - bh - 34,
                text=f"🎯 ЦЕЛИ ИИ ({len(lock_targets)}): {summary_ru} — [ЛКМ/G] АРТА Д-30{salvo_hint}",
                fill="#fde047", font=("Segoe UI", 9, "bold"),
            )
        ay0 = 200 if st.get("sandbox_p6") else 170
        ay1 = ay0 + 82
        in_fl = int(arty.get("in_flight", 0))
        a_cd = float(arty.get("cooldown_s", 0.0))
        a_outline = "#ef4444" if in_fl > 0 else ("#fde047" if lock_targets else "#334155")
        c.create_rectangle(18, ay0, 528, ay1, fill=bg_box, outline=a_outline, width=(2 if (lock_targets or in_fl > 0) else 1))
        if in_fl > 0:
            bat_st = f"СНАРЯДЫ В ПОЛЁТЕ: {in_fl} ({float(arty.get('eta_s', 0.0)):.1f} с)"
            bat_col = "#f87171"
        elif a_cd > 0.0:
            bat_st = f"ПЕРЕЗАРЯДКА БАТАРЕИ Д-30: {a_cd:.1f} с"
            bat_col = "#fb923c"
        elif lock_targets:
            bat_st = f"ГОТОВА ({len(lock_targets)} цел.): {arty.get('next_stage_ru', 'ПРИСТРЕЛКА БАТАРЕИ')}"
            bat_col = "#fde047"
        else:
            bat_st = "ОЖИДАНИЕ ЦЕЛЕЙ ИИ (СОЛДАТ / ПВО / ПИКАП / МИНИГАН / СТУГНА-П)"
            bat_col = "#94a3b8"
        c.create_text(
            28, ay0 + 14, anchor="w",
            text=(
                f"АРТИЛЛЕРИЯ 122-мм Д-30  •  Поражено: {int(arty.get('kills', 0))} • "
                f"Ран./Подбито: {int(arty.get('damaged', 0))} • Подавлено: {int(arty.get('suppressed', 0))}"
            ),
            fill="#e2e8f0", font=("Consolas", 8, "bold"),
        )
        c.create_text(28, ay0 + 34, anchor="w", text=bat_st, fill=bat_col, font=("Consolas", 8, "bold"))
        bda_str = str(arty.get("bda", ""))[:84]
        c.create_text(28, ay0 + 58, anchor="w", text=bda_str, fill="#cbd5e1", font=("Consolas", 8))

        # 7c) Mothership FPV Swarm Launch Panel + Projected Airborne Drone Markers
        for mk in fpv_d.get("markers", []):
            mu = float(mk.get("u", -1.0))
            mv = float(mk.get("v", -1.0))
            if 0.02 <= mu <= 0.98 and 0.02 <= mv <= 0.98:
                mx, my = mu * w, mv * h
                mcol = "#ef4444" if mk.get("aa_threat") else "#fb923c"
                c.create_polygon(mx, my - 9, mx + 9, my, mx, my + 9, mx - 9, my, outline=mcol, fill="", width=2)
                c.create_text(mx + 13, my, anchor="w", text=f"◈ FPV#{mk.get('id', 1)} ({mk.get('dist_m', 0)}м)", fill=mcol, font=("Consolas", 8, "bold"))

        fx1 = w - 18
        fx_w = min(515, max(425, w - 845))
        fx0 = max(430, fx1 - fx_w)
        fy0 = 48
        fy1 = fy0 + 64
        max_f_chars = max(56, int((fx1 - fx0 - 20) / 6.0))
        f_outline = "#fb923c" if fpv_air > 0 else ("#4ade80" if (lock_targets and fpv_ammo > 0) else "#334155")
        c.create_rectangle(fx0, fy0, fx1, fy1, fill=bg_box, outline=f_outline, width=(2 if fpv_air > 0 else 1))
        rel_tag = f" (+1: {fpv_rel:.0f}с)" if fpv_ammo < fpv_max else ""
        hdr_fpv = f"ДРОН-МАТКА: РОЙ FPV [K] / ОЧКИ [3]  •  ПОДВЕС: {fpv_ammo}/{fpv_max}{rel_tag}  •  Уничт: {int(fpv_d.get('kills', 0))}"
        c.create_text(
            fx0 + 10, fy0 + 14, anchor="w",
            text=hdr_fpv[:max_f_chars],
            fill="#fb923c", font=("Consolas", 8, "bold"),
        )
        if fpv_air > 0:
            extra_tag = f" | [K] Доп. залп" if (lock_targets and fpv_ammo > 0) else ""
            fpv_st = f"РОЙ В ПОЛЁТЕ: {fpv_air} -> {fpv_d.get('lead_cls_ru', '')} (~{fpv_d.get('lead_dist_m', 0)} м)  |  [3] Очки ({fpv_air}){extra_tag}"
            fpv_scol = "#fde047"
        elif lock_targets and fpv_ammo > 0:
            fpv_st = f"ВИДИТ ЦЕЛЕЙ ИИ: {len(lock_targets)}  •  [K] ЗАЛП С ПОДВЕСА ({salvo_ready_n} FPV) | [3] В ОЧКАХ"
            fpv_scol = "#4ade80"
        else:
            fpv_st = "[K] Залп FPV с подвеса по целям ИИ  •  [3] Взлёт в очках 4:3"
            fpv_scol = "#94a3b8"
        c.create_text(fx0 + 10, fy0 + 32, anchor="w", text=fpv_st[:max_f_chars], fill=fpv_scol, font=("Consolas", 8, "bold"))
        c.create_text(fx0 + 10, fy0 + 50, anchor="w", text=str(fpv_d.get("bda", ""))[:max_f_chars], fill="#cbd5e1", font=("Consolas", 8))

        # 7d) CS:GO + Dota 2 Kill Feed (below Mothership panel) & Right Flight Telemetry
        kf_bottom = self._draw_kill_feed(w, h, st, y_top=float(fy1 + 8), streak_y=80.0)
        sy_h = max(68.0, h * 0.12)
        sy0 = min(h - sy_h - 32.0, max(h * 0.44, kf_bottom + 8.0))
        sy1 = sy0 + sy_h
        c.create_rectangle(w - 178, sy0, w - 18, sy1, fill=bg_box, outline=ink, width=1)
        c.create_text(w - 168, sy0 + sy_h * 0.34, anchor="w", text=f"СКОР: {rd.get('speed_kmh', 0):.0f} км/ч", fill=sub_ink, font=("Consolas", 11, "bold"))
        c.create_text(w - 168, sy0 + sy_h * 0.70, anchor="w", text=f"КУРС: {rd.get('yaw', 0):.0f}°", fill=ink, font=("Consolas", 10, "bold"))

        # 8) Bottom-Left Soldier Status + Banner
        hp = fps.get("hp", 100)
        max_hp = max(1, fps.get("max_hp", 100))
        bx0, by0 = 18, h - 86
        c.create_rectangle(bx0, by0, bx0 + 275, by0 + 50, fill=bg_box, outline="#334155", width=1)
        c.create_text(bx0 + 10, by0 + 16, anchor="w", text=f"БОЕЦ [АК-47]: ♥ {hp}/{max_hp} HP", fill="#22c55e" if hp > 50 else "#f59e0b", font=("Segoe UI", 9, "bold"))
        c.create_text(bx0 + 10, by0 + 34, anchor="w", text="[T] / [1] — Вернуться к бойцу", fill="#fde047", font=("Segoe UI", 9, "bold"))

        if not fps.get("mouse_locked", True):
            ml_cx = 0.5 * (342.0 + fx0) if w < 1440 else cx
            ml_hw = min(300.0, max(180.0, 0.5 * (fx0 - 348.0)))
            c.create_rectangle(ml_cx - ml_hw, 48, ml_cx + ml_hw, 74, fill=bg_box, outline="#38bdf8", width=1)
            c.create_text(ml_cx, 61, text="КУРСОР СВОБОДЕН: ЛКМ или [Tab] — вернуть БПЛА", fill="#7dd3fc", font=("Segoe UI", 9, "bold"))
        elif fps.get("banner") and (not ((st.get("kill_feed") or {}).get("streak"))):
            bn_cx = 0.5 * (342.0 + fx0) if w < 1440 else cx
            c.create_text(bn_cx, 58, text=str(fps["banner"])[:58], fill="#fde047", font=("Segoe UI", 9 if w < 1440 else 10, "bold"))

        # 9) Bottom Controls Bar
        hint = "WASD Полёт | ПКМ/↑↓/Z·X Наклон | Q/E Зум | F ИК | ЛКМ/G Арта | K Пуск FPV | 3 Очки FPV 4:3 | T/1 В бойца"
        c.create_rectangle(14, h - 26, w - 14, h - 6, fill=bg_box, outline="#1e293b")
        c.create_text(w / 2, h - 16, text=hint, fill="#94a3b8", font=("Segoe UI", 8))
        self._draw_fps_counter_badge(w, st)

    def _draw_fpv_goggles_hud(self, w: int, h: int, st: dict, fps: dict, rd: dict, fpv_d: dict) -> None:
        """Draws authentic 4:3 analog FPV goggles OSD with artificial horizon, VTX static & [F6] AI homing."""
        c = self.ov_canvas
        w_43 = min(w, int(round(h * (4.0 / 3.0))))
        x0 = max(0, (w - w_43) // 2)
        x1 = x0 + w_43
        cx, cy = 0.5 * (x0 + x1), 0.5 * h

        # 1) 4:3 Black Pillarbox Bars (avoid transparent key #010203!)
        if x0 > 2:
            c.create_rectangle(0, 0, x0, h, fill="#05070a", outline="")
        if x1 < w - 2:
            c.create_rectangle(x1, 0, w, h, fill="#05070a", outline="")
        c.create_rectangle(x0, 2, x1, h - 2, outline="#334155", width=2)

        g = fpv_d.get("goggles") or {}
        if fpv_d.get("static_out"):
            c.create_rectangle(x0 + 2, 2, x1 - 2, h - 2, fill="#11161d", outline="")
            for _ in range(34):
                sy = self._fpv_static_rng.randint(10, max(12, h - 12))
                sx_a = self._fpv_static_rng.randint(x0 + 8, max(x0 + 16, x1 - 80))
                sx_b = min(x1 - 8, sx_a + self._fpv_static_rng.randint(40, 260))
                scol = self._fpv_static_rng.choice(("#e2e8f0", "#94a3b8", "#475569", "#cbd5e1"))
                c.create_line(sx_a, sy, sx_b, sy, fill=scol, width=self._fpv_static_rng.randint(1, 3))
            c.create_rectangle(cx - 230, cy - 30, cx + 230, cy + 30, fill="#090d14", outline="#ef4444", width=2)
            c.create_text(cx, cy - 8, text="ПОТЕРЯ ВИДЕОСИГНАЛА 5.8 ГГц", fill="#ef4444", font=("Consolas", 13, "bold"))
            c.create_text(cx, cy + 14, text=str(fpv_d.get("bda", "Переключение на Разведчика..."))[:64], fill="#fde047", font=("Consolas", 9, "bold"))
            self._draw_kill_feed(w, h, st, y_top=78.0, streak_y=114.0)
            self._draw_fps_counter_badge(w, st)
            return

        # 2) Analog VTX Interference Scanlines & Hit Flash
        stat_lvl = float(g.get("static_level", 0.05))
        n_lines = int(min(22, max(1, stat_lvl * 22.0)))
        for _ in range(n_lines):
            sy = self._fpv_static_rng.randint(20, max(24, h - 20))
            sx_a = self._fpv_static_rng.randint(x0 + 6, max(x0 + 12, x1 - 60))
            sx_b = min(x1 - 6, sx_a + self._fpv_static_rng.randint(24, int(55 + 160 * stat_lvl)))
            c.create_line(sx_a, sy, sx_b, sy, fill="#cbd5e1", width=1)
        if g.get("hit_flash"):
            c.create_rectangle(x0 + 4, 4, x1 - 4, h - 4, outline="#ef4444", width=6)

        # 3) YOLOv8 Live Target Brackets inside 4:3 Crop
        yres = rd.get("yolo_override") if isinstance(rd.get("yolo_override"), dict) else self.recon_yolo.get_latest()
        y_boxes = list(yres.get("boxes", []))
        lock_box = self._select_fpv_target(y_boxes)
        auto_h = bool(g.get("auto_homing", True))
        for b in y_boxes:
            cls_nm = str(b.get("cls", ""))
            if cls_nm not in _FPV_TRACK_CLASSES:
                continue
            bx1 = max(float(x0 + 4), float(b.get("u1", 0.0)) * w)
            by1 = float(b.get("v1", 0.0)) * h
            bx2 = min(float(x1 - 4), float(b.get("u2", 0.0)) * w)
            by2 = float(b.get("v2", 0.0)) * h
            if bx2 <= bx1 + 3 or by2 <= by1 + 3:
                continue
            is_lk = bool(
                lock_box
                and b.get("cls") == lock_box.get("cls")
                and abs(float(b.get("u1", 0.0)) - float(lock_box.get("u1", -9.0))) < 0.015
            )
            bcol = ("#fde047" if auto_h else "#22d3ee") if is_lk else "#4ade80"
            c.create_rectangle(bx1, by1, bx2, by2, outline=bcol, width=(3 if is_lk else 1))
            lbl_s = f"{'⊕ ' if is_lk else ''}{b.get('label', cls_nm)} {float(b.get('conf', 0.0)):.2f}"
            c.create_text(bx1 + 3, max(12, by1 - 9), anchor="w", text=lbl_s, fill=bcol, font=("Consolas", 8, "bold"))

        # 4) Artificial Horizon (Roll & Pitch) + Center Crosshair
        roll_rad = math.radians(float(g.get("roll", 0.0)))
        pitch_px = float(g.get("pitch", 0.0)) * 2.2
        c_r, s_r = math.cos(roll_rad), math.sin(roll_rad)
        hor_col = "#fde047" if auto_h else "#f8fafc"
        for side in (-1, 1):
            px_in, py_in = side * 26.0, pitch_px
            px_out, py_out = side * 78.0, pitch_px
            x_a = cx + px_in * c_r - py_in * s_r
            y_a = cy + px_in * s_r + py_in * c_r
            x_b = cx + px_out * c_r - py_out * s_r
            y_b = cy + px_out * s_r + py_out * c_r
            c.create_line(x_a, y_a, x_b, y_b, fill=hor_col, width=2)
        c.create_line(cx - 14, cy, cx + 14, cy, fill="#ef4444", width=2)
        c.create_line(cx, cy - 14, cx, cy + 14, fill="#ef4444", width=2)
        c.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, outline="#fde047", width=2)

        # 5) Betaflight 4:3 Analog OSD Badges
        mode_txt = "● АВТО-ДОВОДКА ИИ [F6 / R = РУЧН]" if auto_h else "○ РУЧНОЙ ACRO [F6 / R = АВТО ИИ]"
        mode_col = "#fde047" if auto_h else "#22d3ee"
        fpv_air_g = int(fpv_d.get("airborne", 0))
        swarm_tag = f" [РОЙ: {fpv_air_g} • 3=СЛЕД]" if fpv_air_g >= 2 else ""
        c.create_rectangle(x0 + 14, 12, x1 - 14, 40, fill="#090f18", outline=mode_col, width=1)
        c.create_text(x0 + 24, 26, anchor="w", text=f"FPV-КАМИКАДЗЕ #{g.get('id', 1)}  4:3{swarm_tag}  •  {mode_txt}", fill=mode_col, font=("Consolas", 10, "bold"))
        c.create_text(x1 - 24, 26, anchor="e", text=f"ЦЕЛЬ: {g.get('cls_ru', '')} ({g.get('dist_m', 0)} м)", fill="#fb923c", font=("Consolas", 10, "bold"))

        sig = int(g.get("signal_pct", 100))
        sig_col = "#4ade80" if sig >= 60 else ("#fbbf24" if sig >= 32 else "#ef4444")
        c.create_rectangle(x0 + 14, 48, x0 + 214, 108, fill="#090f18", outline=sig_col, width=1)
        c.create_text(x0 + 24, 62, anchor="w", text=f"RSSI: {sig}%  |  4S: {g.get('batt_v', 16.5):.1f}V", fill=sig_col, font=("Consolas", 9, "bold"))
        c.create_text(x0 + 24, 80, anchor="w", text=f"СКОР: {g.get('speed_kmh', 0)} км/ч  •  {g.get('flight_s', 0.0):.1f}с", fill="#f8fafc", font=("Consolas", 9, "bold"))
        c.create_text(x0 + 24, 98, anchor="w", text=f"ВЫС: {g.get('agl_m', 0.0):.1f} м  |  КРЕН: {g.get('roll', 0.0):+.0f}°", fill="#cbd5e1", font=("Consolas", 9))

        if st.get("p6_stage2"):
            t_s = max(0, int(round(float(st.get("p6_timer_s", 300.0)))))
            mm, ss = divmod(t_s, 60)
            c.create_rectangle(w - 220, 48, w - 16, 72, fill="#090d12", outline="#38bdf8", width=1)
            c.create_text(w - 118, 60, text=f"⏱ ЭТАП 2 Р6: {mm:02d}:{ss:02d}", fill="#7dd3fc", font=("Consolas", 9, "bold"))
        if g.get("aa_threat"):
            c.create_rectangle(cx - 170, 50, cx + 170, 76, fill="#450a0a", outline="#ef4444", width=2)
            c.create_text(cx, 63, text="⚠ ВНИМАНИЕ: ОБСТРЕЛ ПВО!", fill="#fecaca", font=("Consolas", 10, "bold"))

        if not fps.get("mouse_locked", True):
            c.create_rectangle(cx - 260, 82, cx + 260, 108, fill="#090f18", outline="#38bdf8", width=1)
            c.create_text(cx, 95, text="КУРСОР СВОБОДЕН: клик ЛКМ или [Tab] — вернуть управление FPV", fill="#7dd3fc", font=("Segoe UI", 9, "bold"))
        elif fps.get("banner"):
            c.create_text(cx, 92, text=fps["banner"], fill="#fde047", font=("Segoe UI", 10, "bold"))

        hint = "W/S: Газ/Тормоз (Shift Форсаж) | A/D: Крен/Смещение | Мышь: Прицел | ПКМ: Выровнять крылья | F6 / R: Авто ↔ Ручной | 2: Разведчик | 1: Боец"
        c.create_rectangle(x0 + 10, h - 26, x1 - 10, h - 6, fill="#090f18", outline="#1e293b")
        c.create_text(cx, h - 16, text=hint, fill="#94a3b8", font=("Segoe UI", 8))
        self._draw_kill_feed(w, h, st, y_top=78.0, streak_y=114.0)
        self._draw_fps_counter_badge(w, st)

    def _select_fpv_target(self, y_boxes: list) -> Optional[dict]:
        best = None
        best_key = None
        for b in y_boxes or ():
            cls_nm = str(b.get("cls", ""))
            if cls_nm not in _FPV_TRACK_CLASSES:
                continue
            conf = float(b.get("conf", 0.0))
            if conf < 0.22:
                continue
            u1, v1 = float(b.get("u1", 0.0)), float(b.get("v1", 0.0))
            u2, v2 = float(b.get("u2", 0.0)), float(b.get("v2", 0.0))
            uc, vc = 0.5 * (u1 + u2), 0.5 * (v1 + v2)
            d = math.hypot(uc - 0.5, vc - 0.5)
            key = (d - conf * 0.08,)
            if best_key is None or key < best_key:
                best_key = key
                best = {
                    "locked": True,
                    "cls": cls_nm,
                    "label": _ARTY_CLS_RU.get(cls_nm, cls_nm.upper()),
                    "conf": round(conf, 3),
                    "u_cx": round(uc, 4),
                    "v_cy": round(vc, 4),
                    "u1": round(u1, 4),
                    "v1": round(v1, 4),
                    "u2": round(u2, 4),
                    "v2": round(v2, 4),
                    "ex": float(b.get("ex", 2.0 * uc - 1.0)),
                    "ey": float(b.get("ey", 2.0 * vc - 1.0)),
                }
        return best

    def _draw_fps_counter_badge(self, w: int, st: dict) -> None:
        c = self.ov_canvas
        fps_v = float(st.get("perf_fps", 0.0) or 0.0)
        ms_v = float(st.get("perf_ms", 0.0) or 0.0)
        if fps_v <= 0.1:
            return
        col = "#4ade80" if fps_v >= 50.0 else ("#fbbf24" if fps_v >= 35.0 else "#f87171")
        bx1 = w - 16
        bx0 = max(16, bx1 - 190)
        c.create_rectangle(bx0, 10, bx1, 38, fill="#0b1118", outline=col, width=1)
        c.create_text(0.5 * (bx0 + bx1), 24, text=f"FPS: {fps_v:.0f}  •  {ms_v:.1f} мс", fill=col, font=("Consolas", 9, "bold"))

    def _draw_kf_weapon_icon(self, c, cx_i: float, cy_i: float, weapon: str, col: str) -> None:
        w_k = str(weapon or "ak47")
        if w_k == "arty_d30":
            c.create_polygon(
                cx_i - 11, cy_i - 3,
                cx_i - 1, cy_i - 3,
                cx_i + 5, cy_i,
                cx_i - 1, cy_i + 3,
                cx_i - 11, cy_i + 3,
                fill=col, outline="",
            )
            c.create_line(cx_i - 8, cy_i - 3, cx_i - 8, cy_i + 3, fill="#0b1118", width=1)
            for dx_b, dy_b in ((10, 0), (8, -4), (8, 4), (12, -3), (12, 3)):
                c.create_line(cx_i + 7, cy_i, cx_i + dx_b, cy_i + dy_b, fill="#fde047", width=1)
        elif w_k == "fpv_pg7":
            c.create_line(cx_i - 6, cy_i - 5, cx_i + 5, cy_i + 5, fill=col, width=2)
            c.create_line(cx_i - 6, cy_i + 5, cx_i + 5, cy_i - 5, fill=col, width=2)
            for rx_d, ry_d in ((-6, -5), (5, -5), (-6, 5), (5, 5)):
                c.create_oval(cx_i + rx_d - 2.2, cy_i + ry_d - 2.2, cx_i + rx_d + 2.2, cy_i + ry_d + 2.2, outline=col, fill="", width=1)
            c.create_polygon(cx_i + 4, cy_i - 2.5, cx_i + 11, cy_i, cx_i + 4, cy_i + 2.5, fill="#fde047", outline="")
        elif w_k == "enemy_aa":
            c.create_rectangle(cx_i - 9, cy_i + 1, cx_i + 1, cy_i + 5, fill=col, outline="")
            c.create_line(cx_i - 3, cy_i + 1, cx_i + 9, cy_i - 5, fill=col, width=2)
            c.create_line(cx_i - 6, cy_i + 1, cx_i + 6, cy_i - 6, fill=col, width=1)
        elif w_k == "gp25":
            c.create_polygon(
                cx_i - 9, cy_i - 2.5,
                cx_i - 1, cy_i - 2.5,
                cx_i + 3, cy_i,
                cx_i - 1, cy_i + 2.5,
                cx_i - 9, cy_i + 2.5,
                fill=col, outline="",
            )
            c.create_line(cx_i + 5, cy_i - 4, cx_i + 9, cy_i, fill="#fb923c", width=2)
            c.create_line(cx_i + 5, cy_i + 4, cx_i + 9, cy_i, fill="#fb923c", width=2)
        else:
            c.create_rectangle(cx_i - 11, cy_i - 1, cx_i + 3, cy_i + 2, fill=col, outline="")
            c.create_line(cx_i + 3, cy_i, cx_i + 11, cy_i, fill=col, width=2)
            c.create_line(cx_i - 2, cy_i + 2, cx_i + 1, cy_i + 6, fill=col, width=2)

    def _draw_kill_feed(
        self,
        w: int,
        h: int,
        st: dict,
        y_top: float,
        x_right: float = 0.0,
        streak_y: float = 80.0,
    ) -> float:
        c = self.ov_canvas
        kf = st.get("kill_feed") or {}
        totals = kf.get("totals") or {}
        salvos = kf.get("salvos") or []
        rows = kf.get("rows") or []
        streak = kf.get("streak")

        tot_all = int(totals.get("all", 0))
        tot_arty = int(totals.get("arty", 0))
        tot_fpv = int(totals.get("fpv", 0))
        tot_ak = int(totals.get("ak", 0))
        tot_lost = int(totals.get("lost_drones", 0))
        tot_fpv_dn = int(totals.get("fpv_downed", 0))
        tot_ms_dn = int(totals.get("mothership_downed", 0))

        fps_st = st.get("fps_player") or {}
        show_empty_strip = bool(st.get("sandbox_p6") and fps_st.get("drone_mode"))
        if (tot_all <= 0) and (tot_lost <= 0) and (tot_fpv_dn <= 0) and (tot_ms_dn <= 0) and (not salvos) and (not rows) and (not streak) and (not show_empty_strip):
            return float(y_top)

        xr = float(x_right) if x_right > 0.0 else float(w - 18)
        cur_y = float(y_top)
        max_right_w = min(465.0, max(310.0, min(xr - 540.0, float(w) - 845.0))) if w >= 920 else min(420.0, xr - 18.0)

        # 1) Cumulative Destruction Score Strip (Always visible in P6 Drone mode or after first combat action)
        parts = [f"☠ КИЛЛФИД: {tot_all}", f"Д-30: {tot_arty}", f"FPV: {tot_fpv}"]
        if tot_ak > 0:
            parts.append(f"АК: {tot_ak}")
        if tot_fpv_dn > 0:
            parts.append(f"Сбито FPV: {tot_fpv_dn}")
        if tot_ms_dn > 0:
            parts.append(f"Маток: {tot_ms_dn}")
        if tot_lost > 0:
            parts.append(f"ПВО сбило БПЛА: {tot_lost}")
        tot_txt = "  │  ".join(parts)
        tot_w = min(max_right_w, max(248.0, len(tot_txt) * 6.8 + 20.0))
        tot_outline = "#fde047" if tot_all > 0 else ("#ef4444" if tot_lost > 0 else "#334155")
        c.create_rectangle(xr - tot_w, cur_y, xr, cur_y + 22.0, fill="#08121c", outline=tot_outline, width=1)
        c.create_text(
            xr - 10.0, cur_y + 11.0, anchor="e",
            text=tot_txt, fill=("#fde047" if tot_all > 0 else "#cbd5e1"),
            font=("Consolas", 8, "bold"),
        )
        cur_y += 26.0

        # 2) Per-Salvo Destruction Summary Cards (Artillery D-30 & FPV Swarm)
        card_w = min(max_right_w, max(310.0, xr - 540.0))
        max_chars_det = max(24, int((card_w - 22.0) / 6.1))
        for sv in salvos[:2]:
            skind = str(sv.get("kind", "ARTY"))
            s_team = str(sv.get("team", "FRIENDLY"))
            sid = int(sv.get("id", 0))
            res_n = int(sv.get("resolved", 0))
            tot_n = max(1, int(sv.get("total", 1)))
            done = bool(sv.get("done", False))
            k_n = int(sv.get("kills", 0))
            d_n = int(sv.get("damaged", 0))
            s_n = int(sv.get("suppressed", 0))
            l_n = int(sv.get("lost_aa", 0))
            st_ru = str(sv.get("stage_ru", ""))
            bd_ru = str(sv.get("breakdown_ru", ""))

            is_arty = (skind == "ARTY")
            is_enemy_sv = (s_team == "ENEMY")
            accent = "#dc2626" if is_enemy_sv else ("#ef4444" if is_arty else "#fb923c")
            border_c = "#ef4444" if is_enemy_sv else ("#fde047" if k_n >= 2 else (accent if (not done or k_n > 0) else "#475569"))
            bg_c = "#210b0e" if is_enemy_sv else ("#160c0e" if (k_n >= 2 and is_arty) else ("#14110b" if (k_n >= 2 and not is_arty) else "#0a121b"))

            cx0 = xr - card_w
            c.create_rectangle(cx0, cur_y, xr, cur_y + 40.0, fill=bg_c, outline=border_c, width=(2 if k_n > 0 or is_enemy_sv else 1))
            c.create_rectangle(cx0, cur_y, cx0 + 4.0, cur_y + 40.0, fill=accent, outline="")

            if is_enemy_sv:
                if is_arty:
                    hdr_l = f"АРТА БОТА Д-30 #{sid} ({res_n}/{tot_n} снар.)" if not done else f"ИТОГ АРТЫ БОТА #{sid}"
                else:
                    hdr_l = f"РОЙ МАТКИ FPV #{sid} ({res_n}/{tot_n} дронов)" if not done else f"ИТОГ РОЯ МАТКИ #{sid} ({tot_n} шт.)"
                hdr_r = f"ПОТЕРИ: ×{k_n}" if k_n > 0 else (f"СБИТО: {l_n}" if l_n > 0 else "АТАКА")
                hdr_r_col = "#f87171" if k_n > 0 else ("#4ade80" if l_n > 0 else "#fca5a5")
            elif is_arty:
                hdr_l = f"ЗАЛП Д-30 #{sid} ({res_n}/{tot_n} снар.)" if not done else f"ИТОГ ЗАЛПА Д-30 #{sid} [{st_ru or 'ОГОНЬ'}]"
                hdr_r = f"УНИЧТ: ×{k_n}"
                hdr_r_col = "#fde047" if k_n >= 2 else ("#4ade80" if k_n == 1 else "#94a3b8")
            else:
                hdr_l = f"ЗАЛП РОЯ FPV #{sid} ({res_n}/{tot_n} дронов)" if not done else f"ИТОГ РОЯ FPV #{sid} ({tot_n} шт.)"
                hdr_r = f"УНИЧТ: ×{k_n}"
                hdr_r_col = "#fde047" if k_n >= 2 else ("#4ade80" if k_n == 1 else "#94a3b8")

            c.create_text(cx0 + 10.0, cur_y + 11.0, anchor="w", text=hdr_l[:44], fill="#f8fafc", font=("Consolas", 8, "bold"))
            c.create_text(xr - 8.0, cur_y + 11.0, anchor="e", text=hdr_r, fill=hdr_r_col, font=("Consolas", 9, "bold"))

            det_parts = []
            if bd_ru:
                det_parts.append(bd_ru)
            if d_n > 0:
                det_parts.append(f"Подб: {d_n}")
            if s_n > 0:
                det_parts.append(f"Подавл: {s_n}")
            if l_n > 0:
                det_parts.append(f"Сбито ПВО: {l_n}")
            if not det_parts:
                det_txt = "Снаряды / дроны на подлёте..." if not done else "Промах / цели в укрытии"
                det_col = "#94a3b8"
            else:
                det_txt = "  •  ".join(det_parts)
                det_col = "#e2e8f0" if bd_ru else "#cbd5e1"
            if len(det_txt) > max_chars_det:
                det_txt = det_txt[:max_chars_det - 1] + "…"
            c.create_text(cx0 + 10.0, cur_y + 29.0, anchor="w", text=det_txt, fill=det_col, font=("Consolas", 8))
            cur_y += 44.0

        # 3) CS:GO Top-Right Kill Feed Rows (Slide-in + Stepped Fade + Vector Weapon Icons)
        now_m = time.monotonic()
        active_ids = {int(r.get("id", 0)) for r in rows}
        if len(self._kf_seen_ts) > 64:
            self._kf_seen_ts = {k: v for k, v in self._kf_seen_ts.items() if k in active_ids}

        row_limit = min(490.0, max(310.0, min(xr - 536.0, float(w) - 845.0))) if w >= 920 else min(420.0, xr - 18.0)
        for r in rows[-7:]:
            if cur_y + 25.0 > h - 110.0:
                break
            rid = int(r.get("id", 0))
            if rid not in self._kf_seen_ts:
                self._kf_seen_ts[rid] = now_m
            age_s = max(0.0, now_m - self._kf_seen_ts[rid])
            slide_p = min(1.0, age_s / 0.20)
            slide_x = ((1.0 - slide_p) ** 2) * 140.0

            team = str(r.get("team", "FRIENDLY"))
            att = str(r.get("attacker", ""))
            weap = str(r.get("weapon", "ak47"))
            badge = str(r.get("badge", ""))
            vic = str(r.get("victim", ""))
            is_hvt = bool(r.get("is_hvt", False))
            rem_s = float(r.get("rem_s", 5.0))
            fading = (rem_s < 1.35)

            att_w = len(att) * 6.4
            badge_w = (len(badge) * 5.8 + 14.0) if badge else 0.0
            vic_w = len(vic) * 6.4
            rw = min(row_limit, max(210.0, att_w + 34.0 + badge_w + vic_w + 22.0))
            rx1 = xr + slide_x
            rx0 = rx1 - rw

            if team == "FRIENDLY":
                row_bg = "#13090b" if fading else "#1a0b0e"
                row_out = "#78350f" if (fading and is_hvt) else ("#fde047" if is_hvt else ("#7f1d1d" if fading else "#dc2626"))
                att_col = "#94a3b8" if fading else ("#fde047" if weap in ("arty_d30", "fpv_pg7") else "#4ade80")
                vic_col = "#cbd5e1" if fading else "#f8fafc"
                ico_col = "#94a3b8" if fading else ("#f87171" if weap == "arty_d30" else "#fb923c")
            else:
                row_bg = "#0c1118" if fading else "#131720"
                row_out = "#475569" if fading else "#ef4444"
                att_col = "#94a3b8" if fading else "#f87171"
                vic_col = "#94a3b8" if fading else "#fca5a5"
                ico_col = "#64748b" if fading else "#ef4444"

            c.create_rectangle(rx0, cur_y, rx1, cur_y + 23.0, fill=row_bg, outline=row_out, width=(2 if (is_hvt and not fading) else 1))
            c.create_text(rx0 + 8.0, cur_y + 11.5, anchor="w", text=att, fill=att_col, font=("Consolas", 8, "bold"))

            icon_cx = rx0 + 14.0 + att_w + 13.0
            if icon_cx + badge_w + 55.0 > rx1:
                icon_cx = max(rx0 + 22.0, rx1 - vic_w - badge_w - 22.0)
            self._draw_kf_weapon_icon(c, icon_cx, cur_y + 11.5, weap, ico_col)

            if badge and (icon_cx + 18.0 + badge_w + 26.0 < rx1):
                bx_a = icon_cx + 16.0
                bx_b = bx_a + badge_w - 4.0
                b_fill = "#451a03" if badge == "ВЗРЫВ БК" else ("#3b0764" if badge == "ОБРУШ." else "#1e293b")
                c.create_rectangle(bx_a, cur_y + 4.0, bx_b, cur_y + 19.0, fill=b_fill, outline="#f59e0b", width=1)
                c.create_text(0.5 * (bx_a + bx_b), cur_y + 11.5, text=badge, fill="#fde047", font=("Consolas", 7, "bold"))

            max_vic_chars = max(10, int((rx1 - (icon_cx + badge_w + 20.0)) / 6.3))
            vic_draw = vic if len(vic) <= max_vic_chars else (vic[:max_vic_chars - 1] + "…")
            c.create_text(rx1 - 8.0, cur_y + 11.5, anchor="e", text=vic_draw, fill=vic_col, font=("Consolas", 8, "bold"))
            cur_y += 27.0

        # 4) Dota 2 Multi-Kill / Salvo Streak Callout Banner (Upper-Center)
        if streak:
            sk = int(streak.get("kills", 2))
            t_en = str(streak.get("tier_en", "DOUBLE KILL"))
            t_ru = str(streak.get("tier_ru", "ДВОЙНОЕ ПОРАЖЕНИЕ"))
            src_ru = str(streak.get("source_ru", ""))
            bd_ru = str(streak.get("breakdown_ru", ""))

            if sk >= 5:
                s_bg, s_out, s_in, s_fg = "#450a0a", "#fbbf24", "#ef4444", "#fef08a"
                title_s = f"☠ {t_en} • {t_ru} (×{sk})! ☠"
            elif sk == 4:
                s_bg, s_out, s_in, s_fg = "#3b0a0a", "#ef4444", "#f97316", "#fde047"
                title_s = f"★ {t_en} • {t_ru} (×{sk})! ★"
            elif sk == 3:
                s_bg, s_out, s_in, s_fg = "#2b1206", "#f97316", "#fbbf24", "#fef08a"
                title_s = f"★ {t_en} • {t_ru} (×{sk})! ★"
            else:
                s_bg, s_out, s_in, s_fg = "#1c1507", "#f59e0b", "#fde047", "#fef9c3"
                title_s = f"★ {t_en} • {t_ru} (×{sk})! ★"

            cx_b = 0.5 * float(w)
            if w >= 1440:
                bw_s = 540.0
                t_font = ("Segoe UI", 11, "bold")
                max_sub_ch = 74
            else:
                avail_half = min(230.0, cx_b - 420.0, (xr - max_right_w - 10.0) - cx_b)
                bw_s = max(320.0, min(400.0, 2.0 * avail_half))
                t_font = ("Segoe UI", 9, "bold")
                max_sub_ch = 50
            sy0_b = float(streak_y)
            c.create_rectangle(cx_b - 0.5 * bw_s, sy0_b, cx_b + 0.5 * bw_s, sy0_b + 44.0, fill=s_bg, outline=s_out, width=2)
            c.create_rectangle(cx_b - 0.5 * bw_s + 3.0, sy0_b + 3.0, cx_b + 0.5 * bw_s - 3.0, sy0_b + 41.0, fill="", outline=s_in, width=1)
            c.create_text(cx_b, sy0_b + 14.0, text=title_s, fill=s_fg, font=t_font)
            sub_s = f"{src_ru}  •  {bd_ru}" if bd_ru else src_ru
            c.create_text(cx_b, sy0_b + 32.0, text=sub_s[:max_sub_ch], fill="#e2e8f0", font=("Consolas", 8, "bold"))

        return cur_y

    def _draw_fps_hud(self, w: int, h: int) -> None:
        c = self.ov_canvas
        c.delete("all")
        st = self.state
        fps = st.get("fps_player")
        if not fps:
            return
        if fps.get("drone_mode"):
            rd = fps.get("recon_drone") or {}
            fpv_d = rd.get("fpv") or {}
            if fpv_d.get("goggles_active"):
                self._draw_fpv_goggles_hud(w, h, st, fps, rd, fpv_d)
            else:
                self._draw_recon_drone_hud(w, h, st, fps, rd)
            return

        overview = fps.get("overview", False)
        ads = fps.get("ads", False)
        hp = fps.get("hp", 100)
        max_hp = max(1, fps.get("max_hp", 100))
        armor = fps.get("armor", 0)
        mag = fps.get("mag", 30)
        mag_sz = fps.get("mag_size", 30)
        res = fps.get("reserve", 180)
        gren = fps.get("grenades", 0)
        med = fps.get("medkits", 0)

        # 1) Red damage vignette border when hurt or critically low HP
        if fps.get("dmg_flash") or (not fps.get("downed") and hp <= 25):
            c.create_rectangle(3, 3, w - 3, h - 3, outline="#ef4444", width=8)
            c.create_rectangle(11, 11, w - 11, h - 11, outline="#991b1b", width=4)

        # 2) Top Tactical Bar
        cx, cy = w / 2.0, h / 2.0
        if st.get("sandbox_p6") or st.get("phase") == "P6_SANDBOX":
            p6c = st.get("p6_counts") or {}
            sol_roof = int(p6c.get("soldiers_roof", 0))
            sol_open = int(p6c.get("soldiers_open", 0))
            sol_win = int(p6c.get("soldiers_window", 0))
            sol_tot = sol_roof + sol_open + sol_win
            top_txt = (
                f"РАЙОН Р6: ЮГ  •  "
                f"Бойцы: {sol_tot} (крыши:{sol_roof}, улица:{sol_open}, окна:{sol_win})  •  "
                f"ПВО (Пикапы/Крыши+Земля): {int(p6c.get('toyota_aa', 0))}/{int(p6c.get('building_aa', 0))}  •  "
                f"Стугна-П: {int(p6c.get('stugna_p', 0))}  •  Вулкан: {int(p6c.get('vulcan', 0))}"
            )
            if st.get("p6_stage2"):
                t_s = max(0, int(round(float(st.get("p6_timer_s", 300.0)))))
                mm, ss = divmod(t_s, 60)
                s2 = st.get("p6_stage2") or {}
                ph_ru = "РАЗВЁРТЫВАНИЕ" if t_s > 0 else "ОБОРОНА ЗАНЯТА"
                c.create_rectangle(cx - 280, 48, cx + 280, 74, fill="#090d12", outline="#38bdf8", width=1)
                c.create_text(
                    cx, 61,
                    text=(
                        f"⏱ ЭТАП 2 Р6: {mm:02d}:{ss:02d} ({ph_ru})  •  "
                        f"АК:1.5км ПВО:3.5км  •  A-Life:{int(s2.get('alife_relocations', 0))}"
                    ),
                    fill="#7dd3fc", font=("Consolas", 9, "bold"),
                )
            pve_b = fps.get("pve_bot") or {}
            if pve_b:
                b_on = bool(pve_b.get("enabled", False))
                b_dn = float(pve_b.get("downed_s", 0.0))
                b_hp = int(round(float(pve_b.get("hp", 0.0))))
                b_mhp = max(1, int(round(float(pve_b.get("max_hp", 260.0)))))
                b_dst = int(round(float(pve_b.get("dist_m", 0.0))))
                b_fpv = int(pve_b.get("fpv_air", 0))
                b_inc = bool(pve_b.get("incoming_arty", False))
                b_col = "#ef4444" if (b_inc or b_fpv > 0) else ("#f59e0b" if b_on else "#64748b")
                if b_dn > 0.0:
                    b_txt = f"🤖 МАТКА PPO: СБИТА! (респ. {b_dn:.0f}с)  •  [B] Вкл/Выкл"
                elif b_on:
                    b_mode = pve_b.get("policy_mode", "PPO")
                    b_st_ru = "СКРЫТА >770м" if pve_b.get("stealth_out_of_sight") else "В ПОЛЕ ЗРЕНИЯ"
                    b_dp = float(pve_b.get("garrison_destr_pct", 0.0))
                    b_txt = (
                        f"🤖 МАТКА {b_mode}: {pve_b.get('state_ru', 'ОХОТА')} ({b_st_ru}) | "
                        f"HP {b_hp}/{b_mhp} | {b_dst}м | FPV:{pve_b.get('fpv_ammo', 0)}/12 | Р6:{b_dp:.0f}%"
                    )
                else:
                    b_txt = "🤖 МАТКА PPO: ОТКЛ ([B] Вкл PvE-бой)"
                c.create_rectangle(cx - 340, 78, cx + 340, 102, fill="#120b0d" if (b_inc or b_fpv > 0) else "#091018", outline=b_col, width=1)
                c.create_text(cx, 90, text=b_txt, fill=("#fca5a5" if (b_inc or b_fpv > 0) else "#f8fafc"), font=("Consolas", 8, "bold"))
                warn_txt = str(pve_b.get("alert_ru", ""))
                if not warn_txt and b_inc:
                    warn_txt = "⚠ ВХОДЯЩИЙ ОБСТРЕЛ Д-30 БОТА! В УКРЫТИЕ!"
                elif not warn_txt and b_fpv > 0:
                    warn_txt = f"⚠ В ВОЗДУХЕ РОЙ FPV МАТКИ ({b_fpv} шт.) — СБИВАЙТЕ АК-47 или [X] Ракета ПВО!"
                if warn_txt:
                    c.create_rectangle(cx - 250, 106, cx + 250, 130, fill="#450a0a", outline="#f87171", width=2)
                    c.create_text(cx, 118, text=warn_txt, fill="#fde047", font=("Segoe UI", 9, "bold"))
            tw = min(w - 40, 960)
        else:
            ph_ru = {"MORNING_SUPPLY": "УТРО (Снабжение)", "WAVE_COMBAT": f"ВОЛНА {st.get('wave', 1)}", "GAME_OVER": "ПОРАЖЕНИЕ"}.get(st.get("phase", ""), "")
            top_txt = (
                f"День {st.get('day', 1)} | {ph_ru} ({st.get('phase_timer', 0):.0f}с)  •  "
                f"Штаб Кафе/Пристань: {st.get('pier_hp', 0)}/{st.get('pier_max_hp', 1500)} HP  •  "
                f"Ресурсы: {st.get('resources', 0)}  •  Врагов: {len(st.get('enemies', []))}  •  Убито: {fps.get('kills', 0)}"
            )
            tw = min(w - 40, 860)
        c.create_rectangle((w - tw) / 2, 10, (w + tw) / 2, 40, fill="#0b1118", outline="#38bdf8", width=1)
        c.create_text(w / 2, 25, text=top_txt, fill="#e2e8f0", font=("Segoe UI", 10, "bold"))
        top_hud_bottom_y = 44.0
        if st.get("sandbox_p6") or st.get("phase") == "P6_SANDBOX":
            if st.get("p6_stage2"):
                top_hud_bottom_y = 76.0
            pve_chk = fps.get("pve_bot") or {}
            if pve_chk:
                top_hud_bottom_y = 104.0
                warn_chk = str(pve_chk.get("alert_ru", "")) or (
                    "1" if (pve_chk.get("incoming_arty") or int(pve_chk.get("fpv_air", 0)) > 0) else ""
                )
                if warn_chk:
                    top_hud_bottom_y = 132.0

        # 3) 3D Threat Markers (Mothership Bot & incoming FPVs) + Crosshair
        pve_b = fps.get("pve_bot") or {}
        if not overview and not fps.get("downed"):
            for tm in pve_b.get("markers") or []:
                mx = float(tm.get("u", -1.0)) * w
                my = float(tm.get("v", -1.0)) * h
                if mx < 16 or mx > w - 16 or my < 40 or my > h - 90:
                    continue
                is_ms = (tm.get("kind") == "MOTHERSHIP")
                mcol = "#f97316" if is_ms else "#ef4444"
                rad_d = 12 if is_ms else 9
                c.create_polygon(
                    mx, my - rad_d, mx + rad_d, my, mx, my + rad_d, mx - rad_d, my,
                    fill="", outline=mcol, width=2,
                )
                lbl_m = f"{tm.get('label', 'БПЛА')} {int(round(float(tm.get('dist_m', 0))))}м"
                c.create_text(mx, my - rad_d - 9, text=lbl_m, fill=mcol, font=("Consolas", 8, "bold"))
                if is_ms and float(tm.get("hp_pct", 1.0)) < 1.0:
                    hp_p = max(0.0, min(1.0, float(tm.get("hp_pct", 1.0))))
                    c.create_rectangle(mx - 18, my + rad_d + 4, mx + 18, my + rad_d + 8, fill="#1e293b", outline="#475569")
                    c.create_rectangle(mx - 17, my + rad_d + 5, mx - 17 + 34 * hp_p, my + rad_d + 7, fill="#f97316", outline="")

        if not overview and not fps.get("downed"):
            if not ads:
                gap = 8.0 + min(22.0, fps.get("spread", 0.6) * 6.5)
                ln = 10.0
                col = "#fef08a" if fps.get("reloading") else "#e2e8f0"
                c.create_line(cx - gap - ln, cy, cx - gap, cy, fill=col, width=2)
                c.create_line(cx + gap, cy, cx + gap + ln, cy, fill=col, width=2)
                c.create_line(cx, cy - gap - ln, cx, cy - gap, fill=col, width=2)
                c.create_line(cx, cy + gap, cx, cy + gap + ln, fill=col, width=2)
                c.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill="#38bdf8", outline="")
            if fps.get("hitmarker"):
                hc = "#ef4444" if fps.get("kill_marker") else "#fde047"
                for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    c.create_line(cx + sx * 6, cy + sy * 6, cx + sx * 16, cy + sy * 16, fill=hc, width=3)

        # 4) Center prompts / Reload / Crate / Downed / Game Over
        if st.get("game_over"):
            c.create_rectangle(w * 0.25, h * 0.36, w * 0.75, h * 0.56, fill="#450a0a", outline="#f87171", width=3)
            c.create_text(w / 2, h * 0.43, text=f"ШТАБ «КАФЕ ПРИПЯТЬ» РАЗРУШЕН (День {st.get('day', 1)})", fill="#fecaca", font=("Segoe UI", 16, "bold"))
            c.create_text(w / 2, h * 0.50, text="Нажмите [Tab] и «Сброс партии [R]» в окне Командира", fill="#fde047", font=("Segoe UI", 12, "bold"))
        elif fps.get("downed"):
            c.create_rectangle(w * 0.32, h * 0.42, w * 0.68, h * 0.54, fill="#3b0a0a", outline="#f87171", width=2)
            c.create_text(w / 2, h * 0.48, text=f"БОЕЦ РАНЕН — ВОЗВРАТ ЧЕРЕЗ {fps.get('respawn_s', 0):.1f}с", fill="#fecaca", font=("Segoe UI", 14, "bold"))
        elif fps.get("reloading"):
            pct = fps.get("reload_pct", 0.0)
            c.create_rectangle(cx - 90, cy + 44, cx + 90, cy + 54, fill="#0f172a", outline="#94a3b8")
            c.create_rectangle(cx - 88, cy + 46, cx - 88 + 176 * pct, cy + 52, fill="#facc15", outline="")
            c.create_text(cx, cy + 68, text="ПЕРЕЗАРЯДКА АК-47...", fill="#fde047", font=("Segoe UI", 10, "bold"))
        elif mag <= 5:
            c.create_text(cx, cy + 55, text="МАЛО ПАТРОНОВ [R]" if mag > 0 else "ПУСТО! НАЖМИТЕ [R]", fill="#f87171", font=("Segoe UI", 11, "bold"))

        if fps.get("near_crate"):
            c.create_rectangle(cx - 140, cy + 84, cx + 140, cy + 112, fill="#052e16", outline="#4ade80", width=1)
            c.create_text(cx, cy + 98, text="[E] ПОПОЛНИТЬ БК И АПТЕЧКУ", fill="#86efac", font=("Segoe UI", 10, "bold"))

        banner = fps.get("banner", "")
        by_ban = top_hud_bottom_y + 4.0
        if overview:
            c.create_rectangle(cx - 330, by_ban, cx + 330, by_ban + 26.0, fill="#0f172a", outline="#f59e0b", width=1)
            c.create_text(
                w / 2, by_ban + 13.0,
                text="ТАКТИЧЕСКИЙ ОБЗОР: WASD/Стрелки — полёт по карте | ПКМ — поворот | [V] / [F1-F4] — вернуться в бойца",
                fill="#fde047", font=("Segoe UI", 9, "bold"),
            )
        elif not fps.get("mouse_locked", True):
            c.create_rectangle(cx - 310, by_ban, cx + 310, by_ban + 26.0, fill="#0f172a", outline="#38bdf8", width=1)
            c.create_text(
                w / 2, by_ban + 13.0,
                text="КУРСОР СВОБОДЕН: WASD/Стрелки — ходьба активна | Клик ЛКМ в центр или [Tab] — захват мыши",
                fill="#7dd3fc", font=("Segoe UI", 9, "bold"),
            )
        elif banner:
            bw_t = min(w - 60.0, max(260.0, len(banner) * 7.6 + 26.0))
            c.create_rectangle(cx - 0.5 * bw_t, by_ban, cx + 0.5 * bw_t, by_ban + 24.0, fill="#0b1118", outline="#f59e0b", width=1)
            c.create_text(w / 2, by_ban + 12.0, text=banner, fill="#fde047", font=("Segoe UI", 10, "bold"))

        # 5) Bottom-Left Health & Armor Box
        bx0, by0 = 18, h - 108
        c.create_rectangle(bx0, by0, bx0 + 250, by0 + 74, fill="#0b1118", outline="#334155", width=2)
        hp_col = "#22c55e" if hp > 50 else ("#f59e0b" if hp > 25 else "#ef4444")
        c.create_text(bx0 + 12, by0 + 17, anchor="w", text=f"♥ ЗДОРОВЬЕ: {hp}/{max_hp}", fill=hp_col, font=("Segoe UI", 11, "bold"))
        c.create_rectangle(bx0 + 12, by0 + 30, bx0 + 236, by0 + 42, fill="#1e293b", outline="#475569")
        c.create_rectangle(bx0 + 13, by0 + 31, bx0 + 13 + 222 * max(0.0, min(1.0, hp / max_hp)), by0 + 41, fill=hp_col, outline="")
        c.create_text(bx0 + 12, by0 + 57, anchor="w", text=f"БРОНЯ: {armor}   •   [H] АПТЕЧКА: {med}", fill="#93c5fd", font=("Segoe UI", 9, "bold"))

        # 6) Bottom-Right Weapon & Ammo Box
        rx1, ry0 = w - 18, h - 108
        rx0 = rx1 - 268
        c.create_rectangle(rx0, ry0, rx1, ry0 + 74, fill="#0b1118", outline="#334155", width=2)
        mode_s = "АВТ" if fps.get("full_auto", True) else "ОД"
        c.create_text(rx0 + 14, ry0 + 17, anchor="w", text=f"АК-47  7.62×39  [{mode_s}]", fill="#f6c453", font=("Segoe UI", 10, "bold"))
        ammo_col = "#f8fafc" if mag > 7 else "#f87171"
        c.create_text(rx0 + 14, ry0 + 45, anchor="w", text=f"{mag:02d} / {res}", fill=ammo_col, font=("Consolas", 18, "bold"))
        c.create_text(rx1 - 12, ry0 + 52, anchor="e", text=f"[G] ГП-25: {gren}", fill="#fb923c", font=("Segoe UI", 10, "bold"))

        # 7) Top-Right C2 Связки & A-Life Intercept Status Widget (hidden in calm P6 Sandbox)
        teams = st.get("strike_teams", [])
        defs = st.get("defenders", [])
        kf_y0 = 48.0
        if (not st.get("sandbox_p6")) and (teams or defs):
            wx0, wy0, wx1 = max(20, w - 342), 48, w - 16
            wy1 = wy0 + 34 + 17 * min(3, max(1, len(teams)))
            kf_y0 = float(wy1 + 8)
            c.create_rectangle(wx0, wy0, wx1, wy1, fill="#0b1118", outline="#334155", width=1)
            n_rel = sum(1 for d in defs if d.get("alife_state") == "RELOCATING")
            n_cov = sum(1 for d in defs if d.get("alife_state") == "DEEP_COVER")
            c.create_text(
                wx0 + 10, wy0 + 14, anchor="w",
                text=f"СВЯЗКИ C2 (YOLOv8) | A-Life боты: {len(defs)} (укр:{n_cov}, маневр:{n_rel})",
                fill="#7dd3fc", font=("Segoe UI", 8, "bold"),
            )
            st_map = {"RECON_SCAN": ("РАЗВЕДКА", "#38bdf8"), "KAMIKAZE_STRIKE": ("FPV 6-DOF", "#fb923c"), "ARTY_ESCALATION": ("АРТА Д-30!", "#ef4444")}
            for ti, tm in enumerate(teams[:3]):
                snm, scol = st_map.get(tm.get("stage", ""), (tm.get("stage", ""), "#cbd5e1"))
                c.create_text(
                    wx0 + 10, wy0 + 33 + ti * 17, anchor="w",
                    text=f"• {tm.get('name', 'Связка')}: {snm} -> {tm.get('focus', '-')} (R:{tm.get('recon_conf', 0):.2f} F:{tm.get('fpv_conf', 0):.2f})",
                    fill=scol, font=("Consolas", 8, "bold"),
                )

        # 8) Bottom Control Hint Bar
        if st.get("sandbox_p6"):
            hint = "WASD Ходьба | ПКМ Прицел | ЛКМ/G Огонь/ГП-25 | R Заряд | [X] Сигн.ракета ПВО | [B] Бот-Матка | [T/2] Сесть в Дрон | F10 FPS"
        else:
            hint = "WASD Ходьба | Shift Бег | ЛКМ Огонь | ПКМ Мушка | R Перезарядка | [T/2] Дрон-разведчик | F1-F4 Сектора | F10 FPS | V Обзор | Tab Планшет"
        c.create_rectangle(14, h - 26, w - 14, h - 6, fill="#0b1118", outline="#1e293b")
        c.create_text(w / 2, h - 16, text=hint, fill="#94a3b8", font=("Segoe UI", 8))
        self._draw_kill_feed(w, h, st, y_top=kf_y0, streak_y=80.0)
        self._draw_fps_counter_badge(w, st)

    def _poll_loop(self) -> None:
        super()._poll_loop()
        if not hasattr(self, "overlay"):
            return
        dims = self._sync_overlay_geometry()
        st = self.state or {}
        fps = st.get("fps_player") or {}
        rd = fps.get("recon_drone") or {}
        fpv_d = rd.get("fpv") or {}
        in_goggles = bool(fpv_d.get("goggles_active"))
        if hasattr(self, "recon_yolo"):
            self.recon_yolo.update_state(
                active=bool(dims and fps.get("drone_mode") and (not fpv_d.get("static_out"))),
                hwnd=self._ue4_hwnd,
                thermal=(False if in_goggles else bool(rd.get("thermal", False))),
                fpv_mode=in_goggles,
                zoom=(1.0 if in_goggles else float(rd.get("zoom", 1.0))),
            )
            if dims and fps.get("drone_mode"):
                yres = rd.get("yolo_override") if isinstance(rd.get("yolo_override"), dict) else self.recon_yolo.get_latest()
                now_t = time.monotonic()
                if in_goggles:
                    fpv_lk = self._select_fpv_target(yres.get("boxes", []))
                    fkey = (fpv_lk.get("cls"), fpv_lk.get("ex"), fpv_lk.get("ey")) if fpv_lk else None
                    if fkey != self._last_fpv_udp_key or (fpv_lk and (now_t - self._last_fpv_udp_ts) >= 0.14):
                        self._last_fpv_udp_key = fkey
                        self._last_fpv_udp_ts = now_t
                        if fpv_lk:
                            pkt_f = dict(fpv_lk)
                            pkt_f["cmd"] = "fpv_yolo_lock"
                            self.send_cmd(pkt_f)
                        else:
                            self.send_cmd({"cmd": "fpv_yolo_lock", "locked": False})
                else:
                    self._last_fpv_udp_key = None
                    lock_b, lock_targets = self._collect_artillery_targets(yres.get("boxes", []))
                    lock_key = (len(lock_targets), lock_b.get("cls"), lock_b.get("u_cx"), lock_b.get("v_cy")) if lock_b else None
                    if lock_key != self._last_arty_udp_key or (lock_b and (now_t - self._last_arty_udp_ts) >= 0.18):
                        self._last_arty_udp_key = lock_key
                        self._last_arty_udp_ts = now_t
                        if lock_b:
                            pkt = dict(lock_b)
                            pkt["cmd"] = "recon_yolo_lock"
                            pkt["targets"] = lock_targets
                            self.send_cmd(pkt)
                        else:
                            self.send_cmd({"cmd": "recon_yolo_lock", "locked": False, "targets": []})
            else:
                self._last_arty_udp_key = None
                self._last_fpv_udp_key = None
        if hasattr(self, "p6_capture"):
            self.p6_capture.poll_tick(
                hwnd=self._ue4_hwnd,
                active=bool(dims and fps.get("drone_mode") and (st.get("sandbox_p6") or st.get("phase") == "P6_SANDBOX")),
                rd_dict=rd,
            )
        if dims:
            self._draw_fps_hud(*dims)
