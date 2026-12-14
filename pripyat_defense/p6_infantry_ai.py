# -*- coding: utf-8 -*-
"""
District P6 Skinned Infantry Movement, Northern-Entry 3-Arrow Dispersal, AK-47 Anti-Drone
Combat (1,500 m / 4 Mags / A_P6_Reload), Squad Overwatch & A-Life Relocation (`p6_infantry_ai.py`).
Runs inside UE 4.27 Python 3.7 runtime (`PripyatDefenseRuntime`).
Note: Must remain Python 3.7.7 compatible (no `:=`, no `X | Y` type unions).
"""

from __future__ import annotations

import json
import math
import os
import random
import time
import unreal

ASSETS_JSON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "p6_infantry_assets.json")

MAX_ONLINE = 18
ONLINE_RADIUS_CM = 16500.0
SWAP_INTERVAL_S = 0.80
THINK_SLICES = 12

# Ballistic & Logistics Specs (Stage 2)
AK_MAX_RANGE_CM = 150000.0       # 1,500 m bullet flight range
RECON_FIRST_SPOT_RANGE_CM = 68000.0  # 680 m naked-eye initial detection limit before flare cueing
RECON_VISUAL_LOSS_RANGE_CM = 77000.0  # 770 m (+~90-100m retreat) loses naked-eye visual lock on Mothership
AK_FPV_SPOT_RANGE_CM = 29000.0   # 290 m visual detection range on small 7-inch FPVs
AK_DRONE_COVER_RANGE_CM = 68000.0  # 680 m naked-eye drone spotting cover-reaction range
AK_FLARE_COVER_RANGE_CM = 95000.0  # 950 m cover-reaction range when flare is visible
AK_MUZZLE_VEL_CM_S = 71500.0     # 715 m/s 7.62x39 muzzle velocity
AK_MAG_SIZE = 30
AK_SPARE_MAGS_INIT = 3           # 4 magazines total (1 loaded + 3 spare = 120 rounds)
AK_RELOAD_DUR_S = 2.15
STAIR_CLIMB_SPEED_CM_S = 360.0
DEATH_LINGER_S = 4.5
MAX_DEATH_LINGER = 6

# Quaternius glTF local facing is +Y (LOCAL_FACE_YAW=+89.2 deg); UE4 forward is +X (-90 deg aligns it).
SK_YAW_OFFSET_DEG = -90.0


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def _norm_yaw_deg(yaw):
    y = float(yaw) % 360.0
    return y - 360.0 if y > 180.0 else y


def _get_world_ignores(rt):
    ig = []
    if rt and getattr(rt, "destr_eng", None):
        pass
    fp = getattr(rt, "fps_player", None) if rt else None
    if fp and hasattr(fp, "_get_trace_ignores"):
        try:
            ig.extend(fp._get_trace_ignores())
        except Exception:
            pass
    return ig


class P6InfantryManager:
    """Manages P6 skinned infantry dispersal, vertical climbs, AK-47 fire, reload & A-Life relocation."""

    def __init__(self, rt):
        self.rt = rt
        self.w_sim = rt.w_sim
        self.rng = random.Random(getattr(rt, "stage2_seed", None))
        self.sk_mesh = None
        self.sk_mesh_gunner = None
        self.clips = {}
        self.looping = {}
        self.ref_speeds = {}
        self.sk_pool = []
        self.free_sk = []
        self.agents = []
        self.squads = {}
        self.hot_zones = []
        self._occupied_slots = {}
        self._think_slice = 0
        self._swap_timer = 0.0
        self._los_cursor = 0
        self._cover_cursor = 0
        self._flare_los_cursor = 0
        self._cached_ignores = None
        self._move_frame = 0
        self.last_tick_ms = 0.0
        self._assets_loaded = False

        # Stage 2 Telemetry Counters
        self.ak_shots_fired = 0
        self.ak_reloads_started = 0
        self.ak_reloads_completed = 0
        self.alife_relocations = 0
        self.alife_patrol_moves = 0
        self.shots_without_flare_los = 0
        self._next_patrol_check_t = 0.0
        self._patrol_cursor = 0

        self._load_assets()
        self.rebuild_from_sandbox()

    def _load_assets(self):
        if not os.path.isfile(ASSETS_JSON_PATH):
            unreal.log_warning("[PripyatDefense] Missing infantry manifest: " + ASSETS_JSON_PATH)
            return
        with open(ASSETS_JSON_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        self.sk_mesh = unreal.load_asset(cfg["skeletal_mesh"])
        g_path = cfg.get("skeletal_mesh_gunner", "")
        self.sk_mesh_gunner = unreal.load_asset(g_path) if g_path else None
        self.looping = dict(cfg.get("looping", {}))
        self.ref_speeds = dict(cfg.get("reference_speeds_cm_s", {}))
        for st, pkg in cfg.get("clips", {}).items():
            seq = unreal.load_asset(pkg)
            if seq:
                self.clips[st] = seq
        self._assets_loaded = bool(self.sk_mesh and self.clips)

    def _collect_sk_pool(self):
        all_sk = list(unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.SkeletalMeshActor))
        found = []
        for a in all_sk:
            if not a:
                continue
            ts = set(str(t) for t in a.tags)
            if "P6_SoldierSK" in ts:
                found.append(a)
        found.sort(key=lambda a: str(a.get_actor_label()))
        self.sk_pool = found
        self.free_sk = []
        for idx, a in enumerate(self.sk_pool):
            self._park_sk_actor(a, idx)
            self.free_sk.append((idx, a))

    def _park_sk_actor(self, a, idx):
        try:
            a.set_actor_hidden_in_game(True)
            a.set_actor_location_and_rotation(
                unreal.Vector(idx * 220.0, 2200.0, -18200.0),
                unreal.Rotator(0.0, 0.0, 0.0),
                False,
                True,
            )
            smc = a.skeletal_mesh_component
            if smc:
                smc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
                if self.sk_mesh and smc.skeletal_mesh != self.sk_mesh:
                    smc.set_skeletal_mesh(self.sk_mesh)
                if smc.get_animation_mode() != unreal.AnimationMode.ANIMATION_SINGLE_NODE:
                    smc.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
                smc.set_editor_property("can_ever_affect_navigation", False)
                smc.set_cast_shadow(False)
                smc.set_cull_distance(185000.0)
                smc.set_editor_property(
                    "visibility_based_anim_tick_option",
                    unreal.VisibilityBasedAnimTickOption.ONLY_TICK_POSE_WHEN_RENDERED,
                )
                smc.set_editor_property("enable_update_rate_optimizations", True)
                smc.set_component_tick_enabled(False)
        except Exception:
            pass

    def _trace_ignores(self):
        if self._cached_ignores is None:
            ig = list(_get_world_ignores(self.rt))
            seen = {id(x) for x in ig if x}
            cands = list(self.sk_pool)
            for it in (getattr(self.rt, "p6_placements", None) or []):
                if it.get("act"):
                    cands.append(it["act"])
            for grp_nm in ("pool_flare_cores", "pool_flare_rays_a", "pool_flare_rays_b"):
                cands.extend(getattr(self.rt, grp_nm, None) or [])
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

    def rebuild_from_sandbox(self):
        self._collect_sk_pool()
        self.agents = []
        self.squads = {}
        self.hot_zones = []
        self._occupied_slots = {}
        self._cached_ignores = None
        self._flare_los_cursor = 0
        self.ak_shots_fired = 0
        self.ak_reloads_started = 0
        self.ak_reloads_completed = 0
        self.alife_relocations = 0
        self.alife_patrol_moves = 0
        self.shots_without_flare_los = 0
        self._next_patrol_check_t = time.monotonic() + 4.0
        self._patrol_cursor = 0

        placements = getattr(self.rt, "p6_placements", None) or []
        now_init = time.monotonic()
        ground_march_indices = []
        for item in placements:
            if item.get("train_cls") != "soldier":
                continue
            idx = len(self.agents)
            surf = str(item.get("surface", "ground"))
            x = float(item.get("x", 0.0))
            y = float(item.get("y", 0.0))
            z = float(item.get("z", 0.0))
            yaw = float(item.get("yaw", 0.0))
            static_act = item.get("act")
            is_passive_atgm = bool(item.get("passive_atgm", False))
            crew_role = str(item.get("crew_role", ""))
            aa_mount_id = str(item.get("assigned_aa_id", ""))
            is_north = bool(item.get("north_spawn", False))

            ag = {
                "id": idx,
                "item": item,
                "static_act": static_act,
                "sk_act": None,
                "sk_pool_idx": -1,
                "surface": surf,
                "bkey": str(item.get("bkey", "")),
                "squad_id": -1,
                "squad_slot": -1,
                "x": x,
                "y": y,
                "z": z,
                "yaw": yaw,
                "state": "IDLE",
                "alive": bool(item.get("alive", True)),
                "passive_atgm": is_passive_atgm,
                "crew_role": crew_role,
                "aa_mount_id": aa_mount_id,
                "on_post": bool((not is_north) and (not is_passive_atgm)),
                "path": [],
                "path_idx": 0,
                "speed": 0.0,
                "move_delay": 0.0,
                "move_clip": "Jog",
                "cover_pt": None,
                "cover_yaw": yaw,
                "air_cover": bool(surf == "window"),
                "win_norm": (float(item.get("nx", 0.0)), float(item.get("ny", 0.0))),
                "cur_clip": None,
                "cur_rate": 1.0,
                "threat_until": 0.0,
                "suppressed_until": 0.0,
                # Vertical building entry/exit state
                "pending_climb_slot": None,
                "post_descend_slot": None,
                "climb_from": None,
                "climb_to": None,
                "climb_t": 0.0,
                "climb_dur": 0.0,
                "relocate_wait": 0.0,
                "relocate_blast_xy": None,
                # AK-47 Stage 2 combat state (1,500 m range, 4 magazines)
                "ak_range_cm": AK_MAX_RANGE_CM,
                "ak_mag_size": AK_MAG_SIZE,
                "ak_mag": AK_MAG_SIZE,
                "ak_mags_left": AK_SPARE_MAGS_INIT,
                "ak_reloading": False,
                "ak_reload_t": 0.0,
                "ak_out_of_ammo": False,
                "ak_burst_left": 0,
                "ak_shot_cd": 0.0,
                "ak_burst_cd": self.rng.uniform(0.2, 1.2),
                "ak_target": None,
                "firing_pose_t": 0.0,
                "aa_reloading_pose": False,
                "is_gunner_mesh": False,
                "in_drone_cover": False,
                "flare_vis_ok": False,
                "seen_flare_id": -1,
                "seen_flare_ref": None,
                "flare_vis_until": 0.0,
                "flare_search_ready_t": 0.0,
                "last_flare_shot_t": -30.0,
                "alert_state": "PATROL",
                "gait_rate_jit": self.rng.uniform(0.91, 1.11),
                "patrol_clip": ("PatrolWalk", "TacAdvance", "WalkCarry", "GunWalk")[idx % 4],
                "run_clip": ("Jog", "TacJog", "TacAdvance", "CrouchWalk")[idx % 4],
                "evade_clip": ("Sprint", "TacJog", "Sprint", "CrouchWalk")[idx % 4],
                "burst_anim_clip": "",
                "burst_anim_until": 0.0,
                "was_suppressed": False,
                "next_patrol_t": now_init + 8.0 + float(idx % 9) * 1.4,
            }
            self.agents.append(ag)
            if is_north and (not is_passive_atgm):
                ground_march_indices.append(idx)

        # Group Northern-Entry marching soldiers into 4-man squads
        for pos, ag_idx in enumerate(ground_march_indices):
            sq_id = pos // 4
            slot = pos % 4
            self.agents[ag_idx]["squad_id"] = sq_id
            self.agents[ag_idx]["squad_slot"] = slot
            self.squads.setdefault(sq_id, []).append(ag_idx)

        # Schedule staggered Northern-Entry 3-arrow dispersal for Stage 2 matches
        self._schedule_initial_dispersal()
        self._swap_online_pool(force=True)
        print(
            "P6_INFANTRY_READY agents=%d ground_squads=%d sk_pool=%d assets_ok=%s"
            % (len(self.agents), len(self.squads), len(self.sk_pool), self._assets_loaded)
        )

    def _schedule_initial_dispersal(self):
        aa_idx = 0
        inf_idx = 0
        slot_clips = ("TacJog", "Jog", "TacAdvance", "CrouchWalk", "PatrolWalk", "WalkCarry")
        for ag in self.agents:
            if ag["passive_atgm"] or ag["crew_role"] == "pickup_gunner":
                continue
            tgt_slot = ag["item"].get("target_slot")
            if not tgt_slot:
                continue
            is_aa = bool(tgt_slot.get("mount_id"))
            if is_aa:
                delay = 0.20 + (aa_idx % 12) * 0.65 + self.rng.uniform(0.0, 0.35)
                aa_idx += 1
                spd = self.rng.uniform(440.0, 510.0)
                c_nm = "Sprint" if (aa_idx % 2 == 0 and "Sprint" in self.clips) else "TacJog"
            else:
                delay = 1.4 + (inf_idx % 20) * 1.15 + self.rng.uniform(0.0, 0.6)
                c_nm = slot_clips[inf_idx % len(slot_clips)]
                if c_nm not in self.clips:
                    c_nm = "Jog"
                if c_nm in ("CrouchWalk", "PatrolWalk", "WalkCarry"):
                    spd = self.rng.uniform(170.0, 225.0)
                elif c_nm == "TacAdvance":
                    spd = self.rng.uniform(210.0, 265.0)
                else:
                    spd = self.rng.uniform(350.0, 440.0)
                inf_idx += 1
            if not self._dispatch_to_slot(ag, tgt_slot, speed_cm_s=spd, delay_s=delay, clip_name=c_nm, relocate=False):
                # Fallback to nearest walkable ground tactical slot or cover point so zero soldiers stay stranded
                fb_cands = list((getattr(self.rt, "p6_tactical_slots", None) or {}).get("ground", []))
                self.rng.shuffle(fb_cands)
                dispatched = False
                for fb in fb_cands[:12]:
                    if self._dispatch_to_slot(ag, fb, speed_cm_s=spd, delay_s=delay, clip_name=c_nm, relocate=False):
                        dispatched = True
                        break
                if not dispatched:
                    cands_cov = self._select_cover_candidates(ag["x"], ag["y"], require_air_cover=False, max_cands=6, min_dist_cm=1200.0)
                    if cands_cov:
                        self._assign_move_to_cover(ag, cands_cov, "MOVE", spd, c_nm, delay_s=delay)

    def _get_bldg_entry_point(self, bkey, ref_x, ref_y):
        entries = (getattr(self.rt, "p6_bldg_entries", None) or {}).get(str(bkey), [])
        if entries:
            return min(entries, key=lambda c: math.hypot(c["x"] - ref_x, c["y"] - ref_y))
        return None

    def _dispatch_to_slot(self, ag, slot, speed_cm_s=430.0, delay_s=0.0, clip_name="Jog", relocate=False):
        if not slot:
            return False
        surf = str(slot.get("surface", "ground"))
        bkey = str(slot.get("bkey", ""))
        gx, gy, gz = float(slot["x"]), float(slot["y"]), float(slot["z"])

        if ag.get("cover_pt") and ag["cover_pt"].get("occupied_by") == ag["id"]:
            ag["cover_pt"]["occupied_by"] = None
            ag["cover_pt"] = None

        # If currently elevated in a window or on a roof, descend inside stairs first if changing building or dropping to ground
        if ag["surface"] in ("window", "roof") and (
            surf == "ground" or bkey != ag["bkey"] or math.hypot(gx - ag["x"], gy - ag["y"]) > 1200.0
        ):
            ent = self._get_bldg_entry_point(ag["bkey"], ag["x"], ag["y"])
            if ent:
                ag["on_post"] = False
                ag["state"] = "DESCEND_STAIRS"
                ag["climb_from"] = (ag["x"], ag["y"], ag["z"])
                ag["climb_to"] = (float(ent["x"]), float(ent["y"]), float(ent["z"]))
                ag["climb_t"] = 0.0
                dz = abs(float(ent["z"]) - ag["z"])
                ag["climb_dur"] = max(1.0, dz / STAIR_CLIMB_SPEED_CM_S)
                ag["post_descend_slot"] = (slot, float(speed_cm_s), str(clip_name), bool(relocate))
                return True

        # Starting from ground (or moving between close roof spots on same wing)
        if surf == "ground":
            path = self._find_nav_path(ag["x"], ag["y"], ag["z"], gx, gy, gz)
            if not path:
                return False
            ag["on_post"] = False
            ag["pending_climb_slot"] = None
            ag["path"] = path
            ag["path_idx"] = 1
            ag["speed"] = float(speed_cm_s)
            ag["move_clip"] = str(clip_name)
            ag["move_delay"] = float(delay_s)
            ag["cover_yaw"] = float(slot.get("yaw", ag["yaw"]))
            ag["air_cover"] = bool(slot.get("air_cover", False))
            ag["bkey"] = bkey or ag["bkey"]
            ag["item"]["bkey"] = ag["bkey"]
            ag["state"] = "RELOCATE" if relocate else "MOVE"
            return True

        # Window or roof target from ground: NavMesh run to building entrance -> stairwell climb
        ent = self._get_bldg_entry_point(bkey, ag["x"], ag["y"])
        if ent:
            path = self._find_nav_path(ag["x"], ag["y"], ag["z"], float(ent["x"]), float(ent["y"]), float(ent["z"]))
        else:
            gz_e = float(self.rt._fast_ground_z(gx, gy))
            path = self._find_nav_path(ag["x"], ag["y"], ag["z"], gx, gy, gz_e)

        in_combat_d = (float(getattr(self.rt, "p6_stage2_timer", 300.0)) < 298.8) or bool(self.hot_zones)
        if (not path) and (not in_combat_d):
            # Pre-combat fallback to direct NavMesh point near ground base if exterior route unavailable
            gz_fb = float(self.rt._fast_ground_z(gx, gy))
            proj = self._project_nav(gx, gy, gz_fb)
            if proj:
                path = self._find_nav_path(ag["x"], ag["y"], ag["z"], float(proj.x), float(proj.y), float(proj.z))
        if not path:
            return False

        ag["on_post"] = False
        ag["pending_climb_slot"] = slot
        ag["path"] = path
        ag["path_idx"] = 1
        ag["speed"] = float(speed_cm_s)
        ag["move_clip"] = str(clip_name)
        ag["move_delay"] = float(delay_s)
        ag["cover_yaw"] = float(slot.get("yaw", ag["yaw"]))
        ag["air_cover"] = bool(slot.get("air_cover", False))
        ag["state"] = "RELOCATE" if relocate else "MOVE"
        return True

    def _get_observer_xy(self):
        fps_p = getattr(self.rt, "fps_player", None)
        if fps_p and getattr(fps_p, "recon_drone", None) and getattr(fps_p.recon_drone, "active", False):
            rd = fps_p.recon_drone
            fpv = getattr(rd, "fpv", None)
            if fpv and fpv.is_goggles_active():
                gd = fpv.get_goggles_drone()
                if gd is not None:
                    return float(gd["quad"].x_cm), float(gd["quad"].y_cm)
            # Bias near camera OR laser rangefinder aim spot when zoomed in
            if getattr(rd, "marked_xyz", None):
                mx, my, _ = rd.marked_xyz
                return 0.4 * float(rd.x) + 0.6 * float(mx), 0.4 * float(rd.y) + 0.6 * float(my)
            return float(rd.x), float(rd.y)
        try:
            cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
            return float(cam_l.x), float(cam_l.y)
        except Exception:
            if fps_p:
                return float(getattr(fps_p, "x", 0.0)), float(getattr(fps_p, "y", 0.0))
        return 0.0, 0.0

    def _get_observer_camera_pose(self):
        fps_p = getattr(self.rt, "fps_player", None)
        rd = getattr(fps_p, "recon_drone", None) if fps_p else None
        if rd and getattr(rd, "active", False):
            fpv = getattr(rd, "fpv", None)
            if fpv and fpv.is_goggles_active():
                gd = fpv.get_goggles_drone()
                if gd is not None:
                    cpos, _, cf, _, _ = fpv._goggles_camera_pose(gd)
                    return (float(cpos[0]), float(cpos[1]), float(cpos[2]), float(cf[0]), float(cf[1]), float(cf[2]), 1.0)
            cf, _, _ = rd._cam_basis()
            return (float(rd.x), float(rd.y), float(rd.z), float(cf[0]), float(cf[1]), float(cf[2]), max(1.0, float(getattr(rd, "cur_zoom", 1.0))))
        try:
            cam_l, cam_r = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
            yr = math.radians(float(cam_r.yaw))
            pr = math.radians(float(cam_r.pitch))
            cp = math.cos(pr)
            return (float(cam_l.x), float(cam_l.y), float(cam_l.z), math.cos(yr) * cp, math.sin(yr) * cp, math.sin(pr), 1.0)
        except Exception:
            ox = float(getattr(fps_p, "x", 0.0)) if fps_p else 0.0
            oy = float(getattr(fps_p, "y", 0.0)) if fps_p else 0.0
            oz = float(getattr(fps_p, "z", 200.0)) if fps_p else 200.0
            return (ox, oy, oz, 1.0, 0.0, 0.0, 1.0)

    def _set_sk_anim_paused(self, ag, paused):
        if (not ag.get("_pose_inited", False)) or ag.get("_force_pose_frames", 0) > 0:
            paused = False
        want = bool(paused)
        if bool(ag.get("_anim_paused", False)) == want:
            return
        sk_act = ag.get("sk_act")
        if not sk_act:
            return
        smc = sk_act.skeletal_mesh_component
        if not smc:
            return
        ag["_anim_paused"] = want
        try:
            smc.set_component_tick_enabled(not want)
        except Exception:
            pass

    def _play_clip(self, ag, clip_name, rate=1.0):
        sk_act = ag.get("sk_act")
        if not sk_act or not self._assets_loaded:
            return
        if clip_name not in self.clips:
            clip_name = "GunIdle" if "GunIdle" in self.clips else "Idle"
        if ag["cur_clip"] == clip_name and abs(ag["cur_rate"] - rate) <= 0.15:
            return
        seq = self.clips.get(clip_name)
        if not seq:
            return
        smc = sk_act.skeletal_mesh_component
        if not smc:
            return
        loop = bool(self.looping.get(clip_name, True))
        try:
            ag["_force_pose_frames"] = max(int(ag.get("_force_pose_frames", 0)), 4)
            if ag.get("_anim_paused", False):
                self._set_sk_anim_paused(ag, False)
            smc.set_component_tick_enabled(True)
            if smc.get_animation_mode() != unreal.AnimationMode.ANIMATION_SINGLE_NODE:
                smc.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
            smc.play_animation(seq, loop)
            smc.set_play_rate(float(rate))
            ag["cur_clip"] = clip_name
            ag["cur_rate"] = float(rate)
            ag["_pose_inited"] = True
        except Exception:
            pass

    def _trigger_burst_anim(self, ag, clip_name, dur_s, now_t=None):
        if clip_name in self.clips:
            t_cur = time.monotonic() if now_t is None else float(now_t)
            ag["burst_anim_clip"] = str(clip_name)
            ag["burst_anim_until"] = t_cur + max(0.25, float(dur_s))

    def _desired_clip_and_rate(self, ag, now_t=None):
        t_cur = time.monotonic() if now_t is None else float(now_t)
        st = ag["state"]
        if st == "DEAD":
            return "Death", 1.0
        if ag.get("aa_reloading_pose", False):
            return ("AAReload" if "AAReload" in self.clips else "Reload"), 1.0
        if ag.get("ak_reloading", False):
            return "Reload", 0.82
        b_clip = ag.get("burst_anim_clip") or ""
        if b_clip and t_cur < float(ag.get("burst_anim_until", 0.0)) and b_clip in self.clips:
            return b_clip, 1.0
        if st in ("MOVE", "SEEK_SHELTER", "RELOCATE", "CLIMB_STAIRS", "DESCEND_STAIRS"):
            if ag.get("move_delay", 0.0) > 0.0 and st in ("MOVE", "RELOCATE"):
                return "GunAim", 1.0
            spd = ag["speed"] if ag["speed"] > 10.0 else 360.0
            clip = ag.get("move_clip") or (
                (ag.get("evade_clip") or "Sprint") if st in ("SEEK_SHELTER", "RELOCATE") else (ag.get("run_clip") or "Jog")
            )
            if st in ("CLIMB_STAIRS", "DESCEND_STAIRS"):
                clip = "TacJog" if "TacJog" in self.clips else "Jog"
            elif st == "MOVE" and spd <= 165.0 and ag.get("move_clip") not in self.clips and "GunWalk" in self.clips:
                clip = "GunWalk"
            if clip not in self.clips:
                clip = "Jog" if "Jog" in self.clips else "Walk"
            ref = float(self.ref_speeds.get(clip, 350.0 if clip in ("Jog", "TacJog") else (550.0 if clip == "Sprint" else 165.0)))
            jit = float(ag.get("gait_rate_jit", 1.0))
            rate = _clamp((spd / max(40.0, ref)) * jit, 0.68, 1.48)
            return clip, rate
        if ag.get("is_gunner_mesh", False) and ag.get("on_post", False):
            return ("AAOperate" if "AAOperate" in self.clips else "GunAim"), 1.0
        if ag.get("firing_pose_t", 0.0) > 0.0:
            return ("Shoot" if "Shoot" in self.clips else "GunAim"), 1.0
        if st == "TAKE_COVER":
            if ag.get("surface") == "roof" and (not ag.get("in_drone_cover")) and t_cur >= float(ag.get("threat_until", 0.0)) and (ag["id"] % 2 == 0) and ("ParapetWatch" in self.clips):
                return "ParapetWatch", 1.0
            if ag.get("air_cover") or ag.get("in_drone_cover") or ag.get("surface") in ("roof", "window"):
                return "CrouchIdle", 1.0
            stance_var = ag["id"] % 3
            if stance_var == 0:
                return "GunAim", 1.0
            if stance_var == 1 and "GunIdle" in self.clips:
                return "GunIdle", 1.0
            return "Idle" if "Idle" in self.clips else "GunAim", 1.0
        return ("GunIdle" if (ag["id"] % 2 == 0 and "GunIdle" in self.clips) else "Idle"), 1.0

    def set_gunner_mode(self, ag, is_gunner):
        """Seamlessly swaps an agent between unarmed AAGunner skeletal mesh and rifleman SK mesh."""
        want = bool(is_gunner and (self.sk_mesh_gunner is not None))
        if bool(ag.get("is_gunner_mesh", False)) == want:
            return
        ag["is_gunner_mesh"] = want
        sk_act = ag.get("sk_act")
        if not sk_act:
            return
        smc = sk_act.skeletal_mesh_component
        if not smc:
            return
        tgt_mesh = self.sk_mesh_gunner if want else self.sk_mesh
        if tgt_mesh:
            try:
                if smc.skeletal_mesh != tgt_mesh:
                    smc.set_skeletal_mesh(tgt_mesh)
                if smc.get_animation_mode() != unreal.AnimationMode.ANIMATION_SINGLE_NODE:
                    smc.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
                ag["cur_clip"] = None
            except Exception:
                pass

    def _sync_agent_transform(self, ag):
        item = ag["item"]
        x, y, z, yaw = ag["x"], ag["y"], ag["z"], ag["yaw"]
        item["x"] = x
        item["y"] = y
        item["z"] = z
        item["yaw"] = yaw
        item["base_z"] = z
        item["base_yaw"] = yaw
        sk_act = ag.get("sk_act")
        if sk_act:
            try:
                sk_yaw = _norm_yaw_deg(yaw + SK_YAW_OFFSET_DEG)
                sk_act.set_actor_location_and_rotation(
                    unreal.Vector(x, y, z),
                    unreal.Rotator(0.0, 0.0, sk_yaw),
                    False,
                    True,
                )
            except Exception:
                pass
        elif ag.get("static_act") and ag["alive"]:
            try:
                ag["static_act"].set_actor_location_and_rotation(
                    unreal.Vector(x, y, z),
                    unreal.Rotator(0.0, 0.0, yaw),
                    False,
                    True,
                )
            except Exception:
                pass

    def _set_online(self, ag, allow_dead=False):
        if ag["sk_act"] is not None or not self.free_sk or (not ag["alive"] and not allow_dead):
            return False
        p_idx, sk_act = self.free_sk.pop(0)
        static_act = ag["static_act"]
        if static_act:
            try:
                static_act.set_actor_hidden_in_game(True)
                static_act.set_actor_location(unreal.Vector(0.0, 0.0, -16200.0), False, True)
            except Exception:
                pass
        ag["sk_act"] = sk_act
        ag["sk_pool_idx"] = p_idx
        ag["cur_clip"] = None
        ag["_pose_inited"] = False
        ag["_force_pose_frames"] = 6
        ag["_anim_paused"] = True
        ag["item"]["act"] = sk_act
        ad_mgr = getattr(self.rt, "air_defense", None)
        mid = ag.get("aa_mount_id", "")
        want_g = bool(mid and ag.get("on_post", False) and (ad_mgr is None or ad_mgr.is_mount_active_for_crew(mid)))
        ag["is_gunner_mesh"] = want_g
        smc = getattr(sk_act, "skeletal_mesh_component", None)
        if smc:
            smc.set_cast_shadow(False)
            smc.set_cull_distance(185000.0)
            tgt_m = self.sk_mesh_gunner if (want_g and self.sk_mesh_gunner) else self.sk_mesh
            if tgt_m and smc.skeletal_mesh != tgt_m:
                try:
                    smc.set_skeletal_mesh(tgt_m)
                except Exception:
                    pass
        try:
            sk_yaw = _norm_yaw_deg(ag["yaw"] + SK_YAW_OFFSET_DEG)
            sk_act.set_actor_location_and_rotation(
                unreal.Vector(ag["x"], ag["y"], ag["z"]),
                unreal.Rotator(0.0, 0.0, sk_yaw),
                False,
                True,
            )
            sk_act.set_actor_hidden_in_game(False)
        except Exception:
            pass
        self._set_sk_anim_paused(ag, False)
        clip, rate = self._desired_clip_and_rate(ag)
        self._play_clip(ag, clip, rate)
        return True

    def _set_offline(self, ag, show_static=True):
        sk_act = ag.get("sk_act")
        if sk_act is None:
            return
        p_idx = ag.get("sk_pool_idx", 0)
        self._park_sk_actor(sk_act, p_idx)
        self.free_sk.append((p_idx, sk_act))
        self.free_sk.sort(key=lambda t: t[0])
        ag["sk_act"] = None
        ag["sk_pool_idx"] = -1
        ag["cur_clip"] = None
        static_act = ag["static_act"]
        ag["item"]["act"] = static_act
        if static_act and show_static and ag["alive"]:
            try:
                static_act.set_actor_location_and_rotation(
                    unreal.Vector(ag["x"], ag["y"], ag["z"]),
                    unreal.Rotator(0.0, 0.0, ag["yaw"]),
                    False,
                    True,
                )
                static_act.set_actor_hidden_in_game(False)
            except Exception:
                pass

    def _swap_online_pool(self, force=False):
        if not self.sk_pool or not self._assets_loaded:
            return
        ox, oy = self._get_observer_xy()
        now_t = time.monotonic()
        cands = []
        linger_ids = set()
        for ag in self.agents:
            if not ag["alive"] or not ag["item"].get("alive", True):
                if ag.get("sk_act") is not None and now_t < float(ag.get("death_linger_until", 0.0)):
                    linger_ids.add(ag["id"])
                    continue
                if ag["sk_act"] is not None:
                    self._set_offline(ag, show_static=False)
                continue
            d = math.hypot(ag["x"] - ox, ag["y"] - oy)
            is_moving = ag["state"] in ("MOVE", "SEEK_SHELTER", "RELOCATE", "CLIMB_STAIRS", "DESCEND_STAIRS")
            is_combat_anim = bool(ag.get("ak_reloading") or ag.get("aa_reloading_pose") or ag.get("firing_pose_t", 0.0) > 0.0)
            if d <= ONLINE_RADIUS_CM or is_moving or is_combat_anim:
                prio = d
                if is_combat_anim:
                    prio -= 8500.0
                if is_moving and ag.get("move_delay", 0.0) <= 0.0:
                    prio -= 4800.0
                if ag["surface"] == "ground":
                    prio -= 1000.0
                cands.append((prio, d, ag["id"]))
        cands.sort(key=lambda r: r[0])
        budget = max(8, MAX_ONLINE - len(linger_ids))
        want_ids = set(r[2] for r in cands[:budget]) | linger_ids

        swaps_done = 0
        for ag in self.agents:
            if ag["sk_act"] is not None and ag["id"] not in want_ids:
                if (not force) and swaps_done >= 3:
                    continue
                self._set_offline(ag, show_static=ag["alive"])
                swaps_done += 1
        for ag_id in (r[2] for r in cands[:budget]):
            if (not force) and swaps_done >= 3:
                break
            ag = self.agents[ag_id]
            if ag["sk_act"] is None:
                if self._set_online(ag):
                    swaps_done += 1

        # Freeze distant/off-frustum skeletal bone ticks while keeping every mesh 100% visible
        cx, cy, cz, fx, fy, fz, zoom = self._get_observer_camera_pose()
        active_cands = []
        for ag in self.agents:
            if (not ag["alive"]) or (ag["sk_act"] is None):
                continue
            if ag.get("_force_pose_frames", 0) > 0:
                ag["_force_pose_frames"] -= 1
            dx = float(ag["x"]) - cx
            dy = float(ag["y"]) - cy
            dz = float(ag["z"]) + 90.0 - cz
            d_cm = max(1.0, math.sqrt(dx * dx + dy * dy + dz * dz))
            opt_d = d_cm / max(1.0, zoom)
            dot_fwd = (dx * fx + dy * fy + dz * fz) / d_cm
            if (not ag.get("_pose_inited", False)) or ag.get("_force_pose_frames", 0) > 0:
                active_cands.append((opt_d, ag))
                continue
            if opt_d <= 18500.0 and (zoom < 3.0 or dot_fwd >= 0.965):
                active_cands.append((opt_d, ag))
            else:
                self._set_sk_anim_paused(ag, True)
        active_cands.sort(key=lambda r: r[0])
        keep_ids = set(r[1]["id"] for r in active_cands[:10])
        for _, ag in active_cands:
            if ag["id"] in keep_ids or (not ag.get("_pose_inited", False)) or ag.get("_force_pose_frames", 0) > 0:
                self._set_sk_anim_paused(ag, False)
            else:
                self._set_sk_anim_paused(ag, True)

    def _project_nav(self, x, y, z):
        pt = unreal.Vector(float(x), float(y), float(z) + 20.0)
        proj = unreal.NavigationSystemV1.project_point_to_navigation(
            self.w_sim, pt, None, None, unreal.Vector(150.0, 150.0, 250.0)
        )
        if proj is None:
            proj = unreal.NavigationSystemV1.project_point_to_navigation(
                self.w_sim, pt, None, None, unreal.Vector(400.0, 400.0, 400.0)
            )
        return proj

    def _find_nav_path(self, sx, sy, sz, gx, gy, gz):
        in_combat = (float(getattr(self.rt, "p6_stage2_timer", 300.0)) < 298.8) or bool(self.hot_zones)
        if in_combat:
            dist_xy = math.hypot(gx - sx, gy - sy)
            if dist_xy > 5600.0 or abs(gz - sz) > 250.0 or dist_xy < 20.0:
                return None
            if (not self.w_sim) or (unreal is None):
                return [(float(sx), float(sy), float(sz)), (float(gx), float(gy), float(gz))]
            ignores = self._trace_ignores()
            v_s = unreal.Vector(float(sx), float(sy), float(sz) + 85.0)
            v_g = unreal.Vector(float(gx), float(gy), float(gz) + 85.0)
            blk = unreal.SystemLibrary.line_trace_single(
                self.w_sim, v_s, v_g, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False, ignores, unreal.DrawDebugTrace.NONE, True,
            )
            if not blk:
                return [(float(sx), float(sy), float(sz)), (float(gx), float(gy), float(gz))]
            # Fast 2-ray corner dogleg (avoids synchronous NavigationSystemV1 stalls during combat)
            ux, uy = (gx - sx) / dist_xy, (gy - sy) / dist_xy
            side = 260.0 if ((int(abs(sx + sy)) & 1) == 0) else -260.0
            mx = 0.5 * (sx + gx) - uy * side
            my = 0.5 * (sy + gy) + ux * side
            mz = float(self.rt._fast_ground_z(mx, my)) if self.rt else float(gz)
            v_m = unreal.Vector(float(mx), float(my), mz + 85.0)
            b1 = unreal.SystemLibrary.line_trace_single(
                self.w_sim, v_s, v_m, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False, ignores, unreal.DrawDebugTrace.NONE, True,
            )
            if not b1:
                b2 = unreal.SystemLibrary.line_trace_single(
                    self.w_sim, v_m, v_g, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False, ignores, unreal.DrawDebugTrace.NONE, True,
                )
                if not b2:
                    return [(float(sx), float(sy), float(sz)), (float(mx), float(my), mz), (float(gx), float(gy), float(gz))]
            return None
        try:
            p0 = self._project_nav(sx, sy, sz)
            p1 = self._project_nav(gx, gy, gz)
            if p0 is None or p1 is None:
                return None
            nav_path = unreal.NavigationSystemV1.find_path_to_location_synchronously(
                self.w_sim, p0, p1, None, None
            )
            if not nav_path:
                return None
            pts = list(nav_path.path_points)
            if len(pts) < 2 or bool(nav_path.is_partial()):
                return None
            return [(float(v.x), float(v.y), float(v.z)) for v in pts]
        except Exception:
            return None

    def _release_cover(self, ag):
        cov = ag.get("cover_pt")
        if cov and cov.get("occupied_by") == ag["id"]:
            cov["occupied_by"] = None
        ag["cover_pt"] = None

    def _is_in_hot_zone(self, x, y, now_t):
        for hx, hy, exp_t in self.hot_zones:
            if now_t < exp_t and math.hypot(x - hx, y - hy) < 2200.0:
                return True
        return False

    def _is_spot_claimed(self, x, y, z, exclude_id=-1, min_xy_cm=230.0):
        tx, ty, tz = float(x), float(y), float(z)
        for o in self.agents:
            if (not o["alive"]) or o["id"] == exclude_id:
                continue
            if abs(o["z"] - tz) < 180.0 and math.hypot(o["x"] - tx, o["y"] - ty) < min_xy_cm:
                return True
            dest = None
            if o.get("pending_climb_slot"):
                p = o["pending_climb_slot"]
                dest = (float(p["x"]), float(p["y"]), float(p["z"]))
            elif o.get("path"):
                dest = o["path"][-1]
            if dest and abs(dest[2] - tz) < 180.0 and math.hypot(dest[0] - tx, dest[1] - ty) < min_xy_cm:
                return True
        return False

    def _separate_overlapping_agents(self):
        # Resolve any accidental ground crowd convergence so no two soldiers stand inside one another
        n = len(self.agents)
        nav_calls = 0
        for i in range(n):
            a = self.agents[i]
            if (not a["alive"]) or a["crew_role"] == "pickup_gunner" or a["surface"] != "ground":
                continue
            if a["state"] in ("CLIMB_STAIRS", "DESCEND_STAIRS"):
                continue
            for j in range(i + 1, n):
                b = self.agents[j]
                if (not b["alive"]) or b["crew_role"] == "pickup_gunner" or b["surface"] != "ground":
                    continue
                if abs(a["z"] - b["z"]) >= 120.0:
                    continue
                dx = b["x"] - a["x"]
                dy = b["y"] - a["y"]
                d = math.hypot(dx, dy)
                if d < 155.0:
                    if d < 1e-3:
                        ang = float((b["id"] * 73) % 360)
                        ux, uy = math.cos(math.radians(ang)), math.sin(math.radians(ang))
                    else:
                        ux, uy = dx / d, dy / d
                    nx_b = b["x"] + ux * 105.0
                    ny_b = b["y"] + uy * 105.0
                    if not (b.get("aa_mount_id") and b.get("on_post")):
                        gz_b = float(self.rt._fast_ground_z(nx_b, ny_b)) if self.rt else float(b["z"])
                        b["x"], b["y"], b["z"] = nx_b, ny_b, gz_b
                        self._sync_agent_transform(b)
                        nav_calls += 1
                        if nav_calls >= 2:
                            return
                    nx_a = a["x"] - ux * 105.0
                    ny_a = a["y"] - uy * 105.0
                    if not (a.get("aa_mount_id") and a.get("on_post")):
                        gz_a = float(self.rt._fast_ground_z(nx_a, ny_a)) if self.rt else float(a["z"])
                        a["x"], a["y"], a["z"] = nx_a, ny_a, gz_a
                        self._sync_agent_transform(a)
                        nav_calls += 1
                        if nav_calls >= 2:
                            return

    def _enforce_ground_personal_space(self, ag, min_xy_cm=156.0):
        if (not ag["alive"]) or ag["surface"] != "ground" or ag["crew_role"] == "pickup_gunner":
            return False
        if ag.get("aa_mount_id") and ag.get("on_post"):
            return False
        adjusted = False
        aid = ag["id"]
        for o in self.agents:
            if (not o["alive"]) or o["id"] == aid or o["surface"] != "ground" or o["crew_role"] == "pickup_gunner":
                continue
            if abs(ag["z"] - o["z"]) >= 120.0:
                continue
            dx = ag["x"] - o["x"]
            dy = ag["y"] - o["y"]
            d = math.hypot(dx, dy)
            if d < min_xy_cm:
                if d < 1e-3:
                    ang = math.radians(float((aid * 73 + o["id"] * 37) % 360))
                    ux, uy = math.cos(ang), math.sin(ang)
                else:
                    ux, uy = dx / d, dy / d
                push = (min_xy_cm - d) + 2.0
                ag["x"] += ux * push
                ag["y"] += uy * push
                adjusted = True
        return adjusted

    def _select_cover_candidates(self, tx, ty, require_air_cover=False, prefer_bkey="", max_cands=6, min_dist_cm=0.0, exclude_id=-1, max_dist_cm=1e9):
        pts = getattr(self.rt, "p6_cover_points", None) or []
        now_t = time.monotonic()
        scored = []
        for cp in pts:
            if not cp.get("nav_ok", False):
                continue
            if require_air_cover and not cp.get("air_cover", False):
                continue
            d = math.hypot(cp["x"] - tx, cp["y"] - ty)
            if d < min_dist_cm or d > max_dist_cm:
                continue
            if self._is_in_hot_zone(cp["x"], cp["y"], now_t):
                continue
            if cp.get("occupied_by") not in (None, exclude_id):
                continue
            if self._is_spot_claimed(cp["x"], cp["y"], cp["z"], exclude_id=exclude_id, min_xy_cm=265.0):
                continue
            bkey_bonus = -1400.0 if (prefer_bkey and cp.get("bkey") == prefer_bkey) else 0.0
            scored.append((d + bkey_bonus, d, cp))
        scored.sort(key=lambda r: r[0])
        return [r[2] for r in scored[:max_cands]]

    def _assign_move_to_cover(self, ag, cands, state_name, speed_cm_s, clip_name, delay_s=0.0):
        nav_cands = [c for c in cands if c.get("nav_ok", True) and not c.get("elevated", False)]
        for cp in nav_cands[:1]:
            path = self._find_nav_path(ag["x"], ag["y"], ag["z"], cp["x"], cp["y"], cp["z"])
            if path:
                self._release_cover(ag)
                if cp.get("occupied_by") is None:
                    cp["occupied_by"] = ag["id"]
                ag["cover_pt"] = cp
                ag["cover_yaw"] = float(cp.get("yaw", ag["yaw"]))
                ag["air_cover"] = bool(cp.get("air_cover", False))
                ag["bkey"] = str(cp.get("bkey", ag["bkey"]))
                ag["item"]["bkey"] = ag["bkey"]
                ag["pending_climb_slot"] = None
                ag["path"] = path
                ag["path_idx"] = 1
                ag["state"] = state_name
                ag["speed"] = float(speed_cm_s)
                ag["move_clip"] = clip_name
                ag["move_delay"] = float(delay_s)
                if ag["sk_act"] is not None:
                    clip, rate = self._desired_clip_and_rate(ag)
                    self._play_clip(ag, clip, rate)
                return True
        return False

    def order_squad_move(self, squad_id, target_x, target_y, formation="bounding", bkey=""):
        ag_ids = self.squads.get(int(squad_id), [])
        if not ag_ids:
            return 0
        cands = self._select_cover_candidates(float(target_x), float(target_y), require_air_cover=False, prefer_bkey=str(bkey), max_cands=12)
        if not cands:
            gz = float(self.rt._fast_ground_z(target_x, target_y))
            proj = self._project_nav(target_x, target_y, gz)
            if not proj:
                return 0
            cands = [{
                "id": "direct",
                "type": "direct",
                "bkey": str(bkey),
                "x": float(proj.x),
                "y": float(proj.y),
                "z": float(proj.z),
                "yaw": 0.0,
                "air_cover": False,
                "nav_ok": True,
                "occupied_by": None,
            }]

        moved = 0
        sq_clips = ("TacJog", "Jog", "TacAdvance", "CrouchWalk")
        for slot_i, ag_id in enumerate(ag_ids):
            ag = self.agents[ag_id]
            if not ag["alive"] or not ag["item"].get("alive", True) or ag["passive_atgm"]:
                continue
            is_team_b = (slot_i >= 2) and (formation == "bounding")
            delay = 2.0 if is_team_b else 0.0
            c_mv = sq_clips[slot_i % len(sq_clips)]
            if c_mv not in self.clips:
                c_mv = "Jog"
            if c_mv == "CrouchWalk":
                spd = 175.0
            elif c_mv == "TacAdvance":
                spd = 235.0
            else:
                spd = 410.0 if is_team_b else 370.0
            rot_cands = cands[slot_i:] + cands[:slot_i]
            if self._assign_move_to_cover(ag, rot_cands, "MOVE", spd, c_mv, delay_s=delay):
                moved += 1
        return moved

    def _pick_alife_relocation_slot(self, ag, tx, ty):
        now_t = time.monotonic()
        slots = getattr(self.rt, "p6_tactical_slots", None) or {}
        all_pools = list(slots.get("ground", []))
        self.rng.shuffle(all_pools)
        best = None
        for sl in all_pools[:40]:
            sx_s, sy_s = float(sl["x"]), float(sl["y"])
            if self._is_in_hot_zone(sx_s, sy_s, now_t):
                continue
            d_blast = math.hypot(sx_s - tx, sy_s - ty)
            d_self = math.hypot(sx_s - ag["x"], sy_s - ag["y"])
            if d_blast < 2200.0 or d_self < 1400.0:
                continue
            if self._is_spot_claimed(sx_s, sy_s, float(sl["z"]), exclude_id=ag["id"], min_xy_cm=230.0):
                continue
            if d_self <= 4200.0:
                best = sl
                break
        if best is not None:
            return best
        # Fallback: select an uncompromised unclaimed air_cover doorway/cover point outside hot zone
        cands = self._select_cover_candidates(ag["x"], ag["y"], require_air_cover=True, max_cands=8, min_dist_cm=1100.0, exclude_id=ag["id"])
        if cands:
            c0 = cands[0]
            return {
                "slot_kind": c0.get("type", "doorway"),
                "surface": "ground",
                "bkey": c0.get("bkey", ""),
                "x": c0["x"],
                "y": c0["y"],
                "z": c0["z"],
                "yaw": c0.get("yaw", ag["yaw"]),
                "air_cover": bool(c0.get("air_cover", True)),
            }
        return None

    def _relocate_agent_from_threat(self, ag, tx, ty):
        # First prefer cover relocation >= 12 m from blast; fallback to nearest safe cover or crouch
        ev_clip = ag.get("evade_clip") or "Sprint"
        if ev_clip not in self.clips:
            ev_clip = "Sprint"
        ev_spd = 215.0 if ev_clip == "CrouchWalk" else (410.0 if ev_clip == "TacJog" else 535.0)
        burst_c = ("CombatRoll", "CombatDash", "TacSlide")[ag["id"] % 3]
        burst_d = 0.85 if burst_c == "CombatRoll" else (0.70 if burst_c == "CombatDash" else 0.75)

        sl = self._pick_alife_relocation_slot(ag, tx, ty)
        if sl and self._dispatch_to_slot(ag, sl, speed_cm_s=ev_spd, delay_s=0.0, clip_name=ev_clip, relocate=True):
            ag["aa_mount_id"] = ""
            ag["aa_reloading_pose"] = False
            self._trigger_burst_anim(ag, burst_c, burst_d)
            self.alife_relocations += 1
            return True

        cands = self._select_cover_candidates(ag["x"], ag["y"], require_air_cover=True, max_cands=6)
        if not cands:
            cands = self._select_cover_candidates(ag["x"], ag["y"], require_air_cover=False, max_cands=6)
        if self._assign_move_to_cover(ag, cands, "SEEK_SHELTER", ev_spd, ev_clip, delay_s=0.0):
            ag["aa_mount_id"] = ""
            ag["aa_reloading_pose"] = False
            self._trigger_burst_anim(ag, burst_c, burst_d)
            self.alife_relocations += 1
            return True
        return False

    def on_threat(self, x, y, radius_cm=3200.0, threat_type="artillery"):
        tx, ty, rad = float(x), float(y), float(radius_cm)
        now_t = time.monotonic()
        self.hot_zones = [hz for hz in self.hot_zones if hz[2] > now_t][-15:]
        self.hot_zones.append((tx, ty, now_t + 28.0))

        reacted = 0
        for ag in self.agents:
            if not ag["alive"] or not ag["item"].get("alive", True) or ag["passive_atgm"]:
                continue
            d = math.hypot(ag["x"] - tx, ag["y"] - ty)
            if d > rad:
                continue
            ag["threat_until"] = max(ag["threat_until"], now_t + 16.0)
            ag["suppressed_until"] = max(ag["suppressed_until"], now_t + 2.2)

            if ag["crew_role"] == "pickup_gunner":
                continue  # Rides relocating pickup truck via P6AirDefenseManager
            if reacted >= 4:
                continue

            if ag["surface"] in ("roof", "window"):
                # Brief duck in place then A-Life stairwell/wing relocation out of hot building spot!
                ag["state"] = "TAKE_COVER"
                ag["air_cover"] = True
                ag["was_suppressed"] = True
                ag["path"] = []
                ag["relocate_wait"] = self.rng.uniform(0.65, 1.35)
                ag["relocate_blast_xy"] = (tx, ty)
                clip, rate = self._desired_clip_and_rate(ag, now_t=now_t)
                self._play_clip(ag, clip, rate)
                reacted += 1
                continue

            # Ground agent: staggered A-Life cover sprint (1 NavMesh query/frame avoids blast-frame hitches)
            ag["state"] = "TAKE_COVER"
            ag["air_cover"] = True
            ag["was_suppressed"] = True
            ag["path"] = []
            ag["relocate_wait"] = 0.04 + 0.06 * float(reacted % 12)
            ag["relocate_blast_xy"] = (tx, ty)
            clip, rate = self._desired_clip_and_rate(ag, now_t=now_t)
            self._play_clip(ag, clip, rate)
            reacted += 1
        return reacted

    def order_all_shelter(self):
        return self.on_threat(0.0, 26000.0, radius_cm=100000.0, threat_type="alarm")

    def _finish_stair_segment(self, ag):
        from p6_sandbox_setup import recompute_p6_counts

        if ag["state"] == "DESCEND_STAIRS":
            ag["surface"] = "ground"
            ag["air_cover"] = False
            ag["win_norm"] = (0.0, 0.0)
            ag["item"]["surface"] = "ground"
            ag["item"]["kind"] = "SOLDIER_OPEN"
            recompute_p6_counts(self.rt)
            post = ag.get("post_descend_slot")
            ag["post_descend_slot"] = None
            if post:
                slot, spd, clp, rel = post
                if self._dispatch_to_slot(ag, slot, speed_cm_s=spd, delay_s=0.0, clip_name=clp, relocate=rel):
                    return
            ag["state"] = "TAKE_COVER"
            ag["on_post"] = True
            return

        # CLIMB_STAIRS complete
        slot = ag.get("pending_climb_slot")
        ag["pending_climb_slot"] = None
        if slot:
            surf = str(slot.get("surface", "roof"))
            ag["surface"] = surf
            ag["bkey"] = str(slot.get("bkey", ag["bkey"]))
            ag["yaw"] = float(slot.get("yaw", ag["yaw"]))
            ag["cover_yaw"] = ag["yaw"]
            ag["air_cover"] = bool(surf == "window")
            ag["win_norm"] = (float(slot.get("nx", 0.0)), float(slot.get("ny", 0.0)))
            ag["item"]["surface"] = surf
            ag["item"]["bkey"] = ag["bkey"]
            ag["item"]["kind"] = "SOLDIER_ROOF" if surf == "roof" else ("SOLDIER_BALCONY" if slot.get("slot_kind") == "balcony" else "SOLDIER_WINDOW")
            recompute_p6_counts(self.rt)
        if ag["crew_role"] == "pickup_gunner":
            return
        self.set_gunner_mode(ag, False)
        # Re-anchor AA mount gunner to turret grip pose once finished climbing onto roof or ground mount
        mid = ag.get("aa_mount_id", "")
        if mid:
            ad_mgr = getattr(self.rt, "air_defense", None)
            m = ad_mgr.mounts_by_id.get(mid) if ad_mgr else None
            if m and ad_mgr.is_mount_active_for_crew(mid):
                gx, gy, gz = ad_mgr._compute_gunner_stand_xyz(m, m["aim_yaw"])
                ag["x"], ag["y"], ag["z"] = gx, gy, gz
                ag["yaw"] = float(m["aim_yaw"])
                ag["on_post"] = True
                ag["state"] = "TAKE_COVER"
                self.set_gunner_mode(ag, True)
                ad_mgr._sync_mount_transform(m)
                return
        ag["state"] = "TAKE_COVER"
        ag["on_post"] = True
        if ag["surface"] == "roof" and "ClimbVault" in self.clips:
            self._trigger_burst_anim(ag, "ClimbVault", 0.90)
        self._sync_agent_transform(ag)

    def _start_ak_reload(self, ag):
        if ag["ak_reloading"] or ag["ak_mags_left"] <= 0:
            if ag["ak_mags_left"] <= 0 and ag["ak_mag"] <= 0:
                ag["ak_out_of_ammo"] = True
            return
        ag["ak_reloading"] = True
        ag["ak_reload_t"] = AK_RELOAD_DUR_S
        ag["ak_burst_left"] = 0
        ag["firing_pose_t"] = 0.0
        self.ak_reloads_started += 1
        if ag["sk_act"] is None:
            self._swap_online_pool()
        self._play_clip(ag, "Reload", 0.82)
        fps_p = getattr(self.rt, "fps_player", None)
        if fps_p and getattr(fps_p, "audio", None):
            ox, oy = self._get_observer_xy()
            if math.hypot(ag["x"] - ox, ag["y"] - oy) <= 3200.0:
                fps_p.audio.play("reload")

    def _try_acquire_ak_target(self, ag, targets, now_t, ad_mgr):
        if not targets or ag["ak_out_of_ammo"] or ag["ak_reloading"] or (ad_mgr is None):
            return None
        fl_ok = bool(ag.get("flare_vis_ok")) and (now_t >= float(ag.get("flare_search_ready_t", 0.0)))
        fl_ref = ag.get("seen_flare_ref") if fl_ok else None
        if fl_ref is not None and ((fl_ref not in ad_mgr.active_flares) or (fl_ref["ttl"] - fl_ref["age"]) <= 0.15):
            fl_ok = False
            fl_ref = None
        ignores = self._trace_ignores()
        sx_a, sy_a, sz_a = ag["x"], ag["y"], ag["z"] + 145.0
        best_tgt = None
        best_score = 1e18
        for t in targets:
            tx, ty, tz = t["x"], t["y"], t["z"]
            dx, dy, dz = tx - sx_a, ty - sy_a, tz - sz_a
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            if t["kind"] == "RECON":
                if not fl_ok:
                    continue
                max_acq = min(AK_MAX_RANGE_CM, RECON_VISUAL_LOSS_RANGE_CM)
                if dist > max_acq or dist < 180.0:
                    continue
                if not ad_mgr.is_recon_in_flare_sector(sx_a, sy_a, sz_a, tx, ty, tz, fl_ref):
                    continue
            else:
                max_acq = AK_FPV_SPOT_RANGE_CM
                if dist > max_acq or dist < 180.0:
                    continue
            if ag["surface"] == "window":
                nx_w, ny_w = ag["win_norm"]
                if (nx_w != 0.0 or ny_w != 0.0) and (dx * nx_w + dy * ny_w) <= 0.12 * dist:
                    continue
            score = dist * (0.75 if t["kind"] == "FPV" else 1.0)
            if score < best_score:
                best_score = score
                best_tgt = t
        if best_tgt is None:
            return None

        # True 3D unobstructed LOS check
        if self.w_sim and unreal is not None:
            blk = unreal.SystemLibrary.line_trace_single(
                self.w_sim,
                unreal.Vector(sx_a, sy_a, sz_a),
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

    def _is_agent_suppressed(self, ag, now_t):
        if now_t < float(ag.get("suppressed_until", 0.0)):
            return True
        item = ag.get("item") or {}
        fp = getattr(self.rt, "fps_player", None)
        rd = getattr(fp, "recon_drone", None) if fp else None
        arty = getattr(rd, "arty", None) if rd else None
        if arty is not None:
            if float(arty.sim_time) < float(item.get("suppressed_until", 0.0)):
                return True
        elif now_t < float(item.get("suppressed_until_mono", 0.0)):
            return True
        return False

    def _step_ak_combat_agent(self, ag, dt, now_t, ad_mgr):
        if ag["ak_reloading"]:
            ag["ak_reload_t"] -= dt
            if ag["sk_act"] is not None:
                self._play_clip(ag, "Reload", 0.82)
            if ag["ak_reload_t"] <= 0.0:
                ag["ak_reloading"] = False
                ag["ak_mags_left"] = max(0, ag["ak_mags_left"] - 1)
                ag["ak_mag"] = ag["ak_mag_size"]
                self.ak_reloads_completed += 1
                if ag["sk_act"] is not None:
                    c, r = self._desired_clip_and_rate(ag)
                    self._play_clip(ag, c, r)
            return

        if ag["firing_pose_t"] > 0.0:
            ag["firing_pose_t"] = max(0.0, ag["firing_pose_t"] - dt)
        if ag["ak_burst_cd"] > 0.0:
            ag["ak_burst_cd"] = max(0.0, ag["ak_burst_cd"] - dt)
        if ag["ak_shot_cd"] > 0.0:
            ag["ak_shot_cd"] = max(0.0, ag["ak_shot_cd"] - dt)

        # If assigned to an active AA mount with ammo remaining, AA manager handles firing & reload
        mid = ag.get("aa_mount_id")
        if mid and ad_mgr and ad_mgr.is_mount_active_for_crew(mid):
            return
        if mid and ad_mgr and (not ad_mgr.is_mount_active_for_crew(mid)):
            # AA mount destroyed or out of 4 clips -> switch soldier to personal AK-47!
            ag["aa_mount_id"] = ""
            ag["aa_reloading_pose"] = False

        if ag["passive_atgm"] or ag["ak_out_of_ammo"] or (not ag["on_post"]):
            return
        if self._is_agent_suppressed(ag, now_t):
            return
        if ag["state"] in ("MOVE", "SEEK_SHELTER", "RELOCATE", "CLIMB_STAIRS", "DESCEND_STAIRS"):
            return

        # Continue queued 3-5 round AK burst
        if ag["ak_burst_left"] > 0 and ag["ak_shot_cd"] <= 0.0:
            if ag["ak_mag"] <= 0:
                self._start_ak_reload(ag)
                return
            tgt = ag.get("ak_target")
            if tgt is None:
                ag["ak_burst_left"] = 0
                return
            obj_t = tgt.get("obj")
            if tgt["kind"] == "RECON":
                fl_r = ag.get("seen_flare_ref")
                if (not ag.get("flare_vis_ok")) or (ad_mgr is None) or (fl_r is None) or (fl_r not in ad_mgr.active_flares):
                    self.shots_without_flare_los += 1
                    ag["ak_target"] = None
                    ag["ak_burst_left"] = 0
                    ag["alert_state"] = "PATROL"
                    return
                if obj_t and float(getattr(obj_t, "hp", 0.0)) > 0.0 and float(getattr(obj_t, "downed_respawn_t", 0.0)) <= 0.0:
                    tgt = dict(tgt)
                    tgt["x"], tgt["y"], tgt["z"] = float(obj_t.x), float(obj_t.y), float(obj_t.z)
                    tgt["vx"], tgt["vy"], tgt["vz"] = float(obj_t.vx), float(obj_t.vy), float(obj_t.vz)
                    ag["ak_target"] = tgt
                else:
                    ag["ak_target"] = None
                    ag["ak_burst_left"] = 0
                    return
            elif tgt["kind"] == "FPV":
                if obj_t and (not obj_t.get("shot_down", False)):
                    q_t = obj_t["quad"]
                    tgt = dict(tgt)
                    tgt["x"], tgt["y"], tgt["z"] = float(q_t.x_cm), float(q_t.y_cm), float(q_t.z_cm)
                    tgt["vx"], tgt["vy"], tgt["vz"] = float(q_t.vx_mps) * 100.0, float(q_t.vy_mps) * 100.0, float(q_t.vz_mps) * 100.0
                    ag["ak_target"] = tgt
                else:
                    ag["ak_target"] = None
                    ag["ak_burst_left"] = 0
                    return

            muzzle = (ag["x"], ag["y"], ag["z"] + 142.0)
            dx = tgt["x"] - muzzle[0]
            dy = tgt["y"] - muzzle[1]
            dz = tgt["z"] - muzzle[2]
            if tgt["kind"] == "RECON" and math.sqrt(dx * dx + dy * dy + dz * dz) > RECON_VISUAL_LOSS_RANGE_CM:
                ag["ak_target"] = None
                ag["ak_burst_left"] = 0
                ag["alert_state"] = "TRACKING_FLARE" if ag.get("flare_vis_ok") else "PATROL"
                if ad_mgr:
                    ad_mgr.visual_disengagements = int(getattr(ad_mgr, "visual_disengagements", 0)) + 1
                return
            ag["ak_mag"] -= 1
            ag["ak_burst_left"] -= 1
            ag["ak_shot_cd"] = 0.105
            ag["firing_pose_t"] = 0.35
            self.ak_shots_fired += 1
            ag["yaw"] = math.degrees(math.atan2(dy, dx))
            self._sync_agent_transform(ag)
            if ag["sk_act"] is not None:
                self._play_clip(ag, ("Shoot" if "Shoot" in self.clips else "GunAim"), 1.0)
            if ad_mgr:
                ad_mgr.fire_ballistic_round(ag, "AK_762", muzzle, tgt)
            if ag["ak_mag"] <= 0:
                if ag["ak_mags_left"] > 0:
                    self._start_ak_reload(ag)
                else:
                    ag["ak_out_of_ammo"] = True

    def _trigger_squad_drone_cover(self, ag, now_t, threat_xy, need_air=False):
        if ag["surface"] != "ground" or ag.get("in_drone_cover"):
            return
        group = [ag]
        for ally in self.agents:
            if (
                ally["alive"]
                and ally["id"] != ag["id"]
                and (not ally["passive_atgm"])
                and (not ally.get("aa_mount_id"))
                and (not ally.get("in_drone_cover"))
                and ally["surface"] == "ground"
                and ally["on_post"]
                and ally["state"] not in ("SEEK_SHELTER", "RELOCATE", "CLIMB_STAIRS", "DESCEND_STAIRS")
                and math.hypot(ally["x"] - ag["x"], ally["y"] - ag["y"]) <= 2200.0
            ):
                group.append(ally)
                if len(group) >= 4:
                    break

        for idx_m, member in enumerate(group):
            member["in_drone_cover"] = True
            member["threat_until"] = max(member["threat_until"], now_t + 20.0)
            member["air_cover"] = True
            member["state"] = "TAKE_COVER"
            member["was_suppressed"] = True
            member["path"] = []
            member["yaw"] = math.degrees(math.atan2(threat_xy[1] - member["y"], threat_xy[0] - member["x"]))
            member["cover_wait"] = 0.03 + 0.05 * float(idx_m)
            member["cover_need_air"] = bool(need_air)
            self._sync_agent_transform(member)
            if member["sk_act"] is not None:
                self._play_clip(member, "CrouchIdle", 1.0)

    def _react_to_visible_drones(self, drone_targets, now_t, ad_mgr=None):
        if not drone_targets or not self.agents:
            return
        ignores = self._trace_ignores()
        traces_used = 0
        checked = 0
        n_ag = len(self.agents)
        while checked < n_ag and traces_used < 1:
            ag = self.agents[self._cover_cursor % n_ag]
            self._cover_cursor = (self._cover_cursor + 1) % n_ag
            checked += 1
            if (
                (not ag["alive"])
                or ag["passive_atgm"]
                or ag["crew_role"] == "pickup_gunner"
                or ag.get("aa_mount_id")
                or ag["state"] in ("CLIMB_STAIRS", "DESCEND_STAIRS")
            ):
                continue

            best_d = 1e18
            best_t = None
            for t in drone_targets:
                d = math.sqrt((t["x"] - ag["x"]) ** 2 + (t["y"] - ag["y"]) ** 2 + (t["z"] - ag["z"]) ** 2)
                max_r = AK_FPV_SPOT_RANGE_CM if t["kind"] == "FPV" else RECON_FIRST_SPOT_RANGE_CM
                if d <= max_r and d < best_d:
                    best_d = d
                    best_t = t
            if best_t is None:
                continue

            need_flare = bool(ad_mgr and best_t["kind"] == "RECON" and ad_mgr.should_launch_flare_for_recon(best_t["x"], best_t["y"], best_t["z"], now_t))
            need_cover = bool(ag["surface"] == "ground" and (not ag.get("in_drone_cover")) and (ag.get("on_post") or ag["state"] == "MOVE"))
            if (not need_flare) and (not need_cover):
                continue

            traces_used += 1
            if self.w_sim and unreal is not None:
                blk = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(ag["x"], ag["y"], ag["z"] + 145.0),
                    unreal.Vector(best_t["x"], best_t["y"], best_t["z"]),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                if blk:
                    continue

            # Soldier visually spotted drone <= 680 m -> fire RSP-30 Signal Flare toward drone!
            if need_flare and (now_t - float(ag.get("last_flare_shot_t", -30.0))) >= 8.0:
                ag["last_flare_shot_t"] = now_t
                fl = ad_mgr.launch_signal_flare((ag["x"], ag["y"], ag["z"]), (best_t["x"], best_t["y"], best_t["z"]), shooter_id=ag["id"], spotter_kind="INFANTRY")
                ag["flare_vis_ok"] = True
                ag["seen_flare_id"] = fl["id"]
                ag["seen_flare_ref"] = fl
                ag["flare_vis_until"] = now_t + 3.0
                ag["flare_search_ready_t"] = now_t + 0.35
                ag["alert_state"] = "TRACKING_FLARE"
                ag["yaw"] = math.degrees(math.atan2(best_t["y"] - ag["y"], best_t["x"] - ag["x"]))
                self._sync_agent_transform(ag)

            if need_cover:
                self._trigger_squad_drone_cover(ag, now_t, (best_t["x"], best_t["y"]), need_air=(best_t["kind"] == "FPV" and best_d <= 40000.0))

    def _update_flare_tracking(self, now_t, ad_mgr):
        active_flares = ad_mgr.active_flares if ad_mgr else []
        for ag in self.agents:
            fl_r = ag.get("seen_flare_ref")
            if ag.get("flare_vis_ok") and ((not ad_mgr) or (fl_r is None) or (fl_r not in active_flares) or (fl_r["ttl"] - fl_r["age"]) <= 0.15):
                ag["flare_vis_ok"] = False
                ag["seen_flare_id"] = -1
                ag["seen_flare_ref"] = None
                ag["flare_vis_until"] = 0.0
                ag["alert_state"] = "PATROL"
                if ag.get("ak_target") and ag["ak_target"].get("kind") == "RECON":
                    ag["ak_target"] = None
                    ag["ak_burst_left"] = 0

        if (not ad_mgr) or (not active_flares) or (not self.agents):
            return
        ignores = self._trace_ignores()
        fl_traces = 0
        checked = 0
        n_ag = len(self.agents)
        while checked < n_ag and fl_traces < 1:
            ag = self.agents[self._flare_los_cursor % n_ag]
            self._flare_los_cursor = (self._flare_los_cursor + 1) % n_ag
            checked += 1
            if (not ag["alive"]) or ag["passive_atgm"] or ag.get("aa_mount_id"):
                continue
            fl_traces += 1
            fl = ad_mgr.check_unit_sees_flare(ag["x"], ag["y"], ag["z"] + 145.0, ignores, now_t)
            if fl is not None:
                prev_ok = ag.get("flare_vis_ok", False)
                prev_id = ag.get("seen_flare_id", -1)
                if (not prev_ok) or prev_id != fl["id"]:
                    ag["flare_search_ready_t"] = now_t + self.rng.uniform(0.45, 0.90)
                    ag["alert_state"] = "TRACKING_FLARE"
                ag["flare_vis_ok"] = True
                ag["seen_flare_id"] = fl["id"]
                ag["seen_flare_ref"] = fl
                ag["flare_vis_until"] = now_t + 3.0
                if ag.get("on_post") and ag["ak_burst_left"] <= 0 and ag.get("ak_target") is None:
                    ag["yaw"] = math.degrees(math.atan2(fl["y"] - ag["y"], fl["x"] - ag["x"]))
                    self._sync_agent_transform(ag)
                if ag["surface"] == "ground" and ag.get("on_post") and (not ag.get("in_drone_cover")):
                    d_fl = math.sqrt((fl["x"] - ag["x"]) ** 2 + (fl["y"] - ag["y"]) ** 2 + (fl["z"] - ag["z"]) ** 2)
                    if d_fl <= AK_FLARE_COVER_RANGE_CM:
                        self._trigger_squad_drone_cover(ag, now_t, (fl["x"], fl["y"]), need_air=False)
            else:
                ag["flare_vis_ok"] = False
                ag["seen_flare_id"] = -1
                ag["seen_flare_ref"] = None
                ag["flare_vis_until"] = 0.0
                ag["alert_state"] = "PATROL"
                if ag.get("ak_target") and ag["ak_target"].get("kind") == "RECON":
                    ag["ak_target"] = None
                    ag["ak_burst_left"] = 0

    def _step_alife_patrols(self, now_t):
        """Continuous budgeted A-Life patrols (at most 1 NavMesh query every 1.2s) for diverse ground movement."""
        if now_t < self._next_patrol_check_t or not self.agents:
            return
        self._next_patrol_check_t = now_t + 1.2
        n_ag = len(self.agents)
        for _ in range(n_ag):
            ag = self.agents[self._patrol_cursor % n_ag]
            self._patrol_cursor = (self._patrol_cursor + 1) % n_ag
            if (
                (not ag["alive"])
                or (not ag["on_post"])
                or ag["passive_atgm"]
                or ag.get("aa_mount_id")
                or ag["crew_role"] == "pickup_gunner"
                or ag["surface"] != "ground"
                or ag["state"] not in ("TAKE_COVER", "IDLE")
                or ag.get("ak_burst_left", 0) > 0
                or ag.get("ak_reloading", False)
                or now_t < float(ag.get("threat_until", 0.0))
                or now_t < float(ag.get("next_patrol_t", 0.0))
            ):
                continue
            ag["next_patrol_t"] = now_t + self.rng.uniform(16.0, 30.0)
            cands = self._select_cover_candidates(
                ag["x"], ag["y"], require_air_cover=False, max_cands=6,
                min_dist_cm=1200.0, exclude_id=ag["id"], max_dist_cm=3800.0,
            )
            if not cands:
                return
            self.rng.shuffle(cands)
            p_clip = ag.get("patrol_clip") or "PatrolWalk"
            if p_clip not in self.clips:
                p_clip = "Walk" if "Walk" in self.clips else "Jog"
            p_spd = self.rng.uniform(165.0, 215.0)
            if self._assign_move_to_cover(ag, cands[:2], "MOVE", p_spd, p_clip, delay_s=0.0):
                self.alife_patrol_moves += 1
            return

    def tick(self, dt):
        t0 = time.perf_counter()
        if not self.agents:
            return
        self._move_frame = (self._move_frame + 1) & 0xFFFF
        dt = min(0.05, max(0.001, float(dt)))
        now_t = time.monotonic()
        ad_mgr = getattr(self.rt, "air_defense", None)

        # 1) Periodic online/offline LOD swap (4 Hz)
        self._swap_timer += dt
        if self._swap_timer >= SWAP_INTERVAL_S:
            self._swap_timer = 0.0
            self._swap_online_pool()

        # Staggered 5-Hz think slice & overlap prevention
        sl = self._think_slice
        self._think_slice = (sl + 1) % THINK_SLICES
        if sl == 0:
            self._separate_overlapping_agents()
        ox_obs, oy_obs = self._get_observer_xy()
        cur_linger = sum(
            1 for a in self.agents
            if (not a["alive"]) and (a.get("sk_act") is not None) and now_t < float(a.get("death_linger_until", 0.0))
        )
        for i in range(sl, len(self.agents), THINK_SLICES):
            ag = self.agents[i]
            if ag["alive"] and not ag["item"].get("alive", True):
                ag["alive"] = False
                ag["state"] = "DEAD"
                ag["path"] = []
                ag["ak_reloading"] = False
                ag["aa_reloading_pose"] = False
                ag["aa_mount_id"] = ""
                ag["relocate_wait"] = 0.0
                self._release_cover(ag)
                if ag.get("is_gunner_mesh"):
                    self.set_gunner_mode(ag, False)
                if ag.get("static_act"):
                    try:
                        self.rt._hide(ag["static_act"])
                    except Exception:
                        pass
                d_obs = math.hypot(ag["x"] - ox_obs, ag["y"] - oy_obs)
                can_linger = ("Death" in self.clips) and (cur_linger < MAX_DEATH_LINGER) and (
                    (ag["sk_act"] is not None) or (d_obs <= 24000.0 and len(self.free_sk) >= 4)
                )
                if can_linger:
                    if ag["sk_act"] is None:
                        self._set_online(ag, allow_dead=True)
                    if ag["sk_act"] is not None:
                        cur_linger += 1
                        ag["death_linger_until"] = now_t + DEATH_LINGER_S
                        ag["death_freeze_at"] = now_t + 1.55
                        self._sync_agent_transform(ag)
                        self._play_clip(ag, "Death", 1.0)
                        continue
                if ag["sk_act"] is not None:
                    self._set_offline(ag, show_static=False)
                continue
            if not ag["alive"]:
                if ag.get("sk_act") is not None:
                    if now_t >= float(ag.get("death_linger_until", 0.0)):
                        self._set_offline(ag, show_static=False)
                    elif now_t >= float(ag.get("death_freeze_at", 0.0)) and (not ag.get("_anim_paused", False)):
                        self._set_sk_anim_paused(ag, True)
                continue
            if ag.get("was_suppressed") and ag["state"] == "TAKE_COVER" and (not self._is_agent_suppressed(ag, now_t)):
                ag["was_suppressed"] = False
                if "GetUp" in self.clips:
                    self._trigger_burst_anim(ag, "GetUp", 0.95, now_t=now_t)
            if ag["sk_act"] is not None:
                clip, rate = self._desired_clip_and_rate(ag, now_t=now_t)
                self._play_clip(ag, clip, rate)

        self._step_alife_patrols(now_t)

        # 3) 680 m Signal-Flare Spotting + Flare-LOS Tracking + Cued AK / Close FPV Target Acquisition
        drone_targets = ad_mgr.get_drone_targets() if ad_mgr else []
        self._react_to_visible_drones(drone_targets, now_t, ad_mgr=ad_mgr)
        self._update_flare_tracking(now_t, ad_mgr)
        if drone_targets and len(self.agents) > 0:
            has_fpv = any(t["kind"] == "FPV" for t in drone_targets)
            traces_used = 0
            checked = 0
            n_ag = len(self.agents)
            while checked < n_ag and traces_used < 1:
                ag = self.agents[self._los_cursor % n_ag]
                self._los_cursor = (self._los_cursor + 1) % n_ag
                checked += 1
                fl_ready = bool(ag.get("flare_vis_ok") and now_t >= float(ag.get("flare_search_ready_t", 0.0)))
                if (
                    (not ag["alive"])
                    or ag["passive_atgm"]
                    or ag["ak_out_of_ammo"]
                    or ag["ak_reloading"]
                    or (not ag["on_post"])
                    or ((not fl_ready) and (not has_fpv))
                    or ag["ak_burst_left"] > 0
                    or ag["ak_burst_cd"] > 0.0
                    or self._is_agent_suppressed(ag, now_t)
                    or ag["state"] in ("MOVE", "SEEK_SHELTER", "RELOCATE", "CLIMB_STAIRS", "DESCEND_STAIRS")
                ):
                    continue
                mid = ag.get("aa_mount_id")
                if mid and ad_mgr and ad_mgr.is_mount_active_for_crew(mid):
                    continue
                traces_used += 1
                tgt = self._try_acquire_ak_target(ag, drone_targets, now_t, ad_mgr)
                if tgt is not None:
                    if ag["ak_mag"] <= 0:
                        self._start_ak_reload(ag)
                    else:
                        ag["ak_target"] = tgt
                        ag["alert_state"] = "ENGAGING_RECON"
                        ag["ak_burst_left"] = self.rng.randint(3, 5)
                        ag["ak_burst_cd"] = self.rng.uniform(0.95, 1.85)
                        ag["ak_shot_cd"] = 0.0
                else:
                    ag["ak_target"] = None
                    if ag.get("flare_vis_ok"):
                        ag["alert_state"] = "TRACKING_FLARE"

        # 4) Smooth 60-Hz interpolation, stairwell climbs, budgeted A-Life relocation & AK bursts
        reloc_nav_budget = 1
        for ag in self.agents:
            if not ag["alive"]:
                continue

            if ag.get("cover_wait", 0.0) > 0.0:
                ag["cover_wait"] -= dt
                if ag["cover_wait"] <= 0.0:
                    if reloc_nav_budget > 0:
                        reloc_nav_budget -= 1
                        need_air = bool(ag.pop("cover_need_air", False))
                        cands = self._select_cover_candidates(
                            ag["x"], ag["y"], require_air_cover=need_air, max_cands=4, min_dist_cm=150.0, exclude_id=ag["id"], max_dist_cm=4200.0
                        )
                        if not cands and need_air:
                            cands = self._select_cover_candidates(
                                ag["x"], ag["y"], require_air_cover=False, max_cands=4, min_dist_cm=150.0, exclude_id=ag["id"], max_dist_cm=4200.0
                            )
                        ev_clip = ag.get("evade_clip") or "Sprint"
                        if ev_clip not in self.clips:
                            ev_clip = "Sprint"
                        ev_spd = 215.0 if ev_clip == "CrouchWalk" else (410.0 if ev_clip == "TacJog" else 535.0)
                        if cands and self._assign_move_to_cover(ag, cands, "SEEK_SHELTER", ev_spd, ev_clip, delay_s=0.0):
                            b_c = ("CombatDash", "TacSlide", "CombatRoll")[ag["id"] % 3]
                            self._trigger_burst_anim(ag, b_c, 0.78, now_t=now_t)
                    else:
                        ag["cover_wait"] = 0.02

            if ag.get("relocate_wait", 0.0) > 0.0:
                ag["relocate_wait"] -= dt
                if ag["relocate_wait"] <= 0.0:
                    if reloc_nav_budget > 0:
                        reloc_nav_budget -= 1
                        bxy = ag.get("relocate_blast_xy") or (ag["x"], ag["y"])
                        ag["relocate_blast_xy"] = None
                        self._relocate_agent_from_threat(ag, bxy[0], bxy[1])
                    else:
                        ag["relocate_wait"] = 0.02
                continue

            self._step_ak_combat_agent(ag, dt, now_t, ad_mgr)

            st = ag["state"]
            if st in ("CLIMB_STAIRS", "DESCEND_STAIRS"):
                ag["climb_t"] += dt
                alpha = min(1.0, ag["climb_t"] / max(0.25, ag["climb_dur"]))
                fx, fy, fz = ag["climb_from"]
                tx, ty, tz = ag["climb_to"]
                ag["x"] = fx + (tx - fx) * alpha
                ag["y"] = fy + (ty - fy) * alpha
                ag["z"] = fz + (tz - fz) * alpha
                if math.hypot(tx - fx, ty - fy) > 10.0:
                    ag["yaw"] = math.degrees(math.atan2(ty - fy, tx - fx))
                self._sync_agent_transform(ag)
                if alpha >= 1.0:
                    self._finish_stair_segment(ag)
                continue

            if st not in ("MOVE", "SEEK_SHELTER", "RELOCATE"):
                continue
            if ag["move_delay"] > 0.0:
                ag["move_delay"] -= dt
                if ag["sk_act"] is not None:
                    self._play_clip(ag, "GunAim", 1.0)
                continue

            path = ag["path"]
            p_idx = ag["path_idx"]
            if (not path) or p_idx >= len(path):
                if ag.get("pending_climb_slot"):
                    cslot = ag["pending_climb_slot"]
                    ag["state"] = "CLIMB_STAIRS"
                    ag["climb_from"] = (ag["x"], ag["y"], ag["z"])
                    ag["climb_to"] = (float(cslot["x"]), float(cslot["y"]), float(cslot["z"]))
                    ag["climb_t"] = 0.0
                    dz = abs(float(cslot["z"]) - ag["z"])
                    ag["climb_dur"] = max(1.0, dz / STAIR_CLIMB_SPEED_CM_S)
                    continue
                ag["state"] = "TAKE_COVER"
                ag["on_post"] = True
                ag["yaw"] = ag["cover_yaw"]
                ag["path"] = []
                if ag.get("aa_mount_id") and ad_mgr and ad_mgr.is_mount_active_for_crew(ag["aa_mount_id"]):
                    m = ad_mgr.mounts_by_id.get(ag["aa_mount_id"])
                    if m:
                        gx, gy, gz = ad_mgr._compute_gunner_stand_xyz(m, m["aim_yaw"])
                        ag["x"], ag["y"], ag["z"] = gx, gy, gz
                        ag["yaw"] = float(m["aim_yaw"])
                        self.set_gunner_mode(ag, True)
                        ad_mgr._sync_mount_transform(m)
                        continue
                self._enforce_ground_personal_space(ag, 156.0)
                self._sync_agent_transform(ag)
                if ag["sk_act"] is not None:
                    clip, rate = self._desired_clip_and_rate(ag)
                    self._play_clip(ag, clip, rate)
                continue

            rem = ag["speed"] * dt
            moved = False
            while rem > 1e-3 and p_idx < len(path):
                tx, ty, tz = path[p_idx]
                dx = tx - ag["x"]
                dy = ty - ag["y"]
                dz = tz - ag["z"]
                dist_xy = math.hypot(dx, dy)
                if dist_xy <= 1e-2 and abs(dz) <= 10.0:
                    ag["x"], ag["y"], ag["z"] = tx, ty, tz
                    p_idx += 1
                    continue
                if dist_xy <= rem:
                    ag["x"], ag["y"], ag["z"] = tx, ty, tz
                    rem -= dist_xy
                    p_idx += 1
                    moved = True
                else:
                    frac = rem / max(1e-3, dist_xy)
                    ag["x"] += dx * frac
                    ag["y"] += dy * frac
                    ag["z"] += dz * frac
                    ag["yaw"] = math.degrees(math.atan2(dy, dx))
                    rem = 0.0
                    moved = True

            ag["path_idx"] = p_idx
            if p_idx >= len(path):
                if ag.get("pending_climb_slot"):
                    cslot = ag["pending_climb_slot"]
                    ag["state"] = "CLIMB_STAIRS"
                    ag["climb_from"] = (ag["x"], ag["y"], ag["z"])
                    ag["climb_to"] = (float(cslot["x"]), float(cslot["y"]), float(cslot["z"]))
                    ag["climb_t"] = 0.0
                    dz = abs(float(cslot["z"]) - ag["z"])
                    ag["climb_dur"] = max(1.0, dz / STAIR_CLIMB_SPEED_CM_S)
                else:
                    ag["state"] = "TAKE_COVER"
                    ag["on_post"] = True
                    ag["yaw"] = ag["cover_yaw"]
                    ag["path"] = []
                    if ag.get("aa_mount_id") and ad_mgr and ad_mgr.is_mount_active_for_crew(ag["aa_mount_id"]):
                        m = ad_mgr.mounts_by_id.get(ag["aa_mount_id"])
                        if m:
                            gx, gy, gz = ad_mgr._compute_gunner_stand_xyz(m, m["aim_yaw"])
                            ag["x"], ag["y"], ag["z"] = gx, gy, gz
                            ag["yaw"] = float(m["aim_yaw"])
                            self.set_gunner_mode(ag, True)
                            ad_mgr._sync_mount_transform(m)
                            continue
            if ((ag["id"] + self._think_slice) % 3 == 0) or (p_idx >= len(path)):
                if self._enforce_ground_personal_space(ag, 156.0):
                    moved = True
            if moved or p_idx >= len(path):
                if (p_idx >= len(path)) or (not ag.get("_anim_paused", False)) or (((ag["id"] + self._move_frame) & 3) == 0):
                    self._sync_agent_transform(ag)
                else:
                    item_a = ag["item"]
                    item_a["x"], item_a["y"], item_a["z"], item_a["yaw"] = ag["x"], ag["y"], ag["z"], ag["yaw"]
                    item_a["base_z"], item_a["base_yaw"] = ag["z"], ag["yaw"]
                if ag["sk_act"] is not None:
                    clip, rate = self._desired_clip_and_rate(ag)
                    self._play_clip(ag, clip, rate)

        self.last_tick_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    def debug_status(self):
        online = 0
        moving = 0
        reloading = 0
        climbing = 0
        states = {}
        clips = {}
        for ag in self.agents:
            st = ag["state"]
            states[st] = states.get(st, 0) + 1
            if ag["sk_act"] is not None:
                online += 1
                c = ag.get("cur_clip") or "NONE"
                clips[c] = clips.get(c, 0) + 1
            if st in ("MOVE", "SEEK_SHELTER", "RELOCATE"):
                moving += 1
            elif st in ("CLIMB_STAIRS", "DESCEND_STAIRS"):
                climbing += 1
            if ag.get("ak_reloading") or ag.get("aa_reloading_pose"):
                reloading += 1
        return {
            "total": len(self.agents),
            "online": online,
            "moving": moving,
            "climbing": climbing,
            "reloading": reloading,
            "squads": len(self.squads),
            "cover_points": len(getattr(self.rt, "p6_cover_points", None) or []),
            "ak_shots": self.ak_shots_fired,
            "ak_reloads_done": self.ak_reloads_completed,
            "alife_relocations": self.alife_relocations,
            "alife_patrol_moves": self.alife_patrol_moves,
            "drone_cover_seekers": sum(1 for a in self.agents if a.get("in_drone_cover")),
            "flare_cued_inf": sum(1 for a in self.agents if a.get("flare_vis_ok")),
            "tracking_flare": sum(1 for a in self.agents if a.get("alert_state") == "TRACKING_FLARE"),
            "engaging_recon": sum(1 for a in self.agents if a.get("alert_state") == "ENGAGING_RECON"),
            "death_linger_active": sum(1 for a in self.agents if (not a["alive"]) and a.get("sk_act") is not None),
            "shots_without_flare_los": self.shots_without_flare_los,
            "states": states,
            "clips": clips,
            "inf_ms": self.last_tick_ms,
        }
