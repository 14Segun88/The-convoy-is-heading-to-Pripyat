# -*- coding: utf-8 -*-
"""
S.T.A.L.K.E.R.-Style Autonomous `A-Life` Garrison AI (`pripyat_alife.py`):
Controls autonomous defender bots stationed inside Pripyat apartment windows (floors 2-4),
on 5/9-story rooftops, and inside deep concrete interiors:
  - Outward-facing rooftop parapets & exterior apartment window slots (`compute_tactical_slot`)
  - Dynamic ducking into `DEEP_COVER` under heavy fire (forcing enemy Recon -> Artillery escalation!)
  - Lateral window/parapet patrol shifts between slots
  - Physical street relocation (`RELOCATING` at 520 cm/s around buildings) when artillery is incoming
    or structural integrity drops < 35%
  - Morning supply reinforcement squads marching from Cafe Pripyat HQ to empty frontline buildings.
"""

from __future__ import annotations

import math
from typing import Tuple

import unreal

from defense_config import PIER_FORT_XY, REAL_ASSET_SPECS, UNIT_DEFS

ALIFE_CALLSIGNS = [
    "«Зона-1»", "«Зона-2»", "«Зона-3»", "«Зона-4»",
    "«Зона-5»", "«Зона-6»", "«Зона-7»", "«Зона-8»",
    "«Зона-9»", "«Зона-10»",
]


class PripyatALifeManager:
    """Autonomous S.T.A.L.K.E.R. A-Life garrison & street-relocation AI."""

    def __init__(self, rt):
        self.rt = rt
        self.rng = rt.rng
        self._callsign_idx = 0

    def _next_callsign(self) -> str:
        cs = ALIFE_CALLSIGNS[self._callsign_idx % len(ALIFE_CALLSIGNS)]
        self._callsign_idx += 1
        return cs

    def _is_intact(self, bk: str) -> bool:
        if bk not in self.rt.destr_eng.all_coords:
            return False
        nw = int(self.rt.destr_eng.all_coords[bk].get("num_wings", 1))
        return len(self.rt.destr_eng.bldg_state[bk]["collapsed_wings"]) < nw

    def compute_tactical_slot(
        self,
        bkey: str,
        z_mode: str,
        slot_idx: int = 0,
        cover_mode: str = "WINDOW",
    ) -> Tuple[float, float, float, float]:
        """Compute `(wx, wy, wz, out_yaw)` on outward rooftop parapet, window bay, or deep cover."""
        bi = self.rt.destr_eng.all_coords[bkey]
        bcx, bcy, bgz = bi["building_center_ue4_cm"]
        bcx_w = bcx + self.rt.sx
        bcy_w = bcy + self.rt.sy
        out_yaw = self.rt._outward_yaw(bcx_w, bcy_w)

        if z_mode == "ground" and bkey == "kafe_pripyat":
            ux = PIER_FORT_XY[0] + self.rt.sx
            uy = PIER_FORT_XY[1] + self.rt.sy
            uz = self.rt._fast_ground_z(ux, uy)
            return (ux, uy, uz, self.rt._outward_yaw(ux, uy))

        box = self.rt.bldg_boxes.get(bkey)
        lat_off = ((int(slot_idx) % 3) - 1) * 440.0
        ox, oy = math.cos(math.radians(out_yaw)), math.sin(math.radians(out_yaw))
        lx, ly = -oy, ox

        if z_mode == "room" and cover_mode == "DEEP_COVER":
            ux = bcx_w + lx * (lat_off * 0.45)
            uy = bcy_w + ly * (lat_off * 0.45)
            uz = bgz + self.rt.sz + 450.0
            return (ux, uy, uz, out_yaw)

        if box:
            x0, x1, y0, y1 = box
            # bldg_boxes includes +320 cm padding; shrink inside outward face to stand on roof edge / window bay
            inward = 430.0 if z_mode == "room" else (460.0 if z_mode == "roof" else 160.0)
            cx0 = min(bcx_w, x0 + inward)
            cx1 = max(bcx_w, x1 - inward)
            cy0 = min(bcy_w, y0 + inward)
            cy1 = max(bcy_w, y1 - inward)
            if abs(ox) >= abs(oy):
                ux = cx1 if ox > 0 else cx0
                uy = max(cy0, min(cy1, bcy_w + lat_off))
            else:
                uy = cy1 if oy > 0 else cy0
                ux = max(cx0, min(cx1, bcx_w + lat_off))
        else:
            ux = bcx_w + ox * 420.0 + lx * lat_off
            uy = bcy_w + oy * 420.0 + ly * lat_off

        if z_mode == "roof":
            uz = self.rt.bldg_roof_z[bkey] + self.rt.sz
        elif z_mode == "room":
            floor_idx = int(slot_idx) % 3  # floors 2, 3, 4
            uz = bgz + self.rt.sz + 420.0 + 310.0 * floor_idx
        else:
            uz = self.rt._fast_ground_z(ux, uy)
        return (ux, uy, uz, out_yaw)

    def _apply_defender_transform(self, d: dict, ux: float, uy: float, uz: float, yaw: float) -> None:
        d["x"], d["y"], d["z"], d["yaw"] = ux, uy, uz, yaw
        if d.get("act"):
            d["act"].set_actor_location_and_rotation(
                unreal.Vector(ux, uy, uz), unreal.Rotator(0.0, 0.0, yaw), False, True
            )
        fx, fy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        px, py = -fy, fx
        s_yaw = yaw + REAL_ASSET_SPECS["SOLDIER_TACTICAL"]["yaw_offset_deg"]
        soldiers = d.get("soldiers", [])
        for idx, sa in enumerate(soldiers):
            s_off = -1.0 if idx == 0 else 1.0
            sx_s = ux - fx * 75.0 + px * (s_off * 125.0)
            sy_s = uy - fy * 75.0 + py * (s_off * 125.0)
            self.rt._show(sa)
            sa.set_actor_location_and_rotation(
                unreal.Vector(sx_s, sy_s, uz), unreal.Rotator(0.0, 0.0, s_yaw), False, True
            )
        if d.get("ew_act"):
            bi = self.rt.destr_eng.all_coords.get(d["bkey"], {})
            bgz = bi.get("building_center_ue4_cm", [0.0, 0.0, 0.0])[2] if bi else 0.0
            self.rt._show(d["ew_act"])
            d["ew_act"].set_actor_location(unreal.Vector(ux, uy, bgz + self.rt.sz + 30.0), False, True)

    def populate_initial_garrison(self) -> None:
        """Stations autonomous A-Life squads across Pripyat rooftops, window bays, and HQ."""
        self._callsign_idx = 0
        # 7 initial tactical posts: rooftops + outer apartment windows + 1 deep interior cover squad
        garrison_plan = [
            ("res_29", "AA_ROOF", "ROOF"),
            ("res_12", "AA_ROOF", "ROOF"),
            ("res_42", "EW_JAMMER", "ROOF"),
            ("res_75", "INFANTRY", "WINDOW"),
            ("res_26", "INFANTRY", "WINDOW"),
            ("res_76", "INFANTRY", "DEEP_COVER"),
            ("kafe_pripyat", "AT_PIER", "GROUND"),
        ]
        for bk, role, cov in garrison_plan:
            if self._is_intact(bk):
                self.rt.deploy_defender(
                    bk, role, free=True, is_alife=True, callsign=self._next_callsign(), cover_mode=cov
                )

    def on_morning_supply(self, day: int) -> None:
        """Resupply heals defenders and dispatches new A-Life reinforcements out from Cafe Pripyat."""
        for d in self.rt.defenders:
            d["hp"] = min(d["max_hp"], d["hp"] + 0.35 * d["max_hp"])

        active_alife = sum(1 for d in self.rt.defenders if d.get("is_alife"))
        need = min(2, max(0, 8 - active_alife))
        if need <= 0:
            return

        occupied = {d["bkey"] for d in self.rt.defenders}
        preferred = ["res_62", "res_63", "res_75", "res_26", "res_45", "res_48", "res_14", "res_20"]
        cands = [bk for bk in preferred if self._is_intact(bk) and bk not in occupied]
        if not cands:
            cands = [bk for bk in self.rt.destr_eng.all_coords if self._is_intact(bk) and bk not in occupied and bk != "kafe_pripyat"]

        for i in range(min(need, len(cands))):
            dest_bk = cands[i]
            role = "AA_ROOF" if (day + i) % 2 == 0 else "INFANTRY"
            if self.rt.deploy_defender(
                dest_bk, role, free=True, is_alife=True, callsign=self._next_callsign(), cover_mode=("ROOF" if role == "AA_ROOF" else "WINDOW")
            ):
                d_new = self.rt.defenders[-1]
                # Start physically in Cafe Pripyat courtyard and march down the street to dest_bk!
                sx_q = 25600.0 + self.rt.sx + i * 260.0
                sy_q = -24600.0 + self.rt.sy + i * 180.0
                sz_q = self.rt._fast_ground_z(sx_q, sy_q)
                d_new["alife_state"] = "RELOCATING"
                d_new["reloc_dest_bkey"] = dest_bk
                d_new["bkey"] = "kafe_pripyat"
                d_new["x"], d_new["y"], d_new["z"] = sx_q, sy_q, sz_q
                if d_new.get("act"):
                    self.rt._hide(d_new["act"])
                if d_new.get("ew_act"):
                    self.rt._hide(d_new["ew_act"])
                self._apply_defender_transform(d_new, sx_q, sy_q, sz_q, 140.0)
                self.rt._log(f"[A-Life] Подкрепление {d_new['callsign']} выдвинулось к {dest_bk}!")

    def _pick_relocation_building(self, exclude_bkey: str) -> str:
        ex_c = self.rt.destr_eng.all_coords.get(exclude_bkey, {}).get("building_center_ue4_cm", (0.0, 0.0, 0.0))
        def_counts = {}
        for d in self.rt.defenders:
            def_counts[d["bkey"]] = def_counts.get(d["bkey"], 0) + 1
        cands = [
            bk for bk in self.rt.destr_eng.all_coords
            if bk != exclude_bkey and bk != "kafe_pripyat" and self._is_intact(bk) and def_counts.get(bk, 0) < 2
        ]
        if not cands:
            cands = [bk for bk in self.rt.destr_eng.all_coords if bk != exclude_bkey and self._is_intact(bk)]
        if not cands:
            return "kafe_pripyat"
        return min(
            cands,
            key=lambda bk: math.hypot(
                self.rt.destr_eng.all_coords[bk]["building_center_ue4_cm"][0] - ex_c[0],
                self.rt.destr_eng.all_coords[bk]["building_center_ue4_cm"][1] - ex_c[1],
            ),
        )

    def trigger_evacuation(self, bkey: str, reason_ru: str = "угроза обстрела") -> int:
        """Orders A-Life defenders on `bkey` (except Cafe HQ pier crew) to run across the street to safety."""
        if not bkey or bkey == "kafe_pripyat":
            return 0
        moved = 0
        for d in self.rt.defenders:
            if not d.get("is_alife"):
                continue
            if d["bkey"] != bkey or d.get("alife_state") == "RELOCATING":
                continue
            dest_bk = self._pick_relocation_building(bkey)
            if not dest_bk or dest_bk == bkey:
                continue
            d["alife_state"] = "RELOCATING"
            d["reloc_dest_bkey"] = dest_bk
            d["z"] = self.rt._fast_ground_z(d["x"], d["y"])
            if d.get("act"):
                self.rt._hide(d["act"])
            if d.get("ew_act"):
                self.rt._hide(d["ew_act"])
            moved += 1
            self.rt._log(f"[A-Life] {d.get('callsign', d['id'])} уходит из {bkey} ({reason_ru}) -> {dest_bk}!")
        return moved

    def _step_street_run(self, d: dict, tx: float, ty: float, step: float) -> Tuple[float, float]:
        dx, dy = tx - d["x"], ty - d["y"]
        dlen = max(1.0, math.hypot(dx, dy))
        ux, uy = dx / dlen, dy / dlen
        nx = d["x"] + ux * min(dlen, step)
        ny = d["y"] + uy * min(dlen, step)

        dest_bk = d.get("reloc_dest_bkey", "")
        for bk_b, (x0, x1, y0, y1) in self.rt.bldg_boxes.items():
            if bk_b == dest_bk:
                continue
            if x0 < nx < x1 and y0 < ny < y1:
                dl, dr, dt_b, db = nx - x0, x1 - nx, ny - y0, y1 - ny
                m = min(dl, dr, dt_b, db)
                if m == dl:
                    nx = x0 - 45.0
                    ny += (1.0 if ty >= d["y"] else -1.0) * 0.85 * step
                elif m == dr:
                    nx = x1 + 45.0
                    ny += (1.0 if ty >= d["y"] else -1.0) * 0.85 * step
                elif m == dt_b:
                    ny = y0 - 45.0
                    nx += (1.0 if tx >= d["x"] else -1.0) * 0.85 * step
                else:
                    ny = y1 + 45.0
                    nx += (1.0 if tx >= d["x"] else -1.0) * 0.85 * step

        if ny < -19000.0 + self.rt.sy:
            nx = min(nx, 33300.0 + self.rt.sx)
        nz = self.rt._fast_ground_z(nx, ny)
        yaw = math.degrees(math.atan2(ny - d["y"], nx - d["x"])) if math.hypot(nx - d["x"], ny - d["y"]) > 1.0 else d["yaw"]
        self._apply_defender_transform(d, nx, ny, nz, yaw)
        return nx, ny

    def tick(self, dt: float) -> None:
        # 1) Evacuate buildings about to be shelled by artillery OR heavily damaged
        for ar in self.rt.pending_artillery:
            if 0.8 < ar["delay"] < 3.4:
                self.trigger_evacuation(ar["bkey"], "предупреждение об артобстреле")

        for bk in list({d["bkey"] for d in self.rt.defenders if d.get("is_alife") and d["bkey"] != "kafe_pripyat"}):
            nw = int(self.rt.destr_eng.all_coords.get(bk, {}).get("num_wings", 1))
            intact_w = [w for w in range(1, nw + 1) if w not in self.rt.destr_eng.bldg_state[bk]["collapsed_wings"]]
            if intact_w and min(self.rt.bldg_wing_hp.get((bk, w), 320.0) for w in intact_w) < 110.0:
                self.trigger_evacuation(bk, "дом рушится")

        # 2) Update autonomous A-Life bots
        for d in self.rt.defenders:
            if not d.get("is_alife"):
                continue

            state = d.get("alife_state", "HOLDING")
            if state == "RELOCATING":
                dest_bk = d.get("reloc_dest_bkey", "kafe_pripyat")
                if not self._is_intact(dest_bk):
                    dest_bk = self._pick_relocation_building(d["bkey"])
                    d["reloc_dest_bkey"] = dest_bk
                if dest_bk in self.rt.bldg_boxes:
                    bcx, bcy, _ = self.rt.destr_eng.all_coords[dest_bk]["building_center_ue4_cm"]
                    tx, ty = self.rt._clamp_point_to_box_surface(bcx + self.rt.sx, bcy + self.rt.sy, dest_bk)
                    self._step_street_run(d, tx, ty, 520.0 * dt)
                    if self.rt._dist_to_box_2d(d["x"], d["y"], dest_bk) <= 260.0:
                        d["bkey"] = dest_bk
                        d["alife_state"] = "HOLDING"
                        d["permanent_deep_cover"] = False
                        z_mode = UNIT_DEFS[d["role"]]["z_mode"]
                        cov = "ROOF" if z_mode == "roof" else ("WINDOW" if z_mode == "room" else "GROUND")
                        d["cover_mode"] = cov
                        ux, uy, uz, yaw = self.compute_tactical_slot(dest_bk, z_mode, d.get("slot_idx", 0), cov)
                        if d.get("act"):
                            self.rt._show(d["act"])
                        self._apply_defender_transform(d, ux, uy, uz, yaw)
                        self.rt._log(f"[A-Life] {d.get('callsign', d['id'])} занял позицию в {dest_bk}!")
                continue

            z_mode = UNIT_DEFS[d["role"]]["z_mode"]
            if state == "DEEP_COVER":
                if not d.get("permanent_deep_cover", False):
                    d["cover_timer"] = d.get("cover_timer", 0.0) - dt
                    if d["cover_timer"] <= 0.0:
                        d["alife_state"] = "HOLDING"
                        d["cover_mode"] = "WINDOW" if z_mode == "room" else "ROOF"
                        ux, uy, uz, yaw = self.compute_tactical_slot(d["bkey"], z_mode, d.get("slot_idx", 0), d["cover_mode"])
                        self._apply_defender_transform(d, ux, uy, uz, yaw)
                continue

            # Duck into deep cover under heavy structural/health damage (indoor squads)
            if z_mode == "room" and d.get("cover_mode") == "WINDOW" and d["hp"] < 0.62 * d["max_hp"] and d.get("cover_cd", 0.0) <= 0.0:
                d["alife_state"] = "DEEP_COVER"
                d["cover_mode"] = "DEEP_COVER"
                d["cover_timer"] = 10.0
                d["cover_cd"] = 18.0
                ux, uy, uz, yaw = self.compute_tactical_slot(d["bkey"], z_mode, d.get("slot_idx", 0), "DEEP_COVER")
                self._apply_defender_transform(d, ux, uy, uz, yaw)
                continue

            if d.get("cover_cd", 0.0) > 0.0:
                d["cover_cd"] = max(0.0, d["cover_cd"] - dt)

            # Periodic lateral patrol shift between window bays / roof parapets
            d["patrol_t"] = d.get("patrol_t", self.rng.uniform(14.0, 22.0)) - dt
            if d["patrol_t"] <= 0.0 and d["bkey"] != "kafe_pripyat":
                d["patrol_t"] = self.rng.uniform(16.0, 24.0)
                if z_mode in ("roof", "room"):
                    d["slot_idx"] = (d.get("slot_idx", 0) + 1) % 3
                    ux, uy, uz, yaw = self.compute_tactical_slot(d["bkey"], z_mode, d["slot_idx"], d.get("cover_mode", "WINDOW"))
                    self._apply_defender_transform(d, ux, uy, uz, yaw)
