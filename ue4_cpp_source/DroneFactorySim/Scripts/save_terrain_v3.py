import unreal
MAT_PKG = "/Game/Pripyat2009/Materials"
v3_path = MAT_PKG + "/M_Master_Pri_Terrain_PBR_V3"
if not unreal.EditorAssetLibrary.does_asset_exist(v3_path):
    unreal.EditorAssetLibrary.duplicate_loaded_asset(
        unreal.EditorAssetLibrary.load_asset(MAT_PKG + "/M_Master_Pri_Terrain_PBR"),
        v3_path
    )
m_v3 = unreal.EditorAssetLibrary.load_asset(v3_path)
ok_m = unreal.EditorAssetLibrary.save_loaded_asset(m_v3, False)
mel = unreal.MaterialEditingLibrary
saved_mis = []
for mi_name in ["MI_M_Pri_levels_pripyat_terrain_terrain_pripyat_ter_V2", "MI_M_Pri_terrain_terrain_pripyat_ter_V2"]:
    p = MAT_PKG + "/" + mi_name
    if unreal.EditorAssetLibrary.does_asset_exist(p):
        mi = unreal.EditorAssetLibrary.load_asset(p)
        mel.set_material_instance_parent(mi, m_v3)
        mel.update_material_instance(mi)
        saved_mis.append((mi_name, unreal.EditorAssetLibrary.save_loaded_asset(mi, False)))
print("SAVED_V3=", ok_m, saved_mis)
