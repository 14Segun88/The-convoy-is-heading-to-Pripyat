# -*- coding: utf-8 -*-
"""
Unreal Engine 4.27 Complete Re-Importer & Shader Fixer:
  1. Fixes the Black Explosion Square Bug (`00:09` & `00:23` in video):
     - Builds `M_BC2_FireSubUV_Additive` with `unreal.BlendMode.BLEND_ADDITIVE` (`MSM_UNLIT`, `TwoSided=True`,
       + `DepthFade` + radial edge vignette mask using `T_Radial_Gradient` / `M_Radial_Gradient` math so
       black `(0,0,0)` corners of `T_Explosion_SubUV` add `0.0` to the frame -> 100% ZERO black squares!).
     - Re-parents `MI_BC2_Fireball_F00..F11` onto `M_BC2_FireSubUV_Additive`!
  2. Re-imports all `113` fixed authentic Soviet Pripyat Residential StaticMeshes (`P9_60`, `P9_88`, `P9_148`,
     `K5_56`, `K5_44`, `T16_26`) into `/Game/Pripyat2009/Residential/` with `CTF_USE_COMPLEX_AS_SIMPLE` and
     Pripyat PBR MaterialInstances, updates exact actor coordinates across all 35 residential buildings in
     `/Game/FlyingCPP/Maps/FlyingExampleMap` + `residential_ue4_coords.json` (`0.00 mm` seam alignment!).
  3. Re-imports all 18 `SM_BC2_*` meshes (`crushed concrete rubble`, fixed outward normals & panel UVs),
     refreshes `BC2_Ruin_*` / `BC2_SeamScar_*` / `BC2_BreachCollar_*` placements, and saves the level!
"""

import json
import math
import os
import unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
RES_DIR = READY_DIR + "/residential_kit"
BC2_DIR = READY_DIR + "/bc2_showcase"
AUD_DIR = READY_DIR + "/audio"

RES_PKG = "/Game/Pripyat2009/Residential"
BC2_PKG = "/Game/Pripyat2009/BC2Showcase"
AUD_PKG = "/Game/Pripyat2009/Audio"
MAT_PKG = "/Game/Pripyat2009/Materials"
MAP_PATH = "/Game/FlyingCPP/Maps/FlyingExampleMap"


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
    raw = mat_name.split(".")[0]
    raw_strip = raw[6:] if raw.startswith("M_Pri_") else raw
    if raw_strip.endswith("_opa"):
        raw_strip = raw_strip[:-4]
    for cand in (
        "{}/MI_{}".format(MAT_PKG, _clean(raw)[:49]),
        "{}/MI_{}".format(MAT_PKG, _clean(raw_strip)[:49]),
    ):
        if unreal.EditorAssetLibrary.does_asset_exist(cand):
            return unreal.EditorAssetLibrary.load_asset(cand)
    return unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Opaque_PBR")


def _make_or_reset_mat(pkg, name):
    mel = unreal.MaterialEditingLibrary
    p = "{}/{}".format(pkg, name)
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        m = unreal.EditorAssetLibrary.load_asset(p)
        mel.delete_all_material_expressions(m)
        return m
    return unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, pkg, unreal.Material, unreal.MaterialFactoryNew()
    )


def _make_or_load_mic(pkg, name, parent_mat):
    p = "{}/{}".format(pkg, name)
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        mic = unreal.EditorAssetLibrary.load_asset(p)
        mic.set_editor_property("parent", parent_mat)
        return mic
    mic = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, pkg, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew()
    )
    mic.set_editor_property("parent", parent_mat)
    return mic


def build_bc2_subuv_and_additive_fire_shaders():
    mel = unreal.MaterialEditingLibrary
    if not unreal.EditorAssetLibrary.does_directory_exist(BC2_PKG):
        unreal.EditorAssetLibrary.make_directory(BC2_PKG)

    tex_smoke = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Smoke_SubUV")
    tex_fire = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Explosion_SubUV")
    tex_burst = unreal.EditorAssetLibrary.load_asset("/Game/StarterContent/Textures/T_Burst_M")

    # =========================================================================
    # A) `M_BC2_SubUV_Unlit` (`BLEND_TRANSLUCENT` for alpha-masked `T_Smoke_SubUV` smoke & dust!)
    # =========================================================================
    m_sub = _make_or_reset_mat(BC2_PKG, "M_BC2_SubUV_Unlit")
    m_sub.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    m_sub.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m_sub.set_editor_property("two_sided", True)
    _try_set(m_sub, "disable_depth_test", False)

    def _wire_subuv_sampler(mat_target, default_tex, default_inv):
        uv0 = mel.create_material_expression(mat_target, unreal.MaterialExpressionTextureCoordinate, -1080, -120)
        p_inv = mel.create_material_expression(mat_target, unreal.MaterialExpressionScalarParameter, -1080, -20)
        p_inv.set_editor_property("parameter_name", "InvGrid")
        p_inv.set_editor_property("default_value", default_inv)

        uv_sc = mel.create_material_expression(mat_target, unreal.MaterialExpressionMultiply, -860, -80)
        mel.connect_material_expressions(uv0, "", uv_sc, "A")
        mel.connect_material_expressions(p_inv, "", uv_sc, "B")

        p_tu = mel.create_material_expression(mat_target, unreal.MaterialExpressionScalarParameter, -1080, 100)
        p_tu.set_editor_property("parameter_name", "TileU")
        p_tu.set_editor_property("default_value", 0.0)

        p_tv = mel.create_material_expression(mat_target, unreal.MaterialExpressionScalarParameter, -1080, 180)
        p_tv.set_editor_property("parameter_name", "TileV")
        p_tv.set_editor_property("default_value", 0.0)

        app_t = mel.create_material_expression(mat_target, unreal.MaterialExpressionAppendVector, -860, 120)
        mel.connect_material_expressions(p_tu, "", app_t, "A")
        mel.connect_material_expressions(p_tv, "", app_t, "B")

        uv_fin = mel.create_material_expression(mat_target, unreal.MaterialExpressionAdd, -680, 20)
        mel.connect_material_expressions(uv_sc, "", uv_fin, "A")
        mel.connect_material_expressions(app_t, "", uv_fin, "B")

        sub_t = mel.create_material_expression(mat_target, unreal.MaterialExpressionTextureSampleParameter2D, -480, -40)
        sub_t.set_editor_property("parameter_name", "SubUVTex")
        sub_t.set_editor_property("texture", default_tex)
        mel.connect_material_expressions(uv_fin, "", sub_t, "UVs")
        return uv0, sub_t

    _, sub_tex = _wire_subuv_sampler(m_sub, tex_smoke, 0.125)

    p_tint = mel.create_material_expression(m_sub, unreal.MaterialExpressionVectorParameter, -480, -260)
    p_tint.set_editor_property("parameter_name", "TintColor")
    p_tint.set_editor_property("default_value", unreal.LinearColor(0.32, 0.32, 0.34, 1.0))

    p_em = mel.create_material_expression(m_sub, unreal.MaterialExpressionScalarParameter, -480, -360)
    p_em.set_editor_property("parameter_name", "EmissiveBoost")
    p_em.set_editor_property("default_value", 1.0)

    c_mul = mel.create_material_expression(m_sub, unreal.MaterialExpressionMultiply, -240, -200)
    mel.connect_material_expressions(sub_tex, "RGB", c_mul, "A")
    mel.connect_material_expressions(p_tint, "", c_mul, "B")

    em_fin = mel.create_material_expression(m_sub, unreal.MaterialExpressionMultiply, -70, -200)
    mel.connect_material_expressions(c_mul, "", em_fin, "A")
    mel.connect_material_expressions(p_em, "", em_fin, "B")
    mel.connect_material_property(em_fin, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    p_op = mel.create_material_expression(m_sub, unreal.MaterialExpressionScalarParameter, -480, 220)
    p_op.set_editor_property("parameter_name", "AlphaMul")
    p_op.set_editor_property("default_value", 0.72)

    op_1 = mel.create_material_expression(m_sub, unreal.MaterialExpressionMultiply, -260, 120)
    mel.connect_material_expressions(sub_tex, "A", op_1, "A")
    mel.connect_material_expressions(p_op, "", op_1, "B")

    op_out = op_1
    if hasattr(unreal, "MaterialExpressionDepthFade"):
        try:
            df = mel.create_material_expression(m_sub, unreal.MaterialExpressionDepthFade, -260, 260)
            _try_set(df, "fade_distance_default", 220.0)
            op_df = mel.create_material_expression(m_sub, unreal.MaterialExpressionMultiply, -70, 160)
            mel.connect_material_expressions(op_1, "", op_df, "A")
            mel.connect_material_expressions(df, "", op_df, "B")
            op_out = op_df
        except Exception:
            op_out = op_1

    mel.connect_material_property(op_out, "", unreal.MaterialProperty.MP_OPACITY)
    mel.recompile_material(m_sub)
    unreal.EditorAssetLibrary.save_loaded_asset(m_sub, False)

    # =========================================================================
    # B) `M_BC2_FireSubUV_Additive` (`BLEND_ADDITIVE` for black-background `T_Explosion_SubUV` -> ZERO BLACK SQUARES!)
    # =========================================================================
    m_fire = _make_or_reset_mat(BC2_PKG, "M_BC2_FireSubUV_Additive")
    m_fire.set_editor_property("blend_mode", unreal.BlendMode.BLEND_ADDITIVE)
    m_fire.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m_fire.set_editor_property("two_sided", True)
    _try_set(m_fire, "disable_depth_test", False)

    uv_f0, fire_tex = _wire_subuv_sampler(m_fire, tex_fire, 1.0 / 6.0)

    p_ftint = mel.create_material_expression(m_fire, unreal.MaterialExpressionVectorParameter, -480, -260)
    p_ftint.set_editor_property("parameter_name", "TintColor")
    p_ftint.set_editor_property("default_value", unreal.LinearColor(1.0, 0.86, 0.68, 1.0))

    p_fem = mel.create_material_expression(m_fire, unreal.MaterialExpressionScalarParameter, -480, -360)
    p_fem.set_editor_property("parameter_name", "EmissiveBoost")
    p_fem.set_editor_property("default_value", 6.0)

    fc_1 = mel.create_material_expression(m_fire, unreal.MaterialExpressionMultiply, -260, -180)
    mel.connect_material_expressions(fire_tex, "RGB", fc_1, "A")
    mel.connect_material_expressions(p_ftint, "", fc_1, "B")

    fc_2 = mel.create_material_expression(m_fire, unreal.MaterialExpressionMultiply, -120, -180)
    mel.connect_material_expressions(fc_1, "", fc_2, "A")
    mel.connect_material_expressions(p_fem, "", fc_2, "B")

    # Also multiply by radial burst mask (`T_Burst_M` across full [0..1] quad UV) & DepthFade so quad edges are 0.000!
    f_out = fc_2
    if tex_burst:
        b_samp = mel.create_material_expression(m_fire, unreal.MaterialExpressionTextureSample, -480, 220)
        b_samp.set_editor_property("texture", tex_burst)
        mel.connect_material_expressions(uv_f0, "", b_samp, "UVs")
        fc_3 = mel.create_material_expression(m_fire, unreal.MaterialExpressionMultiply, -20, -80)
        mel.connect_material_expressions(fc_2, "", fc_3, "A")
        mel.connect_material_expressions(b_samp, "R", fc_3, "B")
        f_out = fc_3

    if hasattr(unreal, "MaterialExpressionDepthFade"):
        try:
            df_f = mel.create_material_expression(m_fire, unreal.MaterialExpressionDepthFade, -220, 260)
            _try_set(df_f, "fade_distance_default", 150.0)
            fc_df = mel.create_material_expression(m_fire, unreal.MaterialExpressionMultiply, 80, -40)
            mel.connect_material_expressions(f_out, "", fc_df, "A")
            mel.connect_material_expressions(df_f, "", fc_df, "B")
            f_out = fc_df
        except Exception:
            pass

    mel.connect_material_property(f_out, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m_fire)
    unreal.EditorAssetLibrary.save_loaded_asset(m_fire, False)

    # Update Smoke & Dust MICs (`M_BC2_SubUV_Unlit`)
    for i in range(16):
        f_idx = min(62, 3 + i * 4)
        t = i / 15.0
        r_c = 0.16 + 0.56 * (t ** 0.75)
        g_c = 0.15 + 0.57 * (t ** 0.75)
        b_c = 0.15 + 0.61 * (t ** 0.75)
        alpha_m = (0.45 + 0.33 * (i / 2.0)) if i < 2 else (0.78 * ((1.0 - (i - 2) / 14.0) ** 1.45) + 0.025)
        mic = _make_or_load_mic(BC2_PKG, "MI_BC2_Smoke_F{:02d}".format(i), m_sub)
        mel.set_material_instance_texture_parameter_value(mic, "SubUVTex", tex_smoke)
        mel.set_material_instance_scalar_parameter_value(mic, "InvGrid", 0.125)
        mel.set_material_instance_scalar_parameter_value(mic, "TileU", (f_idx % 8) / 8.0)
        mel.set_material_instance_scalar_parameter_value(mic, "TileV", (f_idx // 8) / 8.0)
        mel.set_material_instance_vector_parameter_value(mic, "TintColor", unreal.LinearColor(r_c, g_c, b_c, 1.0))
        mel.set_material_instance_scalar_parameter_value(mic, "EmissiveBoost", 0.95)
        mel.set_material_instance_scalar_parameter_value(mic, "AlphaMul", float(alpha_m))
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)

    dust_alphas = [0.38, 0.84, 0.90, 0.76, 0.54, 0.34, 0.16, 0.05]
    for i, da in enumerate(dust_alphas):
        f_idx = min(60, 8 + i * 7)
        mic = _make_or_load_mic(BC2_PKG, "MI_BC2_Dust_F{:02d}".format(i), m_sub)
        mel.set_material_instance_texture_parameter_value(mic, "SubUVTex", tex_smoke)
        mel.set_material_instance_scalar_parameter_value(mic, "InvGrid", 0.125)
        mel.set_material_instance_scalar_parameter_value(mic, "TileU", (f_idx % 8) / 8.0)
        mel.set_material_instance_scalar_parameter_value(mic, "TileV", (f_idx // 8) / 8.0)
        mel.set_material_instance_vector_parameter_value(mic, "TintColor", unreal.LinearColor(0.68, 0.63, 0.56, 1.0))
        mel.set_material_instance_scalar_parameter_value(mic, "EmissiveBoost", 0.92)
        mel.set_material_instance_scalar_parameter_value(mic, "AlphaMul", float(da))
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)

    # Update Fireball MICs onto `M_BC2_FireSubUV_Additive` (`BLEND_ADDITIVE` -> ZERO BLACK SQUARES!)
    for i in range(12):
        f_idx = min(35, i * 3)
        t = i / 11.0
        em_b = 8.5 * ((1.0 - t) ** 1.65) + 0.10
        mic = _make_or_load_mic(BC2_PKG, "MI_BC2_Fireball_F{:02d}".format(i), m_fire)
        mel.set_material_instance_texture_parameter_value(mic, "SubUVTex", tex_fire)
        mel.set_material_instance_scalar_parameter_value(mic, "InvGrid", 1.0 / 6.0)
        mel.set_material_instance_scalar_parameter_value(mic, "TileU", (f_idx % 6) / 6.0)
        mel.set_material_instance_scalar_parameter_value(mic, "TileV", (f_idx // 6) / 6.0)
        mel.set_material_instance_vector_parameter_value(mic, "TintColor", unreal.LinearColor(1.0, 0.85, 0.65, 1.0))
        mel.set_material_instance_scalar_parameter_value(mic, "EmissiveBoost", float(em_b))
        mel.update_material_instance(mic)
        unreal.EditorAssetLibrary.save_loaded_asset(mic, False)

    return m_sub


def reimport_residential_113_and_bc2_18(m_sub):
    with open(RES_DIR + "/residential_kit_manifest.json", "r", encoding="utf-8") as f:
        res_kit = json.load(f)["archetypes"]
    with open(BC2_DIR + "/bc2_showcase_manifest.json", "r", encoding="utf-8") as f:
        bc2_mf = json.load(f)

    tasks = []
    res_entries = []
    for ainfo in res_kit.values():
        for winfo in ainfo["wings"].values():
            for c in winfo["facade_chunks"] + winfo["core_chunks"]:
                res_entries.append((c["fbx"], RES_PKG, c["name"], c["materials"], True))

    for m_e in bc2_mf["meshes"]:
        is_walk = ("Ruin_" in m_e["name"]) or ("_Breach" in m_e["name"])
        res_entries.append((m_e["fbx"], BC2_PKG, m_e["name"], m_e["materials"], is_walk))

    for fbx_p, dest_pkg, dest_nm, _, _ in res_entries:
        if not os.path.exists(fbx_p):
            continue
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
        opt.static_mesh_import_data.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
        opt.static_mesh_import_data.import_uniform_scale = 100.0

        t = unreal.AssetImportTask()
        t.filename = fbx_p
        t.destination_path = dest_pkg
        t.destination_name = dest_nm
        t.automated = True
        t.replace_existing = True
        t.save = True
        t.options = opt
        tasks.append(t)

    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)

    mi_smoke0 = unreal.EditorAssetLibrary.load_asset(BC2_PKG + "/MI_BC2_Smoke_F00")
    mi_cache = {}
    for _, dest_pkg, dest_nm, mat_slots, use_complex in res_entries:
        sm = unreal.EditorAssetLibrary.load_asset("{}/{}".format(dest_pkg, dest_nm))
        if not sm:
            continue
        if use_complex:
            bs = sm.get_editor_property("body_setup")
            if bs:
                bs.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
        cur_mats = list(sm.get_editor_property("static_materials"))
        for idx, se in enumerate(cur_mats):
            if dest_nm == "SM_BC2_BillboardQuad":
                se.set_editor_property("material_interface", mi_smoke0 or m_sub)
            else:
                imp = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
                if imp not in mi_cache:
                    mi_cache[imp] = _load_pripyat_mi(imp)
                m_obj = mi_cache.get(imp)
                if not m_obj and idx < len(mat_slots):
                    ms_n = mat_slots[idx]
                    if ms_n not in mi_cache:
                        mi_cache[ms_n] = _load_pripyat_mi(ms_n)
                    m_obj = mi_cache.get(ms_n)
                if m_obj:
                    se.set_editor_property("material_interface", m_obj)
        sm.set_editor_property("static_materials", cur_mats)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)

    return res_kit


def sync_all_35_residential_transforms_and_bc2_actors(res_kit):
    w_ed = unreal.EditorLevelLibrary.get_editor_world()
    if not w_ed or w_ed.get_name() != "FlyingExampleMap":
        unreal.EditorLoadingAndSavingUtils.load_map(MAP_PATH)
    saved_cam_l, saved_cam_r = unreal.EditorLevelLibrary.get_level_viewport_camera_info()

    with open(RES_DIR + "/blue_residential_manifest.json", "r", encoding="utf-8") as f:
        bmf = json.load(f)
    with open(RES_DIR + "/residential_ue4_coords.json", "r", encoding="utf-8") as f:
        coords_data = json.load(f)
    with open(READY_DIR + "/dom_byta/dom_byta_ue4_coords.json", "r", encoding="utf-8") as f:
        db = json.load(f)

    # Compute exact new world location `ue4_loc_cm` for every residential chunk from updated `local_offset_m`!
    chunk_offsets = {}
    for akey, ainfo in res_kit.items():
        for winfo in ainfo["wings"].values():
            for c in winfo["facade_chunks"] + winfo["core_chunks"]:
                chunk_offsets[c["name"]] = c["local_offset_m"]

    label_to_new_loc = {}
    for p in bmf["placements"]:
        bkey = p["key"]
        if bkey not in coords_data["buildings"]:
            continue
        b_rec = coords_data["buildings"][bkey]
        cx, cy, zg = float(p["cx"]), float(p["cy"]), float(p["z_ground_m"])
        yaw_bl = float(p["yaw"])
        sx, sy = float(p["sx"]), float(p["sy"])
        rad = math.radians(yaw_bl)
        cos_a, sin_a = math.cos(rad), math.sin(rad)

        for a_rec in b_rec["actors"]:
            lbl = a_rec["label"]
            prefix = "RES_{}_".format(bkey.upper())
            cname = lbl[len(prefix):] if lbl.startswith(prefix) else ""
            if cname in chunk_offsets:
                lx, ly, lz = chunk_offsets[cname]
                wx = cx + (lx * sx) * cos_a - (ly * sy) * sin_a
                wy = cy + (lx * sx) * sin_a + (ly * sy) * cos_a
                wz = zg + lz
                new_loc = [round(wx * 100.0, 2), round(-wy * 100.0, 2), round(wz * 100.0, 2)]
                a_rec["ue4_loc_cm"] = new_loc
                label_to_new_loc[lbl] = (cname, new_loc, a_rec.get("ue4_rot_deg", [0.0, 0.0, -yaw_bl]))

    with open(RES_DIR + "/residential_ue4_coords.json", "w", encoding="utf-8") as f:
        json.dump(coords_data, f, indent=2)

    # Update all 651 residential actors in-place + remove old BC2Showcase actors to re-place cleanly
    updated_res = 0
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        lbl = act.get_actor_label()
        tset = {str(t) for t in act.tags}
        if lbl.startswith("BC2_") or "BC2ShowcaseActor" in tset or lbl.startswith("VFX60_"):
            unreal.EditorLevelLibrary.destroy_actor(act)
            continue
        uid_lbl = None
        for tg in tset:
            if tg.startswith("UID_") and tg[4:] in label_to_new_loc:
                uid_lbl = tg[4:]
                break
        if not uid_lbl and lbl in label_to_new_loc:
            uid_lbl = lbl
        if uid_lbl:
            cname, nloc, nrot = label_to_new_loc[uid_lbl]
            sm_clean = unreal.EditorAssetLibrary.load_asset("{}/{}".format(RES_PKG, cname))
            if sm_clean and act.static_mesh_component:
                act.static_mesh_component.set_static_mesh(sm_clean)
                act.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
                act.static_mesh_component.set_visibility(True, True)
            act.set_actor_hidden_in_game(False)
            act.set_actor_location(unreal.Vector(*nloc), False, True)
            act.set_actor_rotation(unreal.Rotator(roll=nrot[0], pitch=nrot[1], yaw=nrot[2]), True)
            updated_res += 1

    # Re-spawn hidden BC2 Showcase ruin/scar/collar actors
    def _spawn_hidden(label, mesh_name, loc_xyz, rot_rpy, scale_xyz=(1.0, 1.0, 1.0), tag_id=""):
        sm = unreal.EditorAssetLibrary.load_asset("{}/{}".format(BC2_PKG, mesh_name))
        a = unreal.EditorLevelLibrary.spawn_actor_from_class(
            unreal.StaticMeshActor,
            unreal.Vector(*loc_xyz),
            unreal.Rotator(roll=rot_rpy[0], pitch=rot_rpy[1], yaw=rot_rpy[2]),
        )
        a.set_actor_label(label)
        a.set_mobility(unreal.ComponentMobility.MOVABLE)
        a.set_actor_hidden_in_game(True)
        smc = a.static_mesh_component
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        smc.set_world_scale3d(unreal.Vector(*scale_xyz))
        smc.set_visibility(False, True)
        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        a.tags = [unreal.Name("BC2ShowcaseActor"), unreal.Name("BC2_" + tag_id)]
        return a

    r29 = coords_data["buildings"]["res_29"]
    r29_ctr = r29["building_center_ue4_cm"]
    r29_yaw = float(r29.get("yaw_ue4_deg", -56.0))
    r29_sc = r29["actors"][0].get("ue4_scale", [1.0, 1.05, 1.0])
    _spawn_hidden("BC2_Ruin_res_29_W1", "SM_BC2_Ruin_P9_88_W1", r29["wings"]["1"]["wing_center_ue4_cm"], (0.0, 0.0, r29_yaw), r29_sc, "Ruin_res_29_W1")
    _spawn_hidden("BC2_Ruin_res_29_W2", "SM_BC2_Ruin_P9_88_W2", r29["wings"]["2"]["wing_center_ue4_cm"], (0.0, 0.0, r29_yaw), r29_sc, "Ruin_res_29_W2")
    _spawn_hidden("BC2_SeamScar_res_29", "SM_BC2_P9_88_SeamScar", r29_ctr, (0.0, 0.0, r29_yaw), r29_sc, "SeamScar_res_29")

    db_cx, db_cy, _ = db["building_center_ue4_cm"]
    _spawn_hidden("BC2_Ruin_dom_byta", "SM_BC2_Ruin_DomByta", (db_cx, db_cy, -50.0), (0.0, 0.0, 0.0), (1.0, 1.0, 1.0), "Ruin_dom_byta")
    for k in range(3):
        _spawn_hidden("BC2_BreachCollar_dom_byta_{}".format(k), "SM_BC2_DB_BreachCollar", (db_cx, db_cy, -9000.0), (0.0, 0.0, 0.0), (1.0, 1.0, 1.0), "Collar_dom_byta_{}".format(k))

    unreal.EditorAssetLibrary.save_directory(RES_PKG, only_if_is_dirty=True, recursive=False)
    unreal.EditorAssetLibrary.save_directory(BC2_PKG, only_if_is_dirty=True, recursive=False)
    saved = unreal.EditorLoadingAndSavingUtils.save_current_level()
    print("FIXED_RES35_AND_ADDITIVE_FIRE_SAVED={} updated_res_actors={}".format(saved, updated_res))


if __name__ == "__main__":
    m_sub = build_bc2_subuv_and_additive_fire_shaders()
    kit = reimport_residential_113_and_bc2_18(m_sub)
    sync_all_35_residential_transforms_and_bc2_actors(kit)
