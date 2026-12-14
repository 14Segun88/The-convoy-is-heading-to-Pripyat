# -*- coding: utf-8 -*-
"""
Player Recon-Launched 6-DOF FPV Kamikaze System (`recon_fpv_kamikaze.py`, Python 3.7+ UE4 safe):
  - Launches armed 5-inch FPV Kamikaze drones from Recon Drone `[K]` (autonomous) or `[3]` (4:3 FPV Goggles).
  - Supports Recon YOLOv8 (`pripyat_p6_recon_v1`) target handoff, 2-stage window/roof/street Acro trajectories,
    live 4:3 pixel YOLO terminal homing `[F6]`, analog 5.8 GHz RSSI/static interference, ПГ-7ВЛ shaped-charge
    detonation, and active enemy AA counterfire (`aa_system` / `pickup_aa` / `minigun`) unless suppressed!
"""

from __future__ import annotations

import math
import random
import time
from typing import List, Optional, Tuple

try:
    import unreal
except Exception:
    unreal = None

try:
    import p6_sandbox_setup as _p6_setup
except Exception:
    _p6_setup = None

from fpv_acro_physics import (
    FpvAcroQuadState,
    Ue4ImuAcroGuidance,
    _clamp,
    _cross,
    _dot,
    _norm,
    basis_from_ue4_rpy,
    basis_to_ue4_rpy,
)

_CLS_RU = {
    "soldier": "Солдат",
    "aa_system": "ПВО (ЗУ)",
    "pickup_aa": "Пикап ПВО",
    "minigun": "Миниган Вулкан",
    "stugna_p": "Стугна-П",
    "window_opening": "Окно",
    "manual": "Точка лазера",
}

_PRIO_MAP = {
    "pickup_aa": 0,
    "aa_system": 1,
    "stugna_p": 2,
    "minigun": 3,
    "soldier": 4,
    "window_opening": 5,
}

RENDER_PROFILE_FPV_GOGGLES = (
    "sg.ShadowQuality 1",
    "sg.FoliageQuality 1",
    "r.ViewDistanceScale 0.72",
    "r.StaticMeshLODDistanceScale 1.35",
    "r.Shadow.DistanceScale 0.22",
    "r.Shadow.CSM.MaxCascades 1",
    "foliage.LODDistanceScale 0.45",
    "r.ScreenPercentage 74",
    "r.SSR.Quality 0",
    "r.AmbientOcclusionLevels 0",
    "r.MotionBlurQuality 0",
    "r.BloomQuality 0",
    "r.Tonemapper.GrainQuantization 0",
    "r.HZBOcclusion 1",
)


class ReconFpvKamikazeSystem:
    """Manages Mothership-docked 6-DOF FPV Kamikaze swarm, multi-target salvo launch & 4:3 goggles view."""

    MAX_AMMO = 12
    RELOAD_ONE_S = 4.2
    LAUNCH_COOLDOWN_S = 0.85
    DOCKED_SCALE = 0.52
    FLIGHT_SCALE = 1.05

    # Exact 12 under-wing tubular rack hardpoints (UE4 cm: +X nose, +Y right, +Z up)
    MOTHERSHIP_HARDPOINTS_CM = (
        (34.0, -212.0, -30.0),   # 0: Front-Left Outer
        (34.0, 212.0, -30.0),    # 1: Front-Right Outer
        (34.0, -152.0, -30.0),   # 2: Front-Left Mid
        (34.0, 152.0, -30.0),    # 3: Front-Right Mid
        (34.0, -92.0, -30.0),    # 4: Front-Left Inner
        (34.0, 92.0, -30.0),     # 5: Front-Right Inner
        (-38.0, -212.0, -30.0),  # 6: Rear-Left Outer
        (-38.0, 212.0, -30.0),   # 7: Rear-Right Outer
        (-38.0, -152.0, -30.0),  # 8: Rear-Left Mid
        (-38.0, 152.0, -30.0),   # 9: Rear-Right Mid
        (-38.0, -92.0, -30.0),   # 10: Rear-Left Inner
        (-38.0, 92.0, -30.0),    # 11: Rear-Right Inner
    )
    MAX_FLIGHT_TIME_S = 75.0

    def __init__(self, recon_drone) -> None:
        self.drone = recon_drone
        self.rt = getattr(recon_drone, "rt", None)
        self.w_sim = getattr(recon_drone, "w_sim", None)
        self.sx = float(getattr(recon_drone, "sx", 0.0))
        self.sy = float(getattr(recon_drone, "sy", 0.0))
        self.sz = float(getattr(recon_drone, "sz", 0.0))
        self.rng = random.Random(20261211)
        self.reset()

    def reset(self) -> None:
        for d in getattr(self, "drones", []):
            if d.get("act") and self.rt:
                try:
                    self.rt._hide(d["act"])
                except Exception:
                    pass
        for s_idx in range(self.MAX_AMMO):
            act_s = self._slot_actor(s_idx)
            if act_s and self.rt:
                try:
                    self.rt._hide(act_s)
                except Exception:
                    pass
        for tr in getattr(self, "aa_tracers", []):
            if tr.get("act") and self.rt:
                try:
                    self.rt._hide(tr["act"])
                except Exception:
                    pass
        self.slot_loaded: List[bool] = [True] * self.MAX_AMMO
        self.ammo = self.MAX_AMMO
        self.reload_timer = 0.0
        self.reload_speed_mul = 1.0
        self.launch_cd = 0.0
        self.seq_id = 0
        self.salvo_seq = 0
        self.drones: List[dict] = []
        self.aa_tracers: List[dict] = []
        self.goggles_drone_id: Optional[int] = None
        self.static_out_timer: float = 0.0
        self._saved_recon_thermal: bool = False
        self._saved_recon_zoom: Optional[Tuple[float, float]] = None
        self._cached_ignores: Optional[list] = None
        self._tick_frame: int = 0
        self._aa_last_fire: dict = {}
        self._last_aa_sfx_t: float = -10.0
        self._last_boom_sfx_t: float = -10.0
        self._bldg_boom_seq: int = 0
        self.last_fpv_boom_sfx_key: str = ""
        self.fpv_yolo_lock: Optional[dict] = None
        self.fpv_yolo_ts: float = 0.0
        self.total_launched: int = 0
        self.total_kills: int = 0
        self.total_damaged: int = 0
        self.total_lost_aa: int = 0
        self.last_bda_ru: str = "Дрон-матка (12 FPV на подвесе): [K] залп по целям ИИ / [3] очки 4:3"

    def is_goggles_active(self) -> bool:
        if self.static_out_timer > 0.0:
            return True
        if self.goggles_drone_id is None:
            return False
        return self.get_goggles_drone() is not None

    def get_goggles_drone(self) -> Optional[dict]:
        gid = self.goggles_drone_id
        if gid is None:
            return None
        for d in self.drones:
            if d["id"] == gid:
                return d
        return None

    def update_fpv_yolo_lock(self, msg: dict) -> None:
        if not msg or (not msg.get("locked", False)):
            self.fpv_yolo_lock = None
            return
        self.fpv_yolo_lock = dict(msg)
        self.fpv_yolo_ts = time.monotonic()

    def _play_sfx(self, key: str, delay_s: float = 0.0) -> None:
        fps = getattr(self.drone, "fps", None) if self.drone else None
        aud = getattr(fps, "audio", None) if fps else None
        if not aud:
            return
        try:
            if delay_s > 0.015 and hasattr(aud, "play_delayed"):
                aud.play_delayed(key, delay_s)
            else:
                aud.play(key)
        except Exception:
            pass

    def _set_banner(self, text: str, dur: float = 2.4) -> None:
        fps = getattr(self.drone, "fps", None) if self.drone else None
        if fps:
            try:
                fps.set_banner(text, dur)
            except Exception:
                pass

    def _get_world_ignores(self) -> list:
        if self._cached_ignores is None:
            ig = list(self.drone._get_trace_ignores()) if self.drone else []
            seen = {id(a) for a in ig if a}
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
                            ig.append(act)
                            seen.add(id(act))
                except Exception:
                    pass
            self._cached_ignores = ig
        return self._cached_ignores

    def _slot_actor(self, slot_idx: int):
        if slot_idx < 0 or slot_idx >= self.MAX_AMMO:
            return None
        carrier_list = getattr(self.drone, "carrier_fpv_actors", None) if self.drone else None
        if carrier_list and slot_idx < len(carrier_list) and carrier_list[slot_idx]:
            return carrier_list[slot_idx]
        pool = getattr(self.rt, "pool_fpv", None) if self.rt else None
        if pool and slot_idx < len(pool):
            return pool[slot_idx]
        return None

    def _borrow_fpv_actor(self):
        in_use = {id(d.get("act")) for d in self.drones if d.get("act")}
        for s_idx in range(self.MAX_AMMO):
            a = self._slot_actor(s_idx)
            if a and (id(a) not in in_use):
                return a
        return None

    @classmethod
    def hardpoint_world_xyz(
        cls,
        slot_idx: int,
        mx: float,
        my: float,
        mz: float,
        m_roll: float = 0.0,
        m_pitch: float = 0.0,
        m_yaw: float = 0.0,
    ) -> Tuple[float, float, float]:
        hx, hy, hz = cls.MOTHERSHIP_HARDPOINTS_CM[slot_idx % len(cls.MOTHERSHIP_HARDPOINTS_CM)]
        fwd, right, up = basis_from_ue4_rpy(m_roll, m_pitch, m_yaw)
        return (
            float(mx) + fwd[0] * hx + right[0] * hy + up[0] * hz,
            float(my) + fwd[1] * hx + right[1] * hy + up[1] * hz,
            float(mz) + fwd[2] * hx + right[2] * hy + up[2] * hz,
        )

    def sync_docked_rack_actors(
        self,
        show_3d: bool,
        mx: float,
        my: float,
        mz: float,
        m_roll: float = 0.0,
        m_pitch: float = 0.0,
        m_yaw: float = 0.0,
    ) -> int:
        """Positions/shows remaining docked FPVs on the Mothership's 12 under-wing hardpoints."""
        if (not self.rt) or (unreal is None):
            return 0
        airborne_slots = {int(d["slot_idx"]) for d in self.drones if d.get("slot_idx") is not None}
        sig = (bool(show_3d), tuple(self.slot_loaded), tuple(sorted(airborne_slots)))
        sig_changed = (sig != getattr(self, "_last_rack_sig", None))
        if (not getattr(self.drone, "active", False)) and (not sig_changed):
            self._rack_div = (getattr(self, "_rack_div", 0) + 1) & 7
            if self._rack_div != 0:
                return int(getattr(self, "_last_rack_cnt", 0))
        self._last_rack_sig = sig
        shown_cnt = 0
        dock_rot = unreal.Rotator(float(m_roll), float(m_pitch), float(m_yaw))
        dock_scale = unreal.Vector(self.DOCKED_SCALE, self.DOCKED_SCALE, self.DOCKED_SCALE)
        need_scale = bool(sig_changed or (getattr(self, "drone", None) and self.drone.active))
        for s_idx in range(self.MAX_AMMO):
            if s_idx in airborne_slots:
                continue
            act = self._slot_actor(s_idx)
            if not act:
                continue
            if show_3d and self.slot_loaded[s_idx]:
                wx, wy, wz = self.hardpoint_world_xyz(s_idx, mx, my, mz, m_roll, m_pitch, m_yaw)
                self.rt._show(act)
                if need_scale:
                    act.set_actor_scale3d(dock_scale)
                act.set_actor_location_and_rotation(unreal.Vector(wx, wy, wz), dock_rot, False, True)
                shown_cnt += 1
            else:
                self.rt._hide(act)
        self._last_rack_cnt = shown_cnt
        return shown_cnt

    def _borrow_tracer_actor(self):
        if (not self.rt) or (not getattr(self.rt, "pool_tracer", None)):
            return None
        in_use = {id(t.get("act")) for t in self.aa_tracers if t.get("act")}
        for a in self.rt.pool_tracer:
            if a and (id(a) not in in_use):
                return a
        return None

    def _find_nearest_p6_item(
        self,
        tx: float,
        ty: float,
        tz: float,
        max_dist_cm: float = 550.0,
        preferred_cls: Optional[str] = None,
        exclude_ids: Optional[set] = None,
    ) -> Optional[dict]:
        placements = getattr(self.rt, "p6_placements", None) or []
        best_pref = None
        best_pref_d2 = max_dist_cm * max_dist_cm
        best_any = None
        best_any_d2 = max_dist_cm * max_dist_cm
        for it in placements:
            if not it.get("alive", True):
                continue
            if exclude_ids is not None and (id(it) in exclude_ids):
                continue
            dx = float(it["x"]) - tx
            dy = float(it["y"]) - ty
            dz = float(it["z"]) - tz
            d2 = dx * dx + dy * dy + dz * dz
            if d2 <= best_any_d2:
                best_any_d2 = d2
                best_any = it
            if preferred_cls and str(it.get("train_cls", "")) == preferred_cls and d2 <= best_pref_d2:
                best_pref_d2 = d2
                best_pref = it
        return best_pref if best_pref is not None else best_any

    def _match_p6_item_along_ray(
        self,
        u_cx: float,
        v_cy: float,
        pt_hit: Optional[Tuple[float, float, float]],
        preferred_cls: str,
        exclude_ids: set,
    ) -> Optional[dict]:
        arty = getattr(self.drone, "arty", None) if self.drone else None
        if not arty:
            return None
        rdir = arty._ray_from_uv(u_cx, v_cy)
        cx0 = float(self.drone.x)
        cy0 = float(self.drone.y)
        cz0 = float(self.drone.z)
        if pt_hit is not None:
            hit_slant = math.sqrt((pt_hit[0] - cx0) ** 2 + (pt_hit[1] - cy0) ** 2 + (pt_hit[2] - cz0) ** 2)
        else:
            hit_slant = 185000.0
        max_along = min(185000.0, hit_slant + 950.0)
        placements = getattr(self.rt, "p6_placements", None) or []
        best_it = None
        best_key = None
        for it in placements:
            if not it.get("alive", True):
                continue
            if id(it) in exclude_ids:
                continue
            vx = float(it["x"]) - cx0
            vy = float(it["y"]) - cy0
            vz = float(it["z"]) + 90.0 - cz0
            along = vx * rdir[0] + vy * rdir[1] + vz * rdir[2]
            if along < 400.0 or along > max_along:
                continue
            v2 = vx * vx + vy * vy + vz * vz
            d_perp = math.sqrt(max(0.0, v2 - along * along))
            if d_perp > max(260.0, 0.055 * along):
                continue
            k = (0 if str(it.get("train_cls", "")) == preferred_cls else 1, d_perp)
            if best_key is None or k < best_key:
                best_key = k
                best_it = it
        return best_it

    @staticmethod
    def _box_2d_iou(a: dict, b: dict) -> float:
        ax1, ay1, ax2, ay2 = float(a.get("u1", 0.0)), float(a.get("v1", 0.0)), float(a.get("u2", 0.0)), float(a.get("v2", 0.0))
        bx1, by1, bx2, by2 = float(b.get("u1", 0.0)), float(b.get("v1", 0.0)), float(b.get("u2", 0.0)), float(b.get("v2", 0.0))
        ix1, iy1 = max(ax1, bx1), max(ay1, by1)
        ix2, iy2 = min(ax2, bx2), min(ay2, by2)
        iw = max(0.0, ix2 - ix1)
        ih = max(0.0, iy2 - iy1)
        inter = iw * ih
        if inter <= 0.0:
            return 0.0
        area_a = max(1e-7, (ax2 - ax1) * (ay2 - ay1))
        area_b = max(1e-7, (bx2 - bx1) * (by2 - by1))
        return inter / max(1e-7, area_a + area_b - inter)

    def _infer_window_outward_normal(self, wx: float, wy: float, wz: float) -> Tuple[float, float]:
        """Infers outward facade normal for window entries so FPV stages outside the wall before entering."""
        bldg_boxes = getattr(self.rt, "bldg_boxes", {}) or {}
        best_bk = None
        best_d = 900.0
        for bk, bx in bldg_boxes.items():
            dx_b = max(float(bx[0]) - wx, 0.0, wx - float(bx[1]))
            dy_b = max(float(bx[2]) - wy, 0.0, wy - float(bx[3]))
            d_b = math.hypot(dx_b, dy_b)
            if d_b <= best_d:
                best_d = d_b
                best_bk = bk
        if best_bk and best_bk in bldg_boxes:
            bx = bldg_boxes[best_bk]
            cx = 0.5 * (float(bx[0]) + float(bx[1]))
            cy = 0.5 * (float(bx[2]) + float(bx[3]))
            vx = wx - cx
            vy = wy - cy
            if abs(vx) >= abs(vy):
                return (1.0 if vx >= 0.0 else -1.0, 0.0)
            return (0.0, 1.0 if vy >= 0.0 else -1.0)
        dx = float(self.drone.x) - wx
        dy = float(self.drone.y) - wy
        ln = max(1.0, math.hypot(dx, dy))
        return (dx / ln, dy / ln)

    def _select_recon_salvo_targets(self, allow_crosshair_fallback: bool = False) -> List[dict]:
        """Collects 1 unique P6 target entry per visible Recon YOLOv8 detection (capped cleanly)."""
        arty = getattr(self.drone, "arty", None)
        locks = []
        if arty and arty.has_valid_yolo_lock():
            locks = list(arty.yolo_targets) if arty.yolo_targets else ([dict(arty.yolo_lock)] if arty.yolo_lock else [])

        assigned_ids = {id(d["target_item"]) for d in self.drones if d.get("target_item") is not None}
        assigned_pts = [d["target_xyz"] for d in self.drones]

        unassigned: List[dict] = []
        already_assigned: List[dict] = []
        salvo_item_ids = set()
        salvo_anon_pts: List[Tuple[float, float, float]] = []

        if locks and arty:
            sorted_locks = sorted(
                locks,
                key=lambda b: (
                    _PRIO_MAP.get(str(b.get("cls", "")), 5),
                    math.hypot(float(b.get("u_cx", 0.5)) - 0.5, float(b.get("v_cy", 0.5)) - 0.5),
                    -float(b.get("conf", 0.0)),
                ),
            )
            accepted_2d: List[dict] = []
            for lk in sorted_locks:
                lk_cls = str(lk.get("cls", "soldier"))
                u_cx = float(lk.get("u_cx", 0.5))
                v_cy = float(lk.get("v_cy", 0.5))
                dup_2d = False
                for lk_prev in accepted_2d:
                    if lk_cls != str(lk_prev.get("cls", "")):
                        continue
                    if self._box_2d_iou(lk, lk_prev) > 0.58:
                        dup_2d = True
                        break
                    if math.hypot(u_cx - float(lk_prev.get("u_cx", 0.5)), v_cy - float(lk_prev.get("v_cy", 0.5))) < 0.012:
                        dup_2d = True
                        break
                if dup_2d:
                    continue
                accepted_2d.append(lk)

                pt = arty.resolve_aimpoint_from_yolo_box(lk)
                item = self._match_p6_item_along_ray(u_cx, v_cy, pt, lk_cls, salvo_item_ids)
                if item is None and pt is not None:
                    item = self._find_nearest_p6_item(
                        pt[0], pt[1], pt[2],
                        max_dist_cm=550.0,
                        preferred_cls=lk_cls,
                        exclude_ids=salvo_item_ids,
                    )
                if item is not None:
                    salvo_item_ids.add(id(item))
                    tx = float(item["x"])
                    ty = float(item["y"])
                    tz = float(item["z"]) + (85.0 if item.get("train_cls") in ("soldier", "stugna_p", "minigun") else 110.0)
                elif pt is not None:
                    tx, ty, tz = pt[0], pt[1], pt[2] + 60.0
                    dup_anon = False
                    for px, py, pz in salvo_anon_pts:
                        if math.sqrt((tx - px) ** 2 + (ty - py) ** 2 + (tz - pz) ** 2) < 140.0:
                            dup_anon = True
                            break
                    if dup_anon:
                        continue
                    salvo_anon_pts.append((tx, ty, tz))
                else:
                    continue

                surf = str(item.get("surface", "ground")) if item else "ground"
                fl_z = float(self.rt._fast_ground_z(tx, ty)) if self.rt else (tz - 300.0)
                if surf == "ground" and tz > fl_z + 220.0:
                    surf = "roof"

                already_busy = bool(item is not None and id(item) in assigned_ids)
                if (not already_busy) and (item is None):
                    for ax, ay, az in assigned_pts:
                        if math.sqrt((tx - ax) ** 2 + (ty - ay) ** 2 + (tz - az) ** 2) < 320.0:
                            already_busy = True
                            break

                cand = {
                    "xyz": (tx, ty, tz),
                    "cls": lk_cls,
                    "cls_ru": _CLS_RU.get(lk_cls, str(lk.get("label", "Цель"))),
                    "item": item,
                    "surface": surf,
                    "win_norm": self._infer_window_outward_normal(tx, ty, tz) if surf == "window" else (0.0, 0.0),
                }
                if already_busy:
                    already_assigned.append(cand)
                else:
                    unassigned.append(cand)

        if unassigned:
            return unassigned
        if already_assigned:
            return already_assigned

        if not allow_crosshair_fallback:
            return []

        # Crosshair raycast fallback so [3] always lets operator launch & fly in manual Acro
        if self.w_sim and unreal is not None:
            cf, _, _ = self.drone._cam_basis()
            s_v = unreal.Vector(self.drone.x, self.drone.y, self.drone.z)
            e_v = unreal.Vector(self.drone.x + cf[0] * 185000.0, self.drone.y + cf[1] * 185000.0, self.drone.z + cf[2] * 185000.0)
            h = unreal.SystemLibrary.line_trace_single(
                self.w_sim, s_v, e_v, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False,
                self._get_world_ignores(), unreal.DrawDebugTrace.NONE, True,
            )
            if h:
                tup = h.to_tuple()
                hp, hn = tup[5], tup[7]
                tx, ty, tz = float(hp.x), float(hp.y), float(hp.z) + 60.0
                surf = "window" if abs(float(hn.z)) < 0.45 else "ground"
                wn = (float(hn.x), float(hn.y)) if surf == "window" else (0.0, 0.0)
                return [{
                    "xyz": (tx, ty, tz),
                    "cls": "manual",
                    "cls_ru": "Точка крестика",
                    "item": self._find_nearest_p6_item(tx, ty, tz, max_dist_cm=550.0),
                    "surface": surf,
                    "win_norm": wn,
                }]
        yr = math.radians(self.drone.yaw)
        tx = self.drone.x + math.cos(yr) * 75000.0
        ty = self.drone.y + math.sin(yr) * 75000.0
        tz = (self.rt._fast_ground_z(tx, ty) + 140.0) if self.rt else 140.0
        return [{
            "xyz": (tx, ty, tz),
            "cls": "manual",
            "cls_ru": "Курс БПЛА",
            "item": None,
            "surface": "ground",
            "win_norm": (0.0, 0.0),
        }]

    def _select_recon_target(self, allow_crosshair_fallback: bool = False) -> Optional[dict]:
        salvo = self._select_recon_salvo_targets(allow_crosshair_fallback=allow_crosshair_fallback)
        return salvo[0] if salvo else None

    def launch_from_recon(self, enter_goggles: bool = False) -> dict:
        """Drops & launches 1..12 FPV Kamikazes simultaneously from Mothership racks (1 per visible AI target)."""
        if self.launch_cd > 0.0:
            return {"ok": False, "reason": "cooldown"}

        airborne_slots = {int(d["slot_idx"]) for d in self.drones if d.get("slot_idx") is not None}
        avail_slots = [s for s in range(self.MAX_AMMO) if self.slot_loaded[s] and (s not in airborne_slots) and (self._slot_actor(s) is not None)]
        if self.ammo <= 0 or (not avail_slots):
            self._play_sfx("arty_radio_deny")
            if self.ammo <= 0:
                msg = f"Подвес дрона-матки пуст (перезарядка: {max(1, int(round(self.reload_timer)))} с)"
            else:
                msg = f"Все {len(self.drones)} FPV уже в воздухе!"
            self.last_bda_ru = msg
            self._set_banner(msg, 2.2)
            return {"ok": False, "reason": "no_ammo" if self.ammo <= 0 else "pool_full"}

        salvo_cands = self._select_recon_salvo_targets(allow_crosshair_fallback=bool(enter_goggles))
        if not salvo_cands:
            self._play_sfx("arty_radio_deny")
            msg = "FPV: наведите прицел на цели ИИ (СОЛДАТ / ПВО / ПИКАП / МИНИГАН / СТУГНА-П) или [3]"
            self.last_bda_ru = msg
            self._set_banner(msg, 2.6)
            return {"ok": False, "reason": "no_yolo_lock"}

        salvo_targets = salvo_cands[:len(avail_slots)]
        yr = math.radians(float(self.drone.yaw))
        fx, fy = math.cos(yr), math.sin(yr)
        rx, ry = -fy, fx
        ignores = self._get_world_ignores()

        launched_ids: List[int] = []
        launched_dists: List[int] = []
        n_salvo = len(salvo_targets)
        salvo_id = self.salvo_seq + 1

        for rank, tgt in enumerate(salvo_targets):
            slot_idx = avail_slots[rank]
            act = self._slot_actor(slot_idx)
            if not act:
                continue

            tx, ty, tz = tgt["xyz"]
            hx_cm, hy_cm, _hz_cm = self.MOTHERSHIP_HARDPOINTS_CM[slot_idx]
            lx, ly, lz = self.hardpoint_world_xyz(
                slot_idx,
                float(self.drone.x),
                float(self.drone.y),
                float(self.drone.z),
                0.0,
                0.0,
                float(self.drone.yaw),
            )
            # Nudge drop point slightly down & forward of camera lens so swarm fan-out fills top edge of [2] view
            lx += fx * 28.0
            ly += fy * 28.0
            lz -= 26.0

            los_blocked = False
            if self.w_sim and unreal is not None:
                h_sp = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(float(self.drone.x), float(self.drone.y), float(self.drone.z)),
                    unreal.Vector(lx, ly, lz),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                los_blocked = bool(h_sp)
            if los_blocked:
                lx = float(self.drone.x) + fx * 55.0
                ly = float(self.drone.y) + fy * 55.0
                lz = float(self.drone.z) - 42.0

            lat_sign = 1.0 if hy_cm >= 0.0 else -1.0
            lat_mps = lat_sign * (2.0 + 0.85 * abs(hy_cm) * 0.01)
            fwd_mps = 14.5 + (0.9 if hx_cm > 0.0 else -0.4)
            drop_vz_mps = -4.2 - 0.15 * float(rank % 4)
            drop_vx = fx * fwd_mps + rx * lat_mps
            drop_vy = fy * fwd_mps + ry * lat_mps

            init_yaw = (float(self.drone.yaw) + lat_sign * (8.0 + abs(hy_cm) * 0.05)) % 360.0
            quad = FpvAcroQuadState(lx, ly, lz, yaw_deg=init_yaw, pitch_deg=-15.0, init_speed_mps=15.0, cam_tilt_deg=4.0)
            quad.vx_mps = drop_vx
            quad.vy_mps = drop_vy
            quad.vz_mps = drop_vz_mps
            guid = Ue4ImuAcroGuidance(max_tilt_deg=58.0)

            self.seq_id += 1
            did = self.seq_id
            self.slot_loaded[slot_idx] = False
            self.total_launched += 1

            d_obj = {
                "id": did,
                "salvo_id": salvo_id,
                "last_attacker_ru": "",
                "slot_idx": slot_idx,
                "act": act,
                "quad": quad,
                "guidance": guid,
                "target_xyz": (tx, ty, tz),
                "target_item": tgt.get("item"),
                "cls": tgt["cls"],
                "cls_ru": tgt["cls_ru"],
                "surface": tgt["surface"],
                "win_norm": tgt["win_norm"],
                "auto_homing": True,
                "dive_played": False,
                "drop_until_t": 0.28 + 0.03 * float(rank),
                "drop_vel_mps": (drop_vx, drop_vy, drop_vz_mps),
                "cur_scale": self.DOCKED_SCALE,
                "hp": 100.0,
                "jam": 0.0,
                "signal_q": 1.0,
                "static_level": 0.04,
                "aa_threat": False,
                "hit_flash_t": 0.0,
                "sense_acc": (0.20 * float(rank)) / float(max(1, n_salvo)),
                "aa_next_burst_t": 0.0,
                "cam_fwd": None,
                "man_yaw": float(init_yaw),
                "man_pitch": -15.0,
                "man_roll": 0.0,
                "manual_input": (0.0, 0.0, False, False),
            }
            self.drones.append(d_obj)

            if self.rt and unreal is not None:
                self.rt._show(act)
                act.set_actor_scale3d(unreal.Vector(self.DOCKED_SCALE, self.DOCKED_SCALE, self.DOCKED_SCALE))
                r_d, p_d, y_d = quad.to_ue4_rotator()
                act.set_actor_location_and_rotation(
                    unreal.Vector(lx, ly, lz),
                    unreal.Rotator(r_d, p_d, y_d),
                    False,
                    True,
                )

            dist_m = int(round(math.sqrt((tx - lx) ** 2 + (ty - ly) ** 2 + (tz - lz) ** 2) * 0.01))
            launched_ids.append(did)
            launched_dists.append(dist_m)
            if self.rt:
                self.rt._log(
                    f"[Дрон-Матка -> FPV #{did} (подвес #{slot_idx + 1})] Пуск по цели {tgt['cls_ru']} ({dist_m} м)"
                )

        if not launched_ids:
            return {"ok": False, "reason": "pool_full"}

        self.salvo_seq = salvo_id
        kf = getattr(self.rt, "kill_feed", None) if self.rt else None
        if kf is not None:
            kf.start_salvo("FPV", salvo_id, len(launched_ids), stage_ru=f"РОЙ {len(launched_ids)} FPV")

        self.ammo = sum(1 for ok in self.slot_loaded if ok)
        self.launch_cd = self.LAUNCH_COOLDOWN_S
        self._play_sfx("fpv_arm_beep")
        if len(launched_ids) >= 2:
            self._play_sfx("fpv_arm_beep", delay_s=0.11)

        if enter_goggles:
            self.enter_goggles(launched_ids[0])
            if len(launched_ids) > 1:
                self._set_banner(
                    f"ЗАЛП РОЯ: {len(launched_ids)} FPV! ОЧКИ 4:3 #{launched_ids[0]}  |  [3] Перекл. дрон  •  [2] Назад на Матку",
                    3.0,
                )
        else:
            if len(launched_ids) == 1:
                msg = f"ПУСК С ПОДВЕСА: FPV #{launched_ids[0]} -> {salvo_targets[0]['cls_ru']} ({launched_dists[0]} м)  |  [3] Очки 4:3"
            else:
                msg = f"ЗАЛП ДРОНА-МАТКИ: {len(launched_ids)} FPV по {len(launched_ids)} целям ИИ!  |  [3] Очки 4:3 (ост. {self.ammo}/12)"
            self.last_bda_ru = msg
            self._set_banner(msg, 3.0)

        if self.drone and hasattr(self.drone, "sync_mothership_visuals"):
            self.drone.sync_mothership_visuals()

        return {
            "ok": True,
            "launched_count": len(launched_ids),
            "drone_ids": launched_ids,
            "drone_id": launched_ids[0],
            "cls": salvo_targets[0]["cls"],
            "dist_m": launched_dists[0],
        }

    def launch_bot_salvo(self, bot_targets: List[dict]) -> dict:
        """Launches 1..4 autonomous enemy FPV kamikaze drones from the Mothership Bot rack."""
        if not self.drone or (not self.drone.deployed) or self.drone.downed_respawn_t > 0.0:
            return {"ok": False, "reason": "mothership_offline"}
        if self.launch_cd > 0.0:
            return {"ok": False, "reason": "cooldown"}

        airborne_slots = {int(d["slot_idx"]) for d in self.drones if d.get("slot_idx") is not None}
        avail_slots = [s for s in range(self.MAX_AMMO) if self.slot_loaded[s] and (s not in airborne_slots) and (self._slot_actor(s) is not None)]
        if self.ammo <= 0 or (not avail_slots) or len(self.drones) >= self.MAX_AMMO or (not bot_targets):
            return {"ok": False, "reason": "no_ammo_or_pool"}

        salvo_targets = list(bot_targets)[:len(avail_slots)]
        yr = math.radians(float(self.drone.yaw))
        fx, fy = math.cos(yr), math.sin(yr)
        rx, ry = -fy, fx
        ignores = self._get_world_ignores()

        launched_ids: List[int] = []
        n_salvo = len(salvo_targets)
        salvo_id = self.salvo_seq + 1

        for rank, tgt in enumerate(salvo_targets):
            slot_idx = avail_slots[rank]
            act = self._slot_actor(slot_idx)
            if not act:
                continue

            tx, ty, tz = float(tgt["x"]), float(tgt["y"]), float(tgt["z"])
            hx_cm, hy_cm, _hz_cm = self.MOTHERSHIP_HARDPOINTS_CM[slot_idx]
            lx, ly, lz = self.hardpoint_world_xyz(
                slot_idx,
                float(self.drone.x),
                float(self.drone.y),
                float(self.drone.z),
                0.0,
                0.0,
                float(self.drone.yaw),
            )
            lx += fx * 28.0
            ly += fy * 28.0
            lz -= 26.0

            lat_sign = 1.0 if hy_cm >= 0.0 else -1.0
            lat_mps = lat_sign * (2.0 + 0.85 * abs(hy_cm) * 0.01)
            fwd_mps = 14.5 + (0.9 if hx_cm > 0.0 else -0.4)
            drop_vz_mps = -4.2 - 0.15 * float(rank % 4)
            drop_vx = fx * fwd_mps + rx * lat_mps
            drop_vy = fy * fwd_mps + ry * lat_mps

            init_yaw = math.degrees(math.atan2(ty - ly, tx - lx)) % 360.0
            quad = FpvAcroQuadState(lx, ly, lz, yaw_deg=init_yaw, pitch_deg=-16.0, init_speed_mps=16.0, cam_tilt_deg=4.0)
            quad.vx_mps = drop_vx
            quad.vy_mps = drop_vy
            quad.vz_mps = drop_vz_mps
            guid = Ue4ImuAcroGuidance(max_tilt_deg=58.0)

            self.seq_id += 1
            did = self.seq_id
            self.slot_loaded[slot_idx] = False
            self.total_launched += 1

            tcls = str(tgt.get("cls", "soldier"))
            is_pl = bool(tgt.get("is_player", False))
            cls_ru = "БОЕЦ [ВЫ]" if is_pl else _CLS_RU.get(tcls, tcls.upper())
            d_obj = {
                "id": did,
                "salvo_id": salvo_id,
                "is_enemy_bot": True,
                "hunt_player": is_pl,
                "last_attacker_ru": "",
                "shot_down_weapon": "",
                "slot_idx": slot_idx,
                "act": act,
                "quad": quad,
                "guidance": guid,
                "target_xyz": (tx, ty, tz),
                "target_item": tgt.get("item"),
                "cls": tcls,
                "cls_ru": cls_ru,
                "surface": str(tgt.get("surface", "ground")),
                "win_norm": (0.0, 0.0),
                "auto_homing": True,
                "dive_played": False,
                "drop_until_t": 0.28 + 0.03 * float(rank),
                "drop_vel_mps": (drop_vx, drop_vy, drop_vz_mps),
                "cur_scale": self.DOCKED_SCALE,
                "hp": 45.0,
                "jam": 0.0,
                "signal_q": 1.0,
                "static_level": 0.04,
                "aa_threat": False,
                "hit_flash_t": 0.0,
                "sense_acc": (0.20 * float(rank)) / float(max(1, n_salvo)),
                "aa_next_burst_t": 0.0,
                "cam_fwd": None,
                "man_yaw": float(init_yaw),
                "man_pitch": -16.0,
                "man_roll": 0.0,
                "manual_input": (0.0, 0.0, False, False),
            }
            self.drones.append(d_obj)

            if self.rt and unreal is not None:
                self.rt._show(act)
                act.set_actor_scale3d(unreal.Vector(self.DOCKED_SCALE, self.DOCKED_SCALE, self.DOCKED_SCALE))
                r_d, p_d, y_d = quad.to_ue4_rotator()
                act.set_actor_location_and_rotation(
                    unreal.Vector(lx, ly, lz),
                    unreal.Rotator(r_d, p_d, y_d),
                    False,
                    True,
                )
            launched_ids.append(did)

        if not launched_ids:
            return {"ok": False, "reason": "pool_full"}

        self.salvo_seq = salvo_id
        kf = getattr(self.rt, "kill_feed", None) if self.rt else None
        if kf is not None:
            kf.start_salvo("FPV", salvo_id, len(launched_ids), stage_ru=f"РОЙ МАТКИ {len(launched_ids)} FPV", team="ENEMY")

        self.ammo = sum(1 for ok in self.slot_loaded if ok)
        self.launch_cd = 2.4
        if self.drone and hasattr(self.drone, "sync_mothership_visuals"):
            self.drone.sync_mothership_visuals()
        return {"ok": True, "launched_count": len(launched_ids), "drone_ids": launched_ids}

    def apply_player_weapon_hit(self, drone_obj: dict, dmg: float, weapon_key: str, attacker_ru: str) -> Tuple[bool, bool]:
        """Applies Player AK-47 or GP-25 damage against an airborne FPV drone; returns (hit_ok, killed)."""
        if drone_obj not in self.drones:
            return False, False
        drone_obj["hp"] = float(drone_obj.get("hp", 45.0)) - max(0.0, float(dmg))
        drone_obj["hit_flash_t"] = 0.25
        drone_obj["last_attacker_ru"] = str(attacker_ru)
        drone_obj["shot_down_weapon"] = str(weapon_key)
        if drone_obj["hp"] <= 0.0:
            q = drone_obj["quad"]
            self.drones = [dr for dr in self.drones if dr is not drone_obj]
            self._detonate_fpv(drone_obj, (q.x_cm, q.y_cm, q.z_cm), (0.0, 0.0, 1.0), None, shot_down=True)
            return True, True
        return True, False

    def enter_goggles(self, drone_id: Optional[int] = None) -> bool:
        if not self.drones:
            return False
        chosen = None
        if drone_id is not None:
            for d in self.drones:
                if d["id"] == drone_id:
                    chosen = d
                    break
        if chosen is None:
            chosen = self.drones[-1]

        was_goggles = (self.goggles_drone_id is not None)
        self.goggles_drone_id = chosen["id"]
        self.static_out_timer = 0.0
        self.fpv_yolo_lock = None
        if not self.drone.active:
            self.drone.enter()
        if not was_goggles:
            self._saved_recon_thermal = bool(self.drone.thermal_on)
            self._saved_recon_zoom = (float(self.drone.cur_zoom), float(self.drone.target_zoom))
        if self.drone.thermal_on:
            self.drone.set_thermal(False, play_sfx=False)
        if getattr(self.drone, "_zoom_bucket", 0) != 0 or float(getattr(self.drone, "cur_zoom", 1.0)) > 1.2:
            self.drone.cur_zoom = 1.0
            self.drone.target_zoom = 1.0
            self.drone._update_zoom_cvar(force=True)
        if chosen.get("act") and self.rt:
            self.rt._hide(chosen["act"])
        fps = getattr(self.drone, "fps", None)
        if fps:
            fps.mouse_locked = True
            fps._prev_cursor_xy = None
        if fps and getattr(fps, "audio", None):
            try:
                fps.audio.set_loop("fpv_acro_loop")
            except Exception:
                pass
        mode_s = "АВТО ИИ [F6/R]" if chosen["auto_homing"] else "РУЧНОЙ ACRO [F6/R]"
        self._set_banner(f"ОЧКИ FPV #{chosen['id']} 4:3  •  {mode_s}  •  [2] Назад на Разведчик", 2.8)
        if self.w_sim and unreal is not None:
            for cv in RENDER_PROFILE_FPV_GOGGLES:
                unreal.SystemLibrary.execute_console_command(self.w_sim, cv)
        if self.drone and hasattr(self.drone, "sync_mothership_visuals"):
            self.drone.sync_mothership_visuals()
        self._apply_goggles_camera()
        return True

    def enter_or_launch_goggles(self) -> bool:
        if self.drones:
            return self.enter_goggles(self.drones[0]["id"])
        res = self.launch_from_recon(enter_goggles=True)
        return bool(res.get("ok"))

    def cycle_goggles_drone(self) -> bool:
        if not self.drones:
            return False
        if len(self.drones) >= 2 and self.goggles_drone_id is not None:
            cur_idx = 0
            for idx, d in enumerate(self.drones):
                if d["id"] == self.goggles_drone_id:
                    cur_idx = idx
                    break
            nxt = self.drones[(cur_idx + 1) % len(self.drones)]
            if nxt.get("act") and self.rt:
                cur_d = self.get_goggles_drone()
                if cur_d and cur_d.get("act"):
                    self.rt._show(cur_d["act"])
            return self.enter_goggles(nxt["id"])
        self._set_banner(f"ОЧКИ FPV #{self.goggles_drone_id or 1} АКТИВНЫ ([F6/R] Авто/Ручной • [2] На Разведчик)", 1.8)
        return True

    def exit_goggles(self, play_sfx: bool = True, keep_static: bool = False) -> None:
        d = self.get_goggles_drone()
        if d and d.get("act") and self.rt:
            self.rt._show(d["act"])
        if not keep_static:
            self.static_out_timer = 0.0
        self.goggles_drone_id = None
        self.fpv_yolo_lock = None

        if self.drone and self.drone.active:
            if self._saved_recon_thermal and (not self.drone.thermal_on):
                self.drone.set_thermal(True, play_sfx=False)
            self._saved_recon_thermal = False
            if self._saved_recon_zoom is not None:
                self.drone.cur_zoom = float(self._saved_recon_zoom[0])
                self.drone.target_zoom = float(self._saved_recon_zoom[1])
                self._saved_recon_zoom = None
            self.drone._zoom_bucket = -1
            self.drone._last_pc_fov = -1.0
            self.drone._update_zoom_cvar(force=True)
            self.drone._apply_camera()
            if hasattr(self.drone, "sync_mothership_visuals"):
                self.drone.sync_mothership_visuals()
            fps = getattr(self.drone, "fps", None)
            if fps and getattr(fps, "audio", None):
                try:
                    fps.audio.set_loop("recon_hover_loop")
                    if play_sfx:
                        fps.audio.play("recon_link_on")
                except Exception:
                    pass
            self._set_banner("ВОЗВРАТ В ДРОН-МАТКУ ([K] залп FPV / [3] очки FPV)", 2.0)

    def _current_goggles_optics(self) -> Tuple[float, float]:
        from recon_drone_player import get_viewport_fov_driver
        _, asp = get_viewport_fov_driver().get_perspective_fov_and_aspect()
        aspect_win = max(1.0, min(3.6, float(asp)))
        fov_deg = 92.0
        vfov = 2.0 * math.degrees(math.atan(math.tan(math.radians(0.5 * fov_deg)) / aspect_win))
        crop_aspect = min(aspect_win, 4.0 / 3.0)
        return (vfov, crop_aspect)

    def _goggles_camera_pose_auto(self, d: dict):
        quad = d["quad"]
        cam_pos = (
            quad.x_cm + quad.fwd[0] * 20.0 + quad.up[0] * 5.0,
            quad.y_cm + quad.fwd[1] * 20.0 + quad.up[1] * 5.0,
            quad.z_cm + quad.fwd[2] * 20.0 + quad.up[2] * 5.0,
        )
        tx, ty, tz = d["target_xyz"]
        u_tgt = _norm((tx - cam_pos[0], ty - cam_pos[1], tz - cam_pos[2]))
        spd = quad.speed_mps()
        if spd > 2.5:
            u_vel = (quad.vx_mps / spd, quad.vy_mps / spd, quad.vz_mps / spd)
        else:
            u_vel = quad.fwd
        raw_fwd = _norm((
            u_vel[0] * 0.30 + u_tgt[0] * 0.70,
            u_vel[1] * 0.30 + u_tgt[1] * 0.70,
            u_vel[2] * 0.30 + u_tgt[2] * 0.70,
        ))
        prev = d.get("cam_fwd")
        if prev is not None:
            c_fwd = _norm((
                prev[0] * 0.72 + raw_fwd[0] * 0.28,
                prev[1] * 0.72 + raw_fwd[1] * 0.28,
                prev[2] * 0.72 + raw_fwd[2] * 0.28,
            ))
        else:
            c_fwd = raw_fwd
        d["cam_fwd"] = c_fwd
        up_ref = quad.up if abs(_dot(quad.up, c_fwd)) <= 0.94 else (0.0, 0.0, 1.0)
        if abs(_dot(up_ref, c_fwd)) > 0.94:
            up_ref = (1.0, 0.0, 0.0)
        c_right = _norm(_cross(up_ref, c_fwd))
        c_up = _norm(_cross(c_fwd, c_right))
        cam_rpy = basis_to_ue4_rpy(c_fwd, c_right, c_up)
        return (cam_pos, cam_rpy, c_fwd, c_right, c_up)

    def _goggles_camera_pose(self, d: dict):
        quad = d["quad"]
        if not d.get("auto_homing", True):
            r_m = float(d.get("man_roll", 0.0))
            p_m = float(d.get("man_pitch", -12.0))
            y_m = float(d.get("man_yaw", 0.0))
            fwd, right, up = basis_from_ue4_rpy(r_m, p_m, y_m)
            cam_pos = (
                quad.x_cm + fwd[0] * 20.0 + up[0] * 5.0,
                quad.y_cm + fwd[1] * 20.0 + up[1] * 5.0,
                quad.z_cm + fwd[2] * 20.0 + up[2] * 5.0,
            )
            cam_rpy = (r_m, p_m, y_m)
            return (cam_pos, cam_rpy, fwd, right, up)
        return self._goggles_camera_pose_auto(d)

    def _apply_goggles_camera(self) -> None:
        d = self.get_goggles_drone()
        if (not d) or (unreal is None) or (not self.drone):
            return
        from recon_drone_player import get_viewport_fov_driver
        cam_pos, cam_rpy, _, _, _ = self._goggles_camera_pose(d)
        eye_loc = unreal.Vector(float(cam_pos[0]), float(cam_pos[1]), float(cam_pos[2]))
        eye_rot = unreal.Rotator(float(cam_rpy[0]), float(cam_rpy[1]), float(cam_rpy[2]))
        fps = self.drone.fps
        need_fov = abs(float(getattr(self.drone, "_last_pc_fov", -1.0)) - 92.0) > 0.05
        if fps and fps.fps_cam:
            fps.fps_cam.set_actor_location_and_rotation(eye_loc, eye_rot, False, True)
            if need_fov and fps.fps_cam.camera_component:
                fps.fps_cam.camera_component.set_field_of_view(92.0)
        drv = get_viewport_fov_driver()
        if not drv.apply_camera_pose(
            eye_loc.x,
            eye_loc.y,
            eye_loc.z,
            float(cam_rpy[1]),
            float(cam_rpy[2]),
            float(cam_rpy[0]),
        ):
            unreal.EditorLevelLibrary.set_level_viewport_camera_info(eye_loc, eye_rot)
        self.drone._last_goggles_vp_pitch = float(cam_rpy[1])
        self.drone._last_goggles_vp_yaw = float(cam_rpy[2])
        drv.apply_fov(92.0, update_stored=True)
        if need_fov:
            if fps and fps.pc:
                try:
                    fps.pc.fov(92.0)
                except Exception:
                    pass
            self.drone._last_pc_fov = 92.0

    def _reacquire_boresight_target(self, d: dict, c_pos, c_fwd, c_right, c_up) -> None:
        u_ray = c_fwd
        used_yolo = False
        if self.fpv_yolo_lock and (time.monotonic() - self.fpv_yolo_ts) < 0.75:
            if "ex" in self.fpv_yolo_lock and "ey" in self.fpv_yolo_lock:
                vfov_g, asp_g = self._current_goggles_optics()
                u_ray = Ue4ImuAcroGuidance.ray_from_cam_err(
                    float(self.fpv_yolo_lock["ex"]),
                    float(self.fpv_yolo_lock["ey"]),
                    c_fwd,
                    c_right,
                    c_up,
                    vfov_deg=vfov_g,
                    aspect=asp_g,
                )
                used_yolo = True

        if not used_yolo:
            tx0, ty0, tz0 = d["target_xyz"]
            u_old = _norm((tx0 - c_pos[0], ty0 - c_pos[1], tz0 - c_pos[2]))
            if d.get("cls") != "manual" and _dot(u_old, c_fwd) >= math.cos(math.radians(32.0)):
                return

        placements = getattr(self.rt, "p6_placements", None) or []
        best_it = None
        best_key = None
        min_cos = 0.978  # ~12 deg cone around crosshair / YOLO ray
        for it in placements:
            if not it.get("alive", True):
                continue
            tcls = str(it.get("train_cls", "soldier"))
            ix = float(it["x"])
            iy = float(it["y"])
            iz = float(it["z"]) + (85.0 if tcls in ("soldier", "stugna_p", "minigun") else 110.0)
            rx, ry, rz = ix - c_pos[0], iy - c_pos[1], iz - c_pos[2]
            dist_cm = math.sqrt(rx * rx + ry * ry + rz * rz)
            if dist_cm < 120.0 or dist_cm > 165000.0:
                continue
            dot_v = (rx * u_ray[0] + ry * u_ray[1] + rz * u_ray[2]) / dist_cm
            if dot_v < min_cos:
                continue
            k = (_PRIO_MAP.get(tcls, 5), -dot_v)
            if best_key is None or k < best_key:
                best_key = k
                best_it = (it, ix, iy, iz, tcls)

        if best_it is not None:
            it, bx, by, bz, bcls = best_it
            surf = str(it.get("surface", "ground"))
            d["target_item"] = it
            d["target_xyz"] = (bx, by, bz)
            d["cls"] = bcls
            d["cls_ru"] = _CLS_RU.get(bcls, bcls)
            d["surface"] = surf
            d["win_norm"] = self._infer_window_outward_normal(bx, by, bz) if surf == "window" else (0.0, 0.0)
            return

        if self.w_sim and unreal is not None:
            s_v = unreal.Vector(c_pos[0], c_pos[1], c_pos[2])
            e_v = unreal.Vector(c_pos[0] + u_ray[0] * 185000.0, c_pos[1] + u_ray[1] * 185000.0, c_pos[2] + u_ray[2] * 185000.0)
            hw = unreal.SystemLibrary.line_trace_single(
                self.w_sim, s_v, e_v, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False,
                self._get_world_ignores(), unreal.DrawDebugTrace.NONE, True,
            )
            if hw:
                tup = hw.to_tuple()
                hp, hn = tup[5], tup[7]
                surf = "window" if abs(float(hn.z)) < 0.45 else "ground"
                d["target_item"] = None
                d["target_xyz"] = (float(hp.x), float(hp.y), float(hp.z) + 60.0)
                d["cls"] = "manual"
                d["cls_ru"] = "Точка крестика"
                d["surface"] = surf
                d["win_norm"] = (float(hn.x), float(hn.y)) if surf == "window" else (0.0, 0.0)
                return

        d["target_item"] = None
        d["target_xyz"] = (c_pos[0] + u_ray[0] * 75000.0, c_pos[1] + u_ray[1] * 75000.0, c_pos[2] + u_ray[2] * 75000.0)
        d["cls"] = "manual"
        d["cls_ru"] = "Точка крестика"
        d["surface"] = "ground"
        d["win_norm"] = (0.0, 0.0)

    def step_goggles_input(
        self,
        dt: float,
        fwd: float,
        rgt: float,
        spr: bool,
        mouse_dx: float,
        mouse_up: float,
        rmb_hold: bool,
        f6_edge: bool,
    ) -> None:
        d = self.get_goggles_drone()
        if not d:
            return
        dt = min(0.05, max(0.001, float(dt)))
        quad = d["quad"]
        if f6_edge:
            if d["auto_homing"]:
                _, cam_rpy, _, _, _ = self._goggles_camera_pose_auto(d)
                d["auto_homing"] = False
                d["man_roll"] = _clamp(float(cam_rpy[0]), -45.0, 45.0)
                d["man_pitch"] = _clamp(float(cam_rpy[1]), -78.0, 55.0)
                d["man_yaw"] = float(cam_rpy[2])
                quad.fwd, quad.right, quad.up = basis_from_ue4_rpy(d["man_roll"], d["man_pitch"], d["man_yaw"])
                quad.last_roll_deg = d["man_roll"]
                quad.last_pitch_deg = d["man_pitch"]
                quad.pitch_dps = 0.0
                quad.roll_dps = 0.0
                quad.yaw_dps = 0.0
                d["guidance"].reset_los()
                self._play_sfx("fpv_manual_beep")
                self._set_banner("FPV [F6/R]: РУЧНОЙ ACRO (WASD + Мышь • ПКМ — выровнять крылья)", 2.2)
                if self.rt:
                    self.rt._log(f"[FPV #{d['id']}] Переключён в РУЧНОЙ ACRO")
            else:
                c_pos, _, c_fwd, c_right, c_up = self._goggles_camera_pose(d)
                d["auto_homing"] = True
                d["cam_fwd"] = c_fwd
                d["guidance"].reset_los()
                self._reacquire_boresight_target(d, c_pos, c_fwd, c_right, c_up)
                self._play_sfx("fpv_lock_beep")
                self._set_banner(f"FPV [F6/R]: АВТО-ДОВОДКА ИИ ВКЛ -> {d['cls_ru']}!", 2.0)
                if self.rt:
                    self.rt._log(f"[FPV #{d['id']}] Переключён в АВТО-ДОВОДКУ ИИ -> {d['cls_ru']}")

        if not d["auto_homing"]:
            d["man_yaw"] = (float(d.get("man_yaw", 0.0)) + mouse_dx * 0.16 + rgt * 58.0 * dt) % 360.0
            d["man_pitch"] = _clamp(float(d.get("man_pitch", -12.0)) + mouse_up * 0.15, -78.0, 55.0)
            if rmb_hold:
                cur_r = float(d.get("man_roll", 0.0))
                d["man_roll"] = cur_r + (0.0 - cur_r) * min(1.0, 12.0 * dt)
            else:
                target_roll = _clamp(mouse_dx * 1.15 + rgt * 28.0, -48.0, 48.0)
                cur_r = float(d.get("man_roll", 0.0))
                d["man_roll"] = cur_r + (target_roll - cur_r) * min(1.0, 8.5 * dt)
            d["manual_input"] = (float(fwd), float(rgt), bool(spr), bool(rmb_hold))

    def _compute_signal_quality(self, d: dict, ignores: list) -> None:
        quad = d["quad"]
        dist_m = math.sqrt((quad.x_cm - self.drone.x) ** 2 + (quad.y_cm - self.drone.y) ** 2 + (quad.z_cm - self.drone.z) ** 2) * 0.01
        gz = float(self.rt._fast_ground_z(quad.x_cm, quad.y_cm)) if self.rt else 0.0
        agl_m = max(0.0, (quad.z_cm - gz) * 0.01)

        static_val = 0.04 + min(0.28, (dist_m / 1650.0) ** 1.3)
        if agl_m < 8.0:
            static_val += (8.0 - agl_m) * 0.035

        # Terrain/concrete Fresnel multipath blockage between Recon relay & FPV
        if self.w_sim and unreal is not None:
            occl = unreal.SystemLibrary.line_trace_single(
                self.w_sim,
                unreal.Vector(self.drone.x, self.drone.y, self.drone.z),
                unreal.Vector(quad.x_cm, quad.y_cm, quad.z_cm),
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False,
                ignores,
                unreal.DrawDebugTrace.NONE,
                True,
            )
            if occl:
                static_val += 0.28

        if d["hp"] < 99.0:
            static_val += 0.26
        static_val = _clamp(static_val + (d["jam"] / 100.0) * 0.35, 0.03, 0.94)
        d["static_level"] = static_val
        d["signal_q"] = _clamp(1.0 - static_val, 0.06, 0.99)

    def _spawn_aa_tracer(self, sx: float, sy: float, sz: float, ex: float, ey: float, ez: float) -> None:
        act = self._borrow_tracer_actor()
        if not act:
            return
        dx, dy, dz = ex - sx, ey - sy, ez - sz
        dist = max(100.0, math.sqrt(dx * dx + dy * dy + dz * dz))
        dur = max(0.08, min(0.32, dist / 24000.0))
        yaw = math.degrees(math.atan2(dy, dx))
        pitch = math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy))))
        if self.rt:
            self.rt._show(act)
            act.set_actor_location_and_rotation(unreal.Vector(sx, sy, sz), unreal.Rotator(0.0, pitch, yaw), False, True)
        self.aa_tracers.append({
            "act": act,
            "sx": sx, "sy": sy, "sz": sz,
            "ex": ex, "ey": ey, "ez": ez,
            "t": 0.0, "dur": dur,
        })

    def _step_aa_tracers(self, dt: float) -> None:
        rem = []
        for tr in self.aa_tracers:
            tr["t"] += dt
            a = tr["t"] / max(0.05, tr["dur"])
            if a >= 1.0:
                if tr.get("act") and self.rt:
                    self.rt._hide(tr["act"])
                continue
            cx = tr["sx"] + (tr["ex"] - tr["sx"]) * a
            cy = tr["sy"] + (tr["ey"] - tr["sy"]) * a
            cz = tr["sz"] + (tr["ez"] - tr["sz"]) * a
            if tr.get("act"):
                tr["act"].set_actor_location(unreal.Vector(cx, cy, cz), False, True)
            rem.append(tr)
        self.aa_tracers = rem

    def _step_enemy_aa_defense(self, d: dict, ignores: list) -> None:
        """Un-suppressed active AA / Pickup-AA / Vulcan units within 95 m engage airborne FPV."""
        if getattr(self.rt, "air_defense", None) is not None:
            return
        if (not self.rt) or (not getattr(self.rt, "p6_placements", None)):
            return
        quad = d["quad"]
        if quad.flight_t < 1.20:
            d["aa_threat"] = False
            return
        arty = getattr(self.drone, "arty", None)
        sim_t = float(arty.sim_time) if arty else time.monotonic()

        cands = []
        for item in self.rt.p6_placements:
            if not item.get("alive", True):
                continue
            tcls = item.get("train_cls", "")
            if tcls not in ("aa_system", "pickup_aa", "minigun"):
                continue
            # Artillery suppression silences enemy AA crews!
            if sim_t < float(item.get("suppressed_until", 0.0)):
                continue
            ix, iy, iz = float(item["x"]), float(item["y"]), float(item["z"]) + 145.0
            dist_cm = math.sqrt((ix - quad.x_cm) ** 2 + (iy - quad.y_cm) ** 2 + (iz - quad.z_cm) ** 2)
            if dist_cm <= 9500.0:
                cands.append((dist_cm, item, ix, iy, iz))

        if not cands:
            d["aa_threat"] = False
            return

        cands.sort(key=lambda c: c[0])
        shooter = None
        s_dist_cm = 9500.0
        six = siy = siz = 0.0
        for dist_cm, item, ix, iy, iz in cands[:3]:
            if self.w_sim and unreal is not None:
                blk = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(ix, iy, iz),
                    unreal.Vector(quad.x_cm, quad.y_cm, quad.z_cm),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                if blk:
                    continue
            shooter = item
            s_dist_cm = dist_cm
            six, siy, siz = ix, iy, iz
            break

        if shooter is None:
            d["aa_threat"] = False
            return

        d["aa_threat"] = True
        if sim_t < float(d.get("aa_next_burst_t", 0.0)):
            return

        iid = id(shooter)
        cadence = 2.2 if shooter.get("crippled", False) else 1.20
        d["aa_next_burst_t"] = sim_t + cadence
        self._aa_last_fire[iid] = sim_t
        if (sim_t - float(self._last_aa_sfx_t)) >= 0.16:
            self._last_aa_sfx_t = sim_t
            self._play_sfx("aa_autocannon_burst")
        for _ in range(3):
            j = 360.0 if shooter.get("crippled", False) else 240.0
            self._spawn_aa_tracer(
                six, siy, siz,
                quad.x_cm + self.rng.uniform(-j, j),
                quad.y_cm + self.rng.uniform(-j, j),
                quad.z_cm + self.rng.uniform(-j, j),
            )

        dist_m = s_dist_cm * 0.01
        spd = quad.speed_mps()
        evasion_mul = 0.65 if spd > 22.0 else (0.84 if spd > 15.0 else 1.0)
        crip_mul = 0.28 if shooter.get("crippled", False) else 1.0
        p_hit = _clamp(0.17 * (1.0 - dist_m / 105.0) * evasion_mul * crip_mul, 0.03, 0.19)
        if self.rng.random() <= p_hit:
            d["hp"] -= 36.0
            d["jam"] = min(100.0, d["jam"] + 28.0)
            d["hit_flash_t"] = 0.40
            st_cls = shooter.get("train_cls", "aa_system")
            d["last_attacker_ru"] = (
                "Пикап ПВО" if st_cls == "pickup_aa"
                else ("Вулкан 20мм" if st_cls == "minigun" else "ПВО ЗУ-23")
            )
            quad.roll_dps += self.rng.choice((-1.0, 1.0)) * 42.0
            quad.yaw_dps += self.rng.uniform(-22.0, 22.0)
            self._play_sfx("fpv_static_burst")
            if d["hp"] <= 0.0:
                d["shot_down"] = True
                return
            if d["id"] == self.goggles_drone_id:
                self._set_banner("⚠ ПОПАДАНИЕ ОСКОЛКОВ ПВО — ПОМЕХИ ВИДЕО!", 1.8)

    def _detonate_fpv(self, d: dict, imp_xyz: Tuple[float, float, float], norm_xyz: Tuple[float, float, float], hit_tup, shot_down: bool = False) -> None:
        if d.get("act") and self.rt:
            self.rt._hide(d["act"])
        ix, iy, iz = imp_xyz
        nx, ny, nz = norm_xyz
        is_goggles = (d["id"] == self.goggles_drone_id)
        if is_goggles:
            self.static_out_timer = 0.55
            self.goggles_drone_id = None
            self.fpv_yolo_lock = None

        breach_obbs = []
        is_bldg_hit = False
        ab_sys = getattr(self.rt, "arch_breach", None) if self.rt else None
        if self.rt:
            fl_z = float(self.rt._fast_ground_z(ix, iy))
            hit_act = hit_tup[9] if (hit_tup and len(hit_tup) > 9) else None
            act_nm = hit_act.get_name() if hit_act else ""
            is_bldg_act = bool(
                hit_act
                and (not act_nm.startswith("Pripyat_City_S"))
                and (not act_nm.startswith("Pripyat_Trees_"))
                and (not act_nm.startswith("Pripyat_Grass_"))
            )
            is_bldg_hit = bool(is_bldg_act or abs(nz) < 0.60 or (iz > fl_z + 180.0) or (d.get("surface") in ("window", "roof")))
            if hasattr(self.rt, "spawn_artillery_he_explosion"):
                try:
                    self.rt.spawn_artillery_he_explosion(
                        (ix, iy, iz),
                        (nx, ny, nz),
                        fl_z,
                        is_bldg_hit=is_bldg_hit,
                        scale_mul=(0.45 if shot_down else 0.62),
                    )
                except Exception:
                    pass
            else:
                try:
                    self.rt._trigger_vfx_exp((ix, iy, iz), scale_val=(0.75 if shot_down else 0.95))
                except Exception:
                    pass
                if getattr(self.rt, "destr_eng", None):
                    try:
                        self.rt.destr_eng.spawn_detonation_vfx((ix, iy, iz), fl_z, scale_mul=(0.55 if shot_down else 0.78), emit_rising_plume=False)
                    except Exception:
                        pass
            inf_mgr = getattr(self.rt, "infantry", None)
            if inf_mgr is not None:
                try:
                    inf_mgr.on_threat(ix, iy, 2200.0, "fpv")
                except Exception:
                    pass
            ad_mgr = getattr(self.rt, "air_defense", None)
            if ad_mgr is not None:
                try:
                    ad_mgr.on_threat(ix, iy, 2800.0, "fpv")
                except Exception:
                    pass
            if (not shot_down) and ab_sys:
                try:
                    if hasattr(ab_sys, "make_drone_apartment_breach"):
                        breach_obbs = ab_sys.make_drone_apartment_breach(hit_tup, (ix, iy, iz), (nx, ny, nz)) or []
                except Exception as exc:
                    print(f"[WARN_FPV_BREACH] {exc}", flush=True)
                if (not breach_obbs) and abs(nz) < 0.60 and hit_tup:
                    try:
                        quad = d["quad"]
                        ab_sys.make_breach(hit_tup, (quad.vx_mps, quad.vy_mps, quad.vz_mps))
                    except Exception:
                        pass
            if (not shot_down) and (not breach_obbs) and hasattr(self.rt, "spawn_scorch_decal"):
                try:
                    self.rt.spawn_scorch_decal((ix, iy, iz), (nx, ny, nz), radius_cm=210.0)
                except Exception:
                    pass

        hit_building_interior = bool((not shot_down) and (is_bldg_hit or bool(breach_obbs)))
        if hit_building_interior:
            self._bldg_boom_seq += 1
            b_close = "fpv_bldg_boom_1" if (self._bldg_boom_seq % 2 == 1) else "fpv_bldg_boom_2"
            if is_goggles:
                self._play_sfx("fpv_static_burst")
                self._play_sfx(b_close)
                self._play_sfx("bldg_rubble_cascade", delay_s=0.16)
                self.last_fpv_boom_sfx_key = b_close
            else:
                now_mono = time.monotonic()
                if (now_mono - float(self._last_boom_sfx_t)) >= 0.12:
                    self._last_boom_sfx_t = now_mono
                    dist_cm = math.sqrt((ix - self.drone.x) ** 2 + (iy - self.drone.y) ** 2 + (iz - self.drone.z) ** 2)
                    delay_s = min(1.8, max(0.0, dist_cm / 34300.0))
                    if dist_cm < 18500.0:
                        boom_k = b_close
                        rubble_k = "bldg_rubble_cascade"
                        rubble_dt = 0.16
                    else:
                        boom_k = "fpv_bldg_boom_far"
                        rubble_k = "bldg_rubble_cascade_far"
                        rubble_dt = 0.20
                    self.last_fpv_boom_sfx_key = boom_k
                    self._play_sfx(boom_k, delay_s=delay_s)
                    self._play_sfx(rubble_k, delay_s=delay_s + rubble_dt)
                    self._play_sfx("ak_urban_echo", delay_s=delay_s + 0.28)
        elif is_goggles:
            self._play_sfx("fpv_static_burst")
            self._play_sfx("gp25_boom")
            self.last_fpv_boom_sfx_key = "gp25_boom"
        else:
            now_mono = time.monotonic()
            if (now_mono - float(self._last_boom_sfx_t)) >= 0.12:
                self._last_boom_sfx_t = now_mono
                dist_cm = math.sqrt((ix - self.drone.x) ** 2 + (iy - self.drone.y) ** 2 + (iz - self.drone.z) ** 2)
                delay_s = min(1.8, max(0.0, dist_cm / 34300.0))
                boom_k = "gp25_boom" if dist_cm < 18000.0 else "gp25_boom_far"
                self.last_fpv_boom_sfx_key = boom_k
                self._play_sfx(boom_k, delay_s=delay_s)
                self._play_sfx("ak_urban_echo", delay_s=delay_s + 0.14)

        if shot_down:
            self.total_lost_aa += 1
            kf = getattr(self.rt, "kill_feed", None) if self.rt else None
            is_bot_d = bool(d.get("is_enemy_bot", False))
            if kf is not None:
                kf.record_salvo_unit_resolved(
                    kind="FPV",
                    salvo_id=int(d.get("salvo_id") or 0),
                    killed_items=[],
                    weapon=str(d.get("shot_down_weapon") or "fpv_pg7"),
                    attacker_ru=(f"FPV МАТКИ #{d['id']}" if is_bot_d else f"РОЙ FPV #{d['id']}"),
                    shot_down=True,
                    shot_down_by_ru=str(d.get("last_attacker_ru") or "ПВО Р6"),
                    drone_id=int(d["id"]),
                    team=("ENEMY" if is_bot_d else "FRIENDLY"),
                )
            bda = (
                f"✔ СБИТ FPV МАТКИ #{d['id']} ({d.get('last_attacker_ru') or 'ПВО'})!"
                if is_bot_d
                else f"✖ FPV #{d['id']} СБИТ ПВО! Подавите ПВО залпом Д-30 [G] перед пуском!"
            )
            self.last_bda_ru = bda
            self._set_banner(bda, 2.8)
            if self.rt:
                self.rt._log(f"[FPV #{d['id']}] {bda}")
            return

        # ПГ-7ВЛ shaped-charge warhead: decisive precision kill <= 2.8m, frag out to 7.5m, suppression <= 10m
        kills_now = 0
        dmg_now = 0
        placements = getattr(self.rt, "p6_placements", None) or []
        arty = getattr(self.drone, "arty", None)
        sim_t = float(arty.sim_time) if arty else time.monotonic()
        ignores = self._get_world_ignores()
        cookoff = []
        killed_records: List[dict] = []

        for item in placements:
            if not item.get("alive", True):
                continue
            tcls = item.get("train_cls", "soldier")
            if tcls == "stugna_p" and getattr(self.rt, "sandbox_p6_mode", False):
                continue
            tx, ty, tz = float(item["x"]), float(item["y"]), float(item["z"])
            surf = str(item.get("surface", "ground"))
            in_drone_breach = bool(breach_obbs and ab_sys and ab_sys.point_in_any_obb(breach_obbs, tx, ty, tz + 75.0))
            if in_drone_breach:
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
                    cookoff.append((tx, ty, tz + 65.0))
                if tcls in ("pickup_aa", "aa_system", "minigun"):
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
            d_m = math.sqrt((tx - ix) ** 2 + (ty - iy) ** 2 + (tz - iz) ** 2) * 0.01
            if d_m > 10.5:
                continue
            if tcls in ("soldier", "aa_system", "pickup_aa", "minigun"):
                item["suppressed_until"] = max(float(item.get("suppressed_until", 0.0)), sim_t + 12.0)
                item["suppressed_until_mono"] = max(float(item.get("suppressed_until_mono", 0.0)), time.monotonic() + 12.0)
                if tcls == "soldier" and _p6_setup:
                    _p6_setup.set_p6_item_posture(item, suppressed=True)

            if d_m > 7.5:
                continue
            los_ok = (d_m <= 2.8)
            if (not los_ok) and arty and hasattr(arty, "_has_blast_los"):
                los_ok = arty._has_blast_los(imp_xyz, norm_xyz, (tx, ty, tz), ignores)
            if not los_ok:
                continue

            dmg = 360.0 if d_m <= 2.8 else max(38.0, 118.0 - (d_m - 2.8) * 16.0)
            item["hp"] = float(item.get("hp", 100.0)) - dmg
            item["damaged"] = True
            dmg_now += 1
            if item["hp"] <= 0.0:
                kills_now += 1
                is_cook = bool(tcls in ("pickup_aa", "aa_system", "stugna_p"))
                killed_records.append({
                    "cls": tcls,
                    "surface": surf,
                    "bkey": str(item.get("bkey", "")),
                    "collapse": False,
                    "cookoff": is_cook,
                    "direct": bool(d_m <= 2.8),
                })
                if _p6_setup:
                    _p6_setup.register_p6_target_neutralized(self.rt, item)
                else:
                    item["alive"] = False
                    if item.get("act") and self.rt:
                        self.rt._hide(item["act"])
                if is_cook:
                    cookoff.append((tx, ty, tz + 65.0))
            elif tcls in ("pickup_aa", "aa_system", "minigun", "stugna_p") and _p6_setup:
                _p6_setup.set_p6_item_posture(item, suppressed=False, crippled=True)

        if cookoff and self.rt:
            for cx, cy, cz in cookoff[:2]:
                fl_c = float(self.rt._fast_ground_z(cx, cy))
                if hasattr(self.rt, "spawn_artillery_he_explosion"):
                    self.rt.spawn_artillery_he_explosion((cx, cy, cz), (0.0, 0.0, 1.0), fl_c, is_bldg_hit=False, scale_mul=0.58)
                elif getattr(self.rt, "destr_eng", None):
                    self.rt.destr_eng.spawn_detonation_vfx((cx, cy, cz), fl_c, scale_mul=0.85, emit_rising_plume=False)

        fps_p = getattr(self.drone, "fps", None) if self.drone else None
        if fps_p and (not fps_p.downed) and (not self.drone.active) and (not fps_p.overview_mode):
            d_pl_m = math.sqrt((fps_p.x - ix) ** 2 + (fps_p.y - iy) ** 2 + ((fps_p.z + 95.0) - iz) ** 2) * 0.01
            if d_pl_m <= 7.8:
                vis_pl = (d_pl_m <= 2.2)
                if (not vis_pl) and self.w_sim and unreal is not None:
                    blk_p = unreal.SystemLibrary.line_trace_single(
                        self.w_sim,
                        unreal.Vector(ix, iy, iz + 20.0),
                        unreal.Vector(fps_p.x, fps_p.y, fps_p.z + 110.0),
                        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                        False,
                        ignores,
                        unreal.DrawDebugTrace.NONE,
                        True,
                    )
                    vis_pl = not bool(blk_p)
                if vis_pl:
                    was_down = bool(fps_p.downed)
                    raw_dmg = 82.0 * max(0.22, 1.0 - d_pl_m / 8.0)
                    fps_p.hurt_player(raw_dmg, source_ru=f"FPV МАТКИ #{d['id']}")
                    dmg_now += 1
                    if (not was_down) and fps_p.downed:
                        kills_now += 1
                        killed_records.append({
                            "cls": "PLAYER_SOLDIER",
                            "surface": "ground",
                            "bkey": "",
                            "collapse": False,
                            "cookoff": False,
                            "direct": bool(d_pl_m <= 2.8),
                        })

        self.total_kills += kills_now
        self.total_damaged += dmg_now
        kf = getattr(self.rt, "kill_feed", None) if self.rt else None
        is_bot_d = bool(d.get("is_enemy_bot", False))
        if kf is not None:
            kf.record_salvo_unit_resolved(
                kind="FPV",
                salvo_id=int(d.get("salvo_id") or 0),
                killed_items=killed_records,
                weapon="fpv_pg7",
                attacker_ru=(f"FPV МАТКИ #{d['id']}" if is_bot_d else f"РОЙ FPV #{d['id']}"),
                damaged_extra=max(0, int(dmg_now) - int(kills_now)),
                drone_id=int(d["id"]),
                team=("ENEMY" if is_bot_d else "FRIENDLY"),
            )
        if kills_now > 0:
            bda = f"✔ FPV #{d['id']} ПОРАЗИЛ ЦЕЛЬ ({d['cls_ru']}): уничтожено {kills_now}!"
        elif dmg_now > 0:
            bda = f"FPV #{d['id']} БЛИЗКИЙ РАЗРЫВ ({d['cls_ru']}): повреждено {dmg_now}"
        else:
            tx_t, ty_t, tz_t = d["target_xyz"]
            miss_m = math.sqrt((ix - tx_t) ** 2 + (iy - ty_t) ** 2 + (iz - tz_t) ** 2) * 0.01
            bda = f"FPV #{d['id']} ВЗРЫВ ({miss_m:.1f} м от {d['cls_ru']})"
        self.last_bda_ru = bda
        self._set_banner(bda, 2.8)
        if self.rt:
            self.rt._log(f"[FPV #{d['id']}] {bda}")

    def tick(self, dt: float) -> None:
        dt = min(0.05, max(0.001, float(dt)))
        if self.launch_cd > 0.0:
            self.launch_cd = max(0.0, self.launch_cd - dt)
        if self.ammo < self.MAX_AMMO:
            r_mul = max(0.5, min(3.5, float(getattr(self, "reload_speed_mul", 1.0))))
            self.reload_timer += dt * r_mul
            if self.reload_timer >= self.RELOAD_ONE_S:
                self.reload_timer -= self.RELOAD_ONE_S
                airborne_slots = {int(dr["slot_idx"]) for dr in self.drones if dr.get("slot_idx") is not None}
                for s_idx in range(self.MAX_AMMO - 1, -1, -1):
                    if (not self.slot_loaded[s_idx]) and (s_idx not in airborne_slots):
                        self.slot_loaded[s_idx] = True
                        break
                self.ammo = sum(1 for ok in self.slot_loaded if ok)
                if self.drone and hasattr(self.drone, "sync_mothership_visuals"):
                    self.drone.sync_mothership_visuals()
        else:
            self.reload_timer = 0.0

        self._step_aa_tracers(dt)

        if self.static_out_timer > 0.0:
            self.static_out_timer = max(0.0, self.static_out_timer - dt)
            if self.static_out_timer <= 0.0 and self.goggles_drone_id is None:
                self.exit_goggles(play_sfx=True, keep_static=False)

        if not self.drones:
            return
        self._tick_frame = (self._tick_frame + 1) & 0xFFFF
        ignores = self._get_world_ignores()
        ab = getattr(self.rt, "arch_breach", None) if self.rt else None
        if self.rt and getattr(self.rt, "destr_eng", None):
            wind_mps = (
                _clamp((self.rt.destr_eng.wind_vx / 100.0) * 0.14, -4.5, 4.5),
                _clamp((self.rt.destr_eng.wind_vy / 100.0) * 0.14, -4.5, 4.5),
                0.0,
            )
        else:
            wind_mps = (0.0, 0.0, 0.0)
        vfov_g, asp_g = self._current_goggles_optics()
        rem = []
        fpv_detonated_this_frame = 0

        for d in self.drones:
            quad = d["quad"]
            guid = d["guidance"]
            if d.get("hit_flash_t", 0.0) > 0.0:
                d["hit_flash_t"] = max(0.0, d["hit_flash_t"] - dt)
            d["jam"] = max(0.0, float(d.get("jam", 0.0)) - dt * 16.0)

            d["sense_acc"] = float(d.get("sense_acc", 0.20)) + dt
            if d["sense_acc"] >= 0.35:
                d["sense_acc"] = 0.0
                if not d.get("is_enemy_bot", False):
                    self._compute_signal_quality(d, ignores)
            if d.get("shot_down", False):
                if fpv_detonated_this_frame < 1:
                    fpv_detonated_this_frame += 1
                    self._detonate_fpv(d, (quad.x_cm, quad.y_cm, quad.z_cm), (0.0, 0.0, 1.0), None, shot_down=True)
                else:
                    if d.get("act") and self.rt:
                        self.rt._hide(d["act"])
                    rem.append(d)
                continue
            if d.get("pending_imp") is not None:
                if fpv_detonated_this_frame < 1:
                    fpv_detonated_this_frame += 1
                    p_imp, p_norm, p_tup = d["pending_imp"]
                    self._detonate_fpv(d, p_imp, p_norm, p_tup, shot_down=False)
                else:
                    rem.append(d)
                continue

            tx, ty, tz = d["target_xyz"]
            t_item = d.get("target_item")
            if d.get("hunt_player"):
                fps_p = getattr(self.drone, "fps", None) if self.drone else None
                if fps_p and (not fps_p.downed):
                    d_to_pl = math.sqrt((fps_p.x - quad.x_cm) ** 2 + (fps_p.y - quad.y_cm) ** 2 + ((fps_p.z + 95.0) - quad.z_cm) ** 2)
                    if d_to_pl > 450.0:
                        tx, ty, tz = float(fps_p.x), float(fps_p.y), float(fps_p.z) + 95.0
                        d["target_xyz"] = (tx, ty, tz)
            elif t_item and t_item.get("alive", True):
                tx = float(t_item["x"])
                ty = float(t_item["y"])
                tz = float(t_item["z"]) + (85.0 if t_item.get("train_cls") in ("soldier", "stugna_p", "minigun") else 110.0)
                d["target_xyz"] = (tx, ty, tz)
            elif t_item and (not t_item.get("alive", True)) and (d["auto_homing"] or (d["id"] != self.goggles_drone_id)):
                busy_ids = {id(o.get("target_item")) for o in self.drones if o is not d and o.get("target_item") and o["target_item"].get("alive", True)}
                best_re = None
                best_re_d2 = 45000.0 * 45000.0
                for cand_it in (getattr(self.rt, "p6_placements", None) or []):
                    if (not cand_it.get("alive", True)) or cand_it.get("train_cls") == "stugna_p" or cand_it.get("passive_atgm"):
                        continue
                    if cand_it.get("train_cls") not in ("pickup_aa", "aa_system", "minigun", "soldier"):
                        continue
                    cx_i, cy_i, cz_i = float(cand_it["x"]), float(cand_it["y"]), float(cand_it["z"])
                    d2_i = (cx_i - tx) ** 2 + (cy_i - ty) ** 2 + (cz_i - tz) ** 2
                    if id(cand_it) in busy_ids:
                        d2_i *= 2.5
                    if d2_i < best_re_d2:
                        best_re_d2 = d2_i
                        best_re = cand_it
                if best_re is not None:
                    rcls = str(best_re.get("train_cls", "soldier"))
                    rsurf = str(best_re.get("surface", "ground"))
                    tx = float(best_re["x"])
                    ty = float(best_re["y"])
                    tz = float(best_re["z"]) + (85.0 if rcls in ("soldier", "minigun") else 110.0)
                    d["target_item"] = best_re
                    d["target_xyz"] = (tx, ty, tz)
                    d["cls"] = rcls
                    d["cls_ru"] = _CLS_RU.get(rcls, rcls)
                    d["surface"] = rsurf
                    d["win_norm"] = self._infer_window_outward_normal(tx, ty, tz) if rsurf == "window" else (0.0, 0.0)

            is_goggles = (d["id"] == self.goggles_drone_id)
            if d["auto_homing"] or (not is_goggles):
                dx_2 = tx - quad.x_cm
                dy_2 = ty - quad.y_cm
                dist_2d = max(1.0, math.hypot(dx_2, dy_2))
                cruise_spd = 23.5
                if d["surface"] == "window" and dist_2d > 1700.0:
                    wnx, wny = d["win_norm"]
                    if dist_2d > 5500.0:
                        ux, uy = dx_2 / dist_2d, dy_2 / dist_2d
                        gz_here = float(self.rt._fast_ground_z(quad.x_cm, quad.y_cm)) if self.rt else (tz - 300.0)
                        fl_t = float(self.rt._fast_ground_z(tx, ty)) if self.rt else (tz - 300.0)
                        cruise_z = max(gz_here + 5800.0, fl_t + 5200.0, tz + 2400.0)
                        step_2d = min(dist_2d - 3200.0, 22000.0)
                        wp = (quad.x_cm + ux * step_2d, quad.y_cm + uy * step_2d, cruise_z)
                        cruise_spd = 34.0
                    else:
                        wp = (tx + wnx * 1650.0, ty + wny * 1650.0, tz + 45.0)
                        cruise_spd = 26.5
                    term_flag = False
                elif d["surface"] != "window" and dist_2d > 14000.0:
                    ux, uy = dx_2 / dist_2d, dy_2 / dist_2d
                    gz_here = float(self.rt._fast_ground_z(quad.x_cm, quad.y_cm)) if self.rt else (tz - 300.0)
                    fl_t = float(self.rt._fast_ground_z(tx, ty)) if self.rt else (tz - 300.0)
                    cruise_z = max(gz_here + 5800.0, fl_t + 5800.0, tz + 3000.0)
                    step_2d = min(dist_2d - 4200.0, 22000.0)
                    wp = (quad.x_cm + ux * step_2d, quad.y_cm + uy * step_2d, cruise_z)
                    cruise_spd = 34.5
                    term_flag = False
                elif d["surface"] != "window" and dist_2d > 2200.0:
                    ux, uy = dx_2 / dist_2d, dy_2 / dist_2d
                    fl_t = float(self.rt._fast_ground_z(tx, ty)) if self.rt else (tz - 300.0)
                    wp = (tx - ux * 850.0, ty - uy * 850.0, max(tz + 2600.0, fl_t + 4400.0))
                    cruise_spd = 31.0
                    term_flag = False
                else:
                    wp = (tx, ty, tz)
                    term_flag = True
                    if not d["dive_played"]:
                        d["dive_played"] = True
                        if is_goggles:
                            self._play_sfx("fpv_dive_scream")

                if is_goggles and self.fpv_yolo_lock and (time.monotonic() - self.fpv_yolo_ts) < 0.65:
                    if "ex" in self.fpv_yolo_lock and "ey" in self.fpv_yolo_lock:
                        cpos, _, cf, cr, cu = self._goggles_camera_pose(d)
                        u_los = guid.ray_from_cam_err(
                            float(self.fpv_yolo_lock["ex"]),
                            float(self.fpv_yolo_lock["ey"]),
                            cf,
                            cr,
                            cu,
                            vfov_deg=vfov_g,
                            aspect=asp_g,
                        )
                        dist_3d = max(350.0, math.sqrt((tx - quad.x_cm) ** 2 + (ty - quad.y_cm) ** 2 + (tz - quad.z_cm) ** 2))
                        wp_y = (cpos[0] + u_los[0] * dist_3d, cpos[1] + u_los[1] * dist_3d, cpos[2] + u_los[2] * dist_3d)
                        wp = (
                            wp[0] * 0.35 + wp_y[0] * 0.65,
                            wp[1] * 0.35 + wp_y[1] * 0.65,
                            wp[2] * 0.35 + wp_y[2] * 0.65,
                        )
                        term_flag = True

                px0, py0, pz0 = quad.x_cm, quad.y_cm, quad.z_cm
                if quad.flight_t < float(d.get("drop_until_t", 0.0)) and (not is_goggles):
                    dvx, dvy, dvz = d.get("drop_vel_mps", (quad.vx_mps, quad.vy_mps, quad.vz_mps))
                    alpha_drop = min(1.0, 9.0 * dt)
                    quad.vx_mps += (dvx - quad.vx_mps) * alpha_drop
                    quad.vy_mps += (dvy - quad.vy_mps) * alpha_drop
                    quad.vz_mps += (dvz - quad.vz_mps) * alpha_drop
                    quad.flight_t += dt
                    quad.x_cm += quad.vx_mps * dt * 100.0
                    quad.y_cm += quad.vy_mps * dt * 100.0
                    quad.z_cm += quad.vz_mps * dt * 100.0
                    nx_q, ny_q, nz_q = quad.x_cm, quad.y_cm, quad.z_cm
                else:
                    thr, pr, rr, yr = guid.compute_controls(quad, dt, wp, yolo_err_xy=None, cruise_mps=cruise_spd, terminal=term_flag)
                    nx_q, ny_q, nz_q = quad.step(
                        dt, thr, pr, rr, yr, wind_mps=wind_mps, jam_norm=min(1.0, d["jam"] / 100.0)
                    )
            else:
                px0, py0, pz0 = quad.x_cm, quad.y_cm, quad.z_cm
                fwd_in, rgt_in, spr_in, _rmb_in = d.get("manual_input", (0.0, 0.0, False, False))
                r_m = float(d.get("man_roll", 0.0))
                p_m = float(d.get("man_pitch", -12.0))
                y_m = float(d.get("man_yaw", 0.0))
                jam_n = min(1.0, float(d.get("jam", 0.0)) / 100.0)
                if jam_n > 0.12:
                    r_m = _clamp(r_m + jam_n * 7.5 * math.sin(quad.flight_t * 9.5), -52.0, 52.0)
                    y_m = (y_m + jam_n * 5.0 * math.cos(quad.flight_t * 7.2)) % 360.0
                quad.fwd, quad.right, quad.up = basis_from_ue4_rpy(r_m, p_m, y_m)
                quad.last_roll_deg = r_m
                quad.last_pitch_deg = p_m
                if fwd_in > 0.2:
                    spd_des = 33.0 if spr_in else 25.0
                elif fwd_in < -0.2:
                    spd_des = 7.0
                else:
                    spd_des = 14.5
                lat_mps = float(rgt_in) * 4.5
                vx_des = quad.fwd[0] * spd_des + quad.right[0] * lat_mps + wind_mps[0] * 0.25
                vy_des = quad.fwd[1] * spd_des + quad.right[1] * lat_mps + wind_mps[1] * 0.25
                vz_des = quad.fwd[2] * spd_des + quad.right[2] * lat_mps - 0.75
                alpha_v = min(1.0, 6.2 * dt)
                quad.vx_mps += (vx_des - quad.vx_mps) * alpha_v
                quad.vy_mps += (vy_des - quad.vy_mps) * alpha_v
                quad.vz_mps += (vz_des - quad.vz_mps) * alpha_v
                quad.flight_t += dt
                quad.x_cm += quad.vx_mps * dt * 100.0
                quad.y_cm += quad.vy_mps * dt * 100.0
                quad.z_cm += quad.vz_mps * dt * 100.0
                nx_q, ny_q, nz_q = quad.x_cm, quad.y_cm, quad.z_cm

            tgt_dist = math.sqrt((nx_q - tx) ** 2 + (ny_q - ty) ** 2 + (nz_q - tz) ** 2)
            r_d, p_d, y_d = quad.to_ue4_rotator()
            if (not is_goggles) and d.get("act"):
                scl_t = min(1.0, max(0.0, float(quad.flight_t) / 0.38))
                target_scl = self.DOCKED_SCALE + (self.FLIGHT_SCALE - self.DOCKED_SCALE) * scl_t
                cur_scl = float(d.get("cur_scale", -1.0))
                snap_full = (target_scl >= self.FLIGHT_SCALE - 0.005)
                if snap_full:
                    target_scl = self.FLIGHT_SCALE
                if abs(target_scl - cur_scl) > (1e-4 if snap_full else 0.02):
                    d["cur_scale"] = target_scl
                    d["act"].set_actor_scale3d(unreal.Vector(target_scl, target_scl, target_scl))
                if (
                    (tgt_dist <= 7500.0 or float(quad.flight_t) < 0.45)
                    or (tgt_dist <= 14000.0 and ((int(d["id"]) + self._tick_frame) & 1) == 0)
                    or (((int(d["id"]) + self._tick_frame) % 3) == 0)
                ):
                    d["act"].set_actor_location_and_rotation(
                        unreal.Vector(nx_q, ny_q, nz_q),
                        unreal.Rotator(r_d, p_d, y_d),
                        False,
                        False,
                    )

            imp_xyz = None
            norm_xyz = (0.0, 0.0, 1.0)
            hit_tup = None
            fl_here = float(self.rt._fast_ground_z(nx_q, ny_q)) if self.rt else 0.0
            if tgt_dist > 11500.0 and nz_q > (fl_here + 3400.0):
                do_wall_trace = (((int(d["id"]) + self._tick_frame) & 3) == 0)
            else:
                do_wall_trace = (tgt_dist <= 4500.0) or (((int(d["id"]) + self._tick_frame) & 1) == 0)
            if do_wall_trace and self.w_sim and unreal is not None:
                t_from = d.get("last_trace_xyz") or (px0, py0, pz0)
                hw = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(t_from[0], t_from[1], t_from[2]),
                    unreal.Vector(nx_q, ny_q, nz_q),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                d["last_trace_xyz"] = (nx_q, ny_q, nz_q)
                if hw:
                    tup = hw.to_tuple()
                    hp, hn = tup[5], tup[7]
                    if not (ab and ab.passable(hp.x, hp.y, hp.z)):
                        imp_xyz = (float(hp.x), float(hp.y), float(hp.z))
                        norm_xyz = (float(hn.x), float(hn.y), float(hn.z))
                        hit_tup = tup
            elif not do_wall_trace:
                if not d.get("last_trace_xyz"):
                    d["last_trace_xyz"] = (px0, py0, pz0)

            if imp_xyz is None:
                # Proximity fuse against active target item & contact fuse against nearby P6 target
                if (d["auto_homing"] or (not is_goggles)) and tgt_dist <= 245.0:
                    imp_xyz = (tx, ty, tz)
                elif tgt_dist <= 1800.0 or is_goggles:
                    near_it = self._find_nearest_p6_item(nx_q, ny_q, nz_q, max_dist_cm=245.0)
                    if near_it is not None and not (d.get("is_enemy_bot") and near_it.get("train_cls") == "stugna_p"):
                        imp_xyz = (float(near_it["x"]), float(near_it["y"]), float(near_it["z"]) + 85.0)
                if imp_xyz is None and self.rt:
                    fl_z = float(self.rt._fast_ground_z(nx_q, ny_q))
                    if nz_q <= fl_z + 24.0:
                        imp_xyz = (nx_q, ny_q, fl_z + 10.0)

            if imp_xyz is not None or quad.flight_t > self.MAX_FLIGHT_TIME_S:
                p_imp = imp_xyz or (nx_q, ny_q, nz_q)
                if fpv_detonated_this_frame < 1:
                    fpv_detonated_this_frame += 1
                    self._detonate_fpv(d, p_imp, norm_xyz, hit_tup, shot_down=False)
                else:
                    d["pending_imp"] = (p_imp, norm_xyz, hit_tup)
                    if d.get("act") and self.rt:
                        self.rt._hide(d["act"])
                    rem.append(d)
                continue

            rem.append(d)

        self.drones = rem
        if self.goggles_drone_id is not None and self.drone.active:
            self._apply_goggles_camera()

    def _project_recon_markers(self) -> list:
        if (not self.drones) or (not self.drone) or (not self.drone.active) or (self.goggles_drone_id is not None):
            return []
        cf, cr, cu = self.drone._cam_basis()
        vfov, asp = self.drone._current_vfov_and_aspect()
        tan_hv = math.tan(math.radians(0.5 * vfov))
        tan_hh = tan_hv * asp
        cpos = (self.drone.x, self.drone.y, self.drone.z)
        out = []
        for d in self.drones:
            q = d["quad"]
            rx, ry, rz = q.x_cm - cpos[0], q.y_cm - cpos[1], q.z_cm - cpos[2]
            zf = rx * cf[0] + ry * cf[1] + rz * cf[2]
            if zf < 150.0:
                continue
            xr = rx * cr[0] + ry * cr[1] + rz * cr[2]
            yu = rx * cu[0] + ry * cu[1] + rz * cu[2]
            u = 0.5 + 0.5 * ((xr / zf) / max(1e-4, tan_hh))
            v = 0.5 - 0.5 * ((yu / zf) / max(1e-4, tan_hv))
            if -0.05 <= u <= 1.05 and -0.05 <= v <= 1.05:
                dist_tgt = int(round(math.sqrt((d["target_xyz"][0] - q.x_cm) ** 2 + (d["target_xyz"][1] - q.y_cm) ** 2 + (d["target_xyz"][2] - q.z_cm) ** 2) * 0.01))
                out.append({"id": d["id"], "u": round(u, 4), "v": round(v, 4), "cls_ru": d["cls_ru"], "dist_m": dist_tgt, "aa_threat": bool(d["aa_threat"])})
        return out

    def hud_dict(self) -> dict:
        gd = self.get_goggles_drone()
        g_info = {}
        if gd is not None:
            q = gd["quad"]
            _, cam_rpy, _, _, _ = self._goggles_camera_pose(gd)
            gz = float(self.rt._fast_ground_z(q.x_cm, q.y_cm)) if self.rt else 0.0
            dist_tgt = math.sqrt((gd["target_xyz"][0] - q.x_cm) ** 2 + (gd["target_xyz"][1] - q.y_cm) ** 2 + (gd["target_xyz"][2] - q.z_cm) ** 2) * 0.01
            batt_v = max(13.8, 16.8 - (q.flight_t / self.MAX_FLIGHT_TIME_S) * 2.8)
            g_info = {
                "id": gd["id"],
                "cls": gd["cls"],
                "cls_ru": gd["cls_ru"],
                "auto_homing": bool(gd["auto_homing"]),
                "speed_kmh": int(round(q.speed_mps() * 3.6)),
                "agl_m": round(max(0.0, (q.z_cm - gz) * 0.01), 1),
                "dist_m": int(round(dist_tgt)),
                "roll": round(float(cam_rpy[0]), 1),
                "pitch": round(float(cam_rpy[1]), 1),
                "batt_v": round(batt_v, 1),
                "flight_s": round(float(q.flight_t), 1),
                "signal_pct": int(round(gd["signal_q"] * 100.0)),
                "static_level": round(float(gd["static_level"]), 2),
                "aa_threat": bool(gd["aa_threat"]),
                "hit_flash": bool(gd.get("hit_flash_t", 0.0) > 0.0),
            }
        lead = self.drones[-1] if self.drones else None
        lead_dist_m = 0
        if lead is not None:
            q = lead["quad"]
            lead_dist_m = int(round(math.sqrt((lead["target_xyz"][0] - q.x_cm) ** 2 + (lead["target_xyz"][1] - q.y_cm) ** 2 + (lead["target_xyz"][2] - q.z_cm) ** 2) * 0.01))

        return {
            "ammo": int(self.ammo),
            "max_ammo": int(self.MAX_AMMO),
            "reload_s": round(max(0.0, self.RELOAD_ONE_S - self.reload_timer), 1) if self.ammo < self.MAX_AMMO else 0.0,
            "airborne": len(self.drones),
            "goggles_active": bool(self.is_goggles_active()),
            "static_out": bool(self.static_out_timer > 0.0),
            "goggles": g_info,
            "lead_cls_ru": lead["cls_ru"] if lead else "",
            "lead_dist_m": lead_dist_m,
            "launched": int(self.total_launched),
            "kills": int(self.total_kills),
            "lost_aa": int(self.total_lost_aa),
            "bda": self.last_bda_ru,
            "markers": self._project_recon_markers(),
        }
