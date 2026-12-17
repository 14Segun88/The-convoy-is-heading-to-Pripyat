# -*- coding: utf-8 -*-
"""
60-Hz In-Engine Hybrid RTS + Manual Control Game Runtime (`Pripyat Defense: Endless Drone Swarm`)!

Upgraded Architecture (v2):
  1. True 3-Tier C2 Command Hierarchy:
     - Tier 1 (`DRONE_GENERAL` Orion/TB2 MALE UAV): Continuously airborne across Morning/Day/Night,
       assigning priorities & re-linking orphaned groups mid-wave via periodic C2 pulses.
     - Tier 2 (`GROUP_LEADER` Orlan-10 / ZALA Recon UAVs): Orbit live XY centroid of each group
       (Air Swarm, BTR/UGV Armor, Flank, River USV, Artillery Spotter) & withdraw cleanly when done.
       Killing/jamming a Group Leader disrupts subordinate speed, weave, ROF & breaks artillery lock!
     - Tier 3 Strike Hardware: `LOITERING_WING` (Geran), `FPV_KAMIKAZE` (carbon quad + PG-7VL),
       `BTR_APC` (`BTR_80`), `UGV_GROUND` (`Uran-9`), `USV_NAVAL` (`Magura V5`), `ARTILLERY_CREW` (`Ural-4320` + `D-30`).
  2. Realistic Human Defender Fortifications:
     - `Soldier_Tactical` pairs + role-specific sandbag MG / twin-barrel ZU-23 AA / EW Yagi mast / Kornet ATGM.
  3. Zero-Freeze & 60 FPS Guarantees:
     - Pre-baked 48x48 ground elevation bilinear grid (`0` PhysX line traces during combat ticks).
     - Smooth 10-Hz Time-of-Day lighting interpolation (no wave-spawn shadow-map hitch).
     - Lightweight pooled air-kill VFX (no dynamic `spawn_emitter_at_location` churn).
     - Physical Pier damage rule (inland bombs never drain River Pier remotely) + animated `GAME_OVER` flyover.
     - Compact 10-Hz UDP telemetry & background-thread RL persistence.
"""

from __future__ import annotations

import json
import math
import os
import random
import socket
import sys
import threading
import time
import unreal

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TELEMETRY_PATH = os.path.join(_THIS_DIR, "weights", "live_playtest_telemetry.jsonl")
_TELE_LOCK = threading.Lock()
_ROOT_DIR = os.path.dirname(_THIS_DIR)
_SIM_DIR = os.path.join(_ROOT_DIR, "airsim_sim")
for _d in (_THIS_DIR, _SIM_DIR):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import pripyat_60hz_core as p60
import drone_general_ai as dg_ai
import fpv_acro_physics as fpv_phys
import kill_feed_tracker as _kft
import match_telemetry_logger as _mtl
import pripyat_alife as alife_mod
from defense_config import (
    BLUE_PERIMETER_XY,
    CORRIDORS,
    PIER_DOCK_XY,
    PIER_FORT_XY,
    REAL_ASSET_SPECS,
    RIVER_Z_CM,
    SUPPLY_SPLINE_XY,
    UNIT_DEFS,
)

DEF_PKG = "/Game/Pripyat2009/DefenseKit"
DRONE_FEED_DIR = os.path.join(_THIS_DIR, "weights", "live_feeds")
COPROC_PORT = 17791

GRID_N = 48
GRID_X0, GRID_X1 = -32000.0, 46000.0
GRID_Y0, GRID_Y1 = -42000.0, 46000.0

TOD_PRESETS = {
    "MORNING": {
        "pitch": -19.0, "yaw": -108.0,
        "sun_col": (0.96, 0.82, 0.64), "sun_int": 2.55,
        "sky_col": (0.56, 0.60, 0.65), "sky_int": 1.28,
        "fill_int": 0.82,
        "fog_col": (0.46, 0.45, 0.43), "fog_den": 0.0075,
    },
    "DAY": {
        "pitch": -28.0, "yaw": -142.0,
        "sun_col": (0.98, 0.87, 0.72), "sun_int": 3.05,
        "sky_col": (0.58, 0.63, 0.68), "sky_int": 1.50,
        "fill_int": 1.02,
        "fog_col": (0.44, 0.46, 0.47), "fog_den": 0.0062,
    },
    "NIGHT": {
        "pitch": -34.0, "yaw": -135.0,
        "sun_col": (0.30, 0.38, 0.55), "sun_int": 0.65,
        "sky_col": (0.14, 0.18, 0.24), "sky_int": 0.45,
        "fill_int": 0.22,
        "fog_col": (0.05, 0.07, 0.09), "fog_den": 0.015,
    },
}

P6_WAR_PLUME_SPOTS = (
    (-18300.0, 33800.0, True),
    (-19800.0, 24800.0, False),
    (-11200.0, 21200.0, True),
    (2200.0,   29200.0, False),
)

P6_PRESEED_CRATERS = (
    (-18550.0, 30200.0, 385.0),
    (-13400.0, 28600.0, 340.0),
    (-18900.0, 20800.0, 420.0),
    (-11800.0, 21900.0, 360.0),
    (-6800.0,  28100.0, 380.0),
    (-1800.0,  24900.0, 350.0),
    (2600.0,   29500.0, 410.0),
    (7400.0,   24200.0, 370.0),
)


def apply_frontline_postprocess(ppv):
    """Applies zero-cost 3D-LUT-baked S.T.A.L.K.E.R. / BFBC2 grading (no grain/bloom shader cost)."""
    if not ppv:
        return
    try:
        pps = ppv.get_editor_property("settings")
        props = (
            ("override_color_saturation", True),
            ("color_saturation", unreal.Vector4(0.88, 0.88, 0.90, 1.0)),
            ("override_color_contrast", True),
            ("color_contrast", unreal.Vector4(1.06, 1.06, 1.07, 1.0)),
            ("override_color_gamma", True),
            ("color_gamma", unreal.Vector4(0.99, 0.99, 1.00, 1.0)),
            ("override_scene_color_tint", True),
            ("scene_color_tint", unreal.LinearColor(1.00, 0.99, 0.97, 1.0)),
            ("override_vignette_intensity", True),
            ("vignette_intensity", 0.28),
            ("override_grain_intensity", False),
            ("grain_intensity", 0.0),
            ("override_bloom_intensity", False),
        )
        for k, v in props:
            try:
                pps.set_editor_property(k, v)
            except Exception:
                pass
        ppv.set_editor_property("settings", pps)
    except Exception:
        pass


def _spawn_frontline_atmosphere_pool_in_editor(sandbox_p6_mode: bool = False):
    """Configures non-volumetric layered haze, frontline PostProcessVolume, scorch decals, and P6 war smoke."""
    park_f = unreal.Vector(0.0, 0.0, -15800.0)
    zrot_f = unreal.Rotator(roll=0.0, pitch=0.0, yaw=0.0)

    existing_ppv = None
    # Ensure M_Def_Tracer_Warm supports skeletal meshes before FLIR material swap
    try:
        m_warm = unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Warm")
        if m_warm and (not m_warm.get_editor_property("used_with_skeletal_mesh")):
            m_warm.set_editor_property("used_with_skeletal_mesh", True)
            unreal.EditorAssetLibrary.save_loaded_asset(m_warm)
    except Exception:
        pass

    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        if act.get_actor_label() == "Pripyat2009_Mist":
            fg = act.get_component_by_class(unreal.ExponentialHeightFogComponent)
            if fg:
                try:
                    fg.set_mobility(unreal.ComponentMobility.MOVABLE)
                except Exception:
                    pass
                for fn, val in (
                    ("enable_volumetric_fog", False),
                    ("start_distance", 3800.0),
                    ("fog_height_falloff", 0.16),
                    ("fog_max_opacity", 0.88),
                    ("directional_inscattering_color", unreal.LinearColor(0.72, 0.56, 0.38, 1.0)),
                ):
                    try:
                        fg.set_editor_property(fn, val)
                    except Exception:
                        pass
        elif act.get_actor_label() == "Pripyat2009_Overcast_SkyDome":
            try:
                act.set_mobility(unreal.ComponentMobility.MOVABLE)
            except Exception:
                pass
            smc_sd = act.get_component_by_class(unreal.StaticMeshComponent)
            if smc_sd:
                try:
                    smc_sd.set_mobility(unreal.ComponentMobility.MOVABLE)
                    smc_sd.set_editor_property("cast_shadow", False)
                except Exception:
                    pass
        elif isinstance(act, unreal.PostProcessVolume) and ("Def_Frontline_PPV" not in {str(t) for t in act.tags}):
            try:
                if act.get_editor_property("unbound") or (existing_ppv is None):
                    existing_ppv = act
            except Exception:
                if existing_ppv is None:
                    existing_ppv = act

    if existing_ppv is not None:
        try:
            existing_ppv.set_mobility(unreal.ComponentMobility.MOVABLE)
        except Exception:
            pass
        apply_frontline_postprocess(existing_ppv)
    else:
        ppv = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.PostProcessVolume, park_f, zrot_f)
        if ppv:
            ppv.set_actor_label("Def_Frontline_PPV")
            try:
                ppv.set_mobility(unreal.ComponentMobility.MOVABLE)
            except Exception:
                pass
            ppv.set_editor_property("unbound", True)
            ppv.set_editor_property("priority", 1.0)
            ppv.tags = [unreal.Name("DefPool"), unreal.Name("Def_Frontline_PPV")]
            apply_frontline_postprocess(ppv)

    decal_mat = unreal.load_asset("/Game/Pripyat2009/P6Sandbox/Materials/M_Battle_Scorch_Decal")
    if not decal_mat:
        try:
            import ue4_import_p6_assets as _imp_p6
            decal_mat = _imp_p6.ensure_battle_decal_material(force_rebuild=False)
        except Exception:
            decal_mat = None

    for i in range(36):
        da = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.DecalActor, park_f, zrot_f)
        if not da:
            continue
        da.set_actor_label(f"Def_ScorchDecal_{i:02d}")
        try:
            da.set_mobility(unreal.ComponentMobility.MOVABLE)
        except Exception:
            pass
        da.set_actor_hidden_in_game(True)
        dc = da.get_component_by_class(unreal.DecalComponent)
        if dc:
            try:
                dc.set_mobility(unreal.ComponentMobility.MOVABLE)
            except Exception:
                pass
            if decal_mat:
                dc.set_editor_property("decal_material", decal_mat)
            dc.set_editor_property("decal_size", unreal.Vector(220.0, 380.0, 380.0))
            dc.set_editor_property("fade_screen_size", 0.004)
            dc.set_visibility(False, True)
        da.tags = [unreal.Name("DefPool"), unreal.Name("Def_ScorchDecal")]

    sm_gnd_crater = unreal.load_asset("/Game/Pripyat2009/BreachKit/SM_Artillery_GroundCrater")
    if sm_gnd_crater:
        for i in range(28):
            ag = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park_f, zrot_f)
            if not ag:
                continue
            ag.set_actor_label(f"Def_GroundCrater_{i:02d}")
            ag.set_mobility(unreal.ComponentMobility.MOVABLE)
            ag.set_actor_hidden_in_game(True)
            smc_g = ag.static_mesh_component
            smc_g.set_mobility(unreal.ComponentMobility.MOVABLE)
            smc_g.set_static_mesh(sm_gnd_crater)
            smc_g.set_visibility(False, True)
            smc_g.set_editor_property("cast_shadow", False)
            smc_g.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            smc_g.set_cull_distance(46000.0)
            ag.tags = [unreal.Name("DefPool"), unreal.Name("Def_GroundCrater")]

    sm_bld_crater = unreal.load_asset("/Game/Pripyat2009/BreachKit/SM_Artillery_BuildingCrater")
    if sm_bld_crater:
        for i in range(24):
            ab = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park_f, zrot_f)
            if not ab:
                continue
            ab.set_actor_label(f"Def_BldgCrater_{i:02d}")
            ab.set_mobility(unreal.ComponentMobility.MOVABLE)
            ab.set_actor_hidden_in_game(True)
            smc_b = ab.static_mesh_component
            smc_b.set_mobility(unreal.ComponentMobility.MOVABLE)
            smc_b.set_static_mesh(sm_bld_crater)
            smc_b.set_visibility(False, True)
            smc_b.set_editor_property("cast_shadow", False)
            smc_b.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            smc_b.set_cull_distance(48000.0)
            ab.tags = [unreal.Name("DefPool"), unreal.Name("Def_BldgCrater")]

    sm_arty_quad = unreal.load_asset("/Game/Pripyat2009/BC2Showcase/SM_BC2_BillboardQuad")
    mat_arty_flip = unreal.load_asset("/Game/Pripyat2009/VFXKit/M_Arty_HE_Flipbook_64")
    if sm_arty_quad:
        for i in range(36):
            af = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park_f, zrot_f)
            if not af:
                continue
            af.set_actor_label(f"Def_ArtyHEFlip_{i:02d}")
            af.set_mobility(unreal.ComponentMobility.MOVABLE)
            af.set_actor_hidden_in_game(True)
            smc_f = af.static_mesh_component
            smc_f.set_mobility(unreal.ComponentMobility.MOVABLE)
            smc_f.set_static_mesh(sm_arty_quad)
            if mat_arty_flip:
                smc_f.set_material(0, mat_arty_flip)
            smc_f.set_visibility(False, True)
            smc_f.set_editor_property("cast_shadow", False)
            smc_f.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            smc_f.set_cull_distance(58000.0)
            af.tags = [unreal.Name("DefPool"), unreal.Name("Def_ArtyHEFlip")]

    ps_arty_smk = unreal.load_asset("/Game/StarterContent/Particles/P_Smoke")
    if ps_arty_smk:
        for i in range(8):
            em_as = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.Emitter, park_f, zrot_f)
            if em_as:
                em_as.set_actor_label(f"Def_ArtyLingeringSmoke_{i:02d}")
                em_as.set_actor_hidden_in_game(False)
                em_as.set_actor_scale3d(unreal.Vector(1.5, 1.5, 1.7))
                psc_as = em_as.particle_system_component
                psc_as.set_mobility(unreal.ComponentMobility.MOVABLE)
                psc_as.set_template(ps_arty_smk)
                psc_as.set_auto_activate(False)
                psc_as.deactivate()
                try:
                    psc_as.set_cull_distance(42000.0)
                    psc_as.set_editor_property("cast_shadow", False)
                except Exception:
                    pass
                em_as.set_editor_property("auto_destroy_when_finished", False)
                em_as.tags = [unreal.Name("DefPool"), unreal.Name("Def_ArtyLingeringSmoke")]

    if sandbox_p6_mode:
        ps_smoke = unreal.load_asset("/Game/StarterContent/Particles/P_Smoke")
        ps_fire = unreal.load_asset("/Game/StarterContent/Particles/P_Fire")
        fire_idx = 0
        for idx, (_px, _py, with_fire) in enumerate(P6_WAR_PLUME_SPOTS):
            if ps_smoke:
                em = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.Emitter, park_f, zrot_f)
                if em:
                    em.set_actor_label(f"Def_P6_WarSmoke_{idx:02d}")
                    em.set_actor_hidden_in_game(False)
                    em.set_actor_scale3d(unreal.Vector(1.15, 1.15, 1.35))
                    psc = em.particle_system_component
                    psc.set_template(ps_smoke)
                    psc.set_auto_activate(False)
                    psc.deactivate()
                    try:
                        psc.set_cull_distance(34000.0)
                    except Exception:
                        pass
                    em.set_editor_property("auto_destroy_when_finished", False)
                    em.tags = [unreal.Name("DefPool"), unreal.Name("Def_P6_WarSmoke")]
            if with_fire and ps_fire:
                emf = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.Emitter, park_f, zrot_f)
                if emf:
                    emf.set_actor_label(f"Def_P6_WarFire_{fire_idx:02d}")
                    fire_idx += 1
                    emf.set_actor_hidden_in_game(False)
                    emf.set_actor_scale3d(unreal.Vector(0.55, 0.55, 0.55))
                    pscf = emf.particle_system_component
                    pscf.set_template(ps_fire)
                    pscf.set_auto_activate(False)
                    pscf.deactivate()
                    try:
                        pscf.set_cull_distance(22000.0)
                    except Exception:
                        pass
                    emf.set_editor_property("auto_destroy_when_finished", False)
                    emf.tags = [unreal.Name("DefPool"), unreal.Name("Def_P6_WarSmoke"), unreal.Name("Def_P6_WarFire")]


def _apply_editor_static_culling(sandbox_p6_mode: bool = False):
    """Applies shadow & draw-distance culling in the Editor world before PIE so Static actors emit zero PIE warnings."""
    all_b = p60._load_all_48_buildings()
    rec_map = {}
    for bkey, bi in all_b.items():
        is_res = bool(bi.get("is_residential"))
        in_p6 = (not sandbox_p6_mode) or (bkey in p60.Pripyat60HzEngine.P6_BUILDING_KEYS)
        for rec in bi.get("actors", []):
            rec_map[rec["label"]] = (bkey, is_res, in_p6, rec.get("tier", "facade"), bool(rec.get("ue4_scale")))

    # Ensure M_Def_Tracer_Warm supports skeletal meshes before FLIR material swap
    try:
        m_warm = unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Warm")
        if m_warm and (not m_warm.get_editor_property("used_with_skeletal_mesh")):
            m_warm.set_editor_property("used_with_skeletal_mesh", True)
            unreal.EditorAssetLibrary.save_loaded_asset(m_warm)
    except Exception:
        pass

    all_ed_actors = list(unreal.EditorLevelLibrary.get_all_level_actors())
    sx_e, sy_e = 0.0, 0.0
    for act0 in all_ed_actors:
        if act0 and act0.get_actor_label() == "Pripyat_City_S12":
            l0 = act0.get_actor_location()
            sx_e, sy_e = float(l0.x), float(l0.y)
            break

    p6_xs, p6_ys = [], []
    for bk, bi in all_b.items():
        if bk in p60.Pripyat60HzEngine.P6_BUILDING_KEYS:
            bc = bi.get("building_center_ue4_cm")
            if bc:
                p6_xs.append(float(bc[0]) + sx_e)
                p6_ys.append(float(bc[1]) + sy_e)
    if p6_xs and p6_ys:
        p6_x0, p6_x1 = min(p6_xs) - 7500.0, max(p6_xs) + 7500.0
        p6_y0, p6_y1 = min(p6_ys) - 7500.0, max(p6_ys) + 7500.0
    else:
        p6_x0, p6_x1 = -28000.0 + sx_e, 14000.0 + sx_e
        p6_y0, p6_y1 = 10000.0 + sy_e, 46000.0 + sy_e

    def _overlaps_p6(act_obj) -> bool:
        try:
            org, ext = act_obj.get_actor_bounds(False)
            ox, oy, ex, ey = float(org.x), float(org.y), float(ext.x), float(ext.y)
            return (ox + ex >= p6_x0) and (ox - ex <= p6_x1) and (oy + ey >= p6_y0) and (oy - ey <= p6_y1)
        except Exception:
            return True

    for act in all_ed_actors:
        if not act:
            continue
        tags = {str(t) for t in act.tags}
        nm = act.get_name()
        if (
            ("DefPool" in tags)
            or ("DefFPS" in tags)
            or ("Def_BreachRim" in tags)
            or ("Def_GroundCrater" in tags)
            or ("Def_BldgCrater" in tags)
            or ("Def_ScorchDecal" in tags)
            or ("Def_P6_WarSmoke" in tags)
            or ("Def_Frontline_PPV" in tags)
            or ("VFX60Pool" in tags)
            or nm.startswith("Def_")
            or nm.startswith("VFX60_")
            or nm.startswith("_Tmp")
        ):
            continue

        # 1) Tagged destructible building panels (handles Static AND Movable cleanly before PIE!)
        rec_hit = p60._match_actor_rec(act, rec_map)
        if rec_hit is not None:
            bkey, is_res, in_p6, tier, has_scale = rec_hit
            smcs = list(act.get_components_by_class(unreal.StaticMeshComponent))
            if sandbox_p6_mode:
                if not in_p6:
                    act.set_actor_hidden_in_game(True)
                    for smc in smcs:
                        smc.set_visibility(False, True)
                        smc.set_editor_property("cast_shadow", False)
                        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                        smc.set_cull_distance(36000.0)
                elif (is_res and tier == "core") or (tier == "roof_foliage"):
                    act.set_mobility(unreal.ComponentMobility.MOVABLE)
                    act.set_actor_hidden_in_game(True)
                    cull_d = 6500.0 if tier == "core" else 18000.0
                    for smc in smcs:
                        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
                        smc.set_visibility(False, True)
                        smc.set_editor_property("cast_shadow", False)
                        smc.set_cull_distance(cull_d)
                else:
                    act.set_actor_hidden_in_game(False)
                    for smc in smcs:
                        smc.set_visibility(True, True)
                        smc.set_editor_property("cast_shadow", bool(tier == "facade"))
                        smc.set_cull_distance(1250000.0)
            else:
                for smc in smcs:
                    smc.set_editor_property("cast_shadow", bool(in_p6 and tier == "facade"))
            continue

        if ("LMChunk" in tags) or ("SDChunk" in tags) or ("DBChunk" in tags):
            if sandbox_p6_mode and (not _overlaps_p6(act)):
                act.set_actor_hidden_in_game(True)
                for smc in act.get_components_by_class(unreal.StaticMeshComponent):
                    smc.set_visibility(False, True)
                    smc.set_editor_property("cast_shadow", False)
                    smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                    smc.set_cull_distance(36000.0)
            continue

        fp_str = str(act.get_folder_path())
        is_demo_prop = (
            ("Destr_" in nm)
            or ("Destructible" in fp_str)
            or ("Pripyat_TargetRoom" in nm)
            or ("Target_BTR80" in nm)
            or ("Abandoned_IZH2715" in nm)
        )
        in_p6_bounds = _overlaps_p6(act) if sandbox_p6_mode else True
        for smc in act.get_components_by_class(unreal.StaticMeshComponent):
            if isinstance(smc, unreal.InstancedStaticMeshComponent):
                smc.set_editor_property("cast_shadow", False)
                smc.set_cull_distances(14000, 22000)
                continue
            if is_demo_prop:
                smc.set_editor_property("cast_shadow", False)
                smc.set_cull_distance(12000.0 if sandbox_p6_mode else 26000.0)
                if sandbox_p6_mode:
                    act.set_actor_hidden_in_game(True)
                    smc.set_visibility(False, True)
            elif nm.startswith("Pripyat_Trees_S"):
                smc.set_editor_property("cast_shadow", False)
                smc.set_cull_distance(32000.0 if sandbox_p6_mode else 42000.0)
                if sandbox_p6_mode and (not in_p6_bounds):
                    act.set_actor_hidden_in_game(True)
                    smc.set_visibility(False, True)
            elif nm.startswith("Pripyat_Grass_S"):
                smc.set_editor_property("cast_shadow", False)
                smc.set_cull_distance(8500.0 if sandbox_p6_mode else 16000.0)
                if sandbox_p6_mode:
                    if not in_p6_bounds:
                        act.set_actor_hidden_in_game(True)
                        smc.set_visibility(False, True)
                    else:
                        act.set_mobility(unreal.ComponentMobility.MOVABLE)
                        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
            elif nm.startswith("Pripyat_City_S"):
                smc.set_editor_property("cast_shadow", False)
            elif ("SkyDome" not in nm) and (not nm.startswith("BC2_")):
                sm = smc.get_editor_property("static_mesh")
                if sm:
                    rad = float(getattr(sm.get_bounds(), "sphere_radius", 1000.0) or 1000.0) * max(
                        abs(smc.get_world_scale().x), 1.0
                    )
                    if rad < 150.0:
                        smc.set_editor_property("cast_shadow", False)
                        smc.set_cull_distance(5000.0)
                        if sandbox_p6_mode and (not in_p6_bounds):
                            act.set_actor_hidden_in_game(True)
                            smc.set_visibility(False, True)
                    elif rad < 700.0:
                        smc.set_editor_property("cast_shadow", False)
                        smc.set_cull_distance(16000.0)
                        if sandbox_p6_mode and (not in_p6_bounds):
                            act.set_actor_hidden_in_game(True)
                            smc.set_visibility(False, True)


def _spawn_signal_flare_pool_in_editor(park_loc, zrot):
    """Spawn 4 pooled giant 3D RSP-30 Signal Flare rigs (>=4.1x Recon wingspan) + shadowless lights."""
    sm_sph = unreal.load_asset("/Engine/BasicShapes/Sphere")
    m_flare = unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Enemy")
    if sm_sph:
        ext = sm_sph.get_bounds().box_extent
        dx = max(1.0, 2.0 * float(ext.x))
        dy = max(1.0, 2.0 * float(ext.y))
        dz = max(1.0, 2.0 * float(ext.z))
        specs = (
            ("Def_FlareCore", "Def_FlareCore", (1200.0 / dx, 1200.0 / dy, 1200.0 / dz)),
            ("Def_FlareRayA", "Def_FlareRayA", (2500.0 / dx, 250.0 / dy, 250.0 / dz)),
            ("Def_FlareRayB", "Def_FlareRayB", (250.0 / dx, 250.0 / dy, 2500.0 / dz)),
        )
        for i in range(4):
            for pfx, tag_name, sc in specs:
                a_f = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park_loc, zrot)
                if not a_f:
                    continue
                a_f.set_actor_label(f"{pfx}_{i:02d}")
                a_f.set_mobility(unreal.ComponentMobility.MOVABLE)
                a_f.set_actor_hidden_in_game(True)
                smc_f = a_f.static_mesh_component
                smc_f.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc_f.set_static_mesh(sm_sph)
                if m_flare:
                    smc_f.set_material(0, m_flare)
                smc_f.set_world_scale3d(unreal.Vector(sc[0], sc[1], sc[2]))
                smc_f.set_visibility(False, True)
                smc_f.set_editor_property("cast_shadow", False)
                smc_f.set_editor_property("can_ever_affect_navigation", False)
                smc_f.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                smc_f.set_cull_distance(420000.0)
                a_f.tags = [unreal.Name("DefPool"), unreal.Name(tag_name)]
    for i in range(4):
        lt = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.PointLight, park_loc, zrot)
        if not lt:
            continue
        lt.set_actor_label(f"Def_FlareLight_{i:02d}")
        lt.set_actor_hidden_in_game(True)
        plc = lt.point_light_component
        if plc:
            plc.set_mobility(unreal.ComponentMobility.MOVABLE)
            plc.set_intensity(0.0)
            plc.set_attenuation_radius(600.0)
            plc.set_light_color(unreal.LinearColor(1.0, 0.24, 0.08, 1.0))
            plc.set_editor_property("cast_shadows", False)
        lt.tags = [unreal.Name("DefPool"), unreal.Name("Def_FlareLight")]
    ps_smk = unreal.load_asset("/Game/StarterContent/Particles/P_Smoke")
    if ps_smk:
        for i in range(4):
            em_f = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.Emitter, park_loc, zrot)
            if not em_f:
                continue
            em_f.set_actor_label(f"Def_FlareSmoke_{i:02d}")
            em_f.set_actor_hidden_in_game(False)
            em_f.set_actor_scale3d(unreal.Vector(3.2, 3.2, 3.2))
            psc_f = em_f.particle_system_component
            psc_f.set_mobility(unreal.ComponentMobility.MOVABLE)
            psc_f.set_template(ps_smk)
            psc_f.set_auto_activate(False)
            psc_f.deactivate()
            em_f.set_editor_property("auto_destroy_when_finished", False)
            em_f.tags = [unreal.Name("DefPool"), unreal.Name("Def_FlareSmoke")]


def init_defense_pool_in_editor(fps_mode: bool = False, sandbox_p6_mode: bool = False):
    """Resets all 48 buildings cleanly & spawns reusable realistic DefPool + VFX60Pool actors before Simulate."""
    # Disable automatic Editor NavMesh rebuilds BEFORE touching any actors so "Building Navigation" toast never triggers
    try:
        nav_cfg = unreal.get_default_object(unreal.LevelEditorMiscSettings)
        if nav_cfg:
            try:
                nav_cfg.set_editor_property("update_navigation_automatically", False)
            except Exception:
                pass
            try:
                nav_cfg.set_editor_property("navigation_auto_update", False)
            except Exception:
                pass
    except Exception:
        pass
    try:
        ep_cfg = unreal.get_default_object(unreal.EditorPerformanceSettings)
        if ep_cfg:
            try:
                ep_cfg.set_editor_property("throttle_cpu_when_not_foreground", False)
            except Exception:
                pass
            try:
                ep_cfg.set_editor_property("use_less_cpu_when_in_background", False)
            except Exception:
                pass
    except Exception:
        pass
    try:
        unreal.EditorLevelLibrary.select_nothing()
    except Exception:
        pass
    try:
        w_nav = unreal.EditorLevelLibrary.get_editor_world()
        if w_nav:
            for nav_a in unreal.GameplayStatics.get_all_actors_of_class(w_nav, unreal.RecastNavMesh):
                if nav_a:
                    try:
                        nav_a.set_editor_property("runtime_generation", unreal.RuntimeGenerationType.STATIC)
                    except Exception:
                        pass
    except Exception:
        pass

    p60.init_60hz_pool_in_editor()

    # Ensure M_Def_Tracer_Warm supports skeletal meshes before FLIR material swap
    try:
        m_warm = unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Warm")
        if m_warm and (not m_warm.get_editor_property("used_with_skeletal_mesh")):
            m_warm.set_editor_property("used_with_skeletal_mesh", True)
            unreal.EditorAssetLibrary.save_loaded_asset(m_warm)
    except Exception:
        pass

    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        ts = {str(t) for t in act.tags}
        if ("DefPool" in ts) or ("DefFPS" in ts) or ("P6Sandbox" in ts) or ("P6_Soldier" in ts) or ("Def_Soldier" in ts) or act.get_name().startswith("Def_"):
            unreal.EditorLevelLibrary.destroy_actor(act)

    if sandbox_p6_mode:
        park_s = unreal.Vector(0.0, 0.0, -15500.0)
        zrot_s = unreal.Rotator(roll=0.0, pitch=0.0, yaw=0.0)
        sm_rim = unreal.load_asset("/Game/Pripyat2009/BreachKit/SM_Breach_ArchRim")
        if sm_rim:
            for i in range(16):
                a_r = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park_s, zrot_s)
                a_r.set_actor_label(f"Def_BreachRim_{i:02d}")
                a_r.set_mobility(unreal.ComponentMobility.MOVABLE)
                a_r.set_actor_hidden_in_game(True)
                smc_r = a_r.static_mesh_component
                smc_r.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc_r.set_static_mesh(sm_rim)
                smc_r.set_visibility(False, True)
                smc_r.set_editor_property("cast_shadow", False)
                smc_r.set_editor_property("can_ever_affect_navigation", False)
                smc_r.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                a_r.tags = [unreal.Name("DefPool"), unreal.Name("Def_BreachRim")]
        sm_fpv_s = unreal.load_asset(f"{DEF_PKG}/SM_Def_FPV_Kamikaze")
        if sm_fpv_s:
            for i in range(12):
                a_f = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park_s, zrot_s)
                a_f.set_actor_label(f"Def_FPV_{i:02d}")
                a_f.set_mobility(unreal.ComponentMobility.MOVABLE)
                a_f.set_actor_hidden_in_game(True)
                smc_f = a_f.static_mesh_component
                smc_f.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc_f.set_static_mesh(sm_fpv_s)
                smc_f.set_world_scale3d(unreal.Vector(1.05, 1.05, 1.05))
                smc_f.set_visibility(False, True)
                smc_f.set_editor_property("cast_shadow", False)
                smc_f.set_editor_property("can_ever_affect_navigation", False)
                smc_f.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                a_f.tags = [unreal.Name("DefPool"), unreal.Name("Def_FPV")]
        sm_trc_s = unreal.load_asset(f"{DEF_PKG}/SM_Def_Tracer")
        m_trc_e = unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Enemy")
        if sm_trc_s:
            for i in range(72):
                a_t = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park_s, zrot_s)
                a_t.set_actor_label(f"Def_Tracer_{i:02d}")
                a_t.set_mobility(unreal.ComponentMobility.MOVABLE)
                a_t.set_actor_hidden_in_game(True)
                smc_t = a_t.static_mesh_component
                smc_t.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc_t.set_static_mesh(sm_trc_s)
                if m_trc_e:
                    smc_t.set_material(0, m_trc_e)
                smc_t.set_world_scale3d(unreal.Vector(2.2, 0.30, 0.30))
                smc_t.set_visibility(False, True)
                smc_t.set_editor_property("cast_shadow", False)
                smc_t.set_editor_property("can_ever_affect_navigation", False)
                smc_t.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                smc_t.set_cull_distance(360000.0)
                a_t.tags = [unreal.Name("DefPool"), unreal.Name("Def_Tracer")]
        ps_exp_s = unreal.load_asset("/Game/StarterContent/Particles/P_Explosion")
        if ps_exp_s:
            for i in range(14):
                em_s = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.Emitter, park_s, zrot_s)
                em_s.set_actor_label(f"Def_VFX_Exp_{i:02d}")
                em_s.set_actor_hidden_in_game(False)
                psc_s = em_s.particle_system_component
                psc_s.set_template(ps_exp_s)
                psc_s.set_auto_activate(False)
                psc_s.deactivate()
                em_s.set_editor_property("auto_destroy_when_finished", False)
                em_s.tags = [unreal.Name("DefPool"), unreal.Name("Def_VFX_Exp")]
        sc_rec = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, park_s, zrot_s)
        if sc_rec:
            sc_rec.set_actor_label("Def_Sensor_Recon")
            c2_r = sc_rec.capture_component2d
            c2_r.capture_every_frame = False
            c2_r.capture_on_movement = False
            c2_r.fov_angle = 65.0
            sc_rec.tags = [unreal.Name("DefPool"), unreal.Name("Def_Sensor_Recon")]

        _spawn_signal_flare_pool_in_editor(park_s, zrot_s)
        _spawn_frontline_atmosphere_pool_in_editor(sandbox_p6_mode=True)
        import p6_sandbox_setup
        p6_sandbox_setup.init_p6_sandbox_pool_in_editor()
        try:
            all_ed_sk = unreal.EditorLevelLibrary.get_all_level_actors()
            sk_cnt = sum(
                1 for a in all_ed_sk
                if a and "P6_SoldierSK" in {str(t) for t in a.tags}
            )
            has_legacy_sol = any(
                a and (("P6_Soldier" in {str(t) for t in a.tags}) or ("Def_Soldier" in {str(t) for t in a.tags}))
                for a in all_ed_sk
            )
            if sk_cnt != 72 or has_legacy_sol:
                sk_asset = unreal.EditorAssetLibrary.load_asset("/Game/Pripyat2009/P6Infantry/SK_P6_Soldier_Samurai")
                if sk_asset:
                    import ue4_import_p6_infantry
                    ue4_import_p6_infantry._configure_sk_pool(sk_asset)
        except Exception as _sk_exc:
            unreal.log_warning("[PripyatDefense] P6_SoldierSK pool check skipped: {}".format(_sk_exc))
        if fps_mode:
            import fps_player_ak47
            fps_player_ak47.init_fps_pool_in_editor()
        _apply_editor_static_culling(sandbox_p6_mode=True)
        unreal.EditorLevelLibrary.select_nothing()
        return

    # Ensure M_Def_Tracer_Warm supports skeletal meshes before FLIR material swap
    try:
        m_warm = unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Warm")
        if m_warm and (not m_warm.get_editor_property("used_with_skeletal_mesh")):
            m_warm.set_editor_property("used_with_skeletal_mesh", True)
            unreal.EditorAssetLibrary.save_loaded_asset(m_warm)
    except Exception:
        pass

    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if act and "DefPool" in {str(t) for t in act.tags}:
            unreal.EditorLevelLibrary.destroy_actor(act)

    park = unreal.Vector(0.0, 0.0, -15500.0)
    zrot = unreal.Rotator(roll=0.0, pitch=0.0, yaw=0.0)

    def _sp(lbl, asset_path, scale_xyz, tag):
        sm = unreal.load_asset(asset_path)
        if not sm:
            raise RuntimeError(f"Missing mesh {asset_path}! Run ue4_import_defense_kit.py first.")
        a = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park, zrot)
        a.set_actor_label(lbl)
        a.set_mobility(unreal.ComponentMobility.MOVABLE)
        a.set_actor_hidden_in_game(True)
        smc = a.static_mesh_component
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        smc.set_world_scale3d(unreal.Vector(*scale_xyz))
        smc.set_visibility(False, True)
        smc.set_editor_property("cast_shadow", False)
        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        a.tags = [unreal.Name("DefPool"), unreal.Name(tag)]
        return a

    _sp("Def_General_00", f"{DEF_PKG}/SM_Def_DroneGeneral", (1.0, 1.0, 1.0), "Def_General")
    for i in range(6):
        _sp(f"Def_Leader_{i:02d}", f"{DEF_PKG}/SM_Def_SquadLeader", (1.0, 1.0, 1.0), "Def_Leader")
    for i in range(16):
        _sp(f"Def_Loiter_{i:02d}", f"{DEF_PKG}/SM_Def_Loitering_Wing", (1.0, 1.0, 1.0), "Def_Loiter")
    for i in range(32):
        _sp(f"Def_FPV_{i:02d}", f"{DEF_PKG}/SM_Def_FPV_Kamikaze", (1.0, 1.0, 1.0), "Def_FPV")
    for i in range(14):
        _sp(f"Def_UGV_{i:02d}", REAL_ASSET_SPECS["UGV_GROUND"]["asset"], REAL_ASSET_SPECS["UGV_GROUND"]["scale"], "Def_UGV")
    for i in range(6):
        _sp(f"Def_BTR_{i:02d}", REAL_ASSET_SPECS["BTR_APC"]["asset"], REAL_ASSET_SPECS["BTR_APC"]["scale"], "Def_BTR")
    for i in range(10):
        _sp(f"Def_USV_{i:02d}", REAL_ASSET_SPECS["USV_NAVAL"]["asset"], REAL_ASSET_SPECS["USV_NAVAL"]["scale"], "Def_USV")
    _sp("Def_SupplyBoat_00", REAL_ASSET_SPECS["SUPPLY_BOAT"]["asset"], REAL_ASSET_SPECS["SUPPLY_BOAT"]["scale"], "Def_Boat")
    for i in range(4):
        _sp(f"Def_ArtyTruck_{i:02d}", REAL_ASSET_SPECS["ARTY_TRUCK"]["asset"], REAL_ASSET_SPECS["ARTY_TRUCK"]["scale"], "Def_ArtyTruck")
        _sp(f"Def_ArtyGun_{i:02d}", f"{DEF_PKG}/SM_Def_Artillery_Howitzer", (1.0, 1.0, 1.0), "Def_ArtyGun")

    for lbl, tag, fov in (("Def_Sensor_Recon", "Def_Sensor_Recon", 65.0), ("Def_Sensor_FPV", "Def_Sensor_FPV", 78.0)):
        sc = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SceneCapture2D, park, zrot)
        sc.set_actor_label(lbl)
        cmp2 = sc.capture_component2d
        cmp2.capture_every_frame = False
        cmp2.capture_on_movement = False
        cmp2.fov_angle = fov
        sc.tags = [unreal.Name("DefPool"), unreal.Name(tag)]

    for i in range(16):
        _sp(f"Def_Emp_INF_{i:02d}", f"{DEF_PKG}/SM_Def_Emplace_Infantry", (1.0, 1.0, 1.0), "Def_Emp_INFANTRY")
    for i in range(10):
        _sp(f"Def_Emp_AA_{i:02d}", f"{DEF_PKG}/SM_Def_Emplace_AA", (1.0, 1.0, 1.0), "Def_Emp_AA_ROOF")
    for i in range(8):
        _sp(f"Def_Emp_EW_{i:02d}", f"{DEF_PKG}/SM_Def_Emplace_EW", (1.0, 1.0, 1.0), "Def_Emp_EW_JAMMER")
    for i in range(8):
        _sp(f"Def_Emp_AT_{i:02d}", f"{DEF_PKG}/SM_Def_Emplace_AT", (1.0, 1.0, 1.0), "Def_Emp_AT_PIER")
    for i in range(56):
        _sp(f"Def_Soldier_{i:02d}", REAL_ASSET_SPECS["SOLDIER_TACTICAL"]["asset"], REAL_ASSET_SPECS["SOLDIER_TACTICAL"]["scale"], "Def_Soldier")

    for i in range(8):
        _sp(f"Def_EWDome_{i:02d}", f"{DEF_PKG}/SM_Def_EW_Ring", (115.0, 115.0, 115.0), "Def_EWDome")
    for i in range(40):
        _sp(f"Def_Tracer_{i:02d}", f"{DEF_PKG}/SM_Def_Tracer", (1.8, 0.26, 0.26), "Def_Tracer")
    for i in range(16):
        _sp(f"Def_BreachRim_{i:02d}", "/Game/Pripyat2009/BreachKit/SM_Breach_ArchRim", (1.0, 1.0, 1.0), "Def_BreachRim")

    ps_exp = unreal.load_asset("/Game/StarterContent/Particles/P_Explosion")
    if ps_exp:
        for i in range(14):
            em = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.Emitter, park, zrot)
            em.set_actor_label(f"Def_VFX_Exp_{i:02d}")
            em.set_actor_hidden_in_game(False)
            psc = em.particle_system_component
            psc.set_template(ps_exp)
            psc.set_auto_activate(False)
            psc.deactivate()
            em.set_editor_property("auto_destroy_when_finished", False)
            em.tags = [unreal.Name("DefPool"), unreal.Name("Def_VFX_Exp")]

    _spawn_signal_flare_pool_in_editor(park, zrot)
    _spawn_frontline_atmosphere_pool_in_editor(sandbox_p6_mode=False)
    if fps_mode:
        import fps_player_ak47
        fps_player_ak47.init_fps_pool_in_editor()
    _apply_editor_static_culling(sandbox_p6_mode=False)
    unreal.EditorLevelLibrary.select_nothing()


class PripyatDefenseRuntime:
    """Master 60-Hz controller managing Pripyat60HzEngine + Defense RTS/Manual Gameplay + 3-Tier C2."""

    def __init__(self, w_sim, cmd_port: int = 17788, hud_port: int = 17789, fps_mode: bool = False, sandbox_p6_mode: bool = False):
        self.w_sim = w_sim
        self.fps_mode = bool(fps_mode)
        self.sandbox_p6_mode = bool(sandbox_p6_mode)
        self.p6_counts = {}
        self.p6_placements = []
        self.p6_cover_points = []
        self.infantry = None
        self.fps_player = None
        self.destr_eng = p60.Pripyat60HzEngine(w_sim)
        import arch_breach as _ab
        self.arch_breach = _ab.ArchBreachSystem(self)
        self.sx, self.sy, self.sz = self.destr_eng.sx, self.destr_eng.sy, self.destr_eng.sz

        # Non-blocking UDP sockets
        self.cmd_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.cmd_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.cmd_sock.bind(("127.0.0.1", cmd_port))
        self.cmd_sock.setblocking(False)
        self.hud_addr = ("127.0.0.1", hud_port)
        self.hud_send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.hud_send_sock.setblocking(False)

        # Gather DefPool actors
        self.pool_general = []
        self.pool_leader = []
        self.pool_loiter = []
        self.pool_fpv = []
        self.pool_ugv = []
        self.pool_btr = []
        self.pool_usv = []
        self.pool_boat = []
        self.pool_arty_truck = []
        self.pool_arty_gun = []
        self.pool_emp = {"INFANTRY": [], "AA_ROOF": [], "EW_JAMMER": [], "AT_PIER": []}
        self.pool_soldier = []
        self.pool_ew = []
        self.pool_tracer = []
        self.pool_flare_cores = []
        self.pool_flare_rays_a = []
        self.pool_flare_rays_b = []
        self.pool_flare_lights = []
        self.pool_flare_smoke = []
        self.flare_core_base_scale = (11.5, 11.5, 11.5)
        self.flare_ray_a_base_scale = (22.5, 2.4, 2.4)
        self.flare_ray_b_base_scale = (2.4, 2.4, 22.5)
        self.pool_vfx_exp = []
        self.c_vfx_exp = 0
        self.pool_scorch_decals = []
        self.c_scorch_decal = 0
        self.pool_ground_craters = []
        self.c_ground_crater = 0
        self.pool_arty_flip = []
        self.arty_flip_mids = {}
        self.active_arty_flips = []
        self.c_arty_flip = 0
        self.mat_arty_flip = unreal.load_asset("/Game/Pripyat2009/VFXKit/M_Arty_HE_Flipbook_64")
        self.tex_arty_flip_a = unreal.load_asset("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_A")
        self.tex_arty_flip_b = unreal.load_asset("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_B")
        self.tex_arty_flip_c = unreal.load_asset("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_C")
        self.tex_arty_flip_d_smoke = unreal.load_asset("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_D_Smoke")
        self.pool_arty_lingering_smoke = []
        self.c_arty_lingering_smoke = 0
        self.active_lingering_smokes = []
        self.p6_war_emitters = []
        self.frontline_ppv = None
        self.sensor_recon = None
        self.sensor_fpv = None

        for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.SceneCapture2D):
            if not a:
                continue
            ts_sc = {str(t) for t in a.tags}
            if "Def_Sensor_Recon" in ts_sc:
                self.sensor_recon = a
            elif "Def_Sensor_FPV" in ts_sc:
                self.sensor_fpv = a

        ppvs = list(unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.PostProcessVolume))
        for a in ppvs:
            if a and "Def_Frontline_PPV" in {str(t) for t in a.tags}:
                self.frontline_ppv = a
                break
        if (not self.frontline_ppv) and ppvs:
            for a in ppvs:
                if a:
                    try:
                        if a.get_editor_property("unbound"):
                            self.frontline_ppv = a
                            break
                    except Exception:
                        pass
            if (not self.frontline_ppv) and ppvs[0]:
                self.frontline_ppv = ppvs[0]

        for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.DecalActor):
            if a and "Def_ScorchDecal" in {str(t) for t in a.tags}:
                self.pool_scorch_decals.append(a)
        self.pool_scorch_decals.sort(key=lambda x: x.get_actor_label())

        for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.Emitter):
            if not a:
                continue
            ts_em = {str(t) for t in a.tags}
            if "Def_VFX_Exp" in ts_em:
                self.pool_vfx_exp.append(a)
            elif "Def_FlareSmoke" in ts_em:
                self.pool_flare_smoke.append(a)
            elif "Def_P6_WarSmoke" in ts_em:
                self.p6_war_emitters.append(a)
            elif "Def_ArtyLingeringSmoke" in ts_em:
                self.pool_arty_lingering_smoke.append(a)
        self.p6_war_emitters.sort(key=lambda x: x.get_actor_label())
        self.pool_flare_smoke.sort(key=lambda x: x.get_actor_label())
        self.pool_arty_lingering_smoke.sort(key=lambda x: x.get_actor_label())

        for lt in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.PointLight):
            if not lt:
                continue
            ts_lt = {str(t) for t in lt.tags}
            if "Def_FlareLight" in ts_lt:
                try:
                    plc_f = lt.point_light_component
                    if plc_f:
                        plc_f.set_attenuation_radius(600.0)
                        plc_f.set_editor_property("cast_shadows", False)
                except Exception:
                    pass
                self.pool_flare_lights.append(lt)

        try:
            for nav_a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.RecastNavMesh):
                if nav_a:
                    try:
                        nav_a.set_editor_property("runtime_generation", unreal.RuntimeGenerationType.STATIC)
                    except Exception:
                        pass
        except Exception:
            pass
        self.pool_flare_lights.sort(key=lambda x: x.get_actor_label())

        for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.StaticMeshActor):
            if not a:
                continue
            ts = {str(t) for t in a.tags}
            if "DefPool" not in ts:
                continue
            if "Def_General" in ts:
                self.pool_general.append(a)
            elif "Def_Leader" in ts:
                self.pool_leader.append(a)
            elif "Def_Loiter" in ts:
                self.pool_loiter.append(a)
            elif "Def_FPV" in ts:
                self.pool_fpv.append(a)
            elif "Def_UGV" in ts:
                self.pool_ugv.append(a)
            elif "Def_BTR" in ts:
                self.pool_btr.append(a)
            elif "Def_USV" in ts:
                self.pool_usv.append(a)
            elif "Def_Boat" in ts:
                self.pool_boat.append(a)
            elif "Def_ArtyTruck" in ts:
                self.pool_arty_truck.append(a)
            elif "Def_ArtyGun" in ts:
                self.pool_arty_gun.append(a)
            elif "Def_Soldier" in ts:
                self.pool_soldier.append(a)
            elif "Def_EWDome" in ts:
                self.pool_ew.append(a)
            elif "Def_Tracer" in ts:
                self.pool_tracer.append(a)
            elif "Def_FlareCore" in ts:
                self.pool_flare_cores.append(a)
            elif "Def_FlareRayA" in ts:
                self.pool_flare_rays_a.append(a)
            elif "Def_FlareRayB" in ts:
                self.pool_flare_rays_b.append(a)
            elif "Def_GroundCrater" in ts:
                self.pool_ground_craters.append(a)
            elif "Def_ArtyHEFlip" in ts:
                self.pool_arty_flip.append(a)
            elif ("Def_BldgCrater" in ts) or ("Def_BreachRim" in ts):
                continue
            else:
                for r_key in self.pool_emp:
                    if f"Def_Emp_{r_key}" in ts:
                        self.pool_emp[r_key].append(a)
                        break
        self.pool_ground_craters.sort(key=lambda x: x.get_actor_label())
        self.pool_arty_flip.sort(key=lambda x: x.get_actor_label())
        self.pool_flare_cores.sort(key=lambda x: x.get_actor_label())
        self.pool_flare_rays_a.sort(key=lambda x: x.get_actor_label())
        self.pool_flare_rays_b.sort(key=lambda x: x.get_actor_label())
        if self.pool_flare_cores:
            s_fc = self.pool_flare_cores[0].static_mesh_component.get_world_scale()
            self.flare_core_base_scale = (float(s_fc.x), float(s_fc.y), float(s_fc.z))
        if self.pool_flare_rays_a:
            s_fa = self.pool_flare_rays_a[0].static_mesh_component.get_world_scale()
            self.flare_ray_a_base_scale = (float(s_fa.x), float(s_fa.y), float(s_fa.z))
        if self.pool_flare_rays_b:
            s_fb = self.pool_flare_rays_b[0].static_mesh_component.get_world_scale()
            self.flare_ray_b_base_scale = (float(s_fb.x), float(s_fb.y), float(s_fb.z))
        for af in self.pool_arty_flip:
            smc_f = getattr(af, "static_mesh_component", None)
            if smc_f and self.mat_arty_flip:
                try:
                    mid = smc_f.create_dynamic_material_instance(0, self.mat_arty_flip)
                    if mid:
                        self.arty_flip_mids[af] = mid
                except Exception:
                    pass

        # Lighting actors for smooth Morning / Day / Night interpolation
        self.sun_light = None
        self.sky_light = None
        self.fill_a = None
        self.fill_b = None
        self.fog_act = None
        self.skydome_act = None
        self.skydome_mid = None
        self._crimson_alpha = 0.0
        self._crimson_target = 0.0
        self._crimson_hold_t = 0.0
        self._barrage_fog_alpha = 0.0
        self._barrage_fog_target = 0.0
        self._barrage_fog_hold_t = 0.0
        self._atmo_step_acc = 0.0
        self._last_salvo_shells = 0
        for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.Actor):
            if not a:
                continue
            lbl = a.get_actor_label()
            if lbl == "Light Source":
                self.sun_light = a
            elif lbl == "SkyLight":
                self.sky_light = a
                try:
                    cb = unreal.load_asset("/Game/RealismPack/T_OvercastSky_Cubemap")
                    sc_c = a.get_component_by_class(unreal.SkyLightComponent)
                    if cb and sc_c:
                        sc_c.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
                        sc_c.set_cubemap(cb)
                        sc_c.set_editor_property("lower_hemisphere_is_solid_color", False)
                except Exception:
                    pass
            elif lbl == "Pripyat_SkyBounce_FillLight_A":
                self.fill_a = a
            elif lbl == "Pripyat_SkyBounce_FillLight_B":
                self.fill_b = a
            elif lbl == "Pripyat2009_Mist":
                self.fog_act = a
            elif lbl == "Pripyat2009_Overcast_SkyDome":
                self.skydome_act = a
                try:
                    smc_sky = a.get_component_by_class(unreal.StaticMeshComponent)
                    sky_mat = unreal.load_asset("/Game/Pripyat2009/Materials/M_Zone_SkyDome")
                    if smc_sky and sky_mat:
                        smc_sky.set_mobility(unreal.ComponentMobility.MOVABLE)
                        self.skydome_mid = smc_sky.create_dynamic_material_instance(0, sky_mat)
                except Exception:
                    self.skydome_mid = None

        self.tracer_mats = {
            "HUMAN": unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Warm"),
            "DRONE": unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Enemy"),
        }

        # Precompute roof Z & 2D footprint AABBs for all 48 buildings
        self.bldg_roof_z = {}
        self.bldg_boxes = {}
        for bk, bi in self.destr_eng.all_coords.items():
            gz = float(bi["building_center_ue4_cm"][2])
            max_z = max((float(r["ue4_loc_cm"][2]) for r in bi["actors"]), default=gz + 1200.0)
            self.bldg_roof_z[bk] = max_z + 210.0
            xs = [float(r["ue4_loc_cm"][0]) + self.sx for r in bi["actors"]]
            ys = [float(r["ue4_loc_cm"][1]) + self.sy for r in bi["actors"]]
            if xs and ys:
                self.bldg_boxes[bk] = (min(xs) - 320.0, max(xs) + 320.0, min(ys) - 320.0, max(ys) + 320.0)

        # Pre-bake 48x48 ground elevation grid ONCE (eliminates runtime PhysX line traces!)
        self.ground_grid = self._bake_ground_grid()
        self.destr_eng.lightweight_vfx_mode = True
        self.destr_eng.apply_defense_city_culling(strip_bldg_collision=(not self.fps_mode), sandbox_p6_mode=self.sandbox_p6_mode)
        try:
            self._apply_view_culling()
        except Exception as exc:
            print(f"[WARN] _apply_view_culling: {exc}")

        self.general_ai = dg_ai.DroneGeneralRL(seed=None)
        self.rng = random.Random()
        self.alife = alife_mod.PripyatALifeManager(self)
        self._viewport_hud_timer = 0.0

        os.makedirs(DRONE_FEED_DIR, exist_ok=True)
        self.coproc_addr = ("127.0.0.1", COPROC_PORT)
        self.coproc_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.coproc_sock.setblocking(False)
        self._rt_recon = unreal.RenderingLibrary.create_render_target2d(w_sim, 256, 144, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
        self._rt_fpv = unreal.RenderingLibrary.create_render_target2d(w_sim, 256, 192, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
        for _sa, _rt_t, _fov in ((self.sensor_recon, self._rt_recon, 65.0), (self.sensor_fpv, self._rt_fpv, 78.0)):
            if _sa and _sa.capture_component2d and _rt_t:
                _c2 = _sa.capture_component2d
                _c2.texture_target = _rt_t
                _c2.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR
                _c2.capture_every_frame = False
                _c2.capture_on_movement = False
                _c2.fov_angle = _fov
        self._sensor_timer = 0.0
        self._sensor_toggle = 0
        self._sensor_interval = 0.55
        self._sensor_seq = 0
        self.sensor_capture_ms = 0.0
        self._fast_sensor_only = False
        self.strike_teams = {}
        self.latest_neural_telemetry = {"recon": None, "fpv": None}
        self._drone_ignores = [
            a for a in (
                self.pool_general + self.pool_leader + self.pool_loiter
                + self.pool_fpv + self.pool_tracer + self.pool_soldier
            ) if a
        ]

        self.c_fpv = self.c_loiter = self.c_ugv = self.c_btr = self.c_usv = self.c_tracer = 0
        self.tracers = []
        self.snapshot_timer = 0.0
        self.static_sent = False
        self.static_timer = 0.0
        self.tod_current = "MORNING"
        self._tod_from = dict(TOD_PRESETS["MORNING"])
        self._tod_to = dict(TOD_PRESETS["MORNING"])
        self._tod_active = dict(TOD_PRESETS["MORNING"])
        self._tod_t = 1.0
        self._tod_dur = 1.0
        self._tod_step_acc = 0.0
        self._warm_frames = 0
        self._warm_actors = []

        self.hud_log = []
        self.best_day = 1
        self.general_unit = None
        self.arty_props = []
        self.kill_feed = _kft.KillFeedTracker()
        self.match_logger = _mtl.MatchTelemetryLogger()
        self.sim_time_scale = 1
        self._last_py_ms = 0.0

        self.reset_match()
        if self.fps_mode:
            import fps_player_ak47
            self.fps_player = fps_player_ak47.FirstPersonSoldierAK47(self)
            self.match_logger.start_new_match(self)

    def _bake_ground_grid(self):
        dx_step = (GRID_X1 - GRID_X0) / float(GRID_N - 1)
        dy_step = (GRID_Y1 - GRID_Y0) / float(GRID_N - 1)
        grid = []
        for ix in range(GRID_N):
            rx = GRID_X0 + ix * dx_step
            row = []
            for iy in range(GRID_N):
                ry = GRID_Y0 + iy * dy_step
                h = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(rx + self.sx, ry + self.sy, 2200.0 + self.sz),
                    unreal.Vector(rx + self.sx, ry + self.sy, -2200.0 + self.sz),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False, [], unreal.DrawDebugTrace.NONE, True,
                )
                gz = -45.0
                if h:
                    hz = float(h.to_tuple()[4].z) - self.sz
                    if -1100.0 <= hz <= 520.0:
                        gz = hz
                row.append(gz)
            grid.append(row)
        return grid

    def _fast_ground_z(self, x_w: float, y_w: float) -> float:
        rx = max(GRID_X0, min(GRID_X1, x_w - self.sx))
        ry = max(GRID_Y0, min(GRID_Y1, y_w - self.sy))
        fx = ((rx - GRID_X0) / (GRID_X1 - GRID_X0)) * (GRID_N - 1)
        fy = ((ry - GRID_Y0) / (GRID_Y1 - GRID_Y0)) * (GRID_N - 1)
        ix = min(GRID_N - 2, max(0, int(fx)))
        iy = min(GRID_N - 2, max(0, int(fy)))
        tx = fx - ix
        ty = fy - iy
        z00 = self.ground_grid[ix][iy]
        z10 = self.ground_grid[ix + 1][iy]
        z01 = self.ground_grid[ix][iy + 1]
        z11 = self.ground_grid[ix + 1][iy + 1]
        z = (z00 * (1 - tx) + z10 * tx) * (1 - ty) + (z01 * (1 - tx) + z11 * tx) * ty
        return z + self.sz

    def _log(self, msg_ru: str):
        self.hud_log.append(msg_ru)
        if len(self.hud_log) > 8:
            self.hud_log = self.hud_log[-8:]
        unreal.SystemLibrary.print_string(self.w_sim, msg_ru, True, False, unreal.LinearColor(0.98, 0.88, 0.32, 1.0), 4.5)

    @staticmethod
    def _set_actor_vis(act, visible: bool):
        if not act:
            return
        act.set_actor_hidden_in_game(not visible)
        for attr in ("static_mesh_component", "skeletal_mesh_component"):
            comp = getattr(act, attr, None)
            if comp:
                comp.set_visibility(visible, True)
                break

    def _hide(self, act):
        self._set_actor_vis(act, False)

    def _apply_view_culling(self):
        """Prunes distant debris/grass/prop draw calls & foliage shadows while keeping tall Pripyat buildings intact."""
        wing_actors = {
            act
            for grp in self.destr_eng.bldg_wing_actors.values()
            for act, _ in (grp.get("facades", []) + grp.get("cores", []))
            if act
        }
        for act in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.Actor):
            if not act or (act in wing_actors):
                continue
            tags = {str(t) for t in act.tags}
            nm = act.get_name()
            if (
                ("DefPool" in tags)
                or ("DefFPS" in tags)
                or ("Def_BreachRim" in tags)
                or ("Def_ScorchDecal" in tags)
                or ("Def_P6_WarSmoke" in tags)
                or ("Def_Frontline_PPV" in tags)
                or nm.startswith("Def_")
                or nm.startswith("_Tmp")
            ):
                continue
            if ("LMChunk" in tags) or ("SDChunk" in tags) or ("DBChunk" in tags):
                if self.sandbox_p6_mode:
                    for smc in act.get_components_by_class(unreal.StaticMeshComponent):
                        if smc.get_editor_property("mobility") == unreal.ComponentMobility.MOVABLE:
                            smc.set_editor_property("cast_shadow", False)
                            smc.set_cull_distance(65000.0)
                continue
            if ("VFX60Pool" in tags) or nm.startswith("VFX60_"):
                self._hide(act)
                for smc in act.get_components_by_class(unreal.StaticMeshComponent):
                    smc.set_editor_property("cast_shadow", False)
                continue

            fp_str = str(act.get_folder_path())
            for smc in act.get_components_by_class(unreal.StaticMeshComponent):
                if smc.get_editor_property("mobility") != unreal.ComponentMobility.MOVABLE:
                    continue
                if isinstance(smc, unreal.InstancedStaticMeshComponent):
                    smc.set_editor_property("cast_shadow", False)
                    smc.set_cull_distances(14000, 22000)
                    continue
                if ("Destr_" in nm) or ("Destructible" in fp_str):
                    smc.set_editor_property("cast_shadow", False)
                    smc.set_cull_distance(26000.0)
                elif nm.startswith("Pripyat_Trees_S"):
                    smc.set_editor_property("cast_shadow", False)
                    smc.set_cull_distance(32000.0 if self.sandbox_p6_mode else 42000.0)
                elif nm.startswith("Pripyat_Grass_S"):
                    smc.set_editor_property("cast_shadow", False)
                    smc.set_cull_distance(16000.0)
                elif (not nm.startswith("Pripyat_City_S")) and ("SkyDome" not in nm) and (not nm.startswith("BC2_")):
                    sm = smc.get_editor_property("static_mesh")
                    if sm:
                        rad = float(getattr(sm.get_bounds(), "sphere_radius", 1000.0) or 1000.0) * max(
                            abs(smc.get_world_scale().x), 1.0
                        )
                        if rad < 150.0:
                            smc.set_editor_property("cast_shadow", False)
                            smc.set_cull_distance(5000.0)
                        elif rad < 700.0:
                            smc.set_editor_property("cast_shadow", False)
                            smc.set_cull_distance(16000.0)

    def _show(self, act):
        self._set_actor_vis(act, True)

    @staticmethod
    def _lerp_c3(c0, c1, a):
        return (c0[0] + (c1[0] - c0[0]) * a, c0[1] + (c1[1] - c0[1]) * a, c0[2] + (c1[2] - c0[2]) * a)

    def _apply_tod_dict(self, p):
        self._tod_active = p
        try:
            if self.sun_light:
                self.sun_light.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=p["pitch"], yaw=p["yaw"]), False)
                lc = self.sun_light.get_component_by_class(unreal.DirectionalLightComponent)
                if lc:
                    lc.set_intensity(p["sun_int"])
                    sc = p["sun_col"]
                    lc.set_light_color(unreal.LinearColor(sc[0], sc[1], sc[2], 1.0), True)
        except Exception:
            pass
        try:
            if self.sky_light:
                sc_c = self.sky_light.get_component_by_class(unreal.SkyLightComponent)
                if sc_c:
                    sc_c.set_intensity(p["sky_int"])
                    skc = p["sky_col"]
                    sc_c.set_light_color(unreal.LinearColor(skc[0], skc[1], skc[2], 1.0))
        except Exception:
            pass
        for fl, fval in ((self.fill_a, p["fill_int"]), (self.fill_b, 0.0)):
            try:
                if fl:
                    fc = fl.get_component_by_class(unreal.DirectionalLightComponent)
                    if fc:
                        fc.set_intensity(fval)
            except Exception:
                pass
        try:
            if self.fog_act:
                fg = self.fog_act.get_component_by_class(unreal.ExponentialHeightFogComponent)
                if fg:
                    fc = p["fog_col"]
                    fg.set_fog_inscattering_color(unreal.LinearColor(fc[0], fc[1], fc[2], 1.0))
                    fg.set_fog_density(p["fog_den"])
        except Exception:
            pass
        if (getattr(self, "_crimson_alpha", 0.0) > 0.001) or (getattr(self, "_barrage_fog_alpha", 0.0) > 0.001):
            self._apply_barrage_atmosphere_overlay()

    def _apply_barrage_atmosphere_overlay(self, force_reset: bool = False):
        p = getattr(self, "_tod_active", None) or TOD_PRESETS.get(getattr(self, "tod_current", "DAY"), TOD_PRESETS["DAY"])
        ca = 0.0 if force_reset else max(0.0, min(1.0, float(getattr(self, "_crimson_alpha", 0.0))))
        fa = 0.0 if force_reset else max(0.0, min(1.0, float(getattr(self, "_barrage_fog_alpha", 0.0))))

        if getattr(self, "skydome_mid", None):
            try:
                sky_c = self._lerp_c3((0.68, 0.70, 0.67), (1.48, 0.24, 0.17), ca)
                self.skydome_mid.set_vector_parameter_value(
                    unreal.Name("SkyTint"),
                    unreal.LinearColor(sky_c[0], sky_c[1], sky_c[2], 1.0),
                )
            except Exception:
                pass

        try:
            if self.sky_light:
                sc_c = self.sky_light.get_component_by_class(unreal.SkyLightComponent)
                if sc_c:
                    sk_c = self._lerp_c3(p["sky_col"], (1.18, 0.25, 0.18), ca)
                    sc_c.set_intensity(float(p["sky_int"]) * (1.0 + 0.14 * ca))
                    sc_c.set_light_color(unreal.LinearColor(sk_c[0], sk_c[1], sk_c[2], 1.0))
        except Exception:
            pass

        try:
            if self.sun_light:
                lc = self.sun_light.get_component_by_class(unreal.DirectionalLightComponent)
                if lc:
                    sn_c = self._lerp_c3(p["sun_col"], (1.06, 0.42, 0.30), ca * 0.85)
                    lc.set_light_color(unreal.LinearColor(sn_c[0], sn_c[1], sn_c[2], 1.0), True)
        except Exception:
            pass

        try:
            if self.fog_act:
                fg = self.fog_act.get_component_by_class(unreal.ExponentialHeightFogComponent)
                if fg:
                    base_den = float(p["fog_den"])
                    base_fc = p["fog_col"]
                    den = base_den + (0.030 * fa) + (0.0025 * ca * (1.0 - fa))
                    start_dist = 3800.0 * (1.0 - 0.90 * fa)
                    falloff = 0.16 - 0.075 * fa
                    ash_fc = self._lerp_c3(base_fc, (0.50, 0.49, 0.47), min(1.0, fa * 1.15))
                    fin_fc = self._lerp_c3(ash_fc, (0.68, 0.22, 0.17), ca * (0.65 + 0.35 * fa))
                    fg.set_fog_density(den)
                    fg.set_start_distance(start_dist)
                    fg.set_fog_height_falloff(falloff)
                    fg.set_fog_inscattering_color(unreal.LinearColor(fin_fc[0], fin_fc[1], fin_fc[2], 1.0))
                    try:
                        fg.set_editor_property("enable_volumetric_fog", False)
                    except Exception:
                        pass
        except Exception:
            pass

    def register_artillery_shell_impact(self, imp_xyz, salvo_shells: int = 2):
        """Escalates Crimson Sky (5-12 shells) & slowly dissipating District Fog (10-12 shells) without FPS hit."""
        n_sh = int(salvo_shells)
        self._last_salvo_shells = n_sh
        if n_sh >= 5:
            if n_sh <= 9:
                self._crimson_target = min(0.82, max(self._crimson_target, 0.38) + 0.18)
                self._crimson_hold_t = max(self._crimson_hold_t, 10.0)
            else:
                self._crimson_target = min(1.0, max(self._crimson_target, 0.46) + 0.18)
                self._crimson_hold_t = max(self._crimson_hold_t, 12.5)
        if n_sh >= 10:
            self._barrage_fog_target = min(1.0, max(self._barrage_fog_target, 0.34) + 0.15)
            self._barrage_fog_hold_t = max(self._barrage_fog_hold_t, 8.5)

    def _tick_barrage_atmosphere(self, dt: float):
        if self.active_lingering_smokes:
            rem_smk = []
            for it in self.active_lingering_smokes:
                it["rem"] -= dt
                if it["rem"] <= 0.0:
                    try:
                        psc = it["em"].particle_system_component
                        if psc:
                            psc.deactivate_system()
                    except Exception:
                        pass
                else:
                    rem_smk.append(it)
            self.active_lingering_smokes = rem_smk

        was_active = (self._crimson_alpha > 1e-4) or (self._barrage_fog_alpha > 1e-4) or (self._crimson_target > 1e-4) or (self._barrage_fog_target > 1e-4)
        if not was_active:
            return

        if self._crimson_alpha < self._crimson_target:
            self._crimson_alpha = min(self._crimson_target, self._crimson_alpha + dt * 0.55)
        elif self._crimson_hold_t > 0.0:
            self._crimson_hold_t = max(0.0, self._crimson_hold_t - dt)
        else:
            self._crimson_target = 0.0
            self._crimson_alpha = max(0.0, self._crimson_alpha - dt / 14.0)

        if self._barrage_fog_alpha < self._barrage_fog_target:
            self._barrage_fog_alpha = min(self._barrage_fog_target, self._barrage_fog_alpha + dt * 0.42)
        elif self._barrage_fog_hold_t > 0.0:
            self._barrage_fog_hold_t = max(0.0, self._barrage_fog_hold_t - dt)
        else:
            self._barrage_fog_target = 0.0
            self._barrage_fog_alpha = max(0.0, self._barrage_fog_alpha - dt / 38.0)

        self._atmo_step_acc += dt
        settled = (self._crimson_alpha <= 1e-4) and (self._barrage_fog_alpha <= 1e-4) and (self._crimson_target <= 1e-4) and (self._barrage_fog_target <= 1e-4)
        if self._atmo_step_acc >= 0.10 or settled:
            self._atmo_step_acc = 0.0
            self._apply_barrage_atmosphere_overlay(force_reset=settled)

    def apply_time_of_day(self, phase: str, instant: bool = False):
        if phase not in TOD_PRESETS:
            phase = "DAY"
        self.tod_current = phase
        target = dict(TOD_PRESETS[phase])
        if instant:
            self._tod_from = dict(target)
            self._tod_to = dict(target)
            self._tod_t = 1.0
            self._tod_dur = 1.0
            self._apply_tod_dict(target)
        else:
            self._tod_from = dict(self._tod_active)
            self._tod_to = target
            self._tod_t = 0.0
            self._tod_dur = 3.5

    def _tick_tod(self, dt: float):
        if self._tod_t >= self._tod_dur:
            return
        self._tod_t = min(self._tod_dur, self._tod_t + dt)
        self._tod_step_acc += dt
        if self._tod_step_acc < 0.10 and self._tod_t < self._tod_dur:
            return
        self._tod_step_acc = 0.0
        a = min(1.0, self._tod_t / max(0.05, self._tod_dur))
        f, t = self._tod_from, self._tod_to
        blend = {
            "pitch": f["pitch"] + (t["pitch"] - f["pitch"]) * a,
            "yaw": f["yaw"] + (t["yaw"] - f["yaw"]) * a,
            "sun_col": self._lerp_c3(f["sun_col"], t["sun_col"], a),
            "sun_int": f["sun_int"] + (t["sun_int"] - f["sun_int"]) * a,
            "sky_col": self._lerp_c3(f["sky_col"], t["sky_col"], a),
            "sky_int": f["sky_int"] + (t["sky_int"] - f["sky_int"]) * a,
            "fill_int": f["fill_int"] + (t["fill_int"] - f["fill_int"]) * a,
            "fog_col": self._lerp_c3(f["fog_col"], t["fog_col"], a),
            "fog_den": f["fog_den"] + (t["fog_den"] - f["fog_den"]) * a,
        }
        self._apply_tod_dict(blend)

    def _hide_all_pools(self):
        pools = [
            self.pool_general, self.pool_leader, self.pool_loiter, self.pool_fpv,
            self.pool_ugv, self.pool_btr, self.pool_usv, self.pool_boat,
            self.pool_arty_truck, self.pool_arty_gun, self.pool_soldier,
            self.pool_ew, self.pool_tracer, self.pool_flare_cores,
            self.pool_flare_rays_a, self.pool_flare_rays_b,
            self.pool_ground_craters, self.pool_arty_flip,
        ] + list(self.pool_emp.values())
        for grp in pools:
            for a in grp:
                self._hide(a)
        for lt in self.pool_flare_lights:
            try:
                plc = lt.point_light_component
                if plc:
                    plc.set_intensity(0.0)
                lt.set_actor_hidden_in_game(True)
            except Exception:
                pass
        for em_f in self.pool_flare_smoke:
            try:
                em_f.particle_system_component.deactivate_system()
                em_f.set_actor_location(unreal.Vector(-85000.0, 420000.0, -4000.0), False, False)
            except Exception:
                pass
        for em_as in getattr(self, "pool_arty_lingering_smoke", []):
            try:
                em_as.particle_system_component.deactivate_system()
                em_as.set_actor_location(unreal.Vector(-85000.0, 420000.0, -4000.0), False, False)
            except Exception:
                pass
        self.active_lingering_smokes = []
        self.c_arty_lingering_smoke = 0
        self._crimson_alpha = 0.0
        self._crimson_target = 0.0
        self._crimson_hold_t = 0.0
        self._barrage_fog_alpha = 0.0
        self._barrage_fog_target = 0.0
        self._barrage_fog_hold_t = 0.0
        self._atmo_step_acc = 0.0
        self._last_salvo_shells = 0
        self._apply_barrage_atmosphere_overlay(force_reset=True)
        for da in self.pool_scorch_decals:
            da.set_actor_hidden_in_game(True)
            dc = da.get_component_by_class(unreal.DecalComponent)
            if dc:
                dc.set_visibility(False, True)
        self.c_scorch_decal = 0
        self.c_ground_crater = 0
        self.c_arty_flip = 0
        self.active_arty_flips = []

    def spawn_scorch_decal(self, loc_xyz, norm_xyz=(0.0, 0.0, 1.0), radius_cm: float = 360.0):
        """Stamps a pooled zero-polygon crater/soot DeferredDecal onto ground, roof, or building wall."""
        if not self.pool_scorch_decals:
            return
        act = self.pool_scorch_decals[self.c_scorch_decal % len(self.pool_scorch_decals)]
        self.c_scorch_decal += 1
        nx, ny, nz = float(norm_xyz[0]), float(norm_xyz[1]), float(norm_xyz[2])
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl < 1e-4:
            nx, ny, nz = 0.0, 0.0, 1.0
        else:
            nx, ny, nz = nx / nl, ny / nl, nz / nl

        base_rot = unreal.MathLibrary.make_rot_from_x(unreal.Vector(-nx, -ny, -nz))
        roll_deg = float(self.rng.uniform(0.0, 360.0)) if hasattr(self, "rng") else 0.0
        rot = unreal.Rotator(roll_deg, base_rot.pitch, base_rot.yaw)
        act.set_actor_hidden_in_game(False)
        dc = act.get_component_by_class(unreal.DecalComponent)
        if dc:
            r_val = float(max(120.0, min(780.0, radius_cm)))
            dc.set_editor_property("decal_size", unreal.Vector(220.0, r_val, r_val))
            dc.set_visibility(True, True)
        act.set_actor_location_and_rotation(
            unreal.Vector(float(loc_xyz[0]), float(loc_xyz[1]), float(loc_xyz[2])),
            rot,
            False,
            True,
        )

    def spawn_artillery_ground_crater(self, loc_xyz, norm_xyz=(0.0, 0.0, 1.0), diameter_cm: float = 730.0):
        """Places a pooled 3D S.T.A.L.K.E.R.-style ground crater mesh + matching outer blast-soot decal."""
        nx, ny, nz = float(norm_xyz[0]), float(norm_xyz[1]), float(norm_xyz[2])
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl < 1e-4:
            nx, ny, nz = 0.0, 0.0, 1.0
        else:
            nx, ny, nz = nx / nl, ny / nl, nz / nl
        if nz < 0.0:
            nx, ny, nz = -nx, -ny, -nz

        if self.pool_ground_craters:
            act = self.pool_ground_craters[self.c_ground_crater % len(self.pool_ground_craters)]
            self.c_ground_crater += 1
            align_rot = unreal.MathLibrary.make_rot_from_z(unreal.Vector(nx, ny, nz))
            spin_deg = float(self.rng.uniform(0.0, 360.0)) if hasattr(self, "rng") else 0.0
            rot = unreal.MathLibrary.compose_rotators(unreal.Rotator(0.0, 0.0, spin_deg), align_rot)
            sc = max(0.55, float(diameter_cm) / 730.0)
            ax_jit = float(self.rng.uniform(0.95, 1.05)) if hasattr(self, "rng") else 1.0
            z_jit = float(self.rng.uniform(0.92, 1.08)) if hasattr(self, "rng") else 1.0
            act.set_actor_scale3d(unreal.Vector(sc * ax_jit, sc / ax_jit, sc * z_jit))
            act.set_actor_location_and_rotation(
                unreal.Vector(float(loc_xyz[0]), float(loc_xyz[1]), float(loc_xyz[2])),
                rot,
                False,
                True,
            )
            self._show(act)
        self.spawn_scorch_decal(loc_xyz, (nx, ny, nz), radius_cm=float(diameter_cm) * 0.56)

    def spawn_artillery_he_explosion(self, imp_xyz, norm_xyz, fl_z, is_bldg_hit: bool = False, scale_mul: float = 1.0, salvo_shells: int = 2):
        """Plays open-source CC0 64-frame GPU-interpolated HE detonation + 3-tier smoke escalation."""
        ix, iy, iz = float(imp_xyz[0]), float(imp_xyz[1]), float(imp_xyz[2])
        nx, ny, nz = float(norm_xyz[0]), float(norm_xyz[1]), float(norm_xyz[2])
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl < 1e-4:
            nx, ny, nz = 0.0, 0.0, 1.0
        else:
            nx, ny, nz = nx / nl, ny / nl, nz / nl

        n_sh = int(salvo_shells)
        smoke_tier = 1 if n_sh <= 4 else (2 if n_sh <= 9 else 3)

        de = getattr(self, "destr_eng", None)
        cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        cam_dist = math.hypot(cam_l.x - ix, cam_l.y - iy)
        if de:
            de._schedule_camera_shake(ix, iy, iz, cam_l, strength=(0.82 if smoke_tier == 1 else (1.05 if smoke_tier == 2 else 1.25)))
            if cam_dist < 22000.0 and getattr(de, "flash_light", None):
                de.flash_light.set_actor_hidden_in_game(False)
                de.flash_light.set_actor_location(unreal.Vector(ix + nx * 160.0, iy + ny * 160.0, iz + 200.0), False, True)
                de.flash_light.point_light_component.set_intensity(42000.0 * scale_mul)
                de.flash_timer = 0.18

        if not self.pool_arty_flip:
            if de:
                de.spawn_detonation_vfx((ix, iy, iz), fl_z, scale_mul=scale_mul, emit_rising_plume=(smoke_tier >= 2))
            return

        wvx = float(getattr(de, "wind_vx", 2350.0)) if de else 2350.0
        wvy = float(getattr(de, "wind_vy", -1750.0)) if de else -1750.0
        tier_sc = 0.90 if smoke_tier == 1 else (1.04 if smoke_tier == 2 else 1.15)
        tex_pri = self.tex_arty_flip_c if (self.tex_arty_flip_c and (self.c_arty_flip % 2 == 1)) else (self.tex_arty_flip_a or self.tex_arty_flip_b)
        tex_sec = self.tex_arty_flip_b or self.tex_arty_flip_c or self.tex_arty_flip_a

        layers = [
            {
                "tex": tex_pri,
                "delay": 0.0,
                "frame_start": 3.0,
                "frame_pow": 0.56,
                "x": ix + nx * 145.0,
                "y": iy + ny * 145.0,
                "z": max(float(fl_z) + 135.0, iz + 75.0),
                "vx": nx * (260.0 if is_bldg_hit else 85.0) + wvx * 0.08,
                "vy": ny * (260.0 if is_bldg_hit else 85.0) + wvy * 0.08,
                "vz": 410.0,
                "sc0": 9.8 * scale_mul * tier_sc,
                "sc1": 23.0 * scale_mul * tier_sc,
                "dur": 1.80 if smoke_tier == 1 else (1.95 if smoke_tier == 2 else 2.08),
                "flash_peak": 4.2,
                "tint": unreal.LinearColor(0.88, 0.84, 0.80, 1.0),
                "smoke_mul": 0.85,
                "alpha_mul": 0.92 if smoke_tier == 1 else 0.96,
                "roll": float(self.rng.uniform(-9.0, 9.0)),
            },
            {
                "tex": tex_sec,
                "delay": 0.03,
                "frame_start": 10.0,
                "frame_pow": 0.60,
                "x": ix + nx * 245.0,
                "y": iy + ny * 245.0,
                "z": max(float(fl_z) + 175.0, iz + 125.0),
                "vx": nx * (490.0 if is_bldg_hit else 160.0) + wvx * 0.12,
                "vy": ny * (490.0 if is_bldg_hit else 160.0) + wvy * 0.12,
                "vz": max(210.0, nz * 310.0 + 250.0),
                "sc0": 10.4 * scale_mul * tier_sc,
                "sc1": 25.0 * scale_mul * tier_sc,
                "dur": 2.15 if smoke_tier == 1 else (2.45 if smoke_tier == 2 else 2.65),
                "flash_peak": 2.4,
                "tint": unreal.LinearColor(0.72, 0.68, 0.64, 1.0),
                "smoke_mul": 0.80,
                "alpha_mul": 0.85 if smoke_tier == 1 else 0.94,
                "roll": float(self.rng.uniform(-14.0, 14.0)),
            },
        ]
        if smoke_tier >= 2:
            layers.append({
                "tex": self.tex_arty_flip_d_smoke or self.tex_arty_flip_b or self.tex_arty_flip_a,
                "delay": 0.14 if smoke_tier == 2 else 0.12,
                "frame_start": 8.0 if smoke_tier == 2 else 6.0,
                "frame_pow": 0.72 if smoke_tier == 2 else 0.78,
                "x": ix + nx * 195.0,
                "y": iy + ny * 195.0,
                "z": max(float(fl_z) + 210.0, iz + 165.0),
                "vx": nx * (220.0 if is_bldg_hit else 90.0) + wvx * (0.22 if smoke_tier == 2 else 0.26),
                "vy": ny * (220.0 if is_bldg_hit else 90.0) + wvy * (0.22 if smoke_tier == 2 else 0.26),
                "vz": 320.0 if smoke_tier == 2 else 385.0,
                "sc0": (12.0 if smoke_tier == 2 else 13.8) * scale_mul,
                "sc1": (30.0 if smoke_tier == 2 else 36.5) * scale_mul,
                "dur": 4.20 if smoke_tier == 2 else 5.40,
                "flash_peak": 0.35 if smoke_tier == 2 else 0.40,
                "tint": unreal.LinearColor(0.46, 0.44, 0.42, 1.0) if smoke_tier == 2 else unreal.LinearColor(0.38, 0.36, 0.35, 1.0),
                "smoke_mul": 0.92 if smoke_tier == 2 else 0.95,
                "alpha_mul": 0.90 if smoke_tier == 2 else 0.95,
                "roll": float(self.rng.uniform(-18.0, 18.0)),
            })

        for lyr in layers:
            af = self.pool_arty_flip[self.c_arty_flip % len(self.pool_arty_flip)]
            self.c_arty_flip += 1
            self.active_arty_flips = [it for it in self.active_arty_flips if it["act"] != af]
            mid = self.arty_flip_mids.get(af)
            a_pk = float(lyr.get("alpha_mul", 0.96))
            if mid:
                if lyr["tex"]:
                    mid.set_texture_parameter_value(unreal.Name("FlipbookTex"), lyr["tex"])
                mid.set_vector_parameter_value(unreal.Name("SmokeTint"), lyr["tint"])
                mid.set_scalar_parameter_value(unreal.Name("SmokeTintMul"), float(lyr["smoke_mul"]))
                mid.set_scalar_parameter_value(unreal.Name("Frame"), float(lyr["frame_start"]))
                mid.set_scalar_parameter_value(unreal.Name("FlashBoost"), float(lyr["flash_peak"]))
                mid.set_scalar_parameter_value(unreal.Name("AlphaMul"), a_pk)
            af.static_mesh_component.set_world_scale3d(unreal.Vector(1.0, lyr["sc0"], lyr["sc0"]))
            rot = de._face_camera_rot(lyr["x"], lyr["y"], lyr["z"], cam_l, lyr["roll"]) if de else unreal.Rotator(lyr["roll"], 0.0, 0.0)
            af.set_actor_location_and_rotation(unreal.Vector(lyr["x"], lyr["y"], lyr["z"]), rot, False, True)
            if lyr["delay"] <= 0.0:
                self._show(af)
            else:
                self._hide(af)
            self.active_arty_flips.append({
                "act": af,
                "mid": mid,
                "delay": lyr["delay"],
                "frame_start": lyr["frame_start"],
                "frame_pow": lyr["frame_pow"],
                "flash_peak": lyr["flash_peak"],
                "alpha_peak": a_pk,
                "t": 0.0,
                "dur": lyr["dur"],
                "x": lyr["x"],
                "y": lyr["y"],
                "z": lyr["z"],
                "vx": lyr["vx"],
                "vy": lyr["vy"],
                "vz": lyr["vz"],
                "sc0": lyr["sc0"],
                "sc1": lyr["sc1"],
                "roll": lyr["roll"],
                "shown": (lyr["delay"] <= 0.0),
            })

        # Tier-escalated pooled SubUV plumes, crater lingering smoke & concrete shards (zero SpawnActor!)
        if de:
            n_puffs = 1 if smoke_tier == 1 else (2 if cam_dist < 18000.0 else 1)
            n_shards = (3 if cam_dist < 16000.0 else 1) if smoke_tier == 1 else (5 if cam_dist < 16000.0 else (2 if cam_dist < 32000.0 else 0))
            for _ in range(n_puffs):
                if len(de.active_smokes) >= 18:
                    old_s = de.active_smokes.pop(0)
                    if old_s.get("act"):
                        de._hide(old_s["act"])
                ang = float(self.rng.uniform(0.0, 2.0 * math.pi))
                de._spawn_smoke_puff(
                    x=ix + nx * 180.0 + math.cos(ang) * 210.0,
                    y=iy + ny * 180.0 + math.sin(ang) * 210.0,
                    z=max(float(fl_z) + 190.0, iz),
                    vx=nx * 360.0 + math.cos(ang) * 320.0 + wvx * 0.10,
                    vy=ny * 360.0 + math.sin(ang) * 320.0 + wvy * 0.10,
                    vz=165.0,
                    sc0=4.8 * scale_mul,
                    sc1=12.8 * scale_mul,
                    dur=(2.4 if smoke_tier == 1 else 3.2),
                    is_dust=True,
                    cam_l=cam_l,
                )
            if smoke_tier >= 2:
                n_cols = 1 if smoke_tier == 2 else 2
                max_smk = 22 if smoke_tier == 2 else 24
                for idx_c in range(n_cols):
                    if len(de.active_smokes) >= max_smk:
                        old_s = de.active_smokes.pop(0)
                        if old_s.get("act"):
                            de._hide(old_s["act"])
                    ang_c = float(self.rng.uniform(0.0, 2.0 * math.pi))
                    de._spawn_smoke_puff(
                        x=ix + math.cos(ang_c) * (120.0 + 160.0 * idx_c),
                        y=iy + math.sin(ang_c) * (120.0 + 160.0 * idx_c),
                        z=max(float(fl_z) + 230.0, iz + 140.0),
                        vx=wvx * 0.16 + math.cos(ang_c) * 90.0,
                        vy=wvy * 0.16 + math.sin(ang_c) * 90.0,
                        vz=(230.0 if smoke_tier == 2 else 275.0),
                        sc0=(6.8 if smoke_tier == 2 else 8.2) * scale_mul,
                        sc1=(21.0 if smoke_tier == 2 else 27.5) * scale_mul,
                        dur=(10.5 if smoke_tier == 2 else 16.5),
                        is_dust=False,
                        cam_l=cam_l,
                    )
            for _ in range(n_shards):
                if len(de.active_shards) >= 28:
                    old_sh = de.active_shards.pop(0)
                    if old_sh.get("act"):
                        de._hide(old_sh["act"])
                sh_act = de._alloc(de.pool_shard, "c_shard")
                if not sh_act:
                    continue
                de.active_shards = [s for s in de.active_shards if s["act"] != sh_act]
                de._show(sh_act)
                ang = float(self.rng.uniform(0.0, 2.0 * math.pi))
                spd = float(self.rng.uniform(450.0, 1150.0)) * scale_mul
                de.active_shards.append({
                    "act": sh_act, "slot": de.c_shard,
                    "x": ix + nx * 90.0 + math.cos(ang) * 110.0,
                    "y": iy + ny * 90.0 + math.sin(ang) * 110.0,
                    "z": max(float(fl_z) + 55.0, iz),
                    "vx": nx * spd * 0.65 + math.cos(ang) * spd * 0.55,
                    "vy": ny * spd * 0.65 + math.sin(ang) * spd * 0.55,
                    "vz": float(self.rng.uniform(280.0, 920.0)) * scale_mul,
                    "z_fl": float(fl_z) + float(self.rng.uniform(14.0, 34.0)),
                    "rx": float(self.rng.uniform(0, 360)), "ry": float(self.rng.uniform(0, 360)), "rz": float(self.rng.uniform(0, 360)),
                    "vrx": float(self.rng.uniform(-420, 420)), "vry": float(self.rng.uniform(-420, 420)), "vrz": float(self.rng.uniform(-420, 420)),
                    "bounces": 0, "age": 0.0,
                })

        if smoke_tier >= 2 and getattr(self, "pool_arty_lingering_smoke", None):
            min_sep_sq = 650.0 * 650.0
            too_close = False
            for it_l in self.active_lingering_smokes:
                if (it_l["x"] - ix) ** 2 + (it_l["y"] - iy) ** 2 < min_sep_sq:
                    it_l["rem"] = max(it_l["rem"], 12.0 if smoke_tier == 2 else 24.0)
                    too_close = True
                    break
            if not too_close:
                em_l = self.pool_arty_lingering_smoke[self.c_arty_lingering_smoke % len(self.pool_arty_lingering_smoke)]
                self.c_arty_lingering_smoke += 1
                self.active_lingering_smokes = [it_l for it_l in self.active_lingering_smokes if it_l["em"] != em_l]
                em_l.set_actor_hidden_in_game(False)
                em_l.set_actor_location(unreal.Vector(ix, iy, max(float(fl_z) + 25.0, iz)), False, True)
                sc_xy = 1.30 if smoke_tier == 2 else 2.05
                sc_z = 1.45 if smoke_tier == 2 else 2.30
                em_l.set_actor_scale3d(unreal.Vector(sc_xy, sc_xy, sc_z))
                try:
                    psc_l = em_l.particle_system_component
                    if psc_l:
                        psc_l.deactivate_system()
                        psc_l.activate(True)
                except Exception:
                    pass
                self.active_lingering_smokes.append({
                    "em": em_l,
                    "x": ix,
                    "y": iy,
                    "rem": 12.0 if smoke_tier == 2 else 24.0,
                })

    def _tick_artillery_he_explosions(self, dt: float) -> None:
        if not self.active_arty_flips:
            return
        n_frame = getattr(self, "_name_frame", None)
        if n_frame is None:
            n_frame = unreal.Name("Frame")
            self._name_frame = n_frame
            self._name_flash = unreal.Name("FlashBoost")
            self._name_alpha = unreal.Name("AlphaMul")
        n_flash = self._name_flash
        n_alpha = self._name_alpha
        self._arty_flip_fidx = (getattr(self, "_arty_flip_fidx", 0) + 1) & 0xFFFF
        fl_fidx = self._arty_flip_fidx
        fl_stride = 2 if len(self.active_arty_flips) > 3 else 1
        cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        de = getattr(self, "destr_eng", None)
        rem = []
        for idx_f, it in enumerate(self.active_arty_flips):
            just_shown = False
            if it["delay"] > 0.0:
                it["delay"] -= dt
                if it["delay"] <= 0.0 and (not it["shown"]):
                    it["shown"] = True
                    self._show(it["act"])
                    just_shown = True
                else:
                    rem.append(it)
                    continue

            if not just_shown:
                it["t"] += dt
            prog = min(1.0, it["t"] / max(0.05, it["dur"]))
            if prog >= 1.0:
                self._hide(it["act"])
                continue

            damp_xy = max(0.0, 1.0 - 1.10 * dt)
            damp_z = max(0.0, 1.0 - 0.45 * dt)
            it["vx"] *= damp_xy
            it["vy"] *= damp_xy
            it["vz"] *= damp_z
            it["x"] += it["vx"] * dt
            it["y"] += it["vy"] * dt
            it["z"] += it["vz"] * dt

            if just_shown or fl_stride == 1 or ((idx_f + fl_fidx) % fl_stride == 0):
                sc = it["sc0"] + (it["sc1"] - it["sc0"]) * (1.0 - (1.0 - prog) ** 2.2)
                f0 = float(it.get("frame_start", 3.0))
                fp = float(it.get("frame_pow", 0.56))
                frame = min(63.0, f0 + (63.0 - f0) * (prog ** fp))
                f_pk = float(it.get("flash_peak", 4.2))
                flash = f_pk * (max(0.0, 1.0 - prog / 0.22) ** 2.0) + 0.22
                a_pk = float(it.get("alpha_peak", 0.96))
                alpha = a_pk if prog < 0.72 else max(0.0, a_pk * (1.0 - (prog - 0.72) / 0.28))

                rot = de._face_camera_rot(it["x"], it["y"], it["z"], cam_l, it["roll"]) if de else unreal.Rotator(it["roll"], 0.0, 0.0)
                act = it["act"]
                act.set_actor_location_and_rotation(unreal.Vector(it["x"], it["y"], it["z"]), rot, False, True)
                if act.static_mesh_component:
                    act.static_mesh_component.set_world_scale3d(unreal.Vector(1.0, sc, sc))
                mid = it.get("mid")
                if mid:
                    fr_i = int(frame)
                    if fr_i != it.get("_last_fr", -1):
                        it["_last_fr"] = fr_i
                        mid.set_scalar_parameter_value(n_frame, float(frame))
                    mid.set_scalar_parameter_value(n_flash, float(flash))
                    mid.set_scalar_parameter_value(n_alpha, float(alpha))
            rem.append(it)
        self.active_arty_flips = rem

    def _spawn_or_ensure_general(self, wave_num: int):
        if self.general_unit and self.general_unit["hp"] > 0.0:
            self.general_unit["max_hp"] = 950.0 + 120.0 * wave_num
            self.general_unit["hp"] = self.general_unit["max_hp"]
            return
        if not self.pool_general:
            return
        ga = self.pool_general[0]
        self._show(ga)
        gx, gy, gz = 18000.0 + self.sx, 14000.0 + self.sy, 11200.0 + self.sz
        ga.set_actor_location_and_rotation(unreal.Vector(gx, gy, gz), unreal.Rotator(0.0, 0.0, 120.0), False, True)
        self.general_unit = {
            "id": f"E_GEN_W{wave_num}", "kind": "DRONE_GENERAL", "act": ga,
            "corridor": 0, "x": gx, "y": gy, "z": gz,
            "hp": 950.0 + 120.0 * wave_num, "max_hp": 950.0 + 120.0 * wave_num,
            "speed": 1250.0, "phase": 0.4, "jam": 0.0, "leader_id": None, "group_id": "TIER1_GEN",
        }

    def reset_match(self):
        self._hide_all_pools()
        if getattr(self, "arch_breach", None):
            self.arch_breach.reset()
        for bk in list(self.destr_eng.all_coords.keys()):
            self.destr_eng.reset_building_if_done(bk, force=True)

        self.bldg_wing_hp = {}
        for bk, bi in self.destr_eng.all_coords.items():
            nw = int(bi.get("num_wings", 1))
            hp_w = 750.0 if bk == "kafe_pripyat" else (460.0 if bk in ("dom_byta", "school", "detsad") else 320.0)
            for wn in range(1, nw + 1):
                self.bldg_wing_hp[(bk, wn)] = hp_w

        self.day = 1
        self.wave = 0
        self.resources = 360
        self.pier_hp = 1500.0
        self.pier_max_hp = 1500.0
        self.kills_total = 0
        if getattr(self, "kill_feed", None) is not None:
            self.kill_feed.reset()
        self.phase = "MORNING_SUPPLY"
        self.phase_timer = 32.0
        self.game_over = False
        self._viewport_hud_timer = 0.0

        self.defenders = []
        self.enemies = []
        self.tracers = []
        self.arty_props = []
        self.pending_spawns = []
        self.pending_artillery = []
        self.current_order = None
        self.manual_unit_id = None
        self.manual_cooldown = 0.0
        self.c2_pulse_timer = 4.5
        self.wave_dmg_dealt = 0.0
        self.wave_drones_lost = 0
        self.wave_bldgs_start = len(self.destr_eng.all_coords)
        self.static_sent = False
        self.general_unit = None
        self.strike_teams = {}
        self.latest_neural_telemetry = {"recon": None, "fpv": None}

        self._match_elapsed = 0.0
        self._tele_acc_t = 0.0
        self._tele_frames = 0
        self._tele_dt_sum = 0.0
        self._tele_dt_max = 0.0
        self._tele_py_sum = 0.0
        self._tele_py_max = 0.0
        self._tele_inf_sum = 0.0
        self._tele_fps_sum = 0.0
        self._p6_bldg_states_cache = None
        self._tele_pending_lines = []
        self.live_fps = 60.0
        self.live_frame_ms = 16.6
        try:
            os.makedirs(os.path.dirname(TELEMETRY_PATH), exist_ok=True)
            with _TELE_LOCK:
                with open(TELEMETRY_PATH, "w", encoding="utf-8") as _tf:
                    pass
        except Exception:
            pass

        if self.sandbox_p6_mode:
            self.phase = "P6_SANDBOX"
            self.phase_timer = 0.0
            self.p6_stage2_timer = 300.0
            self.p6_stage2_phase = "DEPLOY_5MIN"
            self.boat_alive = False
            self.boat_delivered = False
            self.boat_hp = 0.0
            self.boat_max_hp = 480.0
            self.apply_time_of_day("DAY", instant=True)
            if self.frontline_ppv:
                apply_frontline_postprocess(self.frontline_ppv)
            smoke_ems = [e for e in self.p6_war_emitters if "WarSmoke" in e.get_actor_label()]
            fire_ems = [e for e in self.p6_war_emitters if "WarFire" in e.get_actor_label()]
            fi = 0
            for si, (px, py, with_fire) in enumerate(P6_WAR_PLUME_SPOTS):
                wx, wy = px + self.sx, py + self.sy
                wz = self._fast_ground_z(wx, wy) + 12.0
                if si < len(smoke_ems):
                    em = smoke_ems[si]
                    em.set_actor_hidden_in_game(False)
                    em.set_actor_location(unreal.Vector(wx, wy, wz), False, True)
                    if em.particle_system_component:
                        em.particle_system_component.activate(True)
                if with_fire and fi < len(fire_ems):
                    emf = fire_ems[fi]
                    fi += 1
                    emf.set_actor_hidden_in_game(False)
                    emf.set_actor_location(unreal.Vector(wx, wy, wz), False, True)
                    if emf.particle_system_component:
                        emf.particle_system_component.activate(True)
            for cx_r, cy_r, c_rad in P6_PRESEED_CRATERS:
                cwx, cwy = cx_r + self.sx, cy_r + self.sy
                cwz = self._fast_ground_z(cwx, cwy) + 4.0
                self.spawn_artillery_ground_crater((cwx, cwy, cwz - 4.0), (0.0, 0.0, 1.0), diameter_cm=float(c_rad) * 1.90)
            import p6_sandbox_setup
            p6_sandbox_setup.populate_p6_sandbox(self)
            try:
                import p6_infantry_ai
                self.infantry = p6_infantry_ai.P6InfantryManager(self)
            except Exception as _inf_exc:
                self.infantry = None
                unreal.log_warning("[PripyatDefense] P6InfantryManager init failed: {}".format(_inf_exc))
            try:
                import p6_air_defense
                self.air_defense = p6_air_defense.P6AirDefenseManager(self)
            except Exception as _ad_exc:
                self.air_defense = None
                unreal.log_warning("[PripyatDefense] P6AirDefenseManager init failed: {}".format(_ad_exc))
        else:
            self.apply_time_of_day("MORNING", instant=True)
            self._spawn_or_ensure_general(1)

            # Autonomous S.T.A.L.K.E.R. A-Life garrison in Pripyat rooftops, window bays & deep cover
            self.alife.populate_initial_garrison()

            self.start_morning_supply(instant_tod=True)
        if getattr(self, "fps_player", None):
            self.fps_player.reset()
        if getattr(self, "match_logger", None):
            self.match_logger.start_new_match(self)

    def start_morning_supply(self, instant_tod: bool = False):
        self.phase = "MORNING_SUPPLY"
        self.phase_timer = 32.0
        self.apply_time_of_day("MORNING", instant=instant_tod)
        self.boat_hp = 480.0
        self.boat_max_hp = 480.0
        self.boat_progress = 0.0
        self.boat_delivered = False
        self.boat_alive = True
        self.boat_unload_timer = 0.0

        boat_a = self.pool_boat[0] if self.pool_boat else None
        if boat_a:
            self._show(boat_a)
            bx, by = SUPPLY_SPLINE_XY[0]
            p_next = SUPPLY_SPLINE_XY[1]
            yaw_b = math.degrees(math.atan2(p_next[1] - by, p_next[0] - bx)) + REAL_ASSET_SPECS["SUPPLY_BOAT"]["yaw_offset_deg"]
            boat_a.set_actor_location_and_rotation(
                unreal.Vector(bx + self.sx, by + self.sy, RIVER_Z_CM + self.sz + REAL_ASSET_SPECS["SUPPLY_BOAT"]["z_offset_cm"]),
                unreal.Rotator(roll=0.0, pitch=0.0, yaw=yaw_b), False, True,
            )

        # River convoy escort threat (USV Naval supervised by recon ZALA-River!)
        lid = None
        used_ldr = {e["act"] for e in self.enemies if e["kind"] == "SQUAD_LEADER"}
        la = next((a for a in self.pool_leader if a not in used_ldr), None)
        if not la and self.pool_leader:
            la = self.pool_leader[0]
            self.enemies = [e for e in self.enemies if e["act"] != la]
        if la:
            self._show(la)
            lid = f"E_LDR_MORN_{self.day}"
            lx, ly, lz = 39500.0 + self.sx, -31000.0 + self.sy, RIVER_Z_CM + 5200.0 + self.sz
            la.set_actor_location(unreal.Vector(lx, ly, lz), False, True)
            self.enemies.append({
                "id": lid, "kind": "SQUAD_LEADER", "act": la, "group_id": "GRP_NAVAL",
                "leader_name_ru": "ZALA-Река (Дозор)", "corridor": 5, "x": lx, "y": ly, "z": lz,
                "hp": 180.0 + 25.0 * self.day, "max_hp": 180.0 + 25.0 * self.day,
                "speed": 1650.0, "phase": 0.0, "jam": 0.0, "leader_id": None,
                "focus_bkey": "kafe_pripyat", "state": "ESCORTING",
            })

        n_ambush = 1 if self.day == 1 else min(4, 1 + self.day // 2)
        for i in range(n_ambush):
            self._spawn_enemy("USV_NAVAL", 5, delay=3.0 + i * 3.8, leader_id=lid, group_id="GRP_NAVAL", is_river_ambush=True)

        self._log(f"УТРО (День {self.day}): катер снабжения вышел по р. Припять под наблюдением БПЛА.")

    def _outward_yaw(self, wx: float, wy: float) -> float:
        rx, ry = wx - self.sx, wy - self.sy
        near = min(CORRIDORS, key=lambda c: math.hypot(c["entry"][0] - rx, c["entry"][1] - ry))
        return math.degrees(math.atan2(near["spawn"][1] - ry, near["spawn"][0] - rx))

    def deploy_defender(
        self,
        bkey: str,
        role: str,
        free: bool = False,
        is_alife: bool = False,
        callsign: str = "",
        cover_mode: str = "",
    ) -> bool:
        if self.game_over or bkey not in self.destr_eng.all_coords or role not in UNIT_DEFS:
            return False
        role_pool = self.pool_emp.get(role, [])
        used_emp = {d["act"] for d in self.defenders}
        emp_act = next((pa for pa in role_pool if pa not in used_emp), None)
        if not emp_act:
            self._log("Лимит позиций данного типа достигнут!")
            return False

        bi = self.destr_eng.all_coords[bkey]
        if len(self.destr_eng.bldg_state[bkey]["collapsed_wings"]) >= int(bi.get("num_wings", 1)):
            return False

        udef = UNIT_DEFS[role]
        if not free and self.resources < udef["cost"]:
            self._log(f"Недостаточно ресурсов ({self.resources}/{udef['cost']}) для {udef['title']}")
            return False
        if not free:
            self.resources -= udef["cost"]

        bcx, bcy, bgz = bi["building_center_ue4_cm"]
        slot_idx = sum(1 for d in self.defenders if d["bkey"] == bkey)
        cov = cover_mode or ("ROOF" if udef["z_mode"] == "roof" else ("WINDOW" if udef["z_mode"] == "room" else "GROUND"))
        ux, uy, uz, out_yaw = self.alife.compute_tactical_slot(bkey, udef["z_mode"], slot_idx, cov)
        self._show(emp_act)
        emp_act.set_actor_location_and_rotation(unreal.Vector(ux, uy, uz), unreal.Rotator(0.0, 0.0, out_yaw), False, True)

        # Pair 2 realistic tactical soldiers behind/beside the fortification!
        used_soldiers = {sa for d in self.defenders for sa in d["soldiers"]}
        soldiers = []
        fx, fy = math.cos(math.radians(out_yaw)), math.sin(math.radians(out_yaw))
        px, py = -fy, fx
        s_yaw = out_yaw + REAL_ASSET_SPECS["SOLDIER_TACTICAL"]["yaw_offset_deg"]
        for s_off in (-1, 1):
            sa = next((s for s in self.pool_soldier if s not in used_soldiers), None)
            if sa:
                used_soldiers.add(sa)
                sx_s = ux - fx * 75.0 + px * (s_off * 125.0)
                sy_s = uy - fy * 75.0 + py * (s_off * 125.0)
                self._show(sa)
                sa.set_actor_location_and_rotation(unreal.Vector(sx_s, sy_s, uz), unreal.Rotator(0.0, 0.0, s_yaw), False, True)
                soldiers.append(sa)

        ew_act = None
        if role == "EW_JAMMER" and self.pool_ew:
            used_ew = {d["ew_act"] for d in self.defenders if d["ew_act"]}
            ew_act = next((ea for ea in self.pool_ew if ea not in used_ew), None)
            if ew_act:
                self._show(ew_act)
                ew_act.set_actor_location(unreal.Vector(ux, uy, bgz + self.sz + 30.0), False, True)

        uid = f"D{len(self.defenders)}_{bkey}_{len(used_emp)}"
        self.defenders.append({
            "id": uid, "bkey": bkey, "role": role, "act": emp_act, "soldiers": soldiers, "ew_act": ew_act,
            "x": ux, "y": uy, "z": uz, "yaw": out_yaw, "hp": udef["hp"], "max_hp": udef["hp"],
            "range_cm": udef["range_m"] * 100.0, "dmg": udef["dmg"], "rof": udef["rof"],
            "cd": self.rng.uniform(0.05, 0.25), "level": 1, "kills": 0,
            "is_alife": bool(is_alife or free),
            "callsign": callsign or (f"Опорник-{len(self.defenders) + 1}"),
            "alife_state": ("DEEP_COVER" if cov == "DEEP_COVER" else "HOLDING"),
            "cover_mode": cov,
            "permanent_deep_cover": bool(cov == "DEEP_COVER"),
            "cover_timer": 0.0,
            "slot_idx": slot_idx,
            "patrol_t": self.rng.uniform(14.0, 22.0),
            "reloc_dest_bkey": bkey,
        })
        if not free:
            self._log(f"Позиция развёрнута: {udef['title']} -> {bi.get('title', bkey)}")
        return True

    def _retire_defender(self, d):
        self._hide(d["act"])
        for sa in d.get("soldiers", []):
            self._hide(sa)
        if d.get("ew_act"):
            self._hide(d["ew_act"])

    def upgrade_unit_on_building(self, bkey: str) -> bool:
        cands = [d for d in self.defenders if d["bkey"] == bkey and d["level"] < 3]
        if not cands:
            return False
        d = cands[0]
        cost = 90 * d["level"]
        if self.resources < cost:
            return False
        self.resources -= cost
        d["level"] += 1
        d["max_hp"] *= 1.30
        d["hp"] = d["max_hp"]
        d["dmg"] *= 1.35
        d["range_cm"] *= 1.15
        self._log(f"Модернизация {UNIT_DEFS[d['role']]['title']} (Ур.{d['level']}) на {bkey}!")
        return True

    def repair_pier(self) -> bool:
        if self.pier_hp >= self.pier_max_hp or self.resources < 120:
            return False
        self.resources -= 120
        self.pier_hp = min(self.pier_max_hp, self.pier_hp + 450.0)
        # Keep intact kafe_pripyat wing HP consistent with repaired HQ HP
        intact_w = [w for w in (1, 2) if w not in self.destr_eng.bldg_state["kafe_pripyat"]["collapsed_wings"]]
        if intact_w:
            per_w = self.pier_hp / float(len(intact_w))
            for wn in intact_w:
                self.bldg_wing_hp[("kafe_pripyat", wn)] = max(self.bldg_wing_hp.get(("kafe_pripyat", wn), 0.0), per_w)
        self._log(f"Пристань отремонтирована: {int(self.pier_hp)}/{int(self.pier_max_hp)} HP")
        return True

    def _dist_to_box_2d(self, x: float, y: float, bk: str) -> float:
        box = self.bldg_boxes.get(bk)
        if not box:
            return 1e9
        x0, x1, y0, y1 = box
        dx = max(x0 - x, 0.0, x - x1)
        dy = max(y0 - y, 0.0, y - y1)
        return math.hypot(dx, dy)

    def _clamp_point_to_box_surface(self, x: float, y: float, bk: str) -> tuple:
        box = self.bldg_boxes.get(bk)
        if not box:
            return (x, y)
        x0, x1, y0, y1 = box
        cx = max(x0, min(x1, x))
        cy = max(y0, min(y1, y))
        if x0 < x < x1 and y0 < y < y1:
            dl, dr, dt, db = abs(x - x0), abs(x1 - x), abs(y - y0), abs(y1 - y)
            m = min(dl, dr, dt, db)
            if m == dl:
                return (x0, y)
            if m == dr:
                return (x1, y)
            if m == dt:
                return (x, y0)
            return (x, y1)
        return (cx, cy)

    def _step_ground_with_avoidance(self, e: dict, tx: float, ty: float, step: float):
        if not e.get("reached_entry", False):
            ex_c, ey_c, _ = CORRIDORS[e["corridor"]]["entry"]
            wx, wy = ex_c + self.sx, ey_c + self.sy
            if math.hypot(wx - e["x"], wy - e["y"]) < 1400.0:
                e["reached_entry"] = True
            else:
                tx, ty = wx, wy

        dx, dy = tx - e["x"], ty - e["y"]
        dlen = max(1.0, math.hypot(dx, dy))
        ux, uy = dx / dlen, dy / dlen
        nx = e["x"] + ux * min(dlen, step)
        ny = e["y"] + uy * min(dlen, step)

        for x0, x1, y0, y1 in self.bldg_boxes.values():
            if x0 < nx < x1 and y0 < ny < y1:
                dl, dr, dt, db = nx - x0, x1 - nx, ny - y0, y1 - ny
                m = min(dl, dr, dt, db)
                if m == dl:
                    nx = x0 - 45.0
                    ny += (1.0 if ty >= e["y"] else -1.0) * 0.85 * step
                elif m == dr:
                    nx = x1 + 45.0
                    ny += (1.0 if ty >= e["y"] else -1.0) * 0.85 * step
                elif m == dt:
                    ny = y0 - 45.0
                    nx += (1.0 if tx >= e["x"] else -1.0) * 0.85 * step
                else:
                    ny = y1 + 45.0
                    nx += (1.0 if tx >= e["x"] else -1.0) * 0.85 * step

        # Clamp out of Pripyat River embankment on the East waterfront
        if ny < -19000.0 + self.sy:
            nx = min(nx, 33300.0 + self.sx)

        mvx, mvy = nx - e["x"], ny - e["y"]
        e["x"], e["y"] = nx, ny
        e["z"] = self._fast_ground_z(nx, ny)
        return mvx, mvy

    def _damage_building_structure(self, bkey: str, hit_xyz: tuple, struct_dmg: float, breach_panels: int = 1, cause_ru: str = "Удар дрона"):
        if bkey not in self.destr_eng.all_coords:
            return
        if breach_panels > 0:
            wn = self.destr_eng.breach_facade_at_point(bkey, hit_xyz, max_panels=breach_panels)
            if wn and self.fps_player:
                self.fps_player.play_nearby_wall_breach(hit_xyz[0], hit_xyz[1], hit_xyz[2])
        else:
            nw = int(self.destr_eng.all_coords[bkey].get("num_wings", 1))
            intact = [w for w in range(1, nw + 1) if w not in self.destr_eng.bldg_state[bkey]["collapsed_wings"]]
            wn = intact[0] if intact else 0
        if not wn:
            return

        cur_hp = self.bldg_wing_hp.get((bkey, wn), 320.0) - struct_dmg
        self.bldg_wing_hp[(bkey, wn)] = max(0.0, cur_hp)
        if bkey == "kafe_pripyat":
            self.pier_hp = max(0.0, self.bldg_wing_hp.get(("kafe_pripyat", 1), 0.0) + self.bldg_wing_hp.get(("kafe_pripyat", 2), 0.0))

        if cur_hp <= 0.0 and wn not in self.destr_eng.bldg_state[bkey]["collapsed_wings"]:
            self.destr_eng.collapse_wing_now(bkey, wn)
            title = self.destr_eng.all_coords[bkey].get("title", bkey)
            self._log(f"{cause_ru}: обрушено крыло {title}!")
            nw = int(self.destr_eng.all_coords[bkey].get("num_wings", 1))
            all_col = len(self.destr_eng.bldg_state[bkey]["collapsed_wings"]) >= nw
            surviving = []
            for d in self.defenders:
                if d["bkey"] == bkey:
                    d["hp"] -= 160.0
                    self.wave_dmg_dealt += 160.0
                    if d["hp"] <= 0.0 or all_col:
                        self._retire_defender(d)
                        continue
                surviving.append(d)
            self.defenders = surviving

    def _apply_pier_hq_damage(self, dmg: float, hit_xyz: tuple, cause_ru: str):
        self.pier_hp = max(0.0, self.pier_hp - dmg)
        self.wave_dmg_dealt += dmg
        self.bldg_wing_hp[("kafe_pripyat", 1)] = max(0.0, self.pier_hp - 750.0)
        self.bldg_wing_hp[("kafe_pripyat", 2)] = min(750.0, self.pier_hp)
        self.destr_eng.breach_facade_at_point("kafe_pripyat", hit_xyz, max_panels=1)
        if self.fps_player:
            self.fps_player.play_nearby_wall_breach(hit_xyz[0], hit_xyz[1], hit_xyz[2])
        kp_col = self.destr_eng.bldg_state["kafe_pripyat"]["collapsed_wings"]
        if self.pier_hp <= 750.0 and 1 not in kp_col:
            self.destr_eng.collapse_wing_now("kafe_pripyat", 1)
            self._log("КРИТИЧЕСКИЙ УРОН: обрушено крыло штаба «Кафе Припять»!")
        elif self.pier_hp > 0.0:
            self._log(f"{cause_ru}! Штаб «Кафе/Пристань»: {int(self.pier_hp)}/{int(self.pier_max_hp)} HP")
        if self.pier_hp <= 0.0 and 2 not in kp_col:
            self.destr_eng.collapse_wing_now("kafe_pripyat", 2)

    def _build_snapshot(self) -> dg_ai.DefenseWorldSnapshot:
        c_def = [0.0] * 6
        c_ew = [0.0] * 6
        for d in self.defenders:
            dx_u, dy_u = d["x"] - self.sx, d["y"] - self.sy
            best_c = min(range(6), key=lambda ci: math.hypot(dx_u - CORRIDORS[ci]["entry"][0], dy_u - CORRIDORS[ci]["entry"][1]))
            c_def[best_c] += 0.22 * d["level"]
            if d["role"] == "EW_JAMMER":
                c_ew[best_c] += 0.45 * d["level"]
        n_intact = sum(
            1 for bk, bi in self.destr_eng.all_coords.items()
            if len(self.destr_eng.bldg_state[bk]["collapsed_wings"]) < int(bi.get("num_wings", 1))
        )
        return dg_ai.DefenseWorldSnapshot(
            corridor_defense=[min(1.0, v) for v in c_def],
            corridor_ew=[min(1.0, v) for v in c_ew],
            intact_ratio=n_intact / float(max(1, len(self.destr_eng.all_coords))),
            pier_hp_ratio=max(0.0, self.pier_hp / self.pier_max_hp),
            human_squads_norm=min(1.0, len(self.defenders) / 20.0),
            wave_norm=min(1.0, (self.wave + 1) / 20.0),
            last_was_night=(1.0 if self.tod_current == "NIGHT" else 0.0),
            last_reward_norm=math.tanh(self.general_ai.last_reward / 10.0),
        )

    def _clear_arty_props(self):
        for ap in self.arty_props:
            self._hide(ap["truck"])
            self._hide(ap["gun"])
        self.arty_props = []

    def _deploy_artillery_battery(self, corridor_idx: int, group_id: str, leader_id: str):
        c_sp = CORRIDORS[corridor_idx]["spawn"]
        bx = c_sp[0] + self.sx + self.rng.uniform(-900.0, 900.0)
        by = c_sp[1] + self.sy + self.rng.uniform(-900.0, 900.0)
        bz = self._fast_ground_z(bx, by)
        c_ent = CORRIDORS[corridor_idx]["entry"]
        aim_yaw = math.degrees(math.atan2((c_ent[1] + self.sy) - by, (c_ent[0] + self.sx) - bx))

        t_act = self.pool_arty_truck[len(self.arty_props) % len(self.pool_arty_truck)] if self.pool_arty_truck else None
        g_act = self.pool_arty_gun[len(self.arty_props) % len(self.pool_arty_gun)] if self.pool_arty_gun else None
        if t_act:
            self._show(t_act)
            t_act.set_actor_location_and_rotation(
                unreal.Vector(bx - math.sin(math.radians(aim_yaw)) * 420.0, by + math.cos(math.radians(aim_yaw)) * 420.0, bz),
                unreal.Rotator(0.0, 0.0, aim_yaw + REAL_ASSET_SPECS["ARTY_TRUCK"]["yaw_offset_deg"]), False, True,
            )
        if g_act:
            self._show(g_act)
            g_act.set_actor_location_and_rotation(unreal.Vector(bx, by, bz), unreal.Rotator(0.0, 0.0, aim_yaw), False, True)
        self.arty_props.append({"truck": t_act, "gun": g_act, "x": bx, "y": by, "z": bz + 260.0, "corridor": corridor_idx, "leader_id": leader_id})
        return (bx, by, bz + 260.0)

    def start_next_wave(self):
        if self.game_over or self.phase == "WAVE_COMBAT":
            return
        # Retire non-leader leftovers cleanly while allowing surviving leaders to finish withdrawing unless slot needed
        kept_leaders = []
        for e in self.enemies:
            if e["kind"] == "SQUAD_LEADER" and e.get("state") == "WITHDRAWING":
                kept_leaders.append(e)
            else:
                self._hide(e["act"])
        self.enemies = kept_leaders
        self.pending_spawns = []
        self.pending_artillery = []
        self._clear_arty_props()

        self.wave += 1
        snap = self._build_snapshot()
        order = self.general_ai.plan_wave(self.wave, snap, explore=True)
        self.current_order = order
        self.phase = "WAVE_COMBAT"
        self.phase_timer = 80.0
        self.c2_pulse_timer = 7.0
        self.wave_dmg_dealt = 0.0
        self.wave_drones_lost = 0
        self.wave_bldgs_start = sum(
            1 for bk, bi in self.destr_eng.all_coords.items()
            if len(self.destr_eng.bldg_state[bk]["collapsed_wings"]) < int(bi.get("num_wings", 1))
        )

        # Smooth 3.5s lighting transition (ZERO wave-spawn frame hitch!)
        self.apply_time_of_day(order.time_choice, instant=False)

        # Tier 1: Keep / refresh continuous Strategic Drone General high overhead!
        self._spawn_or_ensure_general(self.wave)
        if self.general_unit:
            self.general_unit["corridor"] = order.main_corridor

        # Tier 2: Spawn dedicated high-altitude Recon / Group Leader per tactical Group & build Hunter-Killer Teams!
        self.strike_teams = {}
        group_leaders = {}
        lead_i = 0
        for alloc in order.allocations:
            gid = alloc.group_id
            if gid not in group_leaders:
                lid = None
                used_ldr = {e["act"] for e in self.enemies if e["kind"] == "SQUAD_LEADER"}
                la = next((a for a in self.pool_leader if a not in used_ldr), None)
                if not la and self.enemies:
                    w_cand = next((e for e in self.enemies if e["kind"] == "SQUAD_LEADER" and e.get("state") == "WITHDRAWING"), None)
                    if w_cand:
                        la = w_cand["act"]
                        self.enemies = [e for e in self.enemies if e is not w_cand]
                if la:
                    lead_i += 1
                    self._show(la)
                    c_sp = CORRIDORS[alloc.corridor_idx]["spawn"]
                    lid = f"E_LDR_{self.wave}_{gid}"
                    lx = c_sp[0] + self.sx + self.rng.uniform(-800.0, 800.0)
                    ly = c_sp[1] + self.sy + self.rng.uniform(-800.0, 800.0)
                    lz = (RIVER_Z_CM + 5200.0 + self.sz) if alloc.corridor_idx == 5 else (6200.0 + self.sz)
                    c_ent = CORRIDORS[alloc.corridor_idx]["entry"]
                    iyaw = math.degrees(math.atan2((c_ent[1] + self.sy) - ly, (c_ent[0] + self.sx) - lx))
                    la.set_actor_location_and_rotation(unreal.Vector(lx, ly, lz), unreal.Rotator(20.0, 0.0, iyaw), False, True)
                    fbk = self._pick_target_bldg(alloc.corridor_idx, prefer_defended=True)
                    ldr_obj = {
                        "id": lid, "kind": "SQUAD_LEADER", "act": la, "group_id": gid,
                        "leader_name_ru": alloc.leader_name_ru,
                        "corridor": alloc.corridor_idx, "x": lx, "y": ly, "z": lz,
                        "hp": 250.0 + 35.0 * self.wave, "max_hp": 250.0 + 35.0 * self.wave,
                        "speed": 1650.0, "phase": float(lead_i) * 1.1, "jam": 0.0,
                        "focus_bkey": fbk,
                        "leader_id": None, "state": "ESCORTING",
                    }
                    self.enemies.append(ldr_obj)
                    if gid.startswith("GRP_TEAM_"):
                        self.strike_teams[gid] = {
                            "group_id": gid,
                            "name_ru": alloc.leader_name_ru.split(" (")[0],
                            "leader_id": lid,
                            "corridor": alloc.corridor_idx,
                            "focus_bkey": fbk,
                            "locked_def_id": None,
                            "stage": "RECON_SCAN",
                            "scan_t": 0.0,
                            "recon_conf": 0.0,
                            "fpv_conf": 0.0,
                            "failed_attempts": 0,
                            "arty_salvos_left": 2,
                            "arty_cooldown": 0.0,
                            "gun_xyz": None,
                            "hold_spawns": [],
                        }
                group_leaders[gid] = lid

            lid = group_leaders[gid]
            if alloc.branch == "ARTILLERY_CREW":
                gun_xyz = self._deploy_artillery_battery(alloc.corridor_idx, gid, lid)
                if gid in self.strike_teams:
                    self.strike_teams[gid]["gun_xyz"] = gun_xyz
                for s_i in range(alloc.count):
                    tbk = self._pick_target_bldg(alloc.corridor_idx, prefer_defended=True)
                    self.pending_artillery.append({
                        "delay": 7.5 + s_i * 7.5, "bkey": tbk, "corridor": alloc.corridor_idx,
                        "leader_id": lid, "gun_xyz": gun_xyz,
                    })
            elif alloc.branch == "FPV_KAMIKAZE" and gid in self.strike_teams:
                for k in range(alloc.count):
                    self.strike_teams[gid]["hold_spawns"].append({
                        "delay": 0.6 + k * 1.05,
                        "branch": alloc.branch,
                        "corridor": alloc.corridor_idx,
                        "leader_id": lid,
                        "group_id": gid,
                    })
            else:
                for k in range(alloc.count):
                    self.pending_spawns.append({
                        "delay": 0.9 + k * 0.95,
                        "branch": alloc.branch,
                        "corridor": alloc.corridor_idx,
                        "leader_id": lid,
                        "group_id": gid,
                    })

        self._log(order.reason_ru)

    def _pick_target_bldg(self, c_idx: int, prefer_defended: bool = True) -> str:
        ex, ey, _ = CORRIDORS[c_idx]["entry"]
        intact = [
            bk for bk, bi in self.destr_eng.all_coords.items()
            if len(self.destr_eng.bldg_state[bk]["collapsed_wings"]) < int(bi.get("num_wings", 1))
        ]
        if not intact:
            return "kafe_pripyat"
        if prefer_defended and self.defenders:
            def_bks = list({d["bkey"] for d in self.defenders if d["bkey"] in intact})
            if def_bks:
                return min(def_bks, key=lambda bk: math.hypot(self.destr_eng.all_coords[bk]["building_center_ue4_cm"][0] - ex, self.destr_eng.all_coords[bk]["building_center_ue4_cm"][1] - ey))
        return min(intact, key=lambda bk: math.hypot(self.destr_eng.all_coords[bk]["building_center_ue4_cm"][0] - ex, self.destr_eng.all_coords[bk]["building_center_ue4_cm"][1] - ey))

    def _spawn_enemy(self, kind: str, corridor_idx: int, delay: float = 0.0, leader_id=None, group_id="", is_river_ambush: bool = False):
        if delay > 0.0:
            self.pending_spawns.append({
                "delay": delay, "branch": kind, "corridor": corridor_idx,
                "leader_id": leader_id, "group_id": group_id, "ambush": is_river_ambush,
            })
            return

        c_inf = CORRIDORS[corridor_idx]
        spx, spy, spz = c_inf["spawn"]
        sx_w = spx + self.sx + self.rng.uniform(-650.0, 650.0)
        sy_w = spy + self.sy + self.rng.uniform(-650.0, 650.0)
        yaw_off = 0.0

        if kind == "USV_NAVAL":
            pool, attr = self.pool_usv, "c_usv"
            hp = 160.0 + 26.0 * self.wave
            spd = 1750.0 + 80.0 * self.wave
            z0 = RIVER_Z_CM + self.sz + REAL_ASSET_SPECS["USV_NAVAL"]["z_offset_cm"]
            yaw_off = REAL_ASSET_SPECS["USV_NAVAL"]["yaw_offset_deg"]
        elif kind == "BTR_APC":
            pool, attr = self.pool_btr, "c_btr"
            hp = 360.0 + 55.0 * self.wave
            spd = 920.0 + 35.0 * self.wave
            z0 = self._fast_ground_z(sx_w, sy_w) + REAL_ASSET_SPECS["BTR_APC"]["z_offset_cm"]
            yaw_off = REAL_ASSET_SPECS["BTR_APC"]["yaw_offset_deg"]
        elif kind == "UGV_GROUND":
            pool, attr = self.pool_ugv, "c_ugv"
            hp = 175.0 + 30.0 * self.wave
            spd = 1120.0 + 45.0 * self.wave
            z0 = self._fast_ground_z(sx_w, sy_w) + REAL_ASSET_SPECS["UGV_GROUND"]["z_offset_cm"]
            yaw_off = REAL_ASSET_SPECS["UGV_GROUND"]["yaw_offset_deg"]
        elif kind == "LOITERING_WING":
            pool, attr = self.pool_loiter, "c_loiter"
            hp = 110.0 + 18.0 * self.wave
            spd = 1850.0 + 85.0 * self.wave
            z0 = self._fast_ground_z(sx_w, sy_w) + self.rng.uniform(2600.0, 3800.0)
        else:  # FPV_KAMIKAZE
            pool, attr = self.pool_fpv, "c_fpv"
            hp = 62.0 + 12.0 * self.wave
            spd = 2050.0 + 95.0 * self.wave
            z0 = self._fast_ground_z(sx_w, sy_w) + self.rng.uniform(1400.0, 2600.0)

        if not pool:
            return
        idx = getattr(self, attr) % len(pool)
        setattr(self, attr, idx + 1)
        act = pool[idx]
        active_acts = {e["act"] for e in self.enemies}
        if act in active_acts:
            free_a = [pa for pa in pool if pa not in active_acts]
            if not free_a:
                return
            act = free_a[0]

        self._show(act)
        act.set_actor_location(unreal.Vector(sx_w, sy_w, z0), False, True)
        en_rec = {
            "id": f"E_{kind}_{idx}_{self.rng.randrange(999)}",
            "kind": kind, "act": act, "corridor": corridor_idx, "group_id": group_id,
            "x": sx_w, "y": sy_w, "z": z0, "hp": hp, "max_hp": hp, "speed": spd,
            "phase": self.rng.uniform(0.0, 6.28), "jam": 0.0,
            "target_bkey": self._pick_target_bldg(corridor_idx, prefer_defended=True),
            "cd": 0.8, "leader_id": leader_id, "ambush": is_river_ambush, "yaw_off": yaw_off,
        }
        if kind == "FPV_KAMIKAZE":
            c_ent = c_inf["entry"]
            yaw0 = math.degrees(math.atan2((c_ent[1] + self.sy) - sy_w, (c_ent[0] + self.sx) - sx_w))
            en_rec["acro"] = fpv_phys.FpvAcroQuadState(sx_w, sy_w, z0, yaw_deg=yaw0, pitch_deg=-10.0, init_speed_mps=17.5)
            en_rec["guidance"] = fpv_phys.Ue4ImuAcroGuidance()
            en_rec["yolo_err_xy"] = None
            en_rec["yolo_ts"] = 0.0
            en_rec["wp_stage"] = "CRUISE"
        self.enemies.append(en_rec)

    def _spawn_tracer(self, p0, p1, is_human=True):
        if not self.pool_tracer:
            return
        act = self.pool_tracer[self.c_tracer % len(self.pool_tracer)]
        self.c_tracer += 1
        self.tracers = [t for t in self.tracers if t["act"] != act]
        self._show(act)
        mat = self.tracer_mats["HUMAN" if is_human else "DRONE"]
        if mat and act.static_mesh_component:
            act.static_mesh_component.set_material(0, mat)
        dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        yaw = math.degrees(math.atan2(dy, dx))
        pitch = math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy))))
        act.set_actor_location_and_rotation(unreal.Vector(*p0), unreal.Rotator(roll=0.0, pitch=pitch, yaw=yaw), False, True)
        self.tracers.append({"act": act, "p0": p0, "p1": p1, "t": 0.0, "dur": 0.14})

    def _trigger_vfx_exp(self, xyz, scale_val: float = 0.75):
        if not self.pool_vfx_exp:
            return
        em = self.pool_vfx_exp[self.c_vfx_exp % len(self.pool_vfx_exp)]
        self.c_vfx_exp += 1
        em.set_actor_location_and_rotation(unreal.Vector(*xyz), unreal.Rotator(0.0, 0.0, self.rng.uniform(0.0, 360.0)), False, True)
        em.set_actor_scale3d(unreal.Vector(scale_val, scale_val, scale_val))
        if em.particle_system_component:
            em.particle_system_component.activate(True)

    def _spawn_air_kill_vfx(self, xyz, gz, scale_mul=0.60):
        """Real pooled UE4 Cascade `P_Explosion` + smoke without SpawnActor hitch."""
        hx, hy, hz = xyz
        de = self.destr_eng
        cam_l, _ = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        if math.hypot(cam_l.x - hx, cam_l.y - hy) < 32000.0:
            self._trigger_vfx_exp((hx, hy, hz), scale_val=0.85 * scale_mul)
        de._spawn_smoke_puff(
            x=hx, y=hy, z=hz, vx=de.wind_vx * 0.45, vy=de.wind_vy * 0.45, vz=260.0,
            sc0=3.5 * scale_mul, sc1=8.5 * scale_mul, dur=2.6, is_dust=False, cam_l=cam_l,
        )
        if de.snd_exp1 and math.hypot(cam_l.x - hx, cam_l.y - hy) < 42000.0:
            de._play_hdr_sound(de.snd_exp1, unreal.Vector(hx, hy, hz), 0.55, self.rng.uniform(0.95, 1.10), False)

    def _kill_enemy(self, e, hit_vfx=True, bounty_mul=1.0):
        self._hide(e["act"])
        k = e["kind"]
        if k == "DRONE_GENERAL":
            self.general_unit = None
            self._log("ДРОН-ГЕНЕРАЛ СБИТ! Верхняя координация роя потеряна (+250 рес.)")
        elif k == "SQUAD_LEADER":
            self._log(f"{e.get('leader_name_ru', 'Руководитель группы')} сбит — группа потеряла координацию!")
        elif k == "FPV_KAMIKAZE":
            self._record_team_fpv_failure(e.get("group_id", ""), "перехват/РЭБ", boost=1)

        if hit_vfx:
            if k in ("FPV_KAMIKAZE", "LOITERING_WING", "SQUAD_LEADER"):
                self._spawn_air_kill_vfx((e["x"], e["y"], e["z"]), self.sz, scale_mul=(0.85 if k == "SQUAD_LEADER" else 0.55))
            else:
                gz = RIVER_Z_CM + self.sz if k == "USV_NAVAL" else self._fast_ground_z(e["x"], e["y"])
                self.destr_eng.spawn_detonation_vfx((e["x"], e["y"], e["z"]), gz, scale_mul=(1.25 if k in ("DRONE_GENERAL", "BTR_APC") else 0.85), emit_rising_plume=(k in ("BTR_APC", "DRONE_GENERAL")))

        self.kills_total += 1
        self.wave_drones_lost += 1
        bounty = {"FPV_KAMIKAZE": 20, "LOITERING_WING": 42, "UGV_GROUND": 36, "BTR_APC": 75, "USV_NAVAL": 45, "SQUAD_LEADER": 90, "DRONE_GENERAL": 250}.get(k, 25)
        self.resources += int(round(bounty * bounty_mul))

    def _record_team_fpv_failure(self, gid: str, reason_ru: str, boost: int = 1):
        """Escalation Rule ('не достаёт? — тогда арта!'): Recon calls D-30 artillery if FPV fails."""
        team = self.strike_teams.get(gid)
        if not team:
            return
        team["failed_attempts"] += max(1, int(boost))
        if team["failed_attempts"] < 2 or team["arty_salvos_left"] <= 0 or team["arty_cooldown"] > 0.0:
            return
        ldr = next((e for e in self.enemies if e["id"] == team.get("leader_id")), None)
        if not ldr or not team.get("gun_xyz"):
            return
        fbk = ldr.get("focus_bkey") or team.get("focus_bkey") or self._pick_target_bldg(team["corridor"], prefer_defended=True)
        if fbk not in self.destr_eng.all_coords:
            return
        team["stage"] = "ARTY_ESCALATION"
        team["arty_salvos_left"] -= 1
        team["failed_attempts"] = 0
        team["arty_cooldown"] = 12.0
        self.pending_artillery.append({
            "delay": 2.2,
            "bkey": fbk,
            "corridor": team["corridor"],
            "leader_id": ldr["id"],
            "gun_xyz": team["gun_xyz"],
            "team_name": team["name_ru"],
        })
        title = self.destr_eng.all_coords[fbk].get("title", fbk)
        self._log(f"[{team['name_ru']}] Камикадзе не достал ({reason_ru}) -> Разведчик вызвал Д-30 по {title}!")
        if self.rng.random() < 0.70:
            self.alife.trigger_evacuation(fbk, "засечён артналёт Д-30")

    def _general_c2_pulse(self):
        """Tier 1 -> Tier 2: Drone General re-assigns Group Leaders & re-links orphaned squads."""
        if not self.general_unit or self.general_unit["hp"] <= 0.0:
            return
        leaders = [e for e in self.enemies if e["kind"] == "SQUAD_LEADER"]
        if not leaders:
            return
        active_ids = {l["id"] for l in leaders}

        # Re-link any orphaned units to nearest surviving Group Leader!
        relinked = 0
        for e in self.enemies:
            if e["kind"] in ("FPV_KAMIKAZE", "LOITERING_WING", "UGV_GROUND", "BTR_APC", "USV_NAVAL"):
                if e.get("leader_id") not in active_ids:
                    cand = min(leaders, key=lambda l: math.hypot(l["x"] - e["x"], l["y"] - e["y"]))
                    e["leader_id"] = cand["id"]
                    relinked += 1
        if relinked > 0:
            self._log(f"Дрон-Генерал переподчинил {relinked} юн. выжившим Руководителям групп!")

        # Prioritize AA / EW defended buildings for active Group Leaders
        prio_def = [d for d in self.defenders if d["role"] in ("AA_ROOF", "EW_JAMMER", "AT_PIER")]
        for l in leaders:
            if l.get("state") == "WITHDRAWING":
                continue
            if prio_def:
                near_d = min(prio_def, key=lambda d: math.hypot(d["x"] - l["x"], d["y"] - l["y"]))
                l["focus_bkey"] = near_d["bkey"]
            else:
                l["focus_bkey"] = self._pick_target_bldg(l["corridor"], prefer_defended=False)

    def enter_manual_control(self, bkey: str = "") -> bool:
        cands = [d for d in self.defenders if (not bkey or d["bkey"] == bkey)] or self.defenders
        if not cands:
            return False
        prio = {"AA_ROOF": 3, "AT_PIER": 2, "INFANTRY": 1, "EW_JAMMER": 0}
        u = max(cands, key=lambda d: prio.get(d["role"], 0))
        self.manual_unit_id = u["id"]
        cx, cy, cz = u["x"], u["y"], u["z"] + 230.0
        pool_e = self.enemies + ([self.general_unit] if self.general_unit else [])
        if pool_e:
            ne = min(pool_e, key=lambda e: math.hypot(e["x"] - cx, e["y"] - cy))
            dx, dy, dz = ne["x"] - cx, ne["y"] - cy, ne["z"] - cz
        else:
            dx, dy, dz = 1000.0, 0.0, 50.0
        rot = unreal.Rotator(0.0, math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy)))), math.degrees(math.atan2(dy, dx)))
        unreal.EditorLevelLibrary.set_level_viewport_camera_info(unreal.Vector(cx, cy, cz), rot)
        self.manual_fallback_loc = unreal.Vector(cx, cy, cz)
        self.manual_fallback_rot = rot
        self._log(f"РУЧНОЕ УПРАВЛЕНИЕ: {UNIT_DEFS[u['role']]['title']} ({u['bkey']}) — ПРОБЕЛ для огня!")
        return True

    def manual_fire(self) -> bool:
        if self.manual_cooldown > 0.0:
            return False
        u = next((d for d in self.defenders if d["id"] == self.manual_unit_id), None)
        if not u:
            return False
        self.manual_cooldown = 0.14
        cam_l, cam_r = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        if abs(cam_l.x) < 1.0 and abs(cam_l.y) < 1.0 and hasattr(self, "manual_fallback_loc"):
            cam_l, cam_r = self.manual_fallback_loc, self.manual_fallback_rot
        yr, pr = math.radians(cam_r.yaw), math.radians(cam_r.pitch)
        fx, fy, fz = math.cos(yr) * math.cos(pr), math.sin(yr) * math.cos(pr), math.sin(pr)

        pool_e = self.enemies + ([self.general_unit] if self.general_unit else [])
        best_e, best_ang = None, 0.24
        for e in pool_e:
            vx, vy, vz = e["x"] - cam_l.x, e["y"] - cam_l.y, e["z"] - cam_l.z
            dist = math.sqrt(vx * vx + vy * vy + vz * vz)
            if dist < 10.0 or dist > 80000.0:
                continue
            dot = (vx * fx + vy * fy + vz * fz) / dist
            ang = math.acos(max(-1.0, min(1.0, dot)))
            if ang < best_ang:
                best_ang = ang
                best_e = e

        start_pt = (u["x"], u["y"], u["z"] + 150.0)
        if best_e:
            end_pt = (best_e["x"], best_e["y"], best_e["z"])
            self._spawn_tracer(start_pt, end_pt, is_human=True)
            best_e["hp"] -= u["dmg"] * 2.2
            if best_e["hp"] <= 0.0:
                u["kills"] += 1
                self._kill_enemy(best_e, hit_vfx=True, bounty_mul=1.5)
                if best_e is not self.general_unit:
                    self.enemies = [x for x in self.enemies if x is not best_e]
        else:
            end_pt = (cam_l.x + fx * 14000.0, cam_l.y + fy * 14000.0, cam_l.z + fz * 14000.0)
            self._spawn_tracer(start_pt, end_pt, is_human=True)
        return True

    def exit_manual_control(self):
        self.manual_unit_id = None
        pan_loc = unreal.Vector(-25500.0 + self.sx, 31000.0 + self.sy, 14500.0 + self.sz)
        dx, dy, dz = (1500.0 + self.sx) - pan_loc.x, (-3500.0 + self.sy) - pan_loc.y, (800.0 + self.sz) - pan_loc.z
        pan_rot = unreal.Rotator(0.0, math.degrees(math.atan2(dz, math.hypot(dx, dy))), math.degrees(math.atan2(dy, dx)))
        unreal.EditorLevelLibrary.set_level_viewport_camera_info(pan_loc, pan_rot)
        self._log("Командирский обзор над Припятью.")

    def _poll_udp_commands(self):
        for _ in range(16):
            try:
                raw, _ = self.cmd_sock.recvfrom(8192)
            except BlockingIOError:
                break
            except Exception:
                break
            try:
                msg = json.loads(raw.decode("utf-8"))
                cmd = msg.get("cmd")
                if cmd == "deploy_unit":
                    self.deploy_defender(msg.get("bkey", ""), msg.get("role", "INFANTRY"))
                elif cmd == "upgrade_unit":
                    self.upgrade_unit_on_building(msg.get("bkey", ""))
                elif cmd == "repair_pier":
                    self.repair_pier()
                elif cmd == "start_wave":
                    self.start_next_wave()
                elif cmd == "set_time_preview":
                    self.apply_time_of_day(msg.get("phase", "DAY"), instant=True)
                elif cmd == "request_static":
                    self.static_sent = False
                elif cmd == "focus_camera":
                    bk = msg.get("bkey", "")
                    if bk in self.destr_eng.all_coords:
                        if self.fps_player:
                            self.fps_player.overview_mode = True
                            self.fps_player._set_cursor_hidden(False)
                        bcx, bcy, bgz = self.destr_eng.all_coords[bk]["building_center_ue4_cm"]
                        cl = unreal.Vector(bcx + self.sx - 4800.0, bcy + self.sy + 4800.0, bgz + self.sz + 3200.0)
                        dx, dy, dz = (bcx + self.sx) - cl.x, (bcy + self.sy) - cl.y, (bgz + self.sz + 900.0) - cl.z
                        cr = unreal.Rotator(0.0, math.degrees(math.atan2(dz, math.hypot(dx, dy))), math.degrees(math.atan2(dy, dx)))
                        unreal.EditorLevelLibrary.set_level_viewport_camera_info(cl, cr)
                elif cmd == "enter_manual":
                    bk = msg.get("bkey", "")
                    if self.fps_player:
                        self.fps_player.overview_mode = False
                        self.fps_player.mouse_locked = True
                        self.fps_player._prev_cursor_xy = None
                        bi = self.destr_eng.all_coords.get(bk) or self.destr_eng.all_coords.get("kafe_pripyat")
                        if bi:
                            bcx, bcy, _ = bi["building_center_ue4_cm"]
                            if bk == "res_29" and 1 not in self.destr_eng.bldg_state["res_29"]["collapsed_wings"]:
                                self.fps_player.deploy_at_safe(bcx, bcy, yaw_deg=140.0, z_hint=self.bldg_roof_z["res_29"] + 40.0)
                            else:
                                self.fps_player.deploy_at_safe(bcx - 2400.0, bcy + 2400.0, yaw_deg=-135.0)
                        try:
                            unreal.EditorLevelLibrary.editor_set_game_view(True)
                        except Exception:
                            pass
                        self.fps_player.set_banner(f"Боец переброшен к позиции {bk or 'Припять'}", 2.0)
                    else:
                        self.enter_manual_control(bk)
                elif cmd == "teleport_player":
                    if self.fps_player:
                        tx = float(msg.get("x", 25800.0))
                        ty = float(msg.get("y", -24800.0))
                        self.fps_player.overview_mode = False
                        self.fps_player.mouse_locked = True
                        self.fps_player._prev_cursor_xy = None
                        pool_e = self.enemies + ([self.general_unit] if self.general_unit else [])
                        if pool_e:
                            ne = min(pool_e, key=lambda e: math.hypot((e["x"] - self.sx) - tx, (e["y"] - self.sy) - ty))
                            yaw_t = math.degrees(math.atan2((ne["y"] - self.sy) - ty, (ne["x"] - self.sx) - tx))
                        else:
                            yaw_t = math.degrees(math.atan2(-ty, -tx)) if math.hypot(tx, ty) > 200.0 else 142.0
                        self.fps_player.deploy_at_safe(tx, ty, yaw_deg=yaw_t)
                        try:
                            unreal.EditorLevelLibrary.editor_set_game_view(True)
                        except Exception:
                            pass
                        self.fps_player.set_banner("Боец переброшен в выбранную точку карты!", 2.2)
                elif cmd == "manual_fire":
                    if self.fps_player:
                        self.fps_player.fire_shot()
                    else:
                        self.manual_fire()
                elif cmd == "exit_manual":
                    if self.fps_player:
                        if getattr(self.fps_player, "recon_drone", None) and self.fps_player.recon_drone.active:
                            self.fps_player.recon_drone.exit(play_sfx=False)
                        self.fps_player.overview_mode = True
                        self.fps_player.ensure_camera_pilot(False)
                        self.fps_player._set_cursor_hidden(False)
                    self.exit_manual_control()
                elif cmd == "toggle_recon_drone":
                    if self.fps_player and getattr(self.fps_player, "recon_drone", None):
                        self.fps_player.recon_drone.toggle()
                elif cmd == "recon_yolo_lock":
                    if self.fps_player and getattr(self.fps_player, "recon_drone", None):
                        self.fps_player.recon_drone.arty.update_yolo_lock(msg)
                elif cmd == "recon_call_artillery":
                    if self.fps_player and getattr(self.fps_player, "recon_drone", None):
                        rd_obj = self.fps_player.recon_drone
                        if msg.get("cls"):
                            rd_obj.arty.update_yolo_lock(msg)
                        rd_obj.arty.request_fire_mission()
                elif cmd == "recon_launch_fpv":
                    if self.fps_player and getattr(self.fps_player, "recon_drone", None):
                        rd_obj = self.fps_player.recon_drone
                        if msg.get("cls"):
                            rd_obj.arty.update_yolo_lock(msg)
                        if getattr(rd_obj, "fpv", None):
                            rd_obj.fpv.launch_from_recon(enter_goggles=bool(msg.get("goggles", False)))
                elif cmd == "fpv_yolo_lock":
                    if self.fps_player and getattr(self.fps_player, "recon_drone", None):
                        rd_obj = self.fps_player.recon_drone
                        if getattr(rd_obj, "fpv", None):
                            rd_obj.fpv.update_fpv_yolo_lock(msg)
                elif cmd == "neural_detections":
                    kind = msg.get("kind", "")
                    dets = msg.get("dets", [])
                    if kind == "recon":
                        best_d = dets[0] if dets else None
                        gid = msg.get("group_id", "")
                        self.latest_neural_telemetry["recon"] = {
                            "conf": round(float(best_d["conf"]), 2) if best_d else 0.0,
                            "count": len(dets),
                            "team": gid,
                            "source": "CUDA_YOLO",
                            "ts": time.time(),
                        }
                        team = self.strike_teams.get(gid)
                        if team and best_d:
                            team["recon_conf"] = max(team["recon_conf"], float(best_d["conf"]))
                            if team["stage"] == "RECON_SCAN":
                                team["stage"] = "KAMIKAZE_STRIKE"
                                self._log(f"[YOLO Тепловизор] {team['name_ru']} засёк цель ({best_d['conf']:.2f}) -> выпуск 6-DOF FPV!")
                    elif kind == "fpv":
                        best_d = next((d for d in dets if d.get("cls_name") in ("soldier", "vehicle", "boat", "window_opening")), dets[0] if dets else None)
                        did = msg.get("drone_id", "")
                        self.latest_neural_telemetry["fpv"] = {
                            "conf": round(float(best_d["conf"]), 2) if best_d else 0.0,
                            "cls": best_d.get("cls_name", "-") if best_d else "-",
                            "count": len(dets),
                            "drone_id": did,
                            "source": "CUDA_YOLO",
                            "ts": time.time(),
                        }
                        if did and best_d:
                            for en in self.enemies:
                                if en["id"] == did:
                                    en["yolo_err_xy"] = (float(best_d["ex"]), float(best_d["ey"]))
                                    en["yolo_ts"] = time.time()
                                    gid_e = en.get("group_id", "")
                                    if gid_e in self.strike_teams:
                                        self.strike_teams[gid_e]["fpv_conf"] = max(self.strike_teams[gid_e]["fpv_conf"], float(best_d["conf"]))
                                    break
                elif cmd == "reset_match":
                    self.reset_match()
            except Exception:
                pass

    def build_hud_state(self, include_static: bool = False) -> dict:
        if self.sandbox_p6_mode and (not include_static) and getattr(self, "_p6_bldg_states_cache", None) is not None:
            bldg_states = self._p6_bldg_states_cache
            bldg_meta = {}
        else:
            bldg_states = {}
            bldg_meta = {}
            for bk, bi in self.destr_eng.all_coords.items():
                nw = int(bi.get("num_wings", 1))
                cw = len(self.destr_eng.bldg_state[bk]["collapsed_wings"])
                bldg_states[bk] = ("ruin" if cw >= nw else ("half" if cw > 0 else "intact"))
                if include_static:
                    bldg_meta[bk] = {
                        "x": round(bi["building_center_ue4_cm"][0], 0),
                        "y": round(bi["building_center_ue4_cm"][1], 0),
                        "title": bi.get("title", bk),
                    }
            if self.sandbox_p6_mode:
                self._p6_bldg_states_cache = bldg_states

        boat_xy = None
        if self.boat_alive and self.pool_boat:
            bl = self.pool_boat[0].get_actor_location()
            boat_xy = [round(bl.x - self.sx, 0), round(bl.y - self.sy, 0)]

        ord_dict = None
        if self.current_order:
            ord_dict = {
                "wave": self.current_order.wave_num,
                "time_choice": self.current_order.time_choice,
                "main_corridor": dg_ai.CORRIDOR_NAMES_RU[self.current_order.main_corridor],
                "flank_corridor": dg_ai.CORRIDOR_NAMES_RU[self.current_order.flank_corridor],
                "doctrine": dg_ai.DOCTRINE_NAMES_RU[self.current_order.doctrine],
                "reason_ru": self.current_order.reason_ru,
                "rl_episode": self.current_order.rl_episode,
                "rl_loss": self.current_order.rl_loss,
            }

        active_leaders = {e["id"]: e for e in self.enemies if e["kind"] == "SQUAD_LEADER"}
        enemies_out = []
        if self.general_unit:
            g = self.general_unit
            enemies_out.append({
                "id": g["id"], "kind": "DRONE_GENERAL", "x": round(g["x"] - self.sx, 0), "y": round(g["y"] - self.sy, 0),
                "hp": int(g["hp"]), "max_hp": int(g["max_hp"]), "leader_id": None, "c2": True,
            })
        for e in self.enemies:
            c2_ok = True if e["kind"] == "SQUAD_LEADER" else (e.get("leader_id") in active_leaders)
            enemies_out.append({
                "id": e["id"], "kind": e["kind"], "x": round(e["x"] - self.sx, 0), "y": round(e["y"] - self.sy, 0),
                "hp": int(e["hp"]), "max_hp": int(e["max_hp"]), "leader_id": e.get("leader_id"), "c2": c2_ok,
            })

        c2_groups = []
        for lid, l in active_leaders.items():
            sub_cnt = sum(1 for e in self.enemies if e.get("leader_id") == lid)
            c2_groups.append({
                "name": l.get("leader_name_ru", "Группа"), "subs": sub_cnt,
                "state": l.get("state", "ESCORTING"), "focus": l.get("focus_bkey", ""),
            })

        out = {
            "day": self.day,
            "best_day": self.best_day,
            "wave": self.wave,
            "phase": self.phase,
            "sandbox_p6": self.sandbox_p6_mode,
            "perf_fps": float(getattr(self, "live_fps", 60.0)),
            "perf_ms": float(getattr(self, "live_frame_ms", 16.6)),
            "p6_counts": dict(getattr(self, "p6_counts", {})),
            "p6_timer_s": round(float(getattr(self, "p6_stage2_timer", 300.0)), 1),
            "p6_stage2_phase": str(getattr(self, "p6_stage2_phase", "DEPLOY_5MIN")),
            "p6_stage2": {
                "inf_moving": sum(1 for a in self.infantry.agents if a.get("state") in ("MOVE", "RELOCATE", "CLIMB_STAIRS", "DESCEND_STAIRS", "SEEK_SHELTER")) if getattr(self, "infantry", None) else 0,
                "inf_reloading": sum(1 for a in self.infantry.agents if a.get("ak_reloading") or a.get("aa_reloading_pose")) if getattr(self, "infantry", None) else 0,
                "ak_shots": int(getattr(self.infantry, "ak_shots_fired", 0)) if getattr(self, "infantry", None) else 0,
                "ak_reloads_done": int(getattr(self.infantry, "ak_reloads_completed", 0)) if getattr(self, "infantry", None) else 0,
                "alife_moves": int(getattr(self.infantry, "alife_relocations", 0)) if getattr(self, "infantry", None) else 0,
                "aa_mounts": len(self.air_defense.mounts) if getattr(self, "air_defense", None) else 0,
                "aa_reloading": sum(1 for m in self.air_defense.mounts if m.get("state") == "RELOADING") if getattr(self, "air_defense", None) else 0,
                "aa_shots": int(getattr(self.air_defense, "aa_shots_fired", 0)) if getattr(self, "air_defense", None) else 0,
                "aa_reloads_done": int(getattr(self.air_defense, "aa_reloads_completed", 0)) if getattr(self, "air_defense", None) else 0,
                "tracers": len(self.air_defense.active_tracers) if getattr(self, "air_defense", None) else 0,
                "flares_active": len(getattr(self.air_defense, "active_flares", [])) if getattr(self, "air_defense", None) else 0,
                "flares_launched": int(getattr(self.air_defense, "flares_launched", 0)) if getattr(self, "air_defense", None) else 0,
                "inf_flare_cued": sum(1 for a in self.infantry.agents if a.get("flare_vis_ok")) if getattr(self, "infantry", None) else 0,
                "aa_flare_cued": sum(1 for m in self.air_defense.mounts if m.get("flare_vis_ok")) if getattr(self, "air_defense", None) else 0,
                "shots_without_flare_los": int(getattr(self.infantry, "shots_without_flare_los", 0)) + int(getattr(self.air_defense, "shots_without_flare_los", 0)),
            },
            "phase_timer": round(self.phase_timer, 1),
            "tod": self.tod_current,
            "resources": int(self.resources),
            "pier_hp": int(self.pier_hp),
            "pier_max_hp": int(self.pier_max_hp),
            "kills": self.kills_total,
            "kill_feed": self.kill_feed.hud_dict() if getattr(self, "kill_feed", None) is not None else {},
            "game_over": self.game_over,
            "manual_unit": self.manual_unit_id,
            "boat_xy": boat_xy,
            "boat_hp": int(getattr(self, "boat_hp", 0)),
            "general_alive": bool(self.general_unit and self.general_unit["hp"] > 0.0),
            "defenders": [
                {
                    "id": d["id"], "bkey": d["bkey"], "role": d["role"],
                    "x": round(d["x"] - self.sx, 0), "y": round(d["y"] - self.sy, 0),
                    "hp": int(d["hp"]), "max_hp": int(d["max_hp"]), "lvl": d["level"],
                    "alife_state": d.get("alife_state", "HOLDING"),
                    "cover_mode": d.get("cover_mode", "ROOF"),
                    "callsign": d.get("callsign", ""),
                    "dest_bkey": d.get("reloc_dest_bkey", ""),
                }
                for d in self.defenders
            ],
            "strike_teams": [
                {
                    "id": t["group_id"],
                    "name": t["name_ru"],
                    "stage": t["stage"],
                    "focus": t["focus_bkey"],
                    "fails": t["failed_attempts"],
                    "arty_left": t["arty_salvos_left"],
                    "recon_conf": round(t["recon_conf"], 2),
                    "fpv_conf": round(t["fpv_conf"], 2),
                    "pending_fpv": len(t["hold_spawns"]),
                }
                for t in self.strike_teams.values()
            ],
            "neural": self.latest_neural_telemetry,
            "enemies": enemies_out,
            "c2_groups": c2_groups,
            "bldg_states": bldg_states,
            "order": ord_dict,
            "rl_episodes": self.general_ai.episode_count,
            "rl_last_reward": round(self.general_ai.last_reward, 2),
            "artillery_atmo": {
                "crimson_alpha": round(float(getattr(self, "_crimson_alpha", 0.0)), 3),
                "barrage_fog_alpha": round(float(getattr(self, "_barrage_fog_alpha", 0.0)), 3),
                "active_lingering_smokes": len(getattr(self, "active_lingering_smokes", [])),
                "last_salvo_shells": int(getattr(self, "_last_salvo_shells", 0)),
                "skydome_mid_ok": bool(getattr(self, "skydome_mid", None) is not None),
            },
            "log": self.hud_log[-5:],
        }
        if include_static:
            out["bldg_meta"] = bldg_meta
        if getattr(self, "fps_player", None):
            out["fps_player"] = self.fps_player.hud_dict()
        return out

    def _prewarm_shaders_step(self):
        if self._warm_frames == 0:
            self._warm_frames = 1
            sample_pools = [self.pool_loiter, self.pool_btr, self.pool_usv, self.pool_leader, self.pool_arty_truck, self.pool_arty_gun, self.pool_soldier, self.pool_emp["AA_ROOF"]]
            for idx, grp in enumerate(sample_pools):
                if grp:
                    a = grp[0]
                    self._show(a)
                    a.set_actor_location(unreal.Vector(self.sx + idx * 150.0, self.sy, self.sz - 2800.0), False, True)
                    self._warm_actors.append(a)
        elif self._warm_frames < 3:
            self._warm_frames += 1
        elif self._warm_frames == 3:
            self._warm_frames = 4
            for a in self._warm_actors:
                self._hide(a)
            self._warm_actors = []
        elif self.sandbox_p6_mode and getattr(self, "arch_breach", None) and hasattr(self.arch_breach, "prewarm_next_p6_building"):
            self.arch_breach.prewarm_next_p6_building()

    def _tick_general_orbit(self, dt: float):
        if not self.general_unit:
            return
        g = self.general_unit
        if g["hp"] <= 0.0:
            self.general_unit = None
            return
        g["phase"] += dt * 0.28
        mc = CORRIDORS[g["corridor"]]["entry"]
        if self.phase == "MORNING_SUPPLY":
            cx, cy, rad_x, rad_y, alt = 22000.0 + self.sx, 4000.0 + self.sy, 11500.0, 9500.0, 11500.0 + self.sz
        else:
            cx, cy, rad_x, rad_y, alt = mc[0] + self.sx, mc[1] + self.sy, 7200.0, 5200.0, 10400.0 + self.sz
        nx = cx + math.cos(g["phase"]) * rad_x
        ny = cy + math.sin(g["phase"] * 2.0) * rad_y
        vx, vy = nx - g["x"], ny - g["y"]
        g["x"], g["y"], g["z"] = nx, ny, alt
        yaw = math.degrees(math.atan2(vy, vx)) if math.hypot(vx, vy) > 1.0 else (math.degrees(g["phase"]) + 90.0)
        bank_roll = 18.0 * math.cos(g["phase"])
        g["act"].set_actor_location_and_rotation(unreal.Vector(nx, ny, alt), unreal.Rotator(bank_roll, 0.0, yaw), False, True)

    @staticmethod
    def _write_telemetry_batch(lines):
        if not lines:
            return
        try:
            with _TELE_LOCK:
                with open(TELEMETRY_PATH, "a", encoding="utf-8") as _tf:
                    _tf.writelines(lines)
        except Exception:
            pass

    def tick(self, dt):
        n_sub = max(1, min(8, int(getattr(self, "sim_time_scale", 1))))
        if n_sub <= 1:
            self._tick_step(dt, 1)
        else:
            for _ in range(n_sub):
                self._tick_step(dt, n_sub)

    def _tick_step(self, dt, n_sub=1):
        try:
            if (not self.w_sim) or (not unreal.EditorLevelLibrary.get_pie_worlds(False)):
                return
        except Exception:
            return
        t_py0 = time.perf_counter()
        raw_dt = max(0.0005, float(dt))
        dt = min(0.05, max(0.001, raw_dt))
        try:
            self.destr_eng.tick(dt)
        except Exception as exc:
            errs = getattr(self, "_logged_errs", None)
            if errs is None:
                errs = set()
                self._logged_errs = errs
            msg = f"destr:{exc}"
            if msg not in errs:
                errs.add(msg)
                unreal.log_warning(f"[PripyatDefense] {msg}")

        self._poll_udp_commands()
        self._tick_artillery_he_explosions(dt)
        if getattr(self, "kill_feed", None) is not None:
            self.kill_feed.tick(dt)
        self._prewarm_shaders_step()
        self._tick_tod(dt)
        self._tick_barrage_atmosphere(dt)
        if not self.sandbox_p6_mode:
            self._tick_general_orbit(dt)

        if self.manual_cooldown > 0.0:
            self.manual_cooldown -= dt

        if self.game_over:
            # Withdraw surviving Group Leaders back to outer perimeter (never endlessly orbit cafe!)
            rem_l = []
            for e in self.enemies:
                if e["kind"] == "SQUAD_LEADER":
                    sp = CORRIDORS[e["corridor"]]["spawn"]
                    tx, ty = sp[0] + self.sx, sp[1] + self.sy
                    dx, dy = tx - e["x"], ty - e["y"]
                    dlen = math.hypot(dx, dy)
                    if dlen < 1200.0:
                        self._hide(e["act"])
                        continue
                    step = min(dlen, e["speed"] * dt)
                    e["x"] += (dx / max(1.0, dlen)) * step
                    e["y"] += (dy / max(1.0, dlen)) * step
                    yaw = math.degrees(math.atan2(dy, dx))
                    e["act"].set_actor_location_and_rotation(unreal.Vector(e["x"], e["y"], e["z"]), unreal.Rotator(15.0, 0.0, yaw), False, True)
                    rem_l.append(e)
                else:
                    self._hide(e["act"])
            self.enemies = rem_l
        else:
            try:
                self._tick_defense(dt)
            except Exception as exc:
                errs = getattr(self, "_logged_errs", None)
                if errs is None:
                    errs = set()
                    self._logged_errs = errs
                msg = f"def:{exc}"
                if msg not in errs:
                    errs.add(msg)
                    unreal.log_warning(f"[PripyatDefense] {msg}")

        fps_ms_cur = 0.0
        if getattr(self, "fps_player", None):
            t_fps0 = time.perf_counter()
            try:
                self.fps_player.tick(dt)
            except Exception as exc:
                errs = getattr(self, "_logged_errs", None)
                if errs is None:
                    errs = set()
                    self._logged_errs = errs
                msg = f"fps:{exc}"
                if msg not in errs:
                    errs.add(msg)
                    unreal.log_warning(f"[PripyatDefense] {msg}")
            fps_ms_cur = (time.perf_counter() - t_fps0) * 1000.0

        if self.sandbox_p6_mode and float(getattr(self, "p6_stage2_timer", 0.0)) > 0.0:
            self.p6_stage2_timer = max(0.0, float(self.p6_stage2_timer) - dt)
            if self.p6_stage2_timer <= 0.0 and getattr(self, "p6_stage2_phase", "") == "DEPLOY_5MIN":
                self.p6_stage2_phase = "COMBAT_ACTIVE"
                self._log("⏱ 05:00 ЗАВЕРШЕНЫ — ОБОРОНА РАЙОНА Р6 РАЗВЁРНУТА!")

        if getattr(self, "infantry", None):
            try:
                self.infantry.tick(dt)
            except Exception as exc:
                errs = getattr(self, "_logged_errs", None)
                if errs is None:
                    errs = set()
                    self._logged_errs = errs
                msg = f"inf:{exc}"
                if msg not in errs:
                    errs.add(msg)
                    unreal.log_warning(f"[PripyatDefense] {msg}")

        if getattr(self, "air_defense", None):
            try:
                self.air_defense.tick(dt)
            except Exception as exc:
                errs = getattr(self, "_logged_errs", None)
                if errs is None:
                    errs = set()
                    self._logged_errs = errs
                msg = f"aa:{exc}"
                if msg not in errs:
                    errs.add(msg)
                    unreal.log_warning(f"[PripyatDefense] {msg}")

        # Periodic on-screen status banner inside UE4 viewport (suppressed in FPS view where HUD overlay renders)
        self._viewport_hud_timer += dt
        if self._viewport_hud_timer >= 2.0:
            self._viewport_hud_timer = 0.0
            if not (self.fps_player and not self.fps_player.overview_mode):
                if self.game_over:
                    banner = f"[ПОРАЖЕНИЕ — День {self.day}, Волна {self.wave}] Штаб «Кафе Припять» разрушен! Нажмите [R] (Сброс партии) в окне Командира."
                    unreal.SystemLibrary.print_string(self.w_sim, banner, True, False, unreal.LinearColor(1.0, 0.28, 0.28, 1.0), 2.1)
                else:
                    ph_ru = {"MORNING_SUPPLY": "УТРО", "WAVE_COMBAT": f"ВОЛНА {self.wave}"}.get(self.phase, self.phase)
                    status = (
                        f"[ОБОРОНА ПРИПЯТИ] День {self.day} | {ph_ru} ({max(0, int(self.phase_timer))}с) | "
                        f"Штаб Кафе/Пристань: {int(self.pier_hp)}/{int(self.pier_max_hp)} HP | "
                        f"Ресурсы: {int(self.resources)} | Опорников: {len(self.defenders)} | Врагов: {len(self.enemies)}"
                    )
                    unreal.SystemLibrary.print_string(self.w_sim, status, True, False, unreal.LinearColor(0.35, 0.92, 1.0, 1.0), 2.05)

        # Update Tracer Bolts
        rem_tr = []
        for tr in self.tracers:
            tr["t"] += dt
            a = tr["t"] / tr["dur"]
            if a >= 1.0:
                self._hide(tr["act"])
                continue
            p0, p1 = tr["p0"], tr["p1"]
            tr["act"].set_actor_location(
                unreal.Vector(p0[0] + (p1[0] - p0[0]) * a, p0[1] + (p1[1] - p0[1]) * a, p0[2] + (p1[2] - p0[2]) * a),
                False, True,
            )
            rem_tr.append(tr)
        self.tracers = rem_tr

        # Push compact HUD state (~12.5 Hz in FPS mode, 10 Hz in Commander RTS mode)
        self.snapshot_timer += dt
        self.static_timer += dt
        snap_interval = 0.12
        if self.snapshot_timer >= snap_interval:
            self.snapshot_timer = 0.0
            inc_st = (not self.static_sent) or (self.static_timer >= 3.0)
            if inc_st:
                self.static_sent = True
                self.static_timer = 0.0
            try:
                payload = json.dumps(self.build_hud_state(include_static=inc_st), ensure_ascii=False).encode("utf-8")
                self.hud_send_sock.sendto(payload, self.hud_addr)
            except Exception:
                pass

        # 1-Hz zero-overhead frame-time & gameplay flight recorder
        py_ms = (time.perf_counter() - t_py0) * 1000.0
        self._last_py_ms = py_ms
        frame_ms = (raw_dt * 1000.0) / float(max(1, n_sub))
        step_wall = min(0.05, raw_dt) if int(getattr(self, "sim_time_scale", 1)) > 1 else min(0.25, raw_dt)
        self._match_elapsed += step_wall
        if getattr(self, "match_logger", None):
            try:
                self.match_logger.tick(self, step_wall)
            except Exception:
                pass
        self._tele_acc_t += step_wall
        self._tele_frames += 1
        self._tele_dt_sum += frame_ms
        if frame_ms > self._tele_dt_max:
            self._tele_dt_max = frame_ms
        self._tele_py_sum += py_ms
        if py_ms > self._tele_py_max:
            self._tele_py_max = py_ms
        self._tele_inf_sum = float(getattr(self, "_tele_inf_sum", 0.0)) + (float(getattr(self.infantry, "last_tick_ms", 0.0)) if getattr(self, "infantry", None) else 0.0)
        self._tele_fps_sum = float(getattr(self, "_tele_fps_sum", 0.0)) + fps_ms_cur

        if self._tele_acc_t >= 0.45:
            nf = max(1, self._tele_frames)
            avg_fms = self._tele_dt_sum / nf
            self.live_frame_ms = round(avg_fms, 1)
            self.live_fps = round(1000.0 / max(1.0, avg_fms), 1)
            rec = {
                "t": round(self._match_elapsed, 1),
                "day": self.day,
                "wave": self.wave,
                "phase": self.phase,
                "tod": self.tod_current,
                "fps": round(1000.0 / max(1.0, avg_fms), 1),
                "frame_avg_ms": round(avg_fms, 2),
                "frame_max_ms": round(self._tele_dt_max, 2),
                "py_avg_ms": round(self._tele_py_sum / nf, 2),
                "py_max_ms": round(self._tele_py_max, 2),
                "inf_avg_ms": round(self._tele_inf_sum / nf, 2),
                "fps_avg_ms": round(self._tele_fps_sum / nf, 2),
                "enemies": len(self.enemies),
                "smokes": len(self.destr_eng.active_smokes),
                "fires": len(self.destr_eng.active_fireballs),
                "shards": len(self.destr_eng.active_shards),
                "collapses": len(self.destr_eng.active_collapses),
                "defenders": len(self.defenders),
                "pier_hp": int(self.pier_hp),
                "inf_online": sum(1 for a in self.infantry.agents if a.get("sk_act") is not None) if getattr(self, "infantry", None) else 0,
                "inf_moving": sum(1 for a in self.infantry.agents if a.get("state") in ("MOVE", "SEEK_SHELTER")) if getattr(self, "infantry", None) else 0,
                "inf_ms": float(getattr(self.infantry, "last_tick_ms", 0.0)) if getattr(self, "infantry", None) else 0.0,
                "aa_ms": float(getattr(self.air_defense, "last_tick_ms", 0.0)) if getattr(self, "air_defense", None) else 0.0,
                "elev_m": round(float(getattr(self.fps_player, "elev_cm", 0.0)) / 100.0, 1) if self.fps_player else 0.0,
                "rprof": str(getattr(self.fps_player, "render_profile", "GROUND")) if self.fps_player else "GROUND",
                "event": self.hud_log[-1] if self.hud_log else "",
            }
            self._tele_acc_t = 0.0
            self._tele_frames = 0
            self._tele_dt_sum = 0.0
            self._tele_dt_max = 0.0
            self._tele_py_sum = 0.0
            self._tele_py_max = 0.0
            self._tele_inf_sum = 0.0
            self._tele_fps_sum = 0.0
            self._tele_pending_lines.append(json.dumps(rec, ensure_ascii=False) + "\n")
            if len(self._tele_pending_lines) >= 2:
                batch = list(self._tele_pending_lines)
                self._tele_pending_lines = []
                threading.Thread(target=self._write_telemetry_batch, args=(batch,), daemon=True).start()

    def _tick_defense(self, dt):
        if self.sandbox_p6_mode:
            return
        self.phase_timer -= dt

        # Morning Supply Boat Movement + Mooring on Open Water (`X = 34250`)
        if self.phase == "MORNING_SUPPLY" and self.boat_alive:
            if not self.boat_delivered:
                self.boat_progress = min(1.0, self.boat_progress + dt / 22.0)
                seg_f = self.boat_progress * (len(SUPPLY_SPLINE_XY) - 1)
                s_i = min(len(SUPPLY_SPLINE_XY) - 2, int(seg_f))
                loc_f = seg_f - s_i
                p0, p1 = SUPPLY_SPLINE_XY[s_i], SUPPLY_SPLINE_XY[s_i + 1]
                bx = p0[0] + (p1[0] - p0[0]) * loc_f + self.sx
                by = p0[1] + (p1[1] - p0[1]) * loc_f + self.sy
                yaw_b = math.degrees(math.atan2(p1[1] - p0[1], p1[0] - p0[0])) + REAL_ASSET_SPECS["SUPPLY_BOAT"]["yaw_offset_deg"]
                if self.pool_boat:
                    self.pool_boat[0].set_actor_location_and_rotation(
                        unreal.Vector(bx, by, RIVER_Z_CM + self.sz + REAL_ASSET_SPECS["SUPPLY_BOAT"]["z_offset_cm"]),
                        unreal.Rotator(0.0, 0.0, yaw_b), False, True,
                    )
                if self.boat_progress >= 1.0:
                    self.boat_delivered = True
                    self.boat_unload_timer = 3.5
                    cargo = int(round((280 + 45 * self.day) * max(0.35, self.boat_hp / self.boat_max_hp)))
                    self.resources += cargo
                    self._log(f"Катер ошвартовался у пристани и разгрузился! +{cargo} ресурсов.")
                    self.alife.on_morning_supply(self.day)
                    if getattr(self, "fps_player", None):
                        self.fps_player.on_supply_boat_arrived()
            elif self.boat_unload_timer > 0.0:
                self.boat_unload_timer -= dt
                if self.boat_unload_timer <= 0.0 and self.pool_boat:
                    self._hide(self.pool_boat[0])

        # Autonomous S.T.A.L.K.E.R. A-Life Garrison Update & Evacuation
        self.alife.tick(dt)

        # Mid-wave Drone General C2 Pulse & Hunter-Killer Team Stage Progression
        if self.phase == "WAVE_COMBAT":
            self.c2_pulse_timer -= dt
            if self.c2_pulse_timer <= 0.0:
                self.c2_pulse_timer = 7.5
                self._general_c2_pulse()

            for gid, tm in self.strike_teams.items():
                if tm["arty_cooldown"] > 0.0:
                    tm["arty_cooldown"] = max(0.0, tm["arty_cooldown"] - dt)
                ldr_alive = any(e["id"] == tm["leader_id"] for e in self.enemies)
                if not ldr_alive:
                    if tm["hold_spawns"]:
                        self.pending_spawns.extend(tm["hold_spawns"])
                        tm["hold_spawns"] = []
                    continue
                if tm["stage"] == "RECON_SCAN":
                    tm["scan_t"] += dt
                    # Promote once thermal YOLO confirms target or after 3.8s onboard thermal LOS confirmation
                    if tm["scan_t"] >= 3.8:
                        tm["stage"] = "KAMIKAZE_STRIKE"
                        if tm["recon_conf"] <= 0.0:
                            tm["recon_conf"] = 0.62
                        self._log(f"[{tm['name_ru']}] Тепловизор подтвердил цель -> вылет 6-DOF FPV!")
                if tm["stage"] in ("KAMIKAZE_STRIKE", "ARTY_ESCALATION") and tm["hold_spawns"]:
                    self.pending_spawns.extend(tm["hold_spawns"])
                    tm["hold_spawns"] = []

        # Live Dual-YOLO Sensor Capture (staggered 256x144 / 256x192, <= ~1.8 Hz)
        self._tick_neural_sensors(dt)

        # Staggered Wave Spawns & Artillery Battery Barrages
        rem_sp = []
        for sp in self.pending_spawns:
            sp["delay"] -= dt
            if sp["delay"] <= 0.0:
                self._spawn_enemy(sp["branch"], sp["corridor"], 0.0, sp.get("leader_id"), sp.get("group_id", ""), sp.get("ambush", False))
            else:
                rem_sp.append(sp)
        self.pending_spawns = rem_sp

        active_leader_map = {e["id"]: e for e in self.enemies if e["kind"] == "SQUAD_LEADER"}
        rem_ar = []
        for ar in self.pending_artillery:
            ar["delay"] -= dt
            if ar["delay"] <= 0.0:
                bk = ar["bkey"]
                spotter_alive = (ar.get("leader_id") in active_leader_map)
                if not spotter_alive:
                    self._log("Корректировщик ZALA-5 сбит — артзалп ушёл мимо опорного пункта!")
                    gx, gy, gz = ar["gun_xyz"]
                    self._spawn_tracer((gx, gy, gz), (gx + 4000.0, gy + 1500.0, gz + 3500.0), is_human=False)
                    continue
                bx, by, bgz = self.destr_eng.all_coords[bk]["building_center_ue4_cm"]
                jammed = any(
                    d["role"] == "EW_JAMMER" and math.hypot(d["x"] - (bx + self.sx), d["y"] - (by + self.sy)) < d["range_cm"]
                    for d in self.defenders
                )
                if jammed and self.rng.random() < 0.55:
                    self._log(f"РЭБ сбила наведение артиллерии по {bk}!")
                else:
                    gx, gy, gz = ar["gun_xyz"]
                    self._spawn_tracer((gx, gy, gz), (bx + self.sx, by + self.sy, bgz + self.sz + 950.0), is_human=False)
                    self.destr_eng.enqueue_strike(bk, mode="artillery", delay_s=0.0, auto_reset_done=False)
                    self._log(f"БАТАРЕЯ Д-30 накрыла {self.destr_eng.all_coords[bk].get('title', bk)}!")
                    surviving = []
                    for d in self.defenders:
                        if d["bkey"] == bk:
                            d["hp"] -= 130.0
                            self.wave_dmg_dealt += 130.0
                            if d["hp"] <= 0.0:
                                self._retire_defender(d)
                                continue
                        surviving.append(d)
                    self.defenders = surviving
            else:
                rem_ar.append(ar)
        self.pending_artillery = rem_ar

        # Human Defender Targeting & Firing (can also engage General & Group Leaders!)
        night_stealth_mul = 0.72 if self.tod_current == "NIGHT" else 1.0
        ew_domes = [d for d in self.defenders if d["role"] == "EW_JAMMER"]
        targets_all = self.enemies + ([self.general_unit] if self.general_unit else [])

        for d in self.defenders:
            d["cd"] -= dt
            if d["cd"] > 0.0 or not targets_all:
                continue
            d["cd"] = d["rof"]
            eff_range = d["range_cm"] * (1.0 if d["role"] in ("AA_ROOF", "EW_JAMMER") else night_stealth_mul)

            best_e, best_dist = None, 1e18
            marked_id = getattr(getattr(getattr(self, "fps_player", None), "recon_drone", None), "marked_enemy_id", None)
            for e in targets_all:
                k_e = e["kind"]
                if d["role"] == "INFANTRY" and k_e in ("DRONE_GENERAL", "SQUAD_LEADER", "USV_NAVAL"):
                    continue
                if d["role"] == "EW_JAMMER" and k_e not in ("FPV_KAMIKAZE", "LOITERING_WING", "SQUAD_LEADER"):
                    continue
                if d["role"] == "AT_PIER" and k_e not in ("UGV_GROUND", "BTR_APC", "USV_NAVAL"):
                    continue
                dist = math.sqrt((e["x"] - d["x"]) ** 2 + (e["y"] - d["y"]) ** 2 + (e["z"] - d["z"]) ** 2)
                eff_d = dist * (0.45 if marked_id and e["id"] == marked_id else 1.0)
                if dist <= eff_range and eff_d < best_dist:
                    best_dist = eff_d
                    best_e = e

            if best_e:
                if d["role"] == "EW_JAMMER":
                    best_e["jam"] += d["dmg"] * 0.45
                    best_e["hp"] -= d["dmg"] * 0.55
                else:
                    self._spawn_tracer((d["x"], d["y"], d["z"] + 135.0), (best_e["x"], best_e["y"], best_e["z"]), is_human=True)
                    best_e["hp"] -= d["dmg"]
                if best_e["hp"] <= 0.0 or best_e["jam"] >= 100.0:
                    d["kills"] += 1
                    self._kill_enemy(best_e, hit_vfx=True, bounty_mul=1.0)
                    if best_e is not self.general_unit:
                        self.enemies = [x for x in self.enemies if x is not best_e]
                    targets_all = [x for x in targets_all if x is not best_e]

        # Precompute subordinate centroids for Tier 2 Group Leaders (O(N))
        sub_centroids = {}
        for e in self.enemies:
            lid = e.get("leader_id")
            if lid:
                cx_s, cy_s, cnt_s = sub_centroids.get(lid, (0.0, 0.0, 0))
                sub_centroids[lid] = (cx_s + e["x"], cy_s + e["y"], cnt_s + 1)

        rem_en = []
        active_leader_map = {e["id"]: e for e in self.enemies if e["kind"] == "SQUAD_LEADER"}
        pending_leaders = {sp.get("leader_id") for sp in self.pending_spawns} | {ar.get("leader_id") for ar in self.pending_artillery}

        for e in self.enemies:
            k = e["kind"]

            if k == "SQUAD_LEADER":
                # EW jammers slow/degrade Group Leader relay
                for ed in ew_domes:
                    if math.hypot(ed["x"] - e["x"], ed["y"] - e["y"]) < ed["range_cm"]:
                        e["jam"] += 16.0 * dt
                if e["jam"] >= 100.0:
                    self._kill_enemy(e, hit_vfx=True, bounty_mul=1.0)
                    continue

                lid = e["id"]
                e["phase"] += dt * 0.72
                if lid in sub_centroids:
                    e["state"] = "ESCORTING"
                    sx_tot, sy_tot, scnt = sub_centroids[lid]
                    cx_g, cy_g = sx_tot / scnt, sy_tot / scnt
                    tx = cx_g + math.cos(e["phase"]) * 3200.0
                    ty = cy_g + math.sin(e["phase"]) * 3200.0
                elif lid in pending_leaders:
                    e["state"] = "ESCORTING"
                    c_ent = CORRIDORS[e["corridor"]]["entry"]
                    tx = c_ent[0] + self.sx + math.cos(e["phase"]) * 2800.0
                    ty = c_ent[1] + self.sy + math.sin(e["phase"]) * 2800.0
                else:
                    # Subordinate group finished: withdraw cleanly back to outer exit!
                    e["state"] = "WITHDRAWING"
                    sp = CORRIDORS[e["corridor"]]["spawn"]
                    tx, ty = sp[0] + self.sx, sp[1] + self.sy
                    if math.hypot(tx - e["x"], ty - e["y"]) < 1000.0:
                        self._hide(e["act"])
                        continue

                dx, dy = tx - e["x"], ty - e["y"]
                dlen = max(1.0, math.hypot(dx, dy))
                step = min(dlen, e["speed"] * dt)
                e["x"] += (dx / dlen) * step
                e["y"] += (dy / dlen) * step
                yaw = math.degrees(math.atan2(dy, dx))
                e["act"].set_actor_location_and_rotation(unreal.Vector(e["x"], e["y"], e["z"]), unreal.Rotator(20.0, 0.0, yaw), False, True)
                rem_en.append(e)
                continue

            ldr_obj = active_leader_map.get(e.get("leader_id"))
            c2_linked = (ldr_obj is not None)
            coord_mul = 1.0 if c2_linked else 0.68

            if k == "USV_NAVAL":
                is_boat_tgt = bool(e.get("ambush") and self.boat_alive and not self.boat_delivered and self.pool_boat)
                if is_boat_tgt:
                    bl = self.pool_boat[0].get_actor_location()
                    tx, ty, tz = bl.x, bl.y, bl.z
                else:
                    tx, ty, tz = PIER_DOCK_XY[0] + self.sx, PIER_DOCK_XY[1] + self.sy, RIVER_Z_CM + self.sz
                dx, dy = tx - e["x"], ty - e["y"]
                dist = max(1.0, math.hypot(dx, dy))
                step = e["speed"] * coord_mul * dt
                e["x"] += (dx / dist) * min(dist, step)
                e["y"] += (dy / dist) * min(dist, step)
                if not is_boat_tgt:
                    e["x"] = max(34100.0 + self.sx, e["x"])
                e["z"] = RIVER_Z_CM + self.sz + REAL_ASSET_SPECS["USV_NAVAL"]["z_offset_cm"]
                yaw = math.degrees(math.atan2(dy, dx)) + e.get("yaw_off", 0.0)
                e["act"].set_actor_location_and_rotation(unreal.Vector(e["x"], e["y"], e["z"]), unreal.Rotator(0.0, 0.0, yaw), False, True)
                hit_boat = is_boat_tgt and dist <= 780.0
                hit_pier = (not is_boat_tgt) and (dist <= 680.0 or e["x"] <= (34150.0 + self.sx))
                if hit_boat or hit_pier:
                    self._hide(e["act"])
                    self.destr_eng.spawn_detonation_vfx((e["x"], e["y"], e["z"] + 80.0), RIVER_Z_CM + self.sz, scale_mul=1.15, emit_rising_plume=True)
                    if is_boat_tgt:
                        self.boat_hp -= 140.0
                        self.wave_dmg_dealt += 140.0
                        if self.boat_hp <= 0.0:
                            self.boat_alive = False
                            self._hide(self.pool_boat[0])
                            self._log("Морские БЭК потопили катер снабжения!")
                    else:
                        self._apply_pier_hq_damage(145.0, (31850.0 + self.sx, -25500.0 + self.sy, 320.0 + self.sz), "Удар морского БЭК по пристани")
                    continue
                rem_en.append(e)
                continue

            # Tier 3 Air / Ground Units -> Engage active FPS soldier nearby OR priority defender / Cafe Pripyat HQ!
            fps = getattr(self, "fps_player", None)
            fps_active = bool(fps and (not fps.downed) and (not fps.overview_mode))
            tgt_def = None
            target_is_pier = False
            target_is_player = False
            if fps_active and k == "FPV_KAMIKAZE" and (abs(hash(e["id"])) % 4 == 0) and math.hypot(fps.x - e["x"], fps.y - e["y"]) < 9500.0:
                target_is_player = True
                tgt_bkey = ""
                tx, ty, tz = fps.x, fps.y, fps.z + 115.0
            elif self.defenders:
                if c2_linked and ldr_obj.get("focus_bkey"):
                    fbk = ldr_obj["focus_bkey"]
                    cands_f = [d for d in self.defenders if d["bkey"] == fbk]
                    tgt_def = cands_f[0] if cands_f else min(self.defenders, key=lambda d: math.hypot(d["x"] - e["x"], d["y"] - e["y"]))
                else:
                    tgt_def = min(self.defenders, key=lambda d: math.hypot(d["x"] - e["x"], d["y"] - e["y"]))
                tgt_bkey = tgt_def["bkey"]
                tx, ty, tz = tgt_def["x"], tgt_def["y"], tgt_def["z"]
            else:
                target_is_pier = True
                tgt_bkey = "kafe_pripyat"
                tx, ty = self._clamp_point_to_box_surface(e["x"], e["y"], tgt_bkey)
                tz = self._fast_ground_z(tx, ty) + 420.0

            dx, dy, dz = tx - e["x"], ty - e["y"], tz - e["z"]
            dist = max(1.0, math.sqrt(dx * dx + dy * dy + dz * dz))
            dist_2d = max(1.0, math.hypot(dx, dy))
            step = e["speed"] * coord_mul * dt

            if k == "FPV_KAMIKAZE" and e.get("acro") is not None:
                for ed in ew_domes:
                    if math.hypot(ed["x"] - e["x"], ed["y"] - e["y"]) < ed["range_cm"]:
                        e["jam"] += 46.0 * dt
                if e["jam"] >= 100.0 or e["acro"].flight_t > 22.0:
                    self._kill_enemy(e, hit_vfx=True, bounty_mul=1.0)
                    continue

                quad = e["acro"]
                guid = e["guidance"]
                cov_mode = tgt_def.get("cover_mode", "ROOF") if tgt_def else "GROUND"
                is_indoor = bool(tgt_def and cov_mode in ("WINDOW", "DEEP_COVER"))
                ab = getattr(self, "arch_breach", None)

                # Approach trajectory: roof dive vs 2-stage horizontal window/arch entry
                if is_indoor and dist_2d > 2000.0:
                    ox_w = math.cos(math.radians(tgt_def["yaw"]))
                    oy_w = math.sin(math.radians(tgt_def["yaw"]))
                    wp = (tx + ox_w * 1550.0, ty + oy_w * 1550.0, tz + 60.0)
                    term_flag = False
                elif (not is_indoor) and dist_2d > 3000.0:
                    wp = (tx - (dx / dist_2d) * 2400.0, ty - (dy / dist_2d) * 2400.0, max(tz + 2600.0, self._fast_ground_z(tx, ty) + 2800.0))
                    term_flag = False
                else:
                    wp = (tx, ty, tz)
                    term_flag = True

                # Honest bearing-only input: use live CUDA YOLO lock if recent (< 1.5s), else onboard camera FOV projection
                err_xy = None
                if (time.time() - float(e.get("yolo_ts", 0.0))) < 1.5 and e.get("yolo_err_xy") is not None:
                    err_xy = e["yolo_err_xy"]
                elif dist_2d < 4800.0:
                    cpos, _, cf, cr, cu = quad.camera_pose_cm()
                    proj = guid.project_world_to_cam((tx, ty, tz), cpos, cf, cr, cu)
                    if proj is not None:
                        err_xy = (proj[0], proj[1])

                wind_mps = (self.destr_eng.wind_vx / 100.0, self.destr_eng.wind_vy / 100.0, 0.0)
                thr, pr, rr, yr = guid.compute_controls(quad, dt, wp, yolo_err_xy=err_xy, cruise_mps=(23.0 if c2_linked else 17.0), terminal=term_flag)
                px_0, py_0, pz_0 = quad.x_cm, quad.y_cm, quad.z_cm
                nx_q, ny_q, nz_q = quad.step(dt, thr, pr, rr, yr, wind_mps=wind_mps, jam_norm=min(1.0, e["jam"] / 100.0))
                r_deg, p_deg, y_deg = quad.to_ue4_rotator()
                e["x"], e["y"], e["z"] = nx_q, ny_q, nz_q
                e["act"].set_actor_location_and_rotation(
                    unreal.Vector(nx_q, ny_q, nz_q),
                    unreal.Rotator(r_deg, p_deg, y_deg + e.get("yaw_off", 0.0)),
                    False, True,
                )

                # Real line-trace wall / arch-hole / ground collision
                imp_xyz = None
                hit_shielded_wall = False
                hw = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(px_0, py_0, pz_0),
                    unreal.Vector(nx_q, ny_q, nz_q),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    self._drone_ignores,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                if hw:
                    hp = hw.to_tuple()[5]
                    if not (ab and ab.passable(hp.x, hp.y, hp.z)):
                        imp_xyz = (float(hp.x), float(hp.y), float(hp.z))
                        hit_shielded_wall = True
                gz_q = self._fast_ground_z(nx_q, ny_q)
                d_tgt = math.sqrt((tx - nx_q) ** 2 + (ty - ny_q) ** 2 + (tz - nz_q) ** 2)
                if (imp_xyz is not None) or d_tgt <= 360.0 or nz_q <= gz_q + 55.0:
                    if imp_xyz is None:
                        imp_xyz = (nx_q, ny_q, max(nz_q, gz_q + 55.0))
                    self._hide(e["act"])
                    hw_tup = hw.to_tuple() if hw else None
                    hw_norm = (float(hw_tup[7].x), float(hw_tup[7].y), float(hw_tup[7].z)) if hw_tup else (0.0, 0.0, 1.0)
                    if ab and hasattr(ab, "make_drone_apartment_breach") and (tgt_def or hit_shielded_wall):
                        try:
                            ab.make_drone_apartment_breach(hw_tup, imp_xyz, hw_norm)
                        except Exception:
                            pass
                    self.destr_eng.spawn_detonation_vfx(imp_xyz, gz_q, scale_mul=0.95, emit_rising_plume=True)
                    d_imp = math.sqrt((tx - imp_xyz[0]) ** 2 + (ty - imp_xyz[1]) ** 2 + (tz - imp_xyz[2]) ** 2)
                    if fps_active:
                        pdist = math.sqrt((fps.x - imp_xyz[0]) ** 2 + (fps.y - imp_xyz[1]) ** 2 + (fps.z + 100.0 - imp_xyz[2]) ** 2)
                        if pdist < 1100.0:
                            fps.hurt_player(min(45.0, 52.0 * (1.0 - pdist / 1100.0)), "Близкий взрыв FPV-дрона")
                    if target_is_player:
                        pass
                    elif tgt_def:
                        shielded = (cov_mode == "DEEP_COVER" and d_imp > 360.0) or (hit_shielded_wall and d_imp > 430.0)
                        dmg_val = 18.0 if shielded else 115.0
                        tgt_def["hp"] -= dmg_val
                        self.wave_dmg_dealt += dmg_val
                        if tgt_def["hp"] <= 0.0:
                            self._retire_defender(tgt_def)
                            self.defenders = [dd for dd in self.defenders if dd is not tgt_def]
                        self._damage_building_structure(
                            tgt_bkey, imp_xyz, struct_dmg=85.0, breach_panels=1, cause_ru="Удар 6-DOF FPV-дрона"
                        )
                        if shielded and tgt_def["hp"] > 0.0:
                            self._record_team_fpv_failure(e.get("group_id", ""), "цель укрыта за стеной", boost=2)
                    elif target_is_pier:
                        self._apply_pier_hq_damage(95.0, imp_xyz, "Удар 6-DOF FPV по штабу")
                    continue
            elif k in ("FPV_KAMIKAZE", "LOITERING_WING"):
                for ed in ew_domes:
                    if math.hypot(ed["x"] - e["x"], ed["y"] - e["y"]) < ed["range_cm"]:
                        e["jam"] += (48.0 if k == "FPV_KAMIKAZE" else 28.0) * dt
                if e["jam"] >= 100.0:
                    self._kill_enemy(e, hit_vfx=True, bounty_mul=1.0)
                    continue
                wv = (math.sin(e["phase"] + self.phase_timer * 5.0) * 240.0 * dt) if c2_linked else 0.0
                px, py = -dy / dist, dx / dist
                e["x"] += (dx / dist) * step + px * wv
                e["y"] += (dy / dist) * step + py * wv
                e["z"] += (dz / dist) * step
                pitch = math.degrees(math.atan2(dz, dist_2d))
                yaw = math.degrees(math.atan2(dy, dx)) + e.get("yaw_off", 0.0)
                e["act"].set_actor_location_and_rotation(unreal.Vector(e["x"], e["y"], e["z"]), unreal.Rotator(0.0, pitch, yaw), False, True)

                wall_hit = (
                    tgt_bkey in self.bldg_boxes
                    and self._dist_to_box_2d(e["x"], e["y"], tgt_bkey) <= 160.0
                    and e["z"] <= (self.bldg_roof_z[tgt_bkey] + self.sz + 180.0)
                )
                if dist <= 420.0 or wall_hit:
                    self._hide(e["act"])
                    if ab and hasattr(ab, "make_drone_apartment_breach") and (tgt_def or wall_hit):
                        try:
                            ab.make_drone_apartment_breach(None, (e["x"], e["y"], e["z"]), (-dx / dist, -dy / dist, 0.0))
                        except Exception:
                            pass
                    self.destr_eng.spawn_detonation_vfx((e["x"], e["y"], e["z"]), self._fast_ground_z(e["x"], e["y"]), scale_mul=(1.25 if k == "LOITERING_WING" else 0.95), emit_rising_plume=True)
                    if fps_active:
                        pdist = math.sqrt((fps.x - e["x"]) ** 2 + (fps.y - e["y"]) ** 2 + (fps.z + 100.0 - e["z"]) ** 2)
                        if pdist < 1100.0:
                            fps.hurt_player(min(45.0, 52.0 * (1.0 - pdist / 1100.0)), "Близкий взрыв БПЛА")
                    if target_is_player:
                        pass
                    elif tgt_def:
                        dmg_val = 145.0 if k == "LOITERING_WING" else 95.0
                        tgt_def["hp"] -= dmg_val
                        self.wave_dmg_dealt += dmg_val
                        if tgt_def["hp"] <= 0.0:
                            self._retire_defender(tgt_def)
                            self.defenders = [dd for dd in self.defenders if dd is not tgt_def]
                        self._damage_building_structure(
                            tgt_bkey, (e["x"], e["y"], e["z"]),
                            struct_dmg=(175.0 if k == "LOITERING_WING" else 85.0),
                            breach_panels=(2 if k == "LOITERING_WING" else 1),
                            cause_ru=("Удар «Герани»" if k == "LOITERING_WING" else "Удар FPV-дрона"),
                        )
                    elif target_is_pier:
                        self._apply_pier_hq_damage(140.0 if k == "LOITERING_WING" else 95.0, (e["x"], e["y"], e["z"]), "Удар БПЛА по штабу")
                    continue
            else:  # UGV_GROUND or BTR_APC: street navigation, 2D building collision avoidance & firing standoff!
                wall_dist_2d = self._dist_to_box_2d(e["x"], e["y"], tgt_bkey)
                standoff_cm = 2400.0 if k == "BTR_APC" else 1650.0
                if wall_dist_2d > standoff_cm and dist_2d > standoff_cm:
                    mvx, mvy = self._step_ground_with_avoidance(e, tx, ty, step)
                    yaw = (math.degrees(math.atan2(mvy, mvx)) if math.hypot(mvx, mvy) > 1.0 else math.degrees(math.atan2(dy, dx))) + e.get("yaw_off", 0.0)
                else:
                    e["z"] = self._fast_ground_z(e["x"], e["y"])
                    yaw = math.degrees(math.atan2(dy, dx)) + e.get("yaw_off", 0.0)
                e["act"].set_actor_location_and_rotation(unreal.Vector(e["x"], e["y"], e["z"]), unreal.Rotator(0.0, 0.0, yaw), False, True)

                e["cd"] -= dt
                fire_range_2d = 14500.0 if k == "BTR_APC" else 10000.0
                base_rof = (0.85 if k == "BTR_APC" else 1.25) * (1.0 if c2_linked else 2.0)
                if dist_2d <= fire_range_2d and e["cd"] <= 0.0:
                    e["cd"] = base_rof
                    e["salvo_n"] = e.get("salvo_n", 0) + 1
                    pdist_v = math.hypot(fps.x - e["x"], fps.y - e["y"]) if fps_active else 1e9
                    if fps_active and pdist_v < 7500.0 and (pdist_v < dist_2d * 0.85 or (e["salvo_n"] % 3 == 0)):
                        px_t = (fps.x + self.rng.uniform(-90.0, 90.0), fps.y + self.rng.uniform(-90.0, 90.0), fps.z + 115.0)
                        self._spawn_tracer((e["x"], e["y"], e["z"] + 165.0), px_t, is_human=False)
                        if self.rng.random() < 0.45:
                            fps.hurt_player(16.0 if k == "BTR_APC" else 11.0, "Огонь бронетехники")
                    else:
                        tgt_xyz = (tgt_def["x"], tgt_def["y"], tgt_def["z"] + 90.0) if tgt_def else (tx, ty, tz)
                        self._spawn_tracer((e["x"], e["y"], e["z"] + 165.0), tgt_xyz, is_human=False)
                        if tgt_def:
                            shot_dmg = 30.0 if k == "BTR_APC" else 19.0
                            tgt_def["hp"] -= shot_dmg
                            self.wave_dmg_dealt += shot_dmg
                            if tgt_def["hp"] <= 0.0:
                                self._retire_defender(tgt_def)
                                self.defenders = [dd for dd in self.defenders if dd is not tgt_def]
                            if e["salvo_n"] % 4 == 0:
                                self._damage_building_structure(
                                    tgt_bkey, tgt_xyz,
                                    struct_dmg=(48.0 if k == "BTR_APC" else 30.0),
                                    breach_panels=1,
                                    cause_ru=("Огонь БТР-80" if k == "BTR_APC" else "Огонь НРТК Уран-9"),
                                )
                        elif target_is_pier:
                            self._apply_pier_hq_damage(26.0 if k == "BTR_APC" else 16.0, tgt_xyz, "Обстрел штаба с улицы")
            rem_en.append(e)
        self.enemies = rem_en

        # Check Loss Condition -> Collapse remaining Cafe Pripyat wing & withdraw surviving Leaders!
        if self.pier_hp <= 0.0:
            self.pier_hp = 0.0
            self.game_over = True
            self.phase = "GAME_OVER"
            self.pending_spawns.clear()
            self.pending_artillery.clear()
            self._clear_arty_props()
            if self.pool_boat:
                self._hide(self.pool_boat[0])
            for wn in (1, 2):
                if wn not in self.destr_eng.bldg_state["kafe_pripyat"]["collapsed_wings"]:
                    self.destr_eng.collapse_wing_now("kafe_pripyat", wn)
            cam_l = unreal.Vector(24200.0 + self.sx, -20500.0 + self.sy, 3400.0 + self.sz)
            cdx, cdy, cdz = (28800.0 + self.sx) - cam_l.x, (-25500.0 + self.sy) - cam_l.y, (350.0 + self.sz) - cam_l.z
            cam_r = unreal.Rotator(0.0, math.degrees(math.atan2(cdz, math.hypot(cdx, cdy))), math.degrees(math.atan2(cdy, cdx)))
            unreal.EditorLevelLibrary.set_level_viewport_camera_info(cam_l, cam_r)
            retreating = []
            for e in self.enemies:
                if e["kind"] == "SQUAD_LEADER":
                    e["state"] = "WITHDRAWING"
                    retreating.append(e)
                else:
                    self._hide(e["act"])
            self.enemies = retreating
            self._log(f"ПОРАЖЕНИЕ на День {self.day}! Штаб «Кафе Припять» разрушен. Нажмите [R] (Сброс партии).")
            return

        # Auto-advance Morning -> Wave, or Wave -> Training & Next Morning
        if self.phase == "MORNING_SUPPLY" and self.phase_timer <= 0.0 and not [e for e in self.enemies if e["kind"] == "USV_NAVAL"] and not self.pending_spawns:
            self.start_next_wave()
        elif self.phase == "MORNING_SUPPLY" and self.phase_timer <= -6.0:
            self.start_next_wave()
        elif self.phase == "WAVE_COMBAT":
            tactical_left = [e for e in self.enemies if e["kind"] in ("FPV_KAMIKAZE", "LOITERING_WING", "UGV_GROUND", "BTR_APC", "USV_NAVAL")]
            if (not tactical_left and not self.pending_spawns and not self.pending_artillery) or self.phase_timer <= 0.0:
                retreating = []
                for e in self.enemies:
                    if e["kind"] == "SQUAD_LEADER":
                        e["state"] = "WITHDRAWING"
                        retreating.append(e)
                    else:
                        self._hide(e["act"])
                self.enemies = retreating
                self.pending_spawns.clear()
                self.pending_artillery.clear()
                self._clear_arty_props()

                intact_now = sum(
                    1 for bk, bi in self.destr_eng.all_coords.items()
                    if len(self.destr_eng.bldg_state[bk]["collapsed_wings"]) < int(bi.get("num_wings", 1))
                )
                bldgs_destroyed = max(0, self.wave_bldgs_start - intact_now)
                reward = 0.015 * self.wave_dmg_dealt + 3.0 * bldgs_destroyed - 0.12 * self.wave_drones_lost
                self.general_ai.record_wave_outcome(reward, self.wave_dmg_dealt, bldgs_destroyed, self.wave_drones_lost, sync_save=False)

                self.day += 1
                self.best_day = max(self.best_day, self.day)
                self.resources += 110
                self._log(f"Волна {self.wave} отражена! ИИ-Генерал обновлён (Эп. #{self.general_ai.episode_count}, R={reward:.2f}).")
                self.start_morning_supply(instant_tod=False)

    def _project_cam_uv(self, pt_xyz, cam_pos, pitch_deg: float, yaw_deg: float, roll_deg: float, vfov_deg: float, aspect: float):
        cf, cr, cu = fpv_phys.basis_from_ue4_rpy(roll_deg, pitch_deg, yaw_deg)
        res = fpv_phys.Ue4ImuAcroGuidance.project_world_to_cam(pt_xyz, cam_pos, cf, cr, cu, vfov_deg=vfov_deg, aspect=aspect)
        if res is None:
            return None
        ex, ey, dist_m = res
        return (round(0.5 + 0.5 * ex, 3), round(0.5 + 0.5 * ey, 3), round(dist_m, 1))

    def _tick_neural_sensors(self, dt: float) -> None:
        self._sensor_timer += dt
        if self._sensor_timer < self._sensor_interval:
            return
        self._sensor_timer = 0.0
        self._sensor_toggle ^= 1

        t0 = time.perf_counter()
        if self._sensor_toggle == 0:
            # Feed 1: Recon UAV FLIR Thermal camera
            ldr = next((e for e in self.enemies if e["kind"] == "SQUAD_LEADER" and e.get("group_id") in self.strike_teams), None)
            if not ldr:
                ldr = next((e for e in self.enemies if e["kind"] == "SQUAD_LEADER"), None)
            if not ldr:
                return
            fbk = ldr.get("focus_bkey") or "res_75"
            if fbk in self.destr_eng.all_coords:
                bcx, bcy, bgz = self.destr_eng.all_coords[fbk]["building_center_ue4_cm"]
                tx, ty, tz = bcx + self.sx, bcy + self.sy, bgz + self.sz + 950.0
            else:
                tx, ty, tz = 0.0, 0.0, self.sz + 600.0
            dx, dy, dz = tx - ldr["x"], ty - ldr["y"], tz - ldr["z"]
            cam_p = -math.degrees(math.atan2(-dz, max(1.0, math.hypot(dx, dy))))
            cam_p = max(-72.0, min(-18.0, cam_p))
            cam_y = math.degrees(math.atan2(dy, dx))
            cam_loc = (ldr["x"], ldr["y"], ldr["z"] - 40.0)

            heat_uvs = []
            for d in self.defenders:
                uv = self._project_cam_uv((d["x"], d["y"], d["z"] + 90.0), cam_loc, cam_p, cam_y, 0.0, 65.0, 16.0 / 9.0)
                if uv and 0.04 <= uv[0] <= 0.96 and 0.04 <= uv[1] <= 0.96 and uv[2] < 480.0:
                    heat_uvs.append({"u": uv[0], "v": uv[1], "cls": "soldier", "bkey": d["bkey"]})

            fname = "recon_live.png"
            captured = False
            if (not self._fast_sensor_only) and self.sensor_recon and self._rt_recon and self.sensor_recon.capture_component2d:
                self.sensor_recon.set_actor_location_and_rotation(
                    unreal.Vector(*cam_loc), unreal.Rotator(0.0, cam_p, cam_y), False, True
                )
                self.sensor_recon.capture_component2d.capture_scene()
                unreal.RenderingLibrary.export_render_target(self.w_sim, self._rt_recon, DRONE_FEED_DIR, fname)
                captured = True

            self._sensor_seq += 1
            pkt = {
                "kind": "recon",
                "seq": self._sensor_seq,
                "group_id": ldr.get("group_id", ""),
                "drone_id": ldr["id"],
                "focus_bkey": fbk,
                "img_path": os.path.join(DRONE_FEED_DIR, fname) if captured else "",
                "heat_uvs": heat_uvs[:12],
                "tod": self.tod_current,
            }
        else:
            # Feed 2: Active 6-DOF FPV Kamikaze onboard +20 deg nose camera
            fpv_e = min(
                (e for e in self.enemies if e["kind"] == "FPV_KAMIKAZE" and e.get("acro") is not None),
                key=lambda e: self._dist_to_box_2d(e["x"], e["y"], e.get("target_bkey", "kafe_pripyat")),
                default=None,
            )
            if not fpv_e:
                return
            quad = fpv_e["acro"]
            cam_pos, (cr, cp, cy), cf, crt, cu = quad.camera_pose_cm()
            tgt_uvs = []
            for d in self.defenders:
                proj = fpv_phys.Ue4ImuAcroGuidance.project_world_to_cam((d["x"], d["y"], d["z"] + 90.0), cam_pos, cf, crt, cu)
                if proj is not None and abs(proj[0]) <= 0.96 and abs(proj[1]) <= 0.96 and proj[2] < 240.0:
                    tgt_uvs.append({"u": round(0.5 + 0.5 * proj[0], 3), "v": round(0.5 + 0.5 * proj[1], 3), "cls": "soldier"})

            fname = "fpv_live.png"
            captured = False
            if (not self._fast_sensor_only) and self.sensor_fpv and self._rt_fpv and self.sensor_fpv.capture_component2d:
                self.sensor_fpv.set_actor_location_and_rotation(
                    unreal.Vector(*cam_pos), unreal.Rotator(cr, cp, cy), False, True
                )
                self.sensor_fpv.capture_component2d.capture_scene()
                unreal.RenderingLibrary.export_render_target(self.w_sim, self._rt_fpv, DRONE_FEED_DIR, fname)
                captured = True

            self._sensor_seq += 1
            r_b, p_b, _ = quad.to_ue4_rotator()
            pkt = {
                "kind": "fpv",
                "seq": self._sensor_seq,
                "group_id": fpv_e.get("group_id", ""),
                "drone_id": fpv_e["id"],
                "img_path": os.path.join(DRONE_FEED_DIR, fname) if captured else "",
                "tgt_uvs": tgt_uvs[:8],
                "roll_deg": round(r_b, 1),
                "pitch_deg": round(p_b, 1),
                "speed_mps": round(quad.speed_mps(), 1),
                "thr": round(quad.last_throttle, 2),
                "jam": round(fpv_e.get("jam", 0.0), 0),
            }

        self.sensor_capture_ms = (time.perf_counter() - t0) * 1000.0
        if self.sensor_capture_ms > 18.0:
            self._fast_sensor_only = True
        elif self.sensor_capture_ms > 9.5 and self._sensor_interval < 0.85:
            self._sensor_interval = 0.85

        try:
            self.coproc_sock.sendto(json.dumps(pkt, ensure_ascii=False).encode("utf-8"), self.coproc_addr)
        except Exception:
            pass
