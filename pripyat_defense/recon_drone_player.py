# -*- coding: utf-8 -*-
"""
Flyable Player Recon Drone Controller (`recon_drone_player.py`, Python 3.7+ UE4 compatible):
  - Toggle `[T]` / `[2]` between Grounded AK-47 Soldier and Airborne Recon UAV (`[1]` / `[T]` returns).
  - Full `WASD` horizontal flight (`Shift` turbo), Mouse Up/Down altitude climb/descend with
    frozen reticle pitch (`RMB` + Mouse Up/Down or `Up`/`Down` Arrows adjust camera gimbal pitch),
    Mouse Left/Right yaw, `[Q]` / `[E]` real 3D optical FOV zoom (`1.0x - 10.0x`),
    `[F]` FLIR White-Hot Thermal PostProcess + warm target highlight, `[C]` recall above soldier,
    `[LMB]` laser target designation (boosts friendly A-Life focus!).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import struct
import time
from typing import List, Optional, Tuple
import unreal

from defense_config import REAL_ASSET_SPECS, RIVER_Z_CM
from fpv_acro_physics import Ue4ImuAcroGuidance
from recon_artillery_fire_control import ReconArtilleryFireControl
from recon_fpv_kamikaze import ReconFpvKamikazeSystem
from mothership_bot_ai import MothershipBotAI

DEF_PKG = "/Game/Pripyat2009/DefenseKit"


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_U32 = ctypes.WinDLL("user32", use_last_error=True)
_U32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_U32.GetAsyncKeyState.restype = ctypes.c_short
_U32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
_U32.GetCursorPos.restype = wintypes.BOOL
_U32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_U32.SetCursorPos.restype = wintypes.BOOL


def _key_down(vk: int) -> bool:
    return bool(_U32.GetAsyncKeyState(vk) & 0x8000)


class _UE4Vec3(ctypes.Structure):
    _fields_ = [("X", ctypes.c_float), ("Y", ctypes.c_float), ("Z", ctypes.c_float)]


class _UE4Rot3(ctypes.Structure):
    _fields_ = [("Pitch", ctypes.c_float), ("Yaw", ctypes.c_float), ("Roll", ctypes.c_float)]


class Ue4ViewportFovDriver:
    """Safe 64-bit ctypes bridge to drive `FLevelEditorViewportClient::ViewFOV` / `FOVAngle` live."""

    _FOV_CANDIDATE_OFFSETS = (472,) + tuple(range(384, 644, 4))

    def __init__(self) -> None:
        self._ready = False
        self._disabled = False
        self._fov_offset: Optional[int] = None
        self._p_ged = 0
        self._fn_get_vcs = None
        self._fn_is_persp = None
        self._fn_is_locked = None
        self._fn_invalidate = None
        self._fn_set_loc = None
        self._fn_set_rot = None
        self._fn_is_game_view = None
        self._init_symbols()

    def _init_symbols(self) -> None:
        try:
            k32 = ctypes.WinDLL("kernel32")
            k32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
            k32.GetModuleHandleW.restype = ctypes.c_void_p
            k32.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            k32.GetProcAddress.restype = ctypes.c_void_p

            hmod = k32.GetModuleHandleW("UE4Editor-UnrealEd.dll")
            if not hmod:
                self._disabled = True
                return

            p_ged = k32.GetProcAddress(hmod, b"?GEditor@@3PEAVUEditorEngine@@EA")
            p_vcs = k32.GetProcAddress(
                hmod,
                b"?GetLevelViewportClients@UEditorEngine@@QEBAAEBV?$TArray@PEAVFLevelEditorViewportClient@@V?$TSizedDefaultAllocator@$0CA@@@@@XZ",
            )
            p_persp = k32.GetProcAddress(hmod, b"?IsPerspective@FEditorViewportClient@@QEBA_NXZ")
            p_locked = k32.GetProcAddress(hmod, b"?IsAnyActorLocked@FLevelEditorViewportClient@@QEBA_NXZ")
            p_inv = k32.GetProcAddress(hmod, b"?Invalidate@FEditorViewportClient@@QEAAX_N0@Z")
            p_set_loc = k32.GetProcAddress(hmod, b"?SetViewLocation@FEditorViewportClient@@QEAAXAEBUFVector@@@Z")
            p_set_rot = k32.GetProcAddress(hmod, b"?SetViewRotation@FEditorViewportClient@@QEAAXAEBUFRotator@@@Z")
            p_gv = k32.GetProcAddress(hmod, b"?IsInGameView@FEditorViewportClient@@UEBA_NXZ")

            if not (p_ged and p_vcs and p_persp and p_locked and p_inv):
                self._disabled = True
                return

            self._p_ged = int(p_ged)
            self._fn_get_vcs = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(p_vcs)
            self._fn_is_persp = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p)(p_persp)
            self._fn_is_locked = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p)(p_locked)
            self._fn_invalidate = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_bool)(p_inv)
            if p_set_loc:
                self._fn_set_loc = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.POINTER(_UE4Vec3))(p_set_loc)
            if p_set_rot:
                self._fn_set_rot = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.POINTER(_UE4Rot3))(p_set_rot)
            if p_gv:
                self._fn_is_game_view = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p)(p_gv)
            self._ready = True
        except Exception:
            self._disabled = True
            self._ready = False

    def _verify_fov_offset(self, vc_ptr: int, idx: int) -> Optional[int]:
        if self._disabled or not vc_ptr:
            return None
        if self._fov_offset is not None:
            try:
                raw = bytes((ctypes.c_ubyte * 20).from_address(vc_ptr + self._fov_offset - 8))
                frames, v_idx, v_fov, f_ang, asp = struct.unpack("<iifff", raw)
                if (
                    v_idx == idx
                    and 0 <= frames <= 10000000
                    and 4.0 <= v_fov <= 175.0
                    and 4.0 <= f_ang <= 175.0
                    and 0.4 <= asp <= 6.0
                ):
                    return self._fov_offset
            except Exception:
                self._disabled = True
                self._fov_offset = None
                return None

        for off in self._FOV_CANDIDATE_OFFSETS:
            try:
                raw = bytes((ctypes.c_ubyte * 20).from_address(vc_ptr + off - 8))
                frames, v_idx, v_fov, f_ang, asp = struct.unpack("<iifff", raw)
                if (
                    v_idx == idx
                    and 0 <= frames <= 10000000
                    and 4.0 <= v_fov <= 175.0
                    and 4.0 <= f_ang <= 175.0
                    and 0.4 <= asp <= 6.0
                ):
                    self._fov_offset = off
                    return off
            except Exception:
                continue

        self._disabled = True
        return None

    def iter_perspective_vcs(self) -> List[Tuple[int, int]]:
        if self._disabled or (not self._ready):
            return []
        try:
            ged_ptr = ctypes.c_uint64.from_address(self._p_ged).value
            if not ged_ptr:
                return []
            tarr_ptr = self._fn_get_vcs(ged_ptr)
            if not tarr_ptr:
                return []
            data_ptr, arr_num, _arr_max = struct.unpack(
                "<Qii", bytes((ctypes.c_ubyte * 16).from_address(tarr_ptr))
            )
            if not data_ptr or arr_num <= 0 or arr_num > 32:
                return []
            res: List[Tuple[int, int]] = []
            for idx in range(arr_num):
                vc_ptr = ctypes.c_uint64.from_address(data_ptr + idx * 8).value
                if vc_ptr and self._fn_is_persp(vc_ptr):
                    res.append((vc_ptr, idx))
            return res
        except Exception:
            return []

    def is_perspective_locked(self) -> bool:
        vcs = self.iter_perspective_vcs()
        if not vcs:
            return False
        try:
            return any(bool(self._fn_is_locked(vc_ptr)) for vc_ptr, _ in vcs)
        except Exception:
            return False

    def get_perspective_fov_and_aspect(self) -> Tuple[float, float]:
        for vc_ptr, idx in self.iter_perspective_vcs():
            off = self._verify_fov_offset(vc_ptr, idx)
            if off is not None:
                try:
                    raw = bytes((ctypes.c_ubyte * 12).from_address(vc_ptr + off))
                    v_fov, _f_ang, asp = struct.unpack("<fff", raw)
                    asp_c = asp if 1.0 <= asp <= 3.6 else (16.0 / 9.0)
                    return (float(v_fov), float(asp_c))
                except Exception:
                    pass
        return (90.0, 16.0 / 9.0)

    def apply_fov(self, fov_deg: float, update_stored: bool = True) -> bool:
        if self._disabled or (not self._ready):
            return False
        target = max(4.0, min(140.0, float(fov_deg)))
        updated = False
        for vc_ptr, idx in self.iter_perspective_vcs():
            off = self._verify_fov_offset(vc_ptr, idx)
            if off is None:
                continue
            try:
                prev_view_fov = float(ctypes.c_float.from_address(vc_ptr + off).value)
                ctypes.c_float.from_address(vc_ptr + off).value = target
                if update_stored:
                    ctypes.c_float.from_address(vc_ptr + off + 4).value = target
                if abs(prev_view_fov - target) > 0.02:
                    self._fn_invalidate(vc_ptr, False, False)
                updated = True
            except Exception:
                continue
        return updated

    def is_in_game_view(self) -> bool:
        if self._disabled or (not self._ready) or (self._fn_is_game_view is None):
            return False
        for vc_ptr, _idx in self.iter_perspective_vcs():
            try:
                return bool(self._fn_is_game_view(vc_ptr))
            except Exception:
                continue
        return False

    def apply_camera_pose(
        self,
        x: float,
        y: float,
        z: float,
        pitch_deg: float,
        yaw_deg: float,
        roll_deg: float = 0.0,
    ) -> bool:
        """Update perspective viewport camera without invalidating HitProxies."""
        if (
            self._disabled
            or (not self._ready)
            or (self._fn_set_loc is None)
            or (self._fn_set_rot is None)
        ):
            return False
        vec = _UE4Vec3(float(x), float(y), float(z))
        rot = _UE4Rot3(float(pitch_deg), float(yaw_deg), float(roll_deg))
        updated = False
        for vc_ptr, _idx in self.iter_perspective_vcs():
            try:
                self._fn_set_loc(vc_ptr, ctypes.byref(vec))
                self._fn_set_rot(vc_ptr, ctypes.byref(rot))
                self._fn_invalidate(vc_ptr, False, False)
                updated = True
            except Exception:
                continue
        return updated


_FOV_DRIVER: Optional[Ue4ViewportFovDriver] = None


def get_viewport_fov_driver() -> Ue4ViewportFovDriver:
    global _FOV_DRIVER
    if _FOV_DRIVER is None:
        _FOV_DRIVER = Ue4ViewportFovDriver()
    return _FOV_DRIVER


_KIND_RU = {
    "BTR_APC": "БТР-80",
    "UGV_GROUND": "БМП/НРТК",
    "USV_NAVAL": "БЭК",
    "FPV_KAMIKAZE": "FPV",
    "LOITERING_WING": "КРЫЛО",
    "SQUAD_LEADER": "РАЗВЕДЧИК",
    "DRONE_GENERAL": "ГЕНЕРАЛ",
}


def init_recon_drone_pool_in_editor() -> None:
    """Spawns reusable `Def_FPS_ReconDrone` (Mothership Carrier), 12 carrier-rack FPVs & `Def_FPS_PlayerBody`."""
    park = unreal.Vector(0.0, 0.0, -16200.0)
    zrot = unreal.Rotator(0.0, 0.0, 0.0)

    def _sp(lbl: str, mesh_path: str, scale_xyz, extra_tags):
        sm = unreal.load_asset(mesh_path)
        if not sm:
            return None
        a = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park, zrot)
        a.set_actor_label(lbl)
        a.set_mobility(unreal.ComponentMobility.MOVABLE)
        a.set_actor_hidden_in_game(True)
        smc = a.static_mesh_component
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        smc.set_world_scale3d(unreal.Vector(*scale_xyz))
        smc.set_visibility(False, True)
        smc.set_editor_property("cast_shadow", False)
        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        a.tags = [unreal.Name("DefPool"), unreal.Name("DefFPS")] + [unreal.Name(t) for t in extra_tags]
        return a

    carrier_sm = unreal.load_asset(f"{DEF_PKG}/SM_Def_Mothership_Carrier")
    if carrier_sm:
        _sp("Def_FPS_ReconDrone", f"{DEF_PKG}/SM_Def_Mothership_Carrier", (1.0, 1.0, 1.0), ["Def_FPS_ReconDrone"])
    else:
        _sp("Def_FPS_ReconDrone", f"{DEF_PKG}/SM_Def_SquadLeader", (0.78, 0.78, 0.78), ["Def_FPS_ReconDrone"])

    for slot_i in range(12):
        _sp(
            f"Def_FPS_CarrierFPV_{slot_i:02d}",
            f"{DEF_PKG}/SM_Def_FPV_Kamikaze",
            (0.52, 0.52, 0.52),
            ["Def_FPS_CarrierFPV", f"CarrierSlot_{slot_i:02d}"],
        )

    sol_spec = REAL_ASSET_SPECS["SOLDIER_TACTICAL"]
    _sp("Def_FPS_PlayerBody", sol_spec["asset"], sol_spec["scale"], ["Def_FPS_PlayerBody"])


class PlayerReconDroneController:
    """Flyable player Recon UAV with onboard EO/IR gimbal, optical Q/E zoom & F thermal FLIR."""

    BASE_FOV = 78.0
    MIN_ZOOM = 1.0
    MAX_ZOOM = 10.0
    RECON_SPAWN_STANDOFF_CM = 70000.0  # 700 m standoff: 20 m outside 680 m visual detection perimeter

    def __init__(self, fps_player):
        self.fps = fps_player
        self.rt = fps_player.rt
        self.w_sim = fps_player.w_sim
        self.sx, self.sy, self.sz = fps_player.sx, fps_player.sy, fps_player.sz

        self.drone_act = None
        self.player_body_act = None
        slot_pairs = []
        for a in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.Actor):
            if not a:
                continue
            ts = {str(t) for t in a.tags}
            if "Def_FPS_ReconDrone" in ts:
                self.drone_act = a
            elif "Def_FPS_PlayerBody" in ts:
                self.player_body_act = a
            elif "Def_FPS_CarrierFPV" in ts:
                s_idx = 99
                for t in ts:
                    if t.startswith("CarrierSlot_"):
                        try:
                            s_idx = int(t.split("_", 1)[1])
                        except Exception:
                            pass
                slot_pairs.append((s_idx, a))
        slot_pairs.sort(key=lambda pair: pair[0])
        self.carrier_fpv_actors = [pair[1] for pair in slot_pairs]

        self._pp_vol = None
        self._pp_backup = {}
        self._saved_thermal_mats: List[Tuple[object, int, object]] = []

        self.active = False
        self.deployed = False
        self.x = 25800.0 + self.sx
        self.y = -24800.0 + self.sy
        self.z = 4600.0 + self.sz
        self.vx = 0.0
        self.vy = 0.0
        self.vz = 0.0
        self.yaw = 142.0
        self.pitch = -22.0
        self._last_vp_pitch = self.pitch
        self._last_vp_yaw = self.yaw
        self._last_goggles_vp_pitch = 0.0
        self._last_goggles_vp_yaw = 0.0
        self.agl_m = 45.0
        self.speed_kmh = 0.0
        self.climb_mps = 0.0

        self.target_zoom = 1.0
        self.cur_zoom = 1.0
        self.cur_fov = self.BASE_FOV
        self._zoom_bucket = -1
        self._zoom_sfx_cd = 0.0
        self._last_pc_fov = -1.0

        self.thermal_on = False
        self.rmb_gimbal = False
        self.gimbal_tilting = False
        self.rangefinder_m = 0.0
        self.marked_enemy_id: Optional[str] = None
        self.marked_xyz: Optional[Tuple[float, float, float]] = None
        self.marked_label = ""
        self.marked_timer = 0.0
        self.in_view_targets: List[dict] = []
        self._scan_timer = 0.0
        self._p6_hop_idx = -1
        self._p6_hop_label = ""
        self._loiter_t = 0.0
        self._zoom_q_prev = False
        self._zoom_e_prev = False
        self._standoff_grass_actors = None
        self.hp = 260.0
        self.max_hp = 260.0
        self.under_fire_t = 0.0
        self.hit_flash_t = 0.0
        self.downed_respawn_t = 0.0
        self.last_attacker_ru = ""
        self.bot_enabled = bool(getattr(self.rt, "sandbox_p6_mode", False))
        self.arty = ReconArtilleryFireControl(self)
        self.fpv = ReconFpvKamikazeSystem(self)
        self.bot_ai = MothershipBotAI(self)

    @property
    def fpv_goggles_active(self) -> bool:
        return bool(getattr(self, "fpv", None) and self.fpv.is_goggles_active())

    def reset(self) -> None:
        if getattr(self, "fpv", None):
            self.fpv.reset()
        if self.thermal_on:
            self.set_thermal(False, play_sfx=False)
        self.active = False
        self.deployed = False
        self.rmb_gimbal = False
        self.gimbal_tilting = False
        self._last_vp_pitch = self.pitch
        self._last_vp_yaw = self.yaw
        self._last_goggles_vp_pitch = 0.0
        self._last_goggles_vp_yaw = 0.0
        self.vx = self.vy = self.vz = 0.0
        self.target_zoom = 1.0
        self.cur_zoom = 1.0
        self.cur_fov = self.BASE_FOV
        self._zoom_bucket = -1
        self._last_pc_fov = -1.0
        self._zoom_q_prev = False
        self._zoom_e_prev = False
        self.arty = ReconArtilleryFireControl(self)
        self.hp = 260.0
        self.max_hp = 260.0
        self.bot_enabled = bool(getattr(self.rt, "sandbox_p6_mode", False))
        if getattr(self, "bot_ai", None):
            self.bot_ai.reset()
        self.marked_enemy_id = None
        self.marked_xyz = None
        self.marked_label = ""
        self.marked_timer = 0.0
        self.in_view_targets = []
        self.hp = self.max_hp
        self.under_fire_t = 0.0
        self.hit_flash_t = 0.0
        self.downed_respawn_t = 0.0
        self.last_attacker_ru = ""
        if getattr(self, "arty", None):
            self.arty.reset()
        if self.drone_act:
            self.rt._hide(self.drone_act)
        if self.player_body_act:
            self.rt._hide(self.player_body_act)
        self._set_standoff_grass_hidden(False)
        if getattr(self, "fpv", None):
            self.fpv.reset()
        try:
            self.fps.audio.stop_loop()
        except Exception:
            pass
        self._deploy_at_safe_standoff(is_initial=True)

    def _deploy_at_safe_standoff(self, is_initial: bool = True) -> None:
        """Places the Recon/Mothership Drone exactly 700 m South of the closest P6 combat defender (20 m outside 680 m detection)."""
        if not getattr(self.rt, "sandbox_p6_mode", False):
            return
        cx_r, cy_r, cz_r = -8960.0, 25887.0, 1400.0
        st_x = -8960.0 + self.sx
        gz0 = self.rt._fast_ground_z(st_x, 104000.0 + self.sy)
        st_z = max(gz0 + 15000.0, 16500.0 + self.sz)
        standoff = float(self.RECON_SPAWN_STANDOFF_CM)

        ad_mgr = getattr(self.rt, "air_defense", None)
        inf_mgr = getattr(self.rt, "infantry", None)
        pts = []
        if ad_mgr:
            for m in getattr(ad_mgr, "mounts", []):
                it = m.get("item") or {}
                if not it.get("alive", True):
                    continue
                pts.append((float(it["x"]), float(it["y"]), float(it["z"]) + 155.0, "MOUNT", m))
        if inf_mgr:
            for ag in getattr(inf_mgr, "agents", []):
                if (not ag.get("alive", True)) or ag.get("passive_atgm", False):
                    continue
                pts.append((float(ag["x"]), float(ag["y"]), float(ag["z"]) + 145.0, "AGENT", ag))
                if is_initial or (not ag.get("on_post", False)):
                    ts = (ag.get("item") or {}).get("target_slot")
                    if ts:
                        pts.append((float(ts["x"]), float(ts["y"]), float(ts["z"]) + 145.0, "SLOT", (ag, ts)))

        def _solve_south_y(z_cur):
            by = cy_r + self.sy + 68500.0
            anc = None
            for px, py, pz, kind, ref in pts:
                r2_xz = (st_x - px) ** 2 + (z_cur - pz) ** 2
                if r2_xz < standoff * standoff:
                    cand_y = py + math.sqrt(standoff * standoff - r2_xz)
                    if anc is None or cand_y > by:
                        by = cand_y
                        anc = (kind, ref)
            return by, anc

        best_y, anchor = _solve_south_y(st_z)
        gz = self.rt._fast_ground_z(st_x, best_y)
        if gz + 15000.0 > st_z:
            st_z = gz + 15000.0
            best_y, anchor = _solve_south_y(st_z)

        if is_initial and anchor is not None:
            def _snap_aa_gunner(mnt):
                if (not ad_mgr) or (not inf_mgr):
                    return
                g = ad_mgr._find_gunner_for_mount(mnt["id"])
                if g and g.get("alive", True) and (not g.get("on_post", False)):
                    gx, gy, gz_g = ad_mgr._compute_gunner_stand_xyz(mnt, mnt["aim_yaw"])
                    g["x"], g["y"], g["z"] = gx, gy, gz_g
                    g["yaw"] = float(mnt["aim_yaw"])
                    g["surface"] = str(mnt.get("surface", "roof"))
                    g["bkey"] = str(mnt.get("bkey", ""))
                    g["path"] = []
                    g["path_idx"] = 0
                    g["pending_climb_slot"] = None
                    g["post_descend_slot"] = None
                    g["move_delay"] = 0.0
                    g["state"] = "TAKE_COVER"
                    g["on_post"] = True
                    inf_mgr.set_gunner_mode(g, True)
                    ad_mgr._sync_mount_transform(mnt)
                    r2_g = (st_x - gx) ** 2 + (st_z - (gz_g + 145.0)) ** 2
                    if r2_g < standoff * standoff:
                        return gy + math.sqrt(standoff * standoff - r2_g)
                return None

            kind_a, ref_a = anchor
            if kind_a == "MOUNT":
                ny = _snap_aa_gunner(ref_a)
                if ny is not None and ny > best_y:
                    best_y = ny
            elif kind_a == "SLOT" and inf_mgr:
                ag_a, ts = ref_a
                mid = str(ag_a.get("aa_mount_id") or "")
                if mid and ad_mgr and ad_mgr.mounts_by_id.get(mid):
                    ny = _snap_aa_gunner(ad_mgr.mounts_by_id[mid])
                    if ny is not None and ny > best_y:
                        best_y = ny
                elif not ag_a.get("on_post", False):
                    ag_a["x"] = float(ts["x"])
                    ag_a["y"] = float(ts["y"])
                    ag_a["z"] = float(ts["z"])
                    ag_a["yaw"] = float(ts.get("yaw", -90.0))
                    ag_a["surface"] = str(ts.get("surface", ag_a.get("surface", "ground")))
                    ag_a["bkey"] = str(ts.get("bkey", ag_a.get("bkey", "")))
                    ag_a["path"] = []
                    ag_a["path_idx"] = 0
                    ag_a["pending_climb_slot"] = None
                    ag_a["post_descend_slot"] = None
                    ag_a["move_delay"] = 0.0
                    ag_a["state"] = "TAKE_COVER"
                    ag_a["on_post"] = True
                    inf_mgr._sync_agent_transform(ag_a)

        tx, ty, tz = cx_r + self.sx, cy_r + self.sy, cz_r + self.sz
        self.x, self.y, self.z = st_x, best_y, st_z
        self.vx = self.vy = self.vz = 0.0
        self.yaw = math.degrees(math.atan2(ty - best_y, tx - st_x))
        self.pitch = max(-35.0, min(10.0, math.degrees(math.atan2(tz - st_z, max(1.0, math.hypot(tx - st_x, ty - best_y))))))
        self.target_zoom = 1.0
        self.cur_zoom = 1.0
        self.cur_fov = self._compute_fov(1.0)
        self.agl_m = max(0.0, (self.z - gz) * 0.01)
        self.deployed = True
        self.sync_mothership_visuals()

    def cleanup(self) -> None:
        self.reset()

    def _get_trace_ignores(self) -> list:
        cands = list(self.fps._get_trace_ignores()) + [self.drone_act, self.player_body_act] + list(getattr(self, "carrier_fpv_actors", []))
        return [a for a in cands if a]

    def sync_mothership_visuals(
        self,
        roll_deg: float = 0.0,
        pitch_deg: float = 0.0,
        yaw_deg: Optional[float] = None,
        z_override: Optional[float] = None,
    ) -> None:
        """Shows/hides the hovering Mothership carrier AND its remaining docked rack FPV drones in lockstep."""
        y_cur = float(self.yaw if yaw_deg is None else yaw_deg)
        z_cur = float(self.z if z_override is None else z_override)
        in_overview = bool(getattr(self.fps, "overview_mode", False))
        show_3d = bool(self.deployed) and ((not self.active) or self.fpv_goggles_active or in_overview)

        if self.drone_act:
            if show_3d:
                self.rt._show(self.drone_act)
                self.drone_act.set_actor_location_and_rotation(
                    unreal.Vector(float(self.x), float(self.y), z_cur),
                    unreal.Rotator(float(roll_deg), float(pitch_deg), y_cur),
                    False,
                    True,
                )
            else:
                self.rt._hide(self.drone_act)

        if getattr(self, "fpv", None) and hasattr(self.fpv, "sync_docked_rack_actors"):
            self.fpv.sync_docked_rack_actors(
                show_3d=show_3d,
                mx=float(self.x),
                my=float(self.y),
                mz=z_cur,
                m_roll=float(roll_deg),
                m_pitch=float(pitch_deg),
                m_yaw=y_cur,
            )

    def _sync_player_body_marker(self) -> None:
        if not self.player_body_act:
            return
        if self.active and (not self.fps.overview_mode):
            self.rt._show(self.player_body_act)
            s_yaw = self.fps.yaw + REAL_ASSET_SPECS["SOLDIER_TACTICAL"]["yaw_offset_deg"]
            self.player_body_act.set_actor_location_and_rotation(
                unreal.Vector(self.fps.x, self.fps.y, self.fps.z),
                unreal.Rotator(0.0, 0.0, s_yaw),
                False,
                True,
            )
        else:
            self.rt._hide(self.player_body_act)

    def _get_long_ray_ignores(self) -> list:
        cache = getattr(self, "_cached_long_ray_ignores", None)
        if cache is None:
            base = list(self._get_trace_ignores())
            seen = {id(a) for a in base if a}
            try:
                for act in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.Actor):
                    if not act or id(act) in seen:
                        continue
                    try:
                        if not act.get_actor_enable_collision():
                            continue
                    except Exception:
                        pass
                    nm = str(act.get_name())
                    if nm.startswith("Pripyat_Trees_") or nm.startswith("Pripyat_Grass_"):
                        base.append(act)
                        seen.add(id(act))
            except Exception:
                pass
            cache = base
            self._cached_long_ray_ignores = cache
        return cache

    def _set_standoff_grass_hidden(self, hide_grass: bool) -> None:
        """Hides movable P6 grass sectors during elevated Recon standoff and restores them on foot."""
        if self._standoff_grass_actors is None:
            grass = []
            try:
                for act in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.StaticMeshActor):
                    if not act:
                        continue
                    if not str(act.get_name()).startswith("Pripyat_Grass_S"):
                        continue
                    smc = getattr(act, "static_mesh_component", None)
                    if smc and smc.get_editor_property("mobility") == unreal.ComponentMobility.MOVABLE:
                        grass.append(act)
            except Exception:
                grass = []
            self._standoff_grass_actors = grass
        for g_act in self._standoff_grass_actors:
            if not g_act:
                continue
            if hide_grass:
                self.rt._hide(g_act)
            else:
                self.rt._show(g_act)

    def _update_zoom_cvar(self, force: bool = False) -> None:
        d_p6 = math.hypot(self.x - (-8960.0 + self.sx), self.y - (25887.0 + self.sy))
        is_outer = bool(d_p6 > 210000.0)
        is_standoff = bool(is_outer or (d_p6 >= 42000.0) or (self.agl_m >= 95.0))
        far_standoff = bool(is_outer and self.cur_zoom <= 2.7)
        self._set_standoff_grass_hidden(bool(is_standoff))
        th_flag = 1 if self.thermal_on else 0
        bucket = (int(round(self.cur_zoom * 2.0)), 1 if far_standoff else 0, 1 if is_standoff else 0, th_flag)
        if (not force) and bucket == self._zoom_bucket:
            return
        self._zoom_bucket = bucket
        early_z = 0 if far_standoff else 3
        early_z_mov = 0 if far_standoff else 1
        fol_q = 0 if is_standoff else 1
        eff_q = 0 if is_standoff else 1
        aa_q = 0 if is_standoff else 2
        if far_standoff:
            vdist = 0.34
            lod_scale = 2.00
            shad_q = 0
            shad_dist = 0.0
            fol_lod = 0.25
            scr_pct = 60
            pp_q = 1 if self.thermal_on else 0
        elif is_standoff:
            if self.cur_zoom < 3.5:
                vdist = 0.68
                lod_scale = 1.65
                scr_pct = 72
            else:
                vdist = 0.80
                lod_scale = 0.55
                scr_pct = 84
            shad_q = 0
            shad_dist = 0.0
            fol_lod = 0.28
            pp_q = 1 if self.thermal_on else 0
        elif self.cur_zoom <= 1.8:
            vdist = 0.85
            lod_scale = max(0.35, 1.25 / (max(1.0, self.cur_zoom) ** 0.55))
            shad_q = 1
            shad_dist = 0.30
            fol_lod = 0.75
            scr_pct = 88
            pp_q = 1
        else:
            vdist = min(2.40, 0.85 + 0.22 * (self.cur_zoom - 1.8))
            lod_scale = max(0.35, 1.25 / (max(1.0, self.cur_zoom) ** 0.55))
            shad_q = 1
            shad_dist = 0.30
            fol_lod = 0.75
            scr_pct = 88
            pp_q = 1
        cvars = (
            "r.VSync 0",
            "r.VSyncEditor 0",
            f"r.EarlyZPass {early_z}",
            f"r.EarlyZPassMovable {early_z_mov}",
            f"sg.ShadowQuality {shad_q}",
            f"sg.FoliageQuality {fol_q}",
            f"sg.EffectsQuality {eff_q}",
            f"sg.AntiAliasingQuality {aa_q}",
            f"sg.PostProcessQuality {pp_q}",
            f"r.ViewDistanceScale {vdist:.2f}",
            f"r.StaticMeshLODDistanceScale {lod_scale:.2f}",
            f"r.Shadow.DistanceScale {shad_dist:.2f}",
            "r.Shadow.CSM.MaxCascades 1",
            f"foliage.LODDistanceScale {fol_lod:.2f}",
            f"r.ScreenPercentage {scr_pct}",
            "r.SSR.Quality 0",
            "r.AmbientOcclusionLevels 0",
            "r.MotionBlurQuality 0",
            "r.BloomQuality 0",
            "r.Tonemapper.GrainQuantization 0",
            "r.HZBOcclusion 1",
        )
        for cv in cvars:
            unreal.SystemLibrary.execute_console_command(self.w_sim, cv)

    def mark_under_fire(self, src_ru: str = "ПВО") -> None:
        self.under_fire_t = 1.6
        if src_ru:
            self.last_attacker_ru = str(src_ru)

    def apply_anti_air_hit(self, dmg: float, src_ru: str = "ПВО") -> bool:
        if (not self.deployed) or self.downed_respawn_t > 0.0:
            return False
        self.hp = max(0.0, float(self.hp) - max(0.0, float(dmg)))
        self.under_fire_t = 2.0
        self.hit_flash_t = 0.45
        if src_ru:
            self.last_attacker_ru = str(src_ru)
        if self.hp <= 0.0:
            self.downed_respawn_t = 15.0
            self.deployed = False
            try:
                if hasattr(self.rt, "spawn_artillery_he_explosion"):
                    self.rt.spawn_artillery_he_explosion(
                        (self.x, self.y, self.z), (0.0, 0.0, 1.0), self.z - 200.0, is_bldg_hit=False, scale_mul=0.75
                    )
            except Exception:
                pass
            try:
                self.fps.audio.play("explosion_heavy")
            except Exception:
                pass
            if self.active:
                self.exit(play_sfx=True)
            kf = getattr(self.rt, "kill_feed", None) if self.rt else None
            if kf is not None:
                kf.record_direct_kill(
                    self.last_attacker_ru or "ПВО Р6",
                    "enemy_aa",
                    "RECON",
                    victim_label_override="✖ БПЛА-МАТКА",
                    team="ENEMY",
                    is_hvt=True,
                )
            self.sync_mothership_visuals()
            self.fps.set_banner(f"БПЛА-МАТКА СБИТ ({self.last_attacker_ru})! Новый борт через 15 с", 4.0)
            return True
        return False

    def apply_player_weapon_hit(self, dmg: float, weapon_key: str, attacker_ru: str) -> Tuple[bool, bool]:
        """Applies Player AK-47 or GP-25 hit onto Enemy Mothership; returns (hit_ok, killed)."""
        if (not self.deployed) or self.active or self.downed_respawn_t > 0.0:
            return False, False
        self.hp = max(0.0, float(self.hp) - max(0.0, float(dmg)))
        self.under_fire_t = 2.5
        self.hit_flash_t = 0.45
        self.last_attacker_ru = str(attacker_ru)
        if self.hp <= 0.0:
            self.downed_respawn_t = 18.0
            self.deployed = False
            try:
                if hasattr(self.rt, "spawn_artillery_he_explosion"):
                    self.rt.spawn_artillery_he_explosion(
                        (self.x, self.y, self.z), (0.0, 0.0, 1.0), self.z - 200.0, is_bldg_hit=False, scale_mul=0.90
                    )
            except Exception:
                pass
            try:
                self.fps.audio.play("explosion_heavy")
            except Exception:
                pass
            kf = getattr(self.rt, "kill_feed", None) if self.rt else None
            if kf is not None:
                kf.record_direct_kill(
                    str(attacker_ru),
                    str(weapon_key),
                    "ENEMY_MOTHERSHIP",
                    victim_label_override="✖ БПЛА-МАТКА (ИИ)",
                    team="FRIENDLY",
                    badge="СБИТ!",
                    is_hvt=True,
                )
            self.sync_mothership_visuals()
            self.fps.set_banner("✔ БПЛА-МАТКА (ИИ) СБИТ! Новый борт через 18 с", 4.5)
            return True, True
        return True, False

    def enter(self) -> None:
        if self.active:
            return
        if self.downed_respawn_t > 0.0:
            self.fps.set_banner(f"БПЛА СБИТ! ПОВТОРНЫЙ ВЗЛЁТ ЧЕРЕЗ {self.downed_respawn_t:.0f} С", 1.8)
            return
        self.fps.overview_mode = False
        self.fps.mouse_locked = True
        self.fps._prev_cursor_xy = None
        self.fps.ads = False
        self.fps.ads_alpha = 0.0
        self.rmb_gimbal = False
        self._zoom_q_prev = False
        self._zoom_e_prev = False
        if getattr(self, "arty", None) is None:
            self.arty = ReconArtilleryFireControl(self)
        self.active = True

        if not self.deployed:
            self.x = self.fps.x
            self.y = self.fps.y
            gz = self.rt._fast_ground_z(self.x, self.y)
            self.z = min(16000.0 + self.sz, max(gz + 4200.0, 4500.0 + self.sz))
            self.vx = self.vy = self.vz = 0.0
            self.yaw = self.fps.yaw
            self.pitch = -22.0
            self.deployed = True

        self.fps._show_viewmodel(False)
        self.sync_mothership_visuals()
        self._sync_player_body_marker()
        self.fps.ensure_camera_pilot(True, force=True)
        try:
            unreal.EditorLevelLibrary.editor_set_game_view(True)
        except Exception:
            pass
        self._zoom_bucket = -1
        self._last_pc_fov = -1.0
        self._update_zoom_cvar(force=True)
        self._apply_camera()
        self.fps.audio.play("recon_link_on")
        self.fps.audio.set_loop("recon_hover_loop")
        self.fps.set_banner("ДРОН-МАТКА (12 FPV): WASD Полёт | Q/E Зум | F ИК | [K] Залп роя FPV | [3] Очки 4:3 | ЛКМ Арта", 3.5)

    def exit(self, play_sfx: bool = True) -> None:
        if not self.active:
            return
        if getattr(self, "fpv", None) and self.fpv.is_goggles_active():
            self.fpv.exit_goggles(play_sfx=False, keep_static=False)
        if self.thermal_on:
            self.set_thermal(False, play_sfx=False)
        try:
            self.fps.audio.stop_loop()
            if play_sfx:
                self.fps.audio.play("recon_link_off")
            self.fps.audio.set_loop("war_city_ambience_loop")
        except Exception:
            pass
        self.active = False
        self.rmb_gimbal = False
        self._set_standoff_grass_hidden(False)
        self._sync_player_body_marker()
        self.sync_mothership_visuals()
        if self.fps.fps_cam and self.fps.fps_cam.camera_component:
            self.fps.fps_cam.camera_component.set_field_of_view(86.0)
            self.fps.fps_cam.camera_component.set_editor_property("post_process_blend_weight", 0.0)
        get_viewport_fov_driver().apply_fov(86.0, update_stored=True)
        self.fps._update_render_profile(force=True)
        if not self.fps.overview_mode:
            self.fps._show_viewmodel(True)
            self.fps.ensure_camera_pilot(True, force=True)
            self.fps._sync_camera_and_viewmodel(0.016)
        self.fps.set_banner("Возврат к бойцу [АК-47] (Дрон-матка завис с подвесом FPV)", 2.0)

    def toggle(self) -> None:
        if self.active:
            self.exit(play_sfx=True)
        else:
            self.enter()

    def redeploy_above_soldier(self) -> None:
        self.x = self.fps.x
        self.y = self.fps.y
        gz = self.rt._fast_ground_z(self.x, self.y)
        self.z = min(16000.0 + self.sz, max(gz + 4200.0, 4500.0 + self.sz))
        self.vx = self.vy = self.vz = 0.0
        self.yaw = self.fps.yaw
        self.pitch = -24.0
        self.deployed = True
        self._apply_camera()
        self.fps.audio.play("recon_link_on")
        self.fps.set_banner("БПЛА возвращён в точку над бойцом!", 2.0)

    def _find_pp_volume(self):
        if self._pp_vol:
            return self._pp_vol
        fr_ppv = getattr(self.rt, "frontline_ppv", None)
        if fr_ppv:
            self._pp_vol = fr_ppv
        else:
            vols = unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.PostProcessVolume)
            for pv in vols:
                if pv:
                    try:
                        if pv.get_editor_property("unbound"):
                            self._pp_vol = pv
                            break
                    except Exception:
                        pass
            if (not self._pp_vol) and vols:
                self._pp_vol = vols[0]
        if self._pp_vol:
            pps = self._pp_vol.get_editor_property("settings")
            for prop in (
                "override_color_saturation",
                "color_saturation",
                "override_color_contrast",
                "color_contrast",
                "override_color_gamma",
                "color_gamma",
                "override_color_gain_shadows",
                "color_gain_shadows",
                "override_color_gain_highlights",
                "color_gain_highlights",
                "override_scene_color_tint",
                "scene_color_tint",
                "override_film_slope",
                "film_slope",
                "override_film_toe",
                "film_toe",
                "override_bloom_intensity",
                "bloom_intensity",
                "override_auto_exposure_bias",
                "auto_exposure_bias",
                "override_vignette_intensity",
                "vignette_intensity",
                "override_grain_intensity",
                "grain_intensity",
            ):
                try:
                    raw_v = pps.get_editor_property(prop)
                    if isinstance(raw_v, unreal.Vector4):
                        self._pp_backup[prop] = ("V4", float(raw_v.x), float(raw_v.y), float(raw_v.z), float(raw_v.w))
                    elif isinstance(raw_v, unreal.LinearColor):
                        self._pp_backup[prop] = ("LC", float(raw_v.r), float(raw_v.g), float(raw_v.b), float(raw_v.a))
                    elif isinstance(raw_v, bool):
                        self._pp_backup[prop] = bool(raw_v)
                    else:
                        self._pp_backup[prop] = float(raw_v)
                except Exception:
                    pass
        return self._pp_vol

    def _apply_pp_props(self, pps, props: dict) -> None:
        for k, v in props.items():
            try:
                if isinstance(v, tuple) and v:
                    if v[0] == "V4":
                        v = unreal.Vector4(v[1], v[2], v[3], v[4])
                    elif v[0] == "LC":
                        v = unreal.LinearColor(v[1], v[2], v[3], v[4])
                pps.set_editor_property(k, v)
            except Exception:
                pass

    def _warm_actors_for_thermal(self) -> list:
        pools = (
            self.rt.pool_soldier
            + self.rt.pool_btr
            + self.rt.pool_ugv
            + self.rt.pool_usv
            + self.rt.pool_boat
            + self.rt.pool_arty_truck
            + self.rt.pool_fpv
            + list(getattr(self, "carrier_fpv_actors", []))
            + self.rt.pool_loiter
            + self.rt.pool_leader
            + self.rt.pool_general
            + list(getattr(self.rt, "pool_flare_cores", []))
            + list(getattr(self.rt, "pool_flare_rays_a", []))
            + list(getattr(self.rt, "pool_flare_rays_b", []))
            + list(getattr(self.rt, "sk_pool", []))
        )
        if getattr(self.rt, "sandbox_p6_mode", False):
            for a in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.Actor):
                if a and ({"P6Sandbox", "P6_SoldierSK"} & {str(t) for t in a.tags}):
                    pools.append(a)
        if self.player_body_act:
            pools.append(self.player_body_act)
        return [a for a in pools if a]

    def set_thermal(self, enable: bool, play_sfx: bool = True) -> None:
        want = bool(enable)
        if want == self.thermal_on:
            return
        self.thermal_on = want
        ppv = self._find_pp_volume()
        cam_c = self.fps.fps_cam.camera_component if self.fps.fps_cam else None

        if want:
            th_props = {
                "override_color_saturation": True,
                "color_saturation": unreal.Vector4(0.0, 0.0, 0.0, 1.0),
                "override_color_contrast": True,
                "color_contrast": unreal.Vector4(1.38, 1.38, 1.38, 1.0),
                "override_color_gamma": True,
                "color_gamma": unreal.Vector4(0.84, 0.87, 0.85, 1.0),
                "override_scene_color_tint": True,
                "scene_color_tint": unreal.LinearColor(0.90, 0.98, 0.94, 1.0),
                "override_auto_exposure_bias": True,
                "auto_exposure_bias": 0.55,
                "override_vignette_intensity": True,
                "vignette_intensity": 0.55,
                "override_grain_intensity": False,
                "grain_intensity": 0.0,
            }
            if ppv:
                pps_v = ppv.get_editor_property("settings")
                self._apply_pp_props(pps_v, th_props)
                ppv.set_editor_property("settings", pps_v)
            if cam_c:
                pps_c = cam_c.get_editor_property("post_process_settings")
                self._apply_pp_props(pps_c, th_props)
                cam_c.set_editor_property("post_process_settings", pps_c)
                cam_c.set_editor_property("post_process_blend_weight", 1.0)

            hot_mat = self.fps.tracer_mat
            if hot_mat and (not self._saved_thermal_mats):
                seen_smc = set()
                for act in self._warm_actors_for_thermal():
                    for cmp_c in act.get_components_by_class(unreal.StaticMeshComponent):
                        if not cmp_c or cmp_c in seen_smc:
                            continue
                        seen_smc.add(cmp_c)
                        n_m = int(cmp_c.get_num_materials())
                        for mi in range(n_m):
                            om = cmp_c.get_material(mi)
                            self._saved_thermal_mats.append((cmp_c, mi, om))
                            cmp_c.set_material(mi, hot_mat)
                    for cmp_s in act.get_components_by_class(unreal.SkeletalMeshComponent):
                        if not cmp_s or cmp_s in seen_smc:
                            continue
                        seen_smc.add(cmp_s)
                        n_m = int(cmp_s.get_num_materials())
                        for mi in range(n_m):
                            om = cmp_s.get_material(mi)
                            self._saved_thermal_mats.append((cmp_s, mi, om))
                            cmp_s.set_material(mi, hot_mat)
            self._update_zoom_cvar(force=True)
            if play_sfx:
                self.fps.audio.play("recon_thermal_on")
            self.fps.set_banner("ТЕПЛОВИЗОР ИК (БЕЛЫЙ ГОРЯЧИЙ) ВКЛ", 1.5)
        else:
            for cmp_c, mi, om in self._saved_thermal_mats:
                try:
                    if cmp_c and om:
                        cmp_c.set_material(mi, om)
                except Exception:
                    pass
            self._saved_thermal_mats.clear()

            if ppv and self._pp_backup:
                pps_v = ppv.get_editor_property("settings")
                self._apply_pp_props(pps_v, self._pp_backup)
                ppv.set_editor_property("settings", pps_v)
            if cam_c:
                if self._pp_backup:
                    pps_c = cam_c.get_editor_property("post_process_settings")
                    self._apply_pp_props(pps_c, self._pp_backup)
                    cam_c.set_editor_property("post_process_settings", pps_c)
                cam_c.set_editor_property("post_process_blend_weight", 0.0)
            self._update_zoom_cvar(force=True)
            if play_sfx:
                self.fps.audio.play("recon_thermal_off")
            self.fps.set_banner("ДНЕВНАЯ ОПТИЧЕСКАЯ КАМЕРА", 1.5)

    def _compute_fov(self, zoom: float) -> float:
        tan_h = math.tan(math.radians(0.5 * self.BASE_FOV)) / max(self.MIN_ZOOM, min(self.MAX_ZOOM, zoom))
        return 2.0 * math.degrees(math.atan(tan_h))

    def _apply_camera(self) -> None:
        self.cur_fov = self._compute_fov(self.cur_zoom)
        eye_loc = unreal.Vector(self.x, self.y, self.z)
        eye_rot = unreal.Rotator(0.0, self.pitch, self.yaw)
        if self.fps.fps_cam:
            self.fps.fps_cam.set_actor_location_and_rotation(eye_loc, eye_rot, False, True)
            if self.fps.fps_cam.camera_component:
                self.fps.fps_cam.camera_component.set_field_of_view(self.cur_fov)
        drv = get_viewport_fov_driver()
        if not drv.apply_camera_pose(self.x, self.y, self.z, self.pitch, self.yaw, 0.0):
            unreal.EditorLevelLibrary.set_level_viewport_camera_info(eye_loc, eye_rot)
        self._last_vp_pitch = float(self.pitch)
        self._last_vp_yaw = float(self.yaw)
        drv.apply_fov(self.cur_fov, update_stored=True)
        if self.fps.pc and abs(self.cur_fov - self._last_pc_fov) > 0.05:
            try:
                self.fps.pc.fov(self.cur_fov)
            except Exception:
                pass
            self._last_pc_fov = self.cur_fov

    def _current_vfov_and_aspect(self) -> Tuple[float, float]:
        _, asp = get_viewport_fov_driver().get_perspective_fov_and_aspect()
        aspect = max(1.0, min(3.6, float(asp)))
        vfov = 2.0 * math.degrees(math.atan(math.tan(math.radians(0.5 * self.cur_fov)) / aspect))
        return (vfov, aspect)

    def _cam_basis(self):
        yr = math.radians(self.yaw)
        pr = math.radians(self.pitch)
        cy, sy = math.cos(yr), math.sin(yr)
        cp, sp = math.cos(pr), math.sin(pr)
        fwd = (cy * cp, sy * cp, sp)
        rgt = (-sy, cy, 0.0)
        up = (
            fwd[1] * rgt[2] - fwd[2] * rgt[1],
            fwd[2] * rgt[0] - fwd[0] * rgt[2],
            fwd[0] * rgt[1] - fwd[1] * rgt[0],
        )
        return fwd, rgt, up

    def _update_rangefinder_and_targets(self) -> None:
        cf, cr, cu = self._cam_basis()
        cpos = (self.x, self.y, self.z)
        max_d = 185000.0
        end_v = unreal.Vector(self.x + cf[0] * max_d, self.y + cf[1] * max_d, self.z + cf[2] * max_d)
        h = unreal.SystemLibrary.line_trace_single(
            self.w_sim,
            unreal.Vector(self.x, self.y, self.z),
            end_v,
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False,
            self._get_long_ray_ignores(),
            unreal.DrawDebugTrace.NONE,
            True,
        )
        if h:
            hp = h.to_tuple()[5]
            self.rangefinder_m = math.sqrt((hp.x - self.x) ** 2 + (hp.y - self.y) ** 2 + (hp.z - self.z) ** 2) * 0.01
        else:
            self.rangefinder_m = 1850.0
        # Bounding boxes on Recon HUD are supplied purely by pixel-based YOLOv8 in `fps_hud_overlay.py`
        self.in_view_targets = []

    def orbit_hop_p6(self) -> None:
        """Cycles Recon Drone across all 17 P6 buildings (#1..#13 + 4 pink landmarks) for easy manual fly-around."""
        import p6_sandbox_setup as _p6s
        targets = []
        for _num, bk, _cls_nm, desc in _p6s.P6_USER_HOUSES:
            targets.append((bk, desc, _num <= 3))
        for bk, _cls_nm, desc in _p6s.P6_KEY_LANDMARKS:
            targets.append((bk, desc, False))
        if not targets:
            return
        self._p6_hop_idx = (self._p6_hop_idx + 1) % len(targets)
        bk, desc, is_tall = targets[self._p6_hop_idx]
        bi = self.rt.destr_eng.all_coords.get(bk)
        if not bi:
            return
        bcx, bcy, bgz = bi["building_center_ue4_cm"]
        tx = float(bcx) + self.sx
        ty = float(bcy) + self.sy
        rz = float(self.rt.bldg_roof_z.get(bk, bgz + 2400.0)) + self.sz
        ang = math.radians(38.0 + (self._p6_hop_idx % 5) * 42.0)
        dist_cm = 7200.0 if is_tall else 6400.0
        alt_above = 2400.0 if is_tall else 2800.0
        self.x = tx + math.cos(ang) * dist_cm
        self.y = ty + math.sin(ang) * dist_cm
        self.z = max(self.rt._fast_ground_z(self.x, self.y) + 2800.0, rz + alt_above)
        self.vx = self.vy = self.vz = 0.0
        dx, dy, dz = tx - self.x, ty - self.y, (0.5 * (float(bgz) + self.sz + rz)) - self.z
        self.yaw = math.degrees(math.atan2(dy, dx))
        self.pitch = max(-62.0, min(-14.0, -math.degrees(math.atan2(-dz, max(1.0, math.hypot(dx, dy))))))
        self.target_zoom = 1.0
        self.cur_zoom = 1.0
        self._p6_hop_label = desc
        self._update_zoom_cvar(force=True)
        self._apply_camera()
        self.fps.set_banner(f"ОБЛЁТ Р6 [F9]: {desc}  |  [F7] Снимок  •  [F8] Авто-серия", 3.5)

    def mark_reticle_target(self) -> bool:
        cf, cr, cu = self._cam_basis()
        cpos = (self.x, self.y, self.z)
        vfov, aspect = self._current_vfov_and_aspect()
        pool_e = list(self.rt.enemies) + ([self.rt.general_unit] if self.rt.general_unit else [])
        best_e = None
        best_err = 0.045
        for e in pool_e:
            proj = Ue4ImuAcroGuidance.project_world_to_cam((e["x"], e["y"], e["z"] + 40.0), cpos, cf, cr, cu, vfov_deg=vfov, aspect=aspect)
            if proj is None:
                continue
            nx, ny, dist_m = proj
            if dist_m > 1850.0:
                continue
            err = math.hypot(nx, ny)
            if err < best_err:
                best_err = err
                best_e = e

        self.fps.audio.play("recon_mark")
        if best_e:
            self.marked_enemy_id = best_e["id"]
            self.marked_xyz = (best_e["x"], best_e["y"], best_e["z"])
            self.marked_label = _KIND_RU.get(best_e["kind"], best_e["kind"])
            self.marked_timer = 12.0
            self.rt._log(f"[БПЛА-Разведчик] Цель отмечена лазером: {self.marked_label} ({self.rangefinder_m:.0f} м)")
            self.fps.set_banner(f"ЛАЗЕРНАЯ МЕТКА: {self.marked_label} ({self.rangefinder_m:.0f} м)", 2.2)
            return True

        end_v = unreal.Vector(self.x + cf[0] * 185000.0, self.y + cf[1] * 185000.0, self.z + cf[2] * 185000.0)
        h = unreal.SystemLibrary.line_trace_single(
            self.w_sim,
            unreal.Vector(self.x, self.y, self.z),
            end_v,
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False,
            self._get_long_ray_ignores(),
            unreal.DrawDebugTrace.NONE,
            True,
        )
        if h:
            hp = h.to_tuple()[5]
            self.marked_enemy_id = None
            self.marked_xyz = (float(hp.x), float(hp.y), float(hp.z))
            self.marked_label = f"КВАДРАТ {int(round(self.rangefinder_m))}м"
            self.marked_timer = 10.0
            self.fps.set_banner(f"ТОЧКА НАВЕДЕНИЯ: {self.rangefinder_m:.0f} м", 2.0)
            return True
        return False

    def call_artillery_or_mark(self, force_artillery: bool = False) -> bool:
        """Calls realistic battery fire if YOLOv8 locked one of the 5 P6 tactical classes (never allowed on bare buildings)."""
        if force_artillery or getattr(self.rt, "sandbox_p6_mode", False) or self.arty.has_valid_yolo_lock():
            res = self.arty.request_fire_mission()
            return bool(res.get("ok"))
        return self.mark_reticle_target()

    def step_flight(
        self,
        dt: float,
        fwd: float = 0.0,
        rgt: float = 0.0,
        spr: bool = False,
        mouse_dx: float = 0.0,
        mouse_up: float = 0.0,
        climb_up: bool = False,
        climb_dn: bool = False,
        zoom_in: bool = False,
        zoom_out: bool = False,
        rmb_hold: bool = False,
        tilt_pitch_dir: float = 0.0,
        slate_pitch_delta: float = 0.0,
    ) -> None:
        dt = min(0.05, max(0.001, float(dt)))
        if self.under_fire_t > 0.0:
            self.under_fire_t = max(0.0, self.under_fire_t - dt)
        if self.hit_flash_t > 0.0:
            self.hit_flash_t = max(0.0, self.hit_flash_t - dt)
        if self._zoom_sfx_cd > 0.0:
            self._zoom_sfx_cd = max(0.0, self._zoom_sfx_cd - dt)
        if self.marked_timer > 0.0:
            self.marked_timer = max(0.0, self.marked_timer - dt)
            if self.marked_timer <= 0.0:
                self.marked_enemy_id = None
                self.marked_xyz = None
                self.marked_label = ""

        # 1) Real Optical Zoom (Q / E — tap step + smooth hold)
        if zoom_in and (not zoom_out):
            if self.target_zoom < (self.MAX_ZOOM - 0.05) and self._zoom_sfx_cd <= 0.0:
                self.fps.audio.play("recon_zoom_in")
                self._zoom_sfx_cd = 0.28
            if not self._zoom_e_prev:
                self.target_zoom = min(self.MAX_ZOOM, self.target_zoom * 1.25)
            self.target_zoom = min(self.MAX_ZOOM, self.target_zoom * (1.0 + 1.85 * dt))
        elif zoom_out and (not zoom_in):
            if self.target_zoom > (self.MIN_ZOOM + 0.05) and self._zoom_sfx_cd <= 0.0:
                self.fps.audio.play("recon_zoom_out")
                self._zoom_sfx_cd = 0.28
            if not self._zoom_q_prev:
                self.target_zoom = max(self.MIN_ZOOM, self.target_zoom / 1.25)
            self.target_zoom = max(self.MIN_ZOOM, self.target_zoom / (1.0 + 1.85 * dt))
        self._zoom_e_prev = bool(zoom_in)
        self._zoom_q_prev = bool(zoom_out)
        self.cur_zoom += (self.target_zoom - self.cur_zoom) * min(1.0, 12.0 * dt)
        self.cur_fov = self._compute_fov(self.cur_zoom)

        # 2) Yaw + Altitude Climb/Descend (Gimbal tilt via RMB/MMB/Alt + Mouse Up/Down or Arrows/Z/X/PgUp/PgDn)
        zoom_sens = self.cur_fov / self.BASE_FOV
        pitch_sens = max(0.35, zoom_sens)
        self.rmb_gimbal = bool(rmb_hold)
        self.yaw = (self.yaw + float(mouse_dx) * 0.16 * zoom_sens) % 360.0
        if rmb_hold:
            if abs(mouse_up) > 1e-4:
                self.pitch = max(-85.0, min(35.0, self.pitch + float(mouse_up) * 0.14 * pitch_sens))
            elif abs(slate_pitch_delta) > 1e-4:
                self.pitch = max(-85.0, min(35.0, self.pitch + float(slate_pitch_delta) * pitch_sens))
        else:
            if abs(mouse_up) > 1e-4:
                alt_scale = 1.0 / (self.cur_zoom ** 0.35)
                self.vz += float(mouse_up) * 28.0 * alt_scale
        if abs(tilt_pitch_dir) > 1e-4:
            self.pitch = max(-85.0, min(35.0, self.pitch + float(tilt_pitch_dir) * 56.0 * pitch_sens * dt))
        self.gimbal_tilting = bool(rmb_hold or abs(tilt_pitch_dir) > 1e-4)

        key_vz = ((1.0 if climb_up else 0.0) - (1.0 if climb_dn else 0.0)) * 1450.0
        self.vz += (key_vz - self.vz) * min(1.0, 5.5 * dt)
        self.vz = max(-2400.0, min(2400.0, self.vz))

        # 3) Horizontal WASD thrust with smooth quadrotor inertia (distance-adaptive Shift transit over >3.5 km)
        if spr:
            if getattr(self.rt, "sandbox_p6_mode", False):
                d_p6 = math.hypot(self.x - (-8960.0 + self.sx), self.y - (25887.0 + self.sy))
                u_d = max(0.0, min(1.0, (d_p6 - 65000.0) / 155000.0))
                spd_xy = 3600.0 + (15500.0 - 3600.0) * u_d
            else:
                spd_xy = 3600.0
        else:
            spd_xy = 1900.0
        yr = math.radians(self.yaw)
        fx, fy = math.cos(yr), math.sin(yr)
        rx, ry = -fy, fx
        mx = fx * float(fwd) + rx * float(rgt)
        my = fy * float(fwd) + ry * float(rgt)
        mlen = math.hypot(mx, my)
        if mlen > 1e-4:
            mx /= mlen
            my /= mlen
            wish_vx, wish_vy = mx * spd_xy, my * spd_xy
        else:
            wish_vx, wish_vy = 0.0, 0.0

        self.vx += (wish_vx - self.vx) * min(1.0, 7.5 * dt)
        self.vy += (wish_vy - self.vy) * min(1.0, 7.5 * dt)

        # 4) 3D swept collision against buildings/ground
        dx_s, dy_s, dz_s = self.vx * dt, self.vy * dt, self.vz * dt
        ignores = self._get_trace_ignores()
        ab = getattr(self.rt, "arch_breach", None)
        if abs(dx_s) + abs(dy_s) + abs(dz_s) > 0.1:
            hw = unreal.SystemLibrary.sphere_trace_single(
                self.w_sim,
                unreal.Vector(self.x, self.y, self.z),
                unreal.Vector(self.x + dx_s, self.y + dy_s, self.z + dz_s),
                85.0,
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False,
                ignores,
                unreal.DrawDebugTrace.NONE,
                True,
            )
            if hw:
                ht = hw.to_tuple()
                hp = ht[5]
                if not (ab and ab.passable(hp.x, hp.y, hp.z)):
                    hn = ht[7]
                    nx_n, ny_n, nz_n = float(hn.x), float(hn.y), float(hn.z)
                    dot = dx_s * nx_n + dy_s * ny_n + dz_s * nz_n
                    if dot < 0.0:
                        dx_s -= nx_n * dot
                        dy_s -= ny_n * dot
                        dz_s -= nz_n * dot
                    self.vx *= 0.45
                    self.vy *= 0.45

        nx = max(-465000.0 + self.sx, min(465000.0 + self.sx, self.x + dx_s))
        ny = max(-465000.0 + self.sy, min(465000.0 + self.sy, self.y + dy_s))
        gz = self.rt._fast_ground_z(nx, ny)
        min_z = max(gz + 165.0, RIVER_Z_CM + self.sz + 180.0)
        max_z = 110000.0 + self.sz
        nz = max(min_z, min(max_z, self.z + dz_s))
        if nz <= min_z + 1.0 and self.vz < 0.0:
            self.vz = 0.0
        elif nz >= max_z - 1.0 and self.vz > 0.0:
            self.vz = 0.0

        self.x, self.y, self.z = nx, ny, nz
        self.agl_m = max(0.0, (self.z - gz) * 0.01)
        self.speed_kmh = math.sqrt(self.vx * self.vx + self.vy * self.vy + self.vz * self.vz) * 0.036
        self.climb_mps = self.vz * 0.01

        thrust_mag = math.hypot(self.vx, self.vy) + abs(self.vz) * 1.2
        self.fps.audio.set_loop("recon_flight_loop" if thrust_mag > 650.0 else "recon_hover_loop")

        self._update_zoom_cvar(force=False)
        self._apply_camera()
        self._sync_player_body_marker()
        self.sync_mothership_visuals()

        self._scan_timer += dt
        if self._scan_timer >= 0.08:
            self._scan_timer = 0.0
            self._update_rangefinder_and_targets()
        self.arty.tick(dt)
        if getattr(self, "fpv", None):
            self.fpv.tick(dt)

    def step_active(self, dt: float, is_fg: bool, win_rc, fwd: float, rgt: float, spr: bool) -> None:
        if getattr(self, "fpv", None) and self.fpv.is_goggles_active():
            self.fps._set_cursor_hidden(bool(is_fg and self.fps.mouse_locked))
            mouse_dx = 0.0
            mouse_up = 0.0
            rmb_hold = False
            f6_edge = False
            if is_fg:
                rmb_hold = _key_down(0x02)
                f6_edge = self.fps._edge_any(0x75, 0x52)  # [F6] or [R] Toggle AI Terminal Homing
                lmb_edge = self.fps._edge(0x01)
                if (not self.fps.mouse_locked) and lmb_edge and win_rc:
                    pt_c = _POINT()
                    _U32.GetCursorPos(ctypes.byref(pt_c))
                    in_vp = (win_rc[0] + 45 < pt_c.x < win_rc[2] - 45) and (win_rc[1] + 105 < pt_c.y < win_rc[3] - 45)
                    if self.fps._was_fg and in_vp:
                        self.fps.mouse_locked = True
                        self.fps._prev_cursor_xy = None
                if self.fps.mouse_locked and win_rc:
                    cx = (win_rc[0] + win_rc[2]) // 2
                    cy = (win_rc[1] + win_rc[3]) // 2
                    pt = _POINT()
                    _U32.GetCursorPos(ctypes.byref(pt))
                    if self.fps._prev_cursor_xy is not None:
                        mouse_dx = float(pt.x - cx)
                        mouse_up = float(-(pt.y - cy))
                    if rmb_hold and abs(mouse_dx) < 0.5 and abs(mouse_up) < 0.5:
                        vp_info = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
                        if vp_info and vp_info[1] is not None:
                            sl_dp = float(vp_info[1].pitch) - float(self._last_goggles_vp_pitch)
                            sl_dy = ((float(vp_info[1].yaw) - float(self._last_goggles_vp_yaw) + 180.0) % 360.0) - 180.0
                            if abs(sl_dp) > 0.005:
                                mouse_up = max(-75.0, min(75.0, sl_dp / 0.15))
                            if abs(sl_dy) > 0.005:
                                mouse_dx = max(-90.0, min(90.0, sl_dy / 0.16))
                    if pt.x != cx or pt.y != cy:
                        _U32.SetCursorPos(cx, cy)
                    self.fps._prev_cursor_xy = (cx, cy)
            self.fpv.step_goggles_input(dt, fwd, rgt, spr, mouse_dx, mouse_up, rmb_hold, f6_edge)
            self._sync_player_body_marker()
            self.sync_mothership_visuals()
            self.arty.tick(dt)
            self.fpv.tick(dt)
            return

        self.fps._set_cursor_hidden(bool(is_fg and self.fps.mouse_locked))
        mouse_dx = 0.0
        mouse_up = 0.0
        climb_up = False
        climb_dn = False
        zoom_in = False
        zoom_out = False
        rmb_hold = False
        alt_or_mmb = False
        tilt_dir = 0.0
        slate_pitch_delta = 0.0

        if is_fg:
            climb_up = _key_down(0x20)
            climb_dn = _key_down(0xA2) or _key_down(0x11)
            zoom_in = _key_down(0x45)
            zoom_out = _key_down(0x51)
            rmb_hold = _key_down(0x02)
            alt_or_mmb = _key_down(0x04) or _key_down(0x12) or _key_down(0xA4)
            tilt_dir = (
                (1.0 if (_key_down(0x26) or _key_down(0x58) or _key_down(0x21)) else 0.0)
                - (1.0 if (_key_down(0x28) or _key_down(0x5A) or _key_down(0x22)) else 0.0)
            )

            if self.fps._edge(0x46):  # [F] Toggle FLIR Thermal
                self.set_thermal(not self.thermal_on, play_sfx=True)
            if self.fps._edge(0x43):  # [C] Recall drone above soldier
                self.redeploy_above_soldier()
            if self.fps._edge(0x78) and getattr(self.rt, "sandbox_p6_mode", False):  # [F9] Next P6 house
                self.orbit_hop_p6()
            g_arty_edge = self.fps._edge(0x47)  # [G] Call Artillery
            k_fpv_edge = self.fps._edge(0x4B)   # [K] Autonomous FPV Kamikaze Launch

            lmb_edge = self.fps._edge(0x01)
            relocked_now = False
            if (not self.fps.mouse_locked) and lmb_edge and win_rc:
                pt_c = _POINT()
                _U32.GetCursorPos(ctypes.byref(pt_c))
                in_vp = (win_rc[0] + 45 < pt_c.x < win_rc[2] - 45) and (win_rc[1] + 105 < pt_c.y < win_rc[3] - 45)
                if self.fps._was_fg and in_vp:
                    self.fps.mouse_locked = True
                    self.fps._prev_cursor_xy = None
                    relocked_now = True
                    self.fps.set_banner("Управление БПЛА-Разведчиком ([Tab] освободить мышь)", 1.5)

            if self.fps.mouse_locked and win_rc:
                cx = (win_rc[0] + win_rc[2]) // 2
                cy = (win_rc[1] + win_rc[3]) // 2
                pt = _POINT()
                _U32.GetCursorPos(ctypes.byref(pt))
                if self.fps._prev_cursor_xy is not None:
                    mouse_dx = float(pt.x - cx)
                    mouse_up = float(-(pt.y - cy))
                if rmb_hold:
                    vp_info = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
                    if vp_info and vp_info[1] is not None:
                        sl_dp = float(vp_info[1].pitch) - float(self._last_vp_pitch)
                        sl_dy = ((float(vp_info[1].yaw) - float(self._last_vp_yaw) + 180.0) % 360.0) - 180.0
                        if abs(mouse_up) < 0.5 and abs(sl_dp) > 0.005:
                            slate_pitch_delta = max(-12.0, min(12.0, sl_dp))
                        if abs(mouse_dx) < 0.5 and abs(sl_dy) > 0.005:
                            self.yaw = (self.yaw + max(-15.0, min(15.0, sl_dy))) % 360.0
                if pt.x != cx or pt.y != cy:
                    _U32.SetCursorPos(cx, cy)
                self.fps._prev_cursor_xy = (cx, cy)
                if lmb_edge and (not relocked_now):
                    self.call_artillery_or_mark(force_artillery=False)
            if g_arty_edge:
                self.call_artillery_or_mark(force_artillery=True)
            if k_fpv_edge and getattr(self, "fpv", None):
                self.fpv.launch_from_recon(enter_goggles=False)

        self.step_flight(
            dt,
            fwd=fwd,
            rgt=rgt,
            spr=spr,
            mouse_dx=mouse_dx,
            mouse_up=mouse_up,
            climb_up=climb_up,
            climb_dn=climb_dn,
            zoom_in=zoom_in,
            zoom_out=zoom_out,
            rmb_hold=bool(rmb_hold or alt_or_mmb),
            tilt_pitch_dir=tilt_dir,
            slate_pitch_delta=slate_pitch_delta,
        )

    def step_idle_loiter(self, dt: float) -> None:
        dt_f = min(0.05, max(0.001, float(dt)))
        if self.downed_respawn_t > 0.0:
            self.downed_respawn_t = max(0.0, self.downed_respawn_t - dt_f)
            if self.downed_respawn_t <= 0.0:
                self.hp = self.max_hp
                self.under_fire_t = 0.0
                self.hit_flash_t = 0.0
                ad_mgr = getattr(self.rt, "air_defense", None)
                if ad_mgr:
                    if hasattr(ad_mgr, "expire_all_flares"):
                        ad_mgr.expire_all_flares()
                    if getattr(ad_mgr, "active_tracers", None):
                        for tr in ad_mgr.active_tracers:
                            if tr.get("act"):
                                try:
                                    self.rt._hide(tr["act"])
                                except Exception:
                                    pass
                        ad_mgr.active_tracers = []
                self._deploy_at_safe_standoff(is_initial=False)
                if getattr(self, "fpv", None):
                    self.fpv.reset()
                if getattr(self, "bot_ai", None):
                    self.bot_ai.next_arty_t = self.bot_ai.sim_time + 5.0
                    self.bot_ai.next_fpv_t = self.bot_ai.sim_time + 8.5
                self.fps.set_banner("НОВЫЙ БПЛА-МАТКА НА РУБЕЖЕ 700 М (20 М ДО ОБНАРУЖЕНИЯ) — [2]", 3.0)
        if self.under_fire_t > 0.0:
            self.under_fire_t = max(0.0, self.under_fire_t - dt_f)
        if self.hit_flash_t > 0.0:
            self.hit_flash_t = max(0.0, self.hit_flash_t - dt_f)
        if getattr(self, "arty", None):
            self.arty.tick(dt)
        if getattr(self, "fpv", None):
            self.fpv.tick(dt)
        if (not self.deployed) or self.active or (not self.drone_act):
            if getattr(self, "deployed", False) and (not self.active):
                self.sync_mothership_visuals()
            return
        if self.bot_enabled and getattr(self.rt, "sandbox_p6_mode", False) and getattr(self, "bot_ai", None):
            self.bot_ai.tick(dt)
            if self.marked_timer > 0.0:
                self.marked_timer = max(0.0, self.marked_timer - dt)
                if self.marked_timer <= 0.0:
                    self.marked_enemy_id = None
                    self.marked_xyz = None
                    self.marked_label = ""
            return
        self._loiter_t += dt
        bob_z = math.sin(self._loiter_t * 1.4) * 32.0
        loiter_roll = 2.0 * math.sin(self._loiter_t * 0.8)
        loiter_yaw = self.yaw + self._loiter_t * 10.0
        self.sync_mothership_visuals(
            roll_deg=loiter_roll,
            pitch_deg=0.0,
            yaw_deg=loiter_yaw,
            z_override=self.z + bob_z,
        )
        if self.marked_timer > 0.0:
            self.marked_timer = max(0.0, self.marked_timer - dt)
            if self.marked_timer <= 0.0:
                self.marked_enemy_id = None
                self.marked_xyz = None
                self.marked_label = ""

    def hud_dict(self) -> dict:
        p6_dist_m = int(round(math.sqrt(
            (self.x - (-8960.0 + self.sx)) ** 2
            + (self.y - (25887.0 + self.sy)) ** 2
            + (self.z - (1400.0 + self.sz)) ** 2
        ) * 0.01))

        min_bot_m = p6_dist_m
        flares_hud = []
        ad_mgr = getattr(self.rt, "air_defense", None)
        inf_mgr = getattr(self.rt, "infantry", None)
        bot_ai = getattr(self, "bot_ai", None)
        if self.bot_enabled and bot_ai is not None and getattr(bot_ai, "last_min_bot_dist_m", 0.0) > 0.0:
            min_bot_m = int(round(float(bot_ai.last_min_bot_dist_m)))
        elif ad_mgr or inf_mgr:
            now_h = time.monotonic()
            if (now_h - float(getattr(self, "_hud_bot_dist_ts", -10.0))) < 0.30 and hasattr(self, "_hud_bot_dist_m"):
                min_bot_m = int(self._hud_bot_dist_m)
            else:
                best_d2 = 1e24
                if inf_mgr:
                    for ag in getattr(inf_mgr, "agents", []):
                        if (not ag.get("alive")) or ag.get("passive_atgm"):
                            continue
                        d2 = (ag["x"] - self.x) ** 2 + (ag["y"] - self.y) ** 2 + ((ag["z"] + 145.0) - self.z) ** 2
                        if d2 < best_d2:
                            best_d2 = d2
                if ad_mgr:
                    for m in getattr(ad_mgr, "mounts", []):
                        it = m.get("item") or {}
                        if not it.get("alive", True):
                            continue
                        d2 = (float(it["x"]) - self.x) ** 2 + (float(it["y"]) - self.y) ** 2 + ((float(it["z"]) + 155.0) - self.z) ** 2
                        if d2 < best_d2:
                            best_d2 = d2
                if best_d2 < 1e23:
                    min_bot_m = int(round(math.sqrt(best_d2) * 0.01))
                self._hud_bot_dist_ts = now_h
                self._hud_bot_dist_m = min_bot_m

        if ad_mgr or inf_mgr:

            if ad_mgr and getattr(ad_mgr, "active_flares", None):
                cf, cr, cu = self._cam_basis()
                vfov, aspect = self._current_vfov_and_aspect()
                tan_v = max(0.02, math.tan(math.radians(vfov * 0.5)))
                tan_h = max(0.02, tan_v * max(0.5, aspect))
                for fl in ad_mgr.active_flares:
                    dx = float(fl["x"]) - self.x
                    dy = float(fl["y"]) - self.y
                    dz = float(fl["z"]) - self.z
                    fwd_d = dx * cf[0] + dy * cf[1] + dz * cf[2]
                    if fwd_d <= 80.0:
                        continue
                    rx_d = dx * cr[0] + dy * cr[1] + dz * cr[2]
                    up_d = dx * cu[0] + dy * cu[1] + dz * cu[2]
                    u = 0.5 + 0.5 * (rx_d / (fwd_d * tan_h))
                    v = 0.5 - 0.5 * (up_d / (fwd_d * tan_v))
                    if -0.15 <= u <= 1.15 and -0.15 <= v <= 1.15:
                        dist_m = int(round(math.sqrt(dx * dx + dy * dy + dz * dz) * 0.01))
                        flares_hud.append({
                            "id": int(fl.get("id", 0)),
                            "u": round(u, 4),
                            "v": round(v, 4),
                            "dist_m": dist_m,
                            "ttl_left": round(max(0.0, float(fl["ttl"]) - float(fl["age"])), 1),
                        })

        return {
            "active": bool(self.active),
            "deployed": bool(self.deployed),
            "p6_dist_m": p6_dist_m,
            "min_bot_m": min_bot_m,
            "flares": flares_hud,
            "x": round(self.x - self.sx, 0),
            "y": round(self.y - self.sy, 0),
            "agl_m": round(self.agl_m, 1),
            "yaw": round(self.yaw, 1),
            "pitch": round(self.pitch, 1),
            "speed_kmh": round(self.speed_kmh, 0),
            "climb_mps": round(self.climb_mps, 1),
            "zoom": round(self.cur_zoom, 1),
            "fov": round(self.cur_fov, 1),
            "thermal": bool(self.thermal_on),
            "rmb_gimbal": bool(self.rmb_gimbal),
            "gimbal_tilting": bool(self.gimbal_tilting),
            "pitch_locked": bool(not self.rmb_gimbal),
            "range_m": int(round(self.rangefinder_m)),
            "marked_label": self.marked_label if self.marked_timer > 0.0 else "",
            "targets": self.in_view_targets,
            "p6_hop_label": self._p6_hop_label,
            "hp": round(float(self.hp), 1),
            "max_hp": round(float(self.max_hp), 1),
            "under_fire": bool(self.under_fire_t > 0.0),
            "hit_flash": bool(self.hit_flash_t > 0.0),
            "respawn_s": round(float(self.downed_respawn_t), 1),
            "attacker_ru": self.last_attacker_ru,
            "arty": self.arty.hud_dict() if getattr(self, "arty", None) else {},
            "fpv": self.fpv.hud_dict() if getattr(self, "fpv", None) else {},
            "bot": self.bot_ai.hud_dict() if getattr(self, "bot_ai", None) else {},
        }
