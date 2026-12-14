# -*- coding: utf-8 -*-
"""
Zero-Overhead Per-Second Match Telemetry Auto-Logger (`match_telemetry_logger.py`):
Records 1-Hz combat, FPS, Mothership PPO tactical state, P6 garrison survival,
and kill-feed history to `pripyat_defense/match_reports/last_match_report.json`
and timestamped `match_<YYYYMMDD_HHMMSS>.json` using async atomic writes.
Note: Must remain Python 3.7.7 compatible.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import threading
import time
from typing import Any, Dict, List, Optional


_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(_THIS_DIR, "match_reports")
LAST_REPORT_PATH = os.path.join(REPORTS_DIR, "last_match_report.json")
_WRITE_LOCK = threading.Lock()


class MatchTelemetryLogger:
    """Lightweight 1-Hz match JSON reporter with background atomic flushing."""

    FLUSH_PERIOD_S = 10.0
    ARCHIVE_KEEP = 25

    def __init__(self, reports_dir: str = REPORTS_DIR) -> None:
        self.reports_dir = str(reports_dir)
        self.last_report_path = os.path.join(self.reports_dir, "last_match_report.json")
        self.match_report_path: str = ""
        self.match_id: str = ""
        self.started_iso: str = ""
        self.elapsed_s: float = 0.0
        self.sample_acc_s: float = 0.0
        self.flush_acc_s: float = 0.0
        self.completed_5min: bool = False
        self.five_min_result: Optional[dict] = None
        self.prev_timer_left: float = 300.0

        self.initial_garrison: Dict[str, int] = {
            "soldiers_total": 0,
            "aa_total": 0,
            "active_combat_total": 0,
            "stugna_passive": 0,
        }
        self.per_second: List[dict] = []
        self._last_flush_ts: float = 0.0

    @staticmethod
    def _atomic_write_json(path_str: str, payload_text: str) -> None:
        d_name = os.path.dirname(path_str)
        if d_name:
            os.makedirs(d_name, exist_ok=True)
        tmp_path = f"{path_str}.tmp.{os.getpid()}.{threading.get_ident()}"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(payload_text)
        os.replace(tmp_path, path_str)

    @classmethod
    def _write_files_worker(cls, last_path: str, match_path: str, reports_dir: str, payload_text: str, keep_n: int) -> None:
        try:
            with _WRITE_LOCK:
                if match_path:
                    cls._atomic_write_json(match_path, payload_text)
                if last_path:
                    cls._atomic_write_json(last_path, payload_text)
                if reports_dir and os.path.isdir(reports_dir):
                    try:
                        arch = sorted(
                            [
                                os.path.join(reports_dir, nm)
                                for nm in os.listdir(reports_dir)
                                if nm.startswith("match_") and nm.endswith(".json")
                            ],
                            key=lambda p: os.path.getmtime(p),
                            reverse=True,
                        )
                        for old_p in arch[keep_n:]:
                            try:
                                os.remove(old_p)
                            except Exception:
                                pass
                    except Exception:
                        pass
        except Exception:
            pass

    @staticmethod
    def _count_live_garrison(rt) -> Dict[str, int]:
        placements = getattr(rt, "p6_placements", None) or []
        soldiers_alive = 0
        aa_alive = 0
        stugna_alive = 0
        for it in placements:
            if not it.get("alive", True):
                continue
            tcls = it.get("train_cls", "")
            if tcls == "soldier":
                soldiers_alive += 1
            elif tcls in ("pickup_aa", "aa_system", "minigun"):
                aa_alive += 1
            elif tcls == "stugna_p":
                stugna_alive += 1
        return {
            "soldiers_alive": soldiers_alive,
            "aa_alive": aa_alive,
            "active_combat_alive": soldiers_alive + aa_alive,
            "stugna_alive": stugna_alive,
        }

    def start_new_match(self, rt) -> None:
        # Finalize prior match synchronously if meaningful duration elapsed
        if self.match_id and self.elapsed_s >= 3.0 and self.per_second:
            self.flush_now(rt, sync=True)

        now_dt = datetime.datetime.now()
        self.match_id = now_dt.strftime("%Y%m%d_%H%M%S")
        self.started_iso = now_dt.isoformat(timespec="seconds")
        try:
            os.makedirs(self.reports_dir, exist_ok=True)
        except Exception:
            pass
        self.match_report_path = os.path.join(self.reports_dir, f"match_{self.match_id}.json")
        self.elapsed_s = 0.0
        self.sample_acc_s = 0.0
        self.flush_acc_s = 0.0
        self.completed_5min = False
        self.five_min_result = None
        self.prev_timer_left = float(getattr(rt, "p6_stage2_timer", 300.0))
        self.per_second = []

        live = self._count_live_garrison(rt)
        self.initial_garrison = {
            "soldiers_total": int(live["soldiers_alive"]),
            "aa_total": int(live["aa_alive"]),
            "active_combat_total": int(live["active_combat_alive"]),
            "stugna_passive": int(live["stugna_alive"]),
        }

    def _compute_mothership_min_dist(self, rt, rd) -> float:
        if (not rd) or (not getattr(rd, "deployed", False)):
            return 0.0
        mx, my, mz = float(rd.x), float(rd.y), float(rd.z)
        best_d2 = 1e18
        for it in (getattr(rt, "p6_placements", None) or []):
            if not it.get("alive", True):
                continue
            if it.get("train_cls") == "stugna_p" or it.get("passive_atgm"):
                continue
            dx = float(it["x"]) - mx
            dy = float(it["y"]) - my
            dz = float(it["z"]) - mz
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
        return round(math.sqrt(best_d2) * 0.01, 1) if best_d2 < 1e17 else 999.9

    def _build_second_sample(self, rt) -> dict:
        fp = getattr(rt, "fps_player", None)
        rd = getattr(fp, "recon_drone", None) if fp else None
        bot = getattr(rd, "bot_ai", None) if rd else None
        arty = getattr(rd, "arty", None) if rd else None
        fpv = getattr(rd, "fpv", None) if rd else None
        ad = getattr(rt, "air_defense", None)
        inf = getattr(rt, "infantry", None)

        live = self._count_live_garrison(rt)
        init_tot = max(1, int(self.initial_garrison.get("active_combat_total", 0)))
        destr_cnt = max(0, init_tot - int(live["active_combat_alive"]))
        destr_pct = round(100.0 * float(destr_cnt) / float(init_tot), 1)

        sx, sy, sz = float(getattr(rt, "sx", 0.0)), float(getattr(rt, "sy", 0.0)), float(getattr(rt, "sz", 0.0))
        pl_xyz = [
            round(float(fp.x) - sx, 1),
            round(float(fp.y) - sy, 1),
            round(float(fp.z) - sz, 1),
        ] if fp else [0.0, 0.0, 0.0]
        ms_xyz = [
            round(float(rd.x) - sx, 1),
            round(float(rd.y) - sy, 1),
            round(float(rd.z) - sz, 1),
        ] if rd else [0.0, 0.0, 0.0]

        vis_locked = False
        if ad:
            if any(m.get("target") and m["target"].get("kind") == "RECON" for m in getattr(ad, "mounts", [])):
                vis_locked = True
        if (not vis_locked) and inf:
            if any(a.get("ak_target") and a["ak_target"].get("kind") == "RECON" for a in getattr(inf, "agents", [])):
                vis_locked = True

        min_dist_m = float(getattr(bot, "last_min_bot_dist_m", 0.0)) if bot else 0.0
        if min_dist_m <= 0.0:
            min_dist_m = self._compute_mothership_min_dist(rt, rd)

        return {
            "t": int(round(self.elapsed_s)),
            "timer_left_s": round(float(getattr(rt, "p6_stage2_timer", 0.0)), 1),
            "fps": round(float(getattr(rt, "live_fps", 60.0)), 1),
            "frame_ms": round(float(getattr(rt, "live_frame_ms", 16.6)), 2),
            "py_ms": round(float(getattr(rt, "_last_py_ms", 0.0)), 2),
            "inf_ms": round(float(getattr(inf, "last_tick_ms", 0.0)) if inf else 0.0, 2),
            "aa_ms": round(float(getattr(ad, "last_tick_ms", 0.0)) if ad else 0.0, 2),
            "player_xyz": pl_xyz,
            "player_hp": round(float(getattr(fp, "hp", 0.0)) if fp else 0.0, 1),
            "mothership_xyz": ms_xyz,
            "mothership_hp": round(float(getattr(rd, "hp", 0.0)) if rd else 0.0, 1),
            "mothership_min_bot_dist_m": round(min_dist_m, 1),
            "mothership_visually_locked": bool(vis_locked),
            "ppo_move_action": str(getattr(bot, "ppo_move_ru", getattr(bot, "state_ru", "")) if bot else ""),
            "ppo_strike_action": str(getattr(bot, "ppo_strike_ru", "") if bot else ""),
            "ppo_value": round(float(getattr(bot, "ppo_value", 0.0)) if bot else 0.0, 3),
            "flares_active": len(getattr(ad, "active_flares", [])) if ad else 0,
            "tracers_active": len(getattr(ad, "active_tracers", [])) if ad else 0,
            "fpv_in_air": len(getattr(fpv, "drones", [])) if fpv else 0,
            "arty_shells_in_air": len(getattr(arty, "active_shells", [])) if arty else 0,
            "soldiers_alive": int(live["soldiers_alive"]),
            "aa_alive": int(live["aa_alive"]),
            "destroyed_pct": destr_pct,
        }

    def _build_five_min_snapshot(self, rt) -> dict:
        live = self._count_live_garrison(rt)
        sol_tot = max(1, int(self.initial_garrison.get("soldiers_total", 72)))
        aa_tot = max(1, int(self.initial_garrison.get("aa_total", 38)))
        act_tot = max(1, int(self.initial_garrison.get("active_combat_total", 110)))

        sol_k = max(0, sol_tot - live["soldiers_alive"])
        aa_k = max(0, aa_tot - live["aa_alive"])
        act_k = sol_k + aa_k
        pct_act = round(100.0 * float(act_k) / float(act_tot), 1)
        fps_list = [float(r["fps"]) for r in self.per_second if r.get("t", 0) <= 305]
        avg_fps = round(sum(fps_list) / len(fps_list), 1) if fps_list else round(float(getattr(rt, "live_fps", 0.0)), 1)
        return {
            "elapsed_s": round(self.elapsed_s, 1),
            "soldiers_killed": sol_k,
            "soldiers_killed_pct": round(100.0 * float(sol_k) / float(sol_tot), 1),
            "aa_destroyed": aa_k,
            "aa_destroyed_pct": round(100.0 * float(aa_k) / float(aa_tot), 1),
            "active_garrison_destroyed": act_k,
            "active_garrison_destroyed_pct": pct_act,
            "target_80pct_met": bool(pct_act >= 80.0),
            "avg_fps": avg_fps,
        }

    def build_report(self, rt) -> dict:
        fp = getattr(rt, "fps_player", None)
        rd = getattr(fp, "recon_drone", None) if fp else None
        bot = getattr(rd, "bot_ai", None) if rd else None
        arty = getattr(rd, "arty", None) if rd else None
        fpv = getattr(rd, "fpv", None) if rd else None
        ad = getattr(rt, "air_defense", None)
        inf = getattr(rt, "infantry", None)
        ab = getattr(rt, "arch_breach", None)
        kf = getattr(rt, "kill_feed", None)

        live = self._count_live_garrison(rt)
        sol_tot = int(self.initial_garrison.get("soldiers_total", 0))
        aa_tot = int(self.initial_garrison.get("aa_total", 0))
        act_tot = max(1, int(self.initial_garrison.get("active_combat_total", 0)))
        stu_tot = int(self.initial_garrison.get("stugna_passive", 0))

        sol_k = max(0, sol_tot - live["soldiers_alive"])
        aa_k = max(0, aa_tot - live["aa_alive"])
        act_k = sol_k + aa_k
        act_pct = round(100.0 * float(act_k) / float(act_tot), 1)

        fps_vals = sorted(float(r["fps"]) for r in self.per_second) if self.per_second else [float(getattr(rt, "live_fps", 60.0))]
        frm_vals = [float(r["frame_ms"]) for r in self.per_second] if self.per_second else [float(getattr(rt, "live_frame_ms", 16.6))]
        py_vals = [float(r["py_ms"]) for r in self.per_second] if self.per_second else [0.0]
        inf_vals = [float(r["inf_ms"]) for r in self.per_second] if self.per_second else [0.0]
        aa_vals = [float(r["aa_ms"]) for r in self.per_second] if self.per_second else [0.0]
        n_s = max(1, len(fps_vals))

        five_res = self.five_min_result if self.five_min_result is not None else self._build_five_min_snapshot(rt)

        kf_hist = []
        if kf is not None:
            kf_hist = list(getattr(kf, "match_history", None) or getattr(kf, "events", []) or [])

        return {
            "meta": {
                "match_id": self.match_id,
                "started_iso": self.started_iso,
                "updated_iso": datetime.datetime.now().isoformat(timespec="seconds"),
                "duration_s": round(self.elapsed_s, 1),
                "stage2_timer_left_s": round(float(getattr(rt, "p6_stage2_timer", 0.0)), 1),
                "completed_5min": bool(self.completed_5min),
                "ppo_policy_loaded": bool(getattr(bot, "ppo_loaded", False)) if bot else False,
                "ppo_weights_path": str(getattr(bot, "ppo_weights_path", "") if bot else ""),
            },
            "initial_garrison": dict(self.initial_garrison),
            "five_min_result": five_res,
            "summary": {
                "fps_stats": {
                    "avg_fps": round(sum(fps_vals) / n_s, 1),
                    "median_fps": round(fps_vals[n_s // 2], 1),
                    "p10_fps": round(fps_vals[max(0, int(0.10 * (n_s - 1)))], 1),
                    "min_fps": round(fps_vals[0], 1),
                    "max_fps": round(fps_vals[-1], 1),
                    "avg_frame_ms": round(sum(frm_vals) / max(1, len(frm_vals)), 2),
                    "avg_py_ms": round(sum(py_vals) / max(1, len(py_vals)), 2),
                    "max_py_ms": round(max(py_vals), 2),
                    "avg_inf_ms": round(sum(inf_vals) / max(1, len(inf_vals)), 2),
                    "avg_aa_ms": round(sum(aa_vals) / max(1, len(aa_vals)), 2),
                },
                "destruction": {
                    "soldiers_alive": live["soldiers_alive"],
                    "soldiers_killed": sol_k,
                    "soldiers_killed_pct": round(100.0 * float(sol_k) / float(max(1, sol_tot)), 1),
                    "aa_alive": live["aa_alive"],
                    "aa_destroyed": aa_k,
                    "aa_destroyed_pct": round(100.0 * float(aa_k) / float(max(1, aa_tot)), 1),
                    "active_garrison_destroyed": act_k,
                    "active_garrison_destroyed_pct": act_pct,
                    "stugna_alive": live["stugna_alive"],
                    "stugna_untouched": bool(live["stugna_alive"] == stu_tot),
                },
                "mothership_ppo": {
                    "policy_mode": ("PPO" if (bot and getattr(bot, "ppo_loaded", False)) else "HEURISTIC"),
                    "times_shot_down": int(getattr(bot, "times_shot_down", 0)) if bot else 0,
                    "visual_disengagements_100m": int(getattr(ad, "visual_disengagements", 0)) if ad else 0,
                    "retreat_stealth_seconds": int(round(float(getattr(bot, "retreat_stealth_s", 0.0)))) if bot else 0,
                    "arty_salvos_called": int(getattr(bot, "arty_strikes_called", 0)) if bot else 0,
                    "arty_shells_fired": int(getattr(arty, "total_shots_fired", 0)) if arty else 0,
                    "arty_kills": int(getattr(arty, "total_kills", 0)) if arty else 0,
                    "fpv_salvos_launched": int(getattr(bot, "fpv_salvos_launched", 0)) if bot else 0,
                    "fpv_drones_launched": int(getattr(fpv, "total_launched", 0)) if fpv else 0,
                    "fpv_kills": int(getattr(fpv, "total_kills", 0)) if fpv else 0,
                    "fpv_lost_to_aa": int(getattr(fpv, "total_lost_aa", 0)) if fpv else 0,
                },
                "player": {
                    "hp": round(float(getattr(fp, "hp", 0.0)) if fp else 0.0, 1),
                    "downed_count": int(getattr(fp, "match_downed_count", 0)) if fp else 0,
                    "ak_shots_fired": int(getattr(fp, "match_shots_fired", 0)) if fp else 0,
                    "aa_hits_scored": int(getattr(fp, "match_aa_hits", 0)) if fp else 0,
                    "mothership_kills": int(getattr(fp, "match_mothership_kills", 0)) if fp else 0,
                    "fpv_shootdowns": int(getattr(fp, "match_fpv_kills", 0)) if fp else 0,
                    "flares_launched": int(getattr(fp, "match_flares_launched", 0)) if fp else 0,
                },
                "bot_air_defense": {
                    "flares_launched": int(getattr(ad, "flares_launched", 0)) if ad else 0,
                    "aa_shots_fired": int(getattr(ad, "aa_shots_fired", 0)) if ad else 0,
                    "ak_shots_fired": int(getattr(inf, "ak_shots_fired", 0)) if inf else 0,
                    "hits_on_mothership": int(getattr(ad, "aa_hits_on_recon", 0)) if ad else 0,
                    "hits_on_fpv": int(getattr(ad, "aa_hits_on_fpv", 0)) if ad else 0,
                    "six_apt_breaches": len(getattr(ab, "breached_six_apt_cells", {})) if ab else 0,
                    "drone_apt_breaches": len(getattr(ab, "breached_drone_cells", {})) if ab else 0,
                },
            },
            "kill_feed_events": kf_hist,
            "per_second": list(self.per_second),
        }

    def flush_now(self, rt, sync: bool = False) -> str:
        if not self.match_id:
            return ""
        report = self.build_report(rt)
        payload_text = json.dumps(report, ensure_ascii=False, indent=2)
        if sync:
            self._write_files_worker(
                self.last_report_path,
                self.match_report_path,
                self.reports_dir,
                payload_text,
                self.ARCHIVE_KEEP,
            )
        else:
            threading.Thread(
                target=self._write_files_worker,
                args=(
                    self.last_report_path,
                    self.match_report_path,
                    self.reports_dir,
                    payload_text,
                    self.ARCHIVE_KEEP,
                ),
                daemon=True,
            ).start()
        return self.last_report_path

    def tick(self, rt, sim_dt: float) -> None:
        if not self.match_id:
            return
        step = max(0.0, float(sim_dt))
        self.elapsed_s += step
        self.sample_acc_s += step
        self.flush_acc_s += step

        cur_timer = float(getattr(rt, "p6_stage2_timer", 0.0))
        if (not self.completed_5min) and (self.prev_timer_left > 0.0 and cur_timer <= 0.0):
            self.completed_5min = True
            self.five_min_result = self._build_five_min_snapshot(rt)
            self.flush_acc_s = self.FLUSH_PERIOD_S
        self.prev_timer_left = cur_timer

        if self.sample_acc_s >= 1.0:
            self.sample_acc_s -= 1.0
            if self.sample_acc_s > 1.0:
                self.sample_acc_s = 0.0
            self.per_second.append(self._build_second_sample(rt))

        if self.flush_acc_s >= self.FLUSH_PERIOD_S:
            self.flush_acc_s = 0.0
            self.flush_now(rt, sync=False)
