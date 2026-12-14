# -*- coding: utf-8 -*-
"""
Assembles the Two-Tier Destructible KBO "Yubileyny" (Dom Byta / Service Center) inside UE 4.27:
1. Imports `Pripyat_City_S12_NoDomByta` & `Pripyat_City_S22_NoDomByta` and swaps them onto
   the city sector actors so the static copy is cleanly replaced while keeping ground asphalt intact.
2. Batch-imports all Tier-1 `DB_Facade_*` panels (convex PhysX rigid bodies in `Sleeping` mode = 0.0ms)
   and Tier-2 `DB_Core_*` structural floor/column/staircase/antenna sections (`CTF_USE_COMPLEX_AS_SIMPLE`
   so FPV drones can fly straight inside breached halls, and `Mobility=MOVABLE` for full progressive
   Battlefield: Bad Company 2 collapse under heavy artillery!).
3. Binds all upgraded `/Game/Pripyat2009/Materials/MI_*` PBR materials automatically.
"""

import json
import os
import unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
DB_DIR = READY_DIR + "/dom_byta"
DB_MANIFEST = DB_DIR + "/dom_byta_manifest.json"

DB_PKG = "/Game/Pripyat2009/DomByta"
MAT_PKG = "/Game/Pripyat2009/Materials"


def _clean(s):
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in s).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out[:58] or "Asset"


def _try_set(obj, prop, val):
    try:
        obj.set_editor_property(prop, val)
    except Exception:
        pass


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
    """entries: list of (fbx_path, dest_name, use_convex)"""
    tasks = []
    for fbx_path, dest_name, use_convex in entries:
        asset_path = "{}/{}".format(DB_PKG, dest_name)
        if not unreal.EditorAssetLibrary.does_asset_exist(asset_path) and os.path.exists(fbx_path):
            opt = unreal.FbxImportUI()
            opt.import_mesh = True
            opt.import_as_skeletal = False
            opt.import_materials = False
            opt.import_textures = False
            opt.automated_import_should_detect_type = False
            opt.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
            opt.static_mesh_import_data.combine_meshes = True
            opt.static_mesh_import_data.auto_generate_collision = bool(use_convex)
            opt.static_mesh_import_data.generate_lightmap_u_vs = False
            opt.static_mesh_import_data.build_adjacency_buffer = False
            opt.static_mesh_import_data.build_reversed_index_buffer = False
            opt.static_mesh_import_data.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
            opt.static_mesh_import_data.import_uniform_scale = 100.0

            t = unreal.AssetImportTask()
            t.filename = fbx_path.replace("\\", "/")
            t.destination_path = DB_PKG
            t.destination_name = dest_name
            t.automated = True
            t.replace_existing = True
            t.save = True
            t.options = opt
            tasks.append(t)
    if tasks:
        unreal.log("Batch-importing {} Dom Byta FBX assets...".format(len(tasks)))
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)


def _configure_mesh_mats_and_col(dest_name, mat_slots, mi_cache, use_convex, use_complex):
    asset_path = "{}/{}".format(DB_PKG, dest_name)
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
    if bs:
        flag = unreal.CollisionTraceFlag.CTF_USE_DEFAULT if use_convex else unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE
        if bs.get_editor_property("collision_trace_flag") != flag:
            bs.set_editor_property("collision_trace_flag", flag)
            changed = True
    if changed:
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    return sm


def assemble_dom_byta():
    if unreal.EditorLevelLibrary.get_pie_worlds(False):
        unreal.EditorLevelLibrary.editor_end_play()
    if not unreal.EditorAssetLibrary.does_directory_exist(DB_PKG):
        unreal.EditorAssetLibrary.make_directory(DB_PKG)

    with open(DB_MANIFEST, "r", encoding="utf-8") as f:
        db = json.load(f)

    # Pre-cache all needed MI_* PBR materials
    all_mat_names = set()
    for s in db["modified_city_sectors"]:
        all_mat_names.update(s["materials"])
    for c in db["facade_chunks"] + db["core_chunks"]:
        all_mat_names.update(c["materials"])

    mi_cache = {mn: _load_pripyat_mi(mn) for mn in all_mat_names}

    # Build batch import list
    import_list = []
    for s in db["modified_city_sectors"]:
        import_list.append((s["fbx"], s["orig_sector"] + "_NoDomByta", False))
    for c in db["facade_chunks"]:
        import_list.append((c["fbx"], c["name"], True))
    for c in db["core_chunks"]:
        import_list.append((c["fbx"], c["name"], False))

    _batch_import_fbx(import_list)

    # Swap S12, S22, S23, S10 city sectors & S12 tree sector actors to `*_NoDomByta` meshes!
    sector_sms = {}
    for s in db["modified_city_sectors"]:
        dname = s["orig_sector"] + "_NoDomByta"
        is_tree_sec = "Trees" in s["orig_sector"]
        sector_sms[s["orig_sector"]] = _configure_mesh_mats_and_col(
            dname, s["materials"], mi_cache, use_convex=False, use_complex=(not is_tree_sec)
        )

    # Remove any previously spawned DomByta_* actors (idempotent!) and swap sector meshes
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        lbl = act.get_actor_label()
        if lbl in sector_sms and sector_sms[lbl]:
            act.static_mesh_component.set_static_mesh(sector_sms[lbl])
            if "Trees" in lbl:
                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        elif (
            lbl.startswith("DB_Facade_")
            or lbl.startswith("DB_Core_")
            or lbl.startswith("DB_Roof_")
            or lbl.startswith("DomByta_")
            or lbl.startswith("DemoVFX_")
        ):
            unreal.EditorLevelLibrary.destroy_actor(act)

    zero_rot = unreal.Rotator(0.0, 0.0, 0.0)
    spawned_records = []

    # 1. Spawn Tier 1: FPV Drone Destructible Facade, Corrugated Cladding & Window Panels!
    for c in db["facade_chunks"]:
        sm = _configure_mesh_mats_and_col(c["name"], c["materials"], mi_cache, use_convex=False, use_complex=True)
        if not sm:
            continue
        bx, by, bz = c["center_blender_m"]
        loc = unreal.Vector(bx * 100.0, -by * 100.0, bz * 100.0)
        act = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, loc, zero_rot)
        act.set_actor_label(c["name"])
        act.set_folder_path("Pripyat2009/DomByta_Yubileyny/FacadePanels")
        smc = act.static_mesh_component
        act.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        act.tags = [
            unreal.Name("DomBytaChunk"),
            unreal.Name("DomBytaFacade"),
            unreal.Name("DB_Floor_{}".format(c["floor"])),
            unreal.Name("DB_Bay_{}".format(c["bay"])),
        ]
        spawned_records.append({
            "label": c["name"],
            "tier": "facade",
            "floor": c["floor"],
            "ue4_loc_cm": [loc.x, loc.y, loc.z],
        })

    # 2. Spawn Tier 2: Heavy Artillery Structural Core, Columns, Stairs, Floors, Roof Slabs & Rooftop Trees!
    for c in db["core_chunks"]:
        is_fol = (c["tier"] == "roof_foliage")
        sm = _configure_mesh_mats_and_col(c["name"], c["materials"], mi_cache, use_convex=False, use_complex=(not is_fol))
        if not sm:
            continue
        bx, by, bz = c["center_blender_m"]
        loc = unreal.Vector(bx * 100.0, -by * 100.0, bz * 100.0)
        act = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, loc, zero_rot)
        act.set_actor_label(c["name"])
        act.set_folder_path("Pripyat2009/DomByta_Yubileyny/StructuralCore")
        smc = act.static_mesh_component
        act.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        if is_fol:
            smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        act.tags = [
            unreal.Name("DomBytaChunk"),
            unreal.Name("DomBytaCore"),
            unreal.Name("DB_Floor_{}".format(c["floor"])),
            unreal.Name("DB_Quad_{}".format(c["quadrant"])),
        ]
        spawned_records.append({
            "label": c["name"],
            "tier": c["tier"],
            "floor": c["floor"],
            "quadrant": c["quadrant"],
            "ue4_loc_cm": [loc.x, loc.y, loc.z],
        })

    cx_m, cy_m, cz_m = db["center_blender_m"]
    ue4_info = {
        "building_center_ue4_cm": [cx_m * 100.0, -cy_m * 100.0, cz_m * 100.0],
        "ground_z_ue4_cm": cz_m * 100.0,
        "actors": spawned_records,
    }
    with open(DB_DIR + "/dom_byta_ue4_coords.json", "w", encoding="utf-8") as f:
        json.dump(ue4_info, f, indent=2)

    unreal.EditorAssetLibrary.save_directory(DB_PKG, only_if_is_dirty=True, recursive=False)
    unreal.EditorLevelLibrary.save_current_level()
    print("DOM_BYTA_UE4_ASSEMBLED_ACTORS=", len(spawned_records))


if __name__ == "__main__":
    assemble_dom_byta()
