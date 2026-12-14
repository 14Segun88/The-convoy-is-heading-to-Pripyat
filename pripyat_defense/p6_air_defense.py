# -*- coding: utf-8 -*-
"""
District P6 Anti-Aircraft Defense (Roof + Ground ZU-23/Pickups/Vulcan), 3.5 km Ballistic
Tracers, Dual Reload Animations, CC0 Acoustic Delay & A-Life Pickup Relocation (`p6_air_defense.py`).
Strictly leaves all 12 `stugna_p` units untouched (passive) for Stage 2.
Note: Must remain Python 3.7.7 compatible (no `:=`, no `X | Y` type unions).
"""

from __future__ import annotations

import math
import random
import time
import unreal

AA_MAX_RANGE_CM = 350000.0       # 3.5 km max ballistic travel range
RECON_FIRST_SPOT_RANGE_CM = 68000.0  # 680 m naked-eye initial detection limit before flare cueing
RECON_VISUAL_LOSS_RANGE_CM = 77000.0  # 770 m (+~90-100m retreat) loses naked-eye visual lock on Mothership
AA_FPV_SPOT_RANGE_CM = 32000.0   # 320 m close-in un-cued visual detection on small 7-inch FPV
AA_FPV_CUED_RANGE_CM = 46000.0   # 460 m flare-cued visual acquisition range on small 7-inch FPV
FLARE_RISE_DUR_S = 2.35
FLARE_TOTAL_DUR_S = 22.0
FLARE_COOLDOWN_GLOBAL_S = 11.5
MAX_ACTIVE_FLARES = 1
FLARE_SAME_SECTOR_RADIUS_CM = 38000.0
FLARE_SEARCH_CONE_COS = 0.58     # ~54.5 deg search cone around active signal flare
FLARE_NEAR_DRONE_CM = 58000.0    # 580 m sector cue radius around flare point
AA_CLIP_SIZE_ZU23 = 40
AA_CLIP_SIZE_VULCAN = 60
AA_SPARE_CLIPS_INIT = 3          # 4 clips total (1 loaded + 3 spare = 160 / 240 rounds)
AA_RELOAD_DUR_S = 3.60
MAX_VISUAL_TRACERS = 18
MAX_ACTIVE_TRACERS = 30

CAL_SPECS = {
    "AA_23MM": {"vel_cm_s": 97000.0, "max_range_cm": AA_MAX_RANGE_CM, "mat_key": "DRONE", "thick": 0.40},
    "AA_VULCAN": {"vel_cm_s": 85000.0, "max_range_cm": AA_MAX_RANGE_CM, "mat_key": "DRONE", "thick": 0.34},
    "AK_762": {"vel_cm_s": 71500.0, "max_range_cm": 150000.0, "mat_key": "HUMAN", "thick": 0.24},
}


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def _norm_yaw_deg(yaw):
    y = float(yaw) % 360.0
    return y - 360.0 if y > 180.0 else y


class P6AirDefenseManager:
    """Manages P6 ZU-23, Toyota AA Pickup & Vulcan air defense, dual reload, 3.5 km tracers & audio."""

    def __init__(self, rt):
        self.rt = rt
        self.w_sim = rt.w_sim
        self.rng = random.Random(getattr(rt, "stage2_seed", None))
        self.mounts = []
        self.mounts_by_id = {}
        self.mount_gunner_by_id = {}
        self.active_tracers = []
        self.active_flares = []
        self.hot_zones = []
        self._cached_ignores = None
        self._los_cursor = 0
        self._spot_cursor = 0
        self._flare_los_cursor = 0
        self._flare_slot_cursor = 0
        self._flare_id_seq = 0
        self._last_flare_launch_t = -30.0
        self._last_aa_sfx_t = -10.0
        self._last_whiz_sfx_t = -10.0
        self._last_reload_sfx_t = -10.0
        self._tracer_frame = 0
        self.last_tick_ms = 0.0

        # Telemetry & verification counters
        self.aa_shots_fired = 0
        self.aa_reloads_started = 0
        self.aa_reloads_completed = 0
        self.aa_sfx_played = 0
        self.tracer_whiz_played = 0
        self.aa_hits_on_recon = 0
        self.aa_hits_on_fpv = 0
        self.pickup_relocations = 0
        self.flares_launched = 0
        self.shots_without_flare_los = 0
        self.visual_disengagements = 0

        self.rebuild_from_sandbox()

    def rebuild_from_sandbox(self):
        self.mounts = []
        self.mounts_by_id = {}
        self.mount_gunner_by_id = {}
        self.active_tracers = []
        self.active_flares = []
        self.hot_zones = []
        self._cached_ignores = None
        self._los_cursor = 0
        self._spot_cursor = 0
        self._flare_los_cursor = 0
        self._flare_slot_cursor = 0
        self._flare_id_seq = 0
        self._last_flare_launch_t = -30.0
        self.aa_shots_fired = 0
        self.aa_reloads_started = 0
        self.aa_reloads_completed = 0
        self.aa_sfx_played = 0
        self.tracer_whiz_played = 0
        self.aa_hits_on_recon = 0
        self.aa_hits_on_fpv = 0
        self.pickup_relocations = 0
        self.flares_launched = 0
        self.shots_without_flare_los = 0
        self.visual_disengagements = 0
        self._tracer_frame = 0

        self.expire_all_flares()
        for tr_act in (getattr(self.rt, "pool_tracer", None) or []):
            if tr_act:
                try:
                    self.rt._hide(tr_act)
                except Exception:
                    pass

        for item in (getattr(self.rt, "p6_placements", None) or []):
            tcls = str(item.get("train_cls", ""))
            # Strictly keep Stugna-P untouched in Stage 2!
            if tcls not in ("aa_system", "pickup_aa", "minigun"):
                continue
            is_vulcan = (tcls == "minigun")
            clip_sz = AA_CLIP_SIZE_VULCAN if is_vulcan else AA_CLIP_SIZE_ZU23
            mnt = {
                "id": str(item["id"]),
                "item": item,
                "tcls": tcls,
                "cal": ("AA_VULCAN" if is_vulcan else "AA_23MM"),
                "surface": str(item.get("surface", "ground")),
                "bkey": str(item.get("bkey", "")),
                "range_cm": AA_MAX_RANGE_CM,
                "clip_size": clip_sz,
                "ammo": clip_sz,
                "clips_left": AA_SPARE_CLIPS_INIT,
                "out_of_ammo": False,
                "state": "READY",
                "reload_t": 0.0,
                "acquire_t": 0.0,
                "burst_left": 0,
                "shot_cd": 0.0,
                "burst_cd": self.rng.uniform(0.3, 1.4),
                "target": None,
                "aim_yaw": float(item.get("yaw", 0.0)),
                "aim_pitch": 22.0,
                "recoil_t": 0.0,
                "sfx_burst_done": False,
                "reloc_path": [],
                "reloc_idx": 0,
                "reloc_speed": 760.0,
                "flare_vis_ok": False,
                "seen_flare_id": -1,
                "seen_flare_ref": None,
                "flare_vis_until": 0.0,
                "flare_search_ready_t": 0.0,
                "alert_state": "PATROL",
            }
            self.mounts.append(mnt)
            self.mounts_by_id[mnt["id"]] = mnt
            self._sync_mount_transform(mnt)

        print("P6_AIR_DEFENSE_READY mounts=%d stugna_untouched=True" % len(self.mounts))

    def _trace_ignores(self):
        if self._cached_ignores is None:
            ig = []
            fp = getattr(self.rt, "fps_player", None)
            if fp and hasattr(fp, "_get_trace_ignores"):
                try:
                    ig.extend(fp._get_trace_ignores())
                except Exception:
                    pass
            seen = {id(x) for x in ig if x}
            cands = []
            for it in (getattr(self.rt, "p6_placements", None) or []):
                if it.get("act"):
                    cands.append(it["act"])
                if it.get("turret_act"):
                    cands.append(it["turret_act"])
            inf = getattr(self.rt, "infantry", None)
            if inf:
                cands.extend(a for a in inf.sk_pool if a)
            for grp_nm in ("pool_flare_cores", "pool_flare_rays_a", "pool_flare_rays_b"):
                cands.extend(a for a in (getattr(self.rt, grp_nm, None) or []) if a)
            for a in cands:
                if (not a) or (id(a) in seen):
                    continue
                try:
                    if not a.get_actor_enable_collision():
                        continue
                except Exception:
                    pass
                ig.append(a)
                seen.add(id(a))
            self._cached_ignores = ig
        return self._cached_ignores

    def _hide_flare_slot(self, slot):
        for grp_nm in ("pool_flare_cores", "pool_flare_rays_a", "pool_flare_rays_b"):
            pool = getattr(self.rt, grp_nm, None) or []
            if 0 <= slot < len(pool) and pool[slot]:
                try:
                    self.rt._hide(pool[slot])
                except Exception:
                    pass
        lights = getattr(self.rt, "pool_flare_lights", None) or []
        if 0 <= slot < len(lights) and lights[slot]:
            try:
                plc = lights[slot].point_light_component
                if plc:
                    plc.set_intensity(0.0)
                lights[slot].set_actor_hidden_in_game(True)
            except Exception:
                pass
        smks = getattr(self.rt, "pool_flare_smoke", None) or []
        if 0 <= slot < len(smks) and smks[slot]:
            try:
                smks[slot].particle_system_component.deactivate_system()
                smks[slot].set_actor_location(unreal.Vector(-85000.0, 420000.0, -4000.0), False, False)
            except Exception:
                pass

    def expire_all_flares(self):
        """Force-expire and hide all active 3D Signal Flares cleanly."""
        self.active_flares = []
        for s in range(4):
            self._hide_flare_slot(s)
        for m in self.mounts:
            m["flare_vis_ok"] = False
            m["seen_flare_id"] = -1
            m["seen_flare_ref"] = None
            m["flare_vis_until"] = 0.0
            m["alert_state"] = "PATROL"
            if m.get("target") and m["target"].get("kind") == "RECON":
                m["target"] = None
                m["burst_left"] = 0
        inf = getattr(self.rt, "infantry", None)
        if inf:
            for ag in getattr(inf, "agents", []):
                ag["flare_vis_ok"] = False
                ag["seen_flare_id"] = -1
                ag["seen_flare_ref"] = None
                ag["flare_vis_until"] = 0.0
                ag["alert_state"] = "PATROL"
                if ag.get("ak_target") and ag["ak_target"].get("kind") == "RECON":
                    ag["ak_target"] = None
                    ag["ak_burst_left"] = 0

    def should_launch_flare_for_recon(self, rx, ry, rz, sim_t):
        if len(self.active_flares) >= MAX_ACTIVE_FLARES:
            return False
        if (sim_t - float(self._last_flare_launch_t)) < FLARE_COOLDOWN_GLOBAL_S:
            return False
        for fl in self.active_flares:
            if (fl["ttl"] - fl["age"]) <= 3.0:
                continue
            d = math.sqrt((fl["tx"] - rx) ** 2 + (fl["ty"] - ry) ** 2 + (fl["tz"] - rz) ** 2)
            if d <= FLARE_SAME_SECTOR_RADIUS_CM:
                return False
        return True

    def launch_signal_flare(self, spotter_xyz, target_xyz, shooter_id="", spotter_kind="INFANTRY"):
        """Launch a giant RSP-30 parachute signal flare toward a spotted Recon Drone."""
        sim_t = time.monotonic()
        sx, sy, sz = float(spotter_xyz[0]), float(spotter_xyz[1]), float(spotter_xyz[2]) + 150.0
        tx, ty, tz = float(target_xyz[0]), float(target_xyz[1]), float(target_xyz[2])

        while len(self.active_flares) >= MAX_ACTIVE_FLARES:
            old_fl = self.active_flares.pop(0)
            self._hide_flare_slot(int(old_fl["slot"]))

        # Choose an unused pool slot if available, else cycle oldest slot
        used_slots = {int(fl["slot"]) for fl in self.active_flares}
        slot = None
        for i in range(4):
            cand = (self._flare_slot_cursor + i) % 4
            if cand not in used_slots:
                slot = cand
                break
        if slot is None:
            slot = self._flare_slot_cursor % 4
            self.active_flares = [fl for fl in self.active_flares if int(fl["slot"]) != slot]
            self._hide_flare_slot(slot)
        self._flare_slot_cursor = (slot + 1) % 4

        dx, dy = tx - sx, ty - sy
        d2d = math.hypot(dx, dy)
        if d2d > 50.0:
            ux, uy = dx / d2d, dy / d2d
        else:
            ux, uy = 0.0, -1.0
        horiz_run = min(24000.0, max(5500.0, d2d * 0.48))
        ax = sx + ux * horiz_run
        ay = sy + uy * horiz_run
        az = max(sz + 14500.0, min(tz - 2500.0, sz + 26000.0))

        self._flare_id_seq += 1
        fl = {
            "id": self._flare_id_seq,
            "slot": slot,
            "sx": sx,
            "sy": sy,
            "sz": sz,
            "ax": ax,
            "ay": ay,
            "az": az,
            "tx": tx,
            "ty": ty,
            "tz": tz,
            "x": sx,
            "y": sy,
            "z": sz,
            "age": 0.0,
            "ttl": FLARE_TOTAL_DUR_S,
            "launched_t": sim_t,
            "next_burn_sfx_t": 0.65,
            "shooter_id": str(shooter_id),
            "spotter_kind": str(spotter_kind),
        }
        self.active_flares.append(fl)
        self._last_flare_launch_t = sim_t
        self.flares_launched += 1

        # Spatial RSP-30 rocket launch acoustic cue
        ox, oy, oz = self._observer_xyz()
        d_m = math.sqrt((sx - ox) ** 2 + (sy - oy) ** 2 + (sz - oz) ** 2) * 0.01
        if d_m < 2800.0:
            self._play_sfx_spatial("signal_flare_launch" if d_m < 850.0 else "signal_flare_launch_far", (sx, sy, sz), min_interval_s=0.05)

        # Lightweight smoke puff at RSP-30 launch (avoids heavy P_Smoke particle overdraw)
        try:
            de = getattr(self.rt, "destr_eng", None)
            if de is not None and hasattr(de, "_spawn_smoke_puff"):
                de._spawn_smoke_puff(
                    x=sx,
                    y=sy,
                    z=sz + 40.0,
                    vx=0.0,
                    vy=0.0,
                    vz=190.0,
                    sc0=2.2,
                    sc1=6.5,
                    dur=2.6,
                    is_dust=False,
                    cam_l=unreal.Vector(ox, oy, oz),
                )
        except Exception:
            pass

        print("P6_SIGNAL_FLARE_LAUNCHED id=%d slot=%d by=%s:%s apex_m=%.1f" % (
            fl["id"], slot, spotter_kind, str(shooter_id), az * 0.01
        ))
        return fl

    def _step_signal_flares(self, dt):
        if not self.active_flares:
            return
        ox, oy, oz = self._observer_xyz()
        cores = getattr(self.rt, "pool_flare_cores", None) or []
        rays_a = getattr(self.rt, "pool_flare_rays_a", None) or []
        rays_b = getattr(self.rt, "pool_flare_rays_b", None) or []
        lights = getattr(self.rt, "pool_flare_lights", None) or []
        smks = getattr(self.rt, "pool_flare_smoke", None) or []

        base_c = getattr(self.rt, "flare_core_base_scale", (11.5, 11.5, 11.5))
        base_a = getattr(self.rt, "flare_ray_a_base_scale", (22.5, 2.4, 2.4))
        base_b = getattr(self.rt, "flare_ray_b_base_scale", (2.4, 2.4, 22.5))

        kept = []
        for fl in self.active_flares:
            fl["age"] += dt
            age = float(fl["age"])
            ttl = float(fl["ttl"])
            if age >= ttl:
                self._hide_flare_slot(int(fl["slot"]))
                continue

            if age <= FLARE_RISE_DUR_S:
                u = age / FLARE_RISE_DUR_S
                ease = 1.0 - ((1.0 - u) ** 2.2)
                fl["x"] = fl["sx"] + (fl["ax"] - fl["sx"]) * ease
                fl["y"] = fl["sy"] + (fl["ay"] - fl["sy"]) * ease
                fl["z"] = fl["sz"] + (fl["az"] - fl["sz"]) * ease
            else:
                fl["x"] += 110.0 * dt
                fl["y"] -= 75.0 * dt
                fl["z"] = max(fl["sz"] + 2500.0, fl["z"] - 340.0 * dt)

            fx, fy, fz = float(fl["x"]), float(fl["y"]), float(fl["z"])
            fade_out = _clamp((ttl - age) / 2.5, 0.0, 1.0)
            pulse = (0.96 + 0.08 * math.sin(age * 19.0)) * fade_out
            ray_p_a = (1.02 + 0.12 * math.sin(age * 15.0)) * fade_out
            ray_p_b = (1.02 + 0.12 * math.cos(age * 13.0)) * fade_out
            slot = int(fl["slot"])
            loc = unreal.Vector(fx, fy, fz)

            if 0 <= slot < len(cores) and cores[slot]:
                act_c = cores[slot]
                act_c.set_actor_hidden_in_game(False)
                act_c.set_actor_location(loc, False, False)
                smc_c = act_c.static_mesh_component
                if smc_c:
                    smc_c.set_visibility(True, True)
                    smc_c.set_world_scale3d(unreal.Vector(base_c[0] * pulse, base_c[1] * pulse, base_c[2] * pulse))
            if (int(age * 60.0) & 1) == 0:
                if 0 <= slot < len(rays_a) and rays_a[slot]:
                    act_a = rays_a[slot]
                    act_a.set_actor_hidden_in_game(False)
                    act_a.set_actor_location_and_rotation(loc, unreal.Rotator(0.0, (age * 28.0) % 360.0, 0.0), False, False)
                    smc_a = act_a.static_mesh_component
                    if smc_a:
                        smc_a.set_visibility(True, True)
                        smc_a.set_world_scale3d(unreal.Vector(base_a[0] * ray_p_a, base_a[1] * ray_p_a, base_a[2] * ray_p_a))
                if 0 <= slot < len(rays_b) and rays_b[slot]:
                    act_b = rays_b[slot]
                    act_b.set_actor_hidden_in_game(False)
                    act_b.set_actor_location_and_rotation(loc, unreal.Rotator(0.0, (-age * 22.0) % 360.0, 0.0), False, False)
                    smc_b = act_b.static_mesh_component
                    if smc_b:
                        smc_b.set_visibility(True, True)
                        smc_b.set_world_scale3d(unreal.Vector(base_b[0] * ray_p_b, base_b[1] * ray_p_b, base_b[2] * ray_p_b))
            if 0 <= slot < len(lights) and lights[slot]:
                lt = lights[slot]
                lt.set_actor_hidden_in_game(True)
                plc = lt.point_light_component
                if plc:
                    plc.set_intensity(0.0)

            if age >= float(fl.get("next_burn_sfx_t", 999.0)):
                fl["next_burn_sfx_t"] = age + 2.25
                d_m = math.sqrt((fx - ox) ** 2 + (fy - oy) ** 2 + (fz - oz) ** 2) * 0.01
                if d_m < 2400.0:
                    self._play_sfx_spatial("signal_flare_burn", (fx, fy, fz), min_interval_s=0.25)

            kept.append(fl)
        self.active_flares = kept

    def check_unit_sees_flare(self, ux, uy, uz, ignores, sim_t):
        """Return nearest active burning Signal Flare with unobstructed 3D LOS, else None."""
        if not self.active_flares:
            return None
        cands = []
        for fl in self.active_flares:
            if (fl["ttl"] - fl["age"]) <= 0.25:
                continue
            d2 = (fl["x"] - ux) ** 2 + (fl["y"] - uy) ** 2 + (fl["z"] - uz) ** 2
            cands.append((d2, fl))
        cands.sort(key=lambda item: item[0])
        for _, fl in cands[:2]:
            if self.w_sim and unreal is not None:
                blk = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(ux, uy, uz),
                    unreal.Vector(fl["x"], fl["y"], fl["z"]),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                if blk:
                    continue
            return fl
        return None

    def is_recon_in_flare_sector(self, ux, uy, uz, tx, ty, tz, flare_ref):
        """Confirm Recon Drone is within 680 m spot / 770 m visual tracking range and inside flare sector."""
        dx_t, dy_t, dz_t = tx - ux, ty - uy, tz - uz
        dt_dist = math.sqrt(dx_t * dx_t + dy_t * dy_t + dz_t * dz_t)
        if dt_dist > RECON_VISUAL_LOSS_RANGE_CM:
            return False
        if dt_dist <= RECON_FIRST_SPOT_RANGE_CM:
            return True
        if flare_ref is None or (flare_ref["ttl"] - flare_ref["age"]) <= 0.15:
            return False
        d_fl = math.sqrt((tx - flare_ref["x"]) ** 2 + (ty - flare_ref["y"]) ** 2 + (tz - flare_ref["z"]) ** 2)
        if d_fl <= FLARE_NEAR_DRONE_CM:
            return True
        dx_f, dy_f, dz_f = flare_ref["x"] - ux, flare_ref["y"] - uy, flare_ref["z"] - uz
        df_dist = math.sqrt(dx_f * dx_f + dy_f * dy_f + dz_f * dz_f)
        if df_dist < 1.0 or dt_dist < 1.0:
            return False
        cos_ang = (dx_t * dx_f + dy_t * dy_f + dz_t * dz_f) / (dt_dist * df_dist)
        return cos_ang >= FLARE_SEARCH_CONE_COS

    def _mount_pivot_world(self, item):
        wx, wy, wz = float(item["x"]), float(item["y"]), float(item["z"])
        yaw = float(item.get("yaw", 0.0))
        piv = item.get("pivot_local_cm") or (0.0, 0.0, 132.0)
        sc = float(item.get("scale", 1.0))
        lx, ly, lz = float(piv[0]) * sc, float(piv[1]) * sc, float(piv[2]) * sc
        rad = math.radians(yaw)
        ca, sa = math.cos(rad), math.sin(rad)
        return (wx + lx * ca - ly * sa, wy + lx * sa + ly * ca, wz + lz)

    def _compute_gunner_stand_xyz(self, m, aim_yaw):
        item = m["item"]
        wx, wy, wz = float(item["x"]), float(item["y"]), float(item["z"])
        px, py, _pz = self._mount_pivot_world(item)
        r_a = math.radians(float(aim_yaw))
        stand_dist = 84.0
        gx = px - math.cos(r_a) * stand_dist
        gy = py - math.sin(r_a) * stand_dist
        floor_off = float(item.get("gunner_floor_z_cm", 0.0)) * float(item.get("scale", 1.0))
        gz = wz + floor_off
        if m["tcls"] == "pickup_aa":
            base_yaw = float(item.get("yaw", 0.0))
            rb = math.radians(base_yaw)
            cb, sb = math.cos(rb), math.sin(rb)
            dx, dy = gx - wx, gy - wy
            lx = dx * cb + dy * sb
            ly = -dx * sb + dy * cb
            bx_r = item.get("bed_x_range_cm") or (-279.0, -125.0)
            by_r = item.get("bed_y_range_cm") or (-46.0, 46.0)
            lx = _clamp(lx, float(bx_r[0]), float(bx_r[1]))
            ly = _clamp(ly, float(by_r[0]), float(by_r[1]))
            gx = wx + lx * cb - ly * sb
            gy = wy + lx * sb + ly * cb
        return gx, gy, gz

    def _find_gunner_for_mount(self, mount_id):
        cached = self.mount_gunner_by_id.get(mount_id)
        if cached is not None and cached.get("aa_mount_id") == mount_id and cached.get("alive", False):
            return cached
        inf = getattr(self.rt, "infantry", None)
        if not inf:
            return None
        for ag in inf.agents:
            mid = ag.get("aa_mount_id")
            if mid:
                self.mount_gunner_by_id[mid] = ag
        return self.mount_gunner_by_id.get(mount_id)

    def is_mount_active_for_crew(self, mount_id):
        m = self.mounts_by_id.get(str(mount_id))
        if (not m) or (not m["item"].get("alive", True)) or m["out_of_ammo"]:
            return False
        return True

    def _is_mount_operational(self, m, sim_t):
        item = m["item"]
        if (not item.get("alive", True)) or m["out_of_ammo"] or m["state"] == "RELOADING":
            return False
        fp = getattr(self.rt, "fps_player", None)
        rd = getattr(fp, "recon_drone", None) if fp else None
        arty = getattr(rd, "arty", None) if rd else None
        if arty is not None:
            if float(arty.sim_time) < float(item.get("suppressed_until", 0.0)):
                return False
        elif sim_t < float(item.get("suppressed_until_mono", 0.0)):
            return False
        g = self._find_gunner_for_mount(m["id"])
        if g is None or (not g["alive"]) or (not g.get("on_post", False)):
            return False
        return True

    def get_drone_targets(self):
        targets = []
        fp = getattr(self.rt, "fps_player", None)
        rd = getattr(fp, "recon_drone", None) if fp else None
        if rd and getattr(rd, "deployed", False) and float(getattr(rd, "hp", 240.0)) > 0.0 and float(getattr(rd, "downed_respawn_t", 0.0)) <= 0.0:
            targets.append({
                "kind": "RECON",
                "id": "recon_player",
                "x": float(rd.x),
                "y": float(rd.y),
                "z": float(rd.z),
                "vx": float(rd.vx),
                "vy": float(rd.vy),
                "vz": float(rd.vz),
                "radius_cm": 220.0,
                "obj": rd,
            })
        fpv_sys = getattr(rd, "fpv", None) if rd else None
        if fpv_sys and getattr(fpv_sys, "drones", None):
            for d in fpv_sys.drones:
                if d.get("shot_down", False):
                    continue
                q = d["quad"]
                targets.append({
                    "kind": "FPV",
                    "id": "fpv_%d" % int(d["id"]),
                    "x": float(q.x_cm),
                    "y": float(q.y_cm),
                    "z": float(q.z_cm),
                    "vx": float(q.vx_mps) * 100.0,
                    "vy": float(q.vy_mps) * 100.0,
                    "vz": float(q.vz_mps) * 100.0,
                    "radius_cm": 68.0,
                    "obj": d,
                })
        return targets

    def _observer_xyz(self):
        fp = getattr(self.rt, "fps_player", None)
        rd = getattr(fp, "recon_drone", None) if fp else None
        if rd and getattr(rd, "active", False):
            fpv = getattr(rd, "fpv", None)
            if fpv and fpv.is_goggles_active():
                gd = fpv.get_goggles_drone()
                if gd is not None:
                    q = gd["quad"]
                    return float(q.x_cm), float(q.y_cm), float(q.z_cm)
            return float(rd.x), float(rd.y), float(rd.z)
        if fp:
            return float(fp.x), float(fp.y), float(fp.z) + 165.0
        return 0.0, 0.0, 200.0

    def _play_sfx_spatial(self, key, src_xyz, min_interval_s=0.14):
        fp = getattr(self.rt, "fps_player", None)
        aud = getattr(fp, "audio", None) if fp else None
        if not aud:
            return False
        now_t = time.monotonic()
        if (now_t - self._last_aa_sfx_t) < min_interval_s:
            return False
        ox, oy, oz = self._observer_xyz()
        d_cm = math.sqrt((src_xyz[0] - ox) ** 2 + (src_xyz[1] - oy) ** 2 + (src_xyz[2] - oz) ** 2)
        if d_cm > 360000.0:
            return False
        delay_s = min(1.85, max(0.0, d_cm / 34300.0))
        self._last_aa_sfx_t = now_t
        if delay_s > 0.02 and hasattr(aud, "play_delayed"):
            ok = aud.play_delayed(key, delay_s)
        else:
            ok = aud.play(key)
        if ok:
            self.aa_sfx_played += 1
        return bool(ok)

    def _borrow_tracer_actor(self):
        pool = (getattr(self.rt, "pool_tracer", None) or [])[:MAX_VISUAL_TRACERS]
        if not pool:
            return None
        in_use = {id(tr.get("act")) for tr in self.active_tracers if tr.get("act")}
        for a in pool:
            if a and (id(a) not in in_use):
                return a
        # Keep ballistic simulation running for surplus bullets with zero extra UObject actor moves
        return None

    def fire_ballistic_round(self, shooter_ag, cal, muzzle_xyz, target_ref, shooter_mount=None):
        """Fires a physical ballistic tracer bolt up to cal max_range_cm (1.5 km AK / 3.5 km AA)."""
        spec = CAL_SPECS.get(cal, CAL_SPECS["AK_762"])
        vel = float(spec["vel_cm_s"])
        max_r = float(spec["max_range_cm"])

        mx, my, mz = float(muzzle_xyz[0]), float(muzzle_xyz[1]), float(muzzle_xyz[2])
        tx, ty, tz = float(target_ref["x"]), float(target_ref["y"]), float(target_ref["z"])
        vx_t = float(target_ref.get("vx", 0.0))
        vy_t = float(target_ref.get("vy", 0.0))
        vz_t = float(target_ref.get("vz", 0.0))

        dx0, dy0, dz0 = tx - mx, ty - my, tz - mz
        dist0 = max(100.0, math.sqrt(dx0 * dx0 + dy0 * dy0 + dz0 * dz0))
        if dist0 > max_r:
            return False

        # Human ballistic lead estimation error + realistic dispersion spread
        t_lead_exact = min(1.65, dist0 / vel)
        lead_err = max(0.30, self.rng.gauss(0.88, 0.22))
        t_lead = t_lead_exact * lead_err
        is_crippled = bool(shooter_mount and shooter_mount["item"].get("crippled", False))
        is_supp = bool(shooter_ag and time.monotonic() < float(shooter_ag.get("suppressed_until", 0.0)))
        if cal == "AK_762":
            spread_rad = 0.062 if is_supp else 0.044
        elif cal == "AA_VULCAN":
            spread_rad = 0.060 if is_crippled else 0.032
        else:
            spread_rad = 0.056 if is_crippled else 0.027
        jitter = dist0 * spread_rad
        aim_x = tx + vx_t * t_lead + self.rng.uniform(-jitter, jitter)
        aim_y = ty + vy_t * t_lead + self.rng.uniform(-jitter, jitter)
        aim_z = tz + vz_t * t_lead + self.rng.uniform(-jitter, jitter)

        adx, ady, adz = aim_x - mx, aim_y - my, aim_z - mz
        alen = max(1.0, math.sqrt(adx * adx + ady * ady + adz * adz))
        ux, uy, uz = adx / alen, ady / alen, adz / alen

        # Bolt flight distance capped strictly to weapon max_range_cm (1,500 m AK or 3,500 m AA)
        fly_dist = min(max_r, alen * 1.15)
        dur = max(0.06, fly_dist / vel)

        if len(self.active_tracers) >= MAX_ACTIVE_TRACERS:
            return True

        act = self._borrow_tracer_actor()
        if act:
            t_mats = getattr(self.rt, "tracer_mats", {}) or {}
            mat = t_mats.get(spec["mat_key"])
            smc = getattr(act, "static_mesh_component", None)
            if smc:
                if mat:
                    smc.set_material(0, mat)
                # Length grows subtly with range so 3.5 km tracers read crisply from Recon cam
                len_sc = max(1.8, min(9.5, (dist0 * 0.01) * 0.014))
                thk = float(spec["thick"])
                smc.set_world_scale3d(unreal.Vector(len_sc, thk, thk))
            yaw = math.degrees(math.atan2(uy, ux))
            pitch = math.degrees(math.atan2(uz, max(1e-4, math.hypot(ux, uy))))
            self.rt._show(act)
            act.set_actor_location_and_rotation(unreal.Vector(mx, my, mz), unreal.Rotator(0.0, pitch, yaw), False, True)

        self.active_tracers.append({
            "act": act,
            "cal": cal,
            "x": mx, "y": my, "z": mz,
            "sx": mx, "sy": my, "sz": mz,
            "vx": ux * vel, "vy": uy * vel, "vz": uz * vel,
            "t": 0.0,
            "dur": dur,
            "max_range_cm": max_r,
            "target_kind": target_ref["kind"],
            "target_id": target_ref["id"],
            "target_obj": target_ref["obj"],
            "whiz_done": False,
            "hit_checked": False,
            "crippled": is_crippled,
            "mount_tcls": shooter_mount["tcls"] if shooter_mount else "soldier",
        })

        # Play audio once per burst (AK sounds at closer range so 92 soldiers don't drown headphones)
        ox, oy, oz = self._observer_xyz()
        d_obs = math.sqrt((mx - ox) ** 2 + (my - oy) ** 2 + (mz - oz) ** 2)
        if cal == "AK_762":
            if d_obs <= 24000.0:
                self._play_sfx_spatial("ak_npc_burst_close", (mx, my, mz), min_interval_s=0.14)
            elif d_obs <= 135000.0:
                self._play_sfx_spatial("ak_npc_burst_far", (mx, my, mz), min_interval_s=0.18)
        elif shooter_mount and (not shooter_mount.get("sfx_burst_done", False)):
            shooter_mount["sfx_burst_done"] = True
            if cal == "AA_VULCAN":
                k_sfx = "aa_vulcan_burst_close" if d_obs <= 42000.0 else "aa_vulcan_burst_far"
            else:
                k_sfx = "aa_zu23_burst_close" if d_obs <= 42000.0 else "aa_zu23_burst_far"
            self._play_sfx_spatial(k_sfx, (mx, my, mz), min_interval_s=0.14)
        return True

    def _start_aa_reload(self, m):
        if m["state"] == "RELOADING":
            return
        if m["clips_left"] <= 0:
            m["out_of_ammo"] = True
            m["state"] = "EMPTY"
            m["burst_left"] = 0
            g = self._find_gunner_for_mount(m["id"])
            if g:
                g["aa_reloading_pose"] = False
                g["aa_mount_id"] = ""  # Crew reverts to personal AK-47 once 4 AA clips are empty
                inf = getattr(self.rt, "infantry", None)
                if inf and hasattr(inf, "set_gunner_mode"):
                    inf.set_gunner_mode(g, False)
            return
        m["state"] = "RELOADING"
        m["reload_t"] = AA_RELOAD_DUR_S
        m["burst_left"] = 0
        self.aa_reloads_started += 1
        g = self._find_gunner_for_mount(m["id"])
        if g:
            g["aa_reloading_pose"] = True
            gx, gy, gz = self._compute_gunner_stand_xyz(m, m["aim_yaw"])
            g["x"], g["y"], g["z"] = gx, gy, gz
            g["yaw"] = float(m["aim_yaw"])
            inf = getattr(self.rt, "infantry", None)
            if inf:
                if hasattr(inf, "set_gunner_mode"):
                    inf.set_gunner_mode(g, True)
                inf._sync_agent_transform(g)
                if g["sk_act"] is None:
                    inf._swap_online_pool()
                inf._play_clip(g, "AAReload", 1.0)
        ox, oy, oz = self._observer_xyz()
        ix, iy, iz = float(m["item"]["x"]), float(m["item"]["y"]), float(m["item"]["z"])
        if math.sqrt((ix - ox) ** 2 + (iy - oy) ** 2 + (iz - oz) ** 2) <= 12000.0:
            now_t = time.monotonic()
            if (now_t - self._last_reload_sfx_t) >= 0.35:
                self._last_reload_sfx_t = now_t
                self._play_sfx_spatial("aa_reload_clank", (ix, iy, iz), min_interval_s=0.25)

    def _sync_mount_transform(self, m, extra_pitch=0.0, extra_roll=0.0):
        item = m["item"]
        act = item.get("act")
        if (not act) or (not item.get("alive", True)):
            return
        wx, wy, wz = float(item["x"]), float(item["y"]), float(item["z"])
        base_yaw = float(item.get("yaw", 0.0))

        # Keep stationary pickup / tripod / sandbag base completely level on ground or roof
        base_key = (round(wx, 1), round(wy, 1), round(wz, 1), round(base_yaw, 2))
        if base_key != m.get("_synced_base_key"):
            m["_synced_base_key"] = base_key
            try:
                act.set_actor_location_and_rotation(
                    unreal.Vector(wx, wy, wz),
                    unreal.Rotator(0.0, 0.0, base_yaw),
                    False,
                    True,
                )
            except Exception:
                pass

        # Rotate ONLY the pivoting AA / Vulcan turret head independently at its world pintle pivot
        t_act = item.get("turret_act")
        crip_r = 5.5 if item.get("crippled", False) else 0.0
        t_pitch = _clamp(float(m["aim_pitch"]) + float(extra_pitch), -10.0, 68.0)
        g = self._find_gunner_for_mount(m["id"])
        turret_key = (
            round(wx, 1),
            round(wy, 1),
            round(wz, 1),
            round(t_pitch, 2),
            round(float(m["aim_yaw"]), 2),
            round(float(extra_roll) + crip_r, 2),
            m["state"],
            bool(g and g.get("is_gunner_mesh")),
            bool(g and g["alive"] and g.get("on_post", False)),
        )
        if turret_key == m.get("_synced_turret_key"):
            return
        m["_synced_turret_key"] = turret_key

        px, py, pz = self._mount_pivot_world(item)
        if t_act:
            t_rot = unreal.Rotator(float(extra_roll) + crip_r, t_pitch, float(m["aim_yaw"]))
            try:
                t_act.set_actor_location_and_rotation(unreal.Vector(px, py, pz), t_rot, False, True)
            except Exception:
                pass

        # Position & animate unarmed gunner gripping the turret rear spade handles
        if g and g["alive"] and g.get("on_post", False):
            gx, gy, gz = self._compute_gunner_stand_xyz(m, m["aim_yaw"])
            g["x"], g["y"], g["z"] = gx, gy, gz
            g["yaw"] = float(m["aim_yaw"])
            inf = getattr(self.rt, "infantry", None)
            if inf:
                if hasattr(inf, "set_gunner_mode"):
                    inf.set_gunner_mode(g, True)
                inf._sync_agent_transform(g)
                if g.get("sk_act") is not None:
                    inf._play_clip(g, ("AAReload" if m["state"] == "RELOADING" else "AAOperate"), 1.0)

    def _step_reload_anim(self, m, dt):
        m["reload_t"] -= dt
        frac = 1.0 - max(0.0, m["reload_t"]) / AA_RELOAD_DUR_S
        if frac < 0.22:
            t_dn = frac / 0.22
            ep, er = -10.0 * t_dn, 5.0 * t_dn
        elif frac < 0.72:
            ep = -10.0 + 1.2 * math.sin(frac * 28.0)
            er = 5.0
        else:
            t_up = (1.0 - frac) / 0.28
            ep, er = -10.0 * t_up, 5.0 * t_up
        self._sync_mount_transform(m, extra_pitch=ep, extra_roll=er)
        if m["reload_t"] <= 0.0:
            m["clips_left"] = max(0, m["clips_left"] - 1)
            m["ammo"] = m["clip_size"]
            m["state"] = "READY"
            self.aa_reloads_completed += 1
            g = self._find_gunner_for_mount(m["id"])
            if g:
                g["aa_reloading_pose"] = False
            self._sync_mount_transform(m, extra_pitch=0.0, extra_roll=0.0)

    def _step_pickup_relocation(self, m, dt):
        path = m.get("reloc_path")
        idx = m.get("reloc_idx", 0)
        if (not path) or idx >= len(path):
            m["reloc_path"] = []
            return
        item = m["item"]
        rem = m["reloc_speed"] * dt
        while rem > 1e-2 and idx < len(path):
            tx, ty, tz = path[idx]
            dx, dy, dz = tx - item["x"], ty - item["y"], tz - item["z"]
            d_xy = math.hypot(dx, dy)
            if d_xy <= rem:
                item["x"], item["y"], item["z"] = tx, ty, tz
                rem -= d_xy
                idx += 1
            else:
                f = rem / max(1e-3, d_xy)
                item["x"] += dx * f
                item["y"] += dy * f
                item["z"] += dz * f
                item["yaw"] = math.degrees(math.atan2(dy, dx))
                rem = 0.0
        m["reloc_idx"] = idx
        item["base_z"] = float(item["z"])
        item["base_yaw"] = float(item["yaw"])
        if idx >= len(path):
            m["reloc_path"] = []
        self._sync_mount_transform(m)

    def on_threat(self, x, y, radius_cm=4200.0, threat_type="artillery"):
        tx, ty, rad = float(x), float(y), float(radius_cm)
        now_t = time.monotonic()
        self.hot_zones = [hz for hz in self.hot_zones if hz[2] > now_t][-15:]
        self.hot_zones.append((tx, ty, now_t + 28.0))

        road_spots = list(getattr(self.rt, "p6_pickup_road_spots", None) or [])
        inf = getattr(self.rt, "infantry", None)
        if (not road_spots) or (not inf):
            return 0
        moved = 0
        for m in self.mounts:
            if m["tcls"] != "pickup_aa" or (not m["item"].get("alive", True)):
                continue
            ix, iy, iz = float(m["item"]["x"]), float(m["item"]["y"]), float(m["item"]["z"])
            if math.hypot(ix - tx, iy - ty) > rad:
                continue
            g = self._find_gunner_for_mount(m["id"])
            if g is None or (not g["alive"]):
                continue
            self.rng.shuffle(road_spots)
            for sp in road_spots:
                d_b = math.hypot(sp["x"] - tx, sp["y"] - ty)
                d_s = math.hypot(sp["x"] - ix, sp["y"] - iy)
                if d_b < 2600.0 or d_s < 1800.0 or d_s > 9500.0:
                    continue
                path = inf._find_nav_path(ix, iy, iz, sp["x"], sp["y"], sp["z"])
                if path:
                    m["reloc_path"] = path
                    m["reloc_idx"] = 1
                    moved += 1
                    self.pickup_relocations += 1
                    break
        return moved

    def _try_acquire_aa_target(self, m, targets, sim_t):
        fl_ok = bool(m.get("flare_vis_ok")) and (sim_t >= float(m.get("flare_search_ready_t", 0.0)))
        fl_ref = m.get("seen_flare_ref") if fl_ok else None
        if fl_ref is not None and (fl_ref["ttl"] - fl_ref["age"]) <= 0.15:
            fl_ok = False
            fl_ref = None

        item = m["item"]
        mx, my, mz = float(item["x"]), float(item["y"]), float(item["z"]) + 155.0
        ignores = self._trace_ignores()
        best_tgt = None
        best_score = 1e18
        for t in targets:
            dx, dy, dz = t["x"] - mx, t["y"] - my, t["z"] - mz
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            if t["kind"] == "RECON":
                if not fl_ok:
                    continue
                max_acq = min(m["range_cm"], RECON_VISUAL_LOSS_RANGE_CM)
                if dist > max_acq or dist < 350.0:
                    continue
                if not self.is_recon_in_flare_sector(mx, my, mz, t["x"], t["y"], t["z"], fl_ref):
                    continue
            else:
                max_acq = AA_FPV_CUED_RANGE_CM if fl_ok else AA_FPV_SPOT_RANGE_CM
                if dist > max_acq or dist < 280.0:
                    continue
            if (dz / dist) < -0.22:
                continue
            score = dist * (0.65 if t["kind"] == "FPV" else 1.0)
            if score < best_score:
                best_score = score
                best_tgt = t
        if best_tgt is None:
            return None

        if self.w_sim and unreal is not None:
            blk = unreal.SystemLibrary.line_trace_single(
                self.w_sim,
                unreal.Vector(mx, my, mz),
                unreal.Vector(best_tgt["x"], best_tgt["y"], best_tgt["z"]),
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False,
                ignores,
                unreal.DrawDebugTrace.NONE,
                True,
            )
            if blk:
                return None
        return best_tgt

    @staticmethod
    def _seg_point_dist(px, py, pz, ax, ay, az, bx, by, bz):
        vx, vy, vz = bx - ax, by - ay, bz - az
        l2 = vx * vx + vy * vy + vz * vz
        if l2 <= 1e-6:
            return math.sqrt((px - ax) ** 2 + (py - ay) ** 2 + (pz - az) ** 2), 0.0
        u_raw = ((px - ax) * vx + (py - ay) * vy + (pz - az) * vz) / l2
        u = 0.0 if u_raw < 0.0 else (1.0 if u_raw > 1.0 else u_raw)
        cx, cy, cz = ax + vx * u, ay + vy * u, az + vz * u
        return math.sqrt((px - cx) ** 2 + (py - cy) ** 2 + (pz - cz) ** 2), u_raw

    def _step_active_tracers(self, dt):
        ox, oy, oz = self._observer_xyz()
        fp = getattr(self.rt, "fps_player", None)
        aud = getattr(fp, "audio", None) if fp else None
        now_t = time.monotonic()
        self._tracer_frame = (self._tracer_frame + 1) & 0xFFFF

        rem = []
        for idx, tr in enumerate(self.active_tracers):
            px_0, py_0, pz_0 = tr["x"], tr["y"], tr["z"]
            tr["t"] += dt
            tr["x"] += tr["vx"] * dt
            tr["y"] += tr["vy"] * dt
            tr["z"] += tr["vz"] * dt
            dist_flown = math.sqrt((tr["x"] - tr["sx"]) ** 2 + (tr["y"] - tr["sy"]) ** 2 + (tr["z"] - tr["sz"]) ** 2)
            if tr["t"] >= tr["dur"] or dist_flown >= tr["max_range_cm"]:
                if tr.get("act"):
                    self.rt._hide(tr["act"])
                continue

            d_cam = math.sqrt((tr["x"] - ox) ** 2 + (tr["y"] - oy) ** 2 + (tr["z"] - oz) ** 2)
            if tr.get("act"):
                if d_cam <= 22000.0 or (((idx + self._tracer_frame) & 1) == 0):
                    tr["act"].set_actor_location(unreal.Vector(tr["x"], tr["y"], tr["z"]), False, True)

            # Near-camera whiz SFX (26 m bubble)
            if (not tr["whiz_done"]) and aud and (now_t - self._last_whiz_sfx_t) >= 0.24:
                if d_cam <= 2600.0:
                    tr["whiz_done"] = True
                    self._last_whiz_sfx_t = now_t
                    aud.play("aa_tracer_whiz")
                    self.tracer_whiz_played += 1

            # True 3D geometric segment closest-approach collision test (no fake misses-become-hits!)
            if not tr["hit_checked"]:
                obj = tr["target_obj"]
                if tr["target_kind"] == "RECON" and obj and float(getattr(obj, "hp", 0.0)) > 0.0:
                    d_seg, u_raw = self._seg_point_dist(float(obj.x), float(obj.y), float(obj.z), px_0, py_0, pz_0, tr["x"], tr["y"], tr["z"])
                    if d_seg <= 900.0 and hasattr(obj, "mark_under_fire"):
                        src_w = ("Огонь АК-47 (Р6)" if tr["cal"] == "AK_762" else ("Вулкан 20мм" if tr["cal"] == "AA_VULCAN" else ("Пикап ПВО" if tr["mount_tcls"] == "pickup_aa" else "ПВО ЗУ-23")))
                        obj.mark_under_fire(src_w)
                    if d_seg <= 360.0:
                        tr["hit_checked"] = True
                        spd_r = math.sqrt(obj.vx ** 2 + obj.vy ** 2 + obj.vz ** 2) * 0.01
                        ev_m = 0.65 if spd_r > 18.0 else 1.0
                        crip_m = 0.35 if tr["crippled"] else 1.0
                        prox_m = max(0.35, 1.0 - 0.55 * (d_seg / 360.0))
                        if tr["cal"] == "AK_762":
                            p_hit = _clamp(0.22 * ev_m * prox_m, 0.04, 0.24)
                            dmg = self.rng.uniform(3.2, 5.5)
                            src_ru = "Огонь АК-47 (Р6)"
                        elif tr["cal"] == "AA_VULCAN":
                            p_hit = _clamp(0.30 * ev_m * crip_m * prox_m, 0.06, 0.32)
                            dmg = self.rng.uniform(6.0, 10.5)
                            src_ru = "Вулкан 20мм"
                        else:
                            p_hit = _clamp(0.36 * ev_m * crip_m * prox_m, 0.08, 0.38)
                            dmg = self.rng.uniform(9.0, 15.0)
                            src_ru = "Пикап ПВО" if tr["mount_tcls"] == "pickup_aa" else "ПВО ЗУ-23"
                        if self.rng.random() <= p_hit and hasattr(obj, "apply_anti_air_hit"):
                            obj.apply_anti_air_hit(dmg, src_ru)
                            self.aa_hits_on_recon += 1
                    elif u_raw > 1.0 and d_seg > 950.0 and dist_flown > 12000.0:
                        d_start = math.sqrt((float(obj.x) - tr["sx"]) ** 2 + (float(obj.y) - tr["sy"]) ** 2 + (float(obj.z) - tr["sz"]) ** 2)
                        if dist_flown > d_start + 800.0:
                            tr["hit_checked"] = True
                elif tr["target_kind"] == "FPV" and obj and (not obj.get("shot_down", False)):
                    q = obj["quad"]
                    d_seg, _ = self._seg_point_dist(float(q.x_cm), float(q.y_cm), float(q.z_cm), px_0, py_0, pz_0, tr["x"], tr["y"], tr["z"])
                    if d_seg <= 550.0:
                        obj["aa_threat"] = True
                    if d_seg <= 145.0:
                        tr["hit_checked"] = True
                        spd_f = q.speed_mps()
                        ev_m = 0.52 if spd_f > 24.0 else 0.85
                        crip_m = 0.32 if tr["crippled"] else 1.0
                        prox_m = max(0.38, 1.0 - 0.50 * (d_seg / 145.0))
                        if tr["cal"] == "AK_762":
                            p_hit = _clamp(0.11 * ev_m * prox_m, 0.025, 0.12)
                            dmg = 18.0
                        else:
                            p_hit = _clamp(0.21 * ev_m * crip_m * prox_m, 0.045, 0.22)
                            dmg = 24.0
                        if self.rng.random() <= p_hit:
                            obj["hp"] -= dmg
                            obj["jam"] = min(100.0, float(obj.get("jam", 0.0)) + 26.0)
                            obj["hit_flash_t"] = 0.35
                            obj["last_attacker_ru"] = (
                                "Стрелок АК-47" if tr["cal"] == "AK_762"
                                else ("Вулкан 20мм" if tr["cal"] == "AA_VULCAN" else ("Пикап ПВО" if tr["mount_tcls"] == "pickup_aa" else "ПВО ЗУ-23"))
                            )
                            q.roll_dps += self.rng.choice((-1.0, 1.0)) * 38.0
                            self.aa_hits_on_fpv += 1
                            if obj["hp"] <= 0.0:
                                obj["shot_down"] = True

            rem.append(tr)
        self.active_tracers = rem

    def tick(self, dt):
        t0 = time.perf_counter()
        dt = min(0.05, max(0.001, float(dt)))
        sim_t = time.monotonic()

        self._step_signal_flares(dt)
        self._step_active_tracers(dt)
        targets = self.get_drone_targets()

        # Expire flare tracking on mounts whose flare burned out
        for m in self.mounts:
            fl_r = m.get("seen_flare_ref")
            if m.get("flare_vis_ok") and (fl_r is None or (fl_r not in self.active_flares) or (fl_r["ttl"] - fl_r["age"]) <= 0.15):
                m["flare_vis_ok"] = False
                m["seen_flare_id"] = -1
                m["seen_flare_ref"] = None
                m["flare_vis_until"] = 0.0
                m["alert_state"] = "PATROL"
                if m.get("target") and m["target"].get("kind") == "RECON":
                    m["target"] = None
                    m["burst_left"] = 0

        # Stage A: 680 m naked-eye AA spotter -> launch RSP-30 Signal Flare (<= 1 trace/frame)
        recon_tgts = [t for t in targets if t["kind"] == "RECON"]
        if recon_tgts and self.mounts:
            rt0 = recon_tgts[0]
            if self.should_launch_flare_for_recon(rt0["x"], rt0["y"], rt0["z"], sim_t):
                sp_traces = 0
                sp_checked = 0
                nm = len(self.mounts)
                ignores = self._trace_ignores()
                while sp_checked < nm and sp_traces < 1:
                    m = self.mounts[self._spot_cursor % nm]
                    self._spot_cursor = (self._spot_cursor + 1) % nm
                    sp_checked += 1
                    if not self._is_mount_operational(m, sim_t):
                        continue
                    it = m["item"]
                    mx, my, mz = float(it["x"]), float(it["y"]), float(it["z"]) + 155.0
                    dist_r = math.sqrt((rt0["x"] - mx) ** 2 + (rt0["y"] - my) ** 2 + (rt0["z"] - mz) ** 2)
                    if dist_r > RECON_FIRST_SPOT_RANGE_CM or dist_r < 350.0:
                        continue
                    sp_traces += 1
                    blk = None
                    if self.w_sim and unreal is not None:
                        blk = unreal.SystemLibrary.line_trace_single(
                            self.w_sim,
                            unreal.Vector(mx, my, mz),
                            unreal.Vector(rt0["x"], rt0["y"], rt0["z"]),
                            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                            False,
                            ignores,
                            unreal.DrawDebugTrace.NONE,
                            True,
                        )
                    if blk is None:
                        fl = self.launch_signal_flare((mx, my, mz), (rt0["x"], rt0["y"], rt0["z"]), shooter_id=m["id"], spotter_kind="AA")
                        m["flare_vis_ok"] = True
                        m["seen_flare_id"] = fl["id"]
                        m["seen_flare_ref"] = fl
                        m["flare_vis_until"] = sim_t + 3.0
                        m["flare_search_ready_t"] = sim_t + 0.35
                        m["alert_state"] = "TRACKING_FLARE"
                        break

        # Stage B: Budgeted 3D LOS flare check for all operational AA mounts (<= 2 traces/frame)
        if self.active_flares and self.mounts:
            fl_traces = 0
            fl_checked = 0
            nm = len(self.mounts)
            ignores = self._trace_ignores()
            while fl_checked < nm and fl_traces < 1:
                m = self.mounts[self._flare_los_cursor % nm]
                self._flare_los_cursor = (self._flare_los_cursor + 1) % nm
                fl_checked += 1
                if not self._is_mount_operational(m, sim_t):
                    continue
                fl_traces += 1
                it = m["item"]
                mx, my, mz = float(it["x"]), float(it["y"]), float(it["z"]) + 155.0
                fl = self.check_unit_sees_flare(mx, my, mz, ignores, sim_t)
                if fl is not None:
                    prev_ok = m.get("flare_vis_ok", False)
                    prev_id = m.get("seen_flare_id", -1)
                    if (not prev_ok) or prev_id != fl["id"]:
                        m["flare_search_ready_t"] = sim_t + self.rng.uniform(0.45, 0.85)
                        m["alert_state"] = "TRACKING_FLARE"
                    m["flare_vis_ok"] = True
                    m["seen_flare_id"] = fl["id"]
                    m["seen_flare_ref"] = fl
                    m["flare_vis_until"] = sim_t + 3.0
                else:
                    m["flare_vis_ok"] = False
                    m["seen_flare_id"] = -1
                    m["seen_flare_ref"] = None
                    m["flare_vis_until"] = 0.0
                    m["alert_state"] = "PATROL"
                    if m.get("target") and m["target"].get("kind") == "RECON":
                        m["target"] = None
                        m["burst_left"] = 0

        # Stage C: Budgeted AA LOS target acquisition (flare-cued for RECON, close point-defense allowed for FPV)
        if targets and self.mounts:
            traces_used = 0
            checked = 0
            nm = len(self.mounts)
            has_fpv = any(t["kind"] == "FPV" for t in targets)
            while checked < nm and traces_used < 1:
                m = self.mounts[self._los_cursor % nm]
                self._los_cursor = (self._los_cursor + 1) % nm
                checked += 1
                if not self._is_mount_operational(m, sim_t):
                    continue
                fl_ready = bool(m.get("flare_vis_ok") and sim_t >= float(m.get("flare_search_ready_t", 0.0)))
                if (not fl_ready) and (not has_fpv):
                    continue
                if m["burst_left"] > 0 or m["burst_cd"] > 0.0:
                    continue
                traces_used += 1
                tgt = self._try_acquire_aa_target(m, targets, sim_t)
                if tgt is not None:
                    if m["ammo"] <= 0:
                        self._start_aa_reload(m)
                    else:
                        m["target"] = tgt
                        m["alert_state"] = "ENGAGING_RECON"
                        m["burst_left"] = self.rng.randint(6, 10) if m["tcls"] == "minigun" else self.rng.randint(4, 6)
                        m["burst_cd"] = self.rng.uniform(1.05, 1.65)
                        m["shot_cd"] = 0.0
                        m["sfx_burst_done"] = False
                else:
                    m["target"] = None
                    if m.get("flare_vis_ok"):
                        m["alert_state"] = "TRACKING_FLARE"

        for m in self.mounts:
            item = m["item"]
            if not item.get("alive", True):
                continue
            if m.get("reloc_path"):
                self._step_pickup_relocation(m, dt)

            if m["state"] == "RELOADING":
                self._step_reload_anim(m, dt)
                continue

            if m["recoil_t"] > 0.0:
                m["recoil_t"] = max(0.0, m["recoil_t"] - dt)
            if m["burst_cd"] > 0.0:
                m["burst_cd"] = max(0.0, m["burst_cd"] - dt)
            if m["shot_cd"] > 0.0:
                m["shot_cd"] = max(0.0, m["shot_cd"] - dt)

            if not self._is_mount_operational(m, sim_t):
                g_off = self._find_gunner_for_mount(m["id"])
                if g_off and g_off.get("is_gunner_mesh") and (not self.is_mount_active_for_crew(m["id"])):
                    inf_o = getattr(self.rt, "infantry", None)
                    if inf_o and hasattr(inf_o, "set_gunner_mode"):
                        inf_o.set_gunner_mode(g_off, False)
                continue

            if m.get("target") and m["target"].get("kind") == "RECON":
                obj_r = m["target"].get("obj")
                if obj_r:
                    dx_r = float(obj_r.x) - float(item["x"])
                    dy_r = float(obj_r.y) - float(item["y"])
                    dz_r = float(obj_r.z) - (float(item["z"]) + 155.0)
                    if math.sqrt(dx_r * dx_r + dy_r * dy_r + dz_r * dz_r) > RECON_VISUAL_LOSS_RANGE_CM:
                        m["target"] = None
                        m["burst_left"] = 0
                        m["alert_state"] = "TRACKING_FLARE" if m.get("flare_vis_ok") else "PATROL"
                        self.visual_disengagements = int(getattr(self, "visual_disengagements", 0)) + 1

            g_op = self._find_gunner_for_mount(m["id"])
            if g_op and g_op["alive"] and g_op.get("on_post", False) and m["burst_left"] <= 0:
                if m.get("flare_vis_ok") and m.get("seen_flare_ref") is not None and m.get("target") is None:
                    fl_s = m["seen_flare_ref"]
                    fx_d, fy_d, fz_d = fl_s["x"] - float(item["x"]), fl_s["y"] - float(item["y"]), fl_s["z"] - (float(item["z"]) + 155.0)
                    f2d = max(1.0, math.hypot(fx_d, fy_d))
                    tyaw = math.degrees(math.atan2(fy_d, fx_d))
                    tpit = _clamp(math.degrees(math.atan2(fz_d, f2d)), -8.0, 72.0)
                    dyaw = _norm_yaw_deg(tyaw - m["aim_yaw"])
                    m["aim_yaw"] = _norm_yaw_deg(m["aim_yaw"] + dyaw * min(1.0, dt * 4.5))
                    m["aim_pitch"] = m["aim_pitch"] + (tpit - m["aim_pitch"]) * min(1.0, dt * 4.5)
                    self._sync_mount_transform(m)
                elif (not g_op.get("is_gunner_mesh", False)) or (g_op.get("cur_clip") != "AAOperate"):
                    self._sync_mount_transform(m)

            if m["burst_left"] > 0 and m["shot_cd"] <= 0.0:
                if m["ammo"] <= 0:
                    self._start_aa_reload(m)
                    continue
                tgt = m.get("target")
                if tgt is None:
                    m["burst_left"] = 0
                    continue
                # Refresh live target coords & enforce +100 m Mothership visual dropoff (> 770 m)
                obj_t = tgt.get("obj")
                if tgt["kind"] == "RECON":
                    if (not m.get("flare_vis_ok")):
                        self.shots_without_flare_los += 1
                        m["target"] = None
                        m["burst_left"] = 0
                        continue
                    if obj_t and float(getattr(obj_t, "hp", 0.0)) > 0.0 and float(getattr(obj_t, "downed_respawn_t", 0.0)) <= 0.0:
                        tgt = dict(tgt)
                        tgt["x"], tgt["y"], tgt["z"] = float(obj_t.x), float(obj_t.y), float(obj_t.z)
                        tgt["vx"], tgt["vy"], tgt["vz"] = float(obj_t.vx), float(obj_t.vy), float(obj_t.vz)
                        m["target"] = tgt
                    else:
                        m["target"] = None
                        m["burst_left"] = 0
                        continue
                elif tgt["kind"] == "FPV":
                    if obj_t and (not obj_t.get("shot_down", False)):
                        q_t = obj_t["quad"]
                        tgt = dict(tgt)
                        tgt["x"], tgt["y"], tgt["z"] = float(q_t.x_cm), float(q_t.y_cm), float(q_t.z_cm)
                        tgt["vx"], tgt["vy"], tgt["vz"] = float(q_t.vx_mps) * 100.0, float(q_t.vy_mps) * 100.0, float(q_t.vz_mps) * 100.0
                        m["target"] = tgt
                    else:
                        m["target"] = None
                        m["burst_left"] = 0
                        continue

                ix, iy, iz = float(item["x"]), float(item["y"]), float(item["z"]) + 155.0
                dx, dy, dz = tgt["x"] - ix, tgt["y"] - iy, tgt["z"] - iz
                dist_live = math.sqrt(dx * dx + dy * dy + dz * dz)
                if tgt["kind"] == "RECON" and dist_live > RECON_VISUAL_LOSS_RANGE_CM:
                    m["target"] = None
                    m["burst_left"] = 0
                    m["alert_state"] = "TRACKING_FLARE" if m.get("flare_vis_ok") else "PATROL"
                    self.visual_disengagements += 1
                    continue

                d2d = max(1.0, math.hypot(dx, dy))
                des_yaw = math.degrees(math.atan2(dy, dx))
                des_pitch = _clamp(math.degrees(math.atan2(dz, d2d)), -8.0, 72.0)
                max_dy = max(6.0, 78.0 * dt)
                max_dp = max(4.0, 56.0 * dt)
                dy_s = _clamp(_norm_yaw_deg(des_yaw - m["aim_yaw"]), -max_dy, max_dy)
                dp_s = _clamp(des_pitch - m["aim_pitch"], -max_dp, max_dp)
                m["aim_yaw"] = _norm_yaw_deg(m["aim_yaw"] + dy_s)
                m["aim_pitch"] = _clamp(m["aim_pitch"] + dp_s, -8.0, 72.0)
                m["recoil_t"] = 0.08
                m["ammo"] -= 1
                m["burst_left"] -= 1
                m["shot_cd"] = 0.055 if m["tcls"] == "minigun" else 0.115
                self.aa_shots_fired += 1

                j = self.rng.uniform(-2.0, 2.0)
                self._sync_mount_transform(m, extra_pitch=j, extra_roll=j * 0.5)
                self.fire_ballistic_round(None, m["cal"], (ix, iy, iz), tgt, shooter_mount=m)

                if m["ammo"] <= 0:
                    self._start_aa_reload(m)

        self.last_tick_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    def debug_status(self):
        ready = sum(1 for m in self.mounts if m["item"].get("alive", True) and m["state"] == "READY" and (not m["out_of_ammo"]))
        reloading = sum(1 for m in self.mounts if m["state"] == "RELOADING")
        manned = sum(1 for m in self.mounts if self._is_mount_operational(m, time.monotonic()))
        return {
            "mounts": len(self.mounts),
            "ready": ready,
            "manned": manned,
            "reloading": reloading,
            "tracers": len(self.active_tracers),
            "aa_shots": self.aa_shots_fired,
            "aa_reloads_done": self.aa_reloads_completed,
            "aa_sfx": self.aa_sfx_played,
            "whiz_sfx": self.tracer_whiz_played,
            "recon_hits": self.aa_hits_on_recon,
            "fpv_hits": self.aa_hits_on_fpv,
            "pickup_relocations": self.pickup_relocations,
            "active_flares": len(self.active_flares),
            "flares_launched": self.flares_launched,
            "flare_cued_aa": sum(1 for m in self.mounts if m.get("flare_vis_ok")),
            "shots_without_flare_los": self.shots_without_flare_los,
            "visual_disengagements": self.visual_disengagements,
            "aa_ms": self.last_tick_ms,
        }
