# -*- coding: utf-8 -*-
"""
Stick War Style Tactical Commander & Hybrid Manual Control HUD (`commander_hud.py`):
Visualizes the 3-Tier C2 Command Hierarchy cleanly over Pripyat:
  - Tier 1: `Дрон-Генерал` (Crimson Star) connected via dashed command links to
  - Tier 2: `Руководители групп` (Amber Diamonds) connected via supervision links to
  - Tier 3: Strike Units (`LOITERING_WING`, `FPV_KAMIKAZE`, `BTR_APC`, `UGV_GROUND`, `USV_NAVAL`),
    turning dashed grey when a Group Leader is shot down!
  - Clear `GAME_OVER` overlay banner with one-key `[R]` Reset.
"""

from __future__ import annotations

import json
import math
import os
import socket
import tkinter as tk
from typing import Optional

try:
    from PIL import ImageTk
except Exception:
    ImageTk = None  # type: ignore

from defense_config import BLUE_PERIMETER_XY, CORRIDORS, PIER_DOCK_XY, UNIT_DEFS
from neural_swarm_coprocessor import NeuralSwarmCoprocessor


class CommanderHUD:
    def __init__(self, cmd_port: int = 17788, hud_port: int = 17789):
        self.cmd_addr = ("127.0.0.1", cmd_port)
        self.send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.recv_sock.bind(("127.0.0.1", hud_port))
        self.recv_sock.setblocking(False)

        self.state: dict = {}
        self.selected_bkey: str = "res_75"
        self.building_meta: dict[str, dict] = {}
        self._asked_static = False
        self._tk_cam_recon = None
        self._tk_cam_fpv = None
        self.coprocessor: Optional[NeuralSwarmCoprocessor] = None
        if os.environ.get("PRIPYAT_FPS_DRY_RUN") != "1" and cmd_port == 17788:
            try:
                self.coprocessor = NeuralSwarmCoprocessor(cmd_addr=self.cmd_addr, listen_port=17791)
            except Exception:
                self.coprocessor = None

        self.root = tk.Tk()
        self.root.title("ОБОРОНА ПРИПЯТИ — Командир (Stick War Hybrid + 3-Tier C2 ИИ)")
        self.root.geometry("1220x820")
        self.root.configure(bg="#11161d")

        self._build_ui()
        self._bind_keys()
        self._poll_loop()

    def send_cmd(self, payload: dict) -> None:
        try:
            self.send_sock.sendto(json.dumps(payload, ensure_ascii=False).encode("utf-8"), self.cmd_addr)
        except Exception:
            pass

    def _build_ui(self) -> None:
        top = tk.Frame(self.root, bg="#19212c", height=48, padx=12, pady=6)
        top.pack(fill=tk.X)

        self.lbl_day = tk.Label(top, text="День 1 | УТРО (Снабжение)", fg="#f6c453", bg="#19212c", font=("Segoe UI", 12, "bold"))
        self.lbl_day.pack(side=tk.LEFT, padx=(0, 18))

        self.lbl_res = tk.Label(top, text="Ресурсы: 360", fg="#6ee7b7", bg="#19212c", font=("Segoe UI", 12, "bold"))
        self.lbl_res.pack(side=tk.LEFT, padx=14)

        self.lbl_pier = tk.Label(top, text="Штаб Кафе/Пристань: 1500/1500", fg="#60a5fa", bg="#19212c", font=("Segoe UI", 11, "bold"))
        self.lbl_pier.pack(side=tk.LEFT, padx=14)

        self.lbl_kills = tk.Label(top, text="Сбито: 0 | Рекорд: 1 дн.", fg="#e2e8f0", bg="#19212c", font=("Segoe UI", 11))
        self.lbl_kills.pack(side=tk.LEFT, padx=14)

        self.lbl_rl = tk.Label(top, text="RL Генерал: эп. 0", fg="#f87171", bg="#19212c", font=("Segoe UI", 10, "bold"))
        self.lbl_rl.pack(side=tk.RIGHT, padx=8)

        body = tk.Frame(self.root, bg="#11161d", padx=10, pady=8)
        body.pack(fill=tk.BOTH, expand=True)

        left = tk.Frame(body, bg="#0d1218", bd=1, relief=tk.SOLID)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.cw, self.ch = 650, 620
        self.canvas = tk.Canvas(left, width=self.cw, height=self.ch, bg="#0e141c", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.canvas.bind("<Button-1>", self._on_map_lmb)
        self.canvas.bind("<Button-3>", self._on_map_rmb)

        self.lbl_map_legend = tk.Label(
            left,
            text="★ Генерал -> ◆ Рук. группы -> ▲/■ Юниты (пунктир = C2)  |  ЛКМ выбрать дом, ПКМ камера, [R] Сброс",
            fg="#94a3b8", bg="#0d1218", font=("Segoe UI", 9),
        )
        self.lbl_map_legend.pack(fill=tk.X, pady=(0, 4))

        right = tk.Frame(body, bg="#161d27", width=470, padx=12, pady=10)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        right.pack_propagate(False)

        self.lbl_sel = tk.Label(right, text="Выбрано: res_75 (Опорник)", fg="#f8fafc", bg="#161d27", font=("Segoe UI", 11, "bold"), anchor="w")
        self.lbl_sel.pack(fill=tk.X, pady=(0, 6))

        tk.Label(right, text="НАЙМ И УКРЕПЛЕНИЕ ПОЗИЦИЙ (Stick War)", fg="#93c5fd", bg="#161d27", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill=tk.X, pady=(4, 4))
        grid_f = tk.Frame(right, bg="#161d27")
        grid_f.pack(fill=tk.X)

        btns_spec = [
            ("Стрелки + ПКМ (100)", "INFANTRY", "#166534"),
            ("ЗУ-23 ПВО крыша (160)", "AA_ROOF", "#b45309"),
            ("Станция РЭБ (200)", "EW_JAMMER", "#0e7490"),
            ("ПТРК Корнет (180)", "AT_PIER", "#c2410c"),
        ]
        for idx, (txt, role, bgc) in enumerate(btns_spec):
            b = tk.Button(
                grid_f, text=txt, bg=bgc, fg="white", activebackground="#334155", activeforeground="white",
                font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=8, pady=7,
                command=lambda r=role: self.send_cmd({"cmd": "deploy_unit", "bkey": self.selected_bkey, "role": r}),
            )
            b.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=3, pady=3)
        grid_f.columnconfigure(0, weight=1)
        grid_f.columnconfigure(1, weight=1)

        util_f = tk.Frame(right, bg="#161d27")
        util_f.pack(fill=tk.X, pady=(4, 8))
        tk.Button(
            util_f, text="Улучшить расчёт (90+)", bg="#1e3a8a", fg="white", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, pady=6, command=lambda: self.send_cmd({"cmd": "upgrade_unit", "bkey": self.selected_bkey}),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        tk.Button(
            util_f, text="Ремонт Штаба/Пристани (120)", bg="#1d4ed8", fg="white", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, pady=6, command=lambda: self.send_cmd({"cmd": "repair_pier"}),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))

        tk.Label(right, text="РУЧНОЕ УПРАВЛЕНИЕ БОЙЦОМ (Гибрид Stick War)", fg="#fde047", bg="#161d27", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill=tk.X, pady=(4, 4))
        man_f = tk.Frame(right, bg="#1f2937", padx=8, pady=8)
        man_f.pack(fill=tk.X)
        self.btn_enter_manual = tk.Button(
            man_f, text="Взять расчёт [F]", bg="#ca8a04", fg="black", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, pady=6, command=lambda: self.send_cmd({"cmd": "enter_manual", "bkey": self.selected_bkey}),
        )
        self.btn_enter_manual.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        tk.Button(
            man_f, text="Обзор сверху [V]", bg="#475569", fg="white", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, pady=6, command=lambda: self.send_cmd({"cmd": "exit_manual"}),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

        tk.Button(
            right, text="БПЛА РАЗВЕДЧИК [T / 2] (Зум Q/E, Тепловизор F)", bg="#0284c7", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, pady=6,
            command=lambda: self.send_cmd({"cmd": "toggle_recon_drone"}),
        ).pack(fill=tk.X, pady=(6, 0))

        tk.Button(
            right, text="ОГОНЬ ПО ПРИЦЕЛУ UE4 [ПРОБЕЛ]", bg="#dc2626", fg="white",
            font=("Segoe UI", 11, "bold"), relief=tk.FLAT, pady=9,
            command=lambda: self.send_cmd({"cmd": "manual_fire"}),
        ).pack(fill=tk.X, pady=(6, 10))

        tk.Label(right, text="ВОЛНЫ И ВРЕМЯ СУТОК", fg="#93c5fd", bg="#161d27", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill=tk.X, pady=(2, 4))
        ph_f = tk.Frame(right, bg="#161d27")
        ph_f.pack(fill=tk.X)
        tk.Button(
            ph_f, text="Начать волну сейчас!", bg="#b91c1c", fg="white", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, pady=7, command=lambda: self.send_cmd({"cmd": "start_wave"}),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        tk.Button(
            ph_f, text="Сброс партии [R]", bg="#334155", fg="white", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, pady=7, command=lambda: self.send_cmd({"cmd": "reset_match"}),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))

        tod_f = tk.Frame(right, bg="#161d27")
        tod_f.pack(fill=tk.X, pady=(4, 8))
        for p_id, p_txt in [("MORNING", "Утро"), ("DAY", "День"), ("NIGHT", "Ночь")]:
            tk.Button(
                tod_f, text=p_txt, bg="#263244", fg="#e2e8f0", font=("Segoe UI", 8, "bold"),
                relief=tk.FLAT, pady=4, command=lambda p=p_id: self.send_cmd({"cmd": "set_time_preview", "phase": p}),
            ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)

        tk.Label(right, text="ПЕРЕХВАТ КАМЕР РОЯ [2× YOLOv8 CUDA: РАЗВЕДЧИК + 6-DOF FPV]", fg="#38bdf8", bg="#161d27", font=("Segoe UI", 9, "bold"), anchor="w").pack(fill=tk.X, pady=(2, 3))
        cam_f = tk.Frame(right, bg="#0b1017", padx=4, pady=4)
        cam_f.pack(fill=tk.X, pady=(0, 6))
        self.lbl_cam_recon = tk.Label(cam_f, text="[1] ТЕПЛОВИЗОР\nОжидание волны...", fg="#94a3b8", bg="#0f172a", width=28, height=7, font=("Consolas", 8))
        self.lbl_cam_recon.pack(side=tk.LEFT, padx=(0, 4))
        self.lbl_cam_fpv = tk.Label(cam_f, text="[2] FPV ACRO 4:3\nОжидание пикирования...", fg="#94a3b8", bg="#0f172a", width=22, height=7, font=("Consolas", 8))
        self.lbl_cam_fpv.pack(side=tk.LEFT)

        tk.Label(right, text="ИЕРАРХИЯ C2: ГЕНЕРАЛ -> СВЯЗКИ -> БОТЫ A-LIFE", fg="#fca5a5", bg="#161d27", font=("Segoe UI", 9, "bold"), anchor="w").pack(fill=tk.X, pady=(2, 3))
        self.txt_ai = tk.Text(right, height=6, bg="#0f151e", fg="#cbd5e1", font=("Consolas", 9), relief=tk.FLAT, wrap=tk.WORD)
        self.txt_ai.pack(fill=tk.BOTH, expand=True)

    def _bind_keys(self) -> None:
        self.root.bind("<space>", lambda _e: self.send_cmd({"cmd": "manual_fire"}))
        self.root.bind("<f>", lambda _e: self.send_cmd({"cmd": "enter_manual", "bkey": self.selected_bkey}))
        self.root.bind("<F>", lambda _e: self.send_cmd({"cmd": "enter_manual", "bkey": self.selected_bkey}))
        self.root.bind("<v>", lambda _e: self.send_cmd({"cmd": "exit_manual"}))
        self.root.bind("<V>", lambda _e: self.send_cmd({"cmd": "exit_manual"}))
        self.root.bind("<r>", lambda _e: self.send_cmd({"cmd": "reset_match"}))
        self.root.bind("<R>", lambda _e: self.send_cmd({"cmd": "reset_match"}))

    def _world_to_canvas(self, x_ue: float, y_ue: float) -> tuple[float, float]:
        w = max(200, self.canvas.winfo_width() or self.cw)
        h = max(200, self.canvas.winfo_height() or self.ch)
        nx = (47000.0 - x_ue) / (47000.0 - (-34000.0))
        ny = (47000.0 - y_ue) / (47000.0 - (-42000.0))
        return 14.0 + nx * (w - 28.0), 14.0 + ny * (h - 28.0)

    def _canvas_to_world(self, px: float, py: float) -> tuple[float, float]:
        w = max(200, self.canvas.winfo_width() or self.cw)
        h = max(200, self.canvas.winfo_height() or self.ch)
        nx = max(0.0, min(1.0, (px - 14.0) / max(1.0, w - 28.0)))
        ny = max(0.0, min(1.0, (py - 14.0) / max(1.0, h - 28.0)))
        x_ue = 47000.0 - nx * (47000.0 - (-34000.0))
        y_ue = 47000.0 - ny * (47000.0 - (-42000.0))
        return x_ue, y_ue

    def _canvas_to_nearest_bkey(self, px: float, py: float) -> Optional[str]:
        if not self.building_meta:
            return None
        best_k, best_d = None, 1e18
        for bk, m in self.building_meta.items():
            cx, cy = self._world_to_canvas(m["x"], m["y"])
            d = math.hypot(cx - px, cy - py)
            if d < best_d:
                best_d = d
                best_k = bk
        return best_k if best_d < 36.0 else None

    def _on_map_lmb(self, ev) -> None:
        bk = self._canvas_to_nearest_bkey(ev.x, ev.y)
        if bk:
            self.selected_bkey = bk
            self._redraw_map()

    def _on_map_rmb(self, ev) -> None:
        bk = self._canvas_to_nearest_bkey(ev.x, ev.y)
        if bk:
            self.selected_bkey = bk
            self.send_cmd({"cmd": "focus_camera", "bkey": bk})
            self._redraw_map()

    def _redraw_map(self) -> None:
        c = self.canvas
        c.delete("all")
        w = max(200, c.winfo_width() or self.cw)
        h = max(200, c.winfo_height() or self.ch)

        # 1) River Bay + Pier
        r_pts = []
        for rx, ry in [(47000, -18000), (32000, -21000), (31200, -26000), (30000, -42000), (47000, -42000)]:
            r_pts.extend(self._world_to_canvas(rx, ry))
        c.create_polygon(*r_pts, fill="#112c4d", outline="#2563eb", width=2)
        prx, pry = self._world_to_canvas(*PIER_DOCK_XY)
        c.create_oval(prx - 6, pry - 6, prx + 6, pry + 6, fill="#38bdf8", outline="white", width=2)
        c.create_text(prx, pry + 14, text="ШТАБ КАФЕ/ПРИСТАНЬ", fill="#7dd3fc", font=("Segoe UI", 8, "bold"))

        # 2) Blue Defense Perimeter + Corridors
        p_pts = []
        for bx, by in BLUE_PERIMETER_XY:
            p_pts.extend(self._world_to_canvas(bx, by))
        c.create_line(*p_pts, fill="#0ea5e9", width=2, dash=(6, 4))

        for cor in CORRIDORS:
            sx, sy = self._world_to_canvas(cor["spawn"][0], cor["spawn"][1])
            ex, ey = self._world_to_canvas(cor["entry"][0], cor["entry"][1])
            col = "#818cf8" if cor["naval"] else "#38bdf8"
            c.create_line(sx, sy, ex, ey, fill=col, width=2, arrow=tk.LAST)
            c.create_text(sx, sy - 9, text=f"C{cor['id']}", fill=col, font=("Segoe UI", 8, "bold"))

        # 3) 48 Destructible Pripyat Buildings
        bstates = self.state.get("bldg_states", {})
        for bk, m in self.building_meta.items():
            cx, cy = self._world_to_canvas(m["x"], m["y"])
            st = bstates.get(bk, "intact")
            fill_c = "#475569" if st == "intact" else ("#b45309" if st == "half" else "#3f1d1d")
            out_c = "#fde047" if bk == self.selected_bkey else ("#38bdf8" if bk == "res_75" else "#94a3b8")
            lw = 2 if bk in (self.selected_bkey, "res_75") else 1
            c.create_rectangle(cx - 5, cy - 4, cx + 5, cy + 4, fill=fill_c, outline=out_c, width=lw)

        # 4) Supply Boat
        bxy = self.state.get("boat_xy")
        if bxy:
            bcx, bcy = self._world_to_canvas(bxy[0], bxy[1])
            c.create_polygon(bcx - 9, bcy + 4, bcx + 9, bcy, bcx - 9, bcy - 4, fill="#4ade80", outline="white")

        # 5) Human Defenders (A-Life garrison) + EW Bands + Relocation Paths
        role_cols = {"INFANTRY": "#22c55e", "AA_ROOF": "#facc15", "EW_JAMMER": "#06b6d4", "AT_PIER": "#fb923c"}
        for d in self.state.get("defenders", []):
            dx, dy = self._world_to_canvas(d["x"], d["y"])
            ast = d.get("alife_state", "HOLDING")
            if d["role"] == "EW_JAMMER" and ast != "RELOCATING":
                r_px = 12000.0 * ((w - 28.0) / 81000.0)
                c.create_oval(dx - r_px, dy - r_px, dx + r_px, dy + r_px, outline="#22d3ee", width=1, dash=(3, 3))
            if ast == "RELOCATING" and d.get("dest_bkey") in self.building_meta:
                dm = self.building_meta[d["dest_bkey"]]
                tx_d, ty_d = self._world_to_canvas(dm["x"], dm["y"])
                c.create_line(dx, dy, tx_d, ty_d, fill="#facc15", width=2, dash=(4, 2), arrow=tk.LAST)
            out_col = "#f59e0b" if ast == "DEEP_COVER" else ("#fde047" if ast == "RELOCATING" else "white")
            c.create_oval(dx - 5, dy - 5, dx + 5, dy + 5, fill=role_cols.get(d["role"], "#22c55e"), outline=out_col, width=(2 if ast != "HOLDING" else 1))

        # 5.5) Live Grounded Soldier Position & Heading Marker (FPS mode)
        fps = self.state.get("fps_player")
        if isinstance(fps, dict) and ("x" in fps) and ("y" in fps):
            px_s, py_s = self._world_to_canvas(float(fps["x"]), float(fps["y"]))
            yaw_r = math.radians(float(fps.get("yaw", 142.0)))
            hx_s, hy_s = self._world_to_canvas(
                float(fps["x"]) + math.cos(yaw_r) * 2600.0,
                float(fps["y"]) + math.sin(yaw_r) * 2600.0,
            )
            c.create_line(px_s, py_s, hx_s, hy_s, fill="#fde047", width=2, arrow=tk.LAST)
            c.create_oval(px_s - 6, py_s - 6, px_s + 6, py_s + 6, fill="#38bdf8", outline="#ffffff", width=2)
            c.create_text(px_s, py_s - 12, text="ВЫ [АК-47]", fill="#7dd3fc", font=("Segoe UI", 8, "bold"))

            rd = fps.get("recon_drone")
            if isinstance(rd, dict) and rd.get("deployed"):
                dx_u, dy_u = self._world_to_canvas(float(rd.get("x", 0.0)), float(rd.get("y", 0.0)))
                ry_u = math.radians(float(rd.get("yaw", 142.0)))
                hfov = math.radians(max(6.0, float(rd.get("fov", 78.0))) * 0.5)
                ray_len = 3600.0
                x1_u, y1_u = self._world_to_canvas(float(rd["x"]) + math.cos(ry_u - hfov) * ray_len, float(rd["y"]) + math.sin(ry_u - hfov) * ray_len)
                x2_u, y2_u = self._world_to_canvas(float(rd["x"]) + math.cos(ry_u + hfov) * ray_len, float(rd["y"]) + math.sin(ry_u + hfov) * ray_len)
                c.create_line(dx_u, dy_u, x1_u, y1_u, fill="#22d3ee", width=1, dash=(3, 2))
                c.create_line(dx_u, dy_u, x2_u, y2_u, fill="#22d3ee", width=1, dash=(3, 2))
                ucol = "#34d399" if rd.get("thermal") else "#22d3ee"
                c.create_polygon(dx_u, dy_u - 7, dx_u + 7, dy_u, dx_u, dy_u + 7, dx_u - 7, dy_u, fill=ucol, outline="white", width=2)
                c.create_text(dx_u, dy_u - 13, text="◈ БПЛА", fill=ucol, font=("Segoe UI", 8, "bold"))

        # 6) 3-Tier Enemy C2 Graph (General -> Group Leaders -> Strike Units)
        enemies = self.state.get("enemies", [])
        pos_map = {e["id"]: self._world_to_canvas(e["x"], e["y"]) for e in enemies}
        gen = next((e for e in enemies if e["kind"] == "DRONE_GENERAL"), None)
        leaders = [e for e in enemies if e["kind"] == "SQUAD_LEADER"]

        if gen:
            gx, gy = pos_map[gen["id"]]
            for l in leaders:
                lx, ly = pos_map[l["id"]]
                c.create_line(gx, gy, lx, ly, fill="#ef4444", width=1, dash=(5, 3))

        for e in enemies:
            lid = e.get("leader_id")
            if lid and lid in pos_map:
                ex, ey = pos_map[e["id"]]
                lx, ly = pos_map[lid]
                c.create_line(lx, ly, ex, ey, fill="#f59e0b", width=1, dash=(2, 2))

        en_cols = {
            "DRONE_GENERAL": "#ef4444", "SQUAD_LEADER": "#f59e0b",
            "LOITERING_WING": "#fb7185", "FPV_KAMIKAZE": "#f97316",
            "BTR_APC": "#b91c1c", "UGV_GROUND": "#e11d48", "USV_NAVAL": "#a855f7",
        }
        for e in enemies:
            ex, ey = pos_map[e["id"]]
            k = e["kind"]
            col = en_cols.get(k, "#ef4444") if e.get("c2", True) else "#94a3b8"
            if k == "DRONE_GENERAL":
                c.create_text(ex, ey, text="★", fill="#ef4444", font=("Segoe UI", 14, "bold"))
            elif k == "SQUAD_LEADER":
                c.create_polygon(ex, ey - 7, ex + 7, ey, ex, ey + 7, ex - 7, ey, fill="#f59e0b", outline="white")
            elif k in ("BTR_APC", "UGV_GROUND"):
                sz = 5 if k == "BTR_APC" else 3
                c.create_rectangle(ex - sz, ey - sz, ex + sz, ey + sz, fill=col, outline="#111827")
            else:
                sz = 4 if k == "LOITERING_WING" else 3
                c.create_oval(ex - sz, ey - sz, ex + sz, ey + sz, fill=col, outline="#111827")

        # 7) Explicit GAME_OVER Overlay Banner
        if self.state.get("game_over"):
            c.create_rectangle(w * 0.08, h * 0.38, w * 0.92, h * 0.60, fill="#450a0a", outline="#f87171", width=3)
            c.create_text(w * 0.50, h * 0.45, text=f"ШТАБ «КАФЕ ПРИПЯТЬ» РАЗРУШЕН — ПОРАЖЕНИЕ (День {self.state.get('day', 1)})", fill="#fecaca", font=("Segoe UI", 12, "bold"))
            c.create_text(w * 0.50, h * 0.53, text="Нажмите «Сброс партии [R]» для нового боя", fill="#fde047", font=("Segoe UI", 11, "bold"))

    def _poll_loop(self) -> None:
        latest = None
        for _ in range(16):
            try:
                raw, _ = self.recv_sock.recvfrom(65535)
                latest = json.loads(raw.decode("utf-8"))
            except BlockingIOError:
                break
            except Exception:
                break

        if not latest and not self._asked_static:
            self._asked_static = True
            self.send_cmd({"cmd": "request_static"})

        if latest:
            self.state = latest
            if "bldg_meta" in latest:
                for bk, m in latest["bldg_meta"].items():
                    self.building_meta[bk] = {"x": float(m["x"]), "y": float(m["y"]), "title": m["title"]}

            ph_ru = {"MORNING_SUPPLY": "УТРО (Снабжение)", "WAVE_COMBAT": "БОЙ (Волна)", "GAME_OVER": "ПОРАЖЕНИЕ"}.get(latest.get("phase", ""), "")
            tod_ru = {"MORNING": "Рассвет", "DAY": "День", "NIGHT": "Ночь"}.get(latest.get("tod", ""), "")
            self.lbl_day.config(text=f"День {latest.get('day', 1)} | {ph_ru} [{tod_ru}] ({latest.get('phase_timer', 0):.0f}с)")
            self.lbl_res.config(text=f"Ресурсы: {latest.get('resources', 0)}")
            self.lbl_pier.config(text=f"Штаб Кафе/Пристань: {latest.get('pier_hp', 0)}/{latest.get('pier_max_hp', 1500)}")
            self.lbl_kills.config(text=f"Сбито: {latest.get('kills', 0)} | Рекорд: {latest.get('best_day', 1)} дн.")
            self.lbl_rl.config(text=f"RL Генерал: эп. {latest.get('rl_episodes', 0)} (R={latest.get('rl_last_reward', 0):.2f})")

            b_inf = self.building_meta.get(self.selected_bkey, {})
            defs_here = [d for d in latest.get("defenders", []) if d["bkey"] == self.selected_bkey]
            self.lbl_sel.config(text=f"Здание: {b_inf.get('title', self.selected_bkey)} | Отрядов: {len(defs_here)}")

            self.txt_ai.delete("1.0", tk.END)
            gen_st = "В ВОЗДУХЕ (C2 активен)" if latest.get("general_alive") else "СБИТ (верхнее звено потеряно)"
            self.txt_ai.insert(tk.END, f"[Ур.1] Дрон-Генерал: {gen_st}\n")
            for tm in latest.get("strike_teams", []):
                st_ru = {"RECON_SCAN": "РАЗВЕДКА[YOLO]", "KAMIKAZE_STRIKE": "FPV-АТАКА", "ARTY_ESCALATION": "ВЫЗОВ Д-30!"}.get(tm.get("stage", ""), tm.get("stage", ""))
                self.txt_ai.insert(
                    tk.END,
                    f"  ★ {tm['name']} [{st_ru}] -> {tm['focus']} (FPV:{tm['recon_conf']:.2f}/{tm['fpv_conf']:.2f}, Д30:{tm['arty_left']})\n",
                )
            for grp in latest.get("c2_groups", []):
                self.txt_ai.insert(tk.END, f"  └─ [Ур.2] {grp['name']}: {grp['subs']} юн. ({grp['state']} -> {grp['focus']})\n")
            defs = latest.get("defenders", [])
            n_reloc = sum(1 for d in defs if d.get("alife_state") == "RELOCATING")
            n_cov = sum(1 for d in defs if d.get("alife_state") == "DEEP_COVER")
            self.txt_ai.insert(tk.END, f"[A-Life Боты] Всего:{len(defs)} | Укрытие:{n_cov} | Перебежка:{n_reloc}\n")
            order = latest.get("order")
            if order:
                self.txt_ai.insert(tk.END, "\n" + order["reason_ru"] + "\n")
            for ln in latest.get("log", []):
                self.txt_ai.insert(tk.END, "• " + ln + "\n")

            if self.coprocessor and ImageTk is not None:
                rec_img, fpv_img, _, _ = self.coprocessor.get_previews()
                if rec_img is not None:
                    self._tk_cam_recon = ImageTk.PhotoImage(rec_img)
                    self.lbl_cam_recon.config(image=self._tk_cam_recon, text="", width=226, height=128)
                if fpv_img is not None:
                    self._tk_cam_fpv = ImageTk.PhotoImage(fpv_img)
                    self.lbl_cam_fpv.config(image=self._tk_cam_fpv, text="", width=170, height=128)

            self._redraw_map()

        self.root.after(100, self._poll_loop)

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            if getattr(self, "coprocessor", None):
                self.coprocessor.stop()


if __name__ == "__main__":
    CommanderHUD().run()
