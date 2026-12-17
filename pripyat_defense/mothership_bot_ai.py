# -*- coding: utf-8 -*-
"""
Autonomous Enemy Mothership PPO AI Controller (`mothership_bot_ai.py`):
Drives `БПЛА-матка` using trained Proximal Policy Optimization (PPO) weights
(`weights/mothership_ppo_policy.json`) in pure Python 3.7 (<0.05 ms/step).

Combines:
- Dynamic standoff positioning relative to nearest live P6 defender (rolling inward as outer rings fall)
- +100 m stealth retreat (>= 795 m > 770 m visual cutoff) when flare-locked under fire or rearming
- High-density cluster SEAD D-30 artillery + 6-FPV swarm salvos (Stugna-P kept strictly untouched)
Note: Must remain Python 3.7.7 compatible (no `:=`, no `X | Y` unions).
"""

from __future__ import annotations

import json
import math
import os
import random
from typing import Dict, List, Optional, Tuple

try:
    import unreal
except ImportError:
    unreal = None


_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PPO_JSON_PATH = os.path.join(_THIS_DIR, "weights", "mothership_ppo_policy.json")

P6_CENTER_BASE_XY: Tuple[float, float] = (-8960.0, 25887.0)
PRIORITY_CLS = {
    "PLAYER_SOLDIER": 0,
    "pickup_aa": 1,
    "aa_system": 2,
    "minigun": 3,
    "soldier": 4,
}

DEFAULT_MOVE_NAMES_RU = (
    "УХОД +100м (СКРЫТ.)",
    "СТАНДОФФ 705м",
    "ДОЗОР 640м",
    "ОРБИТА ЧС",
    "ОРБИТА ПЧС",
)

DEFAULT_STRIKE_NAMES_RU = (
    "ДОРАЗВЕДКА",
    "Д-30 ПВО (SEAD)",
    "Д-30 ПЕХОТА",
    "РОЙ FPV -> ПВО",
    "РОЙ FPV -> ЗАЧИСТКА",
    "УДАР Д-30 + РОЙ FPV",
)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


class PurePythonPPOPolicy:
    """Zero-dependency pure-Python evaluator for exported PyTorch ActorCriticPPO JSON."""

    def __init__(self, json_path: str = DEFAULT_PPO_JSON_PATH) -> None:
        self.json_path = str(json_path)
        self.loaded = False
        self.obs_dim = 20
        self.layers: List[dict] = []
        self.head_move: Optional[dict] = None
        self.head_strike: Optional[dict] = None
        self.head_value: Optional[dict] = None
        self.move_names_ru = list(DEFAULT_MOVE_NAMES_RU)
        self.strike_names_ru = list(DEFAULT_STRIKE_NAMES_RU)
        self.benchmark_50ep: dict = {}
        self.reload()

    def reload(self) -> bool:
        self.loaded = False
        if not os.path.isfile(self.json_path):
            return False
        try:
            with open(self.json_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("format") != "MothershipPPO_v1":
                return False
            self.obs_dim = int(data.get("obs_dim", 20))
            self.layers = list(data.get("layers", []))
            self.head_move = data.get("head_move")
            self.head_strike = data.get("head_strike")
            self.head_value = data.get("head_value")
            if data.get("move_names_ru"):
                self.move_names_ru = list(data["move_names_ru"])
            if data.get("strike_names_ru"):
                self.strike_names_ru = list(data["strike_names_ru"])
            self.benchmark_50ep = dict(data.get("benchmark_50ep", {}))
            self.loaded = bool(self.layers and self.head_move and self.head_strike and self.head_value)
            return self.loaded
        except Exception:
            self.loaded = False
            return False

    @staticmethod
    def _linear(x: List[float], w: List[List[float]], b: List[float], act: str = "") -> List[float]:
        out: List[float] = []
        if act == "tanh":
            for row, bias in zip(w, b):
                s = bias
                for xi, wi in zip(x, row):
                    s += xi * wi
                out.append(math.tanh(s))
        else:
            for row, bias in zip(w, b):
                s = bias
                for xi, wi in zip(x, row):
                    s += xi * wi
                out.append(s)
        return out

    @staticmethod
    def _sample_or_argmax(logits: List[float], rng: random.Random, temp: float = 0.45) -> int:
        if not logits:
            return 0
        if temp <= 0.05:
            best_i = 0
            best_v = logits[0]
            for idx, v in enumerate(logits):
                if v > best_v:
                    best_v = v
                    best_i = idx
            return best_i
        mx = max(logits)
        inv_t = 1.0 / temp
        exps = [math.exp(_clamp((v - mx) * inv_t, -25.0, 0.0)) for v in logits]
        tot = sum(exps)
        if tot <= 1e-12:
            return 0
        r = rng.random() * tot
        acc = 0.0
        for idx, p in enumerate(exps):
            acc += p
            if r <= acc:
                return idx
        return len(exps) - 1

    def infer(self, obs: List[float], rng: random.Random) -> Tuple[int, int, float]:
        if not self.loaded:
            return 1, 5, 0.0
        h = list(obs)
        for lyr in self.layers:
            h = self._linear(h, lyr["w"], lyr["b"], lyr.get("act", "tanh"))
        lm = self._linear(h, self.head_move["w"], self.head_move["b"])
        ls = self._linear(h, self.head_strike["w"], self.head_strike["b"])
        val = self._linear(h, self.head_value["w"], self.head_value["b"])[0]
        am = self._sample_or_argmax(lm, rng, temp=0.35)
        as_ = self._sample_or_argmax(ls, rng, temp=0.35)
        return am, as_, float(val)


class MothershipBotAI:
    """Autonomous standoff PPO controller: gimbal LOS scan, +100m retreat stealth, and D-30 + FPV swarm strikes."""

    def __init__(self, drone_ctrl) -> None:
        self.drone = drone_ctrl
        self.rt = getattr(drone_ctrl, "rt", None)
        self.fps = getattr(drone_ctrl, "fps", None)
        self.w_sim = getattr(drone_ctrl, "w_sim", None)
        self.rng = random.Random(getattr(self.rt, "stage2_seed", None))

        self.policy = PurePythonPPOPolicy()
        self.ppo_loaded: bool = bool(self.policy.loaded)
        self.ppo_weights_path: str = self.policy.json_path

        self.sim_time: float = 0.0
        self.orbit_ang_rad: float = math.radians(90.0)
        self.orbit_radius_cm: float = 70800.0
        self.orbit_dir: float = 1.0
        self.target_agl_m: float = 142.0
        self.evade_until: float = 0.0

        self.state_ru: str = "PPO: ОХОТА"
        self.ppo_move_idx: int = 1
        self.ppo_strike_idx: int = 5
        self.ppo_move_ru: str = DEFAULT_MOVE_NAMES_RU[1]
        self.ppo_strike_ru: str = DEFAULT_STRIKE_NAMES_RU[5]
        self.ppo_value: float = 0.0
        self.ppo_timer: float = 0.0

        self.sensor_timer: float = 0.0
        self._los_cursor: int = 0
        self.locked_targets: List[dict] = []
        self.locked_by_id: Dict[str, dict] = {}
        self.player_spotted: bool = False
        self.player_spotted_until: float = 0.0

        self.next_arty_t: float = 2.0
        self.next_fpv_t: float = 4.0
        self.rearm_timer_s: float = 0.0

        self.arty_strikes_called: int = 0
        self.fpv_salvos_launched: int = 0
        self.times_shot_down: int = 0
        self._was_downed: bool = False
        self.retreat_stealth_s: float = 0.0
        self.last_min_bot_dist_m: float = 700.0
        self.last_alert_ru: str = ""
        self.last_alert_until: float = 0.0
        self._initial_active_cnt: int = 0

    def reset(self) -> None:
        self.ppo_loaded = bool(self.policy.reload())
        self.sim_time = 0.0
        self.orbit_ang_rad = math.radians(90.0)
        self.orbit_radius_cm = 70800.0
        self.orbit_dir = 1.0
        self.target_agl_m = 142.0
        self.evade_until = 0.0
        self.state_ru = "PPO: СТАРТ"
        self.ppo_move_idx = 1
        self.ppo_strike_idx = 5
        self.ppo_move_ru = self.policy.move_names_ru[1] if self.policy.move_names_ru else DEFAULT_MOVE_NAMES_RU[1]
        self.ppo_strike_ru = self.policy.strike_names_ru[5] if self.policy.strike_names_ru else DEFAULT_STRIKE_NAMES_RU[5]
        self.ppo_value = 0.0
        self.ppo_timer = 0.0
        self.sensor_timer = 0.0
        self._los_cursor = 0
        self.locked_targets = []
        self.locked_by_id = {}
        self.player_spotted = False
        self.player_spotted_until = 0.0
        self.next_arty_t = 2.0
        self.next_fpv_t = 4.0
        self.rearm_timer_s = 0.0
        self.arty_strikes_called = 0
        self.fpv_salvos_launched = 0
        self.times_shot_down = 0
        self._was_downed = False
        self.retreat_stealth_s = 0.0
        self.last_min_bot_dist_m = 700.0
        self.last_alert_ru = ""
        self.last_alert_until = 0.0
        self._initial_active_cnt = 0

    def _p6_center_xy(self) -> Tuple[float, float]:
        sx = float(getattr(self.drone, "sx", 0.0))
        sy = float(getattr(self.drone, "sy", 0.0))
        return (P6_CENTER_BASE_XY[0] + sx, P6_CENTER_BASE_XY[1] + sy)

    def _active_p6_defenders(self) -> List[dict]:
        placements = getattr(self.rt, "p6_placements", None) or []
        out = []
        for it in placements:
            if not it.get("alive", True):
                continue
            tcls = it.get("train_cls", "")
            if tcls == "stugna_p" or it.get("passive_atgm", False):
                continue
            if tcls in ("pickup_aa", "aa_system", "minigun", "soldier"):
                out.append(it)
        return out

    def _compute_nearest_bot_dist_m(self, defenders: List[dict]) -> float:
        rd = self.drone
        mx, my, mz = float(rd.x), float(rd.y), float(rd.z)
        best_d2 = 1e18
        for it in defenders:
            dx = float(it["x"]) - mx
            dy = float(it["y"]) - my
            dz = float(it["z"]) - mz
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
        return (math.sqrt(best_d2) * 0.01) if best_d2 < 1e17 else 999.9

    def _is_visually_locked(self) -> bool:
        ad = getattr(self.rt, "air_defense", None) if self.rt else None
        if ad:
            for m in getattr(ad, "mounts", []):
                tgt = m.get("target")
                if tgt and tgt.get("kind") == "RECON":
                    return True
        inf = getattr(self.rt, "infantry", None) if self.rt else None
        if inf:
            for ag in getattr(inf, "agents", []):
                tgt = ag.get("ak_target")
                if tgt and tgt.get("kind") == "RECON":
                    return True
        return False

    def _build_ppo_obs(self, defenders: List[dict], min_dist_m: float, vis_locked: bool) -> List[float]:
        rd = self.drone
        arty = getattr(rd, "arty", None)
        fpv = getattr(rd, "fpv", None)
        ad = getattr(self.rt, "air_defense", None) if self.rt else None
        t_left = float(getattr(self.rt, "p6_stage2_timer", 300.0)) if self.rt else 300.0
        if self._initial_active_cnt <= 0:
            self._initial_active_cnt = max(1, len(defenders))

        destr_frac = _clamp((self._initial_active_cnt - len(defenders)) / float(max(1, self._initial_active_cnt)), 0.0, 1.0)
        sx = float(getattr(self.drone, "sx", 0.0))
        sy = float(getattr(self.drone, "sy", 0.0))
        sim_t_ad = float(getattr(arty, "sim_time", self.sim_time)) if arty else self.sim_time

        aa_q = [0.0, 0.0, 0.0, 0.0]
        dens_q = [0.0, 0.0, 0.0, 0.0]
        for it in defenders:
            rx = float(it["x"]) - sx
            ry = float(it["y"]) - sy
            qx = 0 if rx < -9000.0 else 1
            qy = 0 if ry < 26000.0 else 1
            q_idx = qy * 2 + qx
            dens_q[q_idx] += 1.0
            if it.get("train_cls") in ("pickup_aa", "aa_system", "minigun"):
                if sim_t_ad >= float(it.get("suppressed_until", 0.0)):
                    aa_q[q_idx] += 1.0

        arty_cd = float(getattr(arty, "cooldown_t", 0.0)) if arty else 0.0
        fpv_ammo = float(getattr(fpv, "ammo", 0)) if fpv else 0.0
        fpv_air = float(len(getattr(fpv, "drones", []))) if fpv else 0.0
        fl_active = 1.0 if (ad and len(getattr(ad, "active_flares", [])) > 0) else 0.0

        return [
            _clamp(t_left / 300.0, 0.0, 1.0),
            _clamp(float(getattr(rd, "hp", 260.0)) / max(1.0, float(getattr(rd, "max_hp", 260.0))), 0.0, 1.0),
            _clamp((min_dist_m - 680.0) / 200.0, -1.5, 1.5),
            1.0 if vis_locked else 0.0,
            1.0 if float(getattr(rd, "under_fire_t", 0.0)) > 0.0 else 0.0,
            fl_active,
            math.sin(self.orbit_ang_rad),
            math.cos(self.orbit_ang_rad),
            1.0 - _clamp(arty_cd / 5.5, 0.0, 1.0),
            _clamp(fpv_ammo / 12.0, 0.0, 1.0),
            _clamp(fpv_air / 8.0, 0.0, 1.0),
            destr_frac,
            min(1.5, aa_q[0] / 12.0),
            min(1.5, aa_q[1] / 12.0),
            min(1.5, aa_q[2] / 12.0),
            min(1.5, aa_q[3] / 12.0),
            min(1.5, dens_q[0] / 32.0),
            min(1.5, dens_q[1] / 32.0),
            min(1.5, dens_q[2] / 32.0),
            min(1.5, dens_q[3] / 32.0),
        ]

    def _standoff_anchor_xy(self, defenders: List[dict], ang_rad: float) -> Tuple[float, float]:
        if not defenders:
            return self._p6_center_xy()
        ux, uy = math.cos(ang_rad), math.sin(ang_rad)
        cx = sum(float(it["x"]) for it in defenders) / float(len(defenders))
        cy = sum(float(it["y"]) for it in defenders) / float(len(defenders))
        anchor = max(defenders, key=lambda it: (float(it["x"]) - cx) * ux + (float(it["y"]) - cy) * uy)
        return float(anchor["x"]), float(anchor["y"])

    def _step_orbit_and_evasion(self, dt: float, defenders: List[dict], vis_locked: bool) -> None:
        rd = self.drone
        if (not rd.deployed) or rd.downed_respawn_t > 0.0:
            return

        cx, cy = self._p6_center_xy()
        under_fire = (float(getattr(rd, "under_fire_t", 0.0)) > 0.0) or vis_locked

        # Apply PPO movement head with physical safety reflex (+100 m stealth retreat)
        m_idx = self.ppo_move_idx
        if under_fire and float(getattr(rd, "hp", 260.0)) < 175.0:
            m_idx = 0
        if m_idx == 0:
            self.orbit_radius_cm = 80800.0
            self.target_agl_m = 148.0
            ang_speed_rad = 0.046 * self.orbit_dir
            self.state_ru = "PPO: +100м СКРЫТ."
        elif m_idx == 2:
            self.orbit_radius_cm = 63800.0
            self.target_agl_m = 136.0
            ang_speed_rad = 0.052 * self.orbit_dir
            self.state_ru = "PPO: ДОЗОР 640м"
        elif m_idx == 3:
            self.orbit_radius_cm = 70800.0
            self.target_agl_m = 142.0
            self.orbit_dir = 1.0
            ang_speed_rad = 0.072
            self.state_ru = "PPO: ОРБИТА"
        elif m_idx == 4:
            self.orbit_radius_cm = 70800.0
            self.target_agl_m = 142.0
            self.orbit_dir = -1.0
            ang_speed_rad = -0.072
            self.state_ru = "PPO: ОРБИТА"
        else:
            self.orbit_radius_cm = 70800.0
            self.target_agl_m = 142.0
            ang_speed_rad = 0.048 * self.orbit_dir
            self.state_ru = "PPO: СТАНДОФФ"

        self.orbit_ang_rad = ((self.orbit_ang_rad + ang_speed_rad * dt + math.pi) % (2.0 * math.pi)) - math.pi

        if (getattr(self, "_bot_fidx", 0) & 3) == 1 or (not hasattr(self, "_cached_anchor_xy")):
            self._cached_anchor_xy = self._standoff_anchor_xy(defenders, self.orbit_ang_rad)
        ax, ay = self._cached_anchor_xy
        des_x = ax + math.cos(self.orbit_ang_rad) * self.orbit_radius_cm
        des_y = ay + math.sin(self.orbit_ang_rad) * self.orbit_radius_cm
        gz_m = self.rt._fast_ground_z(des_x, des_y) if self.rt else float(getattr(rd, "sz", 0.0))
        des_z = gz_m + self.target_agl_m * 100.0

        dx_d, dy_d, dz_d = des_x - rd.x, des_y - rd.y, des_z - rd.z
        dist_d = math.sqrt(dx_d * dx_d + dy_d * dy_d + dz_d * dz_d)
        max_spd_cm = 3600.0 if m_idx == 0 else 2750.0  # 36 m/s retreat -> +100 m in ~2.8 s!
        step_cap = max_spd_cm * dt
        follow = min(1.0, (4.2 if m_idx == 0 else 2.6) * dt)
        vx_c = dx_d * follow
        vy_c = dy_d * follow
        vz_c = dz_d * follow
        v_len = math.sqrt(vx_c * vx_c + vy_c * vy_c + vz_c * vz_c)
        if v_len > step_cap and v_len > 1e-3:
            sc_v = step_cap / v_len
            vx_c *= sc_v
            vy_c *= sc_v
            vz_c *= sc_v
        if dist_d < 1.0:
            vx_c = vy_c = vz_c = 0.0

        rd.x += vx_c
        rd.y += vy_c
        rd.z += vz_c
        rd.vx = vx_c / max(1e-3, dt)
        rd.vy = vy_c / max(1e-3, dt)
        rd.vz = vz_c / max(1e-3, dt)

        # Aim gimbal toward highest-priority live lock (or Player / P6 centroid)
        if self.player_spotted and self.fps and (not self.fps.downed):
            gx_a, gy_a, gz_a = float(self.fps.x), float(self.fps.y), float(self.fps.z) + 110.0
        elif self.locked_targets:
            t0 = self.locked_targets[0]
            gx_a, gy_a, gz_a = float(t0["x"]), float(t0["y"]), float(t0["z"])
        else:
            gx_a, gy_a = cx, cy
            gz_a = (self.rt._fast_ground_z(cx, cy) if self.rt else 0.0) + 1200.0

        dx, dy, dz = gx_a - rd.x, gy_a - rd.y, gz_a - rd.z
        hdist = max(100.0, math.hypot(dx, dy))
        rd.yaw = math.degrees(math.atan2(dy, dx))
        rd.pitch = max(-68.0, min(-8.0, math.degrees(math.atan2(dz, hdist))))
        rd.agl_m = max(12.0, (rd.z - gz_m) * 0.01)

        roll_deg = max(-18.0, min(18.0, self.orbit_dir * (14.0 if under_fire else 6.5)))
        pitch_deg = -6.0 if m_idx == 0 else -2.5
        if (getattr(self, "_bot_fidx", 0) & 1) == 0:
            rd.sync_mothership_visuals(roll_deg=roll_deg, pitch_deg=pitch_deg, yaw_deg=rd.yaw)

    def _collect_scan_candidates(self) -> List[dict]:
        cands: List[dict] = []
        if self.fps and (not self.fps.downed) and (not self.drone.active) and (not self.fps.overview_mode):
            cands.append({
                "id": "PLAYER",
                "cls": "PLAYER_SOLDIER",
                "label": "PLAYER",
                "x": float(self.fps.x),
                "y": float(self.fps.y),
                "z": float(self.fps.z) + 115.0,
                "crouched": bool(getattr(self.fps, "crouched", False)),
                "is_player": True,
                "surface": "ground",
                "bkey": "",
            })
        placements = getattr(self.rt, "p6_placements", None) or []
        for idx, it in enumerate(placements):
            if not it.get("alive", True):
                continue
            tcls = str(it.get("train_cls", "soldier"))
            if tcls == "stugna_p" or it.get("passive_atgm", False):
                continue
            if tcls not in ("pickup_aa", "aa_system", "minigun", "soldier"):
                continue
            cands.append({
                "id": f"P6_{idx}",
                "cls": tcls,
                "label": tcls,
                "x": float(it["x"]),
                "y": float(it["y"]),
                "z": float(it["z"]) + (120.0 if tcls == "soldier" else 135.0),
                "crouched": False,
                "is_player": False,
                "surface": str(it.get("surface", "ground")),
                "bkey": str(it.get("bkey", "")),
                "item": it,
            })
        return cands

    def _build_yolo_box(self, wx: float, wy: float, wz: float, cls_nm: str) -> Optional[dict]:
        rd = self.drone
        cf, cr, cu = rd._cam_basis()
        dx, dy, dz = wx - rd.x, wy - rd.y, wz - rd.z
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        fwd_d = dx * cf[0] + dy * cf[1] + dz * cf[2]
        if fwd_d <= 500.0:
            return None
        right_d = dx * cr[0] + dy * cr[1] + dz * cr[2]
        up_d = dx * cu[0] + dy * cu[1] + dz * cu[2]
        vfov_deg, aspect = rd._current_vfov_and_aspect()
        tan_v = math.tan(math.radians(vfov_deg * 0.5))
        tan_h = tan_v * aspect
        nx = right_d / max(1.0, fwd_d * tan_h)
        ny = -up_d / max(1.0, fwd_d * tan_v)
        u = _clamp(0.5 + 0.5 * nx, 0.05, 0.95)
        v = _clamp(0.5 + 0.5 * ny, 0.05, 0.95)
        return {
            "cls": cls_nm,
            "label": cls_nm,
            "conf": 0.91,
            "u_cx": u,
            "v_cy": v,
            "u1": max(0.02, u - 0.02),
            "v1": max(0.02, v - 0.02),
            "u2": min(0.98, u + 0.02),
            "v2": min(0.98, v + 0.02),
            "world_xyz": (wx, wy, wz),
            "dist_m": round(dist * 0.01, 1),
        }

    def _scan_sensor(self, max_traces: int = 5) -> None:
        rd = self.drone
        if (not rd.deployed) or rd.downed_respawn_t > 0.0:
            return
        cands = self._collect_scan_candidates()
        if not cands:
            self.locked_targets = []
            self.locked_by_id = {}
            self.player_spotted = False
            return

        ignores = rd._get_long_ray_ignores()
        start_v = unreal.Vector(rd.x, rd.y, rd.z - 40.0) if (self.w_sim and unreal is not None) else None

        picked: List[dict] = []
        player_cand = next((c for c in cands if c["is_player"]), None)
        if player_cand is not None:
            picked.append(player_cand)
        non_pl = [c for c in cands if not c["is_player"]]
        if non_pl:
            n_np = len(non_pl)
            while len(picked) < max_traces and len(picked) < len(cands):
                c = non_pl[self._los_cursor % n_np]
                self._los_cursor = (self._los_cursor + 1) % n_np
                if c not in picked:
                    picked.append(c)
                if len(non_pl) <= len(picked) - (1 if player_cand else 0):
                    break

        for c in picked:
            dx, dy, dz = c["x"] - rd.x, c["y"] - rd.y, c["z"] - rd.z
            dist_cm = math.sqrt(dx * dx + dy * dy + dz * dz)
            max_det_cm = (56000.0 if c["crouched"] else 78000.0) if c["is_player"] else 145000.0
            if dist_cm > max_det_cm:
                continue
            blocked = False
            if self.w_sim and unreal is not None and start_v is not None:
                blk = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    start_v,
                    unreal.Vector(c["x"], c["y"], c["z"]),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                blocked = bool(blk)
                if blocked and (not c["is_player"]) and c["surface"] != "window" and len(self.locked_targets) < 5:
                    blk_sky = unreal.SystemLibrary.line_trace_single(
                        self.w_sim,
                        unreal.Vector(c["x"], c["y"], c["z"] + 45.0),
                        unreal.Vector(
                            c["x"] + (rd.x - c["x"]) * 0.16,
                            c["y"] + (rd.y - c["y"]) * 0.16,
                            c["z"] + 4600.0,
                        ),
                        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                        False,
                        ignores,
                        unreal.DrawDebugTrace.NONE,
                        True,
                    )
                    if not blk_sky:
                        blocked = False
            if not blocked:
                rec = dict(c)
                rec["seen_t"] = self.sim_time
                rec["conf"] = 0.92 if c["is_player"] else 0.89
                self.locked_by_id[c["id"]] = rec
                if c["is_player"]:
                    self.player_spotted = True
                    self.player_spotted_until = self.sim_time + 8.0

        if self.sim_time > self.player_spotted_until:
            self.player_spotted = False

        # Keep live confirmed tracks for 45 s (prune dead units immediately!)
        fresh: Dict[str, dict] = {}
        for tid, rec in self.locked_by_id.items():
            if (self.sim_time - rec["seen_t"]) > 45.0:
                continue
            if rec["is_player"]:
                if self.fps and (not self.fps.downed):
                    rec["x"], rec["y"], rec["z"] = float(self.fps.x), float(self.fps.y), float(self.fps.z) + 100.0
                    fresh[tid] = rec
            else:
                it = rec.get("item")
                if it and it.get("alive", True):
                    rec["x"], rec["y"], rec["z"] = float(it["x"]), float(it["y"]), float(it["z"]) + (120.0 if rec["cls"] == "soldier" else 135.0)
                    fresh[tid] = rec
        self.locked_by_id = fresh
        self.locked_targets = sorted(
            fresh.values(),
            key=lambda r: (PRIORITY_CLS.get(r["cls"], 5), -r["seen_t"]),
        )

    def _pick_clustered_arty_locks(self, prefer_aa: bool) -> List[dict]:
        """Selects the densest live cluster for D-30 fire mission (prioritizing unsuppressed AA in SEAD mode)."""
        pool = list(self.locked_targets)
        if not pool:
            return []
        arty = getattr(self.drone, "arty", None)
        sim_t = float(getattr(arty, "sim_time", self.sim_time)) if arty else self.sim_time

        best_anchor = pool[0]
        best_score = -1e9
        for u in pool:
            sc_tot = 0.0
            for v in pool:
                d = math.hypot(v["x"] - u["x"], v["y"] - u["y"])
                if d <= 1850.0:
                    w = 1.0 - 0.50 * (d / 1850.0)
                    if v["is_player"]:
                        w *= 1.9
                    elif v["cls"] in ("pickup_aa", "aa_system", "minigun"):
                        it_v = v.get("item")
                        unsupp = bool((not it_v) or sim_t >= float(it_v.get("suppressed_until", 0.0)))
                        w *= (3.3 if (prefer_aa and unsupp) else 2.2)
                    sc_tot += w
            if sc_tot > best_score:
                best_score = sc_tot
                best_anchor = u

        ax, ay, az = float(best_anchor["x"]), float(best_anchor["y"]), float(best_anchor["z"])
        near_cluster = [
            v for v in pool
            if math.hypot(v["x"] - ax, v["y"] - ay) <= 2600.0
        ]
        near_cluster.sort(key=lambda v: math.hypot(v["x"] - ax, v["y"] - ay))
        if len(near_cluster) < 4 and len(pool) > len(near_cluster):
            wider = [
                v for v in pool
                if 2600.0 < math.hypot(v["x"] - ax, v["y"] - ay) <= 7800.0
            ]
            wider.sort(key=lambda v: math.hypot(v["x"] - ax, v["y"] - ay))
            near_cluster = (near_cluster + wider)[:5]
        return near_cluster[:8]

    def _try_call_bot_artillery(self, prefer_aa: bool = True) -> bool:
        rd = self.drone
        arty = getattr(rd, "arty", None)
        if (arty is None) or arty.cooldown_t > 0.0 or (not self.locked_targets):
            return False

        cluster = self._pick_clustered_arty_locks(prefer_aa=prefer_aa)
        if not cluster:
            return False

        # Temporarily aim gimbal toward chosen cluster centroid so YOLO box projects near crosshair
        saved_yaw, saved_pitch, saved_zoom = float(rd.yaw), float(rd.pitch), float(rd.cur_zoom)
        cx_t = sum(float(r["x"]) for r in cluster) / float(len(cluster))
        cy_t = sum(float(r["y"]) for r in cluster) / float(len(cluster))
        cz_t = sum(float(r["z"]) for r in cluster) / float(len(cluster))
        dx_c, dy_c, dz_c = cx_t - rd.x, cy_t - rd.y, cz_t - rd.z
        rd.yaw = math.degrees(math.atan2(dy_c, dx_c))
        rd.pitch = _clamp(math.degrees(math.atan2(dz_c, max(100.0, math.hypot(dx_c, dy_c)))), -75.0, -5.0)
        rd.cur_zoom = 4.0 if len(cluster) > 2 else 8.0

        yolo_locks: List[dict] = []
        try:
            for rec in cluster:
                cls_use = "soldier" if rec["is_player"] else rec["cls"]
                box = self._build_yolo_box(rec["x"], rec["y"], rec["z"], cls_use)
                if box is not None:
                    box["world_xyz"] = (rec["x"], rec["y"], rec["z"])
                    yolo_locks.append(box)
            if not yolo_locks:
                return False
            arty.update_yolo_lock({
                "locked": True,
                "targets": yolo_locks,
                "zoom": rd.cur_zoom,
                "src": "BOT_MOTHERSHIP",
            })
            res = arty.request_fire_mission(is_enemy_bot=True)
        finally:
            rd.yaw = saved_yaw
            rd.pitch = saved_pitch
            rd.cur_zoom = saved_zoom

        if res.get("ok"):
            self.arty_strikes_called += 1
            self.next_arty_t = self.sim_time + (3.2 if int(res.get("stage", 1)) == 0 else 5.8)
            self.last_alert_ru = "⚠ БПЛА-МАТКА PPO НАВЕЛА АРТИЛЛЕРИЮ Д-30!"
            self.last_alert_until = self.sim_time + 4.5
            if self.fps:
                self.fps.set_banner(self.last_alert_ru, 2.6)
                if getattr(self.fps, "audio", None):
                    try:
                        self.fps.audio.play("recon_mark")
                    except Exception:
                        pass
            return True
        return False

    def _try_launch_bot_fpv(self, prefer_aa: bool = False, want_max: int = 6) -> bool:
        rd = self.drone
        fpv = getattr(rd, "fpv", None)
        if fpv is None or fpv.ammo <= 0 or fpv.launch_cd > 0.0 or len(fpv.drones) >= 10:
            return False
        if not self.locked_targets:
            return False

        busy_item_ids = {id(dr.get("target_item")) for dr in fpv.drones if dr.get("target_item") is not None}
        cands = [
            rec for rec in self.locked_targets
            if rec["is_player"] or (id(rec.get("item")) not in busy_item_ids)
        ]
        if not cands:
            cands = list(self.locked_targets)

        arty = getattr(rd, "arty", None)
        sim_t = float(getattr(arty, "sim_time", self.sim_time)) if arty else self.sim_time
        defenders = self._active_p6_defenders()
        unsupp_aa = [
            it for it in defenders
            if it.get("train_cls") in ("pickup_aa", "aa_system", "minigun")
            and sim_t >= float(it.get("suppressed_until", 0.0))
        ]

        def _fpv_score(rec: dict) -> float:
            cls_n = rec.get("cls", "soldier")
            s = 3.0 if rec.get("is_player") else (2.2 if cls_n in ("pickup_aa", "aa_system", "minigun") else 1.1)
            if prefer_aa and cls_n in ("pickup_aa", "aa_system", "minigun"):
                s += 2.8
            elif (not prefer_aa) and cls_n == "soldier":
                s += 1.4
            rx, ry = float(rec["x"]), float(rec["y"])
            guard = sum(1 for a in unsupp_aa if math.hypot(float(a["x"]) - rx, float(a["y"]) - ry) < 16000.0)
            return s - 0.35 * float(guard)

        cands.sort(key=_fpv_score, reverse=True)
        want_n = min(int(want_max), 10 - len(fpv.drones), fpv.ammo, len(cands))
        if want_n <= 0:
            return False
        picked = cands[:want_n]
        if not hasattr(fpv, "launch_bot_salvo"):
            return False
        res = fpv.launch_bot_salvo(picked)
        if res.get("ok"):
            self.fpv_salvos_launched += 1
            self.next_fpv_t = self.sim_time + 3.8
            self.last_alert_ru = f"⚠ МАТКА PPO ЗАПУСТИЛА РОЙ {res.get('launched_count', 1)} FPV!"
            self.last_alert_until = self.sim_time + 4.5
            if self.fps:
                self.fps.set_banner(self.last_alert_ru, 2.6)
                if getattr(self.fps, "audio", None):
                    try:
                        self.fps.audio.play("fpv_arm_beep")
                    except Exception:
                        pass
            return True
        return False

    def force_attack_cycle(self, include_player: bool = True) -> dict:
        self._scan_sensor(max_traces=6)
        if include_player and self.fps and (not self.fps.downed):
            rec_p = {
                "id": "PLAYER",
                "cls": "PLAYER_SOLDIER",
                "label": "PLAYER",
                "x": float(self.fps.x),
                "y": float(self.fps.y),
                "z": float(self.fps.z) + 100.0,
                "is_player": True,
                "surface": "ground",
                "bkey": "",
                "seen_t": self.sim_time,
                "conf": 0.94,
            }
            self.locked_by_id["PLAYER"] = rec_p
            self.player_spotted = True
            self.player_spotted_until = self.sim_time + 8.0
            self.locked_targets = [rec_p] + [t for t in self.locked_targets if not t["is_player"]]
        arty_ok = self._try_call_bot_artillery(prefer_aa=True)
        fpv_ok = self._try_launch_bot_fpv(prefer_aa=True, want_max=5)
        return {"arty_ok": arty_ok, "fpv_ok": fpv_ok, "locks": len(self.locked_targets)}

    def tick(self, dt: float) -> None:
        rd = self.drone
        downed_now = bool(rd.downed_respawn_t > 0.0)
        if downed_now and (not self._was_downed):
            self.times_shot_down += 1
        self._was_downed = downed_now

        if (not rd.deployed) or downed_now:
            if downed_now:
                self.state_ru = f"ВОССТАНОВЛЕНИЕ {rd.downed_respawn_t:.0f}с"
            return

        dt = min(0.05, max(0.001, float(dt)))
        self.sim_time += dt
        self._bot_fidx = (getattr(self, "_bot_fidx", 0) + 1) & 0xFFFF

        if (self._bot_fidx & 3) == 1 or (not hasattr(self, "_cached_defenders")):
            self._cached_defenders = self._active_p6_defenders()
            self._cached_min_dist_m = self._compute_nearest_bot_dist_m(self._cached_defenders)
            self._cached_vis_locked = self._is_visually_locked()
        defenders = self._cached_defenders
        min_dist_m = self._cached_min_dist_m
        self.last_min_bot_dist_m = min_dist_m
        vis_locked = self._cached_vis_locked
        if min_dist_m >= 770.0:
            self.retreat_stealth_s += dt

        fpv = getattr(rd, "fpv", None)
        if fpv is not None:
            fpv.reload_speed_mul = 2.2 if min_dist_m >= 770.0 else 1.0

        # Run PPO decision step every 1.0 s
        self.ppo_timer += dt
        if self.ppo_timer >= 1.0 or (not self.locked_targets and self.sim_time < 0.2):
            self.ppo_timer = 0.0
            if self.ppo_loaded:
                obs = self._build_ppo_obs(defenders, min_dist_m, vis_locked)
                am, as_, val = self.policy.infer(obs, self.rng)
                self.ppo_move_idx = int(am)
                self.ppo_strike_idx = int(as_)
                self.ppo_value = float(val)
                if 0 <= am < len(self.policy.move_names_ru):
                    self.ppo_move_ru = self.policy.move_names_ru[am]
                if 0 <= as_ < len(self.policy.strike_names_ru):
                    self.ppo_strike_ru = self.policy.strike_names_ru[as_]

        self._step_orbit_and_evasion(dt, defenders, vis_locked)

        self.sensor_timer += dt
        scan_iv = 0.32 if len(self.locked_targets) >= 8 else 0.20
        if self.sensor_timer >= scan_iv:
            self.sensor_timer = 0.0
            self._scan_sensor(max_traces=(2 if len(self.locked_targets) >= 8 else 4))

        if self.locked_targets:
            # Execute PPO strike decisions while respecting physical cooldowns
            if self.ppo_strike_idx in (1, 2, 5) and self.sim_time >= self.next_arty_t:
                self._try_call_bot_artillery(prefer_aa=(self.ppo_strike_idx in (1, 5)))
            elif self.sim_time >= self.next_arty_t + 3.0:
                # Never leave D-30 battery completely idle if locks exist
                self._try_call_bot_artillery(prefer_aa=True)

            if self.ppo_strike_idx in (3, 4, 5) and self.sim_time >= self.next_fpv_t:
                self._try_launch_bot_fpv(prefer_aa=(self.ppo_strike_idx == 3), want_max=(5 if self.ppo_strike_idx in (3, 5) else 6))
            elif fpv and fpv.ammo >= 8 and self.sim_time >= self.next_fpv_t + 4.0:
                self._try_launch_bot_fpv(prefer_aa=False, want_max=5)

    def hud_dict(self) -> dict:
        rd = self.drone
        dist_pl_m = 0.0
        if self.fps:
            dist_pl_m = math.sqrt(
                (rd.x - self.fps.x) ** 2 + (rd.y - self.fps.y) ** 2 + (rd.z - self.fps.z) ** 2
            ) * 0.01
        arty = getattr(rd, "arty", None)
        fpv = getattr(rd, "fpv", None)
        incoming_arty = bool(arty and any(sh.get("is_enemy_bot") for sh in getattr(arty, "active_shells", [])))
        fpv_air = len(fpv.drones) if fpv else 0
        alert = self.last_alert_ru if (self.sim_time <= self.last_alert_until) else ""

        defenders_alive = len(self._active_p6_defenders())
        init_cnt = max(1, self._initial_active_cnt or defenders_alive or 110)
        destr_pct = round(100.0 * max(0, init_cnt - defenders_alive) / float(init_cnt), 1)
        return {
            "enabled": bool(getattr(rd, "bot_enabled", False)),
            "deployed": bool(rd.deployed),
            "policy_mode": ("PPO" if self.ppo_loaded else "HEURISTIC"),
            "state_ru": self.state_ru,
            "ppo_move_ru": self.ppo_move_ru,
            "ppo_strike_ru": self.ppo_strike_ru,
            "ppo_value": round(self.ppo_value, 2),
            "hp": round(float(getattr(rd, "hp", 0.0)), 1),
            "max_hp": round(float(getattr(rd, "max_hp", 260.0)), 1),
            "downed_s": round(float(getattr(rd, "downed_respawn_t", 0.0)), 1),
            "dist_m": round(dist_pl_m, 1),
            "min_bot_dist_m": round(self.last_min_bot_dist_m, 1),
            "stealth_out_of_sight": bool(self.last_min_bot_dist_m >= 770.0),
            "garrison_destr_pct": destr_pct,
            "agl_m": round(float(getattr(rd, "agl_m", 0.0)), 1),
            "fpv_ammo": int(fpv.ammo) if fpv else 0,
            "fpv_air": int(fpv_air),
            "incoming_arty": incoming_arty,
            "player_spotted": bool(self.player_spotted),
            "arty_calls": int(self.arty_strikes_called),
            "fpv_salvos": int(self.fpv_salvos_launched),
            "alert_ru": alert,
        }
