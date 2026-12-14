# -*- coding: utf-8 -*-
"""
Live CUDA Dual-YOLOv8 Coprocessor (`neural_swarm_coprocessor.py`):
Runs in a daemon background thread on host Python 3.13 (PyTorch CUDA + Ultralytics):
  1. Listens on UDP `127.0.0.1:17791` for camera sensor captures from UE4 `PripyatDefenseRuntime`.
  2. Feed 1 (`RECON`): Converts capture to FLIR White-Hot, runs `pripyat_recon_thermal` YOLOv8,
     posts live detections back to UE4 `127.0.0.1:17788` (`cmd='neural_detections'`), and renders
     annotated `226x128` preview frame for the Commander Tablet UI.
  3. Feed 2 (`FPV`): Applies 4:3 analog FPV grain + horizon OSD, runs `pripyat_kamikaze_rgb` YOLOv8,
     posts live `(ex, ey)` target lock errors back to the diving 6-DOF FPV Kamikaze in UE4, and
     renders annotated `170x128` preview frame for the Commander Tablet UI.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import socket
import threading
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image
import torch
import ultralytics

RECON_FINETUNED = Path(r"D:\drone_ai_demos\models\yolo\pripyat_recon_thermal\weights\best.pt")
RECON_BASE = Path(r"D:\drone_ai_demos\models\yolo\thermal_soldier_4floors\weights\best.pt")
FPV_FINETUNED = Path(r"D:\drone_ai_demos\models\yolo\pripyat_kamikaze_rgb\weights\best.pt")
FPV_BASE = Path(r"D:\drone_ai_demos\models\yolo\kamikaze_rgb_v5\weights\best.pt")


def _flir_transform(bgr: np.ndarray, heat_uvs: List[dict]) -> np.ndarray:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    cold = np.clip(gray * 0.42 + 18.0, 12.0, 125.0)
    heat = np.zeros_like(cold)
    h, w = cold.shape
    for hv in heat_uvs:
        cx = int(round(float(hv["u"]) * w))
        cy = int(round(float(hv["v"]) * h))
        rx = max(2, int(round(w * 0.016)))
        ry = max(3, int(round(h * 0.032)))
        cv2.ellipse(heat, (cx, cy), (rx, ry), 0, 0, 360, 238.0, -1)
        cv2.circle(heat, (cx, max(0, cy - ry // 2)), max(1, rx), 255.0, -1)
    if heat_uvs:
        heat = cv2.GaussianBlur(heat, (5, 5), 1.0)
    u8 = np.clip(np.maximum(cold, heat), 0.0, 255.0).astype(np.uint8)
    return cv2.cvtColor(u8, cv2.COLOR_GRAY2BGR)


class NeuralSwarmCoprocessor:
    """Asynchronous CUDA inference sidecar for Recon Thermal & 6-DOF FPV RGB YOLOv8."""

    def __init__(self, cmd_addr: Tuple[str, int] = ("127.0.0.1", 17788), listen_port: int = 17791):
        self.cmd_addr = cmd_addr
        self.listen_port = int(listen_port)
        self._stop_ev = threading.Event()
        self._lock = threading.Lock()
        self.model_lock = threading.Lock()

        self.recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.recv_sock.bind(("127.0.0.1", self.listen_port))
        self.recv_sock.settimeout(0.25)

        self.send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._model_recon = None
        self._model_fpv = None
        self._cuda = bool(torch.cuda.is_available())
        self._device = 0 if self._cuda else "cpu"

        self.latest_previews: Dict[str, Optional[Image.Image]] = {"recon": None, "fpv": None}
        self.latest_stats: Dict[str, dict] = {
            "recon": {"conf": 0.0, "count": 0, "focus": "-", "ms": 0.0},
            "fpv": {"conf": 0.0, "cls": "-", "speed": 0.0, "roll": 0.0, "ms": 0.0},
        }
        self._frames_done = 0
        self.ready = False
        self._thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._thread.start()

    def _ensure_models(self) -> None:
        with self.model_lock:
            if self._model_recon is None:
                p_rec = RECON_FINETUNED if RECON_FINETUNED.exists() else RECON_BASE
                if p_rec.exists():
                    self._model_recon = ultralytics.YOLO(str(p_rec))
            if self._model_fpv is None:
                p_fpv = FPV_FINETUNED if FPV_FINETUNED.exists() else FPV_BASE
                if p_fpv.exists():
                    self._model_fpv = ultralytics.YOLO(str(p_fpv))
            # Warm up GPU once on dummy tensor
            dummy = np.zeros((192, 256, 3), dtype=np.uint8)
            for m in (self._model_recon, self._model_fpv):
                if m is not None:
                    m.predict(dummy, imgsz=320, conf=0.25, device=self._device, verbose=False)
            self.ready = True

    def get_models_and_lock(self):
        return (self._model_recon, self._model_fpv, self.model_lock, self._device, self.ready)

    def _process_recon(self, pkt: dict) -> None:
        img_path = pkt.get("img_path", "")
        heat_uvs = pkt.get("heat_uvs", [])
        bgr = cv2.imread(img_path, cv2.IMREAD_COLOR) if img_path else None
        if bgr is None:
            bgr = np.full((144, 256, 3), 55, dtype=np.uint8)
        therm = _flir_transform(bgr, heat_uvs)

        t0 = time.perf_counter()
        dets_out = []
        vis = therm.copy()
        h, w = vis.shape[:2]
        if self._model_recon is not None:
            with self.model_lock:
                res = self._model_recon.predict(
                    therm, imgsz=320, conf=0.22, device=self._device, verbose=False
                )
            for box in (res[0].boxes if res else []):
                x1, y1, x2, y2 = [float(v) for v in box.xyxy[0].tolist()]
                cf = float(box.conf[0])
                xc = 0.5 * (x1 + x2) / max(1, w)
                yc = 0.5 * (y1 + y2) / max(1, h)
                dets_out.append({
                    "cls": int(box.cls[0]),
                    "cls_name": self._model_recon.names.get(int(box.cls[0]), "soldier"),
                    "conf": round(cf, 3),
                    "ex": round(2.0 * xc - 1.0, 4),
                    "ey": round(2.0 * yc - 1.0, 4),
                })
                cv2.rectangle(vis, (int(x1), int(y1)), (int(x2), int(y2)), (0, 235, 255), 1)
                cv2.putText(vis, f"{cf:.2f}", (int(x1), max(10, int(y1) - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.34, (0, 235, 255), 1)

        if (not dets_out) and heat_uvs:
            # Visual indicator of hot spot even below conf threshold
            for hv in heat_uvs[:4]:
                cx, cy = int(hv["u"] * w), int(hv["v"] * h)
                cv2.circle(vis, (cx, cy), 6, (0, 180, 255), 1)

        inf_ms = (time.perf_counter() - t0) * 1000.0
        cv2.line(vis, (w // 2 - 8, h // 2), (w // 2 + 8, h // 2), (180, 255, 180), 1)
        cv2.line(vis, (w // 2, h // 2 - 8), (w // 2, h // 2 + 8), (180, 255, 180), 1)
        cv2.putText(vis, f"FLIR YOLO {pkt.get('focus_bkey', '')}", (5, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (255, 255, 255), 1)

        if dets_out:
            try:
                msg = {
                    "cmd": "neural_detections",
                    "kind": "recon",
                    "group_id": pkt.get("group_id", ""),
                    "dets": dets_out[:6],
                }
                self.send_sock.sendto(json.dumps(msg).encode("utf-8"), self.cmd_addr)
            except Exception:
                pass

        rgb = cv2.cvtColor(cv2.resize(vis, (226, 128)), cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        top_cf = max((d["conf"] for d in dets_out), default=0.0)
        with self._lock:
            self.latest_previews["recon"] = pil_img
            self.latest_stats["recon"] = {
                "conf": round(top_cf, 2),
                "count": len(dets_out),
                "focus": pkt.get("focus_bkey", "-"),
                "ms": round(inf_ms, 1),
            }
            self._frames_done += 1

    def _process_fpv(self, pkt: dict) -> None:
        img_path = pkt.get("img_path", "")
        bgr = cv2.imread(img_path, cv2.IMREAD_COLOR) if img_path else None
        if bgr is None:
            bgr = np.full((192, 256, 3), 42, dtype=np.uint8)
            for tu in pkt.get("tgt_uvs", []):
                cv2.circle(bgr, (int(tu["u"] * 256), int(tu["v"] * 192)), 7, (60, 180, 220), -1)

        # Subtle analog 4:3 static grain before YOLO
        noise = np.random.default_rng(int(pkt.get("seq", 0))).normal(0.0, 5.5, size=bgr.shape).astype(np.float32)
        fpv_in = np.clip(bgr.astype(np.float32) + noise, 0.0, 255.0).astype(np.uint8)

        t0 = time.perf_counter()
        dets_out = []
        vis = fpv_in.copy()
        h, w = vis.shape[:2]
        if self._model_fpv is not None:
            with self.model_lock:
                res = self._model_fpv.predict(
                    fpv_in, imgsz=320, conf=0.22, device=self._device, verbose=False
                )
            for box in (res[0].boxes if res else []):
                x1, y1, x2, y2 = [float(v) for v in box.xyxy[0].tolist()]
                cf = float(box.conf[0])
                cls_id = int(box.cls[0])
                cls_nm = self._model_fpv.names.get(cls_id, str(cls_id))
                xc = 0.5 * (x1 + x2) / max(1, w)
                yc = 0.5 * (y1 + y2) / max(1, h)
                dets_out.append({
                    "cls": cls_id,
                    "cls_name": cls_nm,
                    "conf": round(cf, 3),
                    "ex": round(2.0 * xc - 1.0, 4),
                    "ey": round(2.0 * yc - 1.0, 4),
                })
                col = (56, 189, 248) if cls_nm == "window_opening" else ((80, 80, 255) if cls_nm == "soldier" else (240, 200, 70))
                cv2.rectangle(vis, (int(x1), int(y1)), (int(x2), int(y2)), col, 1)
                cv2.putText(vis, f"{cls_nm[:4]} {cf:.2f}", (int(x1), max(10, int(y1) - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.32, col, 1)

        inf_ms = (time.perf_counter() - t0) * 1000.0
        # Draw Acro artificial horizon & HUD OSD
        roll_rad = math.radians(float(pkt.get("roll_deg", 0.0)))
        pitch_px = int(round(float(pkt.get("pitch_deg", 0.0)) * 1.1))
        cx, cy = w // 2, h // 2 - max(-40, min(40, pitch_px))
        dx_h, dy_h = int(round(math.cos(-roll_rad) * 38)), int(round(math.sin(-roll_rad) * 38))
        cv2.line(vis, (cx - dx_h, cy - dy_h), (cx + dx_h, cy + dy_h), (60, 255, 130), 1)
        cv2.circle(vis, (w // 2, h // 2), 3, (255, 255, 255), 1)
        cv2.putText(
            vis,
            f"ACRO {pkt.get('speed_mps', 0):.0f}m/s R{pkt.get('roll_deg', 0):+.0f}",
            (5, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (140, 255, 180), 1,
        )

        if dets_out:
            try:
                msg = {
                    "cmd": "neural_detections",
                    "kind": "fpv",
                    "drone_id": pkt.get("drone_id", ""),
                    "dets": dets_out[:6],
                }
                self.send_sock.sendto(json.dumps(msg).encode("utf-8"), self.cmd_addr)
            except Exception:
                pass

        rgb = cv2.cvtColor(cv2.resize(vis, (170, 128)), cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        top_d = dets_out[0] if dets_out else None
        with self._lock:
            self.latest_previews["fpv"] = pil_img
            self.latest_stats["fpv"] = {
                "conf": round(float(top_d["conf"]), 2) if top_d else 0.0,
                "cls": top_d["cls_name"] if top_d else "-",
                "speed": pkt.get("speed_mps", 0.0),
                "roll": pkt.get("roll_deg", 0.0),
                "ms": round(inf_ms, 1),
            }
            self._frames_done += 1

    def _worker_loop(self) -> None:
        try:
            self._ensure_models()
        except Exception:
            pass
        while not self._stop_ev.is_set():
            pkt = None
            try:
                raw, _ = self.recv_sock.recvfrom(32768)
                pkt = json.loads(raw.decode("utf-8"))
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception:
                continue
            if not isinstance(pkt, dict):
                continue
            try:
                if pkt.get("kind") == "recon":
                    self._process_recon(pkt)
                elif pkt.get("kind") == "fpv":
                    self._process_fpv(pkt)
            except Exception:
                pass

    def get_previews(self):
        with self._lock:
            return (
                self.latest_previews["recon"],
                self.latest_previews["fpv"],
                dict(self.latest_stats),
                self._frames_done,
            )

    def stop(self) -> None:
        self._stop_ev.set()
        try:
            self.recv_sock.close()
        except Exception:
            pass
        try:
            self.send_sock.close()
        except Exception:
            pass
        if self._thread.is_alive():
            self._thread.join(timeout=1.2)
