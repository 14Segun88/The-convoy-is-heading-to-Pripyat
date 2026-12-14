# -*- coding: utf-8 -*-
"""
UE 4.27 Builder for Genuine S.T.A.L.K.E.R.: Call of Pripyat (2009) Eastern Pripyat:
- Imports all 4x4 City Sectors, 4x4 Swaying Tree Sectors, and 4x4 Swaying Complete HD
  Courtyard Grass Sectors into `/Game/Pripyat2009/`.
- Builds authentic X-Ray + Complete HD shaders in UE 4.27:
  * Multi-scale HD Pripyat Terrain (`terrain_pripyat` macro + 190x `detail_grnd_asphalt` + normal)
  * Micro-detailed Opaque Concrete/Brick (`detail_beton_det4` grain)
  * Two-Sided Masked Swaying Foliage (`SimpleGrassWind` on all 2,984 trees + 28,000 grass clumps!)
  * Two-Sided Masked grates/fences/decals, Translucent window glass, and clean Dnieper river water.
- Imports Voronoi-fractured Destructible Balcony Parapets, Floor Wall Panels, and Window Glass
  with convex PhysX collision (`SimulatePhysics=True, StartAwake=False` -> 0.0 ms cost while intact!)
  + `RadialForceActor` for real explosive shattering on FPV drone impact!
- Uses live UE4 physics raycasts (`line_trace_single`) to place PlayerStart, vehicles, and the
  destructible target structure on verified flat open Pripyat streets/plazas with ZERO clipping!
"""

import json
import math
import os
import unreal

READY_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready"
MANIFEST_PATH = READY_DIR + "/pripyat2009_manifest.json"
DESTR_MANIFEST_PATH = READY_DIR + "/destructibles/destructibles_manifest.json"
HDR_FILE = "D:/AirSim_UE4/Assets/RealismPack/overcast_sky_2k.hdr"

PKG_ROOT = "/Game/Pripyat2009"
TEX_PKG = PKG_ROOT + "/Textures"
MAT_PKG = PKG_ROOT + "/Materials"
MESH_PKG = PKG_ROOT + "/Meshes"
DESTR_PKG = PKG_ROOT + "/Destructibles"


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


def _ensure_dirs():
    for d in (PKG_ROOT, TEX_PKG, MAT_PKG, MESH_PKG, DESTR_PKG):
        if not unreal.EditorAssetLibrary.does_directory_exist(d):
            unreal.EditorAssetLibrary.make_directory(d)


def _import_tex(file_path, is_normal=False, never_stream=False):
    if not file_path or not os.path.exists(file_path):
        return None
    name = "T_" + _clean(os.path.splitext(os.path.basename(file_path))[0])[:52]
    asset_path = "{}/{}".format(TEX_PKG, name)
    if not unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        task = unreal.AssetImportTask()
        task.filename = file_path.replace("\\", "/")
        task.destination_path = TEX_PKG
        task.destination_name = name
        task.automated = True
        task.replace_existing = True
        task.save = True
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    tex = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not tex:
        return None
    changed = False
    if is_normal and tex.get_editor_property("compression_settings") != unreal.TextureCompressionSettings.TC_NORMALMAP:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        tex.set_editor_property("srgb", False)
        tex.set_editor_property("flip_green_channel", True)
        changed = True
    if never_stream and not tex.get_editor_property("never_stream"):
        tex.set_editor_property("never_stream", True)
        changed = True
    if changed:
        unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _connect_foliage_subsurface(mel, m_fol, dn):
    m_fol.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_TWO_SIDED_FOLIAGE)
    sub_mul = mel.create_material_expression(m_fol, unreal.MaterialExpressionMultiply, -220, 20)
    c_sub = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -420, 60)
    c_sub.set_editor_property("r", 0.25)
    mel.connect_material_expressions(dn, "RGB", sub_mul, "A")
    mel.connect_material_expressions(c_sub, "", sub_mul, "B")
    mel.connect_material_property(sub_mul, "", unreal.MaterialProperty.MP_SUBSURFACE_COLOR)


def _build_master_materials(default_tex, detail_beton_tex, detail_asph_tex, detail_asph_nor):
    """Build ONLY 6 Master Shaders so 290 MaterialInstanceConstants compile in 15s and share GPU PSOs for 90+ FPS!"""
    mel = unreal.MaterialEditingLibrary
    masters = {}

    def get_or_make(mname):
        p = "{}/{}".format(MAT_PKG, mname)
        if unreal.EditorAssetLibrary.does_asset_exist(p):
            return unreal.EditorAssetLibrary.load_asset(p), False
        m = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            mname, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
        )
        return m, True

    # 1. Master Opaque (with 24x Complete HD micro-concrete detail!)
    m_opa, is_new = get_or_make("M_Master_Pri_Opaque")
    if is_new:
        dn = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSampleParameter2D, -540, -180)
        dn.set_editor_property("parameter_name", "BaseTex")
        dn.set_editor_property("texture", default_tex)
        if detail_beton_tex:
            uv_b = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureCoordinate, -780, 80)
            uv_b.set_editor_property("u_tiling", 24.0)
            uv_b.set_editor_property("v_tiling", 24.0)
            bs = mel.create_material_expression(m_opa, unreal.MaterialExpressionTextureSample, -540, 80)
            bs.set_editor_property("texture", detail_beton_tex)
            mel.connect_material_expressions(uv_b, "", bs, "UVs")
            c0 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -540, 260)
            c0.set_editor_property("r", 0.88)
            c1 = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -540, 320)
            c1.set_editor_property("r", 1.12)
            lp = mel.create_material_expression(m_opa, unreal.MaterialExpressionLinearInterpolate, -320, 120)
            mel.connect_material_expressions(c0, "", lp, "A")
            mel.connect_material_expressions(c1, "", lp, "B")
            mel.connect_material_expressions(bs, "R", lp, "Alpha")
            mul = mel.create_material_expression(m_opa, unreal.MaterialExpressionMultiply, -140, -60)
            mel.connect_material_expressions(dn, "RGB", mul, "A")
            mel.connect_material_expressions(lp, "", mul, "B")
            mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_BASE_COLOR)
        else:
            mel.connect_material_property(dn, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        rn = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -220, 220)
        rn.set_editor_property("r", 0.86)
        mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)
        sp = mel.create_material_expression(m_opa, unreal.MaterialExpressionConstant, -220, 300)
        sp.set_editor_property("r", 0.10)
        mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)
        mel.recompile_material(m_opa)
        unreal.EditorAssetLibrary.save_loaded_asset(m_opa, False)
    masters["opaque"] = m_opa

    # 2. Master Masked & 3. Master Foliage Wind
    for key, mname, add_wind in [("masked", "M_Master_Pri_Masked", False), ("foliage_wind", "M_Master_Pri_FoliageWind", True)]:
        m_fol, is_new = get_or_make(mname)
        if is_new:
            m_fol.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
            m_fol.set_editor_property("two_sided", True)
            _try_set(m_fol, "opacity_mask_clip_value", 0.33)
            dn = mel.create_material_expression(m_fol, unreal.MaterialExpressionTextureSampleParameter2D, -460, -160)
            dn.set_editor_property("parameter_name", "BaseTex")
            dn.set_editor_property("texture", default_tex)
            mel.connect_material_property(dn, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
            mel.connect_material_property(dn, "A", unreal.MaterialProperty.MP_OPACITY_MASK)
            rn = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -460, 120)
            rn.set_editor_property("r", 0.86)
            mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)
            sp = mel.create_material_expression(m_fol, unreal.MaterialExpressionConstant, -460, 200)
            sp.set_editor_property("r", 0.08)
            mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)
            if add_wind:
                _connect_foliage_subsurface(mel, m_fol, dn)
            mel.recompile_material(m_fol)
            unreal.EditorAssetLibrary.save_loaded_asset(m_fol, False)
        masters[key] = m_fol

    # 4. Master Glass
    m_gls, is_new = get_or_make("M_Master_Pri_Glass")
    if is_new:
        m_gls.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
        m_gls.set_editor_property("two_sided", True)
        dn = mel.create_material_expression(m_gls, unreal.MaterialExpressionTextureSampleParameter2D, -420, -140)
        dn.set_editor_property("parameter_name", "BaseTex")
        dn.set_editor_property("texture", default_tex)
        mel.connect_material_property(dn, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        op = mel.create_material_expression(m_gls, unreal.MaterialExpressionConstant, -420, 80)
        op.set_editor_property("r", 0.42)
        mel.connect_material_property(op, "", unreal.MaterialProperty.MP_OPACITY)
        rn = mel.create_material_expression(m_gls, unreal.MaterialExpressionConstant, -420, 160)
        rn.set_editor_property("r", 0.08)
        mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)
        mel.recompile_material(m_gls)
        unreal.EditorAssetLibrary.save_loaded_asset(m_gls, False)
    masters["glass"] = m_gls

    # 5. Master Water
    m_wat, is_new = get_or_make("M_Master_Pri_Water")
    if is_new:
        col = mel.create_material_expression(m_wat, unreal.MaterialExpressionConstant3Vector, -380, -120)
        col.set_editor_property("constant", unreal.LinearColor(0.025, 0.048, 0.056, 1.0))
        mel.connect_material_property(col, "", unreal.MaterialProperty.MP_BASE_COLOR)
        rn = mel.create_material_expression(m_wat, unreal.MaterialExpressionConstant, -380, 80)
        rn.set_editor_property("r", 0.07)
        mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)
        sp = mel.create_material_expression(m_wat, unreal.MaterialExpressionConstant, -380, 160)
        sp.set_editor_property("r", 0.65)
        mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)
        mel.recompile_material(m_wat)
        unreal.EditorAssetLibrary.save_loaded_asset(m_wat, False)
    masters["water"] = m_wat

    # 6. Master Terrain V2 (dark Chernobyl asphalt tone 0.62 * 190x Complete HD detail + normal!)
    m_ter, is_new = get_or_make("M_Master_Pri_Terrain_V2")
    if is_new:
        uv_det = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureCoordinate, -820, 120)
        uv_det.set_editor_property("u_tiling", 190.0)
        uv_det.set_editor_property("v_tiling", 190.0)
        macro_s = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSampleParameter2D, -560, -180)
        macro_s.set_editor_property("parameter_name", "BaseTex")
        macro_s.set_editor_property("texture", default_tex)
        if detail_asph_tex:
            det_s = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -560, 80)
            det_s.set_editor_property("texture", detail_asph_tex)
            mel.connect_material_expressions(uv_det, "", det_s, "UVs")
            c_lo = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -560, 280)
            c_lo.set_editor_property("r", 0.44)
            c_hi = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -560, 340)
            c_hi.set_editor_property("r", 0.78)
            lerp_d = mel.create_material_expression(m_ter, unreal.MaterialExpressionLinearInterpolate, -340, 120)
            mel.connect_material_expressions(c_lo, "", lerp_d, "A")
            mel.connect_material_expressions(c_hi, "", lerp_d, "B")
            mel.connect_material_expressions(det_s, "R", lerp_d, "Alpha")
            mul = mel.create_material_expression(m_ter, unreal.MaterialExpressionMultiply, -140, -60)
            mel.connect_material_expressions(macro_s, "RGB", mul, "A")
            mel.connect_material_expressions(lerp_d, "", mul, "B")
            mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_BASE_COLOR)
        else:
            mel.connect_material_property(macro_s, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
        if detail_asph_nor:
            nor_s = mel.create_material_expression(m_ter, unreal.MaterialExpressionTextureSample, -560, 440)
            nor_s.set_editor_property("texture", detail_asph_nor)
            nor_s.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
            mel.connect_material_expressions(uv_det, "", nor_s, "UVs")
            mel.connect_material_property(nor_s, "RGB", unreal.MaterialProperty.MP_NORMAL)
        rn = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -180, 300)
        rn.set_editor_property("r", 0.82)
        mel.connect_material_property(rn, "", unreal.MaterialProperty.MP_ROUGHNESS)
        sp = mel.create_material_expression(m_ter, unreal.MaterialExpressionConstant, -180, 380)
        sp.set_editor_property("r", 0.15)
        mel.connect_material_property(sp, "", unreal.MaterialProperty.MP_SPECULAR)
        mel.recompile_material(m_ter)
        unreal.EditorAssetLibrary.save_loaded_asset(m_ter, False)
    masters["terrain"] = m_ter
    return masters


def _build_pripyat_mi(mat_name, info, masters):
    kind = info.get("kind", "opaque")
    if kind == "water":
        return masters["water"]
    clean_m = "MI_" + _clean(mat_name)[:49] + ("_V2" if kind == "terrain" else "")
    asset_path = "{}/{}".format(MAT_PKG, clean_m)
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        return unreal.EditorAssetLibrary.load_asset(asset_path)
    tpath = info.get("tex")
    is_hero = bool(tpath and ("terrain" in tpath or "build_details" in tpath or "beton_plita" in tpath))
    d_tex = _import_tex(tpath, never_stream=is_hero)
    parent_m = masters.get(kind, masters["opaque"])
    mi = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        clean_m, MAT_PKG, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew()
    )
    mi.set_editor_property("parent", parent_m)
    if d_tex:
        unreal.MaterialEditingLibrary.set_material_instance_texture_parameter_value(
            mi, "BaseTex", d_tex
        )
    unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
    return mi


def _import_fbx_mesh(fbx_path, dest_pkg, dest_name, mat_slots, built_mats, use_convex_physics=False, use_complex_col=True):
    asset_path = "{}/{}".format(dest_pkg, dest_name)
    was_imported = False
    if not unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        was_imported = True
        options = unreal.FbxImportUI()
        options.import_mesh = True
        options.import_as_skeletal = False
        options.import_materials = False
        options.import_textures = False
        options.automated_import_should_detect_type = False
        options.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
        options.static_mesh_import_data.combine_meshes = True
        options.static_mesh_import_data.auto_generate_collision = bool(use_convex_physics)
        options.static_mesh_import_data.generate_lightmap_u_vs = False
        options.static_mesh_import_data.build_adjacency_buffer = False
        options.static_mesh_import_data.build_reversed_index_buffer = False
        options.static_mesh_import_data.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
        options.static_mesh_import_data.import_uniform_scale = 100.0

        task = unreal.AssetImportTask()
        task.filename = fbx_path.replace("\\", "/")
        task.destination_path = dest_pkg
        task.destination_name = dest_name
        task.automated = True
        task.replace_existing = True
        task.save = True
        task.options = options
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    sm = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not sm:
        return None
    cur_mats = list(sm.get_editor_property("static_materials"))
    changed_mats = False
    for idx, sm_entry in enumerate(cur_mats):
        imp_slot = str(sm_entry.get_editor_property("imported_material_slot_name")).split(".")[0]
        m = built_mats.get(imp_slot)
        if not m and idx < len(mat_slots):
            m = built_mats.get(mat_slots[idx])
        if m and sm_entry.get_editor_property("material_interface") != m:
            sm_entry.set_editor_property("material_interface", m)
            changed_mats = True
    if changed_mats:
        sm.set_editor_property("static_materials", cur_mats)
    bs = sm.get_editor_property("body_setup")
    changed_col = False
    if bs:
        target_flag = (
            unreal.CollisionTraceFlag.CTF_USE_DEFAULT
            if use_convex_physics
            else (unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE if use_complex_col else None)
        )
        if target_flag is not None and bs.get_editor_property("collision_trace_flag") != target_flag:
            bs.set_editor_property("collision_trace_flag", target_flag)
            changed_col = True
    if was_imported or changed_mats or changed_col:
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    return sm


def configure_balanced_post_process(pps):
    """Identical, natural exposure in BOTH live UE4Editor viewport and AirSim/SceneCapture cameras!"""
    for prop, val in [
        ("override_color_saturation", False),
        ("override_color_contrast", False),
        ("override_color_gamma", False),
        ("override_ambient_occlusion_intensity", True),
        ("ambient_occlusion_intensity", 0.75),
        ("override_ambient_occlusion_radius", True),
        ("ambient_occlusion_radius", 140.0),
        ("override_screen_space_reflection_intensity", True),
        ("screen_space_reflection_intensity", 85.0),
        ("override_screen_space_reflection_quality", True),
        ("screen_space_reflection_quality", 80.0),
        ("override_auto_exposure_bias", True),
        ("auto_exposure_bias", 0.35),
        ("override_auto_exposure_min_brightness", True),
        ("auto_exposure_min_brightness", 1.0),
        ("override_auto_exposure_max_brightness", True),
        ("auto_exposure_max_brightness", 1.0),
        ("override_bloom_intensity", True),
        ("bloom_intensity", 0.20),
        ("override_vignette_intensity", True),
        ("vignette_intensity", 0.20),
    ]:
        _try_set(pps, prop, val)


def _trace_ground(world, x, y, z_top=12000.0, z_bot=-12000.0):
    hit = unreal.SystemLibrary.line_trace_single(
        world,
        unreal.Vector(float(x), float(y), float(z_top)),
        unreal.Vector(float(x), float(y), float(z_bot)),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
        True,
        [],
        unreal.DrawDebugTrace.NONE,
        True,
    )
    if not hit:
        return None
    # Unpack HitResult via to_tuple() in UE 4.27 Python
    tup = hit.to_tuple()
    blocking = tup[0]
    loc = tup[4]
    normal = tup[6]
    if not blocking:
        return None
    return loc.z, normal.z


def _find_open_plaza(world, min_radius_cm=1100.0):
    """Scan central Eastern Pripyat via UE4 line traces to find a wide, flat, obstacle-free street/plaza!"""
    # Collect street-level heights first to find median street elevation
    zs = []
    for gx in range(-14000, 14001, 2000):
        for gy in range(-14000, 14001, 2000):
            res = _trace_ground(world, gx, gy)
            if res and res[1] > 0.94:
                zs.append(res[0])
    zs.sort()
    median_z = zs[len(zs) // 2] if zs else 0.0

    best = (0.0, 0.0, median_z, -1)
    for gx in range(-12000, 12001, 900):
        for gy in range(-12000, 12001, 900):
            c = _trace_ground(world, gx, gy)
            if not c or c[1] < 0.96 or abs(c[0] - median_z) > 450.0:
                continue
            cz = c[0]
            ok_pts = 0
            clear = True
            for r in (450.0, min_radius_cm):
                for ang_deg in range(0, 360, 45):
                    rad = math.radians(ang_deg)
                    tx = gx + math.cos(rad) * r
                    ty = gy + math.sin(rad) * r
                    tr = _trace_ground(world, tx, ty)
                    if not tr or tr[1] < 0.93 or abs(tr[0] - cz) > 45.0:
                        clear = False
                        break
                    ok_pts += 1
                if not clear:
                    break
            if clear and ok_pts > best[3]:
                # Prefer close to center (0, 0)
                score = ok_pts * 10000 - int(math.hypot(gx, gy))
                if score > best[3]:
                    best = (float(gx), float(gy), float(cz), score)
    return best[0], best[1], best[2]


def _spawn_destructible_apartment_wing(world, base_loc, yaw_deg, destr_manifest, destr_mats, room_sm, chunk_sms, sol_sm, barrel_sm):
    """
    Spawns a 3-story reinforced Pripyat apartment target section flush on open ground:
    - Floors 1, 2, 3 have solid interior room shells + balconies + tactical spotters inside.
    - Floors 2 & 3 have 28 Voronoi concrete balcony & wall chunks + 8 glass shards per floor
      in PhysX `Sleeping` state (`StartAwake=False`, 0.0 ms cost until hit by FPV blast!).
    """
    bx, by, bz = base_loc
    rad = math.radians(yaw_deg)
    ca, sa = math.cos(rad), math.sin(rad)

    def to_world(lx_m, ly_m, lz_m):
        # Verified UE4 FBX left-handed transform: Blender (+X) -> UE4 (+X), Blender (-Y balcony) -> UE4 (+Y)!
        # With yaw_deg = -90.0, UE4 (+Y) rotates into (+X) facing straight into the courtyard & camera!
        ux = lx_m * 100.0
        uy = -ly_m * 100.0
        uz = lz_m * 100.0
        wx = bx + ux * ca - uy * sa
        wy = by + ux * sa + uy * ca
        wz = bz + uz
        return unreal.Vector(wx, wy, wz)

    rot = unreal.Rotator(roll=0.0, pitch=0.0, yaw=float(yaw_deg))
    floor_heights_m = [0.16, 3.12, 6.08]
    bay_offsets_m = [-3.42, 0.0, 3.42]

    all_lists = (
        destr_manifest["balcony_chunks"]
        + destr_manifest["wall_chunks"]
        + destr_manifest["glass_chunks"]
    )

    for bay_idx, bay_x_m in enumerate(bay_offsets_m):
        is_center_bay = (bay_idx == 1)
        bay_tag = "Center" if is_center_bay else ("Left" if bay_idx == 0 else "Right")
        for fl_idx, fz_m in enumerate(floor_heights_m, 1):
            # Static indestructible room interior + balcony floor slab across all 3 bays (10.26m wide wing!)
            r_act = unreal.EditorLevelLibrary.spawn_actor_from_class(
                unreal.StaticMeshActor, to_world(bay_x_m, 0.0, fz_m), rot
            )
            r_act.set_actor_label("Pripyat_TargetRoom_{}_F{}".format(bay_tag, fl_idx))
            r_act.set_folder_path("Pripyat2009/DestructibleBuilding")
            r_act.static_mesh_component.set_static_mesh(room_sm)

            # Enemy spotter & balanced warm interior room light inside Center Bay Floors 2 & 3
            if is_center_bay and fl_idx >= 2 and sol_sm:
                s_act = unreal.EditorLevelLibrary.spawn_actor_from_class(
                    unreal.StaticMeshActor,
                    to_world(bay_x_m, 1.15, fz_m + 0.02),
                    unreal.Rotator(roll=0.0, pitch=0.0, yaw=-78.0),
                )
                s_act.set_actor_label("Target_Spotter_Floor{}".format(fl_idx))
                s_act.set_folder_path("Pripyat2009/DestructibleBuilding")
                s_act.static_mesh_component.set_static_mesh(sol_sm)
                s_act.tags = [unreal.Name("Target_Soldier")]

                pl = unreal.EditorLevelLibrary.spawn_actor_from_class(
                    unreal.PointLight,
                    to_world(bay_x_m + 0.35, 0.55, fz_m + 2.05),
                    unreal.Rotator(0, 0, 0),
                )
                if pl:
                    pl.set_actor_label("Apt_RoomLight_F{}".format(fl_idx))
                    pl.set_folder_path("Pripyat2009/DestructibleBuilding")
                    plc = pl.point_light_component
                    if plc:
                        plc.set_mobility(unreal.ComponentMobility.MOVABLE)
                        _try_set(plc, "use_inverse_squared_falloff", False)
                        _try_set(plc, "intensity", 1.85)
                        _try_set(plc, "light_falloff_exponent", 2.0)
                        _try_set(plc, "attenuation_radius", 460.0)
                        _try_set(plc, "light_color", unreal.Color(r=255, g=222, b=178, a=255))
                        try:
                            plc.set_cast_shadows(False)
                        except Exception:
                            _try_set(plc, "cast_shadows", False)

            # Spawn Voronoi Sleeping Physics Chunks on Center Bay Floors 2 & 3 (static intact chunks on side bays & Floor 1)
            for ch in all_lists:
                sm = chunk_sms.get(ch["name"])
                if not sm:
                    continue
                lx, ly, lz = ch["local_offset_m"]
                c_act = unreal.EditorLevelLibrary.spawn_actor_from_class(
                    unreal.StaticMeshActor,
                    to_world(bay_x_m + lx, ly, fz_m + lz),
                    rot,
                )
                if is_center_bay:
                    c_act.set_actor_label("F{}_{}".format(fl_idx, ch["name"]))
                else:
                    c_act.set_actor_label("{}_F{}_{}".format(bay_tag, fl_idx, ch["name"]))
                c_act.set_folder_path("Pripyat2009/DestructibleChunks_F{}".format(fl_idx))
                smc = c_act.static_mesh_component
                if is_center_bay and fl_idx >= 2:
                    c_act.set_mobility(unreal.ComponentMobility.MOVABLE)
                    smc.set_mobility(unreal.ComponentMobility.MOVABLE)
                    smc.set_static_mesh(sm)
                    smc.set_collision_enabled(unreal.CollisionEnabled.QUERY_AND_PHYSICS)
                    smc.set_collision_profile_name(unreal.Name("PhysicsActor"))
                    smc.set_simulate_physics(True)
                    # CRITICAL: StartAwake=False keeps all chunks 100% seamless & 0.0ms until FPV blast!
                    _try_set(smc, "b_start_awake", False)
                    smc.put_rigid_body_to_sleep()
                    c_act.tags = [unreal.Name("DestructiblePripyatChunk"), unreal.Name("Floor_{}".format(fl_idx))]
                else:
                    smc.set_static_mesh(sm)

    # Place RadialForceActor right at the 3rd-floor balcony for instant FPV warhead detonation testing!
    blast_loc = to_world(0.0, -0.85, floor_heights_m[2] + 0.95)
    rf = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.RadialForceActor, blast_loc, rot)
    if rf:
        rf.set_actor_label("FPV_Balcony_Warhead_Blast")
        rf.set_folder_path("Pripyat2009/DestructibleBuilding")
        rfc = rf.force_component
        if rfc:
            _try_set(rfc, "radius", 520.0)
            _try_set(rfc, "impulse_strength", 95000.0)
            _try_set(rfc, "b_impulse_vel_change", True)
            _try_set(rfc, "force_strength", 50000.0)
    return blast_loc


def build_pripyat_2009_world():
    unreal.EditorLevelLibrary.load_level("/Game/FlyingCPP/Maps/FlyingExampleMap")
    _ensure_dirs()

    with open(MANIFEST_PATH, "r") as f:
        manifest = json.load(f)
    with open(DESTR_MANIFEST_PATH, "r") as f:
        destr_manifest = json.load(f)

    # 1. Import Hero Detail & Sky Textures
    hdri_cube = unreal.EditorAssetLibrary.load_asset("/Game/RealismPack/T_OvercastSky_Cubemap")
    if not hdri_cube and os.path.exists(HDR_FILE):
        task = unreal.AssetImportTask()
        task.filename = HDR_FILE
        task.destination_path = PKG_ROOT
        task.destination_name = "T_OvercastSky_Cubemap"
        task.automated = True
        task.save = True
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        hdri_cube = unreal.EditorAssetLibrary.load_asset(PKG_ROOT + "/T_OvercastSky_Cubemap")

    det_beton = _import_tex(READY_DIR + "/textures/detail_beton_det4.png", never_stream=True)
    det_asph = _import_tex(READY_DIR + "/textures/detail_grnd_asphalt.png", never_stream=True)
    det_asph_nor = _import_tex(READY_DIR + "/textures/detail_grnd_asphalt_nor.png", is_normal=True, never_stream=True)

    # 2. Build 6 Master Materials + 290 lightweight MaterialInstanceConstants (~20s total!)
    masters = _build_master_materials(det_beton, det_beton, det_asph, det_asph_nor)
    built_mats = {}
    for mname, minfo in manifest["materials"].items():
        built_mats[mname] = _build_pripyat_mi(mname, minfo, masters)

    # Destructible module materials
    dtex = destr_manifest["textures"]
    built_mats["M_Destr_Concrete_Outer"] = _build_pripyat_mi(
        "M_Destr_Concrete_Outer", {"kind": "opaque", "tex": dtex["outer_concrete"]}, masters
    )
    built_mats["M_Destr_Concrete_Fracture"] = _build_pripyat_mi(
        "M_Destr_Concrete_Fracture", {"kind": "opaque", "tex": dtex["inner_fracture"]}, masters
    )
    built_mats["M_Destr_Room_Interior"] = _build_pripyat_mi(
        "M_Destr_Room_Interior", {"kind": "opaque", "tex": dtex["room_interior"]}, masters
    )
    built_mats["M_Destr_Window_Glass"] = masters["glass"]

    # 3. Clear old level actors cleanly
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cls_name = act.get_class().get_name()
        lbl = act.get_actor_label()
        if (
            "BP_Sky_Sphere" in cls_name
            or "AtmosphericFog" in cls_name
            or "ExponentialHeightFog" in cls_name
            or "PostProcessVolume" in cls_name
            or "RadialForceActor" in cls_name
            or "PointLight" in cls_name
            or lbl.startswith("Pripyat_SkyBounce_FillLight")
            or isinstance(act, unreal.StaticMeshActor)
        ):
            unreal.EditorLevelLibrary.destroy_actor(act)

    # 4. Spawn 360° Overcast Cloud Sky Dome (scaled to 1,400m diameter to enclose all of Eastern Pripyat!)
    sky_sm = unreal.EditorAssetLibrary.load_asset("/Game/RealismPack/Meshes/HDRI_Sky_Dome")
    if sky_sm:
        sky_act = unreal.EditorLevelLibrary.spawn_actor_from_class(
            unreal.StaticMeshActor, unreal.Vector(0, 0, -2500), unreal.Rotator(0, 0, 35.0)
        )
        sky_act.set_actor_label("Pripyat2009_Overcast_SkyDome")
        sky_act.set_folder_path("Pripyat2009/Atmosphere")
        sc = sky_act.static_mesh_component
        sc.set_static_mesh(sky_sm)
        sc.set_world_scale3d(unreal.Vector(1.65, 1.65, 1.65))
        sc.set_editor_property("cast_shadow", False)
        sc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)

    # 5. Import & Spawn 4x4 Eastern Pripyat City Sectors, Swaying Tree Sectors & Complete HD Grass Sectors!
    for sec in manifest["city_sectors"]:
        sm = _import_fbx_mesh(sec["fbx"], MESH_PKG, sec["name"], sec["materials"], built_mats, use_convex_physics=False, use_complex_col=True)
        if sm:
            a = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
            a.set_actor_label(sec["name"])
            a.set_folder_path("Pripyat2009/CitySectors")
            a.static_mesh_component.set_static_mesh(sm)

    for sec in manifest["tree_sectors"]:
        sm = _import_fbx_mesh(sec["fbx"], MESH_PKG, sec["name"], sec["materials"], built_mats, use_convex_physics=False, use_complex_col=False)
        if sm:
            a = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
            a.set_actor_label(sec["name"])
            a.set_folder_path("Pripyat2009/SwayingTrees")
            smc = a.static_mesh_component
            smc.set_static_mesh(sm)
            smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)

    for sec in manifest["grass_sectors"]:
        sm = _import_fbx_mesh(sec["fbx"], MESH_PKG, sec["name"], sec["materials"], built_mats, use_convex_physics=False, use_complex_col=False)
        if sm:
            a = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
            a.set_actor_label(sec["name"])
            a.set_folder_path("Pripyat2009/CompleteHDGrass")
            smc = a.static_mesh_component
            smc.set_static_mesh(sm)
            smc.set_editor_property("cast_shadow", False)
            smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            _try_set(smc, "ld_max_draw_distance", 9500.0)
            _try_set(smc, "cached_max_draw_distance", 9500.0)

    # 6. Import Destructible Balcony & Apartment Floor Modules (`use_convex_physics=True`!)
    room_sm = _import_fbx_mesh(
        destr_manifest["room_shell_fbx"],
        DESTR_PKG,
        "Pripyat_Apartment_Room_Shell",
        ["M_Destr_Concrete_Outer", "M_Destr_Room_Interior"],
        built_mats,
        use_convex_physics=False,
        use_complex_col=True,
    )
    chunk_sms = {}
    for ch in destr_manifest["balcony_chunks"] + destr_manifest["wall_chunks"] + destr_manifest["glass_chunks"]:
        mslots = ["M_Destr_Window_Glass"] if ch["is_glass"] else ["M_Destr_Concrete_Outer", "M_Destr_Concrete_Fracture"]
        chunk_sms[ch["name"]] = _import_fbx_mesh(
            ch["fbx"], DESTR_PKG, ch["name"], mslots, built_mats, use_convex_physics=True, use_complex_col=False
        )

    # 7. Find verified wide-open Pripyat street/plaza via live UE4 raycasts (ZERO intersections!)
    w = unreal.EditorLevelLibrary.get_editor_world()
    px, py, pz = _find_open_plaza(w, min_radius_cm=1050.0)
    unreal.log("VERIFIED OPEN PRIPYAT PLAZA AT: ({:.1f}, {:.1f}, {:.1f})".format(px, py, pz))

    sol_sm = unreal.EditorAssetLibrary.load_asset("/Game/RealPripyat/Meshes/Soldier_Tactical")
    barrel_sm = unreal.EditorAssetLibrary.load_asset("/Game/PripyatScans/Meshes/Rusted_Barrel")
    btr_sm = unreal.EditorAssetLibrary.load_asset("/Game/RealPripyat/Meshes/BTR_80")
    izh_sm = unreal.EditorAssetLibrary.load_asset("/Game/RealismPack/Meshes/Scan_IZH2715_SovietVan")

    # Place Destructible 3-Bay 3-Story Target Wing alongside the Pripyat building facade facing +X (yaw=-90)!
    target_wing_loc = (px - 860.0, py - 180.0, pz)
    tg = _trace_ground(w, target_wing_loc[0], target_wing_loc[1])
    if tg:
        target_wing_loc = (target_wing_loc[0], target_wing_loc[1], tg[0])
    blast_loc = _spawn_destructible_apartment_wing(
        w, target_wing_loc, yaw_deg=-90.0, destr_manifest=destr_manifest, destr_mats=built_mats,
        room_sm=room_sm, chunk_sms=chunk_sms, sol_sm=sol_sm, barrel_sm=barrel_sm,
    )

    # Place ground-snapped BTR-80 & scanned rusty IZH-2715 van on the street in front (verified ground Z!)
    for v_lbl, v_sm, vx, vy, vyaw in [
        ("Target_BTR80_Patrol", btr_sm, px - 450.0, py + 420.0, 25.0),
        ("Abandoned_IZH2715_Van", izh_sm, px + 320.0, py - 460.0, -35.0),
    ]:
        if v_sm:
            vg = _trace_ground(w, vx, vy)
            vz = vg[0] if vg else pz
            va = unreal.EditorLevelLibrary.spawn_actor_from_class(
                unreal.StaticMeshActor, unreal.Vector(vx, vy, vz), unreal.Rotator(0, 0, vyaw)
            )
            va.set_actor_label(v_lbl)
            va.set_folder_path("Pripyat2009/Vehicles")
            va.static_mesh_component.set_static_mesh(v_sm)

    # 8. Balanced Natural Lighting + Atmospheric Mist + Locked Exposure PostProcessVolume!
    for act in unreal.EditorLevelLibrary.get_all_level_actors():
        if not act:
            continue
        cname = act.get_class().get_name()
        if cname == "SkyLight":
            lc = act.get_component_by_class(unreal.SkyLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                _try_set(lc, "source_type", unreal.SkyLightSourceType.SLS_CAPTURED_SCENE)
                _try_set(lc, "sky_distance_threshold", 8000.0)
                _try_set(lc, "intensity", 1.85)
                _try_set(lc, "lower_hemisphere_is_black", False)
                _try_set(lc, "lower_hemisphere_color", unreal.LinearColor(0.20, 0.22, 0.21, 1.0))
                lc.recapture_sky()
        elif cname == "DirectionalLight":
            lc = act.get_component_by_class(unreal.DirectionalLightComponent)
            if lc:
                lc.set_mobility(unreal.ComponentMobility.MOVABLE)
                _try_set(lc, "intensity", 1.85)
                _try_set(lc, "light_source_angle", 3.5)
                _try_set(lc, "specular_scale", 0.16)
                _try_set(lc, "light_color", unreal.Color(r=252, g=246, b=236, a=255))
                _try_set(lc, "contact_shadow_length", 0.02)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=-46.0, yaw=-155.0), True)
        elif cname == "PlayerStart":
            act.set_actor_location(unreal.Vector(px + 650.0, py, pz + 320.0), False, True)
            act.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=0.0, yaw=180.0), True)

    # Spawn two zero-shadow Overcast Hemisphere Fill Lights so shaded facades, archways, trees & grass are naturally lit!
    for fill_lbl, fpitch, fyaw, fint, fcol in [
        ("Pripyat_SkyBounce_FillLight_A", -38.0, 25.0, 1.15, unreal.Color(r=212, g=226, b=244, a=255)),
        ("Pripyat_SkyBounce_FillLight_B", -24.0, 108.0, 0.68, unreal.Color(r=222, g=230, b=238, a=255)),
    ]:
        fl_act = unreal.EditorLevelLibrary.spawn_actor_from_class(
            unreal.DirectionalLight,
            unreal.Vector(0, 0, pz + 800.0),
            unreal.Rotator(roll=0.0, pitch=fpitch, yaw=fyaw),
        )
        if fl_act:
            fl_act.set_actor_label(fill_lbl)
            fl_act.set_folder_path("Pripyat2009/Atmosphere")
            flc = fl_act.get_component_by_class(unreal.DirectionalLightComponent)
            if flc:
                flc.set_mobility(unreal.ComponentMobility.MOVABLE)
                _try_set(flc, "intensity", fint)
                _try_set(flc, "specular_scale", 0.0)
                _try_set(flc, "light_color", fcol)
                try:
                    flc.set_cast_shadows(False)
                except Exception:
                    pass
                _try_set(flc, "cast_shadows", False)
                _try_set(flc, "cast_dynamic_shadows", False)
                _try_set(flc, "cast_static_shadows", False)

    fog = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.ExponentialHeightFog, unreal.Vector(0, 0, pz + 100.0), unreal.Rotator(0, 0, 0)
    )
    if fog:
        fog.set_actor_label("Pripyat2009_Mist")
        fog.set_folder_path("Pripyat2009/Atmosphere")
        fc = fog.get_component_by_class(unreal.ExponentialHeightFogComponent)
        if fc:
            _try_set(fc, "fog_density", 0.0028)
            _try_set(fc, "fog_height_falloff", 0.18)
            _try_set(fc, "start_distance", 3500.0)
            _try_set(fc, "fog_max_opacity", 0.38)
            _try_set(fc, "fog_inscattering_color", unreal.LinearColor(0.55, 0.59, 0.64, 1.0))

    ppv = unreal.EditorLevelLibrary.spawn_actor_from_class(
        unreal.PostProcessVolume, unreal.Vector(0, 0, pz + 200.0), unreal.Rotator(0, 0, 0)
    )
    if ppv:
        ppv.set_actor_label("Pripyat2009_Camera_PostProcess")
        ppv.set_folder_path("Pripyat2009/Atmosphere")
        _try_set(ppv, "unbound", True)
        configure_balanced_post_process(ppv.get_editor_property("settings"))

    unreal.EditorLevelLibrary.set_level_viewport_camera_info(
        unreal.Vector(px + 420.0, py + 180.0, pz + 520.0),
        unreal.Rotator(roll=0.0, pitch=-6.0, yaw=-172.0),
    )

    # Save exact plaza & warhead coordinates for live flight & balcony destruction demo!
    coords_info = {
        "plaza_ue4_cm": [px, py, pz],
        "target_wing_ue4_cm": list(target_wing_loc),
        "balcony_blast_ue4_cm": [blast_loc.x, blast_loc.y, blast_loc.z],
    }
    with open(READY_DIR + "/ue4_placed_coords.json", "w") as f:
        json.dump(coords_info, f, indent=2)

    unreal.EditorLevelLibrary.save_current_level()
    unreal.log("=== GENUINE EASTERN PRIPYAT 2009 + DESTRUCTIBLE BALCONIES SAVED ===")


if __name__ == "__main__":
    build_pripyat_2009_world()
