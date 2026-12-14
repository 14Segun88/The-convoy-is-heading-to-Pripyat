# -*- coding: utf-8 -*-
r"""
100 SIMULTANEOUS DESTRUCTIONS SHOWCASE (`mass_100_simultaneous_strike.bat`):
Triggers 100 synchronized drone & artillery strikes across ALL 48 Destructible Pripyat Buildings
(81 full building/wing collapses + 19 apartment/balcony FPV drone hits = 100 simultaneous strikes!)
on the Native 60-Hz Engine (`0.00 ms` PhysX, Early-Z `DitherTemporalAA` rising wind-advected smoke
that climbs 220m+ into the sky, drifts North-East across the river off the edge of the map, and disperses!).
"""

from __future__ import annotations

import time
import strike_pripyat_building as spb


MASS_100_CODE = r"""
import math, random, unreal

# Frame an elevated panoramic overlook over Central Pripyat if camera is near ground/street level
_cam_l, _cam_r = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
if (_cam_l.z - _PRI_ENG.sz) < 6500.0:
    _pan_loc = unreal.Vector(-25500.0 + _PRI_ENG.sx, 31000.0 + _PRI_ENG.sy, 14500.0 + _PRI_ENG.sz)
    _aim_x, _aim_y, _aim_z = 1500.0 + _PRI_ENG.sx, -3500.0 + _PRI_ENG.sy, 800.0 + _PRI_ENG.sz
    _dx, _dy, _dz = _aim_x - _pan_loc.x, _aim_y - _pan_loc.y, _aim_z - _pan_loc.z
    _pan_rot = unreal.Rotator(0.0, math.degrees(math.atan2(_dz, math.hypot(_dx, _dy))), math.degrees(math.atan2(_dy, _dx)))
    unreal.EditorLevelLibrary.set_level_viewport_camera_info(_pan_loc, _pan_rot)

unreal.SystemLibrary.print_string(
    _PRI_ENG.w_sim,
    "МАССИРОВАННЫЙ УДАР: 100 ОДНОВРЕМЕННЫХ ВЗРЫВОВ И ОБРУШЕНИЙ (дым уходит по ветру за край карты!)",
    True, False, unreal.LinearColor(1.0, 0.45, 0.15, 1.0), 14.0
)

rng_m = random.Random(100)
strike_count = 0

# 1) First 19 FPV Drone Apartment/Facade Breaches (arriving over 0.0..0.45s)
res_keys = [k for k, v in _PRI_ENG.all_coords.items() if v.get("is_residential")]
for k_d in res_keys[:19]:
    _PRI_ENG.enqueue_strike(k_d, mode="drone", req_wing=1, delay_s=rng_m.uniform(0.0, 0.35), auto_reset_done=False)
    strike_count += 1

# 2) All 81 Building Wings across ALL 48 Destructible Pripyat Buildings collapsing simultaneously (arriving over 0.05..0.95s)!
for bk, bi in _PRI_ENG.all_coords.items():
    nw = int(bi.get("num_wings", 1))
    for wn in range(1, nw + 1):
        # Single high-velocity heavy shell per wing so 81 wings + 19 drones = EXACTLY 100 simultaneous munitions!
        wc = bi["wings"][str(wn)]["wing_center_ue4_cm"]
        wcx, wcy, wgz = wc[0] + _PRI_ENG.sx, wc[1] + _PRI_ENG.sy, wc[2] + _PRI_ENG.sz
        grp = _PRI_ENG.bldg_wing_actors.get((bk, wn), {"facades": [], "cores": []})
        top_z = max((r["ue4_loc_cm"][2] + _PRI_ENG.sz for _, r in grp["cores"]), default=(wgz + 1200.0))
        aud_pair = _PRI_ENG.snd_col_map.get(bi.get("audio_profile", "shop"), _PRI_ENG.snd_col_map["shop"])
        mun = _PRI_ENG._alloc(_PRI_ENG.pool_mun, "c_mun")
        s_pt = (wcx - 1800.0 + rng_m.uniform(-600, 600), wcy + 1600.0 + rng_m.uniform(-600, 600), top_z + 6500.0)
        e_pt = (wcx, wcy, wgz + 550.0)
        _PRI_ENG.active_munitions.append({
            "act": mun, "delay": rng_m.uniform(0.04, 0.88), "t": 0.0, "dur": 0.68, "is_drone": False,
            "s": s_pt, "e": e_pt, "wgz": wgz,
            "bkey": bk, "wing": wn, "breach_list": [],
            "collapse_after": True, "aud_pair": aud_pair,
        })
        strike_count += 1

print(f"MASS_100_SIMULTANEOUS_LAUNCHED={strike_count}")
"""


def run_mass_100() -> None:
    print("[ПОДГОТОВКА] Сброс всех 48 зданий Припяти перед залпом из 100 одновременных ударов...", flush=True)
    spb.run_reset()
    time.sleep(0.5)

    remote = spb._open_remote()
    try:
        spb.ensure_60hz_engine_ready(remote)
        p_m = spb.SCRIPTS_TMP / "_p60_mass100.py"
        p_m.write_text(MASS_100_CODE, encoding="utf-8")
        res = remote.run_command(
            f"with open('{p_m.as_posix()}', encoding='utf-8-sig') as _f: exec(_f.read())",
            unattended=True,
            exec_mode=spb.ue_remote.MODE_EXEC_FILE,
            raise_on_failure=False,
        )
        for o in res.get("output", []):
            print(o.get("output", "").strip(), flush=True)
        print("Залп из 100 одновременных ударов запущен на нативном 60-Гц движке! Наблюдайте `stat fps` и унос дыма за край карты!", flush=True)
    finally:
        remote.stop()


if __name__ == "__main__":
    run_mass_100()
