# -*- coding: utf-8 -*-
"""
Local Arch Breach System (`ArchBreachSystem`) — BF:BC-style localized wall cutout:
- Swaps hit StaticMeshComponent materials on demand to runtime MIDs of masked
  breach masters (`M_Master_Pri_Opaque_PBR_Breach`), cutting up to 8 jagged
  vertical-arch holes in world space via parameters `Hole0..Hole7`.
- Places a pooled jagged concrete + rebar arch rim (`SM_Breach_ArchRim`) + dust puffs.
- Provides `passable(x, y, z)` so player movement, bullets, and GP-25 ignore breached holes.
"""

from __future__ import annotations

import math
import unreal

BREACH_MASTER_PATHS = {
    "M_Master_Pri_Opaque_PBR": "/Game/Pripyat2009/Materials/Breach/M_Master_Pri_Opaque_PBR_Breach",
    "M_Master_Pri_Masked_PBR": "/Game/Pripyat2009/Materials/Breach/M_Master_Pri_Masked_PBR_Breach",
}


class ArchBreachSystem:
    """Localized material-masked arch breaches & 122mm artillery building craters."""

    def __init__(self, rt):
        self.rt = rt
        self.w_sim = rt.w_sim
        self.rim_pool = []
        self.bldg_crater_pool = []
        self.bldg_comp_bounds = []
        skip_tags = {"DefPool", "DefFPS", "P6Sandbox", "VFX60Pool", "LMChunk", "SDChunk", "DBChunk"}
        skip_prefixes = ("Pripyat_City_S", "Pripyat_Trees_", "Pripyat_Grass_", "Def_", "VFX60_", "_Tmp", "Sky")

        for a in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.Actor):
            if not a:
                continue
            ts = {str(t) for t in a.tags}
            if "Def_BreachRim" in ts:
                self.rim_pool.append(a)
            elif "Def_BldgCrater" in ts:
                self.bldg_crater_pool.append(a)
            elif isinstance(a, unreal.StaticMeshActor) and (not (ts & skip_tags)):
                nm = a.get_name()
                if not nm.startswith(skip_prefixes):
                    smc = a.static_mesh_component
                    if smc:
                        org, ext = a.get_actor_bounds(False)
                        self.bldg_comp_bounds.append((
                            smc,
                            float(org.x), float(org.y), float(org.z),
                            float(ext.x), float(ext.y), float(ext.z),
                        ))
        self.bldg_crater_pool.sort(key=lambda x: x.get_actor_label())
        self.rim_cursor = 0
        self.bldg_crater_cursor = 0

        self.res_bldg_comps = {}
        destr = getattr(rt, "destr_eng", None)
        if destr and getattr(destr, "bldg_wing_actors", None):
            all_c = getattr(destr, "all_coords", {}) or {}
            for (bkey, _wn), grp in destr.bldg_wing_actors.items():
                bi = all_c.get(bkey, {})
                if not bi.get("is_residential"):
                    continue
                bucket_list = self.res_bldg_comps.setdefault(bkey, [])
                for act, rec in (grp.get("facades", []) + grp.get("cores", [])):
                    if not act:
                        continue
                    smc = getattr(act, "static_mesh_component", None)
                    if not smc:
                        continue
                    org, ext = act.get_actor_bounds(False)
                    bucket_list.append((
                        smc,
                        float(org.x), float(org.y), float(org.z),
                        float(ext.x), float(ext.y), float(ext.z),
                        str(rec.get("tier", "facade")),
                    ))

        self.breach_masters = {}
        for root_nm, mpath in BREACH_MASTER_PATHS.items():
            mat = unreal.load_asset(mpath)
            if mat:
                self.breach_masters[root_nm] = mat

        self.comp_state = {}
        self.breaches = []
        self.apt_boxes = []
        self.breached_six_apt_cells = {}
        self.breached_drone_cells = {}
        self._prewarmed_bkeys = set()

    @staticmethod
    def _is_comp_valid(comp) -> bool:
        if comp is None:
            return False
        try:
            if not isinstance(comp, unreal.StaticMeshComponent):
                return False
            if hasattr(comp, "is_valid") and (not comp.is_valid()):
                return False
            if unreal is not None and (not unreal.SystemLibrary.is_valid(comp)):
                return False
            return True
        except Exception:
            return False

    def prewarm_next_p6_building(self) -> bool:
        """Creates breach MIDs for at most 1 un-warmed P6 residential building per frame."""
        for bk, comps in self.res_bldg_comps.items():
            if bk in self._prewarmed_bkeys:
                continue
            self._prewarmed_bkeys.add(bk)
            for rec in comps:
                smc = rec[0] if rec else None
                if self._is_comp_valid(smc):
                    self._ensure_comp_state(smc)
            return True
        return False

    @staticmethod
    def _root_master(mat):
        seen = set()
        cur = mat
        while cur and cur not in seen:
            seen.add(cur)
            if isinstance(cur, unreal.Material):
                return cur
            cur = cur.get_editor_property("parent") if isinstance(cur, unreal.MaterialInstance) else None
        return None

    @staticmethod
    def _is_balcony_hit(actor, comp) -> bool:
        lbl = actor.get_actor_label().lower() if actor else ""
        sm_nm = ""
        if comp and isinstance(comp, unreal.StaticMeshComponent) and comp.static_mesh:
            sm_nm = comp.static_mesh.get_name().lower()
        return any(k in lbl or k in sm_nm for k in ("balk", "balcon", "loggia"))

    def _resolve_wall_target(self, hit_tuple, ray_dir):
        hp = hit_tuple[5]
        hn = hit_tuple[7]
        ha = hit_tuple[9]
        hc = hit_tuple[10]
        if not hp or not hn or not hc:
            return None

        dx, dy, dz = float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])
        dlen = max(1e-5, math.sqrt(dx * dx + dy * dy + dz * dz))
        dx, dy, dz = dx / dlen, dy / dlen, dz / dlen

        is_balk = self._is_balcony_hit(ha, hc)
        if is_balk or abs(float(hn.z)) > 0.6:
            ignores = [ha] if (is_balk and ha) else []
            cur_p = unreal.Vector(float(hp.x), float(hp.y), float(hp.z))
            rem = 350.0
            for _ in range(3):
                if rem <= 20.0:
                    break
                st = unreal.Vector(cur_p.x + dx * 15.0, cur_p.y + dy * 15.0, cur_p.z + dz * 15.0)
                en = unreal.Vector(cur_p.x + dx * rem, cur_p.y + dy * rem, cur_p.z + dz * rem)
                h2 = unreal.SystemLibrary.line_trace_single(
                    self.w_sim, st, en, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False, ignores, unreal.DrawDebugTrace.NONE, True,
                )
                if not h2:
                    break
                t2 = h2.to_tuple()
                p2, n2, a2, c2 = t2[5], t2[7], t2[9], t2[10]
                step_d = math.sqrt((p2.x - cur_p.x) ** 2 + (p2.y - cur_p.y) ** 2 + (p2.z - cur_p.z) ** 2)
                if abs(float(n2.z)) < 0.5 and not self._is_balcony_hit(a2, c2):
                    return (c2, a2, p2, n2)
                if a2 and self._is_balcony_hit(a2, c2) and a2 not in ignores:
                    ignores.append(a2)
                cur_p = p2
                rem -= max(15.0, step_d)
            if abs(float(hn.z)) > 0.6:
                return None
            return (hc, ha, hp, hn)

        # Same-mesh balcony parapet check: probe deeper behind front impact along ray
        st_d = unreal.Vector(hp.x + dx * 15.0, hp.y + dy * 15.0, hp.z + dz * 15.0)
        en_d = unreal.Vector(hp.x + dx * 180.0, hp.y + dy * 180.0, hp.z + dz * 180.0)
        h_deep = unreal.SystemLibrary.line_trace_single(
            self.w_sim, st_d, en_d, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False, [], unreal.DrawDebugTrace.NONE, True,
        )
        if h_deep:
            td = h_deep.to_tuple()
            pd, nd, ad, cd = td[5], td[7], td[9], td[10]
            dist_d = math.sqrt((pd.x - hp.x) ** 2 + (pd.y - hp.y) ** 2 + (pd.z - hp.z) ** 2)
            dot_n = float(nd.x) * float(hn.x) + float(nd.y) * float(hn.y) + float(nd.z) * float(hn.z)
            if 60.0 <= dist_d <= 180.0 and dot_n > 0.7 and abs(float(nd.z)) < 0.5:
                return (cd, ad, pd, nd)

        return (hc, ha, hp, hn)

    def _ensure_comp_state(self, comp):
        if not self._is_comp_valid(comp):
            return None
        cid = id(comp)
        if cid not in self.comp_state:
            try:
                orig_mats = [comp.get_material(i) for i in range(comp.get_num_materials())]
            except Exception:
                return None
            mids = []
            for i, orig in enumerate(orig_mats):
                rm = self._root_master(orig)
                rm_nm = rm.get_name() if rm else ""
                bmat = self.breach_masters.get(rm_nm)
                if not bmat:
                    continue
                try:
                    mid = comp.create_dynamic_material_instance(i, bmat)
                    if not mid:
                        continue
                    if isinstance(orig, unreal.MaterialInstance):
                        mid.copy_parameter_overrides(orig)
                    mids.append(mid)
                except Exception:
                    continue
            self.comp_state[cid] = {
                "comp": comp,
                "orig_mats": orig_mats,
                "mids": mids,
                "holes": [],
                "next_slot": 0,
                "apt_slot": 0,
            }
        st = self.comp_state[cid]
        return st if st["mids"] else None

    def _apply_hole_to_comp(self, comp, col: unreal.LinearColor) -> bool:
        st = self._ensure_comp_state(comp)
        if not st:
            return False

        slot = st["next_slot"] % 8
        st["next_slot"] += 1
        if len(st["holes"]) < 8:
            st["holes"].append(col)
        else:
            st["holes"][slot] = col

        pname = unreal.Name(f"Hole{slot}")
        for mid in st["mids"]:
            try:
                mid.set_vector_parameter_value(pname, col)
            except Exception:
                pass
        return True

    def _apply_apt_box_to_comp(self, comp, cx: float, cy: float, cz: float, yaw_rad: float, hx: float, hy: float, hz: float) -> bool:
        st = self._ensure_comp_state(comp)
        if not st:
            return False
        slot = st["apt_slot"] % 8
        st["apt_slot"] += 1
        p_pos = unreal.Name(f"AptPos{slot}")
        p_ext = unreal.Name(f"AptExt{slot}")
        v_pos = unreal.LinearColor(float(cx), float(cy), float(cz), float(yaw_rad))
        v_ext = unreal.LinearColor(float(hx), float(hy), float(hz), 1.0)
        for mid in st["mids"]:
            try:
                mid.set_vector_parameter_value(p_pos, v_pos)
                mid.set_vector_parameter_value(p_ext, v_ext)
            except Exception:
                pass
        return True

    @staticmethod
    def point_in_obb(obb: dict, x: float, y: float, z: float) -> bool:
        if not obb:
            return False
        dx = float(x) - float(obb["cx"])
        dy = float(y) - float(obb["cy"])
        dz = float(z) - float(obb["cz"])
        if abs(dz) > float(obb["hz"]):
            return False
        yaw_rad = float(obb["yaw_rad"])
        cs = math.cos(yaw_rad)
        sn = math.sin(yaw_rad)
        lx = dx * cs + dy * sn
        ly = -dx * sn + dy * cs
        return (abs(lx) <= float(obb["hx"])) and (abs(ly) <= float(obb["hy"]))

    @classmethod
    def point_in_any_obb(cls, obbs: list, x: float, y: float, z: float) -> bool:
        if not obbs:
            return False
        for obb in obbs:
            if cls.point_in_obb(obb, x, y, z):
                return True
        return False

    def make_breach(self, hit_tuple, ray_dir) -> bool:
        resolved = self._resolve_wall_target(hit_tuple, ray_dir)
        if not resolved:
            return False
        comp, _act, p, n = resolved
        if not comp or not isinstance(comp, unreal.StaticMeshComponent):
            return False

        hw = 70.0
        bz = max(float(p.z) - 115.0, float(self.rt._fast_ground_z(p.x, p.y)) + 3.0)
        col = unreal.LinearColor(float(p.x), float(p.y), float(bz), float(hw))
        if not self._apply_hole_to_comp(comp, col):
            return False

        nxy = max(1e-5, math.hypot(float(n.x), float(n.y)))
        nx, ny = float(n.x) / nxy, float(n.y) / nxy
        if self.rim_pool:
            rim = self.rim_pool[self.rim_cursor % len(self.rim_pool)]
            self.rim_cursor += 1
            yaw_deg = math.degrees(math.atan2(ny, nx))
            rim.set_actor_location_and_rotation(
                unreal.Vector(float(p.x) - nx * 8.0, float(p.y) - ny * 8.0, float(bz)),
                unreal.Rotator(roll=0.0, pitch=0.0, yaw=yaw_deg),
                False,
                True,
            )
            self.rt._show(rim)

        de = getattr(self.rt, "destr_eng", None)
        if de:
            bk_hit = self._find_residential_bkey(hit_tuple, float(p.x), float(p.y), float(p.z), max_dist_cm=340.0)
            if bk_hit and bk_hit in de.all_coords:
                for wn_i in range(1, int(de.all_coords[bk_hit].get("num_wings", 1)) + 1):
                    de.uncull_wing_interiors(bk_hit, wn_i)
            for d_off in (18.0, 58.0, 105.0):
                de._spawn_smoke_puff(
                    float(p.x) + nx * d_off,
                    float(p.y) + ny * d_off,
                    float(bz) + 95.0 + d_off * 0.25,
                    nx * 140.0,
                    ny * 140.0,
                    42.0,
                    sc0=0.85,
                    sc1=2.4,
                    dur=1.1,
                    is_dust=True,
                )

        self.breaches.append((float(p.x), float(p.y), float(bz), float(hw)))
        st = self.comp_state.get(id(comp), {})
        print(f"ARCH_BREACH_OK comp={comp.get_name()} holes={len(st.get('holes', []))} mids={len(st.get('mids', []))}")
        return True

    def make_artillery_crater(self, hit_tuple, imp_xyz, norm_xyz, diameter_cm: float = 730.0) -> bool:
        """Cuts a ~7.3 m jagged cavity on a building wall or roof and seals it with a pooled 3D crater bowl + rebar rim."""
        cx, cy, cz = float(imp_xyz[0]), float(imp_xyz[1]), float(imp_xyz[2])
        nx, ny, nz = float(norm_xyz[0]), float(norm_xyz[1]), float(norm_xyz[2])
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl < 1e-4:
            nx, ny, nz = 0.0, 0.0, 1.0
        else:
            nx, ny, nz = nx / nl, ny / nl, nz / nl

        fl_z = float(self.rt._fast_ground_z(cx, cy)) if hasattr(self.rt, "_fast_ground_z") else (cz - 400.0)

        # Match nearest/enclosing Pripyat building footprint & roof height
        best_bk = None
        best_box = None
        best_d = 650.0
        bldg_boxes = getattr(self.rt, "bldg_boxes", {}) or {}
        for bk, bx in bldg_boxes.items():
            dx_b = max(float(bx[0]) - cx, 0.0, cx - float(bx[1]))
            dy_b = max(float(bx[2]) - cy, 0.0, cy - float(bx[3]))
            d_b = math.hypot(dx_b, dy_b)
            if d_b <= best_d:
                best_d = d_b
                best_bk = bk
                best_box = bx

        is_roof = abs(nz) >= 0.55
        if is_roof:
            if nz < 0.0:
                nx, ny, nz = -nx, -ny, -nz
            eff_diam = float(diameter_cm)
            if best_box is not None:
                in_x0, in_x1 = float(best_box[0]) + 320.0, float(best_box[1]) - 320.0
                in_y0, in_y1 = float(best_box[2]) + 320.0, float(best_box[3]) - 320.0
                margin = 0.36 * eff_diam
                if (in_x1 - in_x0) > (eff_diam + 120.0):
                    cx = max(in_x0 + margin, min(in_x1 - margin, cx))
                if (in_y1 - in_y0) > (eff_diam + 120.0):
                    cy = max(in_y0 + margin, min(in_y1 - margin, cy))

            # 4-probe real roof-slab edge clamp so roof craters never overhang parapets
            chk = 0.44 * eff_diam
            T_q = unreal.TraceTypeQuery.TRACE_TYPE_QUERY1
            N_d = unreal.DrawDebugTrace.NONE
            ig_r = []
            if getattr(self.rt, "fps_player", None) and getattr(self.rt.fps_player, "recon_drone", None):
                arty_r = getattr(self.rt.fps_player.recon_drone, "arty", None)
                if arty_r and hasattr(arty_r, "_get_world_only_ignores"):
                    ig_r = arty_r._get_world_only_ignores()
            probes = {}
            for key, (dx_p, dy_p) in (("mx", (-chk, 0.0)), ("px", (chk, 0.0)), ("my", (0.0, -chk)), ("py", (0.0, chk))):
                hp_r = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(cx + dx_p, cy + dy_p, cz + 180.0),
                    unreal.Vector(cx + dx_p, cy + dy_p, cz - 190.0),
                    T_q,
                    False,
                    ig_r,
                    N_d,
                    True,
                )
                probes[key] = bool(hp_r and abs(float(hp_r.to_tuple()[5].z) - cz) < 170.0)
            if (not probes["mx"]) and probes["px"]:
                cx += 0.40 * eff_diam
            elif (not probes["px"]) and probes["mx"]:
                cx -= 0.40 * eff_diam
            if (not probes["my"]) and probes["py"]:
                cy += 0.40 * eff_diam
            elif (not probes["py"]) and probes["my"]:
                cy -= 0.40 * eff_diam
            depth_scale = 0.68
        else:
            roof_z = (
                float(self.rt.bldg_roof_z.get(best_bk, fl_z + 1610.0)) - 210.0
                if best_bk and hasattr(self.rt, "bldg_roof_z")
                else (fl_z + 1400.0)
            )
            wall_h = max(360.0, roof_z - fl_z)
            eff_diam = min(float(diameter_cm), max(380.0, wall_h * 0.88))
            if wall_h > eff_diam:
                cz = max(fl_z + 0.34 * eff_diam, min(max(fl_z + 0.36 * eff_diam, roof_z - 0.44 * eff_diam), cz))
            else:
                cz = fl_z + 0.50 * wall_h
            if (float(imp_xyz[2]) - fl_z) < 380.0 and hasattr(self.rt, "spawn_scorch_decal"):
                self.rt.spawn_scorch_decal((cx + nx * 90.0, cy + ny * 90.0, fl_z + 3.0), (0.0, 0.0, 1.0), radius_cm=eff_diam * 0.42)
            depth_scale = 1.0

        cut_rad = eff_diam * 0.42
        col = unreal.LinearColor(cx, cy, cz, -cut_rad)
        cut_pad = cut_rad + 75.0
        applied_comp_ids = set()

        hit_comp = hit_tuple[10] if (hit_tuple and len(hit_tuple) > 10) else None
        hit_act = hit_tuple[9] if (hit_tuple and len(hit_tuple) > 9) else None
        if self._is_comp_valid(hit_comp):
            try:
                act_nm = hit_act.get_name() if hit_act else ""
            except Exception:
                act_nm = ""
            if not act_nm.startswith(("Pripyat_City_S", "Pripyat_Trees_", "Pripyat_Grass_")):
                if self._apply_hole_to_comp(hit_comp, col):
                    applied_comp_ids.add(id(hit_comp))

        cands = []
        for comp2, ox, oy, oz, ex, ey, ez in self.bldg_comp_bounds:
            if (id(comp2) in applied_comp_ids) or (not self._is_comp_valid(comp2)):
                continue
            dx_c = max(0.0, abs(cx - ox) - ex)
            dy_c = max(0.0, abs(cy - oy) - ey)
            dz_c = max(0.0, abs(cz - oz) - ez)
            if dx_c <= cut_pad and dy_c <= cut_pad and dz_c <= cut_pad:
                cands.append((dx_c * dx_c + dy_c * dy_c + dz_c * dz_c, comp2))
        cands.sort(key=lambda it: it[0])
        for _d2, comp2 in cands[:6]:
            if self._apply_hole_to_comp(comp2, col):
                applied_comp_ids.add(id(comp2))

        placed = False
        if self.bldg_crater_pool:
            cr_act = self.bldg_crater_pool[self.bldg_crater_cursor % len(self.bldg_crater_pool)]
            self.bldg_crater_cursor += 1
            align_rot = unreal.MathLibrary.make_rot_from_z(unreal.Vector(nx, ny, nz))
            spin_deg = float(self.rt.rng.uniform(0.0, 360.0)) if hasattr(self.rt, "rng") else 0.0
            rot = unreal.MathLibrary.compose_rotators(unreal.Rotator(0.0, 0.0, spin_deg), align_rot)
            sc = eff_diam / 730.0
            cr_act.set_actor_scale3d(unreal.Vector(sc, sc, sc * depth_scale))
            cr_act.set_actor_location_and_rotation(unreal.Vector(cx, cy, cz), rot, False, True)
            self.rt._show(cr_act)
            placed = True

        if hasattr(self.rt, "spawn_scorch_decal"):
            self.rt.spawn_scorch_decal((cx, cy, cz), (nx, ny, nz), radius_cm=eff_diam * 0.57)

        de = getattr(self.rt, "destr_eng", None)
        if de:
            for d_off in (35.0, 95.0, 165.0):
                de._spawn_smoke_puff(
                    cx + nx * d_off,
                    cy + ny * d_off,
                    cz + nz * d_off + 25.0,
                    nx * 180.0,
                    ny * 180.0,
                    max(40.0, nz * 150.0 + 40.0),
                    sc0=1.2,
                    sc1=3.2,
                    dur=1.4,
                    is_dust=True,
                )

        return bool(placed or applied_comp_ids)

    def _find_residential_bkey(self, hit_tuple, cx: float, cy: float, cz: float, max_dist_cm: float = 340.0):
        destr = getattr(self.rt, "destr_eng", None)
        all_coords = getattr(destr, "all_coords", {}) if destr else {}

        best_bk = None
        hit_act = hit_tuple[9] if (hit_tuple and len(hit_tuple) > 9) else None
        if hit_act:
            try:
                for tg in hit_act.tags:
                    ts = str(tg)
                    if ts.startswith("UID_"):
                        lbl_u = ts[4:]
                        for bk_c, bi_c in all_coords.items():
                            if bi_c.get("is_residential") and any(r.get("label") == lbl_u for r in bi_c.get("actors", [])):
                                best_bk = bk_c
                                break
                    if best_bk:
                        break
            except Exception:
                pass

        if not best_bk:
            best_d2 = float(max_dist_cm) * float(max_dist_cm)
            for bk_c, comp_list in self.res_bldg_comps.items():
                for _smc, ox, oy, oz, ex, ey, ez, _tr in comp_list:
                    dx_b = max(0.0, abs(cx - ox) - ex)
                    dy_b = max(0.0, abs(cy - oy) - ey)
                    dz_b = max(0.0, abs(cz - oz) - ez)
                    d2 = dx_b * dx_b + dy_b * dy_b + dz_b * dz_b
                    if d2 <= best_d2:
                        best_d2 = d2
                        best_bk = bk_c

        if (not best_bk) or (best_bk not in self.res_bldg_comps):
            return None
        return best_bk

    def make_six_apartment_breach(self, hit_tuple, imp_xyz, norm_xyz) -> dict:
        """
        Cuts an oriented 3D 6-apartment blowout (3 stories x 2-3 bays x 1 apartment-row deep)
        across `highrise_9` (`T16_26` flat or corner wrap-around) and `wide_building` (`P9_*`/`K5_*`
        bounded strictly at the central longitudinal corridor spine wall), leaving zero meshes
        blocking the cavity and returning an OBB dict for 100% interior target obliteration.
        """
        cx, cy, cz = float(imp_xyz[0]), float(imp_xyz[1]), float(imp_xyz[2])
        nx, ny, nz = float(norm_xyz[0]), float(norm_xyz[1]), float(norm_xyz[2])
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl < 1e-4:
            nx, ny, nz = 0.0, 0.0, 1.0
        else:
            nx, ny, nz = nx / nl, ny / nl, nz / nl

        destr = getattr(self.rt, "destr_eng", None)
        all_coords = getattr(destr, "all_coords", {}) if destr else {}
        best_bk = self._find_residential_bkey(hit_tuple, cx, cy, cz, max_dist_cm=340.0)
        if not best_bk:
            return None

        bi = all_coords[best_bk]
        arch = str(bi.get("archetype", ""))
        nwings = int(bi.get("num_wings", 1))

        sx_off = float(getattr(self.rt, "sx", 0.0))
        sy_off = float(getattr(self.rt, "sy", 0.0))
        sz_off = float(getattr(self.rt, "sz", 0.0))
        bc_raw = bi.get("building_center_ue4_cm", [0.0, 0.0, 0.0])
        bcx_w = float(bc_raw[0]) + sx_off
        bcy_w = float(bc_raw[1]) + sy_off
        bgz_w = float(bc_raw[2]) + sz_off

        yaw_deg = float(bi.get("yaw_ue4_deg", 0.0))
        yaw_rad = math.radians(yaw_deg)
        cs = math.cos(yaw_rad)
        sn = math.sin(yaw_rad)

        sc_xy = bi.get("scale_xy") or [1.0, 1.0]
        sx_b = float(sc_xy[0]) if len(sc_xy) > 0 else 1.0
        sy_b = float(sc_xy[1]) if len(sc_xy) > 1 else 1.0
        sz_b = 1.0
        for rec0 in bi.get("actors", [])[:1]:
            usc = rec0.get("ue4_scale")
            if usc and len(usc) >= 3:
                sx_b, sy_b, sz_b = float(usc[0]), float(usc[1]), float(usc[2])

        def _w2l(wx, wy):
            dx0, dy0 = float(wx) - bcx_w, float(wy) - bcy_w
            return (dx0 * cs + dy0 * sn, -dx0 * sn + dy0 * cs)

        def _l2w(lx0, ly0):
            return (bcx_w + lx0 * cs - ly0 * sn, bcy_w + lx0 * sn + ly0 * cs)

        imp_lx, imp_ly = _w2l(cx, cy)
        imp_lz = cz - bgz_w
        n_lx, n_ly = (nx * cs + ny * sn, -nx * sn + ny * cs)

        is_tower = (nwings == 1) or arch.startswith("T16")
        if is_tower:
            fh = 310.0 * sz_b
            n_floors = 16
            top_wall_h = n_floors * fh
            is_roof = bool(abs(nz) >= 0.55 and imp_lz >= top_wall_h - 240.0)
            if is_roof:
                fl0 = n_floors - 3
                z_lo = fl0 * fh + 14.0
                z_hi = n_floors * fh + 140.0
            else:
                fl_hit = int(max(0.0, imp_lz) // fh)
                fl0 = max(0, min(n_floors - 3, fl_hit - 1))
                z_lo = fl0 * fh + 14.0
                z_hi = (fl0 + 3) * fh + (140.0 if fl0 >= (n_floors - 3) and imp_lz >= top_wall_h - 320.0 else -14.0)
            cz_loc = 0.5 * (z_lo + z_hi)
            hz_box = 0.5 * (z_hi - z_lo)
            cz_w = bgz_w + cz_loc

            fac_boxes = []
            core_boxes = []
            if abs(imp_lx) > 740.0 * sx_b and abs(imp_ly) > 740.0 * sy_b:
                # Corner wrap-around hit: 2 bays on left face + 2 bays (window + balcony) on right face x 3 floors
                sx_c = -1.0 if imp_lx < 0.0 else 1.0
                sy_c = -1.0 if imp_ly < 0.0 else 1.0
                x0, x1 = sx_c * (-445.0 * sx_b), sx_c * (1580.0 * sx_b)
                y0, y1 = sy_c * (-445.0 * sy_b), sy_c * (1580.0 * sy_b)
                fx_l, fy_l = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
                fhx, fhy = 0.5 * abs(x1 - x0), 0.5 * abs(y1 - y0)
                fac_boxes.append((fx_l, fy_l, fhx, fhy))

                # Core: two overlapping L-arms stopping outside central stairwell shaft (|lx|<=490, |ly|<=490)
                cx1, cx2 = sx_c * (-445.0 * sx_b), sx_c * (1580.0 * sx_b)
                cy1, cy2 = sy_c * (490.0 * sy_b), sy_c * (1580.0 * sy_b)
                core_boxes.append((0.5 * (cx1 + cx2), 0.5 * (cy1 + cy2), 0.5 * abs(cx2 - cx1), 0.5 * abs(cy2 - cy1)))
                dx1, dx2 = sx_c * (490.0 * sx_b), sx_c * (1580.0 * sx_b)
                dy1, dy2 = sy_c * (-445.0 * sy_b), sy_c * (1580.0 * sy_b)
                core_boxes.append((0.5 * (dx1 + dx2), 0.5 * (dy1 + dy2), 0.5 * abs(dx2 - dx1), 0.5 * abs(dy2 - dy1)))

                kx_w, ky_w = _l2w(fx_l, fy_l)
                kill_obb = {
                    "bkey": best_bk, "cx": kx_w, "cy": ky_w, "cz": cz_w,
                    "yaw_rad": yaw_rad, "hx": fhx + 80.0, "hy": fhy + 80.0,
                    "hz": hz_box + (260.0 if (fl0 >= n_floors - 3 or is_roof) else 65.0),
                    "is_corner": True, "is_wide": False, "fl0": fl0, "fl1": fl0 + 2,
                }
            else:
                # Flat-face hit: 2 panel bays wide x 3 floors tall = 6 apartments
                if abs(imp_lx) >= abs(imp_ly):
                    side = -1.0 if imp_lx < 0.0 else 1.0
                    t_c = (-445.0 if imp_ly < 0.0 else 445.0) * sy_b
                    ht = 885.0 * sy_b
                    f_x0, f_x1 = side * (435.0 * sx_b), side * (1580.0 * sx_b)
                    c_x0, c_x1 = side * (505.0 * sx_b), side * (1580.0 * sx_b)
                    fx_l, fhx = 0.5 * (f_x0 + f_x1), 0.5 * abs(f_x1 - f_x0)
                    fy_l, fhy = t_c, ht
                    cx_l, chx = 0.5 * (c_x0 + c_x1), 0.5 * abs(c_x1 - c_x0)
                    cy_l, chy = t_c, ht
                    kx_l, ky_l = 0.5 * (side * (380.0 * sx_b) + f_x1), t_c
                    khx, khy = 0.5 * abs(f_x1 - side * (380.0 * sx_b)) + 70.0, ht + 70.0
                else:
                    side = -1.0 if imp_ly < 0.0 else 1.0
                    t_c = (-445.0 if imp_lx < 0.0 else 445.0) * sx_b
                    ht = 885.0 * sx_b
                    f_y0, f_y1 = side * (435.0 * sy_b), side * (1580.0 * sy_b)
                    c_y0, c_y1 = side * (505.0 * sy_b), side * (1580.0 * sy_b)
                    fx_l, fhx = t_c, ht
                    fy_l, fhy = 0.5 * (f_y0 + f_y1), 0.5 * abs(f_y1 - f_y0)
                    cx_l, chx = t_c, ht
                    cy_l, chy = 0.5 * (c_y0 + c_y1), 0.5 * abs(c_y1 - c_y0)
                    kx_l, ky_l = t_c, 0.5 * (side * (380.0 * sy_b) + f_y1)
                    khx, khy = ht + 70.0, 0.5 * abs(f_y1 - side * (380.0 * sy_b)) + 70.0

                fac_boxes.append((fx_l, fy_l, fhx, fhy))
                core_boxes.append((cx_l, cy_l, chx, chy))
                kx_w, ky_w = _l2w(kx_l, ky_l)
                kill_obb = {
                    "bkey": best_bk, "cx": kx_w, "cy": ky_w, "cz": cz_w,
                    "yaw_rad": yaw_rad, "hx": khx, "hy": khy,
                    "hz": hz_box + (260.0 if (fl0 >= n_floors - 3 or is_roof) else 65.0),
                    "is_corner": False, "is_wide": False, "fl0": fl0, "fl1": fl0 + 2,
                }
        else:
            # Wide 2-row apartment block (`P9_88`, `P9_60`, `K5_56`, `K5_44`):
            # 3 panel bays wide x 3 floors tall x 1 apartment-row deep (bounded cleanly at central corridor!)
            fh = 320.0 * sz_b
            n_floors = 5 if arch.startswith("K5") else 9
            top_wall_h = n_floors * fh
            is_roof = bool(abs(nz) >= 0.55 and imp_lz >= top_wall_h - 240.0)
            if is_roof:
                fl0 = n_floors - 3
                z_lo = fl0 * fh + 14.0
                z_hi = n_floors * fh + 140.0
            else:
                fl_hit = int(max(0.0, imp_lz) // fh)
                fl0 = max(0, min(n_floors - 3, fl_hit - 1))
                z_lo = fl0 * fh + 14.0
                z_hi = (fl0 + 3) * fh + (140.0 if fl0 >= (n_floors - 3) and imp_lz >= top_wall_h - 320.0 else -14.0)
            cz_loc = 0.5 * (z_lo + z_hi)
            hz_box = 0.5 * (z_hi - z_lo)
            cz_w = bgz_w + cz_loc

            half_len_m = {"P9_88": 44.0, "P9_60": 30.0, "K5_56": 28.0, "K5_44": 22.0}.get(arch, 30.0)
            n_bays_wing = max(4, int(round(half_len_m / 5.4)))
            total_bays = 2 * n_bays_wing
            half_len_x = half_len_m * 100.0 * sx_b
            bay_w = (2.0 * half_len_x) / float(total_bays)
            b0 = max(0, min(total_bays - 3, int(round((imp_lx + half_len_x) / bay_w - 1.5))))
            x_lo = -half_len_x + b0 * bay_w + (40.0 * sx_b if b0 == 0 else 6.0)
            x_hi = -half_len_x + (b0 + 3) * bay_w - (40.0 * sx_b if (b0 + 3) == total_bays else 6.0)
            cx_loc = 0.5 * (x_lo + x_hi)
            hx = 0.5 * (x_hi - x_lo)

            side = -1.0 if imp_ly < -20.0 else (1.0 if imp_ly > 20.0 else (-1.0 if n_ly < 0.0 else 1.0))
            y_fac_in, y_out = 104.0 * sy_b, 985.0 * sy_b
            y_core_in = 186.0 * sy_b
            fy_l = side * 0.5 * (y_fac_in + y_out)
            fhy = 0.5 * (y_out - y_fac_in)
            cy_l = side * 0.5 * (y_core_in + y_out)
            chy = 0.5 * (y_out - y_core_in)

            fac_boxes = [(cx_loc, fy_l, hx, fhy)]
            core_boxes = [(cx_loc, cy_l, hx, chy)]

            # Kill OBB strictly on struck apartment row (`|ly| >= 90 cm`), never across central hallway!
            ky_in, ky_out = 90.0 * sy_b, 1020.0 * sy_b
            ky_l = side * 0.5 * (ky_in + ky_out)
            khy = 0.5 * (ky_out - ky_in)
            kx_w, ky_w = _l2w(cx_loc, ky_l)
            kill_obb = {
                "bkey": best_bk, "cx": kx_w, "cy": ky_w, "cz": cz_w,
                "yaw_rad": yaw_rad, "hx": hx + 70.0, "hy": khy,
                "hz": hz_box + (260.0 if (fl0 >= n_floors - 3 or is_roof) else 65.0),
                "is_corner": False, "is_wide": True, "side": side, "fl0": fl0, "fl1": fl0 + 2,
            }

        if is_tower:
            cell_key = (
                best_bk, "T", int(kill_obb["is_corner"]),
                (1 if imp_lx >= 0.0 else -1), (1 if imp_ly >= 0.0 else -1), int(fl0),
            )
        else:
            cell_key = (best_bk, "W", int(side), int(fl0), int(b0))
        if cell_key in self.breached_six_apt_cells:
            return self.breached_six_apt_cells[cell_key]

        if nwings <= 1:
            try:
                destr.uncull_wing_interiors(best_bk, 1, z_lo=bgz_w + z_lo, z_hi=bgz_w + z_hi)
            except Exception:
                pass
        else:
            x_min_cut = min(b[0] - b[2] for b in fac_boxes)
            x_max_cut = max(b[0] + b[2] for b in fac_boxes)
            for wn_c, cond_w in ((1, x_min_cut < 120.0), (2, x_max_cut > -120.0)):
                if cond_w:
                    try:
                        destr.uncull_wing_interiors(best_bk, wn_c, z_lo=bgz_w + z_lo, z_hi=bgz_w + z_hi)
                    except Exception:
                        pass

        applied = 0
        roof_hit_or_top = bool(is_roof or (fl0 >= n_floors - 3 and z_hi > top_wall_h - 40.0))
        for smc, ox, oy, oz, ex, ey, ez, tier in self.res_bldg_comps.get(best_bk, []):
            if not self._is_comp_valid(smc):
                continue
            if tier == "roof_foliage":
                continue
            if tier == "roof_piece" and (not roof_hit_or_top):
                continue
            boxes_for_tier = fac_boxes if tier == "facade" else core_boxes
            for bx_l, by_l, bhx, bhy in boxes_for_tier:
                wx_b, wy_b = _l2w(bx_l, by_l)
                ext_wx = abs(cs) * bhx + abs(sn) * bhy + 140.0
                ext_wy = abs(sn) * bhx + abs(cs) * bhy + 140.0
                if abs(ox - wx_b) > (ex + ext_wx) or abs(oy - wy_b) > (ey + ext_wy) or abs(oz - cz_w) > (ez + hz_box + 35.0):
                    continue
                if self._apply_apt_box_to_comp(smc, wx_b, wy_b, cz_w, yaw_rad, bhx, bhy, hz_box):
                    applied += 1

        if (fl0 == 0 or (cz - bgz_w) < 380.0) and hasattr(self.rt, "spawn_scorch_decal"):
            self.rt.spawn_scorch_decal((cx + nx * 120.0, cy + ny * 120.0, bgz_w + 4.0), (0.0, 0.0, 1.0), radius_cm=420.0)

        if applied > 0:
            self.breached_six_apt_cells[cell_key] = kill_obb
            self.apt_boxes.append(kill_obb)
            print(
                f"SIX_APT_BREACH_OK bkey={best_bk} arch={arch} fl={fl0}..{fl0+2} applied={applied} corner={int(kill_obb['is_corner'])}",
                flush=True,
            )
            return kill_obb
        return None

    def make_drone_apartment_breach(self, hit_tuple, imp_xyz, norm_xyz) -> list:
        """
        Cuts the stepped L-shaped 3-apartment drone strike zone on wide buildings (`P9_*`/`K5_*`):
          - OBB 1: struck bay (1 bay x 2 floors; at corners cuts only outer brown gable panel strip)
          - OBB 2: 2 bays (struck bay + adjacent balcony bay) x 1 upper floor (`fl_wide`)
        or a proportional 1-bay x 2-floor cavity on `T16_26` towers. Returns list of kill OBB dicts.
        """
        cx, cy, cz = float(imp_xyz[0]), float(imp_xyz[1]), float(imp_xyz[2])
        nx, ny, nz = float(norm_xyz[0]), float(norm_xyz[1]), float(norm_xyz[2])
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl < 1e-4:
            nx, ny, nz = 0.0, 0.0, 1.0
        else:
            nx, ny, nz = nx / nl, ny / nl, nz / nl

        destr = getattr(self.rt, "destr_eng", None)
        all_coords = getattr(destr, "all_coords", {}) if destr else {}
        best_bk = self._find_residential_bkey(hit_tuple, cx, cy, cz, max_dist_cm=340.0)
        if not best_bk:
            return []

        bi = all_coords[best_bk]
        arch = str(bi.get("archetype", ""))
        nwings = int(bi.get("num_wings", 1))

        sx_off = float(getattr(self.rt, "sx", 0.0))
        sy_off = float(getattr(self.rt, "sy", 0.0))
        sz_off = float(getattr(self.rt, "sz", 0.0))
        bc_raw = bi.get("building_center_ue4_cm", [0.0, 0.0, 0.0])
        bcx_w = float(bc_raw[0]) + sx_off
        bcy_w = float(bc_raw[1]) + sy_off
        bgz_w = float(bc_raw[2]) + sz_off

        yaw_deg = float(bi.get("yaw_ue4_deg", 0.0))
        yaw_rad = math.radians(yaw_deg)
        cs = math.cos(yaw_rad)
        sn = math.sin(yaw_rad)

        sc_xy = bi.get("scale_xy") or [1.0, 1.0]
        sx_b = float(sc_xy[0]) if len(sc_xy) > 0 else 1.0
        sy_b = float(sc_xy[1]) if len(sc_xy) > 1 else 1.0
        sz_b = 1.0
        for rec0 in bi.get("actors", [])[:1]:
            usc = rec0.get("ue4_scale")
            if usc and len(usc) >= 3:
                sx_b, sy_b, sz_b = float(usc[0]), float(usc[1]), float(usc[2])

        def _w2l(wx, wy):
            dx0, dy0 = float(wx) - bcx_w, float(wy) - bcy_w
            return (dx0 * cs + dy0 * sn, -dx0 * sn + dy0 * cs)

        def _l2w(lx0, ly0):
            return (bcx_w + lx0 * cs - ly0 * sn, bcy_w + lx0 * sn + ly0 * cs)

        imp_lx, imp_ly = _w2l(cx, cy)
        imp_lz = cz - bgz_w
        n_lx, n_ly = (nx * cs + ny * sn, -nx * sn + ny * cs)

        fac_boxes_3d = []
        core_boxes_3d = []
        kill_obbs = []
        is_roof = False
        roof_hit_or_top = False

        is_tower = (nwings == 1) or arch.startswith("T16")
        if is_tower:
            fh = 310.0 * sz_b
            n_floors = 16
            top_wall_h = n_floors * fh
            is_roof = bool(abs(nz) >= 0.55 and imp_lz >= top_wall_h - 220.0)
            if is_roof:
                fl_lo, fl_hi = n_floors - 2, n_floors - 1
            else:
                fl_hit = max(0, min(n_floors - 1, int(max(0.0, imp_lz) // fh)))
                fl_lo, fl_hi = (0, 1) if fl_hit == 0 else (fl_hit - 1, fl_hit)
            z_lo = fl_lo * fh + 12.0
            roof_hit_or_top = bool(is_roof or (fl_hi == n_floors - 1 and imp_lz >= top_wall_h - 260.0))
            z_hi = (fl_hi + 1) * fh + (135.0 if roof_hit_or_top else -12.0)
            cz_w = bgz_w + 0.5 * (z_lo + z_hi)
            hz_box = 0.5 * (z_hi - z_lo)

            if abs(imp_lx) > 820.0 * sx_b and abs(imp_ly) > 820.0 * sy_b:
                sx_c = -1.0 if imp_lx < 0.0 else 1.0
                sy_c = -1.0 if imp_ly < 0.0 else 1.0
                fx0, fx1 = sx_c * (435.0 * sx_b), sx_c * (1580.0 * sx_b)
                fy0, fy1 = sy_c * (435.0 * sy_b), sy_c * (1580.0 * sy_b)
                cx0, cy0 = sx_c * (505.0 * sx_b), sy_c * (505.0 * sy_b)
                fx_l, fy_l = 0.5 * (fx0 + fx1), 0.5 * (fy0 + fy1)
                fhx, fhy = 0.5 * abs(fx1 - fx0), 0.5 * abs(fy1 - fy0)
                fac_boxes_3d.append((fx_l, fy_l, cz_w, fhx, fhy, hz_box))
                core_boxes_3d.append((0.5 * (cx0 + fx1), 0.5 * (cy0 + fy1), cz_w, 0.5 * abs(fx1 - cx0), 0.5 * abs(fy1 - cy0), hz_box))
                kx_w, ky_w = _l2w(fx_l, fy_l)
                kill_obbs.append({
                    "bkey": best_bk, "cx": kx_w, "cy": ky_w, "cz": cz_w,
                    "yaw_rad": yaw_rad, "hx": fhx + 75.0, "hy": fhy + 75.0,
                    "hz": hz_box + (220.0 if roof_hit_or_top else 55.0),
                })
            else:
                if abs(imp_lx) >= abs(imp_ly):
                    side = -1.0 if imp_lx < 0.0 else 1.0
                    t_c = (-885.0 if imp_ly < -440.0 * sy_b else (885.0 if imp_ly > 440.0 * sy_b else 0.0)) * sy_b
                    ht = 445.0 * sy_b
                    f0, f1 = side * (435.0 * sx_b), side * (1580.0 * sx_b)
                    c0 = side * (505.0 * sx_b)
                    fx_l, fhx = 0.5 * (f0 + f1), 0.5 * abs(f1 - f0)
                    cx_l, chx = 0.5 * (c0 + f1), 0.5 * abs(f1 - c0)
                    fac_boxes_3d.append((fx_l, t_c, cz_w, fhx, ht, hz_box))
                    core_boxes_3d.append((cx_l, t_c, cz_w, chx, ht, hz_box))
                    kx_w, ky_w = _l2w(fx_l, t_c)
                    kill_obbs.append({
                        "bkey": best_bk, "cx": kx_w, "cy": ky_w, "cz": cz_w,
                        "yaw_rad": yaw_rad, "hx": fhx + 75.0, "hy": ht + 60.0,
                        "hz": hz_box + (220.0 if roof_hit_or_top else 55.0),
                    })
                else:
                    side = -1.0 if imp_ly < 0.0 else 1.0
                    t_c = (-885.0 if imp_lx < -440.0 * sx_b else (885.0 if imp_lx > 440.0 * sx_b else 0.0)) * sx_b
                    ht = 445.0 * sx_b
                    f0, f1 = side * (435.0 * sy_b), side * (1580.0 * sy_b)
                    c0 = side * (505.0 * sy_b)
                    fy_l, fhy = 0.5 * (f0 + f1), 0.5 * abs(f1 - f0)
                    cy_l, chy = 0.5 * (c0 + f1), 0.5 * abs(f1 - c0)
                    fac_boxes_3d.append((t_c, fy_l, cz_w, ht, fhy, hz_box))
                    core_boxes_3d.append((t_c, cy_l, cz_w, ht, chy, hz_box))
                    kx_w, ky_w = _l2w(t_c, fy_l)
                    kill_obbs.append({
                        "bkey": best_bk, "cx": kx_w, "cy": ky_w, "cz": cz_w,
                        "yaw_rad": yaw_rad, "hx": ht + 60.0, "hy": fhy + 75.0,
                        "hz": hz_box + (220.0 if roof_hit_or_top else 55.0),
                    })
            fl_log_lo, fl_log_hi = fl_lo, fl_hi
        else:
            # Wide 2-row apartment block (`P9_88`, `P9_60`, `K5_56`, `K5_44`): stepped L 3-apartment zone
            fh = 320.0 * sz_b
            n_floors = 5 if arch.startswith("K5") else 9
            top_wall_h = n_floors * fh
            is_roof = bool(abs(nz) >= 0.55 and imp_lz >= top_wall_h - 220.0)

            half_len_m = {"P9_88": 44.0, "P9_60": 30.0, "K5_56": 28.0, "K5_44": 22.0}.get(arch, 30.0)
            n_bays_wing = max(4, int(round(half_len_m / 5.4)))
            total_bays = 2 * n_bays_wing
            half_len_x = half_len_m * 100.0 * sx_b
            bay_w = (2.0 * half_len_x) / float(total_bays)
            bf = (imp_lx + half_len_x) / bay_w
            b_main = max(0, min(total_bays - 1, int(math.floor(bf))))

            if b_main == 0:
                b_side = 1
            elif b_main == total_bays - 1:
                b_side = total_bays - 2
            else:
                b_cand = (b_main - 1) if ((bf - float(b_main)) < 0.5) else (b_main + 1)
                b_side = max(0, min(total_bays - 1, b_cand))

            if is_roof:
                fl_lo, fl_hi, fl_wide = max(0, n_floors - 2), n_floors - 1, n_floors - 1
            else:
                fl_hit = max(0, min(n_floors - 1, int(max(0.0, imp_lz) // fh)))
                if fl_hit == 0:
                    fl_lo, fl_hi, fl_wide = 0, 1, 1
                else:
                    fl_lo, fl_hi, fl_wide = fl_hit - 1, fl_hit, fl_hit

            side = -1.0 if imp_ly < -20.0 else (1.0 if imp_ly > 20.0 else (-1.0 if n_ly < 0.0 else 1.0))
            is_end_bay = (b_main == 0 or b_main == total_bays - 1)
            y_fac_in = 112.0 * sy_b
            y_out = 985.0 * sy_b
            y_core_in = (248.0 * sy_b) if is_end_bay else (190.0 * sy_b)
            fy_l = side * 0.5 * (y_fac_in + y_out)
            fhy = 0.5 * (y_out - y_fac_in)
            cy_l = side * 0.5 * (y_core_in + y_out)
            chy = 0.5 * (y_out - y_core_in)

            # Kill depth strictly on struck apartment row (`|ly| >= 90 cm`), preserving central hallway
            ky_in, ky_out = 90.0 * sy_b, 1020.0 * sy_b
            ky_l = side * 0.5 * (ky_in + ky_out)
            khy = 0.5 * (ky_out - ky_in)

            # OBB 1: 1-bay x 2-floors on b_main
            x1_lo = (-half_len_x - 65.0) if (b_main == 0) else (-half_len_x + b_main * bay_w + 6.0)
            x1_hi = (half_len_x + 65.0) if (b_main == total_bays - 1) else (-half_len_x + (b_main + 1) * bay_w - 6.0)
            z1_lo = fl_lo * fh + (10.0 if fl_lo == 0 else 12.0)
            top1 = bool(is_roof or (fl_hi == n_floors - 1 and imp_lz >= top_wall_h - 260.0))
            z1_hi = (fl_hi + 1) * fh + (135.0 if top1 else -12.0)
            cz1_w = bgz_w + 0.5 * (z1_lo + z1_hi)
            hz1 = 0.5 * (z1_hi - z1_lo)
            cx1_l, hx1 = 0.5 * (x1_lo + x1_hi), 0.5 * (x1_hi - x1_lo)
            fac_boxes_3d.append((cx1_l, fy_l, cz1_w, hx1, fhy, hz1))
            core_boxes_3d.append((cx1_l, cy_l, cz1_w, hx1, chy, hz1))
            k1_wx, k1_wy = _l2w(cx1_l, ky_l)
            kill_obbs.append({
                "bkey": best_bk, "cx": k1_wx, "cy": k1_wy, "cz": cz1_w,
                "yaw_rad": yaw_rad, "hx": hx1 + 55.0, "hy": khy,
                "hz": hz1 + (200.0 if top1 else 45.0),
                "wide_bay": b_main, "wide_fl": (fl_lo, fl_hi),
            })

            # OBB 2: 2-bays x 1-floor across b_main + b_side on fl_wide (shears balcony slab without touching floor below!)
            ba, bb = min(b_main, b_side), max(b_main, b_side)
            x2_lo = (-half_len_x - 65.0) if (ba == 0 and b_main == 0) else (-half_len_x + ba * bay_w + (40.0 * sx_b if ba == 0 else 6.0))
            x2_hi = (half_len_x + 65.0) if (bb == total_bays - 1 and b_main == total_bays - 1) else (-half_len_x + (bb + 1) * bay_w - (40.0 * sx_b if bb == total_bays - 1 else 6.0))
            z2_lo = fl_wide * fh - (24.0 if fl_wide >= 1 else -10.0)
            top2 = bool(is_roof or (fl_wide == n_floors - 1 and imp_lz >= top_wall_h - 260.0))
            z2_hi = (fl_wide + 1) * fh + (135.0 if top2 else -12.0)
            cz2_w = bgz_w + 0.5 * (z2_lo + z2_hi)
            hz2 = 0.5 * (z2_hi - z2_lo)
            cx2_l, hx2 = 0.5 * (x2_lo + x2_hi), 0.5 * (x2_hi - x2_lo)
            fac_boxes_3d.append((cx2_l, fy_l, cz2_w, hx2, fhy, hz2))
            core_boxes_3d.append((cx2_l, cy_l, cz2_w, hx2, chy, hz2))
            k2_wx, k2_wy = _l2w(cx2_l, ky_l)
            kill_obbs.append({
                "bkey": best_bk, "cx": k2_wx, "cy": k2_wy, "cz": cz2_w,
                "yaw_rad": yaw_rad, "hx": hx2 + 55.0, "hy": khy,
                "hz": hz2 + (200.0 if top2 else 35.0),
                "wide_bay": b_side, "wide_fl": (fl_wide, fl_wide),
            })

            roof_hit_or_top = bool(top1 or top2)
            fl_lo = min(fl_lo, fl_wide)
            fl_log_lo, fl_log_hi = fl_lo, max(fl_hi, fl_wide)

        if is_tower:
            d_cell = (best_bk, "T", int(fl_lo), (1 if imp_lx >= 0.0 else -1), (1 if imp_ly >= 0.0 else -1))
        else:
            d_cell = (best_bk, "W", int(side), int(fl_lo), int(b_main))
        if d_cell in self.breached_drone_cells:
            return self.breached_drone_cells[d_cell]

        dz_lo = bgz_w + (z_lo if is_tower else min(z1_lo, z2_lo))
        dz_hi = bgz_w + (z_hi if is_tower else max(z1_hi, z2_hi))
        if nwings <= 1:
            try:
                destr.uncull_wing_interiors(best_bk, 1, z_lo=dz_lo, z_hi=dz_hi)
            except Exception:
                pass
        else:
            x_min_cut = min(b[0] - b[3] for b in fac_boxes_3d)
            x_max_cut = max(b[0] + b[3] for b in fac_boxes_3d)
            for wn_c, cond_w in ((1, x_min_cut < 120.0), (2, x_max_cut > -120.0)):
                if cond_w:
                    try:
                        destr.uncull_wing_interiors(best_bk, wn_c, z_lo=dz_lo, z_hi=dz_hi)
                    except Exception:
                        pass

        applied = 0
        for smc, ox, oy, oz, ex, ey, ez, tier in self.res_bldg_comps.get(best_bk, []):
            if not self._is_comp_valid(smc):
                continue
            if tier == "roof_foliage":
                continue
            if tier == "roof_piece" and (not roof_hit_or_top):
                continue
            boxes_3d = fac_boxes_3d if tier == "facade" else core_boxes_3d
            for bx_l, by_l, bcz_w, bhx, bhy, bhz in boxes_3d:
                wx_b, wy_b = _l2w(bx_l, by_l)
                ext_wx = abs(cs) * bhx + abs(sn) * bhy + 140.0
                ext_wy = abs(sn) * bhx + abs(cs) * bhy + 140.0
                if abs(ox - wx_b) > (ex + ext_wx) or abs(oy - wy_b) > (ey + ext_wy) or abs(oz - bcz_w) > (ez + bhz + 35.0):
                    continue
                if self._apply_apt_box_to_comp(smc, wx_b, wy_b, bcz_w, yaw_rad, bhx, bhy, bhz):
                    applied += 1

        if (fl_lo == 0 or (cz - bgz_w) < 380.0) and hasattr(self.rt, "spawn_scorch_decal"):
            self.rt.spawn_scorch_decal((cx + nx * 95.0, cy + ny * 95.0, bgz_w + 4.0), (0.0, 0.0, 1.0), radius_cm=320.0)

        if applied > 0:
            self.breached_drone_cells[d_cell] = kill_obbs
            self.apt_boxes.extend(kill_obbs)
            print(
                f"DRONE_APT_BREACH_OK bkey={best_bk} arch={arch} fl={fl_log_lo}..{fl_log_hi} applied={applied} boxes={len(kill_obbs)}",
                flush=True,
            )
            return kill_obbs
        return []

    def passable(self, x: float, y: float, z: float) -> bool:
        for obb in self.apt_boxes:
            if self.point_in_obb(obb, x, y, z):
                return True
        for px, py, bz, hw in self.breaches:
            if hw <= 0.0:
                continue
            dz = float(z) - bz
            if dz <= 0.0:
                continue
            hw_e = hw * 0.8
            r = math.hypot(float(x) - px, float(y) - py)
            if r >= hw_e:
                continue
            zc = dz - 2.3 * hw
            if zc < 0.0 or (r * r + zc * zc) < (hw_e * hw_e):
                return True
        return False

    def reset(self) -> None:
        for _cid, st in list(self.comp_state.items()):
            try:
                comp = st.get("comp")
                if self._is_comp_valid(comp):
                    for i, orig in enumerate(st["orig_mats"]):
                        comp.set_material(i, orig)
            except Exception:
                pass
        self.comp_state.clear()
        self.breaches.clear()
        self.apt_boxes.clear()
        self.breached_six_apt_cells.clear()
        self.breached_drone_cells.clear()
        self._prewarmed_bkeys.clear()
        self.rim_cursor = 0
        self.bldg_crater_cursor = 0
        for rim in self.rim_pool:
            self.rt._hide(rim)
        for cr_act in self.bldg_crater_pool:
            self.rt._hide(cr_act)
