# -*- coding: utf-8 -*-
"""
Headless UE 4.27 Map Preparation & Scenario Export for Native C++ District P6 Mode:
  1. Imports the 15 frontline artillery & ambience WAV files into /Game/Pripyat2009/Audio.
  2. Loads /Game/FlyingCPP/Maps/FlyingExampleMap (keeps original intact!).
  3. Cleans old DefPool/DefFPS/P6Sandbox actors, applies static culling, sets RecastNavMesh STATIC.
  4. Tags SkyDome/Mist/Lights + all P6 residential & key building actors as MOVABLE with BKEY/TIER/WING tags.
  5. Sets DefaultGameMode = /Script/Blocks.PripyatP6GameMode and saves /Game/FlyingCPP/Maps/PripyatP6NativeMap.
  6. Exports configs/p6_garrison_and_buildings.json and syncs D:/AirSim_UE4/Projects/DroneFactorySim/Configs/PripyatP6/.
"""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import sys
import unreal

ROOT_DIR = r"c:\Users\123\Desktop\Наталья проф"
DEF_DIR = os.path.join(ROOT_DIR, "pripyat_defense")
SIM_DIR = os.path.join(ROOT_DIR, "airsim_sim")
for _p in (DEF_DIR, SIM_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pripyat_60hz_core as p60
import ue4_apply_zone_atmosphere as uaza
import ue4_defense_runtime as udr
import p6_sandbox_setup as p6s

WAV_SRC_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit"
AUDIO_PKG = "/Game/Pripyat2009/Audio"
WAV_NAMES = (
    "SFX_Arty_Distant_Fire",
    "SFX_Arty_Shell_Flight_1",
    "SFX_Arty_Shell_Flight_2",
    "SFX_Arty_Incoming_Whistle",
    "SFX_Arty_Incoming_Whistle_2",
    "SFX_Arty_Impact_Close",
    "SFX_Arty_Impact_Far",
    "SFX_Arty_Bldg_Blast_1",
    "SFX_Arty_Bldg_Blast_2",
    "SFX_Arty_Bldg_Blast_Far",
    "SFX_Bldg_Rubble_Cascade",
    "SFX_Arty_Canyon_Echo",
    "SFX_Arty_Radio_Deny",
    "SFX_Recon_Mark",
    "SFX_War_City_Ambience_Loop",
    "SFX_AA_Autocannon_Burst",
    "SFX_AA_Reload_Clank",
    "SFX_AA_Tracer_Whiz",
    "SFX_AA_Vulcan_Burst_Close",
    "SFX_AA_Vulcan_Burst_Far",
    "SFX_AA_ZU23_Burst_Close",
    "SFX_AA_ZU23_Burst_Far",
    "SFX_AK47_NPC_Burst_Close",
    "SFX_AK47_NPC_Burst_Far",
    "SFX_AK47_Urban_Echo",
    "SFX_FPV_Acro_Loop",
    "SFX_FPV_Arm_Beep",
    "SFX_FPV_Bldg_Blast_1",
    "SFX_FPV_Bldg_Blast_2",
    "SFX_FPV_Dive_Scream",
    "SFX_FPV_Lock_Beep",
    "SFX_FPV_Manual_Beep",
    "SFX_FPV_Static_Burst",
    "SFX_Recon_Flight_Loop",
    "SFX_Recon_Hover_Loop",
    "SFX_Recon_Link_Off",
    "SFX_Recon_Link_On",
    "SFX_Recon_Thermal_Off",
    "SFX_Recon_Thermal_On",
    "SFX_Recon_Zoom_In",
    "SFX_Recon_Zoom_Out",
    "SFX_SignalFlare_Burn",
    "SFX_SignalFlare_Launch",
)

OUT_CFG_DIR = os.path.join(ROOT_DIR, "configs")
PROJ_CFG_DIR = r"D:\AirSim_UE4\Projects\DroneFactorySim\Configs\PripyatP6"


def _import_audio_assets():
    unreal.EditorAssetLibrary.make_directory(AUDIO_PKG)
    tasks = []
    imported_paths = []
    for nm in WAV_NAMES:
        wav_path = os.path.join(WAV_SRC_DIR, nm + ".wav")
        if not os.path.exists(wav_path):
            unreal.log_warning("[P6NativePrep] Missing WAV: " + wav_path)
            continue
        t = unreal.AssetImportTask()
        t.filename = wav_path
        t.destination_path = AUDIO_PKG
        t.destination_name = nm
        t.automated = True
        t.replace_existing = True
        t.save = True
        tasks.append(t)
        imported_paths.append(AUDIO_PKG + "/" + nm)
    if tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)
    ok = 0
    for ap in imported_paths:
        if unreal.EditorAssetLibrary.does_asset_exist(ap):
            ok += 1
    unreal.log("[P6NativePrep] Audio imported/verified: %d / %d" % (ok, len(WAV_NAMES)))


class _PrepShim(object):
    def __init__(self, all_b, sx, sy, sz, world):
        class _DE(object):
            def __init__(self, coords):
                self.all_coords = coords

        self.destr_eng = _DE(all_b)
        self.w_sim = world
        self.sx = sx
        self.sy = sy
        self.sz = sz
        self.p6_placements = []
        self.bldg_roof_z = {}
        for bk, bi in all_b.items():
            max_z = max((float(r["ue4_loc_cm"][2]) for r in bi.get("actors", [])), default=1200.0)
            self.bldg_roof_z[bk] = max_z + 210.0

    def _fast_ground_z(self, x, y):
        return -45.0 + self.sz


def _trace_ground(world, x, y, z_top=900.0, z_bot=-2200.0, fallback=-40.0):
    h = unreal.SystemLibrary.line_trace_single(
        world,
        unreal.Vector(float(x), float(y), float(z_top)),
        unreal.Vector(float(x), float(y), float(z_bot)),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
        True,
        [],
        unreal.DrawDebugTrace.NONE,
        True,
        unreal.LinearColor.RED,
        unreal.LinearColor.GREEN,
        0.0,
    )
    if h is not None:
        return float(h.to_tuple()[5].z)
    return float(fallback)


def _set_actor_mobility(act, mob):
    if not act:
        return
    try:
        act.set_mobility(mob)
    except Exception:
        pass
    try:
        rc = act.get_editor_property("root_component")
        if rc:
            rc.set_mobility(mob)
    except Exception:
        pass


def _fix_cooked_materials():
    sky_m = uaza._build_zone_skydome_mat()
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary
    sk_fixed = 0
    for pkg_dir in ("/Game/Pripyat2009/AK47Kit", "/Game/Pripyat2009/P6Infantry"):
        if not eal.does_directory_exist(pkg_dir):
            continue
        for ap in eal.list_assets(pkg_dir, recursive=True):
            asset = eal.load_asset(ap)
            if isinstance(asset, unreal.Material):
                try:
                    if not asset.get_editor_property("used_with_skeletal_mesh"):
                        asset.set_editor_property("used_with_skeletal_mesh", True)
                        mel.recompile_material(asset)
                        eal.save_loaded_asset(asset, False)
                        sk_fixed += 1
                except Exception:
                    pass
    warm_mat = eal.load_asset("/Game/Pripyat2009/DefenseKit/M_Def_Tracer_Warm")
    if isinstance(warm_mat, unreal.Material) and not warm_mat.get_editor_property("used_with_skeletal_mesh"):
        warm_mat.set_editor_property("used_with_skeletal_mesh", True)
        mel.recompile_material(warm_mat)
        eal.save_loaded_asset(warm_mat, False)
        sk_fixed += 1
    unreal.log("[P6NativePrep] Rebuilt M_Zone_SkyDome & fixed %d skeletal materials" % sk_fixed)
    return sky_m


def main():
    _import_audio_assets()
    sky_mat = _fix_cooked_materials()

    unreal.log("[P6NativePrep] Loading /Game/FlyingCPP/Maps/FlyingExampleMap...")
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/FlyingCPP/Maps/FlyingExampleMap")
    world = unreal.EditorLevelLibrary.get_editor_world()

    # Clean out any old temporary pools left by Python playtests
    rm_tags = {
        "DefPool", "DefFPS", "P6Sandbox", "P6_SoldierSK", "VFX60Pool",
        "Def_Frontline_PPV", "Def_P6_WarSmoke", "Def_ScorchDecal",
        "Def_GroundCrater", "Def_BldgCrater", "Def_BreachRim",
    }
    destroyed_cnt = 0
    for act in list(unreal.EditorLevelLibrary.get_all_level_actors()):
        if not act:
            continue
        ts = {str(t) for t in act.tags}
        nm = act.get_name()
        if (ts & rm_tags) or nm.startswith(("Def_", "VFX60_", "_Tmp")):
            unreal.EditorLevelLibrary.destroy_actor(act)
            destroyed_cnt += 1
    unreal.log("[P6NativePrep] Cleaned %d temp pool actors" % destroyed_cnt)

    # Apply culling so out-of-district clutter is trimmed before baking the native map
    udr._apply_editor_static_culling(sandbox_p6_mode=True)

    # Build lookup map from all 48 Pripyat buildings
    all_b = p60._load_all_48_buildings()
    rec_map = {}
    for bk, bi in all_b.items():
        for rec in bi.get("actors", []):
            rec_map[rec["label"]] = (bk, bool(bi.get("is_residential")), rec)

    p6_keys = set(p60.Pripyat60HzEngine.P6_BUILDING_KEYS)
    sx, sy, sz = 0.0, 0.0, 0.0
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if act and act.get_actor_label() == "Pripyat_City_S12":
            l0 = act.get_actor_location()
            sx, sy, sz = float(l0.x), float(l0.y), float(l0.z)
            break

    # Tag scene actors, fix mobilities, lock RecastNavMesh STATIC, stamp BKEY_/TIER_/WING_
    existing_ppv = None
    bldg_bounds = {bk: [1e18, 1e18, 1e18, -1e18, -1e18, -1e18] for bk in p6_keys}
    tagged_bldg_actors = 0

    for act in list(unreal.EditorLevelLibrary.get_all_level_actors()):
        if not act:
            continue
        lbl = act.get_actor_label()
        kept_tags = [
            t for t in act.tags
            if not str(t).startswith(("Tag_", "BKEY_", "TIER_", "WING_"))
        ]

        if isinstance(act, unreal.RecastNavMesh):
            _set_actor_mobility(act, unreal.ComponentMobility.STATIC)
            act.tags = kept_tags
            continue

        if lbl == "Pripyat2009_Overcast_SkyDome":
            _set_actor_mobility(act, unreal.ComponentMobility.MOVABLE)
            smc = act.get_component_by_class(unreal.StaticMeshComponent)
            if smc:
                smc.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc.set_editor_property("cast_shadow", False)
                if sky_mat:
                    for midx in range(smc.get_num_materials()):
                        smc.set_material(midx, sky_mat)
            kept_tags.append(unreal.Name("Tag_ZoneSkyDome"))
            act.tags = kept_tags
            continue

        if lbl == "Pripyat2009_Mist" or isinstance(act, unreal.ExponentialHeightFog):
            fg = act.get_component_by_class(unreal.ExponentialHeightFogComponent)
            if fg:
                fg.set_mobility(unreal.ComponentMobility.MOVABLE)
                try:
                    fg.set_editor_property("enable_volumetric_fog", False)
                except Exception:
                    pass
            kept_tags.append(unreal.Name("Tag_ZoneMist"))
            act.tags = kept_tags
            continue

        if isinstance(act, unreal.DirectionalLight):
            lc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
            kept_tags.append(unreal.Name("Tag_SunLight"))
            act.tags = kept_tags
            continue

        if isinstance(act, unreal.SkyLight):
            sc = act.get_component_by_class(unreal.SkyLightComponent)
            if sc:
                sc.set_mobility(unreal.ComponentMobility.MOVABLE)
            kept_tags.append(unreal.Name("Tag_SkyLight"))
            act.tags = kept_tags
            continue

        if lbl == "Pripyat_City_S12":
            kept_tags.append(unreal.Name("Tag_CityOriginS12"))
            act.tags = kept_tags
            continue

        if isinstance(act, unreal.PostProcessVolume):
            existing_ppv = act

        # Check if this actor belongs to any of the 17 P6 buildings
        match = p60._match_actor_rec(act, rec_map)
        if match is not None:
            bk, is_res, rec = match
            if bk in p6_keys:
                tier = str(rec.get("tier", "facade"))
                wing = int(rec.get("wing", 1))
                _set_actor_mobility(act, unreal.ComponentMobility.MOVABLE)
                smcs = list(act.get_components_by_class(unreal.StaticMeshComponent))
                for smc in smcs:
                    smc.set_mobility(unreal.ComponentMobility.MOVABLE)
                    if is_res and tier == "core":
                        smc.set_visibility(False, True)
                        smc.set_editor_property("cast_shadow", False)
                    else:
                        smc.set_visibility(True, True)
                        smc.set_editor_property("cast_shadow", bool(tier == "facade"))
                        smc.set_cull_distance(1250000.0)
                    smc.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
                if is_res and tier == "core":
                    act.set_actor_hidden_in_game(True)
                else:
                    act.set_actor_hidden_in_game(False)
                    try:
                        org, ext = act.get_actor_bounds(False)
                        bb = bldg_bounds[bk]
                        bb[0] = min(bb[0], float(org.x - ext.x))
                        bb[1] = min(bb[1], float(org.y - ext.y))
                        bb[2] = min(bb[2], float(org.z - ext.z))
                        bb[3] = max(bb[3], float(org.x + ext.x))
                        bb[4] = max(bb[4], float(org.y + ext.y))
                        bb[5] = max(bb[5], float(org.z + ext.z))
                    except Exception:
                        pass
                kept_tags.extend([
                    unreal.Name("BKEY_" + bk),
                    unreal.Name("TIER_" + tier),
                    unreal.Name("WING_" + str(wing)),
                ])
                act.tags = kept_tags
                tagged_bldg_actors += 1
                continue

        act.tags = kept_tags

    if existing_ppv is None:
        existing_ppv = unreal.EditorLevelLibrary.spawn_actor_from_class(
            unreal.PostProcessVolume, unreal.Vector(0.0, 0.0, 0.0), unreal.Rotator(0.0, 0.0, 0.0)
        )
    if existing_ppv is not None:
        _set_actor_mobility(existing_ppv, unreal.ComponentMobility.MOVABLE)
        existing_ppv.set_editor_property("unbound", True)
        existing_ppv.set_editor_property("priority", 1.0)
        udr.apply_frontline_postprocess(existing_ppv)

    # Ensure DefaultGameMode is PripyatP6GameMode
    gm_cls = unreal.load_class(None, "/Script/Blocks.PripyatP6GameMode")
    if not gm_cls:
        raise RuntimeError("Could not load /Script/Blocks.PripyatP6GameMode!")
    ws = world.get_world_settings()
    ws.set_editor_property("default_game_mode", gm_cls)

    unreal.log("[P6NativePrep] Tagged %d P6 building actors; saving PripyatP6NativeMap..." % tagged_bldg_actors)
    saved = unreal.EditorLoadingAndSavingUtils.save_map(world, "/Game/FlyingCPP/Maps/PripyatP6NativeMap")
    unreal.log("[P6NativePrep] Map saved=%s" % str(saved))

    # Build scenario JSON (17 buildings, 122 units, 4 crates, 4 F1-F4 spawns, road spots, tactical slots)
    rt_shim = _PrepShim(all_b, sx, sy, sz, world)
    buildings_out = []
    bldg_roof_world = {}

    house_meta = {bk: (arch, title) for _num, bk, arch, title in p6s.P6_USER_HOUSES}
    for bk, arch, title in p6s.P6_KEY_LANDMARKS:
        house_meta[bk] = (arch, title)

    for bk in sorted(p6_keys):
        bi = all_b.get(bk, {})
        bc = bi.get("building_center_ue4_cm", [0.0, 0.0, -50.0])
        sxy = bi.get("scale_xy", [1.0, 1.0])
        is_res = bool(bi.get("is_residential", False))
        yaw_deg = float(bi.get("yaw_ue4_deg", 0.0))
        cw = [float(bc[0]) + sx, float(bc[1]) + sy, float(bc[2]) + sz]

        # Resolve accurate roof Z via trace
        rz = _trace_ground(world, cw[0], cw[1], z_top=6800.0 + sz, z_bot=-100.0 + sz, fallback=cw[2] + 2900.0)
        if not is_res:
            rz = _trace_ground(world, cw[0], cw[1], z_top=2600.0 + sz, z_bot=-100.0 + sz, fallback=cw[2] + 950.0)
        bldg_roof_world[bk] = rz

        bb = bldg_bounds[bk]
        if bb[0] > 1e17:
            bmin = [cw[0] - 1800.0, cw[1] - 1800.0, cw[2] - 50.0]
            bmax = [cw[0] + 1800.0, cw[1] + 1800.0, rz + 120.0]
        else:
            bmin = [round(bb[0], 1), round(bb[1], 1), round(bb[2], 1)]
            bmax = [round(bb[3], 1), round(bb[4], 1), round(bb[5], 1)]

        # Match PripyatP6CombatManager::MakeSixApartmentBreach archetype expectations
        raw_arch = str(bi.get("archetype", ""))
        num_wings = int(bi.get("num_wings", 2 if is_res else 1))
        if bk in ("res_100", "res_93", "res_94"):
            num_wings = 1
            cpp_arch = raw_arch or "T16_Tower"
        elif bk == "res_92_ns":
            num_wings = 2
            cpp_arch = raw_arch or "K5_56"
        elif bk == "res_92_ew":
            num_wings = 2
            cpp_arch = raw_arch or "K5_44"
        elif is_res:
            num_wings = int(bi.get("num_wings", 2))
            cpp_arch = raw_arch or "P9_88"
        else:
            cpp_arch = "LANDMARK"

        _ua, title_ru = house_meta.get(bk, ("building", bk))
        buildings_out.append({
            "key": bk,
            "title_ru": title_ru,
            "archetype": cpp_arch,
            "is_residential": is_res,
            "num_wings": num_wings,
            "yaw_deg": round(yaw_deg, 2),
            "roof_z_world": round(rz, 1),
            "scale_xyz": [round(float(sxy[0]), 4), round(float(sxy[1]), 4), 1.0],
            "center_world": [round(cw[0], 1), round(cw[1], 1), round(cw[2], 1)],
            "box_min": bmin,
            "box_max": bmax,
        })

    # Place 122 P6 garrison units deterministically via p6_sandbox_setup spot tables
    piv_specs = p6s._load_mount_pivot_specs()
    toy_spec = piv_specs["SM_P6_Toyota_AA"]
    baa_spec = piv_specs["SM_P6_Building_AA"]
    vul_spec = piv_specs["SM_P6_Minigun_Vulcan"]
    landmark_keys = set(k for k, _, _ in p6s.P6_KEY_LANDMARKS)

    def _nearest_bk(wx, wy):
        best_bk, best_d = "", 1e18
        for bitem in buildings_out:
            c = bitem["center_world"]
            dc = math.hypot(c[0] - wx, c[1] - wy)
            if dc < best_d:
                best_d = dc
                best_bk = bitem["key"]
        return best_bk

    units_out = []
    crew_slots = []
    rng = random.Random(20261215)

    def _add_unit(cls, label_ru, bkey, surface, xyz, yaw_deg, scale_xyz, mesh_path,
                  turret_mesh_path="", turret_offset=(0.0, 0.0, 0.0), is_skeletal=False, anim_path="",
                  crew_role="rifleman", assigned_mount_id=-1, win_norm=(1.0, 0.0)):
        uid = len(units_out)
        max_hp = float(p6s.P6_TARGET_MAX_HP.get(cls, 100.0))
        units_out.append({
            "id": uid,
            "cls": cls,
            "label_ru": label_ru,
            "bkey": bkey,
            "surface": surface,
            "xyz": [round(float(xyz[0]), 1), round(float(xyz[1]), 1), round(float(xyz[2]), 1)],
            "yaw_deg": round(float(yaw_deg), 2),
            "scale_xyz": [round(float(v), 3) for v in scale_xyz],
            "hp": max_hp,
            "max_hp": max_hp,
            "mesh_path": mesh_path,
            "turret_mesh_path": turret_mesh_path,
            "turret_offset": [round(float(v), 2) for v in turret_offset],
            "is_skeletal": bool(is_skeletal),
            "anim_path": anim_path,
            "crew_role": crew_role,
            "assigned_mount_id": int(assigned_mount_id),
            "window_normal": [round(float(win_norm[0]), 3), round(float(win_norm[1]), 3)],
            "north_spawn_xyz": [round(float(xyz[0]), 1), round(float(xyz[1]), 1), round(float(xyz[2]), 1)],
            "north_spawn_yaw": round(float(yaw_deg), 2),
            "bldg_entry_xyz": [round(float(xyz[0]), 1), round(float(xyz[1]), 1), round(-45.0 + sz, 1)],
        })
        return uid

    MESH_TOY = "/Game/Pripyat2009/P6Sandbox/Meshes/SM_P6_Toyota_AA.SM_P6_Toyota_AA"
    MESH_BAA = "/Game/Pripyat2009/P6Sandbox/Meshes/SM_P6_Building_AA.SM_P6_Building_AA"
    MESH_STG = "/Game/Pripyat2009/P6Sandbox/Meshes/SM_P6_StugnaP.SM_P6_StugnaP"
    MESH_VUL = "/Game/Pripyat2009/P6Sandbox/Meshes/SM_P6_Minigun_Vulcan.SM_P6_Minigun_Vulcan"
    MESH_AAT = "/Game/Pripyat2009/P6Sandbox/Meshes/SM_P6_AA_TurretHead.SM_P6_AA_TurretHead"
    MESH_VLT = "/Game/Pripyat2009/P6Sandbox/Meshes/SM_P6_Vulcan_TurretHead.SM_P6_Vulcan_TurretHead"
    MESH_SOL = "/Game/Pripyat2009/P6Infantry/SK_P6_Soldier_Samurai.SK_P6_Soldier_Samurai"
    ANIM_IDLE = "/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunIdle.A_P6_GunIdle"
    ANIM_WATCH = "/Game/Pripyat2009/P6Infantry/Anims/A_P6_ParapetWatch.A_P6_ParapetWatch"
    ANIM_CROUCH = "/Game/Pripyat2009/P6Infantry/Anims/A_P6_CrouchIdle.A_P6_CrouchIdle"

    # 1) 8x Toyota AA pickups + bed gunners
    toy_piv = toy_spec["turret_pivot_cm"]
    toy_floor = float(toy_spec.get("gunner_floor_z_cm", 45.34))
    for rx, ry, yaw_d, _desc in p6s.TOYOTA_AA_SPOTS[:8]:
        wx, wy = float(rx) + sx, float(ry) + sy
        gz = _trace_ground(world, wx, wy, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        nbk = _nearest_bk(wx, wy)
        mnt_id = _add_unit("pickup_aa", "Пикап ПВО", nbk, "ground", (wx, wy, gz), yaw_d,
                           (1.0, 1.0, 1.0), MESH_TOY, MESH_AAT, toy_piv)
        rad = math.radians(yaw_d)
        cb, sb = math.cos(rad), math.sin(rad)
        px = wx + float(toy_piv[0]) * cb - float(toy_piv[1]) * sb
        py = wy + float(toy_piv[0]) * sb + float(toy_piv[1]) * cb
        _add_unit("soldier", "Солдат (Пикап ПВО)", nbk, "ground",
                  (px - cb * 74.0, py - sb * 74.0, gz + toy_floor), yaw_d,
                  (1.0, 1.0, 1.0), MESH_SOL, is_skeletal=True, anim_path=ANIM_IDLE,
                  crew_role="pickup_gunner", assigned_mount_id=mnt_id)

    # 2) 12x Roof + 6x Ground Building AA + crew slots
    baa_piv = baa_spec["turret_pivot_cm"]
    for bk, xb, yb, yaw_d, _desc in p6s.BUILDING_AA_ROOF_SPOTS[:12]:
        res = p6s._resolve_roof_spot(rt_shim, bk, xb, yb, world, [], is_landmark=(bk in landmark_keys))
        if not res:
            continue
        wx, wy, rz = res
        mnt_id = _add_unit("aa_system", "ПВО (Крыша)", bk, "roof", (wx, wy, rz), yaw_d,
                           (1.05, 1.05, 1.05), MESH_BAA, MESH_AAT,
                           [v * 1.05 for v in baa_piv])
        rad = math.radians(yaw_d)
        crew_slots.append(("Солдат-зенитчик", bk, "roof", wx - math.cos(rad) * 82.0, wy - math.sin(rad) * 82.0, rz, yaw_d, ANIM_IDLE, mnt_id))

    for rx, ry, yaw_d, _desc in p6s.BUILDING_AA_GROUND_SPOTS[:6]:
        wx, wy = float(rx) + sx, float(ry) + sy
        gz = _trace_ground(world, wx, wy, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        nbk = _nearest_bk(wx, wy)
        mnt_id = _add_unit("aa_system", "ПВО (Земля)", nbk, "ground", (wx, wy, gz), yaw_d,
                           (1.05, 1.05, 1.05), MESH_BAA, MESH_AAT,
                           [v * 1.05 for v in baa_piv])
        rad = math.radians(yaw_d)
        crew_slots.append(("Солдат-зенитчик", nbk, "ground", wx - math.cos(rad) * 82.0, wy - math.sin(rad) * 82.0, gz, yaw_d, ANIM_IDLE, mnt_id))

    # 3) 6x Roof + 6x Ground Stugna-P (passive)
    for bk, xb, yb, yaw_d, _desc in p6s.STUGNA_ROOF_SPOTS[:6]:
        res = p6s._resolve_roof_spot(rt_shim, bk, xb, yb, world, [], is_landmark=(bk in landmark_keys))
        if res:
            _add_unit("stugna_p", "Стугна-П (Крыша)", bk, "roof", res, yaw_d, (1.08, 1.08, 1.08), MESH_STG)
    for rx, ry, yaw_d, _desc in p6s.STUGNA_GROUND_SPOTS[:6]:
        wx, wy = float(rx) + sx, float(ry) + sy
        gz = _trace_ground(world, wx, wy, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        _add_unit("stugna_p", "Стугна-П (Земля)", _nearest_bk(wx, wy), "ground", (wx, wy, gz), yaw_d, (1.08, 1.08, 1.08), MESH_STG)

    # 4) 6x Roof + 6x Ground Vulcan Miniguns + crew slots
    vul_piv = vul_spec["turret_pivot_cm"]
    for bk, xb, yb, yaw_d, _desc in p6s.VULCAN_ROOF_SPOTS[:6]:
        res = p6s._resolve_roof_spot(rt_shim, bk, xb, yb, world, [], is_landmark=(bk in landmark_keys))
        if not res:
            continue
        wx, wy, rz = res
        mnt_id = _add_unit("minigun", "Миниган (Крыша)", bk, "roof", (wx, wy, rz), yaw_d,
                           (1.08, 1.08, 1.08), MESH_VUL, MESH_VLT,
                           [v * 1.08 for v in vul_piv])
        rad = math.radians(yaw_d)
        crew_slots.append(("Расчёт Вулкана", bk, "roof", wx - math.cos(rad) * 82.0, wy - math.sin(rad) * 82.0, rz, yaw_d, ANIM_IDLE, mnt_id))

    for rx, ry, yaw_d, _desc in p6s.VULCAN_GROUND_SPOTS[:6]:
        wx, wy = float(rx) + sx, float(ry) + sy
        gz = _trace_ground(world, wx, wy, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        nbk = _nearest_bk(wx, wy)
        mnt_id = _add_unit("minigun", "Миниган (Земля)", nbk, "ground", (wx, wy, gz), yaw_d,
                           (1.08, 1.08, 1.08), MESH_VUL, MESH_VLT,
                           [v * 1.08 for v in vul_piv])
        rad = math.radians(yaw_d)
        crew_slots.append(("Расчёт Вулкана", nbk, "ground", wx - math.cos(rad) * 82.0, wy - math.sin(rad) * 82.0, gz, yaw_d, ANIM_IDLE, mnt_id))

    # 5) Remaining 64 soldiers (30 crews + 34 window/roof/patrol) -> exact 72 soldiers + 50 mounts = 122
    for lbl_ru, bk, surf, x, y, z, yaw_d, anim_p, mnt_id in crew_slots[:30]:
        _add_unit("soldier", lbl_ru, bk, surf, (x, y, z), yaw_d, (1.0, 1.0, 1.0), MESH_SOL, is_skeletal=True, anim_path=anim_p,
                  crew_role="aa_crew", assigned_mount_id=mnt_id)

    sol_now = sum(1 for u in units_out if u["cls"] == "soldier")
    need_sol = max(0, 72 - sol_now)
    flex_cands = []
    for bk, is_bal, wx, wy, z_est, wnx, wny, yaw_out in p6s._candidate_window_and_balcony_slots(rt_shim):
        gz = _trace_ground(world, wx, wy, z_est + 95.0, z_est - 75.0, z_est)
        if abs(gz - z_est) <= 85.0:
            flex_cands.append(("Солдат (Окно)" if not is_bal else "Солдат (Балкон)", bk, "window", wx, wy, gz, yaw_out, ANIM_WATCH, (wnx, wny)))
    for bk, xb, yb, yaw_d in list(p6s.ROOF_LOOKOUT_SPOTS) + list(p6s.ROOF_LOOKOUT_EXTRA_SPOTS):
        res = p6s._resolve_roof_spot(rt_shim, bk, xb, yb, world, [], is_landmark=(bk in landmark_keys))
        if res:
            flex_cands.append(("Солдат (Крыша)", bk, "roof", res[0], res[1], res[2], yaw_d, ANIM_WATCH, (math.cos(math.radians(yaw_d)), math.sin(math.radians(yaw_d)))))
    for rx, ry, yaw_d in list(p6s.OPEN_PATROL_SPOTS) + list(p6s.OPEN_PATROL_EXTRA_SPOTS):
        wx, wy = float(rx) + sx, float(ry) + sy
        gz = _trace_ground(world, wx, wy, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        flex_cands.append(("Солдат (Патруль)", _nearest_bk(wx, wy), "ground", wx, wy, gz, yaw_d, ANIM_CROUCH, (math.cos(math.radians(yaw_d)), math.sin(math.radians(yaw_d)))))

    rng.shuffle(flex_cands)
    placed_sol_pts = [(u["xyz"][0], u["xyz"][1], u["xyz"][2]) for u in units_out]
    added_flex = 0
    for lbl_ru, bk, surf, x, y, z, yaw_d, anim_p, wnorm in flex_cands:
        if added_flex >= need_sol:
            break
        if any(abs(z - pz) < 150.0 and math.hypot(x - px, y - py) < 220.0 for px, py, pz in placed_sol_pts):
            continue
        placed_sol_pts.append((x, y, z))
        _add_unit("soldier", lbl_ru, bk, surf, (x, y, z), yaw_d, (1.0, 1.0, 1.0), MESH_SOL, is_skeletal=True, anim_path=anim_p,
                  crew_role="rifleman", assigned_mount_id=-1, win_norm=wnorm)
        added_flex += 1

    # Fallback open patrol points if deduplication trimmed any slot
    k_fb = 0
    while added_flex < need_sol:
        ang = k_fb * 0.72
        rad = 1400.0 + 380.0 * k_fb
        wx = -9500.0 + sx + math.cos(ang) * rad
        wy = 24500.0 + sy + math.sin(ang) * rad
        gz = _trace_ground(world, wx, wy, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        _add_unit("soldier", "Солдат (Резерв)", _nearest_bk(wx, wy), "ground", (wx, wy, gz), (ang * 57.3) % 360.0, (1.0, 1.0, 1.0), MESH_SOL, is_skeletal=True, anim_path=ANIM_IDLE,
                  crew_role="rifleman", assigned_mount_id=-1)
        added_flex += 1
        k_fb += 1

    # Build NavMesh cover & building stairwell entry points for C++ A-Life
    for u in units_out:
        if u["cls"] == "soldier" and u["surface"] == "window":
            rt_shim.p6_placements.append({
                "kind": ("SOLDIER_BALCONY" if "Балкон" in u["label_ru"] else "SOLDIER_WINDOW"),
                "bkey": u["bkey"],
                "x": u["xyz"][0],
                "y": u["xyz"][1],
                "z": u["xyz"][2],
                "yaw": u["yaw_deg"],
            })
    cover_pts = p6s.build_p6_cover_points(rt_shim, ignores=[])
    bldg_entries = getattr(rt_shim, "p6_bldg_entries", {}) or {}

    def _entry_for(bk, ref_x, ref_y):
        ents = bldg_entries.get(str(bk), [])
        if ents:
            best = min(ents, key=lambda c: math.hypot(c["x"] - ref_x, c["y"] - ref_y))
            return [round(float(best["x"]), 1), round(float(best["y"]), 1), round(float(best["z"]), 1)]
        gz_e = _trace_ground(world, ref_x, ref_y, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        return [round(float(ref_x), 1), round(float(ref_y), 1), round(float(gz_e), 1)]

    # Assign Northern Entry dispersal staging points to all non-pickup soldiers (64 = 72 - 8)
    north_nav_spots = []
    for nx_r, ny_r, nyaw in p6s.P6_NORTH_STAGING_SPOTS:
        wx_n, wy_n = float(nx_r) + sx, float(ny_r) + sy
        gz_n = _trace_ground(world, wx_n, wy_n, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        nok, px_n, py_n, pz_n = p6s._project_nav_point(world, wx_n, wy_n, gz_n)
        if nok:
            north_nav_spots.append((px_n, py_n, pz_n, float(nyaw)))
    if not north_nav_spots:
        ex_n, ey_n = p6s.P6_NORTH_ENTRY_REL[0] + sx, p6s.P6_NORTH_ENTRY_REL[1] + sy
        gz_e0 = _trace_ground(world, ex_n, ey_n, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        north_nav_spots = [(ex_n, ey_n, gz_e0, -124.0)]

    north_used_xy = []
    n_idx = 0
    for u in units_out:
        if u["cls"] != "soldier":
            continue
        u["bldg_entry_xyz"] = _entry_for(u["bkey"], u["xyz"][0], u["xyz"][1])
        if u["crew_role"] == "pickup_gunner":
            continue
        chosen = None
        for attempt in range(42):
            base_sp = north_nav_spots[(n_idx + attempt * 5) % len(north_nav_spots)]
            if attempt == 0:
                jx, jy = base_sp[0], base_sp[1]
            else:
                jx = base_sp[0] + rng.uniform(-340.0, 340.0)
                jy = base_sp[1] + rng.uniform(-340.0, 340.0)
            nok_j, cx_j, cy_j, cz_j = p6s._project_nav_point(world, jx, jy, base_sp[2])
            if nok_j and all(math.hypot(cx_j - ox, cy_j - oy) >= 170.0 for ox, oy in north_used_xy):
                chosen = (cx_j, cy_j, cz_j, base_sp[3])
                break
        if chosen is None:
            ang_j = (n_idx * 47.0) % 360.0
            rad_j = 185.0 + (n_idx // 8) * 195.0
            sp0 = north_nav_spots[n_idx % len(north_nav_spots)]
            jx = sp0[0] + math.cos(math.radians(ang_j)) * rad_j
            jy = sp0[1] + math.sin(math.radians(ang_j)) * rad_j
            jz = _trace_ground(world, jx, jy, 420.0 + sz, -240.0 + sz, sp0[2])
            chosen = (jx, jy, jz, sp0[3])
        north_used_xy.append((chosen[0], chosen[1]))
        u["north_spawn_xyz"] = [round(chosen[0], 1), round(chosen[1], 1), round(chosen[2], 1)]
        u["north_spawn_yaw"] = round(chosen[3], 2)
        n_idx += 1

    # Export road relocation spots for Toyota AA pickups
    road_spots_out = []
    for rx, ry, yaw_d, _desc in list(p6s.TOYOTA_AA_SPOTS) + list(p6s.TOYOTA_AA_EXTRA_SPOTS):
        wx_r, wy_r = float(rx) + sx, float(ry) + sy
        gz_r = _trace_ground(world, wx_r, wy_r, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        nok_r, px_r, py_r, pz_r = p6s._project_nav_point(world, wx_r, wy_r, gz_r)
        if nok_r:
            road_spots_out.append({"xyz": [round(px_r, 1), round(py_r, 1), round(pz_r, 1)], "yaw_deg": round(float(yaw_d), 1)})

    # Export deduplicated tactical slots (windows, roofs, ground patrol & doorways)
    tactical_slots_out = []
    seen_slots = []
    def _push_tac(surf, bk, x, y, z, yaw_d, wnx, wny, air_cov):
        if any(abs(z - sz0) < 150.0 and math.hypot(x - sx0, y - sy0) < 220.0 for sx0, sy0, sz0 in seen_slots):
            return
        seen_slots.append((x, y, z))
        tactical_slots_out.append({
            "surface": surf,
            "bkey": bk,
            "xyz": [round(float(x), 1), round(float(y), 1), round(float(z), 1)],
            "yaw_deg": round(float(yaw_d), 2),
            "nx": round(float(wnx), 3),
            "ny": round(float(wny), 3),
            "air_cover": bool(air_cov),
            "entry_xyz": _entry_for(bk, x, y),
        })

    for lbl_ru, bk, surf, x, y, z, yaw_d, _anim_p, wnorm in flex_cands:
        _push_tac(surf, bk, x, y, z, yaw_d, wnorm[0], wnorm[1], (surf == "window"))
    for cp in cover_pts:
        if cp.get("nav_ok") and cp.get("type") in ("doorway", "building_corner", "vehicle_cover"):
            yd = float(cp.get("yaw", 0.0))
            _push_tac("ground", str(cp.get("bkey", "")), cp["x"], cp["y"], cp["z"], yd,
                      math.cos(math.radians(yd)), math.sin(math.radians(yd)), bool(cp.get("air_cover", False)))

    # Supply crates (4 P6 crates)
    crates_out = []
    for idx_c, (cx0, cy0) in enumerate((
        (-9150.0, 24850.0),
        (-550.0, 22650.0),
        (-17150.0, 33650.0),
        (-3150.0, 33250.0),
    )):
        wx, wy = cx0 + sx, cy0 + sy
        gz = _trace_ground(world, wx, wy, 420.0 + sz, -240.0 + sz, -40.0 + sz)
        crates_out.append({"xyz": [round(wx, 1), round(wy, 1), round(gz, 1)], "yaw_deg": float(25 * idx_c)})

    # F1-F4 player spawns (F1 = Univermag plaza ~55 m from House #7 res_78)
    r93_z = bldg_roof_world.get("res_93", 4950.0 + sz)
    spawns_out = [
        {"label_ru": "F1 Площадь Универмага", "xyz": [round(-8900.0 + sx, 1), round(24600.0 + sy, 1), round(_trace_ground(world, -8900.0 + sx, 24600.0 + sy, 420.0 + sz, -240.0 + sz, -40.0 + sz), 1)], "yaw_deg": -55.0},
        {"label_ru": "F2 Двор корпуса №9 (#81-W)", "xyz": [round(-650.0 + sx, 1), round(22800.0 + sy, 1), round(_trace_ground(world, -650.0 + sx, 22800.0 + sy, 420.0 + sz, -240.0 + sz, -40.0 + sz), 1)], "yaw_deg": 160.0},
        {"label_ru": "F3 Площадь Химчистки (№1–3)", "xyz": [round(-17300.0 + sx, 1), round(33300.0 + sy, 1), round(_trace_ground(world, -17300.0 + sx, 33300.0 + sy, 420.0 + sz, -240.0 + sz, -40.0 + sz), 1)], "yaw_deg": -35.0},
        {"label_ru": "F4 Крыша 16-этажки №2 (#93)", "xyz": [round(-19200.0 + sx, 1), round(28600.0 + sy, 1), round(r93_z + 15.0, 1)], "yaw_deg": -45.0},
    ]
    # Replace F4 cleanly with actual res_93 center
    for bitem in buildings_out:
        if bitem["key"] == "res_93":
            spawns_out[3]["xyz"] = [bitem["center_world"][0], bitem["center_world"][1], round(bitem["roof_z_world"] + 15.0, 1)]
            break

    plumes_out = [
        {"xyz": [round(float(px) + sx, 1), round(float(py) + sy, 1), round(sz, 1)], "with_fire": bool(wf)}
        for px, py, wf in udr.P6_WAR_PLUME_SPOTS
    ]
    craters_out = [
        {"xyz": [round(float(cx) + sx, 1), round(float(cy) + sy, 1), round(sz, 1)], "diameter_cm": round(float(cr) * 2.0, 1)}
        for cx, cy, cr in udr.P6_PRESEED_CRATERS
    ]

    scenario = {
        "city_offset": [round(sx, 2), round(sy, 2), round(sz, 2)],
        "buildings": buildings_out,
        "units": units_out,
        "crates": crates_out,
        "player_spawns": spawns_out,
        "war_plumes": plumes_out,
        "preseed_craters": craters_out,
        "pickup_road_spots": road_spots_out,
        "tactical_slots": tactical_slots_out,
    }

    os.makedirs(OUT_CFG_DIR, exist_ok=True)
    os.makedirs(PROJ_CFG_DIR, exist_ok=True)
    scen_path = os.path.join(OUT_CFG_DIR, "p6_garrison_and_buildings.json")
    with open(scen_path, "w", encoding="utf-8") as f:
        json.dump(scenario, f, ensure_ascii=False, indent=2)

    for fn in ("p6_native_config.json", "p6_garrison_and_buildings.json", "mothership_ppo_policy.json"):
        src = os.path.join(OUT_CFG_DIR, fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(PROJ_CFG_DIR, fn))

    unreal.log("[P6NativePrep] Exported %d buildings, %d units (%d soldiers), %d road spots, %d tactical slots" % (
        len(buildings_out), len(units_out), sum(1 for u in units_out if u["cls"] == "soldier"),
        len(road_spots_out), len(tactical_slots_out)
    ))
    print("NATIVE_P6_MAP_PREPPED_OK=1")


if __name__ == "__main__":
    main()
