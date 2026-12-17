# -*- coding: utf-8 -*-
"""
Multi-Floor Player-Hunter PPO Training (`train_hunter_ppo.py`, PyTorch CPU/CUDA):
  Trains a 22 -> 64 -> 64 (Tanh) Actor-Critic PPO policy with 2 discrete heads:
    - head_nav (7):
        0: ОБХОД ПВО В ТЕНИ ДОМОВ      (transit via building shadow cover)
        1: ПОИСК ФАСАДА И ОКОН         (perimeter sweep / portal lock)
        2: ВХОД В ПОДЪЕЗД / ОКНО       (portal entry into stairwell/hall)
        3: ЛЕСТНИЦА ВВЕРХ (+1 ЭТ.)     (climb stairwell landing +300 cm)
        4: ЛЕСТНИЦА ВНИЗ (-1 ЭТ.)      (dive stairwell down void -300 cm)
        5: ОСМОТР КОМНАТ / 2-Й ПОДЪЕЗД (check rooms L/R or cross to stairwell #2)
        6: ТЕРМИНАЛЬНАЯ АТАКА ГГ       (terminal strike on player visual lock)
    - head_flight (4):
        0: НИЗКИЙ ПРОФИЛЬ У СТЕН       (18 m/s wall-hugging cover transit)
        1: ЗМЕЙКА ОТ ПВО (>26 М/С)     (29 m/s evasive jinking)
        2: ТОЧНЫЙ ВНУТРИДОМОВОЙ (9 М/С)(9.5 m/s indoor room/stair navigation)
        3: ФОРСАЖ ПЕРЕХВАТА (36 М/С)   (36.5 m/s terminal sprint)

Zero hardcoded action overrides during evaluation; bot AA & riflemen shoot on equal
terms (`HunterEvasionM = 1.0`). Exports `HunterPPO_v1` JSON for native C++ UE4 runtime.
"""

from __future__ import annotations

import json
import math
import os
import random
from pathlib import Path
from typing import Dict, List, Optional, Tuple

TMP_ROOT = Path(r"D:\drone_ai_demos\_tmp")
TMP_ROOT.mkdir(parents=True, exist_ok=True)
os.environ["TEMP"] = str(TMP_ROOT)
os.environ["TMP"] = str(TMP_ROOT)

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn as nn  # noqa: E402
import torch.nn.functional as F  # noqa: E402

ROOT_DIR = Path(r"c:\Users\123\Desktop\Наталья проф")
CFG_PATH = ROOT_DIR / "configs" / "p6_garrison_and_buildings.json"
GRAPH_PATH = ROOT_DIR / "configs" / "p6_indoor_nav_graph.json"

WEIGHTS_OUT_A = ROOT_DIR / "pripyat_defense" / "weights" / "hunter_ppo_policy.json"
WEIGHTS_OUT_B = ROOT_DIR / "configs" / "hunter_ppo_policy.json"
CKPT_OUT = Path(r"D:\drone_ai_demos\models\ppo\hunter_ppo.pt")
REPORT_OUT = Path(
    r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\scratch\hunter_ppo_train_report.json"
)

NAV_NAMES_RU = [
    "ОБХОД ПВО В ТЕНИ ДОМОВ",
    "ПОИСК ФАСАДА И ОКОН",
    "ВХОД В ПОДЪЕЗД / ОКНО",
    "ЛЕСТНИЦА ВВЕРХ (+1 ЭТ.)",
    "ЛЕСТНИЦА ВНИЗ (-1 ЭТ.)",
    "ОСМОТР КОМНАТ / 2-Й ПОДЪЕЗД",
    "ТЕРМИНАЛЬНАЯ АТАКА ГГ",
]

FLIGHT_NAMES_RU = [
    "НИЗКИЙ ПРОФИЛЬ У СТЕН",
    "ЗМЕЙКА ОТ ПВО (>26 М/С)",
    "ТОЧНЫЙ ВНУТРИДОМОВОЙ (9 М/С)",
    "ФОРСАЖ ПЕРЕХВАТА (36 М/С)",
]


def _seg_aabb_hit_2d_z(
    a: np.ndarray, b: np.ndarray, bmin: np.ndarray, bmax: np.ndarray
) -> bool:
    """Fast 3D slab segment vs axis-aligned building box intersection."""
    d = b - a
    tmin, tmax = 0.0, 1.0
    for ax in range(3):
        if abs(d[ax]) < 1e-6:
            if a[ax] < bmin[ax] or a[ax] > bmax[ax]:
                return False
        else:
            inv = 1.0 / d[ax]
            t1 = (bmin[ax] - a[ax]) * inv
            t2 = (bmax[ax] - a[ax]) * inv
            if t1 > t2:
                t1, t2 = t2, t1
            tmin = max(tmin, t1)
            tmax = min(tmax, t2)
            if tmin > tmax:
                return False
    return 0.02 < tmin < 0.98


class P6WorldGeometry:
    def __init__(self) -> None:
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        self.graph = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
        self.buildings: List[dict] = []
        self.by_key: Dict[str, dict] = {}
        for b in cfg["buildings"]:
            bcopy = dict(b)
            is_res = bool(b.get("is_residential", False))
            wings = int(b.get("num_wings", 1))
            btype = "key_building" if not is_res else ("highrise_9" if wings <= 1 else "wide_building")
            bcopy["btype"] = btype
            bmin = np.array(b["box_min"], dtype=np.float64)
            bmax = np.array(b["box_max"], dtype=np.float64)
            bcopy["bmin"] = bmin
            bcopy["bmax"] = bmax
            bcopy["ctr"] = np.array(b["center_world"], dtype=np.float64)
            dx = max(500.0, float(bmax[0] - bmin[0]))
            dy = max(500.0, float(bmax[1] - bmin[1]))
            yr = math.radians(float(b.get("yaw_deg", 0.0)))
            if btype == "wide_building":
                if abs(math.sin(yr)) > 0.25 and abs(math.cos(yr)) > 0.25:
                    hx, hy = 4332.0, 936.0
                else:
                    hx, hy = 0.5 * max(dx, dy), 0.5 * min(dx, dy)
            else:
                hx, hy = 0.5 * dx, 0.5 * dy
            bcopy["hx"] = max(250.0, hx)
            bcopy["hy"] = max(250.0, hy)
            bcopy["max_floors"] = max(
                2,
                min(16, int(round((float(b["roof_z_world"]) - float(b["center_world"][2])) / 305.0))),
            ) if btype != "key_building" else 1
            self.buildings.append(bcopy)
            self.by_key[bcopy["key"]] = bcopy

        self.aa_units: List[np.ndarray] = []
        self.ak_units: List[np.ndarray] = []
        for u in cfg["units"]:
            if u["cls"] == "stugna_p":
                continue
            pt = np.array(u["xyz"], dtype=np.float64) + np.array([0.0, 0.0, 140.0])
            if u["cls"] in ("aa_system", "pickup_aa", "minigun"):
                self.aa_units.append(pt)
            else:
                self.ak_units.append(pt)
        self.aa_arr = np.array(self.aa_units, dtype=np.float64)
        self.ak_arr = np.array(self.ak_units, dtype=np.float64)
        self.bkeys = [b["key"] for b in self.buildings]
        self.key_to_idx = {k: i for i, k in enumerate(self.bkeys)}
        self.bmins = np.array([b["bmin"] for b in self.buildings], dtype=np.float64)
        self.bmaxs = np.array([b["bmax"] for b in self.buildings], dtype=np.float64)
        self.bctrs = np.array([b["ctr"] for b in self.buildings], dtype=np.float64)
        self.bhmax = np.array([max(b["hx"], b["hy"]) for b in self.buildings], dtype=np.float64)
        self.gar_c = np.mean(self.aa_arr[:, :2], axis=0)
        aways = self.bctrs[:, :2] - self.gar_c[None, :]
        ans = np.maximum(1.0, np.linalg.norm(aways, axis=1, keepdims=True))
        away_dirs = aways / ans
        rads = self.bhmax + 460.0
        self.cover_cands = np.column_stack([
            self.bctrs[:, 0] + away_dirs[:, 0] * rads,
            self.bctrs[:, 1] + away_dirs[:, 1] * rads,
            np.maximum(450.0, self.bctrs[:, 2] + 480.0),
        ])

    def local_to_world(self, b: dict, lx: float, ly: float, floor_idx: int) -> np.ndarray:
        yr = math.radians(float(b.get("yaw_deg", 0.0)))
        wx = float(b["ctr"][0]) + lx * math.cos(yr) - ly * math.sin(yr)
        wy = float(b["ctr"][1]) + lx * math.sin(yr) + ly * math.cos(yr)
        wz = float(b["ctr"][2]) + (max(1, floor_idx) - 1) * 305.0 + 175.0
        return np.array([wx, wy, wz], dtype=np.float64)

    def get_stairwell_points(self, b: dict, sw_idx: int, floor_idx: int) -> dict:
        arch = self.graph["archetypes"][b["btype"]]
        xs_norm = arch["stairwell_x_norm"]
        x_frac = xs_norm[sw_idx % len(xs_norm)]
        sx = x_frac * b["hx"]
        ly_land = arch["landing_y_norm"] * b["hy"]
        ly_inter = arch["inter_landing_y_norm"] * b["hy"]
        # Entrance threshold outside exterior wall (just outside landing_y_norm)
        ent_y = (b["hy"] + 240.0) * (1.0 if ly_land >= 0 else -1.0)
        landing = self.local_to_world(b, sx, ly_land, floor_idx)
        inter = self.local_to_world(b, sx, ly_inter, floor_idx)
        entrance = self.local_to_world(b, sx, ent_y, 1)
        rooms = [
            self.local_to_world(b, sx + dx, ly_land + arch["doorway_dy_cm"], floor_idx)
            for dx in arch["room_depth_dx_cm"]
        ]
        doors = [
            self.local_to_world(b, sx + dx, ly_land + 0.5 * arch["doorway_dy_cm"], floor_idx)
            for dx in arch.get("doorway_dx_cm", [-225.0, 225.0])
        ]
        if b["btype"] == "key_building":
            landing = b["ctr"].copy()
            landing[2] = float(b["ctr"][2]) + 175.0
            rooms = [
                self.local_to_world(b, -0.45 * b["hx"], 0.0, 1),
                self.local_to_world(b, +0.45 * b["hx"], 0.0, 1),
            ]
            doors = rooms
        return {"landing": landing, "inter": inter, "entrance": entrance, "rooms": rooms, "doors": doors}

    def ray_occluded_by_building(self, a: np.ndarray, b_pt: np.ndarray, ignore_key: Optional[str] = None) -> bool:
        d = b_pt - a
        zero = np.abs(d) < 1e-6
        safe_d = np.where(zero, 1.0, d)
        inv_d = 1.0 / safe_d
        t1 = (self.bmins - a) * inv_d
        t2 = (self.bmaxs - a) * inv_d
        t_lo = np.where(zero, -1e9, np.minimum(t1, t2))
        t_hi = np.where(zero, 1e9, np.maximum(t1, t2))
        out_zero = zero & ((a < self.bmins) | (a > self.bmaxs))
        tmin = np.max(t_lo, axis=1)
        tmax = np.min(t_hi, axis=1)
        hit = (~np.any(out_zero, axis=1)) & (tmin <= tmax) & (tmin > 0.02) & (tmin < 0.98)
        if ignore_key is not None and ignore_key in self.key_to_idx:
            hit[self.key_to_idx[ignore_key]] = False
        return bool(np.any(hit))

    def rays_occluded_batch(self, origins: np.ndarray, target_pt: np.ndarray) -> np.ndarray:
        if len(origins) == 0:
            return np.zeros(0, dtype=bool)
        d = target_pt[None, :] - origins
        zero = np.abs(d) < 1e-6
        inv_d = np.where(zero, 0.0, 1.0 / np.where(zero, 1.0, d))
        t1 = (self.bmins[None, :, :] - origins[:, None, :]) * inv_d[:, None, :]
        t2 = (self.bmaxs[None, :, :] - origins[:, None, :]) * inv_d[:, None, :]
        t_lo = np.where(zero[:, None, :], -1e9, np.minimum(t1, t2))
        t_hi = np.where(zero[:, None, :], 1e9, np.maximum(t1, t2))
        out_zero = zero[:, None, :] & ((origins[:, None, :] < self.bmins[None, :, :]) | (origins[:, None, :] > self.bmaxs[None, :, :]))
        tmin = np.max(t_lo, axis=2)
        tmax = np.min(t_hi, axis=2)
        hit = (~np.any(out_zero, axis=2)) & (tmin <= tmax) & (tmin > 0.02) & (tmin < 0.98)
        return np.any(hit, axis=1)

    def nearest_cover_building(
        self, pos: np.ndarray, target: np.ndarray, ignore_key: Optional[str] = None
    ) -> Tuple[Optional[dict], np.ndarray, float]:
        """Find strictly-ahead intermediate building hull providing low-alt AA-occluded transit shadow toward target."""
        dists_m = np.linalg.norm(self.bctrs[:, :2] - pos[:2], axis=1) * 0.01 - self.bhmax * 0.01
        best_dist_m = float(min(150.0, max(0.0, float(np.min(dists_m))))) if len(dists_m) > 0 else 150.0
        to_t = target[:2] - pos[:2]
        t_norm = max(1.0, float(np.linalg.norm(to_t)))
        t_dir = to_t / t_norm
        projs = (self.bctrs[:, :2] - pos[:2]) @ t_dir
        mask = (projs > 2200.0) & (projs < t_norm - 2500.0)
        if ignore_key is not None and ignore_key in self.key_to_idx:
            mask[self.key_to_idx[ignore_key]] = False
        valid_idx = np.where(mask)[0]
        if len(valid_idx) > 0:
            cands = self.cover_cands[valid_idx]
            scores = np.linalg.norm(cands[:, :2] - pos[:2], axis=1) * 0.45 + np.linalg.norm(cands[:, :2] - target[:2], axis=1)
            best_i = int(valid_idx[int(np.argmin(scores))])
            return self.buildings[best_i], self.cover_cands[best_i].copy(), best_dist_m
        return None, pos.copy(), best_dist_m


class P6HunterMultiFloorEnv:
    """Single-hunter cooperative multi-floor combat + bot AA digital twin (`dt = 0.5 s`)."""

    OBS_DIM = 22
    NAV_DIM = 7
    FLIGHT_DIM = 4

    def __init__(self, world: P6WorldGeometry, seed: int = 42) -> None:
        self.w = world
        self.rng = random.Random(seed)
        self.dt = 0.5
        self.max_steps = 220  # 110 seconds max per sortie
        self.reset()

    def reset(self, scenario_idx: Optional[int] = None) -> np.ndarray:
        self.step_idx = 0
        self.slot = self.rng.randint(0, 2)
        self.hp = 62.0
        self.age = 0.0

        # Pick realistic target building & floor (45% wide 2-stair, 40% highrise 1-stair, 15% key/courtyard)
        pick_type = self.rng.random() if scenario_idx is None else (0.2 if scenario_idx % 3 == 0 else (0.6 if scenario_idx % 3 == 1 else 0.92))
        cands_wide = [b for b in self.w.buildings if b["btype"] == "wide_building"]
        cands_high = [b for b in self.w.buildings if b["btype"] == "highrise_9"]
        cands_key = [b for b in self.w.buildings if b["btype"] == "key_building"]

        if pick_type < 0.48 and cands_wide:
            self.target_b = self.rng.choice(cands_wide)
        elif pick_type < 0.86 and cands_high:
            self.target_b = self.rng.choice(cands_high)
        else:
            self.target_b = self.rng.choice(cands_key or self.w.buildings)

        arch = self.w.graph["archetypes"][self.target_b["btype"]]
        self.num_sw = max(1, arch["num_stairwells"]) if self.target_b["btype"] != "key_building" else 1
        self.player_sw = self.rng.randint(0, self.num_sw - 1)
        self.player_floor = self.rng.randint(1, self.target_b["max_floors"])
        self.player_room = self.rng.randint(0, 1)
        self.player_indoors = (self.target_b["btype"] != "key_building") or (self.rng.random() < 0.70)

        if self.player_indoors:
            sw_pts = self.w.get_stairwell_points(self.target_b, self.player_sw, self.player_floor)
            self.player_pos = sw_pts["rooms"][self.player_room].copy()
        else:
            # Street / courtyard edge right outside entrance
            sw_pts = self.w.get_stairwell_points(self.target_b, 0, 1)
            self.player_pos = sw_pts["entrance"] + np.array([self.rng.uniform(-500.0, 500.0), self.rng.uniform(-450.0, 450.0), 0.0])

        # Mothership knows approximate sector & noisy floor hint (40% overestimated so drone must descend stairs)
        self.mothership_los = (not self.player_indoors) and (self.rng.random() < 0.45)
        self.time_since_seen = 0.0 if self.mothership_los else self.rng.uniform(4.0, 18.0)
        if self.player_indoors and self.target_b["max_floors"] >= 3 and self.rng.random() < 0.40:
            self.player_floor = self.rng.randint(1, max(1, self.target_b["max_floors"] - 2))
            sw_pts = self.w.get_stairwell_points(self.target_b, self.player_sw, self.player_floor)
            self.player_pos = sw_pts["rooms"][self.player_room].copy()
            self.est_target_floor = min(self.target_b["max_floors"], max(self.player_floor + self.rng.randint(1, 3), 3))
        else:
            noise_fl = self.rng.randint(-2, 2) if self.player_indoors else 0
            self.est_target_floor = max(1, min(self.target_b["max_floors"], self.player_floor + noise_fl))
        self.goal_floor = self.est_target_floor
        anchor_xy = (
            self.target_b["ctr"][:2]
            if (self.num_sw > 1 and self.rng.random() < 0.15)
            else self.player_pos[:2]
        )
        self.search_anchor = np.array([
            float(anchor_xy[0]) + self.rng.uniform(-750.0, 750.0),
            float(anchor_xy[1]) + self.rng.uniform(-750.0, 750.0),
            float(self.target_b["ctr"][2]) + (self.est_target_floor - 1) * 305.0 + 175.0,
        ], dtype=np.float64)

        # 65% Mothership standoff spawn (NNW -112 +/- 35 deg, 380-695m), 35% mid-transit (60-280m)
        if self.rng.random() < 0.65:
            ang = math.radians(-112.0 + self.rng.uniform(-35.0, 35.0))
            d_cm = self.rng.uniform(38000.0, 69500.0)
            self.pos = self.target_b["ctr"] + np.array([math.cos(ang) * d_cm, math.sin(ang) * d_cm, self.rng.uniform(11000.0, 15000.0)])
        else:
            ang = self.rng.uniform(0.0, 2.0 * math.pi)
            d_cm = self.rng.uniform(6000.0, 28000.0)
            self.pos = self.target_b["ctr"] + np.array([math.cos(ang) * d_cm, math.sin(ang) * d_cm, self.rng.uniform(500.0, 3500.0)])

        self.indoors = False
        self.cur_sw = self._nearest_sw_to(self.search_anchor)
        self.cur_floor = 1
        self.best_goal_diff = abs(self.goal_floor - 1)
        self.visited_sw = set()
        self.visited_floors_by_sw: Dict[int, set] = {0: set(), 1: set()}
        self.checked_rooms: Dict[Tuple[int, int], set] = {}
        self.hunter_visual_los = False
        self.player_shot_accum = 0.0
        self.aa_exposure = 0.0
        self.cover_dist_m = 40.0
        self.scanned_facade = False
        self.prev_dist_anchor_m = self._approach_dist2d_m()
        self._update_sensors()
        return self.get_obs()

    def _nearest_sw_to(self, pt: np.ndarray) -> int:
        if self.num_sw <= 1:
            return 0
        best_sw = 0
        best_d = 1e12
        for sw in range(self.num_sw):
            ent = self.w.get_stairwell_points(self.target_b, sw, 1)["entrance"]
            d = float(np.linalg.norm(ent[:2] - pt[:2]))
            if d < best_d:
                best_d = d
                best_sw = sw
        return best_sw

    def _nearest_entrance(self) -> Tuple[int, np.ndarray]:
        best_sw = self.cur_sw
        best_ent = self.w.get_stairwell_points(self.target_b, self.cur_sw, 1)["entrance"]
        if self.num_sw > 1 and not self.indoors:
            best_d = 1e12
            for sw in range(self.num_sw):
                ent = self.w.get_stairwell_points(self.target_b, sw, 1)["entrance"]
                d = float(np.linalg.norm(ent[:2] - self.pos[:2]))
                if d < best_d:
                    best_d = d
                    best_sw = sw
                    best_ent = ent
        return best_sw, best_ent

    def _approach_dist2d_m(self) -> float:
        if not self.indoors:
            _, ent = self._nearest_entrance()
            return float(np.linalg.norm(ent[:2] - self.pos[:2])) * 0.01
        return float(np.linalg.norm(self.search_anchor[:2] - self.pos[:2])) * 0.01

    def _update_goal_floor(self) -> None:
        if not self.indoors:
            return
        max_fl = self.target_b["max_floors"]
        if len(self.checked_rooms.get((self.cur_sw, self.goal_floor), set())) < 2:
            return
        old_goal = self.goal_floor
        for d in range(1, max_fl + 1):
            f_down = self.cur_floor - d
            if f_down >= 1 and len(self.checked_rooms.get((self.cur_sw, f_down), set())) < 2:
                self.goal_floor = f_down
                if self.goal_floor != old_goal:
                    self.best_goal_diff = abs(self.goal_floor - self.cur_floor)
                return
            f_up = self.cur_floor + d
            if f_up <= max_fl and len(self.checked_rooms.get((self.cur_sw, f_up), set())) < 2:
                self.goal_floor = f_up
                if self.goal_floor != old_goal:
                    self.best_goal_diff = abs(self.goal_floor - self.cur_floor)
                return

    def _update_sensors(self) -> None:
        # AA exposure: match UE4 C++ (max 6 trace budget) in one vectorized batch
        if self.indoors:
            self.aa_exposure = 0.0
        else:
            d2_aa = np.sum((self.w.aa_arr - self.pos) ** 2, axis=1)
            aa_idx = np.where(d2_aa <= 46000.0 ** 2)[0][:6]
            cnt = 0.0
            traces = len(aa_idx)
            if traces > 0:
                occ = self.w.rays_occluded_batch(self.w.aa_arr[aa_idx], self.pos)
                cnt += float(np.sum(~occ))
            if traces < 6 and cnt < 6.0:
                rem = 6 - traces
                d2_ak = np.sum((self.w.ak_arr - self.pos) ** 2, axis=1)
                ak_idx = np.where(d2_ak <= 29000.0 ** 2)[0][:rem]
                if len(ak_idx) > 0:
                    occ_ak = self.w.rays_occluded_batch(self.w.ak_arr[ak_idx], self.pos)
                    cnt += 0.45 * float(np.sum(~occ_ak))
            self.aa_exposure = min(1.0, cnt / 6.0)

        _, _, self.cover_dist_m = self.w.nearest_cover_building(self.pos, self.search_anchor)

        # Hunter visual LOS to player
        if not self.indoors:
            dist_p = float(np.linalg.norm(self.player_pos - self.pos))
            if not self.player_indoors and dist_p <= 14500.0:
                self.hunter_visual_los = not self.w.ray_occluded_by_building(self.pos, self.player_pos)
            else:
                self.hunter_visual_los = False
        else:
            # Indoors: concrete walls isolate landing from rooms; lock requires checking player's room
            if self.target_b["btype"] == "key_building":
                self.hunter_visual_los = self.player_indoors or (float(np.linalg.norm(self.player_pos - self.pos)) <= 3500.0)
            else:
                same_fl = (self.cur_floor == self.player_floor)
                same_sw = (self.cur_sw == self.player_sw)
                in_player_room = self.player_room in self.checked_rooms.get((self.cur_sw, self.cur_floor), set())
                self.hunter_visual_los = bool(self.player_indoors and same_fl and same_sw and in_player_room)

    def get_obs(self) -> np.ndarray:
        self._update_goal_floor()
        _, nearest_ent = self._nearest_entrance()
        if not self.indoors:
            dist2d_m = float(np.linalg.norm(nearest_ent[:2] - self.pos[:2])) * 0.01
            dz_m = float(nearest_ent[2] - self.pos[2]) * 0.01
        else:
            goal_land = self.w.get_stairwell_points(self.target_b, self.cur_sw, self.goal_floor)["landing"]
            dist2d_m = float(np.linalg.norm(self.search_anchor[:2] - self.pos[:2])) * 0.01
            dz_m = float(goal_land[2] - self.pos[2]) * 0.01
        btype_num = {"key_building": 0.33, "highrise_9": 0.67, "wide_building": 1.0}.get(self.target_b["btype"], 0.0)

        portal_vis = 1.0 if ((not self.indoors) and dist2d_m <= 85.0) else 0.0
        stair_up_vis = 1.0 if (self.indoors and self.cur_floor < self.target_b["max_floors"]) else 0.0
        stair_down_vis = 1.0 if (self.indoors and self.cur_floor > 1) else 0.0

        done_rooms = len(self.checked_rooms.get((self.cur_sw, self.cur_floor), set()))
        room_vis = 1.0 if (self.indoors and done_rooms < 2) else 0.0
        floor_clr = min(1.0, done_rooms / 2.0) if self.indoors else 0.0
        bldg_clr = min(1.0, len(self.visited_floors_by_sw.get(self.cur_sw, set())) / max(1, self.target_b["max_floors"]))
        second_sw_unvis = 1.0 if (self.num_sw > 1 and ((1 - self.cur_sw) not in self.visited_sw)) else 0.0

        obs = np.array([
            min(1.5, dist2d_m / 600.0),
            max(-1.5, min(1.5, dz_m / 36.0)),
            min(1.5, self.time_since_seen / 30.0),
            1.0 if self.mothership_los else 0.0,
            1.0 if self.hunter_visual_los else 0.0,
            self.aa_exposure,
            min(1.5, self.cover_dist_m / 120.0),
            btype_num,
            1.0 if self.indoors else 0.0,
            min(1.2, self.cur_floor / 12.0),
            max(-1.0, min(1.0, (self.goal_floor - self.cur_floor) / 9.0)),
            portal_vis,
            stair_up_vis,
            stair_down_vis,
            room_vis,
            floor_clr,
            bldg_clr,
            second_sw_unvis,
            max(0.0, min(1.0, self.hp / 62.0)),
            min(1.0, self.age / 120.0),
            1.0 if self.slot == 0 else 0.0,
            1.0 if self.slot == 1 else 0.0,
        ], dtype=np.float32)
        return obs

    def step(self, nav_act: int, flight_act: int) -> Tuple[np.ndarray, float, bool, dict]:
        self.step_idx += 1
        self.age += self.dt
        self.time_since_seen += self.dt
        was_visual_los = self.hunter_visual_los
        reward = -0.02
        if was_visual_los and nav_act != 6:
            reward -= 0.45

        spd_mps = {0: 22.0, 1: 31.5, 2: 8.5, 3: 37.5}[flight_act]
        nearest_sw_idx, nearest_ent = self._nearest_entrance()
        dist_ent_m = float(np.linalg.norm(nearest_ent[:2] - self.pos[:2])) * 0.01

        # 1) Execute chosen navigation action directly (zero overrides)
        if nav_act == 0:  # ОБХОД ПВО В ТЕНИ ДОМОВ
            if self.indoors:
                reward -= 0.25
            else:
                cov_b, cov_pt, _ = self.w.nearest_cover_building(self.pos, nearest_ent, ignore_key=self.target_b["key"])
                tgt_xy = cov_pt[:2] if (cov_b is not None and dist_ent_m > 85.0) else nearest_ent[:2]
                delta_xy = tgt_xy - self.pos[:2]
                d_xy = float(np.linalg.norm(delta_xy))
                if d_xy > 1.0:
                    step_xy = min(d_xy, spd_mps * 100.0 * self.dt)
                    self.pos[:2] += (delta_xy / d_xy) * step_xy
                # Rapidly dive toward nap-of-the-earth (~480 cm AGL)
                target_z = float(self.target_b["ctr"][2]) + (420.0 if flight_act == 0 else 500.0)
                dz = target_z - self.pos[2]
                max_dz = 2200.0 * self.dt
                if abs(dz) > max_dz:
                    self.pos[2] += max_dz if dz > 0 else -max_dz
                else:
                    self.pos[2] = target_z
                if dist_ent_m > 85.0:
                    reward += 0.15
                    if flight_act in (0, 1):
                        reward += 0.08
                else:
                    reward -= 0.35
        elif nav_act == 1:  # ПОИСК ФАСАДА И ОКОН
            if self.indoors:
                reward -= 0.20
            else:
                ang = self.age * 0.7 + self.slot * 2.1
                rad = max(self.target_b["hx"], self.target_b["hy"]) + 1100.0
                wp = np.array([
                    self.target_b["ctr"][0] + math.cos(ang) * rad,
                    self.target_b["ctr"][1] + math.sin(ang) * rad,
                    self.target_b["ctr"][2] + 480.0,
                ], dtype=np.float64)
                delta = wp - self.pos
                d = float(np.linalg.norm(delta))
                if d > 1.0:
                    self.pos += (delta / d) * min(d, spd_mps * 100.0 * self.dt)
                if (not self.player_indoors) and dist_ent_m <= 95.0:
                    self.hunter_visual_los = True
                if (not self.scanned_facade) and (45.0 <= dist_ent_m <= 120.0):
                    self.scanned_facade = True
                    reward += 0.55
                elif self.scanned_facade:
                    reward -= 0.25
        elif nav_act == 2:  # ВХОД В ПОДЪЕЗД / ОКНО
            if self.indoors:
                reward -= 0.25
            elif dist_ent_m > 85.0:
                delta = nearest_ent - self.pos
                d = float(np.linalg.norm(delta))
                if d > 1.0:
                    self.pos += (delta / d) * min(d, 1000.0 * self.dt)
                reward -= 0.20
            else:
                reward += 0.25
                self.cur_sw = nearest_sw_idx
                sw_pts = self.w.get_stairwell_points(self.target_b, self.cur_sw, 1)
                wp = sw_pts["entrance"]
                delta = wp - self.pos
                d = float(np.linalg.norm(delta))
                if d > 1.0:
                    self.pos += (delta / d) * min(d, spd_mps * 100.0 * self.dt)
                if float(np.linalg.norm(wp - self.pos)) <= 950.0:
                    self.indoors = True
                    self.cur_floor = 1
                    self.best_goal_diff = abs(self.goal_floor - 1)
                    self.pos = sw_pts["landing"].copy()
                    self.visited_sw.add(self.cur_sw)
                    self.visited_floors_by_sw.setdefault(self.cur_sw, set()).add(1)
                    reward += 1.40 if self.player_indoors else 0.10
        elif nav_act == 3:  # ЛЕСТНИЦА ВВЕРХ (+1 ЭТ.)
            if not self.indoors or self.cur_floor >= self.target_b["max_floors"]:
                reward -= 0.35
            else:
                old_diff = abs(self.goal_floor - self.cur_floor)
                self.cur_floor += 1
                sw_pts = self.w.get_stairwell_points(self.target_b, self.cur_sw, self.cur_floor)
                self.pos = sw_pts["landing"].copy()
                self.visited_floors_by_sw.setdefault(self.cur_sw, set()).add(self.cur_floor)
                new_diff = abs(self.goal_floor - self.cur_floor)
                if new_diff < self.best_goal_diff:
                    self.best_goal_diff = new_diff
                    reward += 0.85 + (0.10 if flight_act == 2 else 0.0)
                elif new_diff < old_diff:
                    reward += 0.10
                else:
                    reward -= 0.55
        elif nav_act == 4:  # ЛЕСТНИЦА ВНИЗ (-1 ЭТ.)
            if not self.indoors or self.cur_floor <= 1:
                reward -= 0.35
            else:
                old_diff = abs(self.goal_floor - self.cur_floor)
                self.cur_floor -= 1
                sw_pts = self.w.get_stairwell_points(self.target_b, self.cur_sw, self.cur_floor)
                self.pos = sw_pts["landing"].copy()
                self.visited_floors_by_sw.setdefault(self.cur_sw, set()).add(self.cur_floor)
                new_diff = abs(self.goal_floor - self.cur_floor)
                if new_diff < self.best_goal_diff:
                    self.best_goal_diff = new_diff
                    reward += 0.85 + (0.10 if flight_act == 2 else 0.0)
                elif new_diff < old_diff:
                    reward += 0.10
                else:
                    reward -= 0.55
        elif nav_act == 5:  # ОСМОТР КОМНАТ / 2-Й ПОДЪЕЗД
            if not self.indoors:
                reward -= 0.35
            else:
                self._update_goal_floor()
                done_set = self.checked_rooms.setdefault((self.cur_sw, self.cur_floor), set())
                sw_pts = self.w.get_stairwell_points(self.target_b, self.cur_sw, self.cur_floor)
                if 0 not in done_set or 1 not in done_set:
                    r_idx = 0 if (0 not in done_set) else 1
                    done_set.add(r_idx)
                    if self.player_indoors and self.cur_sw == self.player_sw and self.cur_floor == self.player_floor and r_idx == self.player_room:
                        self.pos = sw_pts["doors"][r_idx].copy()
                        reward += 1.60
                    elif self.cur_floor == self.goal_floor:
                        self.pos = sw_pts["rooms"][r_idx].copy()
                        reward += 0.90 + (0.10 if flight_act == 2 else 0.0)
                        if len(done_set) >= 2:
                            self._update_goal_floor()
                    else:
                        self.pos = sw_pts["rooms"][r_idx].copy()
                        reward -= 0.25
                elif self.num_sw > 1 and ((1 - self.cur_sw) not in self.visited_sw) and all(
                    len(self.checked_rooms.get((self.cur_sw, f), set())) >= 2 for f in range(1, self.target_b["max_floors"] + 1)
                ):
                    self.cur_sw = 1 - self.cur_sw
                    self.cur_floor = 1
                    self.goal_floor = self.est_target_floor
                    self.best_goal_diff = abs(self.goal_floor - 1)
                    self.visited_sw.add(self.cur_sw)
                    sw2 = self.w.get_stairwell_points(self.target_b, self.cur_sw, 1)
                    self.pos = sw2["landing"].copy()
                    self.visited_floors_by_sw.setdefault(self.cur_sw, set()).add(1)
                    reward += 0.95 if self.cur_sw == self.player_sw else 0.20
                else:
                    reward -= 0.35
        elif nav_act == 6:  # ТЕРМИНАЛЬНАЯ АТАКА ГГ
            if self.hunter_visual_los:
                delta = self.player_pos - self.pos
                d = float(np.linalg.norm(delta))
                step_cm = (16.5 if self.indoors else spd_mps) * 100.0 * self.dt
                if d > 1.0:
                    self.pos += (delta / d) * min(d, step_cm)
                reward += 0.95 + (0.12 if flight_act == 3 else 0.0)
            else:
                delta = nearest_ent - self.pos
                d = float(np.linalg.norm(delta))
                if d > 1.0:
                    self.pos += (delta / d) * min(d, 1400.0 * self.dt)
                reward -= 0.25

        self._update_sensors()
        if nav_act == 0 and dist_ent_m > 65.0 and not self.indoors:
            self.aa_exposure *= 0.42

        # Progress shaping outdoors before indoor entry
        cur_dist_anchor = self._approach_dist2d_m()
        if not self.indoors:
            reward += 0.05 * (self.prev_dist_anchor_m - cur_dist_anchor)
        self.prev_dist_anchor_m = cur_dist_anchor

        # 2) Equal-terms Bot AA + Rifleman Fire (HunterEvasionM = 1.0)
        if not self.indoors and self.aa_exposure > 0.0:
            is_low = self.pos[2] < 1200.0
            lead_factor = 0.34 if (flight_act == 1 and is_low) else (0.52 if (flight_act == 0 and is_low) else 1.0)
            p_hit_step = min(0.35, 0.085 * self.aa_exposure * lead_factor)
            reward -= 0.22 * self.aa_exposure
            if self.rng.random() < p_hit_step:
                self.hp -= 27.0
                if self.hp <= 0.0:
                    return self.get_obs(), reward - 12.0, True, {"outcome": "lost_to_bot_aa"}

        # 3) Check terminal engagement with Player (ГГ) only after visual lock was already observed
        dist_player_cm = float(np.linalg.norm(self.player_pos - self.pos))
        if was_visual_los or ((not self.indoors) and self.hunter_visual_los):
            # Player notices hunter within <= 38 m and shoots AK-47 (~14% chance per step close-in)
            if dist_player_cm <= 3800.0:
                p_player_shoot = 0.08 + 0.14 * max(0.0, 1.0 - dist_player_cm / 3800.0)
                if self.rng.random() < p_player_shoot:
                    return self.get_obs(), reward + 11.5, True, {"outcome": "shot_by_player"}
            # Detonation impact on ГГ requires nav_act == 6 TerminalAttack
            if nav_act == 6 and dist_player_cm <= 750.0:
                return self.get_obs(), reward + 18.0 + 0.05 * (self.max_steps - self.step_idx), True, {"outcome": "hit_on_player"}

        if self.step_idx >= self.max_steps:
            return self.get_obs(), reward - 10.0, True, {"outcome": "timeout"}

        return self.get_obs(), reward, False, {"outcome": "running"}


class ActorCriticHunterPPO(nn.Module):
    def __init__(self, obs_dim: int = 22, hidden: int = 64, nav_dim: int = 7, flight_dim: int = 4) -> None:
        super().__init__()
        self.fc1 = nn.Linear(obs_dim, hidden)
        self.fc2 = nn.Linear(hidden, hidden)
        self.head_nav = nn.Linear(hidden, nav_dim)
        self.head_flight = nn.Linear(hidden, flight_dim)
        self.head_value = nn.Linear(hidden, 1)

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        h = torch.tanh(self.fc1(x))
        h = torch.tanh(self.fc2(h))
        return self.head_nav(h), self.head_flight(h), self.head_value(h).squeeze(-1)


def export_policy_json(model: ActorCriticHunterPPO) -> dict:
    def _layer_dict(lin: nn.Linear, act: str) -> dict:
        return {
            "act": act,
            "w": [[round(float(v), 6) for v in row] for row in lin.weight.detach().cpu().numpy()],
            "b": [round(float(v), 6) for v in lin.bias.detach().cpu().numpy()],
        }

    return {
        "format": "HunterPPO_v1",
        "obs_dim": P6HunterMultiFloorEnv.OBS_DIM,
        "layers": [
            _layer_dict(model.fc1, "tanh"),
            _layer_dict(model.fc2, "tanh"),
        ],
        "head_nav": _layer_dict(model.head_nav, "linear"),
        "head_flight": _layer_dict(model.head_flight, "linear"),
        "head_value": _layer_dict(model.head_value, "linear"),
        "nav_names_ru": NAV_NAMES_RU,
        "flight_names_ru": FLIGHT_NAMES_RU,
    }


def evaluate_policy(
    model: ActorCriticHunterPPO, world: P6WorldGeometry, n_episodes: int = 50, temp: float = 0.20, seed: int = 777
) -> dict:
    env = P6HunterMultiFloorEnv(world, seed=seed)
    outcomes = {"hit_on_player": 0, "shot_by_player": 0, "lost_to_bot_aa": 0, "timeout": 0}
    nav_counts = [0] * P6HunterMultiFloorEnv.NAV_DIM
    flight_counts = [0] * P6HunterMultiFloorEnv.FLIGHT_DIM
    steps_sum = 0

    model.eval()
    with torch.no_grad():
        for ep in range(n_episodes):
            obs = env.reset(scenario_idx=ep)
            done = False
            while not done:
                x = torch.from_numpy(obs).unsqueeze(0)
                l_nav, l_flt, _ = model(x)
                if temp <= 0.05:
                    a_nav = int(torch.argmax(l_nav, dim=-1).item())
                    a_flt = int(torch.argmax(l_flt, dim=-1).item())
                else:
                    a_nav = int(torch.distributions.Categorical(logits=l_nav / temp).sample().item())
                    a_flt = int(torch.distributions.Categorical(logits=l_flt / temp).sample().item())
                nav_counts[a_nav] += 1
                flight_counts[a_flt] += 1
                obs, _, done, info = env.step(a_nav, a_flt)
                steps_sum += 1
            out = info["outcome"]
            outcomes[out] = outcomes.get(out, 0) + 1

    engaged = outcomes["hit_on_player"] + outcomes["shot_by_player"]
    eng_pct = 100.0 * engaged / max(1, n_episodes)
    nav_tot = max(1, sum(nav_counts))
    flt_tot = max(1, sum(flight_counts))
    return {
        "episodes": n_episodes,
        "temp": temp,
        "engagement_pct": round(eng_pct, 2),
        "outcomes": outcomes,
        "mean_steps": round(steps_sum / max(1, n_episodes), 1),
        "nav_dist_pct": {NAV_NAMES_RU[i]: round(100.0 * nav_counts[i] / nav_tot, 1) for i in range(len(NAV_NAMES_RU))},
        "flight_dist_pct": {FLIGHT_NAMES_RU[i]: round(100.0 * flight_counts[i] / flt_tot, 1) for i in range(len(FLIGHT_NAMES_RU))},
    }


def main() -> int:
    torch.manual_seed(20261216)
    np.random.seed(20261216)
    random.seed(20261216)

    world = P6WorldGeometry()
    n_envs = 8
    rollout_steps = 160
    updates = 220
    envs = [P6HunterMultiFloorEnv(world, seed=100 + i) for i in range(n_envs)]
    obs_buf = np.stack([e.reset() for e in envs], axis=0)

    model = ActorCriticHunterPPO()
    opt = torch.optim.Adam(model.parameters(), lr=3.5e-4)
    gamma, gae_lam, clip_eps = 0.99, 0.95, 0.20

    best_score = -1.0
    best_state = None
    best_eval = None

    for upd in range(1, updates + 1):
        b_obs = np.zeros((rollout_steps, n_envs, P6HunterMultiFloorEnv.OBS_DIM), dtype=np.float32)
        b_nav = np.zeros((rollout_steps, n_envs), dtype=np.int64)
        b_flt = np.zeros((rollout_steps, n_envs), dtype=np.int64)
        b_logp = np.zeros((rollout_steps, n_envs), dtype=np.float32)
        b_rew = np.zeros((rollout_steps, n_envs), dtype=np.float32)
        b_done = np.zeros((rollout_steps, n_envs), dtype=np.float32)
        b_val = np.zeros((rollout_steps, n_envs), dtype=np.float32)

        model.eval()
        with torch.no_grad():
            for t in range(rollout_steps):
                x = torch.from_numpy(obs_buf)
                l_nav, l_flt, val = model(x)
                d_nav = torch.distributions.Categorical(logits=l_nav)
                d_flt = torch.distributions.Categorical(logits=l_flt)
                a_nav = d_nav.sample()
                a_flt = d_flt.sample()
                lp = d_nav.log_prob(a_nav) + d_flt.log_prob(a_flt)

                b_obs[t] = obs_buf
                b_nav[t] = a_nav.numpy()
                b_flt[t] = a_flt.numpy()
                b_logp[t] = lp.numpy()
                b_val[t] = val.numpy()

                next_obs = np.zeros_like(obs_buf)
                for i, e in enumerate(envs):
                    o_i, r_i, done_i, _ = e.step(int(a_nav[i].item()), int(a_flt[i].item()))
                    b_rew[t, i] = r_i * 0.05
                    b_done[t, i] = 1.0 if done_i else 0.0
                    next_obs[i] = e.reset() if done_i else o_i
                obs_buf = next_obs

            _, _, last_val = model(torch.from_numpy(obs_buf))
            last_val_np = last_val.numpy()

        # GAE
        adv = np.zeros_like(b_rew)
        last_gae = np.zeros(n_envs, dtype=np.float32)
        for t in reversed(range(rollout_steps)):
            nxt_non_term = 1.0 - b_done[t]
            nxt_val = last_val_np if t == rollout_steps - 1 else b_val[t + 1]
            delta = b_rew[t] + gamma * nxt_val * nxt_non_term - b_val[t]
            last_gae = delta + gamma * gae_lam * nxt_non_term * last_gae
            adv[t] = last_gae
        ret = adv + b_val

        flat_obs = torch.from_numpy(b_obs.reshape(-1, P6HunterMultiFloorEnv.OBS_DIM))
        flat_nav = torch.from_numpy(b_nav.reshape(-1))
        flat_flt = torch.from_numpy(b_flt.reshape(-1))
        flat_old_lp = torch.from_numpy(b_logp.reshape(-1))
        flat_adv = torch.from_numpy(adv.reshape(-1))
        flat_adv = (flat_adv - flat_adv.mean()) / (flat_adv.std() + 1e-8)
        flat_ret = torch.from_numpy(ret.reshape(-1))

        model.train()
        n_total = flat_obs.shape[0]
        bs = 256
        ent_coef = max(0.004, 0.020 * (1.0 - upd / float(updates)))
        for _ in range(4):
            perm = torch.randperm(n_total)
            for s0 in range(0, n_total, bs):
                idx = perm[s0 : s0 + bs]
                l_nav, l_flt, v = model(flat_obs[idx])
                d_nav = torch.distributions.Categorical(logits=l_nav)
                d_flt = torch.distributions.Categorical(logits=l_flt)
                new_lp = d_nav.log_prob(flat_nav[idx]) + d_flt.log_prob(flat_flt[idx])
                ratio = torch.exp(new_lp - flat_old_lp[idx])
                s1 = ratio * flat_adv[idx]
                s2 = torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps) * flat_adv[idx]
                pi_loss = -torch.min(s1, s2).mean()
                v_loss = 0.5 * F.mse_loss(v, flat_ret[idx])
                ent = (d_nav.entropy() + d_flt.entropy()).mean()
                loss = pi_loss + v_loss - ent_coef * ent
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 0.5)
                opt.step()

        if upd % 20 == 0 or upd == updates:
            ev_s = evaluate_policy(model, world, n_episodes=50, temp=0.20, seed=900 + upd)
            ev_det = evaluate_policy(model, world, n_episodes=50, temp=0.0, seed=900 + upd)
            active_nav_arms = sum(1 for v in ev_s["nav_dist_pct"].values() if v > 0.0)
            has_both_stairs = (ev_s["nav_dist_pct"].get("ЛЕСТНИЦА ВВЕРХ (+1 ЭТ.)", 0.0) > 0.0) and (ev_s["nav_dist_pct"].get("ЛЕСТНИЦА ВНИЗ (-1 ЭТ.)", 0.0) > 0.0)
            has_room_check = ev_s["nav_dist_pct"].get("ОСМОТР КОМНАТ / 2-Й ПОДЪЕЗД", 0.0) > 0.0
            joint_eng = 0.5 * ev_s["engagement_pct"] + 0.5 * ev_det["engagement_pct"]
            print(
                f"[UPD {upd:3d}/{updates}] eng(T=0.20)={ev_s['engagement_pct']:5.1f}% "
                f"eng(argmax)={ev_det['engagement_pct']:5.1f}% "
                f"active_nav={active_nav_arms}/7 stairs_up_dn={has_both_stairs} outcomes={ev_s['outcomes']}",
                flush=True,
            )
            score = joint_eng + 1.5 * float(active_nav_arms) + (5.0 if (has_both_stairs and has_room_check) else 0.0)
            if score >= best_score:
                best_score = score
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
                best_eval = {"sample": ev_s, "deterministic": ev_det}

    if best_state is not None:
        model.load_state_dict(best_state)
    final_eval_s = evaluate_policy(model, world, n_episodes=50, temp=0.20, seed=2026)
    final_eval_det = evaluate_policy(model, world, n_episodes=50, temp=0.0, seed=2026)

    CKPT_OUT.parent.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), CKPT_OUT)
    exported = export_policy_json(model)
    exported["benchmark_50ep_temp020"] = final_eval_s
    exported["benchmark_50ep_argmax"] = final_eval_det

    for out_p in (WEIGHTS_OUT_A, WEIGHTS_OUT_B):
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(exported, ensure_ascii=False, indent=2), encoding="utf-8")

    REPORT_OUT.parent.mkdir(parents=True, exist_ok=True)
    REPORT_OUT.write_text(json.dumps({"eval_temp020": final_eval_s, "eval_argmax": final_eval_det}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("HUNTER_PPO_EXPORT_OK=" + json.dumps({"eval_temp020": final_eval_s, "eval_argmax": final_eval_det}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
