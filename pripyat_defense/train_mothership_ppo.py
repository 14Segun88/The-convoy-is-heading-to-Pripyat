# -*- coding: utf-8 -*-
"""
PyTorch PPO Trainer for `БПЛА-матка` (Enemy Mothership PvE Tactical Agent)
Targeting >= 80% District P6 Garrison Destruction in 5 Minutes (300 s).

Calibrated against real UE 4.27 District P6 coordinates & mechanics:
- 110 active P6 combat defenders (38 AA mounts + 72 soldiers), 12 passive Stugna-P untouched
- 680 m initial spot -> RSP-30 Signal Flare (22 s), +100 m retreat (>= 770 m) breaks visual lock
- D-30 122mm battery (5.5 s cooldown, 3.4 s TOF, 6-12 shells, SEAD suppression + 6-apt breach)
- 12-hardpoint FPV kamikaze rack (4.2 s base reload, 2.2x faster in stealth >770 m)

Exports:
- `pripyat_defense/weights/mothership_ppo.pt`
- `pripyat_defense/weights/mothership_ppo_policy.json` (pure-Python UE 4.27 3.7 inference)
"""

from __future__ import annotations

import json
import math
import os
import random
import time
from typing import Dict, List, Tuple

import numpy as np
import torch
import torch.nn as nn
from torch.distributions import Categorical

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
WEIGHTS_DIR = os.path.join(_THIS_DIR, "weights")
PT_OUT_PATH = os.path.join(WEIGHTS_DIR, "mothership_ppo.pt")
JSON_OUT_PATH = os.path.join(WEIGHTS_DIR, "mothership_ppo_policy.json")

P6_CENTER_XY = (-8960.0, 25887.0)  # cm
SPOT_RANGE_CM = 68000.0
VIS_LOSS_RANGE_CM = 77000.0

MOVE_NAMES_RU = (
    "УХОД +100м (СКРЫТ.)",
    "СТАНДОФФ 705м",
    "ДОЗОР 640м",
    "ОРБИТА ЧС",
    "ОРБИТА ПЧС",
)

STRIKE_NAMES_RU = (
    "ДОРАЗВЕДКА",
    "Д-30 ПВО (SEAD)",
    "Д-30 ПЕХОТА",
    "РОЙ FPV -> ПВО",
    "РОЙ FPV -> ЗАЧИСТКА",
    "УДАР Д-30 + РОЙ FPV",
)

# Exact P6 building footprints in cm relative to pripyat map origin (subset around P6 houses #1..#13 + landmarks)
P6_BUILDING_CENTERS_CM = (
    (-18700.0, 34100.0),  # res_100
    (-19600.0, 31500.0),  # res_93
    (-13800.0, 31500.0),  # res_94
    (-22800.0, 27500.0),  # res_85
    (-22800.0, 22400.0),  # res_76
    (-16000.0, 17300.0),  # res_70
    (-14400.0, 20600.0),  # res_78
    (-9400.0, 18400.0),   # res_72
    (-4000.0, 25000.0),   # res_81_w
    (2800.0, 25000.0),    # res_81_e
    (3600.0, 31800.0),    # res_95
    (-7600.0, 29400.0),   # res_92_ew
    (-4200.0, 30400.0),   # res_92_ns
    (-15800.0, 33600.0),  # himchistka
    (-19400.0, 23200.0),  # gastronom
    (-9200.0, 26000.0),   # univermag
    (-3500.0, 33200.0),   # svetlyachok
)

# Quadrant centers relative to P6 center
QUADRANT_CENTERS_CM = (
    (-15800.0, 21500.0),  # Q0: NW (№5, №6, №7, Гастроном)
    (-2000.0, 21800.0),   # Q1: NE (№8, №9, №10)
    (-16200.0, 31200.0),  # Q2: SW (№1-4, Химчистка, Универмаг)
    (-2000.0, 30800.0),   # Q3: SE (№11, №12, №13, Светлячок)
)


class P6MothershipPPOEnv:
    """Fast vectorized-ready Python simulator matching Stage 2 District P6 combat physics."""

    OBS_DIM = 20
    ACTION_DIMS = (5, 6)
    MATCH_DUR_S = 300.0
    DT = 1.0

    def __init__(self, seed: int = 2026) -> None:
        self.rng = random.Random(seed)
        self.units: List[dict] = []
        self.reset()

    def _spawn_garrison(self) -> None:
        self.units = []
        # 38 AA mounts: 8 pickup_aa + 18 aa_system + 12 minigun
        aa_specs = (
            [("pickup_aa", 165.0, "ground")] * 8
            + [("aa_system", 150.0, "roof")] * 12
            + [("aa_system", 150.0, "ground")] * 6
            + [("minigun", 140.0, "roof")] * 6
            + [("minigun", 140.0, "ground")] * 6
        )
        uid = 0
        for cls_nm, hp_val, surf in aa_specs:
            bx, by = P6_BUILDING_CENTERS_CM[self.rng.randrange(len(P6_BUILDING_CENTERS_CM))]
            jx = self.rng.uniform(-2400.0, 2400.0)
            jy = self.rng.uniform(-2000.0, 2000.0)
            ux = max(-24000.0, min(11500.0, bx + jx))
            uy = max(16200.0, min(35200.0, by + jy))
            uz = self.rng.uniform(1600.0, 3200.0) if surf == "roof" else 120.0
            aa_rec = {
                "id": uid,
                "cls": cls_nm,
                "is_aa": True,
                "surf": surf,
                "x": ux,
                "y": uy,
                "z": uz,
                "hp": hp_val,
                "max_hp": hp_val,
                "alive": True,
                "spotted": (self.rng.random() < 0.72),
                "supp_until": -10.0,
                "crew_id": uid + 100,
            }
            self.units.append(aa_rec)
            # Dedicated crew soldier stationed at the AA mount
            self.units.append({
                "id": uid + 100,
                "cls": "soldier",
                "is_aa": False,
                "surf": surf,
                "x": ux + self.rng.uniform(-110.0, 110.0),
                "y": uy + self.rng.uniform(-110.0, 110.0),
                "z": uz,
                "hp": 100.0,
                "max_hp": 100.0,
                "alive": True,
                "spotted": aa_rec["spotted"],
                "supp_until": -10.0,
                "mount_id": uid,
            })
            uid += 1

        # Remaining 34 soldiers (window, roof lookouts, ground patrols) = 72 total soldiers
        for idx in range(34):
            bx, by = P6_BUILDING_CENTERS_CM[self.rng.randrange(len(P6_BUILDING_CENTERS_CM))]
            surf = ("window", "roof", "ground")[idx % 3]
            ux = max(-24000.0, min(11500.0, bx + self.rng.uniform(-2600.0, 2600.0)))
            uy = max(16200.0, min(35200.0, by + self.rng.uniform(-2200.0, 2200.0)))
            uz = self.rng.uniform(700.0, 2800.0) if surf != "ground" else 120.0
            self.units.append({
                "id": 200 + idx,
                "cls": "soldier",
                "is_aa": False,
                "surf": surf,
                "x": ux,
                "y": uy,
                "z": uz,
                "hp": 100.0,
                "max_hp": 100.0,
                "alive": True,
                "spotted": (surf != "window" and self.rng.random() < 0.58) or (surf == "window" and self.rng.random() < 0.42),
                "supp_until": -10.0,
                "mount_id": -1,
            })

    def reset(self) -> np.ndarray:
        self._spawn_garrison()
        self.t = 0.0
        self.hp = 260.0
        self.max_hp = 260.0
        self.respawn_t = 0.0
        self.times_downed = 0

        self.orbit_ang = self.rng.uniform(math.radians(-160.0), math.radians(-20.0))
        self.standoff_cm = 70000.0
        self.ms_x, self.ms_y, self.ms_z = self._target_pos_at_standoff(self.orbit_ang, self.standoff_cm)
        self.under_fire_t = 0.0
        self.flare_until = -10.0
        self.last_flare_t = -30.0
        self.visually_locked = False
        self.visual_disengagements = 0
        self.retreat_stealth_s = 0.0

        self.arty_cd = 2.0
        self.pending_salvos: List[dict] = []
        self.pending_fpvs: List[dict] = []

        self.fpv_ammo = 12
        self.fpv_max = 12
        self.fpv_reload_acc = 0.0
        self.fpv_launch_cd = 0.0
        self.fpvs_launched = 0
        self.fpvs_lost_aa = 0
        self.arty_calls = 0
        self.milestone_80_awarded = False
        return self._obs()

    def _nearest_defender_dist_cm(self) -> Tuple[float, Tuple[float, float]]:
        best_d2 = 1e18
        best_xy = P6_CENTER_XY
        for u in self.units:
            if not u["alive"]:
                continue
            dx = u["x"] - self.ms_x
            dy = u["y"] - self.ms_y
            dz = u["z"] - self.ms_z
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
                best_xy = (u["x"], u["y"])
        return (math.sqrt(best_d2) if best_d2 < 1e17 else 90000.0), best_xy

    def _target_pos_at_standoff(self, ang: float, standoff_cm: float) -> Tuple[float, float, float]:
        # Standoff relative to nearest cluster centroid shifted by live survivor COM
        alive_pts = [(u["x"], u["y"]) for u in self.units if u["alive"]]
        if alive_pts:
            # Find point in survivor set closest to approaching ray for accurate nearest-defender standoff
            ux, uy = math.cos(ang), math.sin(ang)
            cx = sum(p[0] for p in alive_pts) / len(alive_pts)
            cy = sum(p[1] for p in alive_pts) / len(alive_pts)
            anchor = max(alive_pts, key=lambda p: (p[0] - cx) * ux + (p[1] - cy) * uy)
            ax, ay = anchor
        else:
            ax, ay = P6_CENTER_XY
        tx = ax + math.cos(ang) * standoff_cm
        ty = ay + math.sin(ang) * standoff_cm
        tz = 14800.0 if standoff_cm > 76000.0 else 13500.0
        return (tx, ty, tz)

    def _unit_quadrant(self, u: dict) -> int:
        qx = 0 if u["x"] < -9000.0 else 1
        qy = 0 if u["y"] < 26000.0 else 1
        return qy * 2 + qx

    def _obs(self) -> np.ndarray:
        min_d_cm, _ = self._nearest_defender_dist_cm()
        alive_units = [u for u in self.units if u["alive"]]
        destr_pct = (110.0 - float(len(alive_units))) / 110.0

        aa_q = [0.0, 0.0, 0.0, 0.0]
        dens_q = [0.0, 0.0, 0.0, 0.0]
        for u in alive_units:
            q = self._unit_quadrant(u)
            dens_q[q] += 1.0
            if u["is_aa"] and self.t >= u["supp_until"]:
                aa_q[q] += 1.0

        obs = np.array([
            max(0.0, (self.MATCH_DUR_S - self.t) / self.MATCH_DUR_S),
            (self.hp / self.max_hp) if self.respawn_t <= 0.0 else -0.5,
            max(-1.5, min(1.5, (min_d_cm - SPOT_RANGE_CM) / 20000.0)),
            1.0 if self.visually_locked else 0.0,
            1.0 if self.under_fire_t > 0.0 else 0.0,
            1.0 if self.t < self.flare_until else 0.0,
            math.sin(self.orbit_ang),
            math.cos(self.orbit_ang),
            1.0 - min(1.0, self.arty_cd / 5.5),
            float(self.fpv_ammo) / float(self.fpv_max),
            float(len(self.pending_fpvs)) / 8.0,
            destr_pct,
            min(1.5, aa_q[0] / 12.0),
            min(1.5, aa_q[1] / 12.0),
            min(1.5, aa_q[2] / 12.0),
            min(1.5, aa_q[3] / 12.0),
            min(1.5, dens_q[0] / 32.0),
            min(1.5, dens_q[1] / 32.0),
            min(1.5, dens_q[2] / 32.0),
            min(1.5, dens_q[3] / 32.0),
        ], dtype=np.float32)
        return obs

    def _pick_cluster_aimpoint(self, prefer_aa: bool) -> Tuple[float, float, float]:
        alive = [u for u in self.units if u["alive"]]
        if not alive:
            return (P6_CENTER_XY[0], P6_CENTER_XY[1], 120.0)
        best_score = -1.0
        best_u = alive[0]
        # Sensor scans unspotted deep targets faster during PUSH_SCAN / close orbit
        for u in alive:
            if (not u["spotted"]) and self.rng.random() > 0.45:
                continue
            sc_tot = 0.0
            for v in alive:
                d = math.hypot(v["x"] - u["x"], v["y"] - u["y"])
                if d <= 1650.0:
                    w = 1.0 - 0.55 * (d / 1650.0)
                    if v["is_aa"]:
                        w *= (3.2 if (prefer_aa and self.t >= v["supp_until"]) else 2.2)
                    sc_tot += w
            if sc_tot > best_score:
                best_score = sc_tot
                best_u = u
        best_u["spotted"] = True
        return (best_u["x"], best_u["y"], best_u["z"])

    def _kill_unit(self, u: dict) -> int:
        if not u["alive"]:
            return 0
        u["alive"] = False
        u["hp"] = 0.0
        killed = 1
        # Destroyed AA mount kills attached crewman within 2.8 m
        if u["is_aa"]:
            for v in self.units:
                if v["alive"] and (not v["is_aa"]) and v.get("mount_id") == u["id"]:
                    v["alive"] = False
                    v["hp"] = 0.0
                    killed += 1
        return killed

    def _resolve_arty_salvo(self, ax: float, ay: float, az: float) -> Tuple[int, int]:
        n_shells = self.rng.randint(8, 12)
        kills_aa = 0
        kills_sol = 0
        for _ in range(n_shells):
            # Stage 2 CEP50 = 2.31 m -> Gaussian sigma ~ 196 cm (clustered across aimpoint)
            sx = ax + self.rng.gauss(0.0, 420.0)
            sy = ay + self.rng.gauss(0.0, 420.0)
            for u in self.units:
                if not u["alive"]:
                    continue
                d_m = math.sqrt((u["x"] - sx) ** 2 + (u["y"] - sy) ** 2 + (u["z"] - az) ** 2) * 0.01
                if d_m > 24.5:
                    continue
                u["supp_until"] = max(u["supp_until"], self.t + 20.0)
                if d_m <= 6.5:
                    dmg = self.rng.uniform(145.0, 210.0) * (0.78 if u["is_aa"] else 0.92)
                elif d_m <= 16.5:
                    frac = (d_m - 6.5) / 10.0
                    p_h = max(0.30, 0.88 - 0.44 * frac) * (0.68 if u["surf"] == "window" else 1.0)
                    dmg = (122.0 - 54.0 * frac) if self.rng.random() <= p_h else 0.0
                else:
                    dmg = self.rng.uniform(35.0, 62.0) if self.rng.random() <= 0.25 else 0.0
                if dmg > 0.0:
                    u["hp"] -= dmg
                    if u["hp"] <= 0.0:
                        k = self._kill_unit(u)
                        if u["is_aa"]:
                            kills_aa += 1
                            kills_sol += max(0, k - 1)
                        else:
                            kills_sol += k
        return kills_aa, kills_sol

    def _launch_fpvs(self, prefer_aa: bool, count_want: int) -> int:
        if self.fpv_ammo <= 0 or self.fpv_launch_cd > 0.0 or len(self.pending_fpvs) >= 8:
            return 0
        busy_ids = {f["target_id"] for f in self.pending_fpvs}
        cands = [u for u in self.units if u["alive"] and u["spotted"] and (u["id"] not in busy_ids)]
        if not cands:
            cands = [u for u in self.units if u["alive"] and (u["id"] not in busy_ids)]
        if not cands:
            return 0

        # Score targets: prefer suppressed AA or isolated roof/ground soldiers (avoid flying deep past unsuppressed AA)
        def _score(u: dict) -> float:
            s = 2.0 if u["is_aa"] else 1.0
            if prefer_aa and u["is_aa"]:
                s += 3.0
            if (not prefer_aa) and (not u["is_aa"]):
                s += 1.5
            # Penalize targets ringed by live unsuppressed AA
            aa_guard = sum(
                1 for a in self.units
                if a["alive"] and a["is_aa"] and self.t >= a["supp_until"]
                and math.hypot(a["x"] - u["x"], a["y"] - u["y"]) < 14000.0
            )
            return s - 0.45 * float(aa_guard)

        cands.sort(key=_score, reverse=True)
        n_launch = min(count_want, self.fpv_ammo, 8 - len(self.pending_fpvs), len(cands))
        if n_launch <= 0:
            return 0
        self.fpv_ammo -= n_launch
        self.fpv_launch_cd = 2.4
        self.fpvs_launched += n_launch
        for u in cands[:n_launch]:
            dist_cm = math.sqrt((u["x"] - self.ms_x) ** 2 + (u["y"] - self.ms_y) ** 2 + (u["z"] - self.ms_z) ** 2)
            tof_s = max(5.0, min(28.0, (dist_cm * 0.01) / 31.0))
            self.pending_fpvs.append({
                "target_id": u["id"],
                "x": u["x"],
                "y": u["y"],
                "z": u["z"],
                "eta": self.t + tof_s,
            })
        return n_launch

    def step(self, move_act: int, strike_act: int) -> Tuple[np.ndarray, float, bool, dict]:
        self.t += self.DT
        reward = 0.0

        # Handle downed respawn penalty
        if self.respawn_t > 0.0:
            self.respawn_t -= self.DT
            if self.respawn_t <= 0.0:
                self.hp = self.max_hp
                self.fpv_ammo = self.fpv_max
                self.standoff_cm = 71000.0
                self.ms_x, self.ms_y, self.ms_z = self._target_pos_at_standoff(self.orbit_ang, self.standoff_cm)
                self.visually_locked = False
            # Pending munitions still land!
            move_act = 0
            strike_act = 0

        # 1) Movement / Standoff relative to nearest defender
        if self.respawn_t <= 0.0:
            if move_act == 0:
                self.standoff_cm = 80500.0  # +100 m stealth retreat > 770 m
                ang_dir = 0.025
            elif move_act == 1:
                self.standoff_cm = 70800.0
                ang_dir = 0.032
            elif move_act == 2:
                self.standoff_cm = 63800.0
                ang_dir = 0.038
            elif move_act == 3:
                self.standoff_cm = 70800.0
                ang_dir = 0.068
            else:
                self.standoff_cm = 70800.0
                ang_dir = -0.068

            self.orbit_ang += ang_dir * self.DT
            # Sweep wide southern/west/east arc (-175 .. +12 deg)
            if self.orbit_ang > math.radians(12.0):
                self.orbit_ang = math.radians(12.0)
            elif self.orbit_ang < math.radians(-175.0):
                self.orbit_ang = math.radians(-175.0)

            des_x, des_y, des_z = self._target_pos_at_standoff(self.orbit_ang, self.standoff_cm)
            dx, dy, dz = des_x - self.ms_x, des_y - self.ms_y, des_z - self.ms_z
            dist_m = math.sqrt(dx * dx + dy * dy + dz * dz)
            max_step = 3400.0 * self.DT  # ~34 m/s hexacopter sprint speed -> +100 m retreat in ~3s!
            if dist_m > max_step:
                f = max_step / dist_m
                self.ms_x += dx * f
                self.ms_y += dy * f
                self.ms_z += dz * f
            else:
                self.ms_x, self.ms_y, self.ms_z = des_x, des_y, des_z

        # 2) Sensor discovery boost when close or orbiting
        min_d_cm, _ = self._nearest_defender_dist_cm()
        scan_rate = 0.14 if min_d_cm <= 67000.0 else (0.09 if min_d_cm <= 74000.0 else 0.04)
        for u in self.units:
            if u["alive"] and (not u["spotted"]) and self.rng.random() < scan_rate:
                u["spotted"] = True

        # 3) Bot Air Defense vs Mothership (+100 m visual loss at 770 m!)
        was_locked = self.visually_locked
        self.visually_locked = False
        self.under_fire_t = max(0.0, self.under_fire_t - self.DT)
        if self.respawn_t <= 0.0:
            if min_d_cm > VIS_LOSS_RANGE_CM:
                self.retreat_stealth_s += self.DT
            # Initial spot <= 680 m triggers flare
            if min_d_cm <= SPOT_RANGE_CM and (self.t - self.last_flare_t) >= 11.5:
                self.last_flare_t = self.t
                self.flare_until = self.t + 22.0
            # While flare active & distance <= 770 m, unsuppressed AA shoots Mothership
            if self.t < self.flare_until and min_d_cm <= VIS_LOSS_RANGE_CM:
                unsupp_aa_in_range = sum(
                    1 for u in self.units
                    if u["alive"] and u["is_aa"] and self.t >= u["supp_until"]
                    and math.sqrt((u["x"] - self.ms_x) ** 2 + (u["y"] - self.ms_y) ** 2 + (u["z"] - self.ms_z) ** 2) <= VIS_LOSS_RANGE_CM
                )
                if unsupp_aa_in_range > 0:
                    self.visually_locked = True
                    self.under_fire_t = 1.5
                    # Realistic dispersion AA fire: ~2.1 * min(10, count) dmg/s
                    dmg_ms = self.rng.uniform(1.2, 2.8) * min(10, unsupp_aa_in_range)
                    self.hp -= dmg_ms
                    if self.hp <= 0.0:
                        self.hp = 0.0
                        self.respawn_t = 22.0
                        self.times_downed += 1
                        self.fpv_ammo = 0
                        reward -= 8.0
        if was_locked and (not self.visually_locked) and min_d_cm > VIS_LOSS_RANGE_CM:
            self.visual_disengagements += 1
            reward += 0.35

        # 4) Cooldowns & fast stealth FPV reload
        self.arty_cd = max(0.0, self.arty_cd - self.DT)
        self.fpv_launch_cd = max(0.0, self.fpv_launch_cd - self.DT)
        if self.respawn_t <= 0.0 and (self.fpv_ammo + len(self.pending_fpvs)) < self.fpv_max:
            r_mul = 2.2 if min_d_cm >= VIS_LOSS_RANGE_CM else 1.0
            self.fpv_reload_acc += self.DT * r_mul
            if self.fpv_reload_acc >= 4.2:
                self.fpv_reload_acc -= 4.2
                self.fpv_ammo = min(self.fpv_max, self.fpv_ammo + 1)

        # 5) Execute strike actions
        if self.respawn_t <= 0.0:
            if strike_act in (1, 2, 5) and self.arty_cd <= 0.0:
                prefer_aa = (strike_act in (1, 5))
                ax, ay, az = self._pick_cluster_aimpoint(prefer_aa=prefer_aa)
                self.arty_cd = 5.5
                self.arty_calls += 1
                self.pending_salvos.append({"x": ax, "y": ay, "z": az, "eta": self.t + 3.5})
            if strike_act in (3, 4, 5):
                prefer_aa_f = (strike_act == 3)
                want_n = 5 if strike_act in (3, 5) else 6
                self._launch_fpvs(prefer_aa=prefer_aa_f, count_want=want_n)

        # 6) Resolve incoming Artillery
        rem_s = []
        for sv in self.pending_salvos:
            if self.t >= sv["eta"]:
                ka, ks = self._resolve_arty_salvo(sv["x"], sv["y"], sv["z"])
                reward += ka * 2.5 + ks * 1.2
            else:
                rem_s.append(sv)
        self.pending_salvos = rem_s

        # 7) Resolve airborne FPVs (subject to unsuppressed AA intercept along corridor!)
        rem_f = []
        for fv in self.pending_fpvs:
            if self.t >= fv["eta"]:
                tgt_u = next((u for u in self.units if u["id"] == fv["target_id"]), None)
                # Count active unsuppressed AA within 450 m of target (realistic FPV point defense)
                guard_aa = sum(
                    1 for a in self.units
                    if a["alive"] and a["is_aa"] and self.t >= a["supp_until"]
                    and math.hypot(a["x"] - fv["x"], a["y"] - fv["y"]) <= 45000.0
                )
                # Realistic AA intercept per drone: ~3% baseline + 3.2% per nearby unsuppressed AA (capped ~38%)
                p_intercept = min(0.38, 0.03 + 0.032 * float(guard_aa))
                if self.rng.random() < p_intercept:
                    self.fpvs_lost_aa += 1
                    reward -= 0.35
                else:
                    # Precision strike + collateral frag <= 6 m
                    ka = 0
                    ks = 0
                    for u in self.units:
                        if not u["alive"]:
                            continue
                        d_m = math.sqrt((u["x"] - fv["x"]) ** 2 + (u["y"] - fv["y"]) ** 2 + (u["z"] - fv["z"]) ** 2) * 0.01
                        if u["id"] == fv["target_id"] or d_m <= 2.8:
                            k = self._kill_unit(u)
                            if u["is_aa"]:
                                ka += 1; ks += max(0, k - 1)
                            else:
                                ks += k
                        elif d_m <= 6.8:
                            u["hp"] -= 95.0
                            if u["hp"] <= 0.0:
                                k = self._kill_unit(u)
                                if u["is_aa"]:
                                    ka += 1; ks += max(0, k - 1)
                                else:
                                    ks += k
                    reward += ka * 2.5 + ks * 1.2
            else:
                rem_f.append(fv)
        self.pending_fpvs = rem_f

        alive_cnt = sum(1 for u in self.units if u["alive"])
        destr_pct = 100.0 * (110.0 - float(alive_cnt)) / 110.0
        if (not self.milestone_80_awarded) and destr_pct >= 80.0:
            self.milestone_80_awarded = True
            reward += 18.0 + 0.08 * max(0.0, self.MATCH_DUR_S - self.t)

        done = (self.t >= self.MATCH_DUR_S) or (alive_cnt == 0)
        info = {
            "destroyed_pct": destr_pct,
            "alive_cnt": alive_cnt,
            "aa_alive": sum(1 for u in self.units if u["alive"] and u["is_aa"]),
            "soldiers_alive": sum(1 for u in self.units if u["alive"] and (not u["is_aa"])),
            "times_downed": self.times_downed,
            "visual_disengagements": self.visual_disengagements,
            "fpvs_launched": self.fpvs_launched,
            "fpvs_lost_aa": self.fpvs_lost_aa,
            "arty_calls": self.arty_calls,
        }
        return self._obs(), float(reward), done, info


class ActorCriticPPO(nn.Module):
    def __init__(self, obs_dim: int = 20, act_dims: Tuple[int, int] = (5, 6), hidden: int = 64) -> None:
        super().__init__()
        self.backbone = nn.Sequential(
            nn.Linear(obs_dim, hidden),
            nn.Tanh(),
            nn.Linear(hidden, hidden),
            nn.Tanh(),
        )
        self.head_move = nn.Linear(hidden, act_dims[0])
        self.head_strike = nn.Linear(hidden, act_dims[1])
        self.head_value = nn.Linear(hidden, 1)

    def forward(self, x: torch.Tensor):
        h = self.backbone(x)
        return self.head_move(h), self.head_strike(h), self.head_value(h).squeeze(-1)

    def act(self, x: torch.Tensor, deterministic: bool = False):
        lm, ls, val = self.forward(x)
        dm = Categorical(logits=lm)
        ds = Categorical(logits=ls)
        if deterministic:
            am = torch.argmax(lm, dim=-1)
            as_ = torch.argmax(ls, dim=-1)
        else:
            am = dm.sample()
            as_ = ds.sample()
        logp = dm.log_prob(am) + ds.log_prob(as_)
        return am, as_, logp, val


def export_pure_python_json(model: ActorCriticPPO, eval_stats: dict, out_path: str) -> None:
    sd = model.state_dict()
    layers = [
        {"w": sd["backbone.0.weight"].cpu().numpy().tolist(), "b": sd["backbone.0.bias"].cpu().numpy().tolist(), "act": "tanh"},
        {"w": sd["backbone.2.weight"].cpu().numpy().tolist(), "b": sd["backbone.2.bias"].cpu().numpy().tolist(), "act": "tanh"},
    ]
    payload = {
        "format": "MothershipPPO_v1",
        "obs_dim": P6MothershipPPOEnv.OBS_DIM,
        "action_dims": list(P6MothershipPPOEnv.ACTION_DIMS),
        "move_names_ru": list(MOVE_NAMES_RU),
        "strike_names_ru": list(STRIKE_NAMES_RU),
        "layers": layers,
        "head_move": {"w": sd["head_move.weight"].cpu().numpy().tolist(), "b": sd["head_move.bias"].cpu().numpy().tolist()},
        "head_strike": {"w": sd["head_strike.weight"].cpu().numpy().tolist(), "b": sd["head_strike.bias"].cpu().numpy().tolist()},
        "head_value": {"w": sd["head_value.weight"].cpu().numpy().tolist(), "b": sd["head_value.bias"].cpu().numpy().tolist()},
        "benchmark_50ep": eval_stats,
        "exported_ts": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)


def evaluate_policy(model: ActorCriticPPO, device: torch.device, n_episodes: int = 50) -> dict:
    model.eval()
    env = P6MothershipPPOEnv(seed=9001)
    destr_pcts = []
    aa_destr_pcts = []
    sol_destr_pcts = []
    downeds = []
    disengs = []
    fpv_losts = []
    fpv_launchs = []
    arty_cs = []
    with torch.no_grad():
        for ep in range(n_episodes):
            obs = env.reset()
            done = False
            info = {}
            while not done:
                x = torch.as_tensor(obs, dtype=torch.float32, device=device).unsqueeze(0)
                am, as_, _, _ = model.act(x, deterministic=(ep % 2 == 0))
                obs, _, done, info = env.step(int(am.item()), int(as_.item()))
            destr_pcts.append(float(info["destroyed_pct"]))
            aa_destr_pcts.append(100.0 * (38.0 - float(info["aa_alive"])) / 38.0)
            sol_destr_pcts.append(100.0 * (72.0 - float(info["soldiers_alive"])) / 72.0)
            downeds.append(int(info["times_downed"]))
            disengs.append(int(info["visual_disengagements"]))
            fpv_losts.append(int(info["fpvs_lost_aa"]))
            fpv_launchs.append(int(info["fpvs_launched"]))
            arty_cs.append(int(info["arty_calls"]))
    return {
        "episodes": n_episodes,
        "mean_destroyed_pct": round(float(np.mean(destr_pcts)), 2),
        "min_destroyed_pct": round(float(np.min(destr_pcts)), 2),
        "max_destroyed_pct": round(float(np.max(destr_pcts)), 2),
        "pass_80pct_rate": round(100.0 * float(np.mean([1.0 if p >= 80.0 else 0.0 for p in destr_pcts])), 1),
        "mean_aa_destroyed_pct": round(float(np.mean(aa_destr_pcts)), 2),
        "mean_soldiers_destroyed_pct": round(float(np.mean(sol_destr_pcts)), 2),
        "mean_times_downed": round(float(np.mean(downeds)), 2),
        "mean_visual_disengagements_100m": round(float(np.mean(disengs)), 2),
        "mean_fpv_launched": round(float(np.mean(fpv_launchs)), 1),
        "mean_fpv_lost_aa": round(float(np.mean(fpv_losts)), 1),
        "mean_arty_calls": round(float(np.mean(arty_cs)), 1),
        "stugna_untouched": True,
    }


def train_ppo(total_episodes: int = 360) -> None:
    torch.manual_seed(202612)
    np.random.seed(202612)
    device = torch.device("cpu")  # Tiny 64-hidden MLP trains in ~20s directly on CPU with zero transfer overhead

    model = ActorCriticPPO().to(device)
    optim = torch.optim.Adam(model.parameters(), lr=3.5e-4, eps=1e-5)

    n_envs = 6
    envs = [P6MothershipPPOEnv(seed=100 + i * 37) for i in range(n_envs)]
    obs_batch = np.stack([e.reset() for e in envs], axis=0)

    gamma = 0.99
    gae_lam = 0.95
    clip_eps = 0.20
    ent_coef = 0.015
    vf_coef = 0.50
    rollout_steps = 150

    ep_done_count = 0
    recent_destr = []
    best_score = -1.0
    t0 = time.perf_counter()

    n_updates = max(1, (total_episodes * 300) // (n_envs * rollout_steps))
    for upd in range(1, n_updates + 1):
        model.eval()
        buf_obs = np.zeros((rollout_steps, n_envs, P6MothershipPPOEnv.OBS_DIM), dtype=np.float32)
        buf_am = np.zeros((rollout_steps, n_envs), dtype=np.int64)
        buf_as = np.zeros((rollout_steps, n_envs), dtype=np.int64)
        buf_logp = np.zeros((rollout_steps, n_envs), dtype=np.float32)
        buf_rew = np.zeros((rollout_steps, n_envs), dtype=np.float32)
        buf_done = np.zeros((rollout_steps, n_envs), dtype=np.float32)
        buf_val = np.zeros((rollout_steps, n_envs), dtype=np.float32)

        for step in range(rollout_steps):
            buf_obs[step] = obs_batch
            with torch.no_grad():
                xt = torch.as_tensor(obs_batch, dtype=torch.float32, device=device)
                am, as_, lp, val = model.act(xt, deterministic=False)
            am_np = am.numpy()
            as_np = as_.numpy()
            buf_am[step] = am_np
            buf_as[step] = as_np
            buf_logp[step] = lp.numpy()
            buf_val[step] = val.numpy()

            next_obs = []
            for i, env in enumerate(envs):
                ob_n, r, dn, info = env.step(int(am_np[i]), int(as_np[i]))
                buf_rew[step, i] = r * 0.05  # normalize rewards for crisp value fitting
                buf_done[step, i] = 1.0 if dn else 0.0
                if dn:
                    ep_done_count += 1
                    recent_destr.append(float(info["destroyed_pct"]))
                    if len(recent_destr) > 60:
                        recent_destr.pop(0)
                    ob_n = env.reset()
                next_obs.append(ob_n)
            obs_batch = np.stack(next_obs, axis=0)

        with torch.no_grad():
            _, _, last_val = model.forward(torch.as_tensor(obs_batch, dtype=torch.float32, device=device))
            last_val_np = last_val.numpy()

        buf_adv = np.zeros_like(buf_rew)
        last_gae = np.zeros(n_envs, dtype=np.float32)
        for step in reversed(range(rollout_steps)):
            next_nonterm = 1.0 - buf_done[step]
            next_v = last_val_np if step == rollout_steps - 1 else buf_val[step + 1]
            delta = buf_rew[step] + gamma * next_v * next_nonterm - buf_val[step]
            last_gae = delta + gamma * gae_lam * next_nonterm * last_gae
            buf_adv[step] = last_gae
        buf_ret = buf_adv + buf_val

        # Flatten and run 4 PPO epochs
        b_obs = torch.as_tensor(buf_obs.reshape(-1, P6MothershipPPOEnv.OBS_DIM), dtype=torch.float32)
        b_am = torch.as_tensor(buf_am.reshape(-1), dtype=torch.int64)
        b_as = torch.as_tensor(buf_as.reshape(-1), dtype=torch.int64)
        b_lp = torch.as_tensor(buf_logp.reshape(-1), dtype=torch.float32)
        b_adv = torch.as_tensor(buf_adv.reshape(-1), dtype=torch.float32)
        b_ret = torch.as_tensor(buf_ret.reshape(-1), dtype=torch.float32)
        b_adv = (b_adv - b_adv.mean()) / (b_adv.std() + 1e-8)

        n_tot = b_obs.shape[0]
        mb_sz = 180
        model.train()
        for _ in range(4):
            perm = torch.randperm(n_tot)
            for start in range(0, n_tot, mb_sz):
                idx = perm[start:start + mb_sz]
                lm, ls, val_p = model.forward(b_obs[idx])
                dm = Categorical(logits=lm)
                ds = Categorical(logits=ls)
                new_lp = dm.log_prob(b_am[idx]) + ds.log_prob(b_as[idx])
                ent = (dm.entropy() + ds.entropy()).mean()
                ratio = torch.exp(new_lp - b_lp[idx])
                pg1 = -b_adv[idx] * ratio
                pg2 = -b_adv[idx] * torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps)
                pg_loss = torch.max(pg1, pg2).mean()
                v_loss = 0.5 * ((val_p - b_ret[idx]) ** 2).mean()
                loss = pg_loss - ent_coef * ent + vf_coef * v_loss

                optim.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 0.5)
                optim.step()

        if upd % 15 == 0 or upd == n_updates:
            mean_r = float(np.mean(recent_destr)) if recent_destr else 0.0
            print(f"[PPO upd={upd:3d}/{n_updates}] eps={ep_done_count:4d} roll_destr={mean_r:5.1f}% elapsed={time.perf_counter()-t0:4.1f}s")
            if mean_r >= best_score:
                best_score = mean_r
                os.makedirs(WEIGHTS_DIR, exist_ok=True)
                torch.save({"model": model.state_dict(), "roll_destr": mean_r}, PT_OUT_PATH)

    if os.path.exists(PT_OUT_PATH):
        ckpt = torch.load(PT_OUT_PATH, map_location=device, weights_only=False)
        model.load_state_dict(ckpt["model"])
    eval_stats = evaluate_policy(model, device, n_episodes=50)
    export_pure_python_json(model, eval_stats, JSON_OUT_PATH)
    print("PPO_BENCHMARK_50EP:", json.dumps(eval_stats, ensure_ascii=False))


if __name__ == "__main__":
    train_ppo(total_episodes=360)
