# -*- coding: utf-8 -*-
"""
Realistic Recon-Drone Artillery Fire-Control & Adjustment System (`recon_artillery_fire_control.py`):
Strictly neural-gated on YOLOv8 tactical classes (`soldier`, `aa_system`, `pickup_aa`, `minigun`, `stugna_p`).

Realism mechanics (never a guaranteed 100% laser hit):
  1. Neural Gate: requires an active YOLOv8 detection under/near the drone reticle belonging to one
     of the 5 tactical classes (`highrise_9`, `wide_building`, `key_building`, `district_p6` are rejected).
  2. Photogrammetric Ray Aiming: casts a 5-ray bundle through the locked YOLO box onto real world
     geometry (buildings, roofs, streets), without reading ground-truth actor coordinates.
  3. Elliptical Dispersion (CEP) & Observation Quality: 122mm D-30 range dispersion (`sigma_along`) >
     azimuth dispersion (`sigma_cross`), scaled by drone zoom, slant range, and gimbal pitch.
  4. Fire Adjustment Doctrine (`Пристрелка` -> `Корректировка` -> `Беглый на поражение`):
     - Stage 0 (1 ranging shell): large systematic + random error (~16-24 m CEP50).
     - Stage 1 (3 shells): observed correction cuts 72% of bias + battery sheaf scatter (~7-11 m CEP50).
     - Stage 2+ (4 shells): rapid fire for effect with irreducible howitzer scatter (~5-8 m CEP50).
  5. Steep 3D Terminal Descent: shells that overshoot a parapet/roof realistically plunge to the courtyard
     below or impact building facades (punching BC2 arch breaches).
  6. 3D LOS-Shielded Blast & Stochastic Fragmentation: roofs and walls shield lower floors/behind cover;
     fragment hits beyond lethal core blast radius roll probabilistically by distance and armor/cover.
"""

from __future__ import annotations

import math
import random
import time
from typing import Dict, List, Optional, Tuple

try:
    import unreal
except ImportError:
    unreal = None

try:
    import p6_sandbox_setup as _p6_setup
except Exception:
    _p6_setup = None


ALLOWED_ARTY_CLASSES = (
    "soldier",
    "aa_system",
    "pickup_aa",
    "minigun",
    "stugna_p",
)
ALLOWED_ARTY_SET = set(ALLOWED_ARTY_CLASSES)

CLS_RU: Dict[str, str] = {
    "soldier": "СОЛДАТ",
    "aa_system": "ПВО",
    "pickup_aa": "ПИКАП ПВО",
    "minigun": "МИНИГАН",
    "stugna_p": "СТУГНА-П",
}

STAGE_RU: Dict[int, str] = {
    0: "ПРИСТРЕЛКА БАТАРЕИ",
    1: "КОРРЕКТИРОВКА ВЕЕРА #1",
    2: "БЕГЛЫЙ НА ПОРАЖЕНИЕ",
}


def _compass_ru(dx_m: float, dy_m: float) -> str:
    """8-wind compass direction of shell miss relative to target in UE4 XY."""
    if math.hypot(dx_m, dy_m) < 1.5:
        return "В ЦЕЛЬ"
    ang = math.degrees(math.atan2(dy_m, dx_m))
    dirs = ("В", "ЮВ", "Ю", "ЮЗ", "З", "СЗ", "С", "СВ")
    idx = int(((ang + 22.5) % 360.0) // 45.0)
    return dirs[idx % 8]


class ReconArtilleryFireControl:
    """Neural-gated 122mm battery fire direction, elliptical dispersion & BDA for Recon Drone."""

    BATTERY_REL_XYZ = (31500.0, -28500.0, 420.0)
    MIN_CONF = 0.16
    LOCK_TTL_S = 1.45
    COOLDOWN_S = 5.5
    ADJUST_WINDOW_S = 90.0
    ADJUST_RADIUS_CM = 14000.0

    def __init__(self, drone=None, seed: Optional[int] = None):
        self.drone = drone
        self.rt = getattr(drone, "rt", None) if drone else None
        self.w_sim = getattr(drone, "w_sim", None) if drone else None
        self.sx = float(getattr(drone, "sx", 0.0)) if drone else 0.0
        self.sy = float(getattr(drone, "sy", 0.0)) if drone else 0.0
        self.sz = float(getattr(drone, "sz", 0.0)) if drone else 0.0
        self.rng = random.Random(seed) if seed is not None else random.Random()

        self.sim_time = 0.0
        self.cooldown_t = 0.0
        self.mission_seq = 0

        self.yolo_lock: Optional[dict] = None
        self.yolo_targets: List[dict] = []
        self.yolo_lock_ttl = 0.0

        self.last_aim_xy: Optional[Tuple[float, float]] = None
        self.last_mission_t = -999.0
        self.last_stage = -1
        self.bias_along_m = 0.0
        self.bias_cross_m = 0.0

        self.active_shells: List[dict] = []
        self.active_missions: List[dict] = []
        self.total_shots_fired = 0
        self.total_impacts = 0
        self.total_kills = 0
        self.total_damaged = 0
        self.total_suppressed = 0
        self._supp_tick_acc = 0.0
        self.last_bda_ru = "Наведите камеру на цели ИИ (СОЛДАТ / ПВО / ПИКАП / МИНИГАН / СТУГНА-П)"
        self.last_status_ok = True
        self._cached_pool_ignores: Optional[list] = None
        self._last_flight_sfx_t = -10.0
        self._last_whistle_sfx_t = -10.0
        self._last_rubble_sfx_t = -10.0
        self._sfx_var_seq = 0
        self.last_impact_sfx_key = ""

    def reset(self) -> None:
        self.sim_time = 0.0
        self.cooldown_t = 0.0
        self.yolo_lock = None
        self.yolo_targets = []
        self.yolo_lock_ttl = 0.0
        self.last_aim_xy = None
        self.last_mission_t = -999.0
        self.last_stage = -1
        self.bias_along_m = 0.0
        self.bias_cross_m = 0.0
        for sh in self.active_shells:
            self._release_munition_actor(sh.get("act"))
        self.active_shells.clear()
        self.active_missions.clear()
        self.total_shots_fired = 0
        self.total_impacts = 0
        self.total_kills = 0
        self.total_damaged = 0
        self.total_suppressed = 0
        self._supp_tick_acc = 0.0
        self.last_bda_ru = "Наведите камеру на цели ИИ (СОЛДАТ / ПВО / ПИКАП / МИНИГАН / СТУГНА-П)"
        self.last_status_ok = True
        self._cached_pool_ignores = None
        self._last_flight_sfx_t = -10.0
        self._last_whistle_sfx_t = -10.0
        self._last_rubble_sfx_t = -10.0
        self._sfx_var_seq = 0
        self.last_impact_sfx_key = ""

    def battery_xyz(self) -> Tuple[float, float, float]:
        return (
            self.BATTERY_REL_XYZ[0] + self.sx,
            self.BATTERY_REL_XYZ[1] + self.sy,
            self.BATTERY_REL_XYZ[2] + self.sz,
        )

    def gun_basis_2d(self, target_xy_cm: Tuple[float, float]) -> Tuple[Tuple[float, float], Tuple[float, float]]:
        gx, gy, _ = self.battery_xyz()
        dx = float(target_xy_cm[0]) - gx
        dy = float(target_xy_cm[1]) - gy
        d = max(1.0, math.hypot(dx, dy))
        u_along = (dx / d, dy / d)
        u_cross = (-u_along[1], u_along[0])
        return u_along, u_cross

    def update_yolo_lock(self, msg: Optional[dict]) -> bool:
        """Accepts multi-target YOLOv8 tactical lock state from FPSDefenseHUD; rejects non-tactical classes."""
        if not isinstance(msg, dict) or (not msg.get("locked")):
            self.yolo_lock = None
            self.yolo_targets = []
            self.yolo_lock_ttl = 0.0
            return False

        raw_list = msg.get("targets") if isinstance(msg.get("targets"), list) and msg.get("targets") else [msg]
        parsed: List[dict] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            cls_nm = str(item.get("cls", "")).strip()
            try:
                conf = float(item.get("conf", 0.0))
            except Exception:
                conf = 0.0
            if (cls_nm not in ALLOWED_ARTY_SET) or (conf < self.MIN_CONF):
                continue
            u1 = float(item.get("u1", 0.48))
            v1 = float(item.get("v1", 0.48))
            u2 = float(item.get("u2", 0.52))
            v2 = float(item.get("v2", 0.52))
            u_cx = float(item.get("u_cx", 0.5 * (u1 + u2)))
            v_cy = float(item.get("v_cy", 0.5 * (v1 + v2)))
            parsed_it = {
                "cls": cls_nm,
                "label": str(item.get("label") or CLS_RU.get(cls_nm, cls_nm)),
                "conf": round(conf, 3),
                "u_cx": max(0.02, min(0.98, u_cx)),
                "v_cy": max(0.02, min(0.98, v_cy)),
                "u1": u1,
                "v1": v1,
                "u2": u2,
                "v2": v2,
            }
            w_xyz = item.get("world_xyz")
            if isinstance(w_xyz, (list, tuple)) and len(w_xyz) == 3:
                parsed_it["world_xyz"] = (float(w_xyz[0]), float(w_xyz[1]), float(w_xyz[2]))
            parsed.append(parsed_it)

        if not parsed:
            self.yolo_lock = None
            self.yolo_targets = []
            self.yolo_lock_ttl = 0.0
            return False

        self.yolo_targets = parsed[:12]
        self.yolo_lock = self.yolo_targets[0]
        self.yolo_lock_ttl = self.LOCK_TTL_S
        return True

    def has_valid_yolo_lock(self) -> bool:
        return bool(
            self.yolo_lock
            and self.yolo_targets
            and self.yolo_lock_ttl > 0.0
            and (self.yolo_lock.get("cls") in ALLOWED_ARTY_SET)
            and float(self.yolo_lock.get("conf", 0.0)) >= self.MIN_CONF
        )

    def predict_next_stage(self, aim_xy_cm: Optional[Tuple[float, float]] = None, sim_time_s: Optional[float] = None) -> int:
        now_s = self.sim_time if sim_time_s is None else float(sim_time_s)
        if (self.last_aim_xy is None) or ((now_s - self.last_mission_t) > self.ADJUST_WINDOW_S):
            return 0
        if aim_xy_cm is not None:
            d_cm = math.hypot(float(aim_xy_cm[0]) - self.last_aim_xy[0], float(aim_xy_cm[1]) - self.last_aim_xy[1])
            if d_cm > self.ADJUST_RADIUS_CM:
                return 0
        return min(2, max(0, self.last_stage + 1))

    @staticmethod
    def observation_uncertainty_mult(zoom: float, slant_range_m: float, pitch_deg: float) -> float:
        """Steeper look-down angle + higher zoom optical compression = cleaner standoff coordinates."""
        z_clamped = max(1.0, min(10.0, float(zoom)))
        z_norm = (z_clamped - 1.0) / 9.0
        z_term = 0.88 - 0.042 * z_clamped
        range_scale = 1.0 - 0.72 * z_norm
        r_term = 0.00042 * max(0.0, float(slant_range_m) - 80.0) * range_scale
        shallow_pen = (0.12 * range_scale) if abs(float(pitch_deg)) < 14.0 else 0.0
        return max(0.46, min(1.15, z_term + r_term + shallow_pen))

    def compute_salvo_offsets_m(
        self,
        aim_xy_cm: Tuple[float, float],
        zoom: float = 1.0,
        slant_range_m: float = 160.0,
        pitch_deg: float = -24.0,
        sim_time_s: Optional[float] = None,
    ) -> dict:
        """
        Pure ballistics solver computing fire stage + realistic elliptical (along, cross) offsets in meters.
        Safe to invoke headlessly without UE4 for statistical validation.
        """
        now_s = self.sim_time if sim_time_s is None else float(sim_time_s)
        stage = self.predict_next_stage(aim_xy_cm=aim_xy_cm, sim_time_s=now_s)
        obs_mult = self.observation_uncertainty_mult(zoom, slant_range_m, pitch_deg)

        if stage == 0:
            n_shells = 2
            self.bias_along_m = self.rng.gauss(0.0, 5.4) * obs_mult
            self.bias_cross_m = self.rng.gauss(0.0, 3.2) * obs_mult
            sig_a = 3.2 * obs_mult
            sig_c = 2.0 * obs_mult
        elif stage == 1:
            n_shells = 6
            self.bias_along_m = self.bias_along_m * 0.24 + self.rng.gauss(0.0, 1.7) * obs_mult
            self.bias_cross_m = self.bias_cross_m * 0.24 + self.rng.gauss(0.0, 1.1) * obs_mult
            sig_a = 3.4 * math.sqrt(obs_mult)
            sig_c = 2.2 * math.sqrt(obs_mult)
        else:
            n_shells = 10
            self.bias_along_m = self.bias_along_m * 0.22 + self.rng.gauss(0.0, 0.95) * math.sqrt(obs_mult)
            self.bias_cross_m = self.bias_cross_m * 0.22 + self.rng.gauss(0.0, 0.65) * math.sqrt(obs_mult)
            sig_a = 2.5 * (0.85 + 0.15 * obs_mult)
            sig_c = 1.7 * (0.85 + 0.15 * obs_mult)

        offsets_m: List[Tuple[float, float]] = []
        for _ in range(n_shells):
            da = self.bias_along_m + self.rng.gauss(0.0, sig_a)
            dc = self.bias_cross_m + self.rng.gauss(0.0, sig_c)
            offsets_m.append((da, dc))

        self.last_aim_xy = (float(aim_xy_cm[0]), float(aim_xy_cm[1]))
        self.last_mission_t = now_s
        self.last_stage = stage

        return {
            "stage": stage,
            "stage_ru": STAGE_RU.get(stage, "ОГОНЬ"),
            "n_shells": n_shells,
            "obs_mult": obs_mult,
            "offsets_m": offsets_m,
        }

    def compute_group_salvo_offsets_m(
        self,
        aimpoints_xyz: List[Tuple[float, float, float]],
        zoom: float = 1.0,
        slant_range_m: float = 160.0,
        pitch_deg: float = -24.0,
        sim_time_s: Optional[float] = None,
        drone_assisted: bool = False,
    ) -> dict:
        """
        Computes battery sheaf fire plan distributed across ALL visible YOLOv8 aimpoint clusters,
        with shared systematic laying error + per-gun scatter (never an instant one-shot wipeout).
        """
        k_pts = max(1, len(aimpoints_xyz))
        cx_cm = sum(float(p[0]) for p in aimpoints_xyz) / float(k_pts)
        cy_cm = sum(float(p[1]) for p in aimpoints_xyz) / float(k_pts)
        now_s = self.sim_time if sim_time_s is None else float(sim_time_s)
        stage = self.predict_next_stage(aim_xy_cm=(cx_cm, cy_cm), sim_time_s=now_s)
        obs_mult = self.observation_uncertainty_mult(zoom, slant_range_m, pitch_deg)
        if drone_assisted:
            obs_mult = max(0.36, obs_mult * 0.78)

        if stage == 0:
            n_shells = 2
            self.bias_along_m = self.rng.gauss(0.0, 5.0) * obs_mult
            self.bias_cross_m = self.rng.gauss(0.0, 3.0) * obs_mult
            sig_a = 3.1 * obs_mult
            sig_c = 1.9 * obs_mult
        elif stage == 1:
            n_shells = max(5, min(10, k_pts + 3)) if drone_assisted else max(5, min(10, k_pts + max(2, k_pts // 2)))
            self.bias_along_m = self.bias_along_m * 0.22 + self.rng.gauss(0.0, 1.4) * obs_mult
            self.bias_cross_m = self.bias_cross_m * 0.22 + self.rng.gauss(0.0, 0.95) * obs_mult
            sig_a = 2.8 * math.sqrt(obs_mult)
            sig_c = 1.8 * math.sqrt(obs_mult)
        else:
            n_shells = max(7, min(12, 2 * k_pts + 2)) if drone_assisted else max(7, min(12, 2 * k_pts))
            self.bias_along_m = self.bias_along_m * 0.20 + self.rng.gauss(0.0, 0.85) * math.sqrt(obs_mult)
            self.bias_cross_m = self.bias_cross_m * 0.20 + self.rng.gauss(0.0, 0.60) * math.sqrt(obs_mult)
            sig_a = 2.1 * (0.85 + 0.15 * obs_mult)
            sig_c = 1.4 * (0.85 + 0.15 * obs_mult)

        plan: List[Tuple[int, float, float]] = []
        for idx_s in range(n_shells):
            tgt_idx = idx_s % k_pts
            da = self.bias_along_m + self.rng.gauss(0.0, sig_a)
            dc = self.bias_cross_m + self.rng.gauss(0.0, sig_c)
            plan.append((tgt_idx, da, dc))

        self.last_aim_xy = (cx_cm, cy_cm)
        self.last_mission_t = now_s
        self.last_stage = stage
        return {
            "stage": stage,
            "stage_ru": STAGE_RU.get(stage, "ОГОНЬ"),
            "n_shells": n_shells,
            "obs_mult": obs_mult,
            "centroid_xy_cm": (cx_cm, cy_cm),
            "plan": plan,
        }

    def _ray_from_uv(self, u: float, v: float) -> Tuple[float, float, float]:
        cf, cr, cu = self.drone._cam_basis()
        vfov_deg, aspect = self.drone._current_vfov_and_aspect()
        tan_v = math.tan(math.radians(0.5 * vfov_deg))
        tan_h = tan_v * aspect
        sx = (2.0 * float(u) - 1.0) * tan_h
        sy = (1.0 - 2.0 * float(v)) * tan_v
        dx = cf[0] + cr[0] * sx + cu[0] * sy
        dy = cf[1] + cr[1] * sx + cu[1] * sy
        dz = cf[2] + cr[2] * sx + cu[2] * sy
        n = max(1e-6, math.sqrt(dx * dx + dy * dy + dz * dz))
        return (dx / n, dy / n, dz / n)

    def _get_world_only_ignores(self) -> list:
        """Ignores drone, FPS weapons & collidable P6Sandbox unit meshes so rays resolve true roofs/walls/ground."""
        if self._cached_pool_ignores is None:
            pool_ig = list(self.drone._get_trace_ignores()) if self.drone else []
            seen = {id(a) for a in pool_ig if a}
            if self.w_sim and unreal is not None:
                try:
                    for act in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.Actor):
                        if not act or id(act) in seen:
                            continue
                        try:
                            if not act.get_actor_enable_collision():
                                continue
                        except Exception:
                            pass
                        ts = {str(t) for t in act.tags}
                        nm = act.get_name()
                        if (
                            ("P6Sandbox" in ts)
                            or ("VFX60Pool" in ts)
                            or ("DefPool" in ts)
                            or ("DefFPS" in ts)
                            or nm.startswith("Pripyat_Trees_")
                            or nm.startswith("Pripyat_Grass_")
                        ):
                            pool_ig.append(act)
                            seen.add(id(act))
                except Exception:
                    pass
            self._cached_pool_ignores = pool_ig
        return self._cached_pool_ignores

    def _get_aim_ray_ignores(self) -> list:
        """Ignores player/drone plus culled foliage so long standoff rays trace buildings/units cleanly."""
        if self.drone and hasattr(self.drone, "_get_long_ray_ignores"):
            return list(self.drone._get_long_ray_ignores())
        return list(self.drone._get_trace_ignores()) if self.drone else []

    def resolve_aimpoint_from_yolo_box(self, lock_dict: dict) -> Optional[Tuple[float, float, float]]:
        """Photogrammetric 5-ray bundle through the YOLO box center/inner corners to measure world XYZ."""
        w_xyz = lock_dict.get("world_xyz")
        if isinstance(w_xyz, (list, tuple)) and len(w_xyz) == 3:
            return (float(w_xyz[0]), float(w_xyz[1]), float(w_xyz[2]))
        if (unreal is None) or (not self.drone) or (not self.w_sim):
            return None

        u_cx = float(lock_dict.get("u_cx", 0.5))
        v_cy = float(lock_dict.get("v_cy", 0.5))
        du = max(0.008, min(0.08, 0.20 * abs(float(lock_dict.get("u2", u_cx)) - float(lock_dict.get("u1", u_cx)))))
        dv = max(0.008, min(0.08, 0.20 * abs(float(lock_dict.get("v2", v_cy)) - float(lock_dict.get("v1", v_cy)))))

        uv_samples = (
            (u_cx, v_cy),
            (max(0.02, min(0.98, u_cx - du)), max(0.02, min(0.98, v_cy - dv))),
            (max(0.02, min(0.98, u_cx + du)), max(0.02, min(0.98, v_cy - dv))),
            (max(0.02, min(0.98, u_cx - du)), max(0.02, min(0.98, v_cy + dv))),
            (max(0.02, min(0.98, u_cx + du)), max(0.02, min(0.98, v_cy + dv))),
        )

        # Include unit meshes on the aiming ray while ignoring foreground pine trees so 700m silhouettes anchor cleanly
        ignores = self._get_aim_ray_ignores()
        cx0, cy0, cz0 = self.drone.x, self.drone.y, self.drone.z
        max_d = 185000.0
        best_hit = None
        best_dist = 1e18

        for su, sv in uv_samples:
            rdir = self._ray_from_uv(su, sv)
            h = unreal.SystemLibrary.line_trace_single(
                self.w_sim,
                unreal.Vector(cx0, cy0, cz0),
                unreal.Vector(cx0 + rdir[0] * max_d, cy0 + rdir[1] * max_d, cz0 + rdir[2] * max_d),
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False,
                ignores,
                unreal.DrawDebugTrace.NONE,
                True,
            )
            if h:
                hp = h.to_tuple()[5]
                d_cm = math.sqrt((hp.x - cx0) ** 2 + (hp.y - cy0) ** 2 + (hp.z - cz0) ** 2)
                if 800.0 <= d_cm <= 185000.0 and d_cm < best_dist:
                    best_dist = d_cm
                    best_hit = (float(hp.x), float(hp.y), float(hp.z))

        if best_hit is not None:
            return best_hit

        # Fallback: flat ground projection along center ray if ray skimmed sky/edge
        r0 = self._ray_from_uv(u_cx, v_cy)
        if r0[2] < -0.02 and self.rt:
            gz = self.rt._fast_ground_z(cx0, cy0)
            t_g = max(500.0, min(165000.0, (gz - cz0) / r0[2]))
            tx = cx0 + r0[0] * t_g
            ty = cy0 + r0[1] * t_g
            return (tx, ty, self.rt._fast_ground_z(tx, ty))
        return None

    def _trace_incoming_shell(
        self,
        nom_x: float,
        nom_y: float,
        nom_z: float,
        u_along: Tuple[float, float],
        ignores: list,
    ) -> Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float], object, Optional[Tuple[float, float, float]]]:
        """Traces a steep ~68.4 deg descending trajectory so high-rise towers don't mask inner courtyards."""
        ux, uy = u_along
        # Start 62 m above target altitude and 24.5 m back along gun-target azimuth (~68.4 deg terminal plunge)
        start_xyz = (nom_x - ux * 2450.0, nom_y - uy * 2450.0, nom_z + 6200.0)
        end_xyz = (nom_x + ux * 2650.0, nom_y + uy * 2650.0, -900.0 + self.sz)

        vel_x = end_xyz[0] - start_xyz[0]
        vel_y = end_xyz[1] - start_xyz[1]
        vel_z = end_xyz[2] - start_xyz[2]

        h = unreal.SystemLibrary.line_trace_single(
            self.w_sim,
            unreal.Vector(*start_xyz),
            unreal.Vector(*end_xyz),
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False,
            ignores,
            unreal.DrawDebugTrace.NONE,
            True,
        )
        if h:
            tup = h.to_tuple()
            hp = tup[5]
            hn = tup[7]
            if float(hp.z) > (nom_z + 900.0):
                start_hi = (nom_x - ux * 680.0, nom_y - uy * 680.0, nom_z + 6800.0)
                end_hi = (nom_x + ux * 740.0, nom_y + uy * 740.0, -900.0 + self.sz)
                h_hi = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(*start_hi),
                    unreal.Vector(*end_hi),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                if h_hi:
                    tup2 = h_hi.to_tuple()
                    hp2 = tup2[5]
                    hn2 = tup2[7]
                    if abs(float(hp2.z) - nom_z) < abs(float(hp.z) - nom_z):
                        v_hi = (end_hi[0] - start_hi[0], end_hi[1] - start_hi[1], end_hi[2] - start_hi[2])
                        return start_hi, (float(hp2.x), float(hp2.y), float(hp2.z)), (float(hn2.x), float(hn2.y), float(hn2.z)), tup2, v_hi
            imp_xyz = (float(hp.x), float(hp.y), float(hp.z))
            norm_xyz = (float(hn.x), float(hn.y), float(hn.z))
            return start_xyz, imp_xyz, norm_xyz, tup, (vel_x, vel_y, vel_z)

        fl_z = self.rt._fast_ground_z(nom_x, nom_y) if self.rt else (0.0 + self.sz)
        return start_xyz, (nom_x, nom_y, fl_z), (0.0, 0.0, 1.0), None, (vel_x, vel_y, vel_z)

    def _borrow_munition_actor(self):
        if (not self.rt) or (not getattr(self.rt, "destr_eng", None)):
            return None
        pool = getattr(self.rt.destr_eng, "pool_mun", [])
        in_use = {id(sh.get("act")) for sh in self.active_shells if sh.get("act")}
        for a in pool:
            if a and (id(a) not in in_use):
                return a
        return None

    def _release_munition_actor(self, act) -> None:
        if act and self.rt:
            try:
                self.rt._hide(act)
            except Exception:
                pass

    def _play_sfx(self, key: str) -> None:
        fps = getattr(self.drone, "fps", None) if self.drone else None
        aud = getattr(fps, "audio", None) if fps else None
        if aud:
            try:
                aud.play(key)
            except Exception:
                pass

    def _set_banner(self, text: str, dur: float = 2.6) -> None:
        fps = getattr(self.drone, "fps", None) if self.drone else None
        if fps:
            try:
                fps.set_banner(text, dur)
            except Exception:
                pass

    def _log(self, msg: str) -> None:
        if self.rt:
            try:
                self.rt._log(msg)
            except Exception:
                pass

    def request_fire_mission(self, is_enemy_bot: bool = False) -> dict:
        """
        Triggers a realistic multi-target 122mm battery sheaf salvo engaging ALL YOLOv8-confirmed
        tactical targets currently in view ({soldier, aa_system, pickup_aa, minigun, stugna_p}).
        """
        if not self.has_valid_yolo_lock():
            self._play_sfx("arty_radio_deny")
            self.last_status_ok = False
            msg_ru = "ОГОНЬ ЗАПРЕЩЁН: ИИ не подтвердил цели (СОЛДАТ / ПВО / ПИКАП / МИНИГАН / СТУГНА-П)"
            self.last_bda_ru = msg_ru
            self._set_banner(msg_ru, 2.5)
            return {"ok": False, "reason": "no_yolo_lock", "message": msg_ru}

        if self.cooldown_t > 0.0:
            self._play_sfx("arty_radio_deny")
            self.last_status_ok = False
            msg_ru = f"Батарея Д-30 перезаряжается / наводится ({self.cooldown_t:.1f} с)..."
            self._set_banner(msg_ru, 1.5)
            return {"ok": False, "reason": "cooldown", "cooldown_s": round(self.cooldown_t, 2)}

        locks = list(self.yolo_targets) if self.yolo_targets else [dict(self.yolo_lock)]
        prio_map = {"pickup_aa": 0, "aa_system": 1, "stugna_p": 2, "minigun": 3, "soldier": 4}
        locks.sort(key=lambda b: (prio_map.get(str(b.get("cls", "")), 5), -float(b.get("conf", 0.0))))

        aimpoints_xyz: List[Tuple[float, float, float]] = []
        aim_locks: List[dict] = []
        for lk in locks:
            pt = self.resolve_aimpoint_from_yolo_box(lk)
            if pt is None:
                continue
            too_close = False
            for ex in aimpoints_xyz:
                d_cm = math.sqrt((pt[0] - ex[0]) ** 2 + (pt[1] - ex[1]) ** 2 + (pt[2] - ex[2]) ** 2)
                if d_cm < 350.0:
                    too_close = True
                    break
            if too_close:
                continue
            aimpoints_xyz.append(pt)
            aim_locks.append(lk)
            if len(aimpoints_xyz) >= 8:
                break

        if not aimpoints_xyz:
            self._play_sfx("arty_radio_deny")
            self.last_status_ok = False
            return {"ok": False, "reason": "no_los_range"}

        cx_cm = sum(p[0] for p in aimpoints_xyz) / float(len(aimpoints_xyz))
        cy_cm = sum(p[1] for p in aimpoints_xyz) / float(len(aimpoints_xyz))
        cz_cm = sum(p[2] for p in aimpoints_xyz) / float(len(aimpoints_xyz))
        centroid_xyz = (cx_cm, cy_cm, cz_cm)
        slant_m = (
            math.sqrt((cx_cm - self.drone.x) ** 2 + (cy_cm - self.drone.y) ** 2 + (cz_cm - self.drone.z) ** 2) * 0.01
            if self.drone else 180.0
        )
        zoom = float(getattr(self.drone, "cur_zoom", 1.0)) if self.drone else 1.0
        pitch_deg = float(getattr(self.drone, "pitch", -24.0)) if self.drone else -24.0

        salvo = self.compute_group_salvo_offsets_m(
            aimpoints_xyz=aimpoints_xyz,
            zoom=zoom,
            slant_range_m=slant_m,
            pitch_deg=pitch_deg,
            sim_time_s=self.sim_time,
            drone_assisted=bool(is_enemy_bot),
        )

        u_along, u_cross = self.gun_basis_2d((cx_cm, cy_cm))
        gx, gy, _gz = self.battery_xyz()
        gun_dist_m = math.hypot(cx_cm - gx, cy_cm - gy) * 0.01
        tof_s = max(2.9, min(4.3, 2.45 + gun_dist_m * 0.0022))

        ignores = self._get_world_only_ignores()
        self.mission_seq += 1
        mid = self.mission_seq
        lead_lock = aim_locks[0]
        mission = {
            "id": mid,
            "is_enemy_bot": bool(is_enemy_bot),
            "cls": lead_lock["cls"],
            "cls_ru": CLS_RU.get(lead_lock["cls"], lead_lock["label"]),
            "conf": lead_lock["conf"],
            "n_targets": len(locks),
            "n_aimpoints": len(aimpoints_xyz),
            "stage": salvo["stage"],
            "stage_ru": salvo["stage_ru"],
            "n_shells": salvo["n_shells"],
            "landed": 0,
            "kills": 0,
            "damaged": 0,
            "suppressed": 0,
            "aim_xyz": centroid_xyz,
            "aimpoints_xyz": aimpoints_xyz,
            "miss_list_m": [],
            "last_dx_m": 0.0,
            "last_dy_m": 0.0,
        }
        self.active_missions.append(mission)
        kf = getattr(self.rt, "kill_feed", None) if self.rt else None
        if kf is not None:
            kf.start_salvo(
                "ARTY",
                mid,
                salvo["n_shells"],
                stage_ru=salvo["stage_ru"],
                team=("ENEMY" if is_enemy_bot else "FRIENDLY"),
            )

        delay_acc = 1.55
        for idx_s, (tgt_idx, da_m, dc_m) in enumerate(salvo["plan"]):
            if idx_s > 0:
                delay_acc += self.rng.uniform(0.26, 0.52)
            ax, ay, az = aimpoints_xyz[tgt_idx]
            u_a, u_c = self.gun_basis_2d((ax, ay))
            off_x_cm = (u_a[0] * da_m + u_c[0] * dc_m) * 100.0
            off_y_cm = (u_a[1] * da_m + u_c[1] * dc_m) * 100.0
            nom_x = ax + off_x_cm
            nom_y = ay + off_y_cm
            sh_act = self._borrow_munition_actor()
            self.active_shells.append({
                "mission_id": mid,
                "is_enemy_bot": bool(is_enemy_bot),
                "salvo_shells": int(salvo["n_shells"]),
                "salvo_stage": int(salvo["stage"]),
                "idx": idx_s,
                "tgt_aim_xyz": (ax, ay, az),
                "fire_delay": delay_acc,
                "traced": False,
                "nom_params": (nom_x, nom_y, az, u_a),
                "shot_played": False,
                "flight_played": False,
                "whistle_played": False,
                "t": 0.0,
                "dur": tof_s + self.rng.uniform(-0.18, 0.22),
                "start_xyz": (nom_x, nom_y, az + 6200.0),
                "imp_xyz": (nom_x, nom_y, az),
                "norm_xyz": (0.0, 0.0, 1.0),
                "hit_tup": None,
                "vel_xyz": None,
                "act": sh_act,
            })

        self.cooldown_t = 3.0 if int(salvo["stage"]) == 0 else self.COOLDOWN_S
        self._play_sfx("recon_mark")
        self.last_status_ok = True
        msg_ru = (
            f"ЗАЛП Д-30 [{salvo['stage_ru']}]: целей ИИ {len(locks)} "
            f"(точек: {len(aimpoints_xyz)}, снар.: {salvo['n_shells']}) • Подлёт ~{delay_acc + tof_s:.1f} с"
        )
        self.last_bda_ru = msg_ru
        self._set_banner(msg_ru, 3.0)
        self._log(f"[Артиллерия БПЛА] {msg_ru}")

        return {
            "ok": True,
            "mission_id": mid,
            "cls": lead_lock["cls"],
            "conf": lead_lock["conf"],
            "n_targets": len(locks),
            "n_aimpoints": len(aimpoints_xyz),
            "stage": salvo["stage"],
            "stage_ru": salvo["stage_ru"],
            "n_shells": salvo["n_shells"],
            "eta_s": round(delay_acc + tof_s, 2),
        }

    def _has_blast_los(self, imp_xyz: Tuple[float, float, float], norm_xyz: Tuple[float, float, float], tgt_xyz: Tuple[float, float, float], ignores: list) -> bool:
        """Checks whether concrete roofs, parapets or building walls shield the target from blast/shrapnel."""
        if (unreal is None) or (not self.w_sim):
            return True
        sx = imp_xyz[0] + norm_xyz[0] * 48.0
        sy = imp_xyz[1] + norm_xyz[1] * 48.0
        sz = imp_xyz[2] + norm_xyz[2] * 48.0
        tx, ty, tz = tgt_xyz[0], tgt_xyz[1], tgt_xyz[2] + 92.0
        h = unreal.SystemLibrary.line_trace_single(
            self.w_sim,
            unreal.Vector(sx, sy, sz),
            unreal.Vector(tx, ty, tz),
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False,
            ignores,
            unreal.DrawDebugTrace.NONE,
            True,
        )
        return not bool(h)

    def _tick_suppression_recovery(self) -> None:
        placements = getattr(self.rt, "p6_placements", None) or []
        if not placements:
            return
        for item in placements:
            if not item.get("alive", True):
                continue
            if item.get("train_cls") != "soldier" or (not item.get("ducked", False)):
                continue
            if self.sim_time > float(item.get("suppressed_until", 0.0)) and float(item.get("hp", 100.0)) >= 45.0:
                if _p6_setup and hasattr(_p6_setup, "set_p6_item_posture"):
                    _p6_setup.set_p6_item_posture(item, suppressed=False)
                else:
                    item["ducked"] = False

    def _apply_shell_fragmentation(self, sh: dict, mission: Optional[dict], breach_obb: Optional[dict] = None) -> Tuple[int, int, int]:
        """Applies realistic non-one-shot 122mm blast, 3D cover/armor mitigation & 100% 6-apartment collapse kill."""
        imp_xyz = sh["imp_xyz"]
        norm_xyz = sh["norm_xyz"]
        ix, iy, iz = imp_xyz
        ignores = self._get_world_only_ignores()
        ab_sys = getattr(self.rt, "arch_breach", None) if self.rt else None

        kills_now = 0
        dmg_now = 0
        supp_now = 0
        cookoff_spots: List[Tuple[float, float, float]] = []
        killed_records: List[dict] = []

        placements = getattr(self.rt, "p6_placements", None) or []
        for item in placements:
            if not item.get("alive", True):
                continue
            tcls = item.get("train_cls", "soldier")
            if tcls == "stugna_p" and getattr(self.rt, "sandbox_p6_mode", False):
                continue
            tx, ty, tz = float(item["x"]), float(item["y"]), float(item["z"])
            surf = item.get("surface", "ground")

            in_six_apt = bool(breach_obb and ab_sys and ab_sys.point_in_obb(breach_obb, tx, ty, tz + 75.0))
            if in_six_apt:
                item["hp"] = 0.0
                item["damaged"] = True
                dmg_now += 1
                kills_now += 1
                is_cook = bool(tcls in ("pickup_aa", "aa_system", "stugna_p"))
                killed_records.append({
                    "cls": tcls,
                    "surface": surf,
                    "bkey": str(item.get("bkey", "")),
                    "collapse": True,
                    "cookoff": is_cook,
                    "direct": True,
                })
                if _p6_setup:
                    _p6_setup.register_p6_target_neutralized(self.rt, item)
                else:
                    item["alive"] = False
                    if item.get("act") and self.rt:
                        self.rt._hide(item["act"])
                if is_cook:
                    cookoff_spots.append((tx, ty, tz + 65.0))
                if tcls in ("pickup_aa", "aa_system", "minigun"):
                    # AA mount explosion/cookoff kills or mortally wounds crew standing at the mount (<= 2.8 m)
                    for cr_it in placements:
                        if (not cr_it.get("alive", True)) or cr_it.get("train_cls") != "soldier":
                            continue
                        d_cr = math.sqrt((float(cr_it["x"]) - tx) ** 2 + (float(cr_it["y"]) - ty) ** 2 + (float(cr_it["z"]) - tz) ** 2)
                        if d_cr <= 280.0:
                            cr_it["hp"] = float(cr_it.get("hp", 100.0)) - 125.0
                            cr_it["damaged"] = True
                            if cr_it["hp"] <= 0.0:
                                kills_now += 1
                                killed_records.append({
                                    "cls": "soldier",
                                    "surface": str(cr_it.get("surface", "ground")),
                                    "bkey": str(cr_it.get("bkey", "")),
                                    "collapse": False,
                                    "cookoff": False,
                                    "direct": False,
                                })
                                if _p6_setup:
                                    _p6_setup.register_p6_target_neutralized(self.rt, cr_it)
                                else:
                                    cr_it["alive"] = False
                                    if cr_it.get("act") and self.rt:
                                        self.rt._hide(cr_it["act"])
                continue

            d_cm = math.sqrt((tx - ix) ** 2 + (ty - iy) ** 2 + (tz - iz) ** 2)
            if d_cm > 2800.0:
                continue

            d_m = d_cm * 0.01
            same_slab = abs(tz - iz) < 280.0
            los_ok = self._has_blast_los(imp_xyz, norm_xyz, (tx, ty, tz), ignores)

            # Step A: Acoustic/shockwave suppression (infantry ducks/goes prone; AA crews take cover for 15-21s)
            was_ducked = bool(item.get("ducked", False) or (self.sim_time < float(item.get("suppressed_until", 0.0))))
            if (tcls in ("soldier", "aa_system", "pickup_aa", "minigun")) and (same_slab or los_ok or d_m <= 16.0):
                if tcls == "soldier" and (not was_ducked):
                    supp_now += 1
                supp_dur = self.rng.uniform(18.0, 25.0) if tcls == "soldier" else self.rng.uniform(15.0, 21.0)
                item["suppressed_until"] = max(
                    float(item.get("suppressed_until", 0.0)),
                    self.sim_time + supp_dur,
                )
                item["suppressed_until_mono"] = max(
                    float(item.get("suppressed_until_mono", 0.0)),
                    time.monotonic() + supp_dur,
                )
                if tcls == "soldier":
                    if _p6_setup and hasattr(_p6_setup, "set_p6_item_posture"):
                        _p6_setup.set_p6_item_posture(item, suppressed=True)
                    else:
                        item["ducked"] = True

            if (not los_ok) and (not (d_m <= 2.4 and same_slab)):
                continue
            if d_m > 24.0:
                continue

            # Step B: Realistic 3-zone 122mm OF-462 blast & stochastic fragmentation
            posture_hit_mul = 0.72 if (tcls == "soldier" and was_ducked) else 1.0
            posture_dmg_mul = 0.80 if (tcls == "soldier" and was_ducked) else 1.0
            cover_hit_mul = 0.68 if surf == "window" else (0.92 if surf == "roof" else 1.0)
            cover_dmg_mul = 0.74 if surf == "window" else (0.90 if surf == "roof" else 1.0)
            armor_mul = {
                "pickup_aa": 0.76,
                "aa_system": 0.80,
                "minigun": 0.86,
                "stugna_p": 0.85,
                "soldier": 0.96,
            }.get(tcls, 0.88)

            dmg = 0.0
            if d_m <= 6.5:
                dmg = (
                    self.rng.uniform(185.0, 245.0)
                    * armor_mul
                    * (0.85 if was_ducked else 1.0)
                    * (0.76 if surf == "window" else 1.0)
                )
            elif d_m <= 16.5:
                frac = (d_m - 6.5) / 10.0
                base_p = (0.93 - 0.42 * frac) if tcls == "pickup_aa" else (0.90 - 0.45 * frac)
                p_hit = min(0.95, base_p * posture_hit_mul * cover_hit_mul)
                if self.rng.random() <= p_hit:
                    dmg = (128.0 - 58.0 * frac) * self.rng.uniform(0.88, 1.15) * armor_mul * posture_dmg_mul * cover_dmg_mul
            else:
                frac2 = (d_m - 16.5) / 8.0
                p_hit = max(0.08, (0.34 - 0.22 * frac2) * posture_hit_mul * cover_hit_mul)
                if self.rng.random() <= p_hit:
                    dmg = self.rng.uniform(35.0, 68.0) * armor_mul * posture_dmg_mul * cover_dmg_mul

            if dmg <= 0.0:
                continue

            # Step C: Apply damage, crippled 3D tilt, or neutralization
            item["hp"] = float(item.get("hp", 100.0)) - dmg
            item["damaged"] = True
            dmg_now += 1
            if item["hp"] > 0.0:
                if tcls == "soldier":
                    if _p6_setup and hasattr(_p6_setup, "set_p6_item_posture"):
                        _p6_setup.set_p6_item_posture(item, suppressed=True)
                    else:
                        item["ducked"] = True
                else:
                    max_hp = max(1.0, float(item.get("max_hp", 200.0)))
                    if (item["hp"] / max_hp) <= 0.62 and (not item.get("crippled", False)):
                        if _p6_setup and hasattr(_p6_setup, "set_p6_item_posture"):
                            _p6_setup.set_p6_item_posture(item, suppressed=False, crippled=True)
                        else:
                            item["crippled"] = True
                        if self.rt and getattr(self.rt, "destr_eng", None):
                            try:
                                self.rt.destr_eng._spawn_smoke_puff(
                                    tx, ty, tz + 75.0, 0.0, 0.0, 95.0, sc0=0.8, sc1=2.2, dur=2.6, is_dust=False
                                )
                            except Exception:
                                pass
            else:
                kills_now += 1
                is_cook = bool(tcls in ("pickup_aa", "aa_system", "stugna_p"))
                killed_records.append({
                    "cls": tcls,
                    "surface": surf,
                    "bkey": str(item.get("bkey", "")),
                    "collapse": False,
                    "cookoff": is_cook,
                    "direct": bool(d_m <= 4.2),
                })
                if _p6_setup:
                    _p6_setup.register_p6_target_neutralized(self.rt, item)
                else:
                    item["alive"] = False
                    item["hp"] = 0.0
                    if item.get("act") and self.rt:
                        self.rt._hide(item["act"])
                if is_cook:
                    cookoff_spots.append((tx, ty, tz + 65.0))
                if tcls in ("pickup_aa", "aa_system", "minigun"):
                    # AA mount explosion/cookoff kills or mortally wounds crew standing at the mount (<= 2.8 m)
                    for cr_it in placements:
                        if (not cr_it.get("alive", True)) or cr_it.get("train_cls") != "soldier":
                            continue
                        d_cr = math.sqrt((float(cr_it["x"]) - tx) ** 2 + (float(cr_it["y"]) - ty) ** 2 + (float(cr_it["z"]) - tz) ** 2)
                        if d_cr <= 280.0:
                            cr_it["hp"] = float(cr_it.get("hp", 100.0)) - 125.0
                            cr_it["damaged"] = True
                            if cr_it["hp"] <= 0.0:
                                kills_now += 1
                                killed_records.append({
                                    "cls": "soldier",
                                    "surface": str(cr_it.get("surface", "ground")),
                                    "bkey": str(cr_it.get("bkey", "")),
                                    "collapse": False,
                                    "cookoff": False,
                                    "direct": False,
                                })
                                if _p6_setup:
                                    _p6_setup.register_p6_target_neutralized(self.rt, cr_it)
                                else:
                                    cr_it["alive"] = False
                                    if cr_it.get("act") and self.rt:
                                        self.rt._hide(cr_it["act"])

        # Also support non-sandbox waves if Recon Drone artillery is triggered in combat mode
        if (not getattr(self.rt, "sandbox_p6_mode", False)) and getattr(self.rt, "enemies", None):
            rem_e = []
            for e in self.rt.enemies:
                in_six_e = bool(breach_obb and ab_sys and ab_sys.point_in_obb(breach_obb, e["x"], e["y"], e["z"] + 50.0))
                if in_six_e:
                    e["hp"] = 0.0
                    dmg_now += 1
                    kills_now += 1
                    killed_records.append({
                        "cls": str(e.get("kind", "soldier")),
                        "surface": "",
                        "bkey": str(e.get("target_bkey", "")),
                        "collapse": True,
                        "cookoff": False,
                        "direct": True,
                    })
                    self.rt._kill_enemy(e, hit_vfx=True, bounty_mul=1.0)
                    continue
                d_cm = math.sqrt((e["x"] - ix) ** 2 + (e["y"] - iy) ** 2 + (e["z"] - iz) ** 2)
                d_m = d_cm * 0.01
                if d_m <= 18.0 and (d_m <= 3.5 or self.rng.random() <= (0.74 - 0.036 * d_m)):
                    dmg_e = 135.0 if d_m <= 3.2 else max(22.0, 92.0 - d_m * 4.5)
                    e["hp"] -= dmg_e
                    dmg_now += 1
                    if e["hp"] <= 0.0:
                        kills_now += 1
                        killed_records.append({
                            "cls": str(e.get("kind", "soldier")),
                            "surface": "",
                            "bkey": str(e.get("target_bkey", "")),
                            "collapse": False,
                            "cookoff": False,
                            "direct": bool(d_m <= 3.5),
                        })
                        self.rt._kill_enemy(e, hit_vfx=True, bounty_mul=1.0)
                        continue
                rem_e.append(e)
            self.rt.enemies = rem_e

        fps = getattr(self.drone, "fps", None) if self.drone else None
        if fps and (not fps.downed) and (not self.drone.active) and (not fps.overview_mode):
            px_pl, py_pl, pz_pl = float(fps.x), float(fps.y), float(fps.z) + 95.0
            in_breach_pl = bool(breach_obb and ab_sys and ab_sys.point_in_obb(breach_obb, px_pl, py_pl, pz_pl))
            d_pl_m = math.sqrt((px_pl - ix) ** 2 + (py_pl - iy) ** 2 + (pz_pl - iz) ** 2) * 0.01
            if in_breach_pl or d_pl_m <= 16.5:
                vis_ok = bool(in_breach_pl or d_pl_m <= 2.8)
                if (not vis_ok) and self.w_sim and unreal is not None:
                    blk_p = unreal.SystemLibrary.line_trace_single(
                        self.w_sim,
                        unreal.Vector(ix, iy, iz + 35.0),
                        unreal.Vector(px_pl, py_pl, pz_pl + 15.0),
                        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                        False,
                        ignores,
                        unreal.DrawDebugTrace.NONE,
                        True,
                    )
                    vis_ok = not bool(blk_p)
                if vis_ok:
                    raw_dmg = 120.0 if in_breach_pl else (88.0 * max(0.15, 1.0 - d_pl_m / 17.5))
                    was_down = bool(fps.downed)
                    src_ru = "АРТА МАТКИ Д-30" if sh.get("is_enemy_bot") else "ОСКОЛКИ Д-30"
                    fps.hurt_player(raw_dmg, source_ru=src_ru)
                    dmg_now += 1
                    if (not was_down) and fps.downed:
                        kills_now += 1
                        killed_records.append({
                            "cls": "PLAYER_SOLDIER",
                            "surface": "ground",
                            "bkey": "",
                            "collapse": bool(in_breach_pl),
                            "cookoff": False,
                            "direct": bool(d_pl_m <= 4.0),
                        })

        sh["_killed_records"] = killed_records

        if cookoff_spots and self.rt:
            for cx, cy, cz in cookoff_spots[:2]:
                fl_c = self.rt._fast_ground_z(cx, cy)
                if hasattr(self.rt, "spawn_artillery_he_explosion"):
                    self.rt.spawn_artillery_he_explosion((cx, cy, cz), (0.0, 0.0, 1.0), fl_c, is_bldg_hit=False, scale_mul=0.72)
                elif getattr(self.rt, "destr_eng", None):
                    self.rt.destr_eng.spawn_detonation_vfx((cx, cy, cz), fl_c, scale_mul=0.95, emit_rising_plume=True)

        self.total_kills += kills_now
        self.total_damaged += dmg_now
        self.total_suppressed += supp_now
        return kills_now, dmg_now, supp_now

    def _detonate_shell(self, sh: dict) -> None:
        self._release_munition_actor(sh.get("act"))
        self.total_impacts += 1
        ix, iy, iz = sh["imp_xyz"]
        nx, ny, nz = sh["norm_xyz"]

        breach_obb = None
        is_bldg_hit = False
        if self.rt:
            fl_z = self.rt._fast_ground_z(ix, iy)
            diam_cm = self.rng.uniform(705.0, 760.0)
            hit_tup = sh.get("hit_tup")
            hit_act = hit_tup[9] if hit_tup else None
            act_nm = hit_act.get_name() if hit_act else ""
            is_bldg_act = bool(
                hit_act
                and (not act_nm.startswith("Pripyat_City_S"))
                and (not act_nm.startswith("Pripyat_Trees_"))
                and (not act_nm.startswith("Pripyat_Grass_"))
            )
            is_bldg_hit = bool(is_bldg_act or (abs(nz) < 0.55) or (iz > fl_z + 220.0))
            salvo_shells = int(sh.get("salvo_shells", 2))

            if hasattr(self.rt, "spawn_artillery_he_explosion"):
                try:
                    self.rt.spawn_artillery_he_explosion(
                        (ix, iy, iz),
                        (nx, ny, nz),
                        fl_z,
                        is_bldg_hit=is_bldg_hit,
                        salvo_shells=salvo_shells,
                    )
                except Exception:
                    pass
            else:
                try:
                    self.rt._trigger_vfx_exp((ix, iy, iz), scale_val=1.45)
                except Exception:
                    pass
                if getattr(self.rt, "destr_eng", None):
                    try:
                        self.rt.destr_eng.spawn_detonation_vfx((ix, iy, iz), fl_z, scale_mul=1.05, emit_rising_plume=False)
                    except Exception:
                        pass

            if hasattr(self.rt, "register_artillery_shell_impact"):
                try:
                    self.rt.register_artillery_shell_impact((ix, iy, iz), salvo_shells)
                except Exception:
                    pass

            fps_shk = getattr(self.rt, "fps_player", None) if self.rt else (getattr(self.drone, "fps", None) if self.drone else None)
            if fps_shk is not None and hasattr(fps_shk, "trigger_artillery_blast_shake"):
                try:
                    fps_shk.trigger_artillery_blast_shake((ix, iy, iz), n_shells=salvo_shells, is_bldg_hit=is_bldg_hit)
                except Exception:
                    pass

            if is_bldg_hit and getattr(self.rt, "arch_breach", None):
                try:
                    if hasattr(self.rt.arch_breach, "make_six_apartment_breach"):
                        breach_obb = self.rt.arch_breach.make_six_apartment_breach(hit_tup, (ix, iy, iz), (nx, ny, nz))
                    if breach_obb is None:
                        ok_b = self.rt.arch_breach.make_artillery_crater(
                            hit_tup, (ix, iy, iz), (nx, ny, nz), diameter_cm=diam_cm
                        )
                    else:
                        ok_b = True
                except Exception as exc:
                    print(f"[WARN_6APT] {exc}", flush=True)
                    ok_b = False
                if (not ok_b) and hasattr(self.rt, "spawn_scorch_decal"):
                    try:
                        self.rt.spawn_scorch_decal((ix, iy, iz), (nx, ny, nz), radius_cm=diam_cm * 0.54)
                    except Exception:
                        pass
            elif hasattr(self.rt, "spawn_artillery_ground_crater"):
                try:
                    self.rt.spawn_artillery_ground_crater((ix, iy, iz), (nx, ny, nz), diameter_cm=diam_cm)
                except Exception:
                    pass
            elif hasattr(self.rt, "spawn_scorch_decal"):
                try:
                    self.rt.spawn_scorch_decal((ix, iy, iz), (nx, ny, nz), radius_cm=diam_cm * 0.54)
                except Exception:
                    pass
            inf_mgr = getattr(self.rt, "infantry", None)
            if inf_mgr is not None:
                try:
                    inf_mgr.on_threat(ix, iy, 3800.0, "artillery")
                except Exception:
                    pass
            ad_mgr = getattr(self.rt, "air_defense", None)
            if ad_mgr is not None:
                try:
                    ad_mgr.on_threat(ix, iy, 4200.0, "artillery")
                except Exception:
                    pass

        if self.drone and getattr(self.drone, "active", False):
            lx, ly, lz = self.drone.x, self.drone.y, self.drone.z
        elif self.drone and getattr(self.drone, "fps", None):
            fps_p = self.drone.fps
            lx, ly, lz = fps_p.x, fps_p.y, fps_p.z + 160.0
        else:
            lx, ly, lz = ix, iy, iz + 8000.0
        if breach_obb is not None:
            is_bldg_hit = True
        listener_dist_cm = math.sqrt((ix - lx) ** 2 + (iy - ly) ** 2 + (iz - lz) ** 2)
        shock_delay_s = min(2.4, max(0.0, listener_dist_cm / 34300.0))
        echo_key = "arty_canyon_echo" if listener_dist_cm < 22000.0 else "arty_canyon_echo_far"
        rubble_key = ""
        if is_bldg_hit:
            self._sfx_var_seq += 1
            if listener_dist_cm < 19500.0:
                boom_key = "arty_bldg_boom_1" if (self._sfx_var_seq % 2 == 1) else "arty_bldg_boom_2"
                rubble_key = "bldg_rubble_cascade"
            else:
                boom_key = "arty_bldg_boom_far"
                rubble_key = "bldg_rubble_cascade_far"
        else:
            boom_key = "arty_boom_close" if listener_dist_cm < 18000.0 else "arty_boom_far"
        self.last_impact_sfx_key = boom_key

        audio = getattr(getattr(self.drone, "fps", None), "audio", None) if self.drone else None
        if audio and hasattr(audio, "play_delayed"):
            try:
                audio.play_delayed(boom_key, shock_delay_s)
                if rubble_key and ((self.sim_time - self._last_rubble_sfx_t) >= 0.18):
                    self._last_rubble_sfx_t = self.sim_time
                    audio.play_delayed(rubble_key, shock_delay_s + 0.18)
                audio.play_delayed(echo_key, shock_delay_s + (0.34 if is_bldg_hit else 0.24))
            except Exception:
                self._play_sfx(boom_key)
                if rubble_key:
                    self._play_sfx(rubble_key)
        else:
            self._play_sfx(boom_key)
            if rubble_key and ((self.sim_time - self._last_rubble_sfx_t) >= 0.18):
                self._last_rubble_sfx_t = self.sim_time
                self._play_sfx(rubble_key)

        mission = None
        mid = sh.get("mission_id")
        for m in self.active_missions:
            if m["id"] == mid:
                mission = m
                break

        kills_now, dmg_now, supp_now = self._apply_shell_fragmentation(sh, mission, breach_obb=breach_obb)
        kf = getattr(self.rt, "kill_feed", None) if self.rt else None
        if kf is not None:
            mid_kf = int(sh.get("mission_id") or 0)
            is_bot_sh = bool(sh.get("is_enemy_bot", False))
            att_str = (
                (f"АРТА БОТА Д-30 #{mid_kf}" if mid_kf else "АРТА БОТА Д-30")
                if is_bot_sh
                else (f"АРТА Д-30 #{mid_kf}" if mid_kf else "АРТА Д-30")
            )
            kf.record_salvo_unit_resolved(
                kind="ARTY",
                salvo_id=mid_kf,
                killed_items=sh.get("_killed_records") or [],
                weapon="arty_d30",
                attacker_ru=att_str,
                damaged_extra=max(0, int(dmg_now) - int(kills_now)),
                suppressed_extra=int(supp_now),
                team=("ENEMY" if is_bot_sh else "FRIENDLY"),
            )

        if mission is not None:
            mission["landed"] += 1
            mission["kills"] += kills_now
            mission["damaged"] += dmg_now
            mission["suppressed"] = int(mission.get("suppressed", 0)) + supp_now
            ax, ay, _az = sh.get("tgt_aim_xyz") or mission["aim_xyz"]
            dx_m = (ix - ax) * 0.01
            dy_m = (iy - ay) * 0.01
            miss_m = math.hypot(dx_m, dy_m)
            mission["miss_list_m"].append(miss_m)
            mission["last_dx_m"] = dx_m
            mission["last_dy_m"] = dy_m

            if mission["landed"] >= mission["n_shells"]:
                best_m = min(mission["miss_list_m"]) if mission["miss_list_m"] else miss_m
                avg_m = (sum(mission["miss_list_m"]) / float(len(mission["miss_list_m"]))) if mission["miss_list_m"] else miss_m
                comp = _compass_ru(mission["last_dx_m"], mission["last_dy_m"])
                if mission["kills"] > 0:
                    bda = (
                        f"НАКРЫТИЕ ВЕЕРОМ ({mission['stage_ru']}): уничт. {mission['kills']}, "
                        f"ран./подб. {mission['damaged']}, подавл. {mission['suppressed']} | мин. {best_m:.1f} м"
                    )
                elif mission["damaged"] > 0 or mission["suppressed"] > 0:
                    bda = (
                        f"ПОДАВЛЕНИЕ / ОСКОЛКИ ({mission['stage_ru']}): ран./подб. {mission['damaged']}, "
                        f"подавл. {mission['suppressed']} | ср. {avg_m:.1f} м ({comp})"
                    )
                else:
                    bda = f"РАЗРЫВ: ср. откл. {avg_m:.1f} м ({comp}) — промах / укрытие. Повторите запрос!"
                self.last_bda_ru = bda
                self._set_banner(bda, 3.4)
                self._log(f"[БПЛА БДА] {bda}")
                self.active_missions = [m for m in self.active_missions if m["id"] != mid]

    def tick(self, dt: float) -> None:
        dt = min(0.05, max(0.001, float(dt)))
        self.sim_time += dt
        if self.cooldown_t > 0.0:
            self.cooldown_t = max(0.0, self.cooldown_t - dt)
        if self.yolo_lock_ttl > 0.0:
            self.yolo_lock_ttl = max(0.0, self.yolo_lock_ttl - dt)
            if self.yolo_lock_ttl <= 0.0:
                self.yolo_lock = None
                self.yolo_targets = []
        self._supp_tick_acc += dt
        if self._supp_tick_acc >= 0.50:
            self._supp_tick_acc = 0.0
            self._tick_suppression_recovery()

        if not self.active_shells:
            return

        self._shell_fidx = (getattr(self, "_shell_fidx", 0) + 1) & 0xFFFF
        sh_fidx = self._shell_fidx
        sh_stride = 2 if len(self.active_shells) > 5 else 1
        rem_shells: List[dict] = []
        ignores_sh = None
        detonated_this_frame = 0
        for sh in self.active_shells:
            if sh["fire_delay"] > 0.0:
                sh["fire_delay"] -= dt
                if sh["fire_delay"] <= 0.0 and (not sh["shot_played"]):
                    if not sh.get("traced", True):
                        if ignores_sh is None:
                            ignores_sh = self._get_world_only_ignores()
                        nx_p, ny_p, az_p, ua_p = sh["nom_params"]
                        sx_i, im_i, nm_i, ht_i, vl_i = self._trace_incoming_shell(nx_p, ny_p, az_p, ua_p, ignores_sh)
                        sh["start_xyz"], sh["imp_xyz"], sh["norm_xyz"], sh["hit_tup"], sh["vel_xyz"] = sx_i, im_i, nm_i, ht_i, vl_i
                        sh["traced"] = True
                    sh["shot_played"] = True
                    self.total_shots_fired += 1
                    self._play_sfx("arty_distant_shot")
                    if sh["act"] and self.rt:
                        self.rt._show(sh["act"])
                rem_shells.append(sh)
                continue

            if not sh.get("traced", True):
                if ignores_sh is None:
                    ignores_sh = self._get_world_only_ignores()
                nx_p, ny_p, az_p, ua_p = sh["nom_params"]
                sx_i, im_i, nm_i, ht_i, vl_i = self._trace_incoming_shell(nx_p, ny_p, az_p, ua_p, ignores_sh)
                sh["start_xyz"], sh["imp_xyz"], sh["norm_xyz"], sh["hit_tup"], sh["vel_xyz"] = sx_i, im_i, nm_i, ht_i, vl_i
                sh["traced"] = True

            if not sh["shot_played"]:
                sh["shot_played"] = True
                self.total_shots_fired += 1
                self._play_sfx("arty_distant_shot")
                if sh["act"] and self.rt:
                    self.rt._show(sh["act"])

            sh["t"] += dt
            rem_t = sh["dur"] - sh["t"]
            if (not sh.get("flight_played", False)) and sh["t"] >= 0.42 and rem_t > 1.45:
                sh["flight_played"] = True
                if (self.sim_time - self._last_flight_sfx_t) >= 0.24:
                    self._last_flight_sfx_t = self.sim_time
                    fl_key = "arty_shell_flight_1" if (sh.get("idx", 0) % 2 == 0) else "arty_shell_flight_2"
                    self._play_sfx(fl_key)
            if (not sh["whistle_played"]) and rem_t <= 1.38:
                sh["whistle_played"] = True
                if (self.sim_time - self._last_whistle_sfx_t) >= 0.14:
                    self._last_whistle_sfx_t = self.sim_time
                    wh_key = "arty_whistle" if (sh.get("idx", 0) % 2 == 0) else "arty_whistle_2"
                    self._play_sfx(wh_key)

            alpha = min(1.0, sh["t"] / max(0.1, sh["dur"]))
            if sh["act"] and alpha < 1.0 and unreal is not None and (
                alpha >= 0.86 or sh_stride == 1 or ((int(sh.get("idx", 0)) + sh_fidx) % sh_stride == 0)
            ):
                sx0, sy0, sz0 = sh["start_xyz"]
                ex0, ey0, ez0 = sh["imp_xyz"]
                # High-angle ballistic arc curving down onto terminal line
                arc_boost = math.sin(alpha * math.pi) * 2600.0
                cx = sx0 + (ex0 - sx0) * alpha
                cy = sy0 + (ey0 - sy0) * alpha
                cz = sz0 + (ez0 - sz0) * alpha + arc_boost
                # Instantaneous tangent for shell pitch orientation
                da_s = 0.02
                a2 = min(1.0, alpha + da_s)
                nx = sx0 + (ex0 - sx0) * a2
                ny = sy0 + (ey0 - sy0) * a2
                nz = sz0 + (ez0 - sz0) * a2 + math.sin(a2 * math.pi) * 2600.0
                ddx, ddy, ddz = nx - cx, ny - cy, nz - cz
                yaw = math.degrees(math.atan2(ddy, ddx))
                pitch = math.degrees(math.atan2(ddz, max(1.0, math.hypot(ddx, ddy)))) - 90.0
                try:
                    sh["act"].set_actor_location_and_rotation(
                        unreal.Vector(cx, cy, cz),
                        unreal.Rotator(roll=0.0, pitch=pitch, yaw=yaw),
                        False,
                        True,
                    )
                except Exception:
                    pass

            if alpha >= 1.0:
                if detonated_this_frame < 1:
                    detonated_this_frame += 1
                    self._detonate_shell(sh)
                else:
                    if sh["act"] and self.rt:
                        self.rt._hide(sh["act"])
                    rem_shells.append(sh)
            else:
                rem_shells.append(sh)
        self.active_shells = rem_shells

    def hud_dict(self) -> dict:
        min_eta = 0.0
        for sh in self.active_shells:
            eta_s = max(0.0, sh["fire_delay"]) + max(0.0, sh["dur"] - sh["t"])
            if min_eta <= 0.0 or eta_s < min_eta:
                min_eta = eta_s

        next_stage = self.predict_next_stage()
        locked = self.has_valid_yolo_lock()
        lock = self.yolo_lock if locked else None

        return {
            "locked": locked,
            "lock_count": len(self.yolo_targets) if locked else 0,
            "lock_cls": lock["cls"] if lock else "",
            "lock_label": lock["label"] if lock else "",
            "lock_conf": float(lock["conf"]) if lock else 0.0,
            "next_stage": int(next_stage),
            "next_stage_ru": STAGE_RU.get(next_stage, "ПРИСТРЕЛКА БАТАРЕИ"),
            "cooldown_s": round(self.cooldown_t, 1),
            "in_flight": len(self.active_shells),
            "eta_s": round(min_eta, 1),
            "shots": int(self.total_shots_fired),
            "impacts": int(self.total_impacts),
            "kills": int(self.total_kills),
            "damaged": int(self.total_damaged),
            "suppressed": int(self.total_suppressed),
            "bda": self.last_bda_ru,
            "status_ok": bool(self.last_status_ok),
        }
