# -*- coding: utf-8 -*-
"""
Shared pure-Python constants for Pripyat Defense (safe to import outside UE4).
Used by both host-side HUD/launcher (Python 3.13) and UE4 runtime (Python 3.7.7).
"""

# Verified Pripyat River water level & pier dock coordinates (relative to Pripyat_City_S12 at origin)
RIVER_Z_CM = -946.0
PIER_DOCK_XY = (34250.0, -25500.0)
PIER_FORT_XY = (31650.0, -25500.0)
SUPPLY_SPLINE_XY = [
    (44500.0, -41500.0),
    (41500.0, -35500.0),
    (38200.0, -30500.0),
    (35600.0, -27100.0),
    (34250.0, -25500.0),
]

# 6 Attack Corridors aligned with the user's 5 blue arrows + river bay
CORRIDORS = [
    {"id": 0, "name": "C0_EastField",   "spawn": (35500.0,  10000.0,  -50.0),  "entry": (23700.0,  16500.0,  -50.0), "naval": False},
    {"id": 1, "name": "C1_SouthWoods",  "spawn": ( 6000.0,  44500.0,  415.0),  "entry": ( 6500.0,  30600.0,  -45.0), "naval": False},
    {"id": 2, "name": "C2_SWRoad",      "spawn": (-22500.0, 44500.0,   15.0),  "entry": (-22800.0, 30600.0,  -45.0), "naval": False},
    {"id": 3, "name": "C3_WestAveS",    "spawn": (-29200.0, 15500.0,  -45.0),  "entry": (-22500.0, 16500.0,  -45.0), "naval": False},
    {"id": 4, "name": "C4_WestAveN",    "spawn": (-29200.0, -14500.0, -45.0),  "entry": (-18500.0, -12500.0, -45.0), "naval": False},
    {"id": 5, "name": "C5_RiverBay",    "spawn": (45000.0, -22500.0, -946.0),  "entry": (35200.0, -25500.0, -946.0), "naval": True},
]

# Blue defense perimeter polygon (for HUD map rendering)
BLUE_PERIMETER_XY = [
    (28800, -25500), (23500, -14000), (24200, 18500), (24000, 26500),
    (8000, 32500), (-18500, 37200), (-24800, 36500), (-25500, 18000),
    (-25500, -14000), (-13000, -28000), (6000, -38500), (28800, -25500),
]

UNIT_DEFS = {
    "INFANTRY":  {"cost": 100, "hp": 250.0, "range_m": 175.0, "dmg": 28.0, "rof": 0.40, "title": "Стрелки + ПКМ",    "z_mode": "room"},
    "AA_ROOF":   {"cost": 160, "hp": 220.0, "range_m": 265.0, "dmg": 38.0, "rof": 0.25, "title": "Расчёт ЗУ-23 ПВО", "z_mode": "roof"},
    "EW_JAMMER": {"cost": 200, "hp": 240.0, "range_m": 120.0, "dmg": 52.0, "rof": 0.48, "title": "Станция РЭБ",      "z_mode": "roof"},
    "AT_PIER":   {"cost": 180, "hp": 270.0, "range_m": 250.0, "dmg": 72.0, "rof": 0.68, "title": "Расчёт ПТРК",      "z_mode": "ground"},
}

# Verified UE4 RealPripyat photorealistic hardware + DefenseKit meshes & forward yaw offsets
# All movement headings compute base yaw toward +X travel direction, then add yaw_offset_deg.
REAL_ASSET_SPECS = {
    "BTR_APC": {
        "asset": "/Game/RealPripyat/Meshes/BTR_80",
        "yaw_offset_deg": 180.0,
        "scale": (1.0, 1.0, 1.0),
        "z_offset_cm": 0.0,
    },
    "SUPPLY_BOAT": {
        "asset": "/Game/RealPripyat/Meshes/MK2_Patrol_Boat",
        "yaw_offset_deg": 90.0,
        "scale": (1.15, 1.15, 1.15),
        "z_offset_cm": -18.0,
    },
    "SOLDIER_TACTICAL": {
        "asset": "/Game/RealPripyat/Meshes/Soldier_Tactical",
        "yaw_offset_deg": -90.0,
        "scale": (1.05, 1.05, 1.05),
        "z_offset_cm": 0.0,
    },
    "ARTY_TRUCK": {
        "asset": "/Game/RealPripyat/Meshes/Ural_4320_31",
        "yaw_offset_deg": -90.0,
        "scale": (1.0, 1.0, 1.0),
        "z_offset_cm": 0.0,
    },
    "KUNG_EW": {
        "asset": "/Game/RealPripyat/Meshes/Soviet_KUNG_Scan",
        "yaw_offset_deg": 0.0,
        "scale": (0.72, 0.72, 0.72),
        "z_offset_cm": 0.0,
    },
    "UGV_GROUND": {
        "asset": "/Game/RealPripyat/Meshes/ZIL_131",
        "yaw_offset_deg": 180.0,
        "scale": (0.85, 0.85, 0.85),
        "z_offset_cm": 0.0,
    },
    "USV_NAVAL": {
        "asset": "/Game/RealPripyat/Meshes/MK2_Patrol_Boat",
        "yaw_offset_deg": 90.0,
        "scale": (0.52, 0.52, 0.52),
        "z_offset_cm": -10.0,
    },
}
