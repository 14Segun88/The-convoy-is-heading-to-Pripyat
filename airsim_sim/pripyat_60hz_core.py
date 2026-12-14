# -*- coding: utf-8 -*-
"""
Battlefield: Bad Company 2 ("Destruction 2.0") Native 60-Hz In-Engine Destruction,
SubUV Fluid-Smoke/Dust Billboard, HDR Audio, CameraShake, and Sculpted Ruin-Swap Engine for UE 4.27!

Key Frostbite Destruction 2.0 Features:
  1. Jagged Rebar Breach Craters on FPV Drone Hit:
     - `P9_88` 9-story walkable houses (`res_29`, etc.) swap the hit facade module in-place to
       `SM_BC2_P9_88_*_Breach` (irregular broken concrete teeth, 26+ bent 3D rebar rods, dangling balcony,
       opening straight into the wallpaper & parquet rooms!).
     - `dom_byta` snaps a 3D jagged concrete-and-rebar `BC2_BreachCollar` around the blown-out bay!
  2. 3-Stage Structural Collapse (`3.55s`) + Seamless Sculpted `RuinPile` Swap Inside Peak Dust:
     - `0.00..1.05s` (Structural Failure / Надлом): `SFX_BC2_PreCollapse_Groan`, 26-Hz concrete vibration,
       initial 1.8 deg buckle tilt, and pressurized concrete dust jets bursting out of 1st-floor windows!
     - `1.05..3.45s` (Leaning Pancake Descent): `SFX_BC2_Heavy_Collapse`, cohesive 12 deg tilt + progressive
       floor-by-floor descent into an `Opacity=0.90` warm concrete dust curtain!
     - `t = 2.55s` (Inside Peak Dust Curtain): Falling chunks hide cleanly and swap to 1 single high-detail
       walkable sculpted `BC2_Ruin_*` mesh (`1` Actor = minimal Draw Calls!) + 9-story `BC2_SeamScar` on
       any surviving 50% wing!
  3. True Soft `SubUV` Fluid-Simulation Smoke, Dust & Fireball Billboards (`M_BC2_SubUV_Unlit` + `DepthFade`):
     - Zero 3D gray plastic spheres! Camera-facing rotating quads sampling `T_Smoke_SubUV` (8x8) and
       `T_Explosion_SubUV` (6x6) rise 240m+ into the sky, drift North-East off the map, and fade to 0.
  4. DICE "HDR Audio" Limiter + Speed-of-Sound (`340 m/s`) Shockwave CameraShake!
"""

import json
import math
import os
import random
import unreal


def _load_all_48_buildings():
    merged = {}
    for p in (
        "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/school_detsad/school_detsad_ue4_coords.json",
        "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/pripyat_landmarks/pripyat_landmarks_ue4_coords.json",
        "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/residential_kit/residential_ue4_coords.json",
    ):
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                merged.update(json.load(f).get("buildings", {}))

    if "school" in merged:
        merged["school"].setdefault("num_wings", 2)
        merged["school"].setdefault("audio_profile", "school")
    if "detsad" in merged:
        merged["detsad"].setdefault("num_wings", 2)
        merged["detsad"].setdefault("audio_profile", "detsad")

    db_p = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/dom_byta/dom_byta_ue4_coords.json"
    if os.path.exists(db_p):
        with open(db_p, "r", encoding="utf-8") as f:
            db = json.load(f)
        bcx, bcy, _ = db["building_center_ue4_cm"]
        db_actors = []
        for r in db["actors"]:
            rc = dict(r)
            rc["wing"] = 1
            rc["building"] = "dom_byta"
            db_actors.append(rc)
        merged["dom_byta"] = {
            "key": "dom_byta",
            "prefix": "DB",
            "title": "Дом быта «Юбилейный»",
            "audio_profile": "hall",
            "num_wings": 1,
            "building_center_ue4_cm": [bcx, bcy, -50.0],
            "wings": {"1": {"wing_center_ue4_cm": [bcx, bcy, -50.0]}},
            "actors": db_actors,
        }
    return merged


def _match_actor_rec(act, rec_map):
    for t in act.tags:
        ts = str(t)
        if ts.startswith("UID_") and ts[4:] in rec_map:
            return rec_map[ts[4:]]
    smc = getattr(act, "static_mesh_component", None)
    sm = smc.static_mesh if smc else None
    if sm:
        nm = sm.get_name()
        if nm in rec_map:
            return rec_map[nm]
    lbl = act.get_actor_label() if hasattr(act, "get_actor_label") else ""
    return rec_map.get(lbl)


def _restore_intact_mesh_if_swapped(act, rec):
    """If a residential facade actor had its mesh swapped to `SM_BC2_*_Breach`, restore its intact mesh."""
    smc = getattr(act, "static_mesh_component", None)
    if not smc or not smc.static_mesh:
        return
    cur_nm = smc.static_mesh.get_name()
    if cur_nm.startswith("SM_BC2_") and cur_nm.endswith("_Breach"):
        orig_nm = cur_nm[len("SM_BC2_") : -len("_Breach")]
        orig_sm = unreal.load_asset("/Game/Pripyat2009/Residential/" + orig_nm)
        if orig_sm:
            smc.set_static_mesh(orig_sm)


def reset_all_actors_in_editor():
    """Restores all 48 buildings to 100% intact state, hides BC2 ruin/scar/collar meshes, destroys temp VFX pools."""
    unreal.EditorLevelLibrary.set_selected_level_actors([])
    all_b = _load_all_48_buildings()
    rec_map = {r["label"]: r for bi in all_b.values() for r in bi["actors"]}

    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        lbl = act.get_actor_label()
        tset = {str(t) for t in act.tags}
        if lbl.startswith("DemoVFX_") or lbl.startswith("VFX60_") or lbl.startswith("Def_") or "DefPool" in tset:
            unreal.EditorLevelLibrary.destroy_actor(act)
            continue
        if lbl.startswith("BC2_") or "BC2ShowcaseActor" in tset:
            act.set_actor_hidden_in_game(True)
            if act.static_mesh_component:
                act.static_mesh_component.set_visibility(False, True)
                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            continue
        rec = _match_actor_rec(act, rec_map)
        if rec:
            _restore_intact_mesh_if_swapped(act, rec)
            ox, oy, oz = rec["ue4_loc_cm"]
            rr, rp, ry = rec.get("ue4_rot_deg", [0.0, 0.0, 0.0])
            act.set_actor_hidden_in_game(False)
            act.set_actor_location(unreal.Vector(ox, oy, oz), False, True)
            act.set_actor_rotation(unreal.Rotator(roll=rr, pitch=rp, yaw=ry), True)
            smc = act.static_mesh_component
            if smc:
                smc.set_visibility(True, True)
                smc.set_simulate_physics(False)
                smc.set_cull_distance(0.0)
                smc.set_editor_property("cast_shadow", rec.get("tier") == "facade")
                if rec.get("ue4_scale"):
                    smc.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
                elif rec["tier"] in ("facade", "roof_foliage"):
                    smc.set_collision_profile_name(unreal.Name("NoCollision"))
                    smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        else:
            if ("P6Sandbox" not in tset) and ("P6_SoldierSK" not in tset):
                act.set_actor_hidden_in_game(False)
                for smc_o in act.get_components_by_class(unreal.StaticMeshComponent):
                    smc_o.set_visibility(True, True)


def init_60hz_pool_in_editor():
    """Resets intact state & spawns reusable 60Hz SubUV-billboard + Voronoi-rebar VFX pool before `Simulate`."""
    reset_all_actors_in_editor()

    sm_cyl = unreal.load_asset("/Engine/BasicShapes/Cylinder")
    sm_quad = unreal.load_asset("/Game/Pripyat2009/BC2Showcase/SM_BC2_BillboardQuad")
    sm_shock = unreal.load_asset("/Game/Pripyat2009/VFXKit/SM_VFX_ShockwaveRing")
    sm_shards = [unreal.load_asset(f"/Game/Pripyat2009/VFXKit/SM_VFX_RubbleRebar_{i:02d}") for i in range(6)]
    sm_shards = [s for s in sm_shards if s]
    m_shell = unreal.load_asset("/Game/Pripyat2009/Materials/M_VFX_BrightShell")

    park = unreal.Vector(0.0, 0.0, -14000.0)
    zrot = unreal.Rotator(roll=0.0, pitch=0.0, yaw=0.0)

    def _sp(lbl, sm, sc, mat, tag):
        a = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park, zrot)
        a.set_actor_label(lbl)
        a.set_mobility(unreal.ComponentMobility.MOVABLE)
        a.set_actor_hidden_in_game(True)
        smc = a.static_mesh_component
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        smc.set_world_scale3d(unreal.Vector(*sc))
        smc.set_visibility(False, True)
        smc.set_editor_property("cast_shadow", False)
        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        if mat:
            smc.set_material(0, mat)
        a.tags = [unreal.Name("VFX60Pool"), unreal.Name(tag)]
        return a

    # 1) 120 Munition Streaks
    for i in range(120):
        _sp(f"VFX60_Munition_{i:03d}", sm_cyl, (0.65, 0.65, 4.2), m_shell, "VFX60_Munition")

    # 2) 64 Fluid-Sim HDR Fireball SubUV Billboards (`T_Explosion_SubUV` 6x6!)
    for i in range(64):
        _sp(f"VFX60_Fireball_{i:02d}", sm_quad, (1.0, 6.0, 6.0), None, "VFX60_Fireball")

    # 3) 48 Supersonic Shockwave Rings
    for i in range(48):
        _sp(f"VFX60_Shock_{i:02d}", sm_shock, (1.0, 1.0, 1.0), None, "VFX60_Shock")

    # 4) 200 Soft `T_Smoke_SubUV` (8x8) Rising Sky-Smoke Billboards + 96 Warm Concrete-Dust Curtain Billboards!
    for i in range(200):
        _sp(f"VFX60_Smoke_{i:03d}", sm_quad, (1.0, 10.0, 10.0), None, "VFX60_Smoke")
    for i in range(96):
        _sp(f"VFX60_Dust_{i:02d}", sm_quad, (1.0, 10.0, 10.0), None, "VFX60_Dust")

    # 5) 180 Jagged Voronoi Concrete + Twisted Rebar Ballistic Shards
    rng = random.Random(606)
    for i in range(180):
        sc = rng.uniform(0.60, 1.35)
        _sp(f"VFX60_Shard_{i:03d}", sm_shards[i % len(sm_shards)], (sc, sc, sc), None, "VFX60_Shard")

    # 6) 1 Reusable Shadowless Impact Flash PointLight
    pl = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.PointLight, park, zrot)
    pl.set_actor_label("VFX60_FlashLight")
    pl.set_actor_hidden_in_game(True)
    plc = pl.point_light_component
    plc.set_mobility(unreal.ComponentMobility.MOVABLE)
    plc.set_editor_property("cast_shadows", False)
    plc.set_intensity(0.0)
    plc.set_attenuation_radius(6200.0)
    plc.set_light_color(unreal.LinearColor(1.0, 0.60, 0.24, 1.0))
    pl.tags = [unreal.Name("VFX60Pool"), unreal.Name("VFX60_Flash")]


class Pripyat60HzEngine:
    def __init__(self, w_sim):
        self.w_sim = w_sim
        self.all_coords = _load_all_48_buildings()
        self.sx, self.sy, self.sz = 0.0, 0.0, 0.0
        for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.StaticMeshActor):
            if a and a.get_actor_label() == "Pripyat_City_S12":
                l = a.get_actor_location()
                self.sx, self.sy, self.sz = l.x, l.y, l.z
                break

        full_rmap = {r["label"]: r for bi in self.all_coords.values() for r in bi["actors"]}
        self.bldg_wing_actors = {}
        for bk, bi in self.all_coords.items():
            for wk in bi["wings"]:
                self.bldg_wing_actors[(bk, int(wk))] = {"facades": [], "cores": []}

        self.pool_mun = []
        self.pool_fire = []
        self.pool_shock = []
        self.pool_smoke = []
        self.pool_dust = []
        self.pool_shard = []
        self.flash_light = None

        # Pre-placed BC2 Showcase actors (`BC2_Ruin_*`, `BC2_SeamScar_*`, `BC2_Collar_*`)
        self.bc2_actors = {}
        self.db_collar_idx = 0

        for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.StaticMeshActor):
            if not a:
                continue
            tset = {str(t) for t in a.tags}
            if "VFX60_Munition" in tset:
                self.pool_mun.append(a)
            elif "VFX60_Fireball" in tset:
                self.pool_fire.append(a)
            elif "VFX60_Shock" in tset:
                self.pool_shock.append(a)
            elif "VFX60_Smoke" in tset:
                self.pool_smoke.append(a)
            elif "VFX60_Dust" in tset:
                self.pool_dust.append(a)
            elif "VFX60_Shard" in tset:
                self.pool_shard.append(a)
            elif "BC2ShowcaseActor" in tset:
                for tg in tset:
                    if tg.startswith("BC2_") and tg != "BC2ShowcaseActor":
                        self.bc2_actors[tg[4:]] = a
            else:
                rec = _match_actor_rec(a, full_rmap)
                if rec:
                    key = (rec["building"], int(rec["wing"]))
                    if key in self.bldg_wing_actors:
                        bucket = "facades" if rec["tier"] == "facade" else "cores"
                        self.bldg_wing_actors[key][bucket].append((a, rec))

        for pl in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.PointLight):
            if pl and "VFX60_Flash" in {str(t) for t in pl.tags}:
                self.flash_light = pl
                break

        self.c_mun = 0
        self.c_fire = 0
        self.c_shock = 0
        self.c_smoke = 0
        self.c_dust = 0
        self.c_shard = 0
        self.frame_idx = 0

        # Preload BC2 SubUV Fluid-Sim Flipbook Material Instances!
        self.mi_fire = [unreal.load_asset(f"/Game/Pripyat2009/BC2Showcase/MI_BC2_Fireball_F{i:02d}") for i in range(12)]
        self.mi_smoke = [unreal.load_asset(f"/Game/Pripyat2009/BC2Showcase/MI_BC2_Smoke_F{i:02d}") for i in range(16)]
        self.mi_dust = [unreal.load_asset(f"/Game/Pripyat2009/BC2Showcase/MI_BC2_Dust_F{i:02d}") for i in range(8)]
        self.mi_shock = [unreal.load_asset(f"/Game/Pripyat2009/VFXKit/MI_Shock_Stage{i}") for i in range(3)]
        self.p_exp_subuv = unreal.load_asset("/Game/StarterContent/Particles/P_Explosion")

        # Preload P9_88 BC2 Breach Meshes (works for `res_29` and any P9_88 9-story house!)
        self.bc2_breach_meshes = {}
        for wn in (1, 2):
            for sd in ("Front", "Back"):
                for ti in (1, 2, 3):
                    k_orig = f"P9_88_W{wn}_Apt_{sd}_T{ti}"
                    sm_b = unreal.load_asset(f"/Game/Pripyat2009/BC2Showcase/SM_BC2_{k_orig}_Breach")
                    sm_o = unreal.load_asset(f"/Game/Pripyat2009/Residential/{k_orig}")
                    if sm_b and sm_o:
                        self.bc2_breach_meshes[k_orig] = (sm_b, sm_o)

        # DICE HDR Audio SoundWaves
        self.snd_bc2_groan = unreal.load_asset("/Game/Pripyat2009/Audio/SFX_BC2_PreCollapse_Groan")
        self.snd_bc2_collapse = unreal.load_asset("/Game/Pripyat2009/Audio/SFX_BC2_Heavy_Collapse")
        self.snd_bc2_breach = unreal.load_asset("/Game/Pripyat2009/Audio/SFX_BC2_Breach_Punch")
        self.snd_exp1 = unreal.load_asset("/Game/StarterContent/Audio/Explosion01")
        self.snd_exp2 = unreal.load_asset("/Game/StarterContent/Audio/Explosion02")
        self.snd_col_map = {
            "school":   (unreal.load_asset("/Game/Pripyat2009/Audio/SFX_School_Collapse_Full"),   unreal.load_asset("/Game/Pripyat2009/Audio/SFX_School_Breach_Hit")),
            "detsad":   (unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Detsad_Collapse_Full"),   unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Detsad_Breach_Hit")),
            "hall":     (self.snd_bc2_collapse or unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Hall_Collapse_Full"), self.snd_bc2_breach or unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Hall_Breach_Hit")),
            "hospital": (unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Hospital_Collapse_Full"), unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Hospital_Breach_Hit")),
            "shop":     (unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Shop_Collapse_Full"),     unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Shop_Breach_Hit")),
            "panelka":  (self.snd_bc2_collapse or unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Panelka_Collapse_Full"), self.snd_bc2_breach or unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Panelka_Breach_Hit")),
            "tower16":  (self.snd_bc2_collapse or unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Tower16_Collapse_Full"), self.snd_bc2_breach or unreal.load_asset("/Game/Pripyat2009/Audio/SFX_Tower16_Breach_Hit")),
        }

        self.bldg_state = {
            bk: {"collapsed_wings": set(), "breached_wing": None, "breached_labels": set(), "swapped_breach_actors": []}
            for bk in self.all_coords
        }
        self.last_res_breached = None
        self.sandbox_p6_mode = False

        self.active_munitions = []
        self.active_fireballs = []
        self.active_shocks = []
        self.active_smokes = []
        self.active_shards = []
        self.active_collapses = []
        self.active_breaches = []
        self.scheduled_plumes = []
        self.scheduled_shakes = []   # Speed-of-sound (340 m/s) delayed CameraShake waves!
        self.shake_t = 0.0
        self.shake_dur = 0.0
        self.shake_amp = 0.0
        self.prev_shake_dp = 0.0
        self.prev_shake_dy = 0.0
        self.prev_shake_dr = 0.0

        self.flash_timer = 0.0
        self.subuv_budget_timer = 0.0
        self.subuv_count_window = 0
        self.sound_count_window = 0
        self.lightweight_vfx_mode = False
        self.strip_bldg_collision = False
        self.rng = random.Random(2026)

        self.wind_vx = 2350.0   # +23.5 m/s East
        self.wind_vy = -1750.0  # +17.5 m/s North in UE4

    def _alloc(self, pool, attr_name):
        if not pool:
            return None
        idx = getattr(self, attr_name) % len(pool)
        setattr(self, attr_name, idx + 1)
        return pool[idx]

    def _hide(self, act):
        if act:
            act.set_actor_hidden_in_game(True)
            if act.static_mesh_component:
                act.static_mesh_component.set_visibility(False, True)

    def _show(self, act):
        if act:
            act.set_actor_hidden_in_game(False)
            if act.static_mesh_component:
                act.static_mesh_component.set_visibility(True, True)

    def _face_camera_rot(self, x, y, z, cam_l, spin_deg):
        dx = cam_l.x - x
        dy = cam_l.y - y
        dz = cam_l.z - z
        yaw = math.degrees(math.atan2(dy, dx))
        pitch = math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy))))
        return unreal.Rotator(roll=spin_deg, pitch=pitch, yaw=yaw)

    def _schedule_camera_shake(self, hx, hy, hz, cam_l, strength=1.0):
        dist_m = math.sqrt((cam_l.x - hx) ** 2 + (cam_l.y - hy) ** 2 + (cam_l.z - hz) ** 2) / 100.0
        if dist_m > 260.0:
            return
        delay_s = min(0.65, dist_m / 340.0)
        atten = max(0.12, 1.0 - dist_m / 260.0)
        self.scheduled_shakes.append({"delay": delay_s, "amp": 1.35 * strength * atten, "dur": 0.52})

    def _play_hdr_sound(self, snd, loc_v, base_vol, pitch, is_mass):
        """HDR Audio gain limiter: prevents UE4 master mixer clipping even on 100 simultaneous strikes!"""
        if not snd:
            return
        max_voices = 5 if is_mass else 8
        if self.sound_count_window >= max_voices:
            return
        self.sound_count_window += 1
        vol = base_vol * (0.34 if is_mass else (0.78 / (1.0 + 0.16 * (self.sound_count_window - 1))))
        unreal.GameplayStatics.play_sound_at_location(self.w_sim, snd, loc_v, unreal.Rotator(roll=0, pitch=0, yaw=0), vol, pitch)

    def spawn_detonation_vfx(self, hit_xyz, ground_z, scale_mul=1.0, emit_rising_plume=True, audio_pair=None, is_collapse=False):
        hx, hy, hz = hit_xyz
        cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        cam_dist = math.hypot(cam_l.x - hx, cam_l.y - hy)
        is_mass = (len(self.active_collapses) + len(self.active_munitions)) > 14

        if not is_mass:
            self._schedule_camera_shake(hx, hy, hz, cam_l, strength=(1.25 if is_collapse else 0.75))

        # 1) Fluid-Simulation HDR Fireball Flipbook Billboard (`T_Explosion_SubUV` 6x6!)
        slot_f = self.c_fire
        fb = self._alloc(self.pool_fire, "c_fire")
        if fb:
            self.active_fireballs = [p for p in self.active_fireballs if p["act"] != fb]
            self._show(fb)
            if self.mi_fire[0]:
                fb.static_mesh_component.set_material(0, self.mi_fire[0])
            spin0 = self.rng.uniform(0.0, 360.0)
            sc0 = 4.2 * scale_mul
            fb.set_actor_location_and_rotation(unreal.Vector(hx, hy, hz), self._face_camera_rot(hx, hy, hz, cam_l, spin0), False, True)
            fb.static_mesh_component.set_world_scale3d(unreal.Vector(1.0, sc0, sc0))
            self.active_fireballs.append({
                "act": fb, "slot": slot_f, "x": hx, "y": hy, "z": hz,
                "t": 0.0, "dur": 0.66 * (0.85 + 0.25 * scale_mul),
                "sc0": sc0, "sc1": 12.5 * scale_mul, "spin": spin0, "stage": 0,
            })

        # 2) Supersonic Condensation Shockwave Ring
        slot_s = self.c_shock
        shk = self._alloc(self.pool_shock, "c_shock")
        if shk:
            self.active_shocks = [s for s in self.active_shocks if s["act"] != shk]
            self._show(shk)
            if self.mi_shock[0]:
                shk.static_mesh_component.set_material(0, self.mi_shock[0])
            sz_k = max(ground_z + 35.0, hz - 80.0)
            shk.set_actor_location_and_rotation(unreal.Vector(hx, hy, sz_k), unreal.Rotator(roll=0, pitch=0, yaw=0), False, True)
            self.active_shocks.append({
                "act": shk, "slot": slot_s, "x": hx, "y": hy, "z": sz_k,
                "t": 0.0, "dur": 0.38, "max_sc": 15.5 * scale_mul, "stage": 0,
            })

        # 3) Budgeted One-Shot Cascade `P_Explosion` + Shadowless PointLight Flash
        if self.subuv_count_window < (8 if is_mass else 12) and cam_dist < 32000.0:
            self.subuv_count_window += 1
            if (not self.lightweight_vfx_mode) and self.p_exp_subuv:
                sc_p = 3.6 * scale_mul
                unreal.GameplayStatics.spawn_emitter_at_location(
                    self.w_sim, self.p_exp_subuv, unreal.Vector(hx, hy, hz),
                    unreal.Rotator(roll=0, pitch=0, yaw=0), unreal.Vector(sc_p, sc_p, sc_p), True
                )
            if cam_dist < 18000.0 and self.flash_light:
                self.flash_light.set_actor_hidden_in_game(False)
                self.flash_light.set_actor_location(unreal.Vector(hx, hy, hz + 220.0), False, True)
                self.flash_light.point_light_component.set_intensity(38000.0 * scale_mul)
                self.flash_timer = 0.18

        # 4) HDR Audio Limiter (clean punchy bass & masonry crunch, ZERO clipping!)
        if cam_dist < 44000.0:
            hv = unreal.Vector(hx, hy, hz)
            if audio_pair:
                s_col, s_hit = audio_pair
                s_pick = s_col if is_collapse else s_hit
                self._play_hdr_sound(s_pick, hv, 1.15 if is_collapse else 0.95, self.rng.uniform(0.95, 1.04), is_mass)
            elif not is_collapse:
                snd_e = self.snd_exp2 if (self.sound_count_window % 2) else self.snd_exp1
                self._play_hdr_sound(snd_e, hv, 0.78, self.rng.uniform(0.92, 1.06), is_mass)

        # 5) Jagged Voronoi Concrete + Twisted Rebar Ballistic Shards
        n_shards = 2 if is_mass else (12 if not is_collapse else 10)
        for _ in range(n_shards):
            slot_sh = self.c_shard
            sh = self._alloc(self.pool_shard, "c_shard")
            if not sh:
                continue
            self.active_shards = [s for s in self.active_shards if s["act"] != sh]
            self._show(sh)
            ang = self.rng.uniform(0.0, 2.0 * math.pi)
            spd = self.rng.uniform(550.0, 1550.0) * scale_mul
            self.active_shards.append({
                "act": sh, "slot": slot_sh,
                "x": hx + math.cos(ang) * 140.0,
                "y": hy + math.sin(ang) * 140.0,
                "z": max(ground_z + 45.0, hz),
                "vx": math.cos(ang) * spd, "vy": math.sin(ang) * spd,
                "vz": self.rng.uniform(360.0, 1120.0) * scale_mul,
                "z_fl": ground_z + self.rng.uniform(14.0, 34.0),
                "rx": self.rng.uniform(0, 360), "ry": self.rng.uniform(0, 360), "rz": self.rng.uniform(0, 360),
                "vrx": self.rng.uniform(-440, 440), "vry": self.rng.uniform(-440, 440), "vrz": self.rng.uniform(-440, 440),
                "bounces": 0, "age": 0.0,
            })

        # 6) Soft SubUV Concrete Dust Burst (`MI_BC2_Dust_F00..F07`)
        n_dust = 1 if is_mass else 3
        for _ in range(n_dust):
            da = self.rng.uniform(0.0, 2.0 * math.pi)
            self._spawn_smoke_puff(
                x=hx + math.cos(da) * 240.0, y=hy + math.sin(da) * 240.0, z=max(ground_z + 220.0, hz),
                vx=math.cos(da) * 440.0 + self.wind_vx * 0.10,
                vy=math.sin(da) * 440.0 + self.wind_vy * 0.10,
                vz=160.0,
                sc0=5.5 * scale_mul, sc1=14.5 * scale_mul,
                dur=4.6, is_dust=True, cam_l=cam_l,
            )

        # 7) Staggered Soft `T_Smoke_SubUV` Sky-Smoke Column (rises 240m+ & drifts off-map!)
        if emit_rising_plume:
            delays = ([0.15, 1.35] if is_mass else [0.15, 0.85, 1.65, 2.55, 3.55]) if is_collapse else [0.10, 0.90]
            if is_mass and not is_collapse:
                delays = [0.10]
            for idx_p, d_sec in enumerate(delays):
                self.scheduled_plumes.append({
                    "delay": d_sec,
                    "x": hx + self.rng.uniform(-320.0, 320.0),
                    "y": hy + self.rng.uniform(-320.0, 320.0),
                    "z": max(ground_z + 280.0, hz),
                    "sc0": (7.5 + 0.9 * idx_p) * scale_mul,
                    "sc1": (26.0 + 3.2 * idx_p) * scale_mul,
                })

    def _spawn_smoke_puff(self, x, y, z, vx, vy, vz, sc0, sc1, dur, is_dust=False, cam_l=None):
        if is_dust:
            slot_k = self.c_dust
            smk = self._alloc(self.pool_dust, "c_dust")
        else:
            slot_k = self.c_smoke
            smk = self._alloc(self.pool_smoke, "c_smoke")
        if not smk:
            return
        if cam_l is None:
            cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        self.active_smokes = [s for s in self.active_smokes if s["act"] != smk]
        self._show(smk)
        stages = self.mi_dust if is_dust else self.mi_smoke
        if stages[0]:
            smk.static_mesh_component.set_material(0, stages[0])
        spin0 = self.rng.uniform(0.0, 360.0)
        smk.set_actor_location_and_rotation(unreal.Vector(x, y, z), self._face_camera_rot(x, y, z, cam_l, spin0), False, True)
        smk.static_mesh_component.set_world_scale3d(unreal.Vector(1.0, sc0, sc0))
        self.active_smokes.append({
            "act": smk, "slot": slot_k, "x": x, "y": y, "z": z,
            "vx": vx, "vy": vy, "vz": vz,
            "sc0": sc0, "sc1": sc1,
            "t": 0.0, "dur": dur, "is_dust": is_dust,
            "spin": spin0, "vspin": self.rng.uniform(-24.0, 24.0),
            "phase": self.rng.uniform(0.0, 6.28), "stage": 0,
        })

    _TIER_CULL_DIST = {
        "core": 8500.0,
        "roof_foliage": 24000.0,
        "roof_piece": 0.0,
        "facade_lowrise": 0.0,
        "facade": 0.0,
    }

    P6_BUILDING_KEYS = {
        "res_100", "res_93", "res_94", "res_85", "res_76", "res_70", "res_78",
        "res_72", "res_81_w", "res_81_e", "res_95", "res_92_ew", "res_92_ns",
        "himchistka", "gastronom", "svetlyachok", "univermag",
    }

    def _tier_cull_for_building(self, bi, tier, bkey="", sandbox_p6_mode=False):
        is_res = bool(bi.get("is_residential"))
        if sandbox_p6_mode:
            if bkey in self.P6_BUILDING_KEYS:
                if not is_res:
                    return 18000.0 if tier == "roof_foliage" else 1250000.0
                return 6500.0 if tier == "core" else (18000.0 if tier == "roof_foliage" else 1250000.0)
            return 4000.0 if tier in ("core", "roof_foliage") else 36000.0
        if not is_res:
            # Key buildings / landmarks: core, roof_piece & facade are visible roof decks & glass-front walls — NEVER cull!
            return 24000.0 if tier == "roof_foliage" else 0.0
        return self._TIER_CULL_DIST.get(tier, 0.0)

    def apply_defense_city_culling(self, strip_bldg_collision: bool = False, sandbox_p6_mode: bool = False):
        """Reduces GTX 1650 overdraw/shadow load by culling enclosed interiors and far districts cleanly."""
        self.strip_bldg_collision = bool(strip_bldg_collision)
        self.sandbox_p6_mode = bool(sandbox_p6_mode)
        for (bkey, _wn), grp in self.bldg_wing_actors.items():
            bi = self.all_coords.get(bkey, {})
            in_p6 = (not sandbox_p6_mode) or (bkey in self.P6_BUILDING_KEYS)
            for act, rec in grp["facades"] + grp["cores"]:
                smc = act.static_mesh_component if act else None
                if not smc or smc.get_editor_property("mobility") != unreal.ComponentMobility.MOVABLE:
                    continue
                tier = rec.get("tier", "facade")
                if sandbox_p6_mode:
                    if (not in_p6) or (bi.get("is_residential") and tier in ("core", "roof_foliage")):
                        self._hide(act)
                    else:
                        self._show(act)
                smc.set_editor_property("cast_shadow", bool(in_p6 and tier == "facade"))
                smc.set_cull_distance(self._tier_cull_for_building(bi, tier, bkey=bkey, sandbox_p6_mode=sandbox_p6_mode))
                if self.strip_bldg_collision or (sandbox_p6_mode and not in_p6):
                    smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                elif rec.get("ue4_scale") or tier in ("core", "roof_piece"):
                    smc.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
                else:
                    smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)

    def uncull_wing_interiors(self, bkey: str, wn: int, z_lo: float = None, z_hi: float = None):
        """Restores visibility for a wing's struck-floor interior rooms while bounding draw distance."""
        grp = self.bldg_wing_actors.get((bkey, int(wn)))
        if not grp:
            return
        unculled_fac = getattr(self, "_unculled_fac_wings", None)
        if unculled_fac is None:
            unculled_fac = set()
            self._unculled_fac_wings = unculled_fac
        unculled_cores = getattr(self, "_unculled_core_acts", None)
        if unculled_cores is None:
            unculled_cores = set()
            self._unculled_core_acts = unculled_cores
        wk = (bkey, int(wn))
        if wk not in unculled_fac:
            unculled_fac.add(wk)
            if not self.sandbox_p6_mode:
                for act, rec in grp["facades"]:
                    if act and act.static_mesh_component:
                        if rec.get("tier") != "roof_foliage":
                            self._show(act)
                        act.static_mesh_component.set_cull_distance(28000.0)
        for act, rec in grp["cores"]:
            if (not act) or (not act.static_mesh_component):
                continue
            if rec.get("tier") == "roof_foliage":
                continue
            if id(act) in unculled_cores:
                continue
            if z_lo is not None and z_hi is not None:
                cz_r = float(rec.get("ue4_loc_cm", [0.0, 0.0, 0.0])[2]) + self.sz
                if cz_r < (float(z_lo) - 520.0) or cz_r > (float(z_hi) + 520.0):
                    continue
            self._show(act)
            act.static_mesh_component.set_cull_distance(28000.0)
            unculled_cores.add(id(act))

    def _get_bc2_ruin_actor(self, bkey, wn):
        if bkey == "dom_byta":
            return self.bc2_actors.get("Ruin_dom_byta")
        return self.bc2_actors.get(f"Ruin_{bkey}_W{wn}")

    def reset_building_if_done(self, bkey, force: bool = False):
        bi = self.all_coords[bkey]
        nwings = int(bi.get("num_wings", 1))
        bst = self.bldg_state[bkey]
        if (force and (bst["collapsed_wings"] or bst["breached_labels"] or bst["swapped_breach_actors"])) or len(bst["collapsed_wings"]) >= nwings:
            for act_sw, orig_sm in bst["swapped_breach_actors"]:
                if act_sw and act_sw.static_mesh_component and orig_sm:
                    act_sw.static_mesh_component.set_static_mesh(orig_sm)
            bst["swapped_breach_actors"].clear()

            for wn in range(1, nwings + 1):
                if getattr(self, "_unculled_fac_wings", None):
                    self._unculled_fac_wings.discard((bkey, wn))
                ruin_a = self._get_bc2_ruin_actor(bkey, wn)
                if ruin_a:
                    self._hide(ruin_a)
                    ruin_a.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                grp = self.bldg_wing_actors.get((bkey, wn), {"facades": [], "cores": []})
                if getattr(self, "_unculled_core_acts", None):
                    for act_c, _rec_c in grp["cores"]:
                        if act_c:
                            self._unculled_core_acts.discard(id(act_c))
                for act, rec in grp["facades"] + grp["cores"]:
                    tier = rec.get("tier", "facade")
                    in_p6 = (not self.sandbox_p6_mode) or (bkey in self.P6_BUILDING_KEYS)
                    if self.sandbox_p6_mode and ((not in_p6) or (bi.get("is_residential") and tier in ("core", "roof_foliage"))):
                        self._hide(act)
                    else:
                        self._show(act)
                    ox, oy, oz = rec["ue4_loc_cm"]
                    rr, rp, ry = rec.get("ue4_rot_deg", [0.0, 0.0, 0.0])
                    act.set_actor_location_and_rotation(
                        unreal.Vector(ox + self.sx, oy + self.sy, oz + self.sz),
                        unreal.Rotator(roll=rr, pitch=rp, yaw=ry),
                        False, True,
                    )
                    if act.static_mesh_component:
                        act.static_mesh_component.set_editor_property("cast_shadow", bool(in_p6 and tier == "facade"))
                        if self.lightweight_vfx_mode:
                            act.static_mesh_component.set_cull_distance(
                                self._tier_cull_for_building(bi, tier, bkey=bkey, sandbox_p6_mode=self.sandbox_p6_mode)
                            )
                            if self.strip_bldg_collision or (self.sandbox_p6_mode and not in_p6):
                                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                            elif rec.get("ue4_scale") or tier in ("core", "roof_piece"):
                                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
                        else:
                            act.static_mesh_component.set_cull_distance(0.0)
                            if bi.get("is_residential"):
                                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
            scar_a = self.bc2_actors.get(f"SeamScar_{bkey}")
            if scar_a:
                self._hide(scar_a)
            if bkey == "dom_byta":
                for k in range(3):
                    ca = self.bc2_actors.get(f"Collar_dom_byta_{k}")
                    if ca:
                        self._hide(ca)
            bst["collapsed_wings"].clear()
            bst["breached_wing"] = None
            bst["breached_labels"].clear()

    def breach_facade_at_point(self, bkey: str, hit_xyz, max_panels: int = 1) -> int:
        """Applies immediate physical BC2 breach/swap on the facade closest to a live drone/cannon hit."""
        if bkey not in self.all_coords:
            return 0
        bi = self.all_coords[bkey]
        nwings = int(bi.get("num_wings", 1))
        bst = self.bldg_state[bkey]
        intact_wings = [w for w in range(1, nwings + 1) if w not in bst["collapsed_wings"]]
        if not intact_wings:
            return 0
        hx, hy, hz = hit_xyz
        wn = min(
            intact_wings,
            key=lambda w: math.hypot(
                bi["wings"][str(w)]["wing_center_ue4_cm"][0] + self.sx - hx,
                bi["wings"][str(w)]["wing_center_ue4_cm"][1] + self.sy - hy,
            ),
        )
        self.uncull_wing_interiors(bkey, wn)
        bst["breached_wing"] = wn
        if bi.get("is_residential"):
            self.last_res_breached = bkey

        grp = self.bldg_wing_actors.get((bkey, wn), {"facades": [], "cores": []})
        cands = [
            (a, r) for a, r in grp["facades"]
            if r["label"] not in bst["breached_labels"] and (r["label"] + "__swapped") not in bst["breached_labels"]
        ]
        if not cands:
            return wn

        wc = bi["wings"][str(wn)]["wing_center_ue4_cm"]
        wcx, wcy, wgz = wc[0] + self.sx, wc[1] + self.sy, wc[2] + self.sz
        cands.sort(key=lambda ar: (
            (ar[1]["ue4_loc_cm"][0] + self.sx - hx) ** 2
            + (ar[1]["ue4_loc_cm"][1] + self.sy - hy) ** 2
            + (ar[1]["ue4_loc_cm"][2] + self.sz - hz) ** 2
        ))

        for ba, br in cands[:max(1, int(max_panels))]:
            smc_b = ba.static_mesh_component
            sm_nm = smc_b.static_mesh.get_name() if (smc_b and smc_b.static_mesh) else ""
            if sm_nm in self.bc2_breach_meshes:
                sm_breach, sm_orig = self.bc2_breach_meshes[sm_nm]
                smc_b.set_static_mesh(sm_breach)
                bst["swapped_breach_actors"].append((ba, sm_orig))
                bst["breached_labels"].add(br["label"] + "__swapped")
            else:
                bst["breached_labels"].add(br["label"])
                if smc_b:
                    smc_b.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                    smc_b.set_editor_property("cast_shadow", False)
                ox = br["ue4_loc_cm"][0] + self.sx
                oy = br["ue4_loc_cm"][1] + self.sy
                oz = br["ue4_loc_cm"][2] + self.sz
                dx, dy = ox - wcx, oy - wcy
                dl = max(1.0, math.hypot(dx, dy))
                if bkey == "dom_byta":
                    col_a = self.bc2_actors.get(f"Collar_dom_byta_{self.db_collar_idx % 3}")
                    self.db_collar_idx += 1
                    if col_a:
                        yaw_c = math.degrees(math.atan2(dy, dx)) - 90.0
                        col_a.set_actor_location_and_rotation(unreal.Vector(ox, oy, oz), unreal.Rotator(roll=0.0, pitch=0.0, yaw=yaw_c), False, True)
                        self._show(col_a)
                self.active_breaches.append({
                    "act": ba, "ox": ox, "oy": oy, "oz": oz,
                    "base_yaw": br.get("ue4_rot_deg", [0.0, 0.0, 0.0])[2],
                    "vx": (dx / dl) * self.rng.uniform(420.0, 720.0),
                    "vy": (dy / dl) * self.rng.uniform(420.0, 720.0),
                    "vz": self.rng.uniform(160.0, 340.0),
                    "z_fl": wgz + self.rng.uniform(28.0, 75.0),
                    "vr": self.rng.uniform(-24, 24), "vp": self.rng.uniform(-75, -45), "vyw": self.rng.uniform(-35, 35),
                    "t": 0.0,
                })
        return wn

    def collapse_wing_now(self, bkey: str, wn: int):
        """Triggers full 3-stage wing collapse immediately once structural HP reaches 0."""
        if bkey not in self.all_coords:
            return
        bi = self.all_coords[bkey]
        if int(wn) in self.bldg_state[bkey]["collapsed_wings"]:
            return
        wc = bi["wings"][str(wn)]["wing_center_ue4_cm"]
        aud_pair = self.snd_col_map.get(bi.get("audio_profile", "shop"), self.snd_col_map["shop"])
        self._start_wing_collapse(bkey, int(wn), wc[0] + self.sx, wc[1] + self.sy, wc[2] + self.sz, aud_pair)

    def pick_wing(self, bkey, mode, req_wing):
        bi = self.all_coords[bkey]
        nwings = int(bi.get("num_wings", 1))
        bst = self.bldg_state[bkey]
        if nwings == 1:
            return 1
        if req_wing in (1, 2):
            return req_wing
        if mode == "artillery" and bst["breached_wing"] in (1, 2) and bst["breached_wing"] not in bst["collapsed_wings"]:
            return bst["breached_wing"]
        if len(bst["collapsed_wings"]) == 1:
            return (set([1, 2]) - bst["collapsed_wings"]).pop()
        cam_l, cam_r = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        yr, pr = math.radians(cam_r.yaw), math.radians(cam_r.pitch)
        fx, fy, fz = math.cos(yr) * math.cos(pr), math.sin(yr) * math.cos(pr), math.sin(pr)
        scores = {}
        for wn in (1, 2):
            wc = bi["wings"][str(wn)]["wing_center_ue4_cm"]
            wx, wy, wz = wc[0] + self.sx, wc[1] + self.sy, wc[2] + self.sz
            vx, vy, vz = wx - cam_l.x, wy - cam_l.y, (wz + 800.0) - cam_l.z
            tp = max(0.0, vx * fx + vy * fy + vz * fz)
            px, py, pz = vx - fx * tp, vy - fy * tp, vz - fz * tp
            scores[wn] = math.sqrt(px * px + py * py + pz * pz) + 0.18 * math.hypot(vx, vy)
        return 1 if scores[1] <= scores[2] else 2

    def enqueue_strike(self, bkey, mode="artillery", req_wing=0, delay_s=0.0, auto_reset_done=True):
        if bkey not in self.all_coords:
            return
        if auto_reset_done:
            self.reset_building_if_done(bkey)

        bi = self.all_coords[bkey]
        wn = self.pick_wing(bkey, mode, req_wing)
        self.uncull_wing_interiors(bkey, wn)
        bst = self.bldg_state[bkey]
        wc = bi["wings"][str(wn)]["wing_center_ue4_cm"]
        wcx, wcy, wgz = wc[0] + self.sx, wc[1] + self.sy, wc[2] + self.sz
        grp = self.bldg_wing_actors.get((bkey, wn), {"facades": [], "cores": []})
        aud_pair = self.snd_col_map.get(bi.get("audio_profile", "shop"), self.snd_col_map["shop"])

        cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        vx, vy = cam_l.x - wcx, cam_l.y - wcy
        vlen = max(1.0, math.hypot(vx, vy))
        ux, uy = vx / vlen, vy / vlen
        px, py = -uy, ux

        if mode == "drone":
            bst["breached_wing"] = wn
            if bi.get("is_residential"):
                self.last_res_breached = bkey
            cands = [(a, r) for a, r in grp["facades"] if r["label"] not in bst["breached_labels"]] or grp["facades"]
            if not cands:
                return
            # Prefer mid-floor (floor 2 / tier 2) facing the camera for maximum visual impact!
            best_a, best_r = max(
                cands,
                key=lambda ar: ((ar[1]["ue4_loc_cm"][0] + self.sx - wcx) * ux + (ar[1]["ue4_loc_cm"][1] + self.sy - wcy) * uy)
                - 0.30 * abs((ar[1]["ue4_loc_cm"][0] + self.sx - wcx) * px + (ar[1]["ue4_loc_cm"][1] + self.sy - wcy) * py)
                + (450.0 if int(ar[1].get("floor", 1)) in (2, 3) else 0.0),
            )
            hx = best_r["ue4_loc_cm"][0] + self.sx
            hy = best_r["ue4_loc_cm"][1] + self.sy
            hz = best_r["ue4_loc_cm"][2] + self.sz

            # If this is a P9_88 residential panel (`res_29`, etc.), aim right at the 2-bay BC2 blast crater!
            sm_cur = best_a.static_mesh_component.static_mesh if best_a.static_mesh_component else None
            sm_nm = sm_cur.get_name() if sm_cur else ""
            if sm_nm in self.bc2_breach_meshes:
                # Crater is centered ~9m toward wing outer half along building X
                yaw_r = math.radians(float(bi.get("yaw_ue4_deg", 0.0)))
                off_x = -820.0 if wn == 1 else -820.0
                hx += math.cos(yaw_r) * off_x
                hy += math.sin(yaw_r) * off_x

            sx0 = hx + ux * min(5800.0, max(3000.0, vlen * 0.78)) - px * 650.0
            sy0 = hy + uy * min(5800.0, max(3000.0, vlen * 0.78)) - py * 650.0
            sz0 = max(hz + 1400.0, wgz + 2400.0)

            target_breach = [(best_a, best_r)]
            if not bi.get("is_residential") and bkey != "dom_byta":
                for a2, r2 in grp["facades"]:
                    if a2 != best_a:
                        d = math.hypot((r2["ue4_loc_cm"][0] + self.sx) - hx, (r2["ue4_loc_cm"][1] + self.sy) - hy)
                        if d < 1500.0 and len(target_breach) < 3:
                            target_breach.append((a2, r2))

            mun = self._alloc(self.pool_mun, "c_mun")
            self.active_munitions = [m for m in self.active_munitions if m["act"] != mun]
            self.active_munitions.append({
                "act": mun, "delay": delay_s, "t": 0.0, "dur": 1.25, "is_drone": True,
                "s": (sx0, sy0, sz0), "e": (hx, hy, hz), "wgz": wgz,
                "bkey": bkey, "wing": wn, "breach_list": target_breach,
                "collapse_after": False, "aud_pair": aud_pair,
            })
        else:
            top_z = max((r["ue4_loc_cm"][2] + self.sz for _, r in grp["cores"]), default=(wgz + 1400.0))
            trajs = [
                ((wcx + ux * 2200 - px * 1700, wcy + uy * 2200 - py * 1700, top_z + 5200), (wcx + ux * 450 - px * 350, wcy + uy * 450 - py * 350, top_z), 0.00, False),
                ((wcx + ux * 2400 + px * 1600, wcy + uy * 2400 + py * 1600, top_z + 5000), (wcx + ux * 850 + px * 550, wcy + uy * 850 + py * 550, wgz + 650), 0.24, False),
                ((wcx + ux * 2000 - px * 1200, wcy + uy * 2000 - py * 1200, top_z + 5100), (wcx + ux * 750 - px * 450, wcy + uy * 750 - py * 450, wgz + 550), 0.48, True),
            ]
            for s_pt, e_pt, dt_sh, triggers_col in trajs:
                mun = self._alloc(self.pool_mun, "c_mun")
                self.active_munitions = [m for m in self.active_munitions if m["act"] != mun]
                self.active_munitions.append({
                    "act": mun, "delay": delay_s + dt_sh, "t": 0.0, "dur": 0.68, "is_drone": False,
                    "s": s_pt, "e": e_pt, "wgz": wgz,
                    "bkey": bkey, "wing": wn, "breach_list": [],
                    "collapse_after": triggers_col, "aud_pair": aud_pair,
                })

    def _start_wing_collapse(self, bkey, wn, wcx, wcy, wgz, aud_pair):
        bst = self.bldg_state[bkey]
        if wn in bst["collapsed_wings"]:
            return
        bst["collapsed_wings"].add(wn)
        self.uncull_wing_interiors(bkey, wn)
        bi = self.all_coords[bkey]
        grp = self.bldg_wing_actors.get((bkey, wn), {"facades": [], "cores": []})
        ruin_actor = self._get_bc2_ruin_actor(bkey, wn)
        has_bc2_ruin = (ruin_actor is not None)
        is_mass = (len(self.active_collapses) + len(self.active_munitions)) > 14

        cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        # Lean direction toward camera / street so the user sees the dramatic Bad Company 2 tilt!
        ldx, ldy = cam_l.x - wcx, cam_l.y - wcy
        ldl = max(1.0, math.hypot(ldx, ldy))
        lean_ux, lean_uy = ldx / ldl, ldy / ldl
        # Convert world lean direction into pitch/roll tilt vector
        lean_yaw = math.degrees(math.atan2(lean_uy, lean_ux))

        # Play iconic 1.05-second Bad Company 2 Pre-Collapse Concrete Groan!
        groan_dur = 0.25 if is_mass else (1.05 if has_bc2_ruin else 0.45)
        if not is_mass and self.snd_bc2_groan:
            self._play_hdr_sound(self.snd_bc2_groan, unreal.Vector(wcx, wcy, wgz + 500.0), 1.15, self.rng.uniform(0.95, 1.04), False)
            # Ground-floor pressurized window dust blowouts right as columns crack!
            for k_w in range(5):
                ang_w = (2.0 * math.pi * k_w) / 5.0 + self.rng.uniform(-0.25, 0.25)
                self._spawn_smoke_puff(
                    wcx + math.cos(ang_w) * 950.0, wcy + math.sin(ang_w) * 950.0, wgz + 240.0,
                    math.cos(ang_w) * 680.0, math.sin(ang_w) * 680.0, 120.0,
                    sc0=4.8, sc1=13.5, dur=4.2, is_dust=True, cam_l=cam_l,
                )

        pieces = []
        for idx_pc, (act, rec) in enumerate(grp["facades"] + grp["cores"]):
            # Never sink Dom Byta's subterranean basement floor (`DB_Core_F1_*`) if not using RuinPile
            if rec["label"] in bst["breached_labels"]:
                continue
            if not self.lightweight_vfx_mode and act.static_mesh_component:
                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                act.static_mesh_component.set_editor_property("cast_shadow", False)
            ox = rec["ue4_loc_cm"][0] + self.sx
            oy = rec["ue4_loc_cm"][1] + self.sy
            oz = rec["ue4_loc_cm"][2] + self.sz
            rr0, rp0, base_yaw = rec.get("ue4_rot_deg", [0.0, 0.0, 0.0])
            fl = int(rec.get("floor", 1))
            tier = rec["tier"]
            rng_c = random.Random(hash(rec["label"]) & 0xFFFFFFFF)

            dx, dy = ox - wcx, oy - wcy
            dl = max(1.0, math.hypot(dx, dy))
            nx, ny = dx / dl, dy / dl

            if has_bc2_ruin:
                # Cohesive Frostbite Destruction 2.0 leaning pancake collapse (`11..15 deg` list, sinks smoothly into dust & RuinPile!)
                delay = groan_dur + (fl - 1) * 0.09 + rng_c.uniform(0.0, 0.06)
                vx = lean_ux * (140.0 + fl * 42.0) + nx * rng_c.uniform(45.0, 135.0)
                vy = lean_uy * (140.0 + fl * 42.0) + ny * rng_c.uniform(45.0, 135.0)
                z_end = wgz - 320.0  # Sinks smoothly inside the sculpted RuinPile & dust shroud before hiding at t_swap!
                rel_a = math.radians(lean_yaw - base_yaw)
                tr = math.sin(rel_a) * (12.5 + rng_c.uniform(-3.0, 3.0))
                tp = -math.cos(rel_a) * (12.5 + rng_c.uniform(-3.0, 3.0))
                ty = rng_c.uniform(-9.0, 9.0)
                t_fall = 1.85 + fl * 0.08
            else:
                # Flatter, natural concrete slab stacking (`+-14..28 deg`, NO spiky +-82 deg boxes!)
                delay = groan_dur + (fl - 1) * 0.09 + rng_c.uniform(0.0, 0.07)
                if tier == "facade":
                    vx = nx * rng_c.uniform(180.0, 420.0)
                    vy = ny * rng_c.uniform(180.0, 420.0)
                    z_end = wgz + rng_c.uniform(35.0, 125.0)
                    tr, tp, ty = rng_c.uniform(-26, 26), rng_c.uniform(-26, 26), rng_c.uniform(-32, 32)
                elif tier in ("roof_foliage", "roof_piece"):
                    vx = nx * rng_c.uniform(70.0, 180.0)
                    vy = ny * rng_c.uniform(70.0, 180.0)
                    z_end = wgz + rng_c.uniform(140.0, 245.0)
                    tr, tp, ty = rng_c.uniform(-18, 18), rng_c.uniform(-20, 20), rng_c.uniform(-22, 22)
                else:
                    vx = nx * (55.0 + fl * 22.0) + lean_ux * 85.0
                    vy = ny * (55.0 + fl * 22.0) + lean_uy * 85.0
                    z_end = wgz + 48.0 + (fl - 1) * 48.0 + rng_c.uniform(-14.0, 28.0)
                    tr, tp, ty = rng_c.uniform(-16, 16), rng_c.uniform(-18, 18), rng_c.uniform(-18, 18)
                drop_h = max(40.0, oz - z_end)
                t_fall = max(0.85, math.sqrt(2.0 * drop_h / 720.0))

            pieces.append({
                "act": act, "slot": idx_pc, "ox": ox, "oy": oy, "oz": oz,
                "rr0": rr0, "rp0": rp0, "base_yaw": base_yaw,
                "vx": vx, "vy": vy, "z_end": z_end, "delay": delay, "t_fall": t_fall,
                "tr": tr, "tp": tp, "ty": ty, "settled": False, "is_facade": (tier == "facade"),
            })

        self.active_collapses.append({
            "bkey": bkey, "wn": wn, "nwings": int(bi.get("num_wings", 1)),
            "t": 0.0, "groan_dur": groan_dur,
            "wcx": wcx, "wcy": wcy, "wgz": wgz,
            "pieces": pieces, "aud_pair": aud_pair,
            "collapse_vfx_fired": False, "dust_curtain_fired": False,
            "has_bc2_ruin": has_bc2_ruin, "ruin_actor": ruin_actor, "ruin_swapped": False,
            "shadow_off_idx": 0,
        })

    def is_busy_striking(self):
        return bool(self.active_munitions or self.active_collapses or self.active_breaches)

    def tick(self, dt):
        dt = min(0.05, max(0.001, float(dt)))
        self.frame_idx += 1
        fidx = self.frame_idx

        self.subuv_budget_timer += dt
        if self.subuv_budget_timer >= 0.45:
            self.subuv_budget_timer = 0.0
            self.subuv_count_window = 0
            self.sound_count_window = 0

        cam_l, cam_r = unreal.EditorLevelLibrary.get_level_viewport_camera_info()

        # 0) Speed-of-Sound Acoustic Shockwave CameraShake (additive delta so WASD+RMB mouse look stays 100% free!)
        rem_sh_q = []
        for sq in self.scheduled_shakes:
            sq["delay"] -= dt
            if sq["delay"] <= 0.0:
                self.shake_amp = min(2.4, max(self.shake_amp, sq["amp"]))
                self.shake_dur = max(self.shake_dur, sq["dur"])
                self.shake_t = 0.0
            else:
                rem_sh_q.append(sq)
        self.scheduled_shakes = rem_sh_q

        if self.shake_dur > 0.0:
            base_p = cam_r.pitch - self.prev_shake_dp
            base_y = cam_r.yaw - self.prev_shake_dy
            base_r = cam_r.roll - self.prev_shake_dr
            self.shake_t += dt
            if self.shake_t >= self.shake_dur:
                self.shake_dur = 0.0
                self.shake_amp = 0.0
                self.prev_shake_dp = self.prev_shake_dy = self.prev_shake_dr = 0.0
                unreal.EditorLevelLibrary.set_level_viewport_camera_info(cam_l, unreal.Rotator(roll=0.0, pitch=base_p, yaw=base_y))
            else:
                env = ((1.0 - self.shake_t / self.shake_dur) ** 2.0) * self.shake_amp
                dp = math.sin(self.shake_t * 46.0) * env
                dy = math.cos(self.shake_t * 39.0) * env * 0.65
                dr = math.sin(self.shake_t * 53.0) * env * 0.55
                self.prev_shake_dp, self.prev_shake_dy, self.prev_shake_dr = dp, dy, dr
                cam_r = unreal.Rotator(roll=base_r + dr, pitch=base_p + dp, yaw=base_y + dy)
                unreal.EditorLevelLibrary.set_level_viewport_camera_info(cam_l, cam_r)

        # 0b) Flash PointLight decay
        if self.flash_timer > 0.0 and self.flash_light:
            self.flash_timer -= dt
            if self.flash_timer <= 0.0:
                self.flash_light.point_light_component.set_intensity(0.0)
                self.flash_light.set_actor_hidden_in_game(True)
            else:
                self.flash_light.point_light_component.set_intensity(38000.0 * (self.flash_timer / 0.18))

        # 1) Munitions (FPV Drones & Artillery Shells)
        m_stride = 2 if len(self.active_munitions) > 35 else 1
        rem_mun = []
        for idx_m, m in enumerate(self.active_munitions):
            if m["delay"] > 0.0:
                m["delay"] -= dt
                rem_mun.append(m)
                continue
            just_started = (m["t"] == 0.0)
            if just_started and m["act"]:
                self._show(m["act"])
            m["t"] += dt
            alpha = min(1.0, m["t"] / m["dur"])

            if m["act"] and alpha < 1.0 and (just_started or m_stride == 1 or (idx_m + fidx) % m_stride == 0):
                sx0, sy0, sz0 = m["s"]
                ex0, ey0, ez0 = m["e"]
                cx = sx0 + (ex0 - sx0) * alpha
                cy = sy0 + (ey0 - sy0) * alpha
                cz = sz0 + (ez0 - sz0) * alpha + (math.sin(alpha * math.pi) * 220.0 if m["is_drone"] else 0.0)
                ddx, ddy, ddz = ex0 - sx0, ey0 - sy0, ez0 - sz0
                yaw = math.degrees(math.atan2(ddy, ddx))
                pitch = math.degrees(math.atan2(ddz, math.hypot(ddx, ddy))) - 90.0
                m["act"].set_actor_location_and_rotation(unreal.Vector(cx, cy, cz), unreal.Rotator(roll=0.0, pitch=pitch, yaw=yaw), False, True)

            if alpha >= 1.0:
                ex0, ey0, ez0 = m["e"]
                self._hide(m["act"])
                if m["is_drone"]:
                    bst = self.bldg_state[m["bkey"]]
                    wc = self.all_coords[m["bkey"]]["wings"][str(m["wing"])]["wing_center_ue4_cm"]
                    wcx, wcy = wc[0] + self.sx, wc[1] + self.sy
                    for ba, br in m["breach_list"]:
                        smc_b = ba.static_mesh_component
                        sm_nm = smc_b.static_mesh.get_name() if (smc_b and smc_b.static_mesh) else ""
                        if sm_nm in self.bc2_breach_meshes:
                            # BAD COMPANY 2 JAGGED REBAR CRATER SWAP IN-PLACE!
                            sm_breach, sm_orig = self.bc2_breach_meshes[sm_nm]
                            smc_b.set_static_mesh(sm_breach)
                            bst["swapped_breach_actors"].append((ba, sm_orig))
                            bst["breached_labels"].add(br["label"] + "__swapped")
                        else:
                            bst["breached_labels"].add(br["label"])
                            if smc_b:
                                smc_b.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                                smc_b.set_editor_property("cast_shadow", False)
                            ox, oy, oz = br["ue4_loc_cm"][0] + self.sx, br["ue4_loc_cm"][1] + self.sy, br["ue4_loc_cm"][2] + self.sz
                            dx, dy = ox - wcx, oy - wcy
                            dl = max(1.0, math.hypot(dx, dy))
                            # If Dom Byta, snap a 3D Jagged Rebar Breach Collar right onto the blown-out bay!
                            if m["bkey"] == "dom_byta":
                                col_a = self.bc2_actors.get(f"Collar_dom_byta_{self.db_collar_idx % 3}")
                                self.db_collar_idx += 1
                                if col_a:
                                    yaw_c = math.degrees(math.atan2(dy, dx)) - 90.0
                                    col_a.set_actor_location_and_rotation(unreal.Vector(ox, oy, oz), unreal.Rotator(roll=0.0, pitch=0.0, yaw=yaw_c), False, True)
                                    self._show(col_a)
                            self.active_breaches.append({
                                "act": ba, "ox": ox, "oy": oy, "oz": oz,
                                "base_yaw": br.get("ue4_rot_deg", [0.0, 0.0, 0.0])[2],
                                "vx": (dx / dl) * self.rng.uniform(420.0, 720.0),
                                "vy": (dy / dl) * self.rng.uniform(420.0, 720.0),
                                "vz": self.rng.uniform(160.0, 340.0),
                                "z_fl": m["wgz"] + self.rng.uniform(28.0, 75.0),
                                "vr": self.rng.uniform(-24, 24), "vp": self.rng.uniform(-75, -45), "vyw": self.rng.uniform(-35, 35),
                                "t": 0.0,
                            })
                    self.spawn_detonation_vfx((ex0, ey0, ez0), m["wgz"], scale_mul=1.05, emit_rising_plume=True, audio_pair=m["aud_pair"], is_collapse=False)
                else:
                    self.spawn_detonation_vfx((ex0, ey0, ez0), m["wgz"], scale_mul=1.18, emit_rising_plume=False, audio_pair=None, is_collapse=False)
                    if m["collapse_after"]:
                        wc = self.all_coords[m["bkey"]]["wings"][str(m["wing"])]["wing_center_ue4_cm"]
                        self._start_wing_collapse(m["bkey"], m["wing"], wc[0] + self.sx, wc[1] + self.sy, m["wgz"], m["aud_pair"])
            else:
                rem_mun.append(m)
        self.active_munitions = rem_mun

        # 2) Breached Facade Panels (for non-swapped landmark panels)
        b_stride = 2 if len(self.active_breaches) > 12 else 1
        rem_br = []
        for idx_b, b in enumerate(self.active_breaches):
            b["t"] += dt
            t = b["t"]
            cz = b["oz"] + b["vz"] * t - 490.0 * t * t
            settled = False
            if cz <= b["z_fl"]:
                cz = b["z_fl"]
                if t > 1.35:
                    settled = True
            if settled or b_stride == 1 or (idx_b + fidx) % b_stride == 0:
                rt = min(t, 1.25)
                b["act"].set_actor_location_and_rotation(
                    unreal.Vector(b["ox"] + b["vx"] * min(t, 1.35), b["oy"] + b["vy"] * min(t, 1.35), cz),
                    unreal.Rotator(roll=b["vr"] * rt, pitch=b["vp"] * rt, yaw=b["base_yaw"] + b["vyw"] * rt),
                    False, True,
                )
            if not settled:
                rem_br.append(b)
        self.active_breaches = rem_br

        # 3) Frostbite "Destruction 2.0" 3-Stage Collapse (Groan/Shudder -> Leaning Descent into Dust -> Sculpted Ruin Swap!)
        n_col = len(self.active_collapses)
        is_mass_col = n_col > 14
        c_stride = 5 if n_col > 36 else (3 if n_col > 16 else (2 if n_col > 8 else 1))
        rem_col = []
        for col_idx, col in enumerate(self.active_collapses):
            col["t"] += dt
            ct = col["t"]
            gd = col["groan_dur"]

            # Stage A -> B transition (`ct >= groan_dur`): Trigger Heavy Collapse Sound + Towering Ground Dust Curtain!
            if ct >= gd and not col["collapse_vfx_fired"]:
                col["collapse_vfx_fired"] = True
                self.spawn_detonation_vfx(
                    (col["wcx"], col["wcy"], col["wgz"] + 380.0), col["wgz"],
                    scale_mul=1.45, emit_rising_plume=True, audio_pair=col["aud_pair"], is_collapse=True,
                )
                n_curtain = 2 if is_mass_col else 8
                for kd in range(n_curtain):
                    ang_d = (2.0 * math.pi * kd) / max(1, n_curtain) + self.rng.uniform(-0.2, 0.2)
                    rad_d = 750.0 + (kd % 2) * 550.0
                    self._spawn_smoke_puff(
                        col["wcx"] + math.cos(ang_d) * rad_d, col["wcy"] + math.sin(ang_d) * rad_d, col["wgz"] + 580.0,
                        math.cos(ang_d) * 420.0 + self.wind_vx * 0.12, math.sin(ang_d) * 420.0 + self.wind_vy * 0.12,
                        180.0, sc0=9.5, sc1=24.0, dur=6.8, is_dust=True, cam_l=cam_l,
                    )

            # Secondary peak dust wave right before the `t = gd + 1.50s` RuinPile swap!
            if col["has_bc2_ruin"] and ct >= (gd + 0.95) and not col["dust_curtain_fired"]:
                col["dust_curtain_fired"] = True
                for kd in range(6):
                    ang_d = (2.0 * math.pi * kd) / 6.0 + 0.35
                    self._spawn_smoke_puff(
                        col["wcx"] + math.cos(ang_d) * 620.0, col["wcy"] + math.sin(ang_d) * 620.0, col["wgz"] + 640.0,
                        math.cos(ang_d) * 340.0 + self.wind_vx * 0.14, math.sin(ang_d) * 340.0 + self.wind_vy * 0.14,
                        150.0, sc0=11.0, sc1=25.5, dur=6.2, is_dust=True, cam_l=cam_l,
                    )

            # Stage C (`ct >= gd + 1.55s`): SEAMLESS SWAP INSIDE PEAK DUST CURTAIN TO SCULPTED `SM_BC2_RuinPile`!
            if col["has_bc2_ruin"] and not col["ruin_swapped"] and ct >= (gd + 1.55):
                col["ruin_swapped"] = True
                ra = col["ruin_actor"]
                if ra:
                    self._show(ra)
                    ra.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
                # Hide Dom Byta breach collars once the whole building collapses into the ruin mountain
                if col["bkey"] == "dom_byta":
                    for k in range(3):
                        ca = self.bc2_actors.get(f"Collar_dom_byta_{k}")
                        if ca:
                            self._hide(ca)
                # Update 9-story interior SeamScar visibility for 50/50 buildings (`res_29`)!
                scar_a = self.bc2_actors.get(f"SeamScar_{col['bkey']}")
                if scar_a:
                    n_done = len(self.bldg_state[col["bkey"]]["collapsed_wings"])
                    if 0 < n_done < col["nwings"]:
                        self._show(scar_a)
                    else:
                        self._hide(scar_a)
                # Hide all sinking building chunks cleanly behind the opaque dust curtain!
                for p in col["pieces"]:
                    self._hide(p["act"])
                    p["settled"] = True
                continue

            any_moving = False
            if ct < gd:
                # Stagger turning off facade shadows & walkable collision during groan stage (3/frame!)
                if self.lightweight_vfx_mode and col["shadow_off_idx"] < len(col["pieces"]):
                    end_si = min(len(col["pieces"]), col["shadow_off_idx"] + 3)
                    for si_k in range(col["shadow_off_idx"], end_si):
                        pc_s = col["pieces"][si_k]
                        smc_s = pc_s["act"].static_mesh_component if pc_s["act"] else None
                        if smc_s:
                            if pc_s["is_facade"]:
                                smc_s.set_editor_property("cast_shadow", False)
                            if not self.strip_bldg_collision:
                                smc_s.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                    col["shadow_off_idx"] = end_si
                # Stage A: Pre-Collapse Structural Groan & 26-Hz High-Load Concrete Shudder + Initial Buckle!
                any_moving = True
                prog = ct / max(0.05, gd)
                vib_x = math.sin(ct * 165.0) * 9.5 * prog
                vib_y = math.cos(ct * 148.0) * 9.5 * prog
                buckle = 0.14 * (prog ** 2.0)
                for p in col["pieces"]:
                    if c_stride > 1 and (p["slot"] + col_idx + fidx) % c_stride != 0:
                        continue
                    p["act"].set_actor_location_and_rotation(
                        unreal.Vector(p["ox"] + vib_x, p["oy"] + vib_y, p["oz"] - 22.0 * (prog ** 2.0)),
                        unreal.Rotator(roll=p["rr0"] + p["tr"] * buckle, pitch=p["rp0"] + p["tp"] * buckle, yaw=p["base_yaw"]),
                        False, True,
                    )
            else:
                # Stage B: Heavy Leaning Pancake Descent
                for p in col["pieces"]:
                    if p["settled"]:
                        continue
                    lt = ct - p["delay"]
                    if lt <= 0.0:
                        any_moving = True
                        continue
                    tf = p["t_fall"]
                    if lt >= tf + 0.25:
                        cz = p["z_end"]
                        lat_t = tf + 0.08
                        ang_f = 1.0
                        p["settled"] = True
                        if not is_mass_col and not self.lightweight_vfx_mode and p["act"].static_mesh_component:
                            p["act"].static_mesh_component.set_editor_property("cast_shadow", True)
                    else:
                        any_moving = True
                        if c_stride > 1 and (p["slot"] + col_idx + fidx) % c_stride != 0:
                            continue
                        if lt <= tf:
                            u_f = lt / max(0.15, tf)
                            # Smooth heavy inertia curve (`u^2.15`) so massive buildings accelerate heavily rather than popping!
                            cz = p["oz"] - (p["oz"] - p["z_end"]) * (u_f ** 2.15)
                            lat_t = lt * (0.4 + 0.6 * u_f)
                            ang_f = 0.14 + 0.86 * (u_f ** 1.35)
                        else:
                            tb = lt - tf
                            bounce_h = (0.0 if col["has_bc2_ruin"] else 32.0) * math.sin((tb / 0.25) * math.pi)
                            cz = p["z_end"] + bounce_h
                            lat_t = tf + tb * 0.3
                            ang_f = 1.0

                    p["act"].set_actor_location_and_rotation(
                        unreal.Vector(p["ox"] + p["vx"] * lat_t, p["oy"] + p["vy"] * lat_t, max(p["z_end"], cz)),
                        unreal.Rotator(roll=p["rr0"] + p["tr"] * ang_f, pitch=p["rp0"] + p["tp"] * ang_f, yaw=p["base_yaw"] + p["ty"] * ang_f),
                        False, True,
                    )
            if any_moving:
                rem_col.append(col)
        self.active_collapses = rem_col

        # 4) Fluid-Sim HDR Fireball Flipbook Billboards (`MI_BC2_Fireball_F00..F11`)
        f_stride = 2 if len(self.active_fireballs) > 22 else 1
        rem_fb = []
        for fb in self.active_fireballs:
            fb["t"] += dt
            a = fb["t"] / fb["dur"]
            if a >= 1.0:
                self._hide(fb["act"])
                continue
            fb["z"] += 460.0 * dt
            fb["spin"] += 28.0 * dt
            stg = min(11, int(a * 12.0))
            if stg != fb["stage"] and self.mi_fire[stg]:
                fb["stage"] = stg
                fb["act"].static_mesh_component.set_material(0, self.mi_fire[stg])
            if f_stride == 1 or (fb["slot"] + fidx) % f_stride == 0:
                sc = fb["sc0"] + (fb["sc1"] - fb["sc0"]) * (a ** 0.48)
                fb["act"].set_actor_location_and_rotation(
                    unreal.Vector(fb["x"], fb["y"], fb["z"]),
                    self._face_camera_rot(fb["x"], fb["y"], fb["z"], cam_l, fb["spin"]),
                    False, True,
                )
                fb["act"].static_mesh_component.set_world_scale3d(unreal.Vector(1.0, sc, sc))
            rem_fb.append(fb)
        self.active_fireballs = rem_fb

        # 5) Supersonic Shockwave Rings
        k_stride = 2 if len(self.active_shocks) > 22 else 1
        rem_shk = []
        for sh in self.active_shocks:
            sh["t"] += dt
            a = sh["t"] / sh["dur"]
            if a >= 1.0:
                self._hide(sh["act"])
                continue
            stg = min(2, int(a * 3.0))
            if stg != sh["stage"] and self.mi_shock[stg]:
                sh["stage"] = stg
                sh["act"].static_mesh_component.set_material(0, self.mi_shock[stg])
            if k_stride == 1 or (sh["slot"] + fidx) % k_stride == 0:
                sc = max(0.5, sh["max_sc"] * (a ** 0.58))
                sh["act"].static_mesh_component.set_world_scale3d(unreal.Vector(sc, sc, max(0.6, sc * 0.28)))
            rem_shk.append(sh)
        self.active_shocks = rem_shk

        # 6) Delayed Rising `T_Smoke_SubUV` Plume Spawns
        rem_sched = []
        for sp in self.scheduled_plumes:
            sp["delay"] -= dt
            if sp["delay"] <= 0.0:
                self._spawn_smoke_puff(
                    x=sp["x"], y=sp["y"], z=sp["z"],
                    vx=self.wind_vx * self.rng.uniform(0.85, 1.15),
                    vy=self.wind_vy * self.rng.uniform(0.85, 1.15),
                    vz=self.rng.uniform(1450.0, 2050.0),
                    sc0=sp["sc0"], sc1=sp["sc1"],
                    dur=18.5, is_dust=False, cam_l=cam_l,
                )
            else:
                rem_sched.append(sp)
        self.scheduled_plumes = rem_sched

        # 7) Camera-Facing Soft `T_Smoke_SubUV` Sky Plumes & Ground Dust Curtains (rise 240m+ & drift off-map!)
        n_smk = len(self.active_smokes)
        s_stride = 4 if n_smk > 36 else (2 if n_smk > 6 else 1)
        rem_smk = []
        for s in self.active_smokes:
            s["t"] += dt
            a = s["t"] / s["dur"]
            off_map = abs(s["x"] - self.sx) > 58500.0 or abs(s["y"] - self.sy) > 58500.0
            if a >= 1.0 or off_map:
                self._hide(s["act"])
                continue

            if s["is_dust"]:
                drag = max(0.0, 1.0 - 1.35 * dt)
                s["vx"] *= drag
                s["vy"] *= drag
                s["x"] += s["vx"] * dt
                s["y"] += s["vy"] * dt
                s["z"] += s["vz"] * dt * (1.0 - 0.85 * a)
                stg = min(7, int(a * 8.0))
                if stg != s["stage"] and self.mi_dust[stg]:
                    s["stage"] = stg
                    s["act"].static_mesh_component.set_material(0, self.mi_dust[stg])
            else:
                alt_boost = 1.0 + max(0.0, (s["z"] - self.sz)) / 11500.0
                swirl_x = 260.0 * math.sin(s["t"] * 1.3 + s["phase"])
                swirl_y = 260.0 * math.cos(s["t"] * 1.1 + s["phase"])
                s["x"] += (s["vx"] * alt_boost + swirl_x) * dt
                s["y"] += (s["vy"] * alt_boost + swirl_y) * dt
                s["z"] += s["vz"] * max(0.35, 1.0 - 0.52 * a) * dt
                stg = min(15, int(a * 16.0))
                if stg != s["stage"] and self.mi_smoke[stg]:
                    s["stage"] = stg
                    s["act"].static_mesh_component.set_material(0, self.mi_smoke[stg])

            s["spin"] += s["vspin"] * dt
            if s_stride == 1 or (s["slot"] + fidx) % s_stride == 0:
                s["act"].set_actor_location_and_rotation(
                    unreal.Vector(s["x"], s["y"], s["z"]),
                    self._face_camera_rot(s["x"], s["y"], s["z"], cam_l, s["spin"]),
                    False, True,
                )
            if (s["slot"] + fidx) % 4 == 0:
                sc = s["sc0"] + (s["sc1"] - s["sc0"]) * (a ** 0.62)
                s["act"].static_mesh_component.set_world_scale3d(unreal.Vector(1.0, sc, sc))
            rem_smk.append(s)
        self.active_smokes = rem_smk

        # 8) Jagged Voronoi Rebar-Concrete Shards
        sh_stride = 4 if len(self.active_shards) > 40 else (2 if len(self.active_shards) > 6 else 1)
        rem_shd = []
        for sh in self.active_shards:
            sh["age"] += dt
            sh["vz"] -= 980.0 * dt
            sh["x"] += sh["vx"] * dt
            sh["y"] += sh["vy"] * dt
            sh["z"] += sh["vz"] * dt
            sh["rx"] += sh["vrx"] * dt
            sh["ry"] += sh["vry"] * dt
            sh["rz"] += sh["vrz"] * dt

            settled = False
            if sh["z"] <= sh["z_fl"]:
                sh["z"] = sh["z_fl"]
                sh["bounces"] += 1
                if sh["bounces"] == 1:
                    sh["vz"] = abs(sh["vz"]) * 0.34
                    sh["vx"] *= 0.52
                    sh["vy"] *= 0.52
                    sh["vrx"] *= 0.5
                    sh["vry"] *= 0.5
                elif sh["bounces"] == 2 and abs(sh["vz"]) > 120.0:
                    sh["vz"] = abs(sh["vz"]) * 0.18
                    sh["vx"] *= 0.35
                    sh["vy"] *= 0.35
                else:
                    settled = True

            if settled or sh_stride == 1 or (sh["slot"] + fidx) % sh_stride == 0:
                sh["act"].set_actor_location_and_rotation(
                    unreal.Vector(sh["x"], sh["y"], sh["z"]),
                    unreal.Rotator(roll=sh["rx"], pitch=sh["ry"], yaw=sh["rz"]),
                    False, True,
                )
            if not settled and sh["age"] < 6.0:
                rem_shd.append(sh)
        self.active_shards = rem_shd
