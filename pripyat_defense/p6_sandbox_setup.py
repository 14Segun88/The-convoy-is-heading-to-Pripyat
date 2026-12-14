# -*- coding: utf-8 -*-
from __future__ import annotations
"""
District P6 (`D6_south_market` — User Numbered Houses #1..#13 + 4 Key Pink Buildings)
Stage-1 Recon Training & Sandbox Garrison Setup for UE 4.27 (Python 3.7.7 compatible — NO `:=`).

Places both ROOF (`surface="roof"`) and GROUND (`surface="ground"` / `"window"`) assets across ALL 17 P6 buildings:
  - SM_P6_Toyota_AA       (8x pickup_aa, GROUND ONLY — never on roofs!) + rear-step gunner + flanker
  - SM_P6_Building_AA     (18x aa_system: 12 on roofs of #1..10 + key buildings, 6 on open ground) + gunner
  - SM_P6_StugnaP         (12x stugna_p: 6 on roofs + 6 on open ground) + PDU-215 operator
  - SM_P6_Minigun_Vulcan  (12x minigun: 6 on roofs + 6 on open ground plazas) + gunner
  - SM_P6_Soldier_Samurai (112x soldier: rooftop lookouts + weapon crews + street patrols + LOS-verified windows/balconies)
"""

import json
import math
import os
import random
import unreal

P6_MESH_PKG = "/Game/Pripyat2009/P6Sandbox/Meshes"
P6_MANIFEST_PATH = r"D:\AirSim_UE4\Assets\UE4_P6Sandbox\p6_sandbox_manifest.json"
MAX_SOLDIERS_TOTAL = 72

POOL_SPECS = (
    ("SM_P6_Toyota_AA",         8,  "P6_ToyotaAA",     (1.00, 1.00, 1.00), True,  185000.0),
    ("SM_P6_Building_AA",       18, "P6_BuildingAA",   (1.05, 1.05, 1.05), False, 185000.0),
    ("SM_P6_StugnaP",           12, "P6_StugnaP",      (1.08, 1.08, 1.08), False, 185000.0),
    ("SM_P6_Minigun_Vulcan",    12, "P6_Vulcan",       (1.08, 1.08, 1.08), False, 185000.0),
    ("SM_P6_AA_TurretHead",     26, "P6_AATurret",     (1.00, 1.00, 1.00), False, 185000.0),
    ("SM_P6_Vulcan_TurretHead", 12, "P6_VulcanTurret", (1.08, 1.08, 1.08), False, 185000.0),
)


def _load_mount_pivot_specs():
    defaults = {
        "SM_P6_Toyota_AA": {
            "turret_pivot_cm": [-188.5, 0.0, 172.34],
            "gunner_floor_z_cm": 45.34,
            "bed_x_range_cm": [-279.5, -125.5],
            "bed_y_range_cm": [-50.0, 50.0],
        },
        "SM_P6_Building_AA": {
            "turret_pivot_cm": [23.0, 0.0, 132.0],
            "gunner_floor_z_cm": 0.0,
        },
        "SM_P6_Minigun_Vulcan": {
            "turret_pivot_cm": [0.0, 4.54, 126.0],
            "gunner_floor_z_cm": 0.0,
        },
    }
    try:
        if os.path.exists(P6_MANIFEST_PATH):
            with open(P6_MANIFEST_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            meshes = data.get("meshes", {})
            for k in list(defaults.keys()):
                md = meshes.get(k, {})
                if isinstance(md, dict) and "turret_pivot_cm" in md:
                    defaults[k]["turret_pivot_cm"] = list(md["turret_pivot_cm"])
                    if "gunner_floor_z_cm" in md:
                        defaults[k]["gunner_floor_z_cm"] = float(md["gunner_floor_z_cm"])
                    if "bed_x_range_cm" in md:
                        defaults[k]["bed_x_range_cm"] = list(md["bed_x_range_cm"])
                    if "bed_y_range_cm" in md:
                        defaults[k]["bed_y_range_cm"] = list(md["bed_y_range_cm"])
    except Exception:
        pass
    return defaults

P6_TARGET_MAX_HP = {
    "soldier": 100.0,
    "stugna_p": 150.0,
    "minigun": 175.0,
    "aa_system": 220.0,
    "pickup_aa": 280.0,
}


def set_p6_item_posture(item: dict, suppressed: bool, crippled: bool = False) -> None:
    """Updates 3D posture for surviving P6 soldiers (duck/prone under fire) and crippled emplacements."""
    if (not item) or (not item.get("alive", True)):
        return
    act = item.get("act")
    if not act:
        return

    tcls = item.get("train_cls", "soldier")
    base_z = float(item.get("base_z", item.get("z", 0.0)))
    base_yaw = float(item.get("base_yaw", item.get("yaw", 0.0)))
    wx = float(item.get("x", 0.0))
    wy = float(item.get("y", 0.0))

    if tcls == "soldier":
        want_duck = bool(suppressed or float(item.get("hp", 100.0)) < 45.0)
        if want_duck == bool(item.get("ducked", False)):
            return
        item["ducked"] = want_duck
        if want_duck:
            if item.get("surface") == "window":
                nz = base_z - 36.0
                rot = unreal.Rotator(0.0, -28.0, base_yaw)
            else:
                nz = base_z + 18.0
                rot = unreal.Rotator(0.0, -68.0, base_yaw)
        else:
            nz = base_z
            rot = unreal.Rotator(0.0, 0.0, base_yaw)
        item["z"] = nz
        try:
            act.set_actor_location_and_rotation(
                unreal.Vector(wx, wy, nz),
                rot,
                False,
                True,
            )
        except Exception:
            pass
    elif crippled and (tcls in ("pickup_aa", "aa_system", "minigun", "stugna_p")):
        if item.get("crippled", False):
            return
        item["crippled"] = True
        nz = base_z - 8.0
        item["z"] = nz
        try:
            act.set_actor_location_and_rotation(
                unreal.Vector(wx, wy, nz),
                unreal.Rotator(7.5, -5.0, base_yaw),
                False,
                True,
            )
        except Exception:
            pass


def register_p6_target_neutralized(rt, item: dict) -> None:
    """Marks a P6 garrison target destroyed, hides its actor for honest visual BDA, and updates counts."""
    if not item or not item.get("alive", True):
        return
    item["alive"] = False
    item["hp"] = 0.0
    act = item.get("act")
    if act:
        try:
            rt._hide(act)
        except Exception:
            pass
    t_act = item.get("turret_act")
    if t_act:
        try:
            rt._hide(t_act)
        except Exception:
            pass

    counts = getattr(rt, "p6_counts", None)
    if not isinstance(counts, dict):
        return
    tcls = item.get("train_cls", "")
    surf = item.get("surface", "")
    if tcls == "pickup_aa":
        counts["toyota_aa"] = max(0, int(counts.get("toyota_aa", 0)) - 1)
    elif tcls == "aa_system":
        counts["building_aa"] = max(0, int(counts.get("building_aa", 0)) - 1)
        if surf == "roof":
            counts["building_aa_roof"] = max(0, int(counts.get("building_aa_roof", 0)) - 1)
        else:
            counts["building_aa_ground"] = max(0, int(counts.get("building_aa_ground", 0)) - 1)
    elif tcls == "stugna_p":
        counts["stugna_p"] = max(0, int(counts.get("stugna_p", 0)) - 1)
        if surf == "roof":
            counts["stugna_roof"] = max(0, int(counts.get("stugna_roof", 0)) - 1)
        else:
            counts["stugna_ground"] = max(0, int(counts.get("stugna_ground", 0)) - 1)
    elif tcls == "minigun":
        counts["vulcan"] = max(0, int(counts.get("vulcan", 0)) - 1)
        if surf == "roof":
            counts["vulcan_roof"] = max(0, int(counts.get("vulcan_roof", 0)) - 1)
        else:
            counts["vulcan_ground"] = max(0, int(counts.get("vulcan_ground", 0)) - 1)
    elif tcls == "soldier":
        if surf == "roof":
            counts["soldiers_roof"] = max(0, int(counts.get("soldiers_roof", 0)) - 1)
        elif surf == "window":
            counts["soldiers_window"] = max(0, int(counts.get("soldiers_window", 0)) - 1)
        else:
            counts["soldiers_open"] = max(0, int(counts.get("soldiers_open", 0)) - 1)

# Exact 13 residential houses numbered by user (#1..#13) + 4 pink key landmarks
P6_USER_HOUSES = (
    (1,  "res_100",   "highrise_9",    "Дом №1 (высотка 16 эт.)"),
    (2,  "res_93",    "highrise_9",    "Дом №2 (высотка 16 эт.)"),
    (3,  "res_94",    "highrise_9",    "Дом №3 (высотка 16 эт.)"),
    (4,  "res_85",    "wide_building", "Дом №4 (широкий корпус)"),
    (5,  "res_76",    "wide_building", "Дом №5 (широкий корпус)"),
    (6,  "res_70",    "wide_building", "Дом №6 (широкий корпус)"),
    (7,  "res_78",    "wide_building", "Дом №7 (широкий корпус)"),
    (8,  "res_72",    "wide_building", "Дом №8 (широкий корпус)"),
    (9,  "res_81_w",  "wide_building", "Дом №9 (широкий корпус)"),
    (10, "res_81_e",  "wide_building", "Дом №10 (широкий корпус)"),
    (11, "res_95",    "wide_building", "Дом №11 (широкий корпус)"),
    (12, "res_92_ew", "wide_building", "Дом №12 (широкий 5-эт.)"),
    (13, "res_92_ns", "wide_building", "Дом №13 (широкий 5-эт.)"),
)

P6_KEY_LANDMARKS = (
    ("himchistka",  "key_building", "Химчистка / Прачечная (ключ.)"),
    ("gastronom",   "key_building", "Гастроном (ключ.)"),
    ("svetlyachok", "key_building", "Маг. «Светлячок» (ключ.)"),
    ("univermag",   "key_building", "Универмаг (ключ.)"),
)

# 8x Pickups AA — GROUND ONLY (roads, courtyards, intersections around houses #1..#13)
TOYOTA_AA_SPOTS = (
    (-19650.0, 32600.0,  -35.0, "Пикап ПВО у домов №1–3 и Химчистки"),
    (-21850.0, 22450.0,   18.0, "Пикап ПВО у домов №4–5 и Гастронома"),
    (-15600.0, 17400.0,  -20.0, "Пикап ПВО между домами №6 и №7"),
    (-9450.0,  23800.0,   22.0, "Пикап ПВО площадь «Универмага» (у №7)"),
    (-5650.0,  25550.0,  165.0, "Пикап ПВО проезд у д. №8 и №12"),
    (4100.0,   25650.0,  -90.0, "Пикап ПВО между домами №9 и №10"),
    (-2650.0,  32650.0,  145.0, "Пикап ПВО перекрёсток маг. «Светлячок» / №13"),
    (11200.0,  31200.0, -145.0, "Пикап ПВО восточный фланг у дома №11"),
)

# 12x Roof AA emplacements: (bkey, x_bl_m, y_bl_m, yaw_deg, desc_ru) — uses building-local axes for flat roofs!
BUILDING_AA_ROOF_SPOTS = (
    ("res_100",    -4.5,  -4.5,  -150.0, "ПВО на крыше д. №1 (высотка)"),
    ("res_93",     -4.5,   4.5,  -135.0, "ПВО на крыше д. №2 (высотка)"),
    ("res_94",      4.5,   4.5,   -45.0, "ПВО на крыше д. №3 (высотка)"),
    ("res_85",    -14.0,   0.0,  -120.0, "ПВО на крыше д. №4 (широкий)"),
    ("res_76",    -12.0,   0.0,    25.0, "ПВО на крыше д. №5 (широкий)"),
    ("res_78",     16.0,   0.0,  -145.0, "ПВО на крыше д. №7 (широкий)"),
    ("res_72",    -10.0,   0.0,   -75.0, "ПВО на крыше д. №8 (широкий)"),
    ("res_81_w",  -14.0,   0.0,   180.0, "ПВО на крыше д. №9 (широкий)"),
    ("res_81_e",  -14.0,   0.0,   175.0, "ПВО на крыше д. №10 (широкий)"),
    ("himchistka",  2.5,  -2.5,  -135.0, "ПВО на крыше Химчистки (ключ.)"),
    ("gastronom",  -2.0,   2.0,   -40.0, "ПВО на крыше Гастронома (ключ.)"),
    ("univermag",   3.5,  -2.5,   145.0, "ПВО на крыше Универмага (ключ.)"),
)

# 6x Ground AA emplacements (`SM_P6_Building_AA` on open ground courtyards / checkpoints)
BUILDING_AA_GROUND_SPOTS = (
    (-20400.0, 29400.0,  -40.0, "ПВО на земле двор №2–4"),
    (-16100.0, 21900.0,   15.0, "ПВО на земле у Гастронома / №7"),
    (-8600.0,  18100.0, -110.0, "ПВО на земле южнее д. №8"),
    (500.0,    25800.0,  160.0, "ПВО на земле у д. №9"),
    (3600.0,   32600.0,  135.0, "ПВО на земле между «Светлячком» и №11"),
    (-14400.0, 34200.0,  -95.0, "ПВО на земле южный выезд у №3"),
)

# 6x Roof Stugna-P + 6x Ground Stugna-P
STUGNA_ROOF_SPOTS = (
    ("res_70",     -12.0, 0.0,  -80.0, "Стугна-П на крыше д. №6"),
    ("res_78",     -14.0, 0.0, -135.0, "Стугна-П на крыше д. №7"),
    ("res_81_e",    16.0, 0.0,  150.0, "Стугна-П на крыше д. №10"),
    ("res_95",     -16.0, 0.0,  165.0, "Стугна-П на крыше д. №11"),
    ("res_92_ns",    8.0, 0.0, -140.0, "Стугна-П на крыше д. №13"),
    ("himchistka",  -3.5, 3.0, -125.0, "Стугна-П на крыше Химчистки"),
)

STUGNA_GROUND_SPOTS = (
    (-17450.0, 33050.0, -135.0, "Стугна-П на земле сектор «Химчистка» / №3"),
    (-21600.0, 20400.0,   30.0, "Стугна-П на земле у Гастронома / №5"),
    (-8950.0,  24950.0, -155.0, "Стугна-П на земле у «Универмага» / №7"),
    (-2400.0,  17600.0,  -75.0, "Стугна-П на земле восточнее д. №8"),
    (4200.0,   20200.0,  175.0, "Стугна-П на земле севернее №9–10"),
    (6800.0,   27200.0,  110.0, "Стугна-П на земле между №10 и №11"),
)

# 6x Roof Minigun/Vulcan + 6x Ground Minigun/Vulcan
VULCAN_ROOF_SPOTS = (
    ("res_85",      12.0, 0.0,  -60.0, "Миниган на крыше д. №4"),
    ("res_76",      14.0, 0.0,   45.0, "Миниган на крыше д. №5"),
    ("res_72",      12.0, 0.0,  -95.0, "Миниган на крыше д. №8"),
    ("res_81_w",    16.0, 0.0,  135.0, "Миниган на крыше д. №9"),
    ("res_92_ew",   10.0, 0.0,  165.0, "Миниган на крыше д. №12"),
    ("svetlyachok",  1.5, 1.0,  130.0, "Миниган на крыше маг. «Светлячок»"),
)

VULCAN_GROUND_SPOTS = (
    (-17750.0, 33350.0,  160.0, "Миниган на земле у входа «Химчистка»"),
    (-16900.0, 17900.0,  -25.0, "Миниган на земле у д. №6"),
    (-12400.0, 27200.0,  -95.0, "Миниган на земле площадь «Универмага»"),
    (-2700.0,  27000.0, -165.0, "Миниган на земле двор д. №12–13"),
    (5200.0,   22600.0,   90.0, "Миниган на земле между №9 и №10"),
    (-3950.0,  33050.0,   75.0, "Миниган на земле у «Светлячка»"),
)

# 8x Additional rooftop soldiers guarding roof edges across houses #1..#13
ROOF_LOOKOUT_SPOTS = (
    ("res_100",    5.5,  5.5,  -45.0),
    ("res_93",     5.5, -5.5,  140.0),
    ("res_94",    -5.5, -5.5, -160.0),
    ("res_70",    16.0,  0.0,   35.0),
    ("res_95",    18.0,  0.0,  -90.0),
    ("res_92_ns", -10.0, 0.0,  125.0),
    ("gastronom",  2.5, -2.5,   45.0),
    ("univermag", -4.5,  3.5, -140.0),
)

# 10x Open-terrain infantry patrols on plazas & roads
OPEN_PATROL_SPOTS = (
    (-9050.0,  24400.0,  155.0),
    (-9850.0,  24350.0,  -40.0),
    (-6200.0,  25850.0,   25.0),
    (-16100.0, 32600.0,  -60.0),
    (-17100.0, 32050.0,  120.0),
    (-2100.0,  33100.0, -155.0),
    (3200.0,   24900.0,  -90.0),
    (-18700.0, 28100.0,  145.0),
    (-12900.0, 22400.0,   35.0),
    (8900.0,   28800.0,  160.0),
)

# Northern P6 Entry Crossroads (Центральный проспект, red circle & 3 dispersal arrows)
P6_NORTH_ENTRY_REL = (-3800.0, 17200.0)
P6_ARROW_YAWS = (-162.0, -124.0, -78.0)

P6_NORTH_STAGING_SPOTS = tuple(
    (
        -5350.0 + (ix * 420.0),
        16550.0 + (iy * 340.0),
        P6_ARROW_YAWS[(ix + iy) % 3],
    )
    for iy in range(6)
    for ix in range(8)
)

TOYOTA_AA_EXTRA_SPOTS = (
    (-13200.0, 17900.0, -155.0, "Пикап ПВО северный проезд д. №6–7"),
    (-7600.0,  20400.0, -135.0, "Пикап ПВО Центральный проспект у Универмага"),
    (-19200.0, 27600.0,  -95.0, "Пикап ПВО проспект у домов №2 и №4"),
    (1200.0,   28200.0,  -80.0, "Пикап ПВО проезд у домов №9 и №12"),
    (6600.0,   24900.0,  -65.0, "Пикап ПВО восточный проезд у д. №10"),
    (-11200.0, 32100.0, -170.0, "Пикап ПВО южная дорога у д. №3 и Светлячка"),
)

BUILDING_AA_GROUND_EXTRA_SPOTS = (
    (-14100.0, 18900.0, -150.0, "ПВО на земле западнее д. №7"),
    (-6900.0,  22800.0, -125.0, "ПВО на земле сквер у Универмага"),
    (-1200.0,  22400.0,  -90.0, "ПВО на земле двор у д. №9"),
    (7400.0,   25800.0,  -75.0, "ПВО на земле восточный двор у д. №10–11"),
)

VULCAN_GROUND_EXTRA_SPOTS = (
    (-10800.0, 19800.0, -145.0, "Миниган на земле севернее Универмага"),
    (-19600.0, 23200.0,  170.0, "Миниган на земле у д. №4–5"),
    (1800.0,   25200.0,  -85.0, "Миниган на земле двор №9–12"),
    (8200.0,   28400.0,  -70.0, "Миниган на земле восточный сектор у №11"),
)

ROOF_LOOKOUT_EXTRA_SPOTS = (
    ("res_78",      0.0,  0.0, -140.0),
    ("res_72",      0.0,  0.0,  -95.0),
    ("res_85",      0.0,  0.0,  160.0),
    ("res_76",      0.0,  0.0,   15.0),
    ("res_81_w",    0.0,  0.0, -110.0),
    ("res_81_e",    0.0,  0.0,  -75.0),
    ("res_92_ew",   0.0,  0.0, -100.0),
    ("res_100",   -5.5,  5.5, -135.0),
    ("res_93",     4.5,  5.5,  -45.0),
    ("res_94",    -5.5,  5.5, -120.0),
    ("himchistka", 3.5,  2.5,  -85.0),
    ("svetlyachok", -2.5, -2.0, -90.0),
)

OPEN_PATROL_EXTRA_SPOTS = (
    (-15400.0, 19400.0, -155.0),
    (-13800.0, 24200.0, -130.0),
    (-7900.0,  27400.0, -115.0),
    (-4500.0,  21800.0, -120.0),
    (-1200.0,  20400.0,  -85.0),
    (2800.0,   28800.0,  -75.0),
    (6400.0,   26200.0,  -70.0),
    (-22800.0, 26500.0,  175.0),
    (-19900.0, 34100.0, -145.0),
    (-11200.0, 33600.0,  -95.0),
    (-1800.0,  34100.0,  -90.0),
    (5400.0,   32800.0,  -80.0),
)


def recompute_p6_counts(rt) -> dict:
    """Recomputes live `rt.p6_counts` from current `rt.p6_placements` states."""
    prev = getattr(rt, "p6_counts", None) or {}
    c = {
        "toyota_aa": 0,
        "building_aa": 0,
        "building_aa_roof": 0,
        "building_aa_ground": 0,
        "stugna_p": 0,
        "stugna_roof": 0,
        "stugna_ground": 0,
        "vulcan": 0,
        "vulcan_roof": 0,
        "vulcan_ground": 0,
        "soldiers_open": 0,
        "soldiers_roof": 0,
        "soldiers_window": 0,
        "window_los_tested": int(prev.get("window_los_tested", 0)),
        "window_los_passed": int(prev.get("window_los_passed", 0)),
    }
    for it in (getattr(rt, "p6_placements", None) or []):
        if not it.get("alive", True):
            continue
        tcls = it.get("train_cls", "")
        surf = it.get("surface", "ground")
        if tcls == "pickup_aa":
            c["toyota_aa"] += 1
        elif tcls == "aa_system":
            c["building_aa"] += 1
            if surf == "roof":
                c["building_aa_roof"] += 1
            else:
                c["building_aa_ground"] += 1
        elif tcls == "stugna_p":
            c["stugna_p"] += 1
            if surf == "roof":
                c["stugna_roof"] += 1
            else:
                c["stugna_ground"] += 1
        elif tcls == "minigun":
            c["vulcan"] += 1
            if surf == "roof":
                c["vulcan_roof"] += 1
            else:
                c["vulcan_ground"] += 1
        elif tcls == "soldier":
            if surf == "roof":
                c["soldiers_roof"] += 1
            elif surf == "window":
                c["soldiers_window"] += 1
            else:
                c["soldiers_open"] += 1
    rt.p6_counts = c
    return c


def init_p6_sandbox_pool_in_editor():
    """Ensures P6 meshes exist and spawns reusable `P6Sandbox` pool actors parked underground."""
    if not unreal.EditorAssetLibrary.does_asset_exist(P6_MESH_PKG + "/SM_P6_Soldier_Samurai"):
        import ue4_import_p6_assets
        ue4_import_p6_assets.import_p6_sandbox_assets(force_rebuild=False, force_reimport_meshes=True)

    try:
        import ue4_import_p6_assets
        ue4_import_p6_assets.optimize_p6_assets_lods_and_culling()
    except Exception as _lod_exc:
        unreal.log_warning("P6 LOD optimization skipped: {}".format(_lod_exc))

    loaded_sm = {}
    for mesh_name, _cnt, _tag, _sc, _col, _cd in POOL_SPECS:
        ap = P6_MESH_PKG + "/" + mesh_name
        sm = unreal.EditorAssetLibrary.load_asset(ap)
        if not sm:
            raise RuntimeError("Missing P6 asset: " + ap)
        loaded_sm[mesh_name] = sm

    w_ed = unreal.EditorLevelLibrary.get_editor_world()
    all_ed = unreal.EditorLevelLibrary.get_all_level_actors()
    existing_by_tag = {}
    for a in all_ed:
        if not a:
            continue
        ts = set(str(t) for t in a.tags)
        if ("P6_Soldier" in ts) or ("Def_Soldier" in ts):
            try:
                unreal.EditorLevelLibrary.destroy_actor(a)
            except Exception:
                pass
            continue
        if "P6Sandbox" not in ts:
            continue
        for _mn, _cnt, tag, _sc, _col, _cd in POOL_SPECS:
            if tag in ts:
                existing_by_tag.setdefault(tag, []).append(a)
                break

    def _spawn(sm, loc, scale, tag_s, use_col, cull_d):
        a = unreal.EditorLevelLibrary.spawn_actor_from_object(sm, unreal.Vector(*loc), unreal.Rotator(0.0, 0.0, 0.0))
        a.set_actor_scale3d(unreal.Vector(*scale))
        a.tags = [unreal.Name("DefPool"), unreal.Name("P6Sandbox"), unreal.Name(tag_s)]
        smc = a.static_mesh_component
        smc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        smc.set_collision_enabled(
            unreal.CollisionEnabled.QUERY_ONLY if use_col else unreal.CollisionEnabled.NO_COLLISION
        )
        smc.set_collision_response_to_all_channels(unreal.CollisionResponseType.ECR_IGNORE)
        if use_col:
            smc.set_collision_response_to_channel(unreal.CollisionChannel.ECC_VISIBILITY, unreal.CollisionResponseType.ECR_BLOCK)
        smc.set_cast_shadow(False)
        smc.set_cull_distance(cull_d)
        smc.set_editor_property("can_ever_affect_navigation", False)
        a.set_actor_hidden_in_game(True)
        return a

    spawned_new = 0
    for idx_t, (mesh_name, count, tag, scale, use_col, cull_d) in enumerate(POOL_SPECS):
        ex_list = existing_by_tag.get(tag, [])
        for ex_a in ex_list:
            if ex_a and getattr(ex_a, "static_mesh_component", None):
                ex_a.static_mesh_component.set_cull_distance(cull_d)
                ex_a.static_mesh_component.set_editor_property("can_ever_affect_navigation", False)
        have = len(ex_list)
        sm = loaded_sm[mesh_name]
        for j in range(have, count):
            _spawn(sm, (j * 220.0, idx_t * 220.0, -16200.0 - idx_t * 250.0), scale, tag, use_col, cull_d)
            spawned_new += 1
    return spawned_new


def _trace_surface_z(w_sim, x, y, z_top, z_bot, ignores, fallback_z):
    h = unreal.SystemLibrary.line_trace_single(
        w_sim,
        unreal.Vector(float(x), float(y), float(z_top)),
        unreal.Vector(float(x), float(y), float(z_bot)),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
        True,
        ignores,
        unreal.DrawDebugTrace.NONE,
        True,
        unreal.LinearColor.RED,
        unreal.LinearColor.GREEN,
        0.0,
    )
    if h is not None:
        return float(h.to_tuple()[5].z)
    return float(fallback_z)


def _local_bl_to_world(bi, x_bl_m, y_bl_m, nx_bl, ny_bl, sx, sy, sz):
    bcx, bcy, bgz = bi["building_center_ue4_cm"]
    sxy = bi.get("scale_xy", [1.0, 1.0])
    scx = float(sxy[0])
    scy = float(sxy[1])
    yaw_b = float(bi.get("yaw_ue4_deg", 0.0))
    rad = math.radians(yaw_b)
    ca, sa = math.cos(rad), math.sin(rad)

    xl = float(x_bl_m) * scx * 100.0
    yl = -float(y_bl_m) * scy * 100.0
    wx = bcx + sx + (xl * ca - yl * sa)
    wy = bcy + sy + (xl * sa + yl * ca)

    nxl = float(nx_bl)
    nyl = -float(ny_bl)
    wnx = nxl * ca - nyl * sa
    wny = nxl * sa + nyl * ca
    nlen = max(1e-4, math.hypot(wnx, wny))
    wnx /= nlen
    wny /= nlen
    yaw_out = math.degrees(math.atan2(wny, wnx))
    return wx, wy, bgz + sz, wnx, wny, yaw_out


def _resolve_roof_spot(rt, bk, x_bl_m, y_bl_m, w_sim, ignores, is_landmark=False):
    bi = rt.destr_eng.all_coords.get(bk)
    if not bi:
        return None
    sx, sy, sz = rt.sx, rt.sy, rt.sz
    if is_landmark:
        bcx, bcy, _ = bi["building_center_ue4_cm"]
        wx, wy = bcx + sx + float(x_bl_m) * 100.0, bcy + sy + float(y_bl_m) * 100.0
    else:
        wx, wy, _, _, _, _ = _local_bl_to_world(bi, x_bl_m, y_bl_m, 1.0, 0.0, sx, sy, sz)

    z_max_act = max((float(r["ue4_loc_cm"][2]) for r in bi.get("actors", [])), default=1200.0) + sz
    rz_est = rt.bldg_roof_z.get(bk, z_max_act + 210.0) + sz
    rz = _trace_surface_z(w_sim, wx, wy, rz_est + 520.0, rz_est - 780.0, ignores, z_max_act + 180.0)
    if rz < (z_max_act - 450.0):
        rz = z_max_act + 180.0
    return wx, wy, rz


def _candidate_window_and_balcony_slots(rt):
    """Generates candidate visible window & balcony spots across ALL 13 numbered residential houses of P6."""
    all_b = rt.destr_eng.all_coords
    sx, sy, sz = rt.sx, rt.sy, rt.sz
    cands = []

    p9_keys = ("res_85", "res_76", "res_70", "res_78", "res_72", "res_81_w", "res_81_e", "res_95")
    for bk in p9_keys:
        bi = all_b.get(bk)
        if not bi:
            continue
        bay_w = 43.0 / 8.0
        half_w = 7.6
        for w_num, fl, b_i, side, is_bal in (
            (1, 1, 1, "Front", True),
            (1, 2, 2, "Front", False),
            (1, 3, 4, "Back",  False),
            (2, 1, 6, "Front", False),
            (2, 2, 5, "Front", True),
            (2, 3, 2, "Back",  True),
        ):
            wx0 = -43.0 if w_num == 1 else 0.0
            bxc = wx0 + (b_i + 0.5) * bay_w
            if side == "Front":
                y_bl = (-half_w - 0.58) if is_bal else (-half_w + 0.42)
                nx_b, ny_b = 0.0, -1.0
            else:
                y_bl = (half_w + 0.58) if is_bal else (half_w - 0.42)
                nx_b, ny_b = 0.0, 1.0
            wx, wy, wz_g, wnx, wny, yaw_out = _local_bl_to_world(bi, bxc, y_bl, nx_b, ny_b, sx, sy, sz)
            cands.append((bk, is_bal, wx, wy, wz_g + fl * 320.0, wnx, wny, yaw_out))

    k5_specs = (
        ("res_92_ns", 56.0, 2, "Back"),
        ("res_92_ns", 56.0, 1, "Front"),
        ("res_92_ew", 40.0, 1, "Front"),
        ("res_92_ew", 40.0, 2, "Back"),
    )
    for bk, tlen, fl, side in k5_specs:
        bi = all_b.get(bk)
        if not bi:
            continue
        half_w = 7.6
        w_len = tlen * 0.5
        n_bays = max(4, int(round(w_len / 5.4)))
        bay_w = w_len / float(n_bays)
        b_i = 1 if side == "Front" else 2
        bxc = -0.5 * tlen + (b_i + 0.5) * bay_w
        y_bl = (-half_w - 0.55) if side == "Front" else (half_w - 0.42)
        ny_b = -1.0 if side == "Front" else 1.0
        wx, wy, wz_g, wnx, wny, yaw_out = _local_bl_to_world(bi, bxc, y_bl, 0.0, ny_b, sx, sy, sz)
        cands.append((bk, side == "Front", wx, wy, wz_g + fl * 320.0, wnx, wny, yaw_out))

    for bk in ("res_93", "res_94", "res_100"):
        bi = all_b.get(bk)
        if not bi:
            continue
        for fl, is_bal, x_bl, y_bl, nx_b, ny_b in (
            (1, True,  -8.8, -13.2 - 0.62,  0.0, -1.0),
            (2, True,   8.8, -13.2 - 0.62,  0.0, -1.0),
            (2, True,   0.0,  13.2 + 0.65,  0.0,  1.0),
            (3, False, 13.2 - 0.44, 0.0,    1.0,  0.0),
            (1, False, -13.2 + 0.44, -8.8, -1.0,  0.0),
        ):
            wx, wy, wz_g, wnx, wny, yaw_out = _local_bl_to_world(bi, x_bl, y_bl, nx_b, ny_b, sx, sy, sz)
            cands.append((bk, is_bal, wx, wy, wz_g + fl * 310.0, wnx, wny, yaw_out))

    return cands


def _check_exterior_los(w_sim, wx, wy, gz, wnx, wny, ignores):
    eye = unreal.Vector(wx + wnx * 45.0, wy + wny * 45.0, gz + 138.0)
    clear_cnt = 0
    for dist_cm in (520.0, 950.0):
        ext = unreal.Vector(wx + wnx * dist_cm, wy + wny * dist_cm, gz + 142.0)
        h = unreal.SystemLibrary.line_trace_single(
            w_sim, eye, ext, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            True, ignores, unreal.DrawDebugTrace.NONE, True,
            unreal.LinearColor.RED, unreal.LinearColor.GREEN, 0.0,
        )
        if h is None:
            clear_cnt += 1
    return clear_cnt == 2


def setup_p6_sandbox_in_sim(rt, all_sim_actors):
    """Places all P6 vehicles, roof/ground heavy weapons, and soldiers; returns (counts, placements)."""
    pools = {tag: [] for _mn, _cnt, tag, _sc, _col, _cd in POOL_SPECS}
    for a in all_sim_actors:
        if not a:
            continue
        ts = set(str(t) for t in a.tags)
        if "P6Sandbox" not in ts:
            continue
        for tag in pools:
            if tag in ts:
                pools[tag].append(a)
                break

    for lst in pools.values():
        for a in lst:
            a.set_actor_hidden_in_game(True)
            a.set_actor_location(unreal.Vector(0.0, 0.0, -16200.0), False, True)

    w_sim = rt.w_sim
    sx, sy, sz = rt.sx, rt.sy, rt.sz
    rng = random.Random(getattr(rt, "stage2_seed", None))
    ignores = []
    if rt.fps_player and getattr(rt.fps_player, "player_body_act", None):
        ignores.append(rt.fps_player.player_body_act)
    for lst in pools.values():
        ignores.extend(lst)

    counts = {
        "toyota_aa": 0,
        "building_aa": 0,
        "building_aa_roof": 0,
        "building_aa_ground": 0,
        "stugna_p": 0,
        "stugna_roof": 0,
        "stugna_ground": 0,
        "vulcan": 0,
        "vulcan_roof": 0,
        "vulcan_ground": 0,
        "soldiers_open": 0,
        "soldiers_roof": 0,
        "soldiers_window": 0,
        "window_los_tested": 0,
        "window_los_passed": 0,
    }
    placements = []
    used_soldiers = 0
    used_aa_turrets = 0
    used_vulcan_turrets = 0
    piv_specs = _load_mount_pivot_specs()
    marching_pool = []
    aa_crew_targets = []
    all_bkeys_set = {bk for _n, bk, _c, _t in P6_USER_HOUSES} | {bk for bk, _c, _t in P6_KEY_LANDMARKS}

    def _next_soldier():
        nonlocal used_soldiers
        if used_soldiers >= MAX_SOLDIERS_TOTAL:
            return False
        used_soldiers += 1
        return True

    def _place_actor(act, x, y, z, yaw_deg, pitch_deg=0.0):
        act.set_actor_location_and_rotation(
            unreal.Vector(float(x), float(y), float(z)),
            unreal.Rotator(0.0, float(pitch_deg), float(yaw_deg)),
            False,
            True,
        )
        act.set_actor_hidden_in_game(False)

    def _attach_turret(pool_tag, wx, wy, wz, yaw_deg, piv_cm, scale_f):
        nonlocal used_aa_turrets, used_vulcan_turrets
        lst = pools.get(pool_tag, [])
        if pool_tag == "P6_AATurret":
            if used_aa_turrets >= len(lst):
                return None
            t_act = lst[used_aa_turrets]
            used_aa_turrets += 1
        else:
            if used_vulcan_turrets >= len(lst):
                return None
            t_act = lst[used_vulcan_turrets]
            used_vulcan_turrets += 1
        if not t_act:
            return None
        try:
            t_act.set_actor_scale3d(unreal.Vector(float(scale_f), float(scale_f), float(scale_f)))
        except Exception:
            pass
        rad = math.radians(float(yaw_deg))
        ca, sa = math.cos(rad), math.sin(rad)
        lx = float(piv_cm[0]) * float(scale_f)
        ly = float(piv_cm[1]) * float(scale_f)
        lz = float(piv_cm[2]) * float(scale_f)
        px = float(wx) + lx * ca - ly * sa
        py = float(wy) + lx * sa + ly * ca
        pz = float(wz) + lz
        _place_actor(t_act, px, py, pz, yaw_deg, pitch_deg=22.0)
        return t_act, (px, py, pz)

    def _append_placement(entry: dict) -> dict:
        tcls = entry.get("train_cls", "soldier")
        max_hp = float(P6_TARGET_MAX_HP.get(tcls, 100.0))
        entry["id"] = f"p6_{len(placements):03d}"
        entry["alive"] = True
        entry["damaged"] = False
        entry["crippled"] = False
        entry["suppressed_until"] = 0.0
        entry["ducked"] = False
        entry["hp"] = max_hp
        entry["max_hp"] = max_hp
        entry["base_z"] = float(entry.get("z", 0.0))
        entry["base_yaw"] = float(entry.get("yaw", 0.0))
        placements.append(entry)
        return entry

    def _place_soldier_immediate(wx, wy, gz, yaw_deg, surface, bkey="", extra=None):
        if not _next_soldier():
            return None
        if surface == "roof":
            counts["soldiers_roof"] += 1
            kind = "SOLDIER_ROOF"
        else:
            counts["soldiers_open"] += 1
            kind = "SOLDIER_OPEN"
        rec = {
            "kind": kind,
            "train_cls": "soldier",
            "surface": surface,
            "bkey": bkey,
            "act": None,
            "x": wx,
            "y": wy,
            "z": gz,
            "yaw": yaw_deg,
        }
        if extra:
            rec.update(extra)
        return _append_placement(rec)

    def _nearest_bkey_xy(wx, wy):
        all_b = getattr(getattr(rt, "destr_eng", None), "all_coords", None) or {}
        best_bk, best_d = "", 1e18
        for bk_c in all_bkeys_set:
            bi_c = all_b.get(bk_c)
            if not bi_c:
                continue
            bc = bi_c["building_center_ue4_cm"]
            dc = math.hypot((float(bc[0]) + sx) - wx, (float(bc[1]) + sy) - wy)
            if dc < best_d:
                best_d = dc
                best_bk = bk_c
        return best_bk

    landmark_keys = set(k for k, _, _ in P6_KEY_LANDMARKS)

    # 1) 8x Randomized L200 Technical Pickups AA (GROUND ONLY) + mounted bed gunner
    pickup_cands = list(TOYOTA_AA_SPOTS) + list(TOYOTA_AA_EXTRA_SPOTS)
    rng.shuffle(pickup_cands)
    pickup_chosen = pickup_cands[:len(pools["P6_ToyotaAA"])]
    road_spots_world = []
    for rx, ry, yaw_d, desc in pickup_cands:
        wx_r, wy_r = float(rx) + sx, float(ry) + sy
        gz_r = _trace_surface_z(w_sim, wx_r, wy_r, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx_r, wy_r))
        nav_ok_r, px_r, py_r, pz_r = _project_nav_point(w_sim, wx_r, wy_r, gz_r)
        if nav_ok_r:
            road_spots_world.append({"x": px_r, "y": py_r, "z": pz_r, "yaw": float(yaw_d), "desc": desc})
    rt.p6_pickup_road_spots = road_spots_world

    toy_spec = piv_specs["SM_P6_Toyota_AA"]
    toy_piv = toy_spec["turret_pivot_cm"]
    toy_floor = float(toy_spec.get("gunner_floor_z_cm", 45.34))
    toy_bx = toy_spec.get("bed_x_range_cm", [-279.5, -125.5])
    toy_by = toy_spec.get("bed_y_range_cm", [-50.0, 50.0])

    for idx, (rx, ry, yaw_d, desc) in enumerate(pickup_chosen):
        if idx >= len(pools["P6_ToyotaAA"]):
            break
        yaw_j = float(yaw_d) + rng.uniform(-16.0, 16.0)
        wx, wy = rx + sx, ry + sy
        gz = _trace_surface_z(w_sim, wx, wy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx, wy))
        act_t = pools["P6_ToyotaAA"][idx]
        _place_actor(act_t, wx, wy, gz, yaw_j)
        turret_res = _attach_turret("P6_AATurret", wx, wy, gz, yaw_j, toy_piv, 1.0)
        t_act = turret_res[0] if turret_res else None
        p_world = turret_res[1] if turret_res else (wx - math.cos(math.radians(yaw_j)) * 188.5, wy - math.sin(math.radians(yaw_j)) * 188.5, gz + 172.34)
        counts["toyota_aa"] += 1
        pk_entry = _append_placement({
            "kind": "TOYOTA_AA",
            "train_cls": "pickup_aa",
            "surface": "ground",
            "bkey": _nearest_bkey_xy(wx, wy),
            "act": act_t,
            "turret_act": t_act,
            "pivot_local_cm": list(toy_piv),
            "scale": 1.0,
            "gunner_floor_z_cm": toy_floor,
            "bed_x_range_cm": list(toy_bx),
            "bed_y_range_cm": list(toy_by),
            "x": wx,
            "y": wy,
            "z": gz,
            "yaw": yaw_j,
            "desc": desc,
        })

        rad = math.radians(yaw_j)
        cb, sb = math.cos(rad), math.sin(rad)
        gx_u = p_world[0] - cb * 84.0
        gy_u = p_world[1] - sb * 84.0
        lx_u = max(float(toy_bx[0]), min(float(toy_bx[1]), (gx_u - wx) * cb + (gy_u - wy) * sb))
        ly_u = max(float(toy_by[0]), min(float(toy_by[1]), -(gx_u - wx) * sb + (gy_u - wy) * cb))
        gsx = wx + lx_u * cb - ly_u * sb
        gsy = wy + lx_u * sb + ly_u * cb
        _place_soldier_immediate(
            gsx,
            gsy,
            gz + toy_floor,
            yaw_j,
            "ground",
            bkey=pk_entry["bkey"],
            extra={"crew_role": "pickup_gunner", "assigned_aa_id": pk_entry["id"]},
        )

    # 2a) 12x Building AA on ROOFS (gunner marches from Northern Entry)
    baa_spec = piv_specs["SM_P6_Building_AA"]
    baa_piv = baa_spec["turret_pivot_cm"]
    baa_floor = float(baa_spec.get("gunner_floor_z_cm", 0.0))

    for idx, (bk, xb, yb, yaw_d, desc) in enumerate(BUILDING_AA_ROOF_SPOTS):
        if idx >= len(pools["P6_BuildingAA"]):
            break
        res = _resolve_roof_spot(rt, bk, xb, yb, w_sim, ignores, is_landmark=(bk in landmark_keys))
        if not res:
            continue
        wx, wy, rz = res
        yaw_j = float(yaw_d) + rng.uniform(-22.0, 22.0)
        act_ba = pools["P6_BuildingAA"][idx]
        _place_actor(act_ba, wx, wy, rz, yaw_j)
        turret_res = _attach_turret("P6_AATurret", wx, wy, rz, yaw_j, baa_piv, 1.05)
        t_act = turret_res[0] if turret_res else None
        p_world = turret_res[1] if turret_res else (wx, wy, rz + 132.0)
        counts["building_aa"] += 1
        counts["building_aa_roof"] += 1
        aa_entry = _append_placement({
            "kind": "BUILDING_AA",
            "train_cls": "aa_system",
            "surface": "roof",
            "bkey": bk,
            "act": act_ba,
            "turret_act": t_act,
            "pivot_local_cm": list(baa_piv),
            "scale": 1.05,
            "gunner_floor_z_cm": baa_floor,
            "x": wx,
            "y": wy,
            "z": rz,
            "yaw": yaw_j,
            "desc": desc,
        })
        rad = math.radians(yaw_j)
        gsx = p_world[0] - math.cos(rad) * 84.0
        gsy = p_world[1] - math.sin(rad) * 84.0
        gsz = _trace_surface_z(w_sim, gsx, gsy, rz + 180.0, rz - 220.0, ignores, rz)
        aa_crew_targets.append({
            "slot_kind": "aa_crew",
            "surface": "roof",
            "bkey": bk,
            "x": gsx,
            "y": gsy,
            "z": gsz,
            "yaw": yaw_j,
            "mount_id": aa_entry["id"],
            "air_cover": False,
        })

    # 2b) 6x Randomized Building AA on GROUND plazas/courtyards (gunner marches from Northern Entry)
    base_aa_idx = len(BUILDING_AA_ROOF_SPOTS)
    need_g_aa = max(0, len(pools["P6_BuildingAA"]) - base_aa_idx)
    g_aa_cands = list(BUILDING_AA_GROUND_SPOTS) + list(BUILDING_AA_GROUND_EXTRA_SPOTS)
    rng.shuffle(g_aa_cands)
    for idx_g, (rx, ry, yaw_d, desc) in enumerate(g_aa_cands[:need_g_aa]):
        pool_idx = base_aa_idx + idx_g
        if pool_idx >= len(pools["P6_BuildingAA"]):
            break
        yaw_j = float(yaw_d) + rng.uniform(-20.0, 20.0)
        wx, wy = rx + sx, ry + sy
        gz = _trace_surface_z(w_sim, wx, wy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx, wy))
        act_bag = pools["P6_BuildingAA"][pool_idx]
        _place_actor(act_bag, wx, wy, gz, yaw_j)
        turret_res = _attach_turret("P6_AATurret", wx, wy, gz, yaw_j, baa_piv, 1.05)
        t_act = turret_res[0] if turret_res else None
        p_world = turret_res[1] if turret_res else (wx, wy, gz + 132.0)
        counts["building_aa"] += 1
        counts["building_aa_ground"] += 1
        nbk = _nearest_bkey_xy(wx, wy)
        aa_entry = _append_placement({
            "kind": "BUILDING_AA",
            "train_cls": "aa_system",
            "surface": "ground",
            "bkey": nbk,
            "act": act_bag,
            "turret_act": t_act,
            "pivot_local_cm": list(baa_piv),
            "scale": 1.05,
            "gunner_floor_z_cm": baa_floor,
            "x": wx,
            "y": wy,
            "z": gz,
            "yaw": yaw_j,
            "desc": desc,
        })
        rad = math.radians(yaw_j)
        gsx = p_world[0] - math.cos(rad) * 84.0
        gsy = p_world[1] - math.sin(rad) * 84.0
        gsz = _trace_surface_z(w_sim, gsx, gsy, gz + 180.0, gz - 220.0, ignores, gz)
        aa_crew_targets.append({
            "slot_kind": "aa_crew",
            "surface": "ground",
            "bkey": nbk,
            "x": gsx,
            "y": gsy,
            "z": gsz,
            "yaw": yaw_j,
            "mount_id": aa_entry["id"],
            "air_cover": False,
        })

    # 3a) 6x Roof Stugna-P launchers ONLY (untouched in Stage 2; zero dummy soldiers!)
    for idx, (bk, xb, yb, yaw_d, desc) in enumerate(STUGNA_ROOF_SPOTS):
        if idx >= len(pools["P6_StugnaP"]):
            break
        res = _resolve_roof_spot(rt, bk, xb, yb, w_sim, ignores, is_landmark=(bk in landmark_keys))
        if not res:
            continue
        wx, wy, rz = res
        act_sr = pools["P6_StugnaP"][idx]
        _place_actor(act_sr, wx, wy, rz, yaw_d)
        counts["stugna_p"] += 1
        counts["stugna_roof"] += 1
        _append_placement({
            "kind": "STUGNA_P",
            "train_cls": "stugna_p",
            "surface": "roof",
            "bkey": bk,
            "act": act_sr,
            "x": wx,
            "y": wy,
            "z": rz,
            "yaw": yaw_d,
            "desc": desc,
            "passive_atgm": True,
        })

    # 3b) 6x Ground Stugna-P launchers ONLY (untouched in Stage 2; zero dummy soldiers!)
    base_stg_idx = len(STUGNA_ROOF_SPOTS)
    for idx_g, (rx, ry, yaw_d, desc) in enumerate(STUGNA_GROUND_SPOTS):
        pool_idx = base_stg_idx + idx_g
        if pool_idx >= len(pools["P6_StugnaP"]):
            break
        wx, wy = rx + sx, ry + sy
        gz = _trace_surface_z(w_sim, wx, wy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx, wy))
        act_sg = pools["P6_StugnaP"][pool_idx]
        _place_actor(act_sg, wx, wy, gz, yaw_d)
        counts["stugna_p"] += 1
        counts["stugna_ground"] += 1
        _append_placement({
            "kind": "STUGNA_P",
            "train_cls": "stugna_p",
            "surface": "ground",
            "act": act_sg,
            "x": wx,
            "y": wy,
            "z": gz,
            "yaw": yaw_d,
            "desc": desc,
            "passive_atgm": True,
        })

    # 4a) 6x Roof Minigun/Vulcan (gunner marches from Northern Entry)
    vul_spec = piv_specs["SM_P6_Minigun_Vulcan"]
    vul_piv = vul_spec["turret_pivot_cm"]
    vul_floor = float(vul_spec.get("gunner_floor_z_cm", 0.0))

    for idx, (bk, xb, yb, yaw_d, desc) in enumerate(VULCAN_ROOF_SPOTS):
        if idx >= len(pools["P6_Vulcan"]):
            break
        res = _resolve_roof_spot(rt, bk, xb, yb, w_sim, ignores, is_landmark=(bk in landmark_keys))
        if not res:
            continue
        wx, wy, rz = res
        yaw_j = float(yaw_d) + rng.uniform(-22.0, 22.0)
        act_vr = pools["P6_Vulcan"][idx]
        _place_actor(act_vr, wx, wy, rz, yaw_j)
        turret_res = _attach_turret("P6_VulcanTurret", wx, wy, rz, yaw_j, vul_piv, 1.08)
        t_act = turret_res[0] if turret_res else None
        p_world = turret_res[1] if turret_res else (wx, wy, rz + 126.0)
        counts["vulcan"] += 1
        counts["vulcan_roof"] += 1
        vul_entry = _append_placement({
            "kind": "VULCAN",
            "train_cls": "minigun",
            "surface": "roof",
            "bkey": bk,
            "act": act_vr,
            "turret_act": t_act,
            "pivot_local_cm": list(vul_piv),
            "scale": 1.08,
            "gunner_floor_z_cm": vul_floor,
            "x": wx,
            "y": wy,
            "z": rz,
            "yaw": yaw_j,
            "desc": desc,
        })
        rad = math.radians(yaw_j)
        gsx = p_world[0] - math.cos(rad) * 84.0
        gsy = p_world[1] - math.sin(rad) * 84.0
        gsz = _trace_surface_z(w_sim, gsx, gsy, rz + 180.0, rz - 220.0, ignores, rz)
        aa_crew_targets.append({
            "slot_kind": "aa_crew",
            "surface": "roof",
            "bkey": bk,
            "x": gsx,
            "y": gsy,
            "z": gsz,
            "yaw": yaw_j,
            "mount_id": vul_entry["id"],
            "air_cover": False,
        })

    # 4b) 6x Randomized Ground Minigun/Vulcan (gunner marches from Northern Entry)
    base_vul_idx = len(VULCAN_ROOF_SPOTS)
    need_g_vul = max(0, len(pools["P6_Vulcan"]) - base_vul_idx)
    g_vul_cands = list(VULCAN_GROUND_SPOTS) + list(VULCAN_GROUND_EXTRA_SPOTS)
    rng.shuffle(g_vul_cands)
    for idx_g, (rx, ry, yaw_d, desc) in enumerate(g_vul_cands[:need_g_vul]):
        pool_idx = base_vul_idx + idx_g
        if pool_idx >= len(pools["P6_Vulcan"]):
            break
        yaw_j = float(yaw_d) + rng.uniform(-20.0, 20.0)
        wx, wy = rx + sx, ry + sy
        gz = _trace_surface_z(w_sim, wx, wy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx, wy))
        act_vg = pools["P6_Vulcan"][pool_idx]
        _place_actor(act_vg, wx, wy, gz, yaw_j)
        turret_res = _attach_turret("P6_VulcanTurret", wx, wy, gz, yaw_j, vul_piv, 1.08)
        t_act = turret_res[0] if turret_res else None
        p_world = turret_res[1] if turret_res else (wx, wy, gz + 126.0)
        counts["vulcan"] += 1
        counts["vulcan_ground"] += 1
        nbk = _nearest_bkey_xy(wx, wy)
        vul_entry = _append_placement({
            "kind": "VULCAN",
            "train_cls": "minigun",
            "surface": "ground",
            "bkey": nbk,
            "act": act_vg,
            "turret_act": t_act,
            "pivot_local_cm": list(vul_piv),
            "scale": 1.08,
            "gunner_floor_z_cm": vul_floor,
            "x": wx,
            "y": wy,
            "z": gz,
            "yaw": yaw_j,
            "desc": desc,
        })
        rad = math.radians(yaw_j)
        gsx = p_world[0] - math.cos(rad) * 84.0
        gsy = p_world[1] - math.sin(rad) * 84.0
        gsz = _trace_surface_z(w_sim, gsx, gsy, gz + 180.0, gz - 220.0, ignores, gz)
        aa_crew_targets.append({
            "slot_kind": "aa_crew",
            "surface": "ground",
            "bkey": nbk,
            "x": gsx,
            "y": gsy,
            "z": gsz,
            "yaw": yaw_j,
            "mount_id": vul_entry["id"],
            "air_cover": False,
        })

    # 5) Collect Tactical Destination Catalog (Window/Balcony, Roof Lookouts, Ground Patrol/Cover)
    window_slots = []
    win_cands = _candidate_window_and_balcony_slots(rt)
    for bk, is_bal, wx, wy, z_est, wnx, wny, yaw_out in win_cands:
        gz = _trace_surface_z(w_sim, wx, wy, z_est + 95.0, z_est - 75.0, ignores, z_est)
        if abs(gz - z_est) > 85.0:
            continue
        counts["window_los_tested"] += 1
        if not _check_exterior_los(w_sim, wx, wy, gz, wnx, wny, ignores):
            continue
        counts["window_los_passed"] += 1
        window_slots.append({
            "slot_kind": ("balcony" if is_bal else "window"),
            "surface": "window",
            "bkey": bk,
            "x": wx,
            "y": wy,
            "z": gz,
            "nx": float(wnx),
            "ny": float(wny),
            "yaw": float(yaw_out),
            "air_cover": True,
        })

    roof_slots = []
    for bk, xb, yb, yaw_d in list(ROOF_LOOKOUT_SPOTS) + list(ROOF_LOOKOUT_EXTRA_SPOTS):
        res = _resolve_roof_spot(rt, bk, xb, yb, w_sim, ignores, is_landmark=(bk in landmark_keys))
        if res:
            roof_slots.append({
                "slot_kind": "roof_lookout",
                "surface": "roof",
                "bkey": bk,
                "x": float(res[0]),
                "y": float(res[1]),
                "z": float(res[2]),
                "yaw": float(yaw_d) + rng.uniform(-25.0, 25.0),
                "air_cover": False,
            })

    ground_slots = []
    for rx, ry, yaw_d in list(OPEN_PATROL_SPOTS) + list(OPEN_PATROL_EXTRA_SPOTS):
        wx, wy = float(rx) + sx, float(ry) + sy
        gz = _trace_surface_z(w_sim, wx, wy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx, wy))
        nav_ok_g, px_g, py_g, pz_g = _project_nav_point(w_sim, wx, wy, gz)
        if nav_ok_g:
            ground_slots.append({
                "slot_kind": "ground_patrol",
                "surface": "ground",
                "bkey": _nearest_bkey_xy(px_g, py_g),
                "x": px_g,
                "y": py_g,
                "z": pz_g,
                "yaw": float(yaw_d) + rng.uniform(-35.0, 35.0),
                "air_cover": False,
            })

    # 6) Spawn ALL remaining soldiers (64 = 72 - 8 pickup gunners) at Northern P6 Entry with strict 3D deduplication!
    n_marching = max(0, MAX_SOLDIERS_TOTAL - used_soldiers)

    accepted_pts = []
    for ct in aa_crew_targets:
        accepted_pts.append((float(ct["x"]), float(ct["y"]), float(ct["z"])))
    mount_excl_pts = []
    for pl in placements:
        if pl.get("train_cls") != "soldier":
            mount_excl_pts.append((float(pl["x"]), float(pl["y"]), float(pl["z"])))

    def _slot_is_unique(sl):
        x0, y0, z0 = float(sl["x"]), float(sl["y"]), float(sl["z"])
        for ax, ay, az in accepted_pts:
            if abs(az - z0) < 160.0 and math.hypot(ax - x0, ay - y0) < 260.0:
                return False
        for mx0, my0, mz0 in mount_excl_pts:
            if abs(mz0 - z0) < 160.0 and math.hypot(mx0 - x0, my0 - y0) < 220.0:
                return False
        return True

    def _dedupe_slots(cands_in):
        out = []
        for sl in cands_in:
            if _slot_is_unique(sl):
                accepted_pts.append((float(sl["x"]), float(sl["y"]), float(sl["z"])))
                out.append(sl)
        return out

    rng.shuffle(window_slots)
    rng.shuffle(roof_slots)
    rng.shuffle(ground_slots)
    window_slots = _dedupe_slots(window_slots)
    roof_slots = _dedupe_slots(roof_slots)
    ground_slots = _dedupe_slots(ground_slots)

    assigned_targets = []
    # 6a) All 30 static AA/Vulcan mounts receive a dedicated crewman
    assigned_targets.extend(aa_crew_targets)
    # 6b) Fill remaining slots randomly across deduplicated windows, roofs, and ground positions
    flex_pool = []
    wi, ri, gi = 0, 0, 0
    while len(assigned_targets) + len(flex_pool) < n_marching:
        added = False
        if wi < len(window_slots) and len(flex_pool) % 3 == 0:
            flex_pool.append(window_slots[wi])
            wi += 1
            added = True
        elif ri < len(roof_slots) and len(flex_pool) % 3 == 1:
            flex_pool.append(roof_slots[ri])
            ri += 1
            added = True
        elif gi < len(ground_slots):
            flex_pool.append(ground_slots[gi])
            gi += 1
            added = True
        if not added:
            if wi < len(window_slots):
                flex_pool.append(window_slots[wi]); wi += 1; added = True
            elif ri < len(roof_slots):
                flex_pool.append(roof_slots[ri]); ri += 1; added = True
            elif gi < len(ground_slots):
                flex_pool.append(ground_slots[gi]); gi += 1; added = True
        if not added:
            break

    # Guarantee enough unique NavMesh patrol destinations without any modulo wrapping!
    synth_attempt = 0
    seed_pts = list(ground_slots) if ground_slots else list(aa_crew_targets)
    while len(assigned_targets) + len(flex_pool) < n_marching and synth_attempt < 480:
        synth_attempt += 1
        base_s = seed_pts[synth_attempt % max(1, len(seed_pts))] if seed_pts else {"x": -11500.0 + sx, "y": -5200.0 + sy, "z": 10.0 + sz, "yaw": 0.0}
        ang_s = rng.uniform(0.0, 2.0 * math.pi)
        rad_s = rng.uniform(320.0, 1450.0)
        cx = float(base_s["x"]) + math.cos(ang_s) * rad_s
        cy = float(base_s["y"]) + math.sin(ang_s) * rad_s
        cz = _trace_surface_z(w_sim, cx, cy, 420.0 + sz, -240.0 + sz, ignores, float(base_s["z"]))
        nok_s, px_s, py_s, pz_s = _project_nav_point(w_sim, cx, cy, cz)
        if not nok_s:
            continue
        cand_s = {
            "slot_kind": "ground_patrol",
            "surface": "ground",
            "bkey": _nearest_bkey_xy(px_s, py_s),
            "x": px_s,
            "y": py_s,
            "z": pz_s,
            "yaw": rng.uniform(-180.0, 180.0),
            "air_cover": False,
        }
        if _slot_is_unique(cand_s):
            accepted_pts.append((px_s, py_s, pz_s))
            flex_pool.append(cand_s)

    rng.shuffle(flex_pool)
    assigned_targets.extend(flex_pool)

    # Pre-project valid Northern Entry NavMesh staging points
    north_nav_spots = []
    for nrx, nry, nyaw in P6_NORTH_STAGING_SPOTS:
        wx_n, wy_n = float(nrx) + sx, float(nry) + sy
        gz_n = _trace_surface_z(w_sim, wx_n, wy_n, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx_n, wy_n))
        nok, px_n, py_n, pz_n = _project_nav_point(w_sim, wx_n, wy_n, gz_n)
        if nok:
            north_nav_spots.append((px_n, py_n, pz_n, float(nyaw)))
    if not north_nav_spots:
        ex, ey = P6_NORTH_ENTRY_REL[0] + sx, P6_NORTH_ENTRY_REL[1] + sy
        ez = rt._fast_ground_z(ex, ey)
        north_nav_spots.append((ex, ey, ez, -124.0))

    north_placed_xy = []
    idx_m = 0
    while used_soldiers < MAX_SOLDIERS_TOTAL:
        sp_n = north_nav_spots[idx_m % len(north_nav_spots)]
        px_j, py_j, pz_j = sp_n[0], sp_n[1], sp_n[2]
        for try_n in range(28):
            ang_n = try_n * 2.39996 + idx_m * 0.41
            rad_n = 0.0 if try_n == 0 else min(580.0, 195.0 + 36.0 * math.sqrt(float(try_n)))
            jx = sp_n[0] + math.cos(ang_n) * rad_n
            jy = sp_n[1] + math.sin(ang_n) * rad_n
            nok_j, cx_j, cy_j, cz_j = _project_nav_point(w_sim, jx, jy, sp_n[2])
            if not nok_j:
                continue
            if all(math.hypot(cx_j - ox_n, cy_j - oy_n) >= 190.0 for ox_n, oy_n in north_placed_xy):
                px_j, py_j, pz_j = cx_j, cy_j, cz_j
                break
        north_placed_xy.append((px_j, py_j))

        if idx_m < len(assigned_targets):
            tgt_slot = assigned_targets[idx_m]
        else:
            ang_f = idx_m * 2.39996
            rf = 320.0 + (idx_m % 8) * 140.0
            tx_f = px_j + math.cos(ang_f) * rf
            ty_f = py_j + math.sin(ang_f) * rf
            tgt_slot = {
                "slot_kind": "ground_patrol",
                "surface": "ground",
                "bkey": "res_72",
                "x": tx_f,
                "y": ty_f,
                "z": pz_j,
                "yaw": sp_n[3],
                "air_cover": False,
            }
        arr_yaw = math.degrees(math.atan2(float(tgt_slot["y"]) - py_j, float(tgt_slot["x"]) - px_j))
        if math.hypot(float(tgt_slot["x"]) - px_j, float(tgt_slot["y"]) - py_j) < 100.0:
            arr_yaw = sp_n[3]
        _place_soldier_immediate(
            px_j,
            py_j,
            pz_j,
            arr_yaw,
            "ground",
            bkey="res_72",
            extra={
                "target_slot": tgt_slot,
                "north_spawn": True,
                "assigned_aa_id": tgt_slot.get("mount_id", ""),
            },
        )
        idx_m += 1

    rt.p6_tactical_slots = {
        "aa_crew": aa_crew_targets,
        "window": window_slots,
        "roof": roof_slots,
        "ground": ground_slots,
    }
    rt.p6_placements = placements
    try:
        build_p6_cover_points(rt, ignores=ignores)
    except Exception as _cov_exc:
        unreal.log_warning("[PripyatDefense] P6 cover point build failed: {}".format(_cov_exc))
    recompute_p6_counts(rt)
    rt._log(
        f"[Р6 Этап 2] Северный вход: {idx_m} бойцов выдвигаются по Р6 | "
        f"ПВО={counts['building_aa'] + counts['toyota_aa'] + counts['vulcan']} | "
        f"Стугна-П={counts['stugna_p']} (пассив)"
    )
    return rt.p6_counts, placements


def _project_nav_point(w_sim, x, y, z):
    pt = unreal.Vector(float(x), float(y), float(z) + 20.0)
    proj = unreal.NavigationSystemV1.project_point_to_navigation(
        w_sim, pt, None, None, unreal.Vector(150.0, 150.0, 250.0)
    )
    if proj is None:
        proj = unreal.NavigationSystemV1.project_point_to_navigation(
            w_sim, pt, None, None, unreal.Vector(400.0, 400.0, 400.0)
        )
    if proj is not None:
        return True, float(proj.x), float(proj.y), float(proj.z)
    return False, float(x), float(y), float(z)


def build_p6_cover_points(rt, ignores=None):
    """Builds projected NavMesh cover/shelter slots across District P6 (`rt.p6_cover_points`)."""
    w_sim = rt.w_sim
    sx, sy, sz = float(rt.sx), float(rt.sy), float(rt.sz)
    ignores = ignores or []
    all_b = getattr(getattr(rt, "destr_eng", None), "all_coords", None) or {}

    raw_cands = []

    # 1) Window & balcony air-covered slots (keep even if nav_ok=False)
    for item in (getattr(rt, "p6_placements", None) or []):
        knd = item.get("kind", "")
        if knd in ("SOLDIER_WINDOW", "SOLDIER_BALCONY"):
            raw_cands.append({
                "type": ("balcony" if knd == "SOLDIER_BALCONY" else "window"),
                "bkey": str(item.get("bkey", "")),
                "x": float(item["x"]),
                "y": float(item["y"]),
                "z": float(item["z"]),
                "yaw": float(item.get("yaw", 0.0)),
                "air_cover": True,
                "elevated": True,
            })

    # 2) Rooftop parapet slots (keep even if nav_ok=False)
    landmark_keys = {str(r[0]) for r in P6_KEY_LANDMARKS}
    for bk, xb, yb, yaw_d in ROOF_LOOKOUT_SPOTS:
        res = _resolve_roof_spot(rt, bk, xb, yb, w_sim, ignores, is_landmark=(bk in landmark_keys))
        if res:
            raw_cands.append({
                "type": "rooftop_parapet",
                "bkey": str(bk),
                "x": float(res[0]),
                "y": float(res[1]),
                "z": float(res[2]),
                "yaw": float(yaw_d),
                "air_cover": False,
                "elevated": True,
            })

    # 3) Ground vehicle cover behind each Toyota AA pickup
    for idx_v, (rx, ry, yaw_d, _desc) in enumerate(TOYOTA_AA_SPOTS):
        rad = math.radians(float(yaw_d))
        cx = float(rx) + sx - math.cos(rad) * 240.0
        cy = float(ry) + sy - math.sin(rad) * 240.0
        cz = _trace_surface_z(w_sim, cx, cy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(cx, cy))
        raw_cands.append({
            "type": "vehicle_cover",
            "bkey": "toyota_%d" % idx_v,
            "x": cx,
            "y": cy,
            "z": cz,
            "yaw": float(yaw_d),
            "air_cover": False,
            "elevated": False,
        })

    # 4) Ground corners (1.4 m outside footprint) + P9_88 ground doorways/entrances (`air_cover=True`)
    house_keys = [(str(r[1]), True) for r in P6_USER_HOUSES] + [(str(r[0]), True) for r in P6_KEY_LANDMARKS]
    seen_bk = set()
    for bk, _ in house_keys:
        if bk in seen_bk:
            continue
        seen_bk.add(bk)
        bi = all_b.get(bk)
        if not bi:
            continue
        acts = bi.get("actors", [])
        if acts:
            xs_b = [float(a["ue4_loc_cm"][0]) + sx for a in acts if a.get("ue4_loc_cm")]
            ys_b = [float(a["ue4_loc_cm"][1]) + sy for a in acts if a.get("ue4_loc_cm")]
            if xs_b and ys_b:
                pad = 160.0
                x0, x1 = min(xs_b) - pad, max(xs_b) + pad
                y0, y1 = min(ys_b) - pad, max(ys_b) + pad
                for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
                    cz = _trace_surface_z(w_sim, cx, cy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(cx, cy))
                    raw_cands.append({
                        "type": "building_corner",
                        "bkey": bk,
                        "x": cx,
                        "y": cy,
                        "z": cz,
                        "yaw": 0.0,
                        "air_cover": False,
                        "elevated": False,
                    })
        # Ground doorway overhangs on wide P9_88 residential buildings (both wings, front & back)
        if bk in ("res_85", "res_76", "res_70", "res_78", "res_72", "res_81_w", "res_81_e", "res_95"):
            for x_bl, y_bl, nx_b, ny_b in (
                (-21.5, -8.5, 0.0, -1.0),
                (21.5, -8.5, 0.0, -1.0),
                (-21.5, 8.5, 0.0, 1.0),
                (21.5, 8.5, 0.0, 1.0),
            ):
                wx, wy, _wz_g, _nx, _ny, yaw_out = _local_bl_to_world(bi, x_bl, y_bl, nx_b, ny_b, sx, sy, sz)
                cz = _trace_surface_z(w_sim, wx, wy, 420.0 + sz, -240.0 + sz, ignores, rt._fast_ground_z(wx, wy))
                raw_cands.append({
                    "type": "doorway",
                    "bkey": bk,
                    "x": wx,
                    "y": wy,
                    "z": cz,
                    "yaw": float(yaw_out),
                    "air_cover": True,
                    "elevated": False,
                })

    cover_pts = []
    by_type = {}
    for idx_c, c in enumerate(raw_cands):
        nav_ok, px, py, pz = _project_nav_point(w_sim, c["x"], c["y"], c["z"])
        if (not nav_ok) and (not c.get("elevated", False)):
            continue
        pt = {
            "id": "cov_%03d" % len(cover_pts),
            "type": c["type"],
            "bkey": c["bkey"],
            "x": px,
            "y": py,
            "z": pz,
            "yaw": c["yaw"],
            "air_cover": bool(c["air_cover"]),
            "nav_ok": bool(nav_ok),
            "occupied_by": None,
        }
        cover_pts.append(pt)
        by_type[c["type"]] = by_type.get(c["type"], 0) + 1

    rt.p6_cover_points = cover_pts
    # Map every building key -> projected ground doorway/corner NavMesh entries for stairwell climbing/exiting
    bldg_entries = {}
    for cp in cover_pts:
        if (not cp.get("nav_ok")) or (not cp.get("bkey")):
            continue
        if cp.get("type") in ("doorway", "building_corner"):
            bldg_entries.setdefault(cp["bkey"], []).append(cp)
    for bk, lst in bldg_entries.items():
        lst.sort(key=lambda c: (0 if c.get("type") == "doorway" else 1, c["id"]))
    rt.p6_bldg_entries = bldg_entries

    msg = "P6_COVER_POINTS=%d (%s)" % (len(cover_pts), ", ".join("%s=%d" % (k, v) for k, v in sorted(by_type.items())))
    print(msg)
    if hasattr(rt, "_log"):
        rt._log("[Р6 Укрытия] " + msg)
    return cover_pts


def populate_p6_sandbox(rt):
    """Entry point called by PripyatDefenseRuntime.reset_match() in sandbox_p6_mode."""
    all_sim_actors = list(unreal.GameplayStatics.get_all_actors_of_class(rt.w_sim, unreal.Actor))
    return setup_p6_sandbox_in_sim(rt, all_sim_actors)
