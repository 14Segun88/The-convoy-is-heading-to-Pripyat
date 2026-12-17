# -*- coding: utf-8 -*-
import unreal

MAT_PKG = "/Game/Pripyat2009/Materials"
mel = unreal.MaterialEditingLibrary

def make_emissive(name, r, g, b):
    p = MAT_PKG + "/" + name
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        return unreal.EditorAssetLibrary.load_asset(p)
    m = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, MAT_PKG, unreal.Material, unreal.MaterialFactoryNew()
    )
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    c = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -260, 0)
    c.set_editor_property("constant", unreal.LinearColor(r, g, b, 1.0))
    mel.connect_material_property(c, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m

make_emissive("M_VFX_BrightShell", 35.0, 9.5, 1.5)   # Blazing incandescent orange-gold 203mm shell!
make_emissive("M_VFX_DroneGlow", 1.5, 22.0, 6.0)     # High-vis FPV tail LED beacon!
make_emissive("M_VFX_DarkMetal", 0.04, 0.045, 0.05)  # Matte dark carbon/steel drone & shell body!
print("VFX_MATS_READY=1")
