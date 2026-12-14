# -*- coding: utf-8 -*-
"""
Imports & Assembles Two-Wing (50% / 50%) Destructible School #1 and Kindergarten in UE 4.27:
  - Imports `*_Cut3` sector meshes (which preserve Dom Byta's cutouts AND remove School + Kindergarten
    plus their rooftop bushes!) and swaps them onto the live level sector actors.
  - Imports all `SC_W1_*`, `SC_W2_*`, `KD_W1_*`, `KD_W2_*` facade, core, roof, and roof-foliage modules
    into `/Game/Pripyat2009/SchoolDetsad/`.
  - Spawns all Movable lightweight actors (`SimulatePhysics=False`, `NoCollision` on facades & foliage = 0.0ms PhysX!)
    and saves `school_detsad_ue4_coords.json` + `FlyingExampleMap.umap`.
"""

import json
import os
import unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
SD_DIR = READY_DIR + "/school_detsad"
SD_MANIFEST = SD_DIR + "/school_detsad_manifest.json"

SD_PKG = "/Game/Pripyat2009/SchoolDetsad"
MAT_PKG = "/Game/Pripyat2009/Materials"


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


def _batch_import_fbx(entries):
    tasks = []
    for fbx_path, dest_name, force_reimp in entries:
        asset_path = "{}/{}".format(SD_PKG, dest_name)
        if (force_reimp or not unreal.EditorAssetLibrary.does_asset_exist(asset_path)) and os.path.exists(fbx_path):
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
            t.destination_path = SD_PKG
            t.destination_name = dest_name
            t.automated = True
            t.replace_existing = True
            t.save = True
            t.options = opt
            tasks.append(t)
    if tasks:
        unreal.log("Batch-importing {} School & Kindergarten FBX assets...".format(len(tasks)))
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)


def _configure_mesh(dest_name, mat_slots, mi_cache, use_complex):
    asset_path = "{}/{}".format(SD_PKG, dest_name)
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


def assemble_school_and_detsad():
    w_cur = unreal.EditorLevelLibrary.get_editor_world()
    if not w_cur or w_cur.get_name() != "FlyingExampleMap":
        unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")
    if not unreal.EditorAssetLibrary.does_directory_exist(SD_PKG):
        unreal.EditorAssetLibrary.make_directory(SD_PKG)

    with open(SD_MANIFEST, "r", encoding="utf-8") as f:
        mf = json.load(f)

    all_mats = set()
    import_list = []
    for s in mf["modified_sectors"]:
        all_mats.update(s["materials"])
        import_list.append((s["fbx"], s["dest_name"], True))

    for bkey, binfo in mf["buildings"].items():
        for wkey, winfo in binfo["wings"].items():
            for c in winfo["facade_chunks"] + winfo["core_chunks"]:
                all_mats.update(c["materials"])
                import_list.append((c["fbx"], c["name"], True))

    # Also re-import updated real studio-foley WAV tracks (`replace_existing=True`)!
    aud_pkg = "/Game/Pripyat2009/Audio"
    if not unreal.EditorAssetLibrary.does_directory_exist(aud_pkg):
        unreal.EditorAssetLibrary.make_directory(aud_pkg)
    aud_tasks = []
    for fn in ("SFX_School_Collapse_Full", "SFX_School_Breach_Hit", "SFX_Detsad_Collapse_Full", "SFX_Detsad_Breach_Hit"):
        wav_p = READY_DIR + "/audio/{}.wav".format(fn)
        if os.path.exists(wav_p):
            at = unreal.AssetImportTask()
            at.filename = wav_p
            at.destination_path = aud_pkg
            at.destination_name = fn
            at.automated = True
            at.replace_existing = True
            at.save = True
            aud_tasks.append(at)
    if aud_tasks:
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(aud_tasks)

    mi_cache = {mn: _load_pripyat_mi(mn) for mn in all_mats}
    _batch_import_fbx(import_list)

    sector_sms = {}
    for s in mf["modified_sectors"]:
        sector_sms[s["orig_sector"]] = (
            _configure_mesh(s["dest_name"], s["materials"], mi_cache, use_complex=(not s["is_tree"])),
            s["is_tree"],
        )

    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        lbl = act.get_actor_label()
        if lbl in sector_sms and sector_sms[lbl][0]:
            sm_sec, is_tr = sector_sms[lbl]
            act.static_mesh_component.set_static_mesh(sm_sec)
            if is_tr:
                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        elif lbl.startswith("SC_W") or lbl.startswith("KD_W") or lbl.startswith("SDVFX_"):
            unreal.EditorLevelLibrary.destroy_actor(act)

    zero_rot = unreal.Rotator(0.0, 0.0, 0.0)
    coords_out = {"buildings": {}}

    for bkey, binfo in mf["buildings"].items():
        bcx, bcy, bgz = binfo["center_blender_m"]
        b_out = {
            "key": bkey,
            "prefix": binfo["prefix"],
            "building_center_ue4_cm": [bcx * 100.0, -bcy * 100.0, bgz * 100.0],
            "wings": {},
            "actors": [],
        }
        for wkey, winfo in binfo["wings"].items():
            wcx, wcy, wgz = winfo["center_blender_m"]
            b_out["wings"][wkey] = {
                "wing_center_ue4_cm": [wcx * 100.0, -wcy * 100.0, wgz * 100.0],
            }
            w_num = int(wkey)
            for c in winfo["facade_chunks"] + winfo["core_chunks"]:
                tier = c["tier"]
                use_comp = tier in ("core", "roof_piece")
                sm = _configure_mesh(c["name"], c["materials"], mi_cache, use_complex=use_comp)
                if not sm:
                    continue
                bx, by, bz = c["center_blender_m"]
                loc = unreal.Vector(bx * 100.0, -by * 100.0, bz * 100.0)
                act = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, loc, zero_rot)
                act.set_actor_label(c["name"])
                act.set_folder_path("Pripyat2009/{}/Wing_{}".format(binfo["title"], w_num))
                smc = act.static_mesh_component
                act.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc.set_mobility(unreal.ComponentMobility.MOVABLE)
                smc.set_static_mesh(sm)
                smc.set_simulate_physics(False)
                if not use_comp:
                    smc.set_collision_profile_name(unreal.Name("NoCollision"))
                    smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)

                tier_tag = "SDFacade" if tier == "facade" else "SDCore"
                act.tags = [
                    unreal.Name("SDChunk"),
                    unreal.Name("SD_{}".format(bkey)),
                    unreal.Name("SD_Wing_{}".format(w_num)),
                    unreal.Name(tier_tag),
                ]
                b_out["actors"].append({
                    "label": c["name"],
                    "building": bkey,
                    "wing": w_num,
                    "tier": tier,
                    "floor": c["floor"],
                    "ue4_loc_cm": [loc.x, loc.y, loc.z],
                })
        coords_out["buildings"][bkey] = b_out

    with open(SD_DIR + "/school_detsad_ue4_coords.json", "w", encoding="utf-8") as f:
        json.dump(coords_out, f, indent=2)

    unreal.EditorAssetLibrary.save_directory(SD_PKG, only_if_is_dirty=True, recursive=False)
    w_ed = unreal.EditorLevelLibrary.get_editor_world()
    saved_ok = unreal.EditorLoadingAndSavingUtils.save_map(w_ed, "/Game/FlyingCPP/Maps/FlyingExampleMap")
    tot = sum(len(v["actors"]) for v in coords_out["buildings"].values())
    print("SCHOOL_DETSAD_ASSEMBLED_ACTORS=", tot, "MAP_SAVED=", saved_ok)


if __name__ == "__main__":
    assemble_school_and_detsad()
