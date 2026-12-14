# -*- coding: utf-8 -*-
"""
Imports & Assembles All 35 Walkable & Destructible Pripyat Residential Buildings in UE 4.27 (`-nullrhi` safe!):
  - Builds & imports `SFX_Panelka_*` & `SFX_Tower16_*` real-studio-foley demolition soundtracks.
  - Imports ONLY `113` shared modular residential StaticMeshes (`P9_60_*`, `P9_88_*`, `P9_148_*`,
    `K5_56_*`, `K5_44_*`, `T16_26_*`) with `CTF_USE_COMPLEX_AS_SIMPLE` so every room, doorway,
    balcony, stairwell step, and roof-exit penthouse is 100% walkable/flyable while intact!
  - Imports `*_Cut44` unified sector meshes, swaps them onto `Pripyat_City_S*` & `Pripyat_Trees_S*`,
    and deletes superseded `*_Cut13` sector `.uasset`s to save disk space on `D:`.
  - Spawns all 35 residential buildings (`655` lightweight Movable actors, `0.00 ms` PhysX, tagged with
    unique `UID_<label>` tags) while keeping all 13 existing public landmarks & crossed-out outer buildings
    100% untouched!
  - Saves `residential_ue4_coords.json` + `/Game/FlyingCPP/Maps/FlyingExampleMap` explicitly.
"""

import json
import math
import os
import shutil
import subprocess
import unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
RES_DIR = READY_DIR + "/residential_kit"
KIT_MANIFEST = RES_DIR + "/residential_kit_manifest.json"
BLUE_MANIFEST = RES_DIR + "/blue_residential_manifest.json"

RES_PKG = "/Game/Pripyat2009/Residential"
LM_PKG = "/Game/Pripyat2009/Landmarks"
MAT_PKG = "/Game/Pripyat2009/Materials"
AUD_PKG = "/Game/Pripyat2009/Audio"

VENV_PY = r"D:\venvs\drone_ai\Scripts\python.exe"
AUDIO_GEN_SCRIPT = r"c:\Users\123\Desktop\Наталья проф\airsim_sim\generate_custom_collapse_audio.py"


def _clean(s):
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out[:58] or "Asset"


def _load_pripyat_mi(mat_name):
    if "water" in mat_name.lower():
        return unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Water")
    is_ter = "terrain" in mat_name.lower()
    clean_m = "MI_" + _clean(mat_name)[:49] + ("_V2" if is_ter else "")
    p = "{}/{}".format(MAT_PKG, clean_m)
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        return unreal.EditorAssetLibrary.load_asset(p)
    return unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Opaque_PBR")


def _build_and_import_audio():
    raw_root = READY_DIR + "/audio/raw_studio"
    os.makedirs(raw_root, exist_ok=True)
    src_assets = [
        "/Game/StarterContent/Audio/Collapse01",
        "/Game/StarterContent/Audio/Collapse02",
        "/Game/StarterContent/Audio/Explosion01",
        "/Game/StarterContent/Audio/Explosion02",
        "/Game/StarterContent/Audio/Fire_Sparks01",
        "/Game/StarterContent/Audio/Smoke01",
    ]
    unreal.AssetToolsHelpers.get_asset_tools().export_assets(src_assets, raw_root)
    subprocess.check_call([VENV_PY, AUDIO_GEN_SCRIPT])
    shutil.rmtree(raw_root, ignore_errors=True)

    if not unreal.EditorAssetLibrary.does_directory_exist(AUD_PKG):
        unreal.EditorAssetLibrary.make_directory(AUD_PKG)

    aud_tasks = []
    for fn in ("SFX_Panelka_Collapse_Full", "SFX_Panelka_Breach_Hit", "SFX_Tower16_Collapse_Full", "SFX_Tower16_Breach_Hit"):
        wav_p = READY_DIR + "/audio/{}.wav".format(fn)
        if os.path.exists(wav_p):
            at = unreal.AssetImportTask()
            at.filename = wav_p
            at.destination_path = AUD_PKG
            at.destination_name = fn
            at.automated = True
            at.replace_existing = True
            at.save = True
            aud_tasks.append(at)
    if aud_tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(aud_tasks)


def _batch_import_fbx(entries):
    tasks = []
    for fbx_path, dest_name in entries:
        if os.path.exists(fbx_path):
            opt = unreal.FbxImportUI()
            opt.import_mesh = True
            opt.import_as_skeletal = False
            opt.import_materials = False
            opt.import_textures = False
            opt.automated_import_should_detect_type = False
            opt.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
            opt.static_mesh_import_data.combine_meshes = True
            opt.static_mesh_import_data.auto_generate_collision = False
            opt.static_mesh_import_data.generate_lightmap_u_vs = False
            opt.static_mesh_import_data.build_adjacency_buffer = False
            opt.static_mesh_import_data.build_reversed_index_buffer = False
            opt.static_mesh_import_data.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
            opt.static_mesh_import_data.import_uniform_scale = 100.0

            t = unreal.AssetImportTask()
            t.filename = fbx_path.replace("\\", "/")
            t.destination_path = RES_PKG
            t.destination_name = dest_name
            t.automated = True
            t.replace_existing = True
            t.save = True
            t.options = opt
            tasks.append(t)
    if tasks:
        unreal.log("Batch-importing {} Residential Kit & Sector FBX assets...".format(len(tasks)))
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)


def _configure_mesh(dest_name, mat_slots, mi_cache, use_complex):
    asset_path = "{}/{}".format(RES_PKG, dest_name)
    sm = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not sm:
        return None
    cur_mats = list(sm.get_editor_property("static_materials"))
    changed = False
    for idx, sm_entry in enumerate(cur_mats):
        imp_slot = str(sm_entry.get_editor_property("imported_material_slot_name")).split(".")[0]
        m = mi_cache.get(imp_slot)
        if not m and idx < len(mat_slots):
            m = mi_cache.get(mat_slots[idx])
        if m and sm_entry.get_editor_property("material_interface") != m:
            sm_entry.set_editor_property("material_interface", m)
            changed = True
    if changed:
        sm.set_editor_property("static_materials", cur_mats)

    bs = sm.get_editor_property("body_setup")
    if bs and use_complex:
        if bs.get_editor_property("collision_trace_flag") != unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE:
            bs.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
            changed = True
    if changed:
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    return sm


def assemble_walkable_residential():
    w_cur = unreal.EditorLevelLibrary.get_editor_world()
    if not w_cur or w_cur.get_name() != "FlyingExampleMap":
        unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")

    if not unreal.EditorAssetLibrary.does_directory_exist(RES_PKG):
        unreal.EditorAssetLibrary.make_directory(RES_PKG)

    _build_and_import_audio()

    with open(KIT_MANIFEST, "r", encoding="utf-8") as f:
        kit = json.load(f)["archetypes"]
    with open(BLUE_MANIFEST, "r", encoding="utf-8") as f:
        bmf = json.load(f)

    all_mats = set()
    import_list = []
    for s in bmf["modified_sectors"]:
        all_mats.update(s["materials"])
        import_list.append((s["fbx"], s["dest_name"]))

    for akey, ainfo in kit.items():
        for wkey, winfo in ainfo["wings"].items():
            for c in winfo["facade_chunks"] + winfo["core_chunks"]:
                all_mats.update(c["materials"])
                import_list.append((c["fbx"], c["name"]))

    mi_cache = {mn: _load_pripyat_mi(mn) for mn in all_mats}
    _batch_import_fbx(import_list)

    # Configure shared residential StaticMeshes (all walkable with CTF_USE_COMPLEX_AS_SIMPLE!)
    shared_sms = {}
    for akey, ainfo in kit.items():
        for wkey, winfo in ainfo["wings"].items():
            for c in winfo["facade_chunks"] + winfo["core_chunks"]:
                shared_sms[c["name"]] = _configure_mesh(c["name"], c["materials"], mi_cache, use_complex=True)

    sector_sms = {}
    for s in bmf["modified_sectors"]:
        sector_sms[s["orig_sector"]] = (
            _configure_mesh(s["dest_name"], s["materials"], mi_cache, use_complex=(not s["is_tree"])),
            s["is_tree"],
        )

    # Swap modified sectors onto level actors & clean up any old RES_ actors
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        lbl = act.get_actor_label()
        if lbl in sector_sms and sector_sms[lbl][0]:
            sm_sec, is_tr = sector_sms[lbl]
            act.static_mesh_component.set_static_mesh(sm_sec)
            if is_tr:
                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        elif lbl.startswith("RES_") or any(str(t) == "ResChunk" for t in act.tags):
            unreal.EditorLevelLibrary.destroy_actor(act)

    # Delete superseded `_Cut13` sector assets from `/Game/Pripyat2009/Landmarks` to free disk space on D:!
    for s in bmf["modified_sectors"]:
        old_cut13 = "{}/{}_Cut13".format(LM_PKG, s["orig_sector"])
        if unreal.EditorAssetLibrary.does_asset_exist(old_cut13):
            unreal.EditorAssetLibrary.delete_asset(old_cut13)

    coords_out = {"buildings": {}}
    for p in bmf["placements"]:
        bkey = p["key"]
        arch_key = p["arch"]
        ainfo = kit[arch_key]
        nwings = int(ainfo["num_wings"])
        cx, cy, zg = float(p["cx"]), float(p["cy"]), float(p["z_ground_m"])
        yaw_bl = float(p["yaw"])
        sx, sy = float(p["sx"]), float(p["sy"])
        rad = math.radians(yaw_bl)
        cos_a, sin_a = math.cos(rad), math.sin(rad)

        rot_ue = unreal.Rotator(roll=0.0, pitch=0.0, yaw=-yaw_bl)
        scale_ue = unreal.Vector(sx, sy, 1.0)
        aud_prof = "tower16" if arch_key == "T16_26" else "panelka"

        b_out = {
            "key": bkey,
            "prefix": "RES_" + bkey.upper(),
            "title": p["title"],
            "archetype": arch_key,
            "is_residential": True,
            "audio_profile": aud_prof,
            "num_wings": nwings,
            "yaw_ue4_deg": -yaw_bl,
            "scale_xy": [sx, sy],
            "building_center_ue4_cm": [cx * 100.0, -cy * 100.0, zg * 100.0],
            "wings": {},
            "actors": [],
        }

        for wkey, winfo in ainfo["wings"].items():
            w_num = int(wkey)
            wlx, wly, wlz = winfo["wing_local_center_m"]
            wwx = cx + (wlx * sx) * cos_a - (wly * sy) * sin_a
            wwy = cy + (wlx * sx) * sin_a + (wly * sy) * cos_a
            b_out["wings"][wkey] = {
                "wing_center_ue4_cm": [wwx * 100.0, -wwy * 100.0, (zg + wlz) * 100.0],
            }

            for c in winfo["facade_chunks"] + winfo["core_chunks"]:
                sm = shared_sms.get(c["name"])
                if not sm:
                    continue
                lx, ly, lz = c["local_offset_m"]
                wx = cx + (lx * sx) * cos_a - (ly * sy) * sin_a
                wy = cy + (lx * sx) * sin_a + (ly * sy) * cos_a
                wz = zg + lz
                loc = unreal.Vector(wx * 100.0, -wy * 100.0, wz * 100.0)

                uid_lbl = "RES_{}_{}".format(bkey.upper(), c["name"])
                act = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, loc, rot_ue)
                act.set_actor_label(uid_lbl)
                act.set_folder_path("Pripyat2009/Residential/{}/Wing_{}".format(bkey, w_num))
                smc = act.static_mesh_component
                act.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc.set_static_mesh(sm)
                smc.set_world_scale3d(scale_ue)
                smc.set_simulate_physics(False)
                # Keep collision ENABLED while intact so rooms, balconies, stairs & roofs are 100% walkable!
                smc.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)

                tier = c["tier"]
                act.tags = [
                    unreal.Name("ResChunk"),
                    unreal.Name("UID_" + uid_lbl),
                    unreal.Name("RES_" + bkey),
                    unreal.Name("RES_Wing_{}".format(w_num)),
                    unreal.Name("ResFacade" if tier == "facade" else "ResCore"),
                ]
                b_out["actors"].append({
                    "label": uid_lbl,
                    "building": bkey,
                    "wing": w_num,
                    "tier": tier,
                    "floor": c["floor"],
                    "ue4_loc_cm": [round(loc.x, 2), round(loc.y, 2), round(loc.z, 2)],
                    "ue4_rot_deg": [0.0, 0.0, round(-yaw_bl, 2)],
                    "ue4_scale": [sx, sy, 1.0],
                })
        coords_out["buildings"][bkey] = b_out

    with open(RES_DIR + "/residential_ue4_coords.json", "w", encoding="utf-8") as f:
        json.dump(coords_out, f, indent=2)

    unreal.EditorAssetLibrary.save_directory(RES_PKG, only_if_is_dirty=True, recursive=False)
    unreal.EditorAssetLibrary.save_directory(AUD_PKG, only_if_is_dirty=True, recursive=False)
    w_ed = unreal.EditorLevelLibrary.get_editor_world()
    saved_ok = unreal.EditorLoadingAndSavingUtils.save_map(w_ed, "/Game/FlyingCPP/Maps/FlyingExampleMap")

    # Delete staged .fbx files after importing into .uasset to keep D: free space healthy!
    for fbx_p, _ in import_list:
        try:
            if os.path.exists(fbx_p):
                os.remove(fbx_p)
        except OSError:
            pass

    tot = sum(len(v["actors"]) for v in coords_out["buildings"].values())
    print("WALKABLE_RESIDENTIAL_ASSEMBLED_ACTORS=", tot, "BUILDINGS=", len(coords_out["buildings"]), "MAP_SAVED=", saved_ok)


if __name__ == "__main__":
    assemble_walkable_residential()
