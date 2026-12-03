"""Lightweight zero-latency F6 flight black-box recorder (trace.jsonl + summary.json + f6_strip.jpg)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import time
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

import numpy as np
from PIL import Image


class KamikazeFlightBlackBox:
    """Buffers per-frame F6 engagement telemetry in memory and flushes trace + visual contact strip on end."""

    def __init__(
        self,
        out_dir: Union[str, Path],
        snapshot_interval_s: float = 0.35,
        max_strip_frames: int = 9,
        thumb_size: Tuple[int, int] = (480, 270),
    ) -> None:
        self.out_dir = Path(out_dir)
        self.snapshot_interval_s = max(0.05, float(snapshot_interval_s))
        self.max_strip_frames = max(1, int(max_strip_frames))
        self.thumb_size = (int(thumb_size[0]), int(thumb_size[1]))

        self._active: bool = False
        self._meta: Dict[str, Any] = {}
        self._records: List[Dict[str, Any]] = []
        self._thumbs: List[np.ndarray] = []
        self._last_thumb_t: float = -1e9
        self._latest_hud: Optional[np.ndarray] = None
        self._latest_hud_t: float = -1e9

    @property
    def is_active(self) -> bool:
        return self._active

    def start_run(self, meta: Optional[Mapping[str, Any]] = None) -> None:
        """Start buffering a new F6 engagement run in RAM (no disk I/O during flight)."""
        self._active = True
        self._meta = dict(meta) if meta else {}
        self._records = []
        self._thumbs = []
        self._last_thumb_t = -1e9
        self._latest_hud = None
        self._latest_hud_t = -1e9

    def _make_thumb(self, hud_rgb: np.ndarray) -> np.ndarray:
        img = Image.fromarray(np.asarray(hud_rgb, dtype=np.uint8)).convert("RGB")
        if img.size != self.thumb_size:
            img = img.resize(self.thumb_size, Image.Resampling.BILINEAR)
        return np.asarray(img, dtype=np.uint8)

    def record_frame(
        self,
        t_rel_s: float,
        hud_rgb: Optional[np.ndarray],
        record: Mapping[str, Any],
    ) -> None:
        """Append one telemetry frame and periodically grab a compact HUD thumbnail."""
        if not self._active:
            return
        t_val = max(0.0, float(t_rel_s))
        row = dict(record)
        row["t"] = round(t_val, 3)
        self._records.append(row)

        if hud_rgb is None:
            return

        self._latest_hud = hud_rgb.copy()
        self._latest_hud_t = t_val

        need_thumb = (len(self._thumbs) == 0) or (
            len(self._thumbs) < (self.max_strip_frames - 1)
            and (t_val - self._last_thumb_t) >= self.snapshot_interval_s
        )
        if need_thumb:
            self._thumbs.append(self._make_thumb(hud_rgb))
            self._last_thumb_t = t_val

    def _build_contact_strip(self, thumbs: List[np.ndarray]) -> Image.Image:
        tw, th = self.thumb_size
        cols = min(3, max(1, len(thumbs)))
        rows = int(math.ceil(len(thumbs) / float(cols)))
        pad = 6
        canvas_w = cols * tw + (cols + 1) * pad
        canvas_h = rows * th + (rows + 1) * pad
        canvas = Image.new("RGB", (canvas_w, canvas_h), (15, 23, 42))
        for idx, arr in enumerate(thumbs):
            r = idx // cols
            c = idx % cols
            x = pad + c * (tw + pad)
            y = pad + r * (th + pad)
            canvas.paste(Image.fromarray(arr), (x, y))
        return canvas

    @staticmethod
    def _linear_slope(ts: List[float], ys: List[float]) -> Optional[float]:
        """Compute ordinary least-squares slope dy/dt over aligned time samples."""
        if len(ts) < 2 or len(ts) != len(ys):
            return None
        n_s = float(len(ts))
        t_mean = sum(ts) / n_s
        y_mean = sum(ys) / n_s
        var_t = sum((t - t_mean) ** 2 for t in ts)
        if var_t <= 1e-6:
            return None
        cov = sum((t - t_mean) * (y - y_mean) for t, y in zip(ts, ys))
        return round(cov / var_t, 4)

    def finish_run(self, reason: str = "disengaged") -> Optional[Dict[str, Any]]:
        """Flush buffered trace.jsonl, summary.json, and f6_strip.jpg to out_dir."""
        if not self._active:
            return None
        self._active = False
        if not self._records:
            return None

        if (
            self._latest_hud is not None
            and (len(self._thumbs) == 0 or (self._latest_hud_t - self._last_thumb_t) >= 0.08)
            and len(self._thumbs) < self.max_strip_frames
        ):
            self._thumbs.append(self._make_thumb(self._latest_hud))

        self.out_dir.mkdir(parents=True, exist_ok=True)
        trace_path = self.out_dir / "trace.jsonl"
        summary_path = self.out_dir / "summary.json"
        strip_path = self.out_dir / "f6_strip.jpg"

        with trace_path.open("w", encoding="utf-8") as fh:
            for row in self._records:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

        n = len(self._records)
        fps_vals = [float(r.get("fps", 0.0)) for r in self._records if float(r.get("fps", 0.0)) > 0.0]
        def _mean_key(k: str) -> float:
            vals = [float(r[k]) for r in self._records if k in r and r[k] is not None]
            return round(sum(vals) / len(vals), 1) if vals else 0.0
        locked_rows = [r for r in self._records if r.get("state") == "locked"]
        focus_ok_count = sum(1 for r in self._records if bool(r.get("focus_ok", True)))
        w_held_count = sum(1 for r in self._records if "w" in (r.get("held_keys") or []))
        a_held_count = sum(1 for r in self._records if "a" in (r.get("held_keys") or []))
        d_held_count = sum(1 for r in self._records if "d" in (r.get("held_keys") or []))
        sum_dx = sum(int(r.get("sent_dx", 0)) for r in self._records)
        sum_dy = sum(int(r.get("sent_dy", 0)) for r in self._records)
        sum_emitted_dx = sum(int(r.get("emitted_dx", 0)) for r in self._records)
        sum_emitted_dy = sum(int(r.get("emitted_dy", 0)) for r in self._records)
        nonzero_dy_frames = sum(1 for r in self._records if int(r.get("sent_dy", 0)) != 0)
        roll_vals = [abs(float(r["roll_deg"])) for r in self._records if r.get("roll_deg") is not None]
        tracker_frames = sum(1 for r in self._records if str(r.get("track_src", "")) in ("trk", "ptlock"))
        point_lock_frames = sum(1 for r in self._records if bool(r.get("point_lock", False)))
        glide_frames = sum(1 for r in self._records if bool(r.get("glide", False)))
        yolo_updates = sum(1 for r in self._records if bool(r.get("yolo_fresh", False)))
        duration_s = float(self._records[-1].get("t", 0.0))
        actual_w_vals = [
            float(r["w_on_frac_actual"])
            for r in self._records
            if r.get("w_on_frac_actual") is not None
        ]
        w_on_frac_actual = round(actual_w_vals[-1], 4) if actual_w_vals else round(w_held_count / n, 4)

        locked_ts = [float(r.get("t", 0.0)) for r in locked_rows]
        locked_eys = [float(r.get("ey", 0.0)) for r in locked_rows]
        ty_n_pairs = [
            (float(r.get("t", 0.0)), float(r["ty_n"]))
            for r in locked_rows
            if r.get("ty_n") is not None
        ]
        h_px_vals = [
            float(r["tgt_h_px"])
            for r in locked_rows
            if r.get("tgt_h_px") is not None
        ]
        ey_slope_per_s = self._linear_slope(locked_ts, locked_eys)
        ty_n_slope_per_s = self._linear_slope(
            [p[0] for p in ty_n_pairs],
            [p[1] for p in ty_n_pairs],
        )
        ty_n_start = round(ty_n_pairs[0][1], 4) if ty_n_pairs else None
        ty_n_end = round(ty_n_pairs[-1][1], 4) if ty_n_pairs else None
        tgt_h_px_start = round(h_px_vals[0], 1) if h_px_vals else None
        tgt_h_px_end = round(h_px_vals[-1], 1) if h_px_vals else None

        summary: Dict[str, Any] = {
            "reason": str(reason),
            "meta": self._meta,
            "frames": n,
            "duration_s": round(duration_s, 3),
            "fps_mean": round(sum(fps_vals) / len(fps_vals), 2) if fps_vals else 0.0,
            "fps_min": round(min(fps_vals), 2) if fps_vals else 0.0,
            "fps_max": round(max(fps_vals), 2) if fps_vals else 0.0,
            "t_cap_ms_mean": _mean_key("t_cap_ms"),
            "t_yolo_ms_mean": _mean_key("t_yolo_ms"),
            "t_hud_ms_mean": _mean_key("t_hud_ms"),
            "t_show_ms_mean": _mean_key("t_show_ms"),
            "focus_ok_pct": round(100.0 * focus_ok_count / n, 1),
            "locked_frames": len(locked_rows),
            "tracker_frames": int(tracker_frames),
            "point_lock_frames": int(point_lock_frames),
            "glide_frames": int(glide_frames),
            "yolo_updates": int(yolo_updates),
            "w_held_pct": round(100.0 * w_held_count / n, 1),
            "w_on_frac_actual": w_on_frac_actual,
            "a_held_pct": round(100.0 * a_held_count / n, 1),
            "d_held_pct": round(100.0 * d_held_count / n, 1),
            "sum_sent_dx": int(sum_dx),
            "sum_sent_dy": int(sum_dy),
            "sum_emitted_dx": int(sum_emitted_dx),
            "sum_emitted_dy": int(sum_emitted_dy),
            "nonzero_dy_frames": int(nonzero_dy_frames),
            "max_abs_roll_deg": round(max(roll_vals), 2) if roll_vals else 0.0,
            "first_locked_err": (
                [locked_rows[0].get("ex", 0.0), locked_rows[0].get("ey", 0.0)] if locked_rows else None
            ),
            "last_locked_err": (
                [locked_rows[-1].get("ex", 0.0), locked_rows[-1].get("ey", 0.0)] if locked_rows else None
            ),
            "ey_slope_per_s": ey_slope_per_s,
            "ty_n_start": ty_n_start,
            "ty_n_end": ty_n_end,
            "ty_n_slope_per_s": ty_n_slope_per_s,
            "tgt_h_px_start": tgt_h_px_start,
            "tgt_h_px_end": tgt_h_px_end,
            "strip_frames": len(self._thumbs),
            "trace_path": str(trace_path),
            "strip_path": str(strip_path),
        }
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if self._thumbs:
            strip_img = self._build_contact_strip(self._thumbs)
            strip_img.save(strip_path, quality=88)

        if n >= 5:
            try:
                arch_dir = self.out_dir.parent / "f6_runs" / time.strftime("run_%Y%m%d_%H%M%S")
                arch_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(trace_path, arch_dir / "trace.jsonl")
                shutil.copy2(summary_path, arch_dir / "summary.json")
                if strip_path.is_file():
                    shutil.copy2(strip_path, arch_dir / "f6_strip.jpg")
            except Exception:
                pass

        self._records = []
        self._thumbs = []
        self._latest_hud = None
        return summary
