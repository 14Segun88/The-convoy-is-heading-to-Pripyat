# -*- coding: utf-8 -*-
"""
Headless UE 4.27 Builder for Arch Breach Kit (`ue4_build_arch_breach.py`):
1. Imports `SM_Breach_ArchRim.fbx` -> `/Game/Pripyat2009/BreachKit/SM_Breach_ArchRim`.
2. Duplicates non-translucent master materials (`M_Master_Pri_Opaque_PBR`) into
   `/Game/Pripyat2009/Materials/Breach/<Name>_Breach` with 8 world-space jagged
   vertical-arch cutout parameters `Hole0..Hole7` driven by a Custom HLSL node.
"""

from __future__ import annotations

import os
import stat
import unreal

RIM_FBX = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/breach_kit/SM_Breach_ArchRim.fbx"
CRATER_KIT_DIR = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/breach_kit"
CRATER_TEX_DIR = CRATER_KIT_DIR + "/textures"
BREACH_KIT_PKG = "/Game/Pripyat2009/BreachKit"
CRATER_TEX_PKG = BREACH_KIT_PKG + "/Textures"
CRATER_MAT_PKG = BREACH_KIT_PKG + "/Materials"
BREACH_MAT_PKG = "/Game/Pripyat2009/Materials/Breach"
MASTER_PATHS = (
    "/Game/Pripyat2009/Materials/M_Master_Pri_Opaque_PBR",
    "/Game/Pripyat2009/Materials/M_Master_Pri_Masked_PBR",
)

CUSTOM_ARCH_HLSL = (
    "float m=1.0; float scorch=1.0;\n"
    "float3 P[8]={P0,P1,P2,P3,P4,P5,P6,P7}; float W[8]={W0,W1,W2,W3,W4,W5,W6,W7};\n"
    "float3 AP[8]={AP0,AP1,AP2,AP3,AP4,AP5,AP6,AP7}; float AY[8]={AY0,AY1,AY2,AY3,AY4,AY5,AY6,AY7};\n"
    "float3 AE[8]={AE0,AE1,AE2,AE3,AE4,AE5,AE6,AE7}; float AA[8]={AA0,AA1,AA2,AA3,AA4,AA5,AA6,AA7};\n"
    "bool near_any=false;\n"
    "for(int i=0;i<8;i++){ float hw0=W[i];\n"
    "  if(hw0>1.0){ float3 d=WP-P[i]; if(abs(d.x)<hw0*1.4 && abs(d.y)<hw0*1.4 && d.z>-20.0 && d.z<hw0*3.6) near_any=true; }\n"
    "  else if(hw0<-1.0){ float r0=(-hw0)+130.0; float3 d=WP-P[i]; if(abs(d.x)<r0 && abs(d.y)<r0 && abs(d.z)<r0) near_any=true; } }\n"
    "for(int k=0;k<8;k++){ if(AA[k]>0.5){\n"
    "  float3 d=WP-AP[k]; float rxy=(AE[k].x+AE[k].y)*1.05+200.0;\n"
    "  if(abs(d.z)<AE[k].z+175.0 && abs(d.x)<rxy && abs(d.y)<rxy) near_any=true; } }\n"
    "if(!near_any) return float2(Orig, 1.0);\n"
    "float3 c=floor(WP/7.0); float n=frac(sin(dot(c,float3(12.9898,78.233,37.719)))*43758.5453);\n"
    "float3 c2=floor(WP/34.0); float n2=frac(sin(dot(c2,float3(41.31,17.89,93.17)))*29147.31);\n"
    "float3 c3=floor(WP/85.0); float n3=frac(sin(dot(c3,float3(73.13,53.71,19.43)))*17389.77);\n"
    "for(int i=0;i<8;i++){ float hw0=W[i];\n"
    "  if(hw0>1.0){ float3 d=WP-P[i]; float hw=hw0*(0.86+0.28*n);\n"
    "    float r=length(d.xy); float zc=d.z-2.3*hw0;\n"
    "    if(d.z>(n-0.5)*8.0 && r<hw && (zc<0.0 || r*r+zc*zc<hw*hw)) m=0.0; }\n"
    "  else if(hw0<-1.0){ float3 d=WP-P[i]; float rad=(-hw0)*(0.80+0.24*n2+0.09*n);\n"
    "    if(dot(d,d)<rad*rad) m=0.0;\n"
    "    else { float ds=(length(d)-rad)/110.0; if(ds<1.0) scorch=min(scorch, lerp(0.22,1.0,saturate(ds))); } } }\n"
    "float jag=(n3-0.5)*34.0+(n2-0.5)*22.0+(n-0.5)*9.0;\n"
    "for(int k=0;k<8;k++){ if(AA[k]>0.5){\n"
    "  float3 d=WP-AP[k]; float rxy=(AE[k].x+AE[k].y)*1.05+200.0;\n"
    "  if(abs(d.z)<AE[k].z+175.0 && abs(d.x)<rxy && abs(d.y)<rxy){\n"
    "    float cs=cos(AY[k]); float sn=sin(AY[k]);\n"
    "    float lx=d.x*cs+d.y*sn; float ly=-d.x*sn+d.y*cs;\n"
    "    float bx=max(abs(lx)-AE[k].x, max(abs(ly)-AE[k].y, abs(d.z)-AE[k].z))+jag;\n"
    "    if(bx<0.0){ m=0.0; }\n"
    "    else if(bx<135.0){ scorch=min(scorch, lerp(0.18,1.0,saturate(bx/135.0))); } } } }\n"
    "return float2(Orig*m, scorch);"
)


def _import_arch_rim() -> bool:
    if not os.path.exists(RIM_FBX):
        raise RuntimeError(f"Missing FBX: {RIM_FBX}")

    opt = unreal.FbxImportUI()
    opt.import_mesh = True
    opt.import_as_skeletal = False
    opt.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    opt.import_materials = True
    opt.import_textures = False
    opt.automated_import_should_detect_type = False

    sm_d = opt.static_mesh_import_data
    sm_d.combine_meshes = True
    sm_d.auto_generate_collision = False
    sm_d.import_uniform_scale = 1.0

    t = unreal.AssetImportTask()
    t.filename = RIM_FBX
    t.destination_path = BREACH_KIT_PKG
    t.destination_name = "SM_Breach_ArchRim"
    t.automated = True
    t.replace_existing = True
    t.save = False
    t.options = opt

    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])
    sm = unreal.EditorAssetLibrary.load_asset(f"{BREACH_KIT_PKG}/SM_Breach_ArchRim")
    if not sm:
        raise RuntimeError("Failed to import SM_Breach_ArchRim")
    unreal.EditorAssetLibrary.save_directory(BREACH_KIT_PKG, only_if_is_dirty=False, recursive=False)
    return True


def _build_breach_master(src_path: str) -> str | None:
    src_mat = unreal.EditorAssetLibrary.load_asset(src_path)
    if not isinstance(src_mat, unreal.Material):
        raise RuntimeError(f"Expected Material at {src_path}, got {src_mat}")

    src_bm = src_mat.get_editor_property("blend_mode")
    if src_bm == unreal.BlendMode.BLEND_TRANSLUCENT:
        print(f"SKIP_TRANSLUCENT_MASTER={src_path}")
        return None

    dst_name = src_path.split("/")[-1] + "_Breach"
    dst_path = f"{BREACH_MAT_PKG}/{dst_name}"
    if unreal.EditorAssetLibrary.does_asset_exist(dst_path):
        unreal.EditorAssetLibrary.delete_asset(dst_path)

    mat = unreal.EditorAssetLibrary.duplicate_asset(src_path, dst_path)
    if not mat:
        raise RuntimeError(f"Failed to duplicate {src_path} -> {dst_path}")

    mel = unreal.MaterialEditingLibrary
    orig_mask_node = None
    if src_bm == unreal.BlendMode.BLEND_MASKED:
        orig_mask_node = mel.get_material_property_input_node(mat, unreal.MaterialProperty.MP_OPACITY_MASK)
    orig_bc_node = mel.get_material_property_input_node(mat, unreal.MaterialProperty.MP_BASE_COLOR)
    orig_bc_out = ""
    if orig_bc_node is not None:
        if hasattr(mel, "get_material_property_input_node_output_name"):
            try:
                orig_bc_out = str(mel.get_material_property_input_node_output_name(mat, unreal.MaterialProperty.MP_BASE_COLOR) or "")
            except Exception:
                orig_bc_out = ""
        if (not orig_bc_out) and ("TextureSample" in orig_bc_node.get_class().get_name()):
            orig_bc_out = "RGB"

    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    mat.set_editor_property("two_sided", True)

    wp = mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, -900, 520)

    in_names = (
        ["WP", "Orig"]
        + [f"P{i}" for i in range(8)]
        + [f"W{i}" for i in range(8)]
        + [f"AP{i}" for i in range(8)]
        + [f"AY{i}" for i in range(8)]
        + [f"AE{i}" for i in range(8)]
        + [f"AA{i}" for i in range(8)]
    )
    c_inputs = []
    for nm in in_names:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", nm)
        c_inputs.append(ci)

    cust = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -320, 620)
    cust.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT2)
    cust.set_editor_property("inputs", c_inputs)
    cust.set_editor_property("code", CUSTOM_ARCH_HLSL)

    mel.connect_material_expressions(wp, "", cust, "WP")

    if orig_mask_node is not None:
        cls_nm = orig_mask_node.get_class().get_name()
        out_pin = "A" if "TextureSample" in cls_nm else ""
        mel.connect_material_expressions(orig_mask_node, out_pin, cust, "Orig")
    else:
        const1 = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -650, 620)
        const1.set_editor_property("r", 1.0)
        mel.connect_material_expressions(const1, "", cust, "Orig")

    for i in range(8):
        vp = mel.create_material_expression(mat, unreal.MaterialExpressionVectorParameter, -900, 740 + i * 110)
        vp.set_editor_property("parameter_name", f"Hole{i}")
        vp.set_editor_property("default_value", unreal.LinearColor(0.0, 0.0, 0.0, 0.0))
        mel.connect_material_expressions(vp, "", cust, f"P{i}")
        mel.connect_material_expressions(vp, "A", cust, f"W{i}")

    for k in range(8):
        vp_p = mel.create_material_expression(mat, unreal.MaterialExpressionVectorParameter, -1240, 740 + k * 210)
        vp_p.set_editor_property("parameter_name", f"AptPos{k}")
        vp_p.set_editor_property("default_value", unreal.LinearColor(0.0, 0.0, 0.0, 0.0))
        mel.connect_material_expressions(vp_p, "", cust, f"AP{k}")
        mel.connect_material_expressions(vp_p, "A", cust, f"AY{k}")

        vp_e = mel.create_material_expression(mat, unreal.MaterialExpressionVectorParameter, -1240, 845 + k * 210)
        vp_e.set_editor_property("parameter_name", f"AptExt{k}")
        vp_e.set_editor_property("default_value", unreal.LinearColor(0.0, 0.0, 0.0, 0.0))
        mel.connect_material_expressions(vp_e, "", cust, f"AE{k}")
        mel.connect_material_expressions(vp_e, "A", cust, f"AA{k}")

    mask_r = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, -120, 620)
    mask_r.set_editor_property("r", True)
    mask_r.set_editor_property("g", False)
    mask_r.set_editor_property("b", False)
    mask_r.set_editor_property("a", False)
    mel.connect_material_expressions(cust, "", mask_r, "")
    mel.connect_material_property(mask_r, "", unreal.MaterialProperty.MP_OPACITY_MASK)

    if orig_bc_node is not None:
        mask_g = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, -120, 480)
        mask_g.set_editor_property("r", False)
        mask_g.set_editor_property("g", True)
        mask_g.set_editor_property("b", False)
        mask_g.set_editor_property("a", False)
        mel.connect_material_expressions(cust, "", mask_g, "")

        bc_mul = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, 40, 260)
        mel.connect_material_expressions(orig_bc_node, orig_bc_out, bc_mul, "A")
        mel.connect_material_expressions(mask_g, "", bc_mul, "B")
        mel.connect_material_property(bc_mul, "", unreal.MaterialProperty.MP_BASE_COLOR)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return dst_path


def _ensure_dir(pkg_path: str) -> None:
    if not unreal.EditorAssetLibrary.does_directory_exist(pkg_path):
        unreal.EditorAssetLibrary.make_directory(pkg_path)


def _import_crater_tex(name: str, is_normal: bool = False):
    fpath = "{}/{}.png".format(CRATER_TEX_DIR, name)
    if not os.path.exists(fpath):
        raise RuntimeError(f"Missing crater texture: {fpath}")
    asset_path = "{}/{}".format(CRATER_TEX_PKG, name)
    t = unreal.AssetImportTask()
    t.filename = fpath
    t.destination_path = CRATER_TEX_PKG
    t.destination_name = name
    t.automated = True
    t.replace_existing = True
    t.save = False
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])
    tex = unreal.EditorAssetLibrary.load_asset(asset_path)
    if not tex:
        raise RuntimeError(f"Failed to import texture {asset_path}")
    if is_normal:
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        tex.set_editor_property("srgb", False)
        tex.set_editor_property("flip_green_channel", True)
    else:
        tex.set_editor_property("srgb", True)
    tex.set_editor_property("never_stream", True)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _build_opaque_pbr_mat(name: str, diff_tex, norm_tex, roughness: float, specular: float, metallic: float = 0.0, tint=None):
    mat_path = "{}/{}".format(CRATER_MAT_PKG, name)
    if unreal.EditorAssetLibrary.does_asset_exist(mat_path):
        unreal.EditorAssetLibrary.delete_asset(mat_path)
    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, CRATER_MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    mat.set_editor_property("two_sided", False)

    if diff_tex:
        t_d = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -360, -180)
        t_d.set_editor_property("texture", diff_tex)
        mel.connect_material_property(t_d, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
    elif tint is not None:
        c_d = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, -360, -180)
        c_d.set_editor_property("constant", tint)
        mel.connect_material_property(c_d, "", unreal.MaterialProperty.MP_BASE_COLOR)

    if norm_tex:
        t_n = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -360, 80)
        t_n.set_editor_property("texture", norm_tex)
        t_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_property(t_n, "RGB", unreal.MaterialProperty.MP_NORMAL)

    r_c = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -320, 300)
    r_c.set_editor_property("r", float(roughness))
    mel.connect_material_property(r_c, "", unreal.MaterialProperty.MP_ROUGHNESS)

    s_c = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -320, 400)
    s_c.set_editor_property("r", float(specular))
    mel.connect_material_property(s_c, "", unreal.MaterialProperty.MP_SPECULAR)

    if metallic > 0.0:
        m_c = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -320, 500)
        m_c.set_editor_property("r", float(metallic))
        mel.connect_material_property(m_c, "", unreal.MaterialProperty.MP_METALLIC)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _apply_4tier_crater_lods(sm) -> None:
    specs = (
        (1.00, 1.00),
        (0.40, 0.22),
        (0.16, 0.08),
        (0.07, 0.025),
    )
    red_list = []
    for pct, scr in specs:
        rs = unreal.EditorScriptingMeshReductionSettings()
        rs.percent_triangles = float(pct)
        rs.screen_size = float(scr)
        red_list.append(rs)
    opts = unreal.EditorScriptingMeshReductionOptions()
    opts.auto_compute_lod_screen_size = False
    opts.reduction_settings = red_list
    unreal.EditorStaticMeshLibrary.set_lods(sm, opts)


def _clear_readonly(folder: str) -> None:
    if not os.path.isdir(folder):
        return
    for root, _, files in os.walk(folder):
        for fn in files:
            try:
                os.chmod(os.path.join(root, fn), stat.S_IWRITE | stat.S_IREAD)
            except Exception:
                pass


def _import_artillery_craters() -> list:
    _clear_readonly(r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\BreachKit")
    _clear_readonly(r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\Materials\Breach")
    _ensure_dir(BREACH_KIT_PKG)
    _ensure_dir(CRATER_TEX_PKG)
    _ensure_dir(CRATER_MAT_PKG)

    td_e = _import_crater_tex("T_Arty_EarthCrater_D", is_normal=False)
    tn_e = _import_crater_tex("T_Arty_EarthCrater_N", is_normal=True)
    td_c = _import_crater_tex("T_Arty_ConcreteRubble_D", is_normal=False)
    tn_c = _import_crater_tex("T_Arty_ConcreteRubble_N", is_normal=True)
    td_b = _import_crater_tex("T_Arty_BldgCavity_D", is_normal=False)
    tn_b = _import_crater_tex("T_Arty_BldgCavity_N", is_normal=True)

    mats_by_slot = {
        "M_Arty_EarthCrater": _build_opaque_pbr_mat("M_Arty_EarthCrater", td_e, tn_e, roughness=0.98, specular=0.03),
        "M_Arty_ConcreteRubble": _build_opaque_pbr_mat("M_Arty_ConcreteRubble", td_c, tn_c, roughness=0.95, specular=0.06),
        "M_Arty_BldgCavity": _build_opaque_pbr_mat("M_Arty_BldgCavity", td_b, tn_b, roughness=0.98, specular=0.03),
        "M_Breach_Rebar": _build_opaque_pbr_mat(
            "M_Breach_Rebar",
            None,
            None,
            roughness=0.55,
            specular=0.50,
            metallic=0.65,
            tint=unreal.LinearColor(0.24, 0.12, 0.06, 1.0),
        ),
    }

    imported_names = []
    for mesh_name in ("SM_Artillery_GroundCrater", "SM_Artillery_BuildingCrater"):
        fbx_path = "{}/{}.fbx".format(CRATER_KIT_DIR, mesh_name)
        if not os.path.exists(fbx_path):
            raise RuntimeError(f"Missing crater FBX: {fbx_path}")

        sm_path = "{}/{}".format(BREACH_KIT_PKG, mesh_name)
        if unreal.EditorAssetLibrary.does_asset_exist(sm_path):
            unreal.EditorAssetLibrary.delete_asset(sm_path)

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
        t.filename = fbx_path
        t.destination_path = BREACH_KIT_PKG
        t.destination_name = mesh_name
        t.automated = True
        t.replace_existing = True
        t.save = False
        t.options = opt
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])

        sm = unreal.EditorAssetLibrary.load_asset(sm_path)
        if not sm:
            raise RuntimeError(f"Failed to import {sm_path}")

        slot_order = (
            ("M_Arty_EarthCrater", "M_Arty_ConcreteRubble")
            if mesh_name == "SM_Artillery_GroundCrater"
            else ("M_Arty_BldgCavity", "M_Arty_ConcreteRubble", "M_Breach_Rebar")
        )
        cur_mats = list(sm.get_editor_property("static_materials"))
        for idx, se in enumerate(cur_mats):
            imp_nm = str(se.get_editor_property("imported_material_slot_name")).split(".")[0]
            m_obj = mats_by_slot.get(imp_nm)
            if not m_obj:
                for k_nm, k_mat in mats_by_slot.items():
                    if k_nm in imp_nm:
                        m_obj = k_mat
                        break
            if (not m_obj) and idx < len(slot_order):
                m_obj = mats_by_slot.get(slot_order[idx])
            if m_obj:
                se.set_editor_property("material_interface", m_obj)
        sm.set_editor_property("static_materials", cur_mats)
        _apply_4tier_crater_lods(sm)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)

        # Clean up temporary FBX-auto-generated materials in BreachKit root if any
        for slot_k in mats_by_slot:
            tmp_mat = "{}/{}".format(BREACH_KIT_PKG, slot_k)
            if unreal.EditorAssetLibrary.does_asset_exist(tmp_mat):
                try:
                    unreal.EditorAssetLibrary.delete_asset(tmp_mat)
                except Exception:
                    pass

        ext = sm.get_bounds().box_extent
        print(
            "CRATER_MESH_BOUNDS {} ext=({:.1f}, {:.1f}, {:.1f})".format(
                mesh_name, float(ext.x), float(ext.y), float(ext.z)
            ),
            flush=True,
        )
        imported_names.append(mesh_name)

    unreal.EditorAssetLibrary.save_directory(BREACH_KIT_PKG, only_if_is_dirty=False, recursive=True)
    return imported_names


def _build_artillery_flipbook_material():
    """Imports open-source CC0 64-frame (8x8) HE explosion flipbooks and builds GPU-interpolated M_Arty_HE_Flipbook_64."""
    vfx_pkg = "/Game/Pripyat2009/VFXKit"
    vfx_tex_pkg = vfx_pkg + "/Textures"
    vfx_tex_dir = "D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/vfx_kit/textures"
    _clear_readonly(r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\VFXKit")
    _ensure_dir(vfx_pkg)
    _ensure_dir(vfx_tex_pkg)

    imported_tex = {}
    for tex_nm in (
        "T_Arty_HE_Flipbook_A",
        "T_Arty_HE_Flipbook_B",
        "T_Arty_HE_Flipbook_C",
        "T_Arty_HE_Flipbook_D_Smoke",
    ):
        fpath = f"{vfx_tex_dir}/{tex_nm}.png"
        if not os.path.exists(fpath):
            raise RuntimeError(f"Missing artillery flipbook texture: {fpath}. Run fetch_open_artillery_vfx.py first.")
        t = unreal.AssetImportTask()
        t.filename = fpath
        t.destination_path = vfx_tex_pkg
        t.destination_name = tex_nm
        t.automated = True
        t.replace_existing = True
        t.save = False
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([t])
        tex = unreal.EditorAssetLibrary.load_asset(f"{vfx_tex_pkg}/{tex_nm}")
        if not tex:
            raise RuntimeError(f"Failed to import {vfx_tex_pkg}/{tex_nm}")
        tex.set_editor_property("srgb", True)
        tex.set_editor_property("never_stream", True)
        unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
        imported_tex[tex_nm] = tex

    mat_path = f"{vfx_pkg}/M_Arty_HE_Flipbook_64"
    if unreal.EditorAssetLibrary.does_asset_exist(mat_path):
        unreal.EditorAssetLibrary.delete_asset(mat_path)
    mel = unreal.MaterialEditingLibrary
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_Arty_HE_Flipbook_64", vfx_pkg, unreal.Material, unreal.MaterialFactoryNew()
    )
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("two_sided", True)
    try:
        mat.set_editor_property("disable_depth_test", False)
    except Exception:
        pass

    uv = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -1100, -120)
    p_frame = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -1100, 40)
    p_frame.set_editor_property("parameter_name", "Frame")
    p_frame.set_editor_property("default_value", 0.0)

    def _make_uv_node(node_y, code_str):
        c_in_uv = unreal.CustomInput()
        c_in_uv.set_editor_property("input_name", "UV")
        c_in_fr = unreal.CustomInput()
        c_in_fr.set_editor_property("input_name", "Frame")
        nd = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -820, node_y)
        nd.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT2)
        nd.set_editor_property("inputs", [c_in_uv, c_in_fr])
        nd.set_editor_property("code", code_str)
        mel.connect_material_expressions(uv, "", nd, "UV")
        mel.connect_material_expressions(p_frame, "", nd, "Frame")
        return nd

    uv_code_0 = (
        "float f = clamp(floor(Frame), 0.0, 63.0);\n"
        "float col = fmod(f, 8.0); float row = floor(f / 8.0);\n"
        "float u = clamp(UV.x, 0.012, 0.988); float v = clamp(UV.y, 0.012, 0.988);\n"
        "return float2(col + u, row + v) * 0.125;"
    )
    uv_code_1 = (
        "float f = min(63.0, clamp(floor(Frame), 0.0, 63.0) + 1.0);\n"
        "float col = fmod(f, 8.0); float row = floor(f / 8.0);\n"
        "float u = clamp(UV.x, 0.012, 0.988); float v = clamp(UV.y, 0.012, 0.988);\n"
        "return float2(col + u, row + v) * 0.125;"
    )
    uv0 = _make_uv_node(-160, uv_code_0)
    uv1 = _make_uv_node(80, uv_code_1)

    t0 = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameter2D, -560, -220)
    t0.set_editor_property("parameter_name", "FlipbookTex")
    t0.set_editor_property("texture", imported_tex["T_Arty_HE_Flipbook_A"])
    mel.connect_material_expressions(uv0, "", t0, "UVs")

    t1 = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameter2D, -560, 60)
    t1.set_editor_property("parameter_name", "FlipbookTex")
    t1.set_editor_property("texture", imported_tex["T_Arty_HE_Flipbook_A"])
    mel.connect_material_expressions(uv1, "", t1, "UVs")

    ci_fr = unreal.CustomInput()
    ci_fr.set_editor_property("input_name", "Frame")
    frac_nd = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -560, 300)
    frac_nd.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    frac_nd.set_editor_property("inputs", [ci_fr])
    frac_nd.set_editor_property("code", "return frac(clamp(Frame, 0.0, 63.0));")
    mel.connect_material_expressions(p_frame, "", frac_nd, "Frame")

    lerp_rgb = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -280, -140)
    mel.connect_material_expressions(t0, "RGB", lerp_rgb, "A")
    mel.connect_material_expressions(t1, "RGB", lerp_rgb, "B")
    mel.connect_material_expressions(frac_nd, "", lerp_rgb, "Alpha")

    lerp_a = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -280, 140)
    mel.connect_material_expressions(t0, "A", lerp_a, "A")
    mel.connect_material_expressions(t1, "A", lerp_a, "B")
    mel.connect_material_expressions(frac_nd, "", lerp_a, "Alpha")

    p_flash = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -280, -340)
    p_flash.set_editor_property("parameter_name", "FlashBoost")
    p_flash.set_editor_property("default_value", 6.0)

    p_smk_mul = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -280, -260)
    p_smk_mul.set_editor_property("parameter_name", "SmokeTintMul")
    p_smk_mul.set_editor_property("default_value", 0.85)

    p_smk_tint = mel.create_material_expression(mat, unreal.MaterialExpressionVectorParameter, -280, -480)
    p_smk_tint.set_editor_property("parameter_name", "SmokeTint")
    p_smk_tint.set_editor_property("default_value", unreal.LinearColor(0.92, 0.88, 0.84, 1.0))

    grade_inputs = []
    for nm in ("Col", "FlashBoost", "SmokeTint", "SmokeTintMul"):
        gi = unreal.CustomInput()
        gi.set_editor_property("input_name", nm)
        grade_inputs.append(gi)
    grade = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, 0, -240)
    grade.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    grade.set_editor_property("inputs", grade_inputs)
    grade.set_editor_property(
        "code",
        "float fire = saturate((Col.r - Col.b) * 2.1) * saturate(Col.r * 1.75 - 0.22);\n"
        "float3 smoke_c = Col * SmokeTint.xyz * SmokeTintMul;\n"
        "float3 fire_c = Col * (1.0 + FlashBoost * (0.35 + 0.65 * fire));\n"
        "return lerp(smoke_c, fire_c, fire);"
    )
    mel.connect_material_expressions(lerp_rgb, "", grade, "Col")
    mel.connect_material_expressions(p_flash, "", grade, "FlashBoost")
    mel.connect_material_expressions(p_smk_tint, "", grade, "SmokeTint")
    mel.connect_material_expressions(p_smk_mul, "", grade, "SmokeTintMul")
    mel.connect_material_property(grade, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    p_op = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -280, 320)
    p_op.set_editor_property("parameter_name", "AlphaMul")
    p_op.set_editor_property("default_value", 0.95)

    op_mul = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -40, 180)
    mel.connect_material_expressions(lerp_a, "", op_mul, "A")
    mel.connect_material_expressions(p_op, "", op_mul, "B")

    op_final = op_mul
    if hasattr(unreal, "MaterialExpressionDepthFade"):
        try:
            df = mel.create_material_expression(mat, unreal.MaterialExpressionDepthFade, -40, 320)
            df.set_editor_property("fade_distance_default", 180.0)
            op_df = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, 140, 220)
            mel.connect_material_expressions(op_mul, "", op_df, "A")
            mel.connect_material_expressions(df, "", op_df, "B")
            op_final = op_df
        except Exception:
            op_final = op_mul

    mel.connect_material_property(op_final, "", unreal.MaterialProperty.MP_OPACITY)
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    unreal.EditorAssetLibrary.save_directory(vfx_pkg, only_if_is_dirty=False, recursive=True)
    return "M_Arty_HE_Flipbook_64"


def build_arch_breach():
    rim_ok = _import_arch_rim()
    crater_meshes = _import_artillery_craters()
    flip_mat = _build_artillery_flipbook_material()
    built = []
    for mp in MASTER_PATHS:
        res = _build_breach_master(mp)
        if res:
            built.append(res.split("/")[-1])
    unreal.EditorAssetLibrary.save_directory(BREACH_MAT_PKG, only_if_is_dirty=False, recursive=False)
    try:
        import ue4_import_p6_assets as _imp_p6
        _imp_p6.ensure_battle_decal_material(force_rebuild=True)
    except Exception as exc:
        unreal.log_warning(f"Decal rebuild warn: {exc}")
    print(f"ARCH_BREACH_BUILD_OK=1 masters={built} rim={int(rim_ok)} craters={crater_meshes} flipbook={flip_mat}", flush=True)


if __name__ == "__main__":
    build_arch_breach()
