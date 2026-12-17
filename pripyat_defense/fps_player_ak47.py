# -*- coding: utf-8 -*-
"""
First-Person Grounded Soldier Controller with Articulated 3D PBR AK-47 (`fps_player_ak47.py`):
  - Hides UE4's default `SpectatorPawn` (eliminates the flying sphere!) and drives a dedicated
    first-person camera + articulated 3D AK-47 (`Body + Mag + Bolt + MuzzleFlash + Shell Ejection`).
  - Grounded human physics (`168 cm` eye height, `106 cm` crouch, gravity `1960 cm/s^2`, `48 cm` step-up,
    sphere-sweep wall sliding, jump, sprint) across Pripyat streets, cafe terraces, interiors & ruins.
  - Full-auto/Semi `7.62x39` (`30 / 180` rounds, animated rock-and-lock `[R]` reload, iron-sight ADS `[RMB]`,
    `GP-25` underbarrel 40mm grenades `[G]`, `100 HP + 50 Armor` + `[H]` Medkits + physical Supply Crates `[E]`).
  - Toggle `[V]` between Grounded Soldier and Tactical Commander Overlook, `[Tab]` to unlock mouse for HUD.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import math
import os
import random
import unreal

from defense_config import PIER_FORT_XY, RIVER_Z_CM
from bfbc2_wartapes_audio import BFBC2WarTapesAudio

AK47_PKG = "/Game/Pripyat2009/AK47Kit"
DEF_PKG = "/Game/Pripyat2009/DefenseKit"
AK47_MANIFEST = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit\ak47_kit_manifest.json"
RELOAD_ANIM_MANIFEST = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit\reload_anim_manifest.json"


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


_U32 = ctypes.WinDLL("user32", use_last_error=True)
_U32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_U32.GetAsyncKeyState.restype = ctypes.c_short
_U32.GetForegroundWindow.argtypes = []
_U32.GetForegroundWindow.restype = wintypes.HWND
_U32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_U32.GetWindowThreadProcessId.restype = wintypes.DWORD
_U32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
_U32.GetWindowRect.restype = wintypes.BOOL
_U32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
_U32.GetCursorPos.restype = wintypes.BOOL
_U32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_U32.SetCursorPos.restype = wintypes.BOOL
_U32.ShowCursor.argtypes = [wintypes.BOOL]
_U32.ShowCursor.restype = ctypes.c_int

_OWN_PID = os.getpid()


def _key_down(vk: int) -> bool:
    return bool(_U32.GetAsyncKeyState(vk) & 0x8000)


def _fg_info():
    hwnd = _U32.GetForegroundWindow()
    if not hwnd:
        return False, None
    pid = wintypes.DWORD(0)
    _U32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value != _OWN_PID:
        return False, None
    rc = _RECT()
    if not _U32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return True, None
    return True, (rc.left, rc.top, rc.right, rc.bottom)


def init_fps_pool_in_editor():
    """Spawns reusable `DefFPS` actors (`CameraActor`, AK-47 parts, MuzzleLight, Brass Shells, Crates)."""
    park = unreal.Vector(0.0, 0.0, -16200.0)
    zrot = unreal.Rotator(0.0, 0.0, 0.0)

    def _sp_mesh(lbl: str, path: str, scale_xyz, tag: str, collision: bool = False):
        sm = unreal.load_asset(path)
        if not sm:
            raise RuntimeError(f"Missing FPS asset {path}! Run ue4_import_ak47_kit.py first.")
        a = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.StaticMeshActor, park, zrot)
        a.set_actor_label(lbl)
        a.set_mobility(unreal.ComponentMobility.MOVABLE)
        a.set_actor_hidden_in_game(True)
        smc = a.static_mesh_component
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        smc.set_world_scale3d(unreal.Vector(*scale_xyz))
        smc.set_visibility(False, True)
        smc.set_editor_property("cast_shadow", tag == "Def_FPS_Crate")
        smc.set_collision_enabled(
            unreal.CollisionEnabled.QUERY_AND_PHYSICS if collision else unreal.CollisionEnabled.NO_COLLISION
        )
        a.tags = [unreal.Name("DefPool"), unreal.Name("DefFPS"), unreal.Name(tag)]
        return a

    cam = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.CameraActor, park, zrot)
    cam.set_actor_label("Def_FPS_Cam")
    cam.set_actor_hidden_in_game(True)
    cam.camera_component.set_mobility(unreal.ComponentMobility.MOVABLE)
    cam.camera_component.set_field_of_view(86.0)
    cam.camera_component.set_editor_property("constrain_aspect_ratio", False)
    cam.tags = [unreal.Name("DefPool"), unreal.Name("DefFPS"), unreal.Name("Def_FPS_Cam")]

    _sp_mesh("Def_FPS_AK_Body",  f"{AK47_PKG}/SM_FPS_AK47_Body",  (1.0, 1.0, 1.0), "Def_FPS_Body")
    _sp_mesh("Def_FPS_AK_Mag",   f"{AK47_PKG}/SM_FPS_AK47_Mag",   (1.0, 1.0, 1.0), "Def_FPS_Mag")
    _sp_mesh("Def_FPS_AK_Mag2",  f"{AK47_PKG}/SM_FPS_AK47_Mag",   (1.0, 1.0, 1.0), "Def_FPS_Mag2")
    _sp_mesh("Def_FPS_AK_Bolt",  f"{AK47_PKG}/SM_FPS_AK47_Bolt",  (1.0, 1.0, 1.0), "Def_FPS_Bolt")

    sk_arms = unreal.load_asset(f"{AK47_PKG}/SK_FPS_Arms")
    an_reload = unreal.load_asset(f"{AK47_PKG}/A_FPS_Reload_AK")
    if not sk_arms or not an_reload:
        raise RuntimeError(
            "Missing SK_FPS_Arms or A_FPS_Reload_AK in /Game/Pripyat2009/AK47Kit! "
            "Run blender_prep_fps_reload_anim.py and headless ue4_import_ak47_kit.py first."
        )
    arms = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.SkeletalMeshActor, park, zrot)
    arms.set_actor_label("Def_FPS_Arms")
    arms.set_actor_hidden_in_game(True)
    skc = arms.skeletal_mesh_component
    skc.set_mobility(unreal.ComponentMobility.MOVABLE)
    skc.set_skeletal_mesh(sk_arms)
    skc.set_world_scale3d(unreal.Vector(1.0, 1.0, 1.0))
    skc.set_visibility(False, True)
    skc.set_editor_property("cast_shadow", False)
    skc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
    skc.set_editor_property(
        "visibility_based_anim_tick_option",
        unreal.VisibilityBasedAnimTickOption.ALWAYS_TICK_POSE_AND_REFRESH_BONES,
    )
    arms.tags = [unreal.Name("DefPool"), unreal.Name("DefFPS"), unreal.Name("Def_FPS_Arms")]

    pl = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.PointLight, park, zrot)
    pl.set_actor_label("Def_FPS_MuzzleLight")
    pl.set_actor_hidden_in_game(True)
    plc = pl.point_light_component
    plc.set_mobility(unreal.ComponentMobility.MOVABLE)
    plc.set_editor_property("cast_shadows", False)
    plc.set_intensity(0.0)
    plc.set_attenuation_radius(650.0)
    plc.set_light_color(unreal.LinearColor(1.0, 0.62, 0.22, 1.0))
    pl.tags = [unreal.Name("DefPool"), unreal.Name("DefFPS"), unreal.Name("Def_FPS_MuzzleLight")]

    def _sp_emitter(lbl: str, tpl_path: str, scale_xyz, tag: str):
        ps = unreal.load_asset(tpl_path)
        if not ps:
            return None
        em = unreal.EditorLevelLibrary.spawn_actor_from_class(unreal.Emitter, park, zrot)
        em.set_actor_label(lbl)
        em.set_actor_hidden_in_game(False)
        em.set_actor_scale3d(unreal.Vector(*scale_xyz))
        psc = em.particle_system_component
        psc.set_template(ps)
        psc.set_auto_activate(False)
        psc.deactivate()
        em.set_editor_property("auto_destroy_when_finished", False)
        em.tags = [unreal.Name("DefPool"), unreal.Name("DefFPS"), unreal.Name(tag)]
        return em

    _sp_emitter("Def_FPS_MuzzleSparks", "/Game/StarterContent/Particles/P_Sparks", (0.18, 0.18, 0.18), "Def_FPS_MuzzleSparks")
    _sp_emitter("Def_FPS_MuzzleSmoke", "/Game/StarterContent/Particles/P_Steam_Lit", (0.025, 0.025, 0.025), "Def_FPS_MuzzleSmoke")
    for i in range(8):
        _sp_emitter(f"Def_FPS_HitSparks_{i:02d}", "/Game/StarterContent/Particles/P_Sparks", (0.55, 0.55, 0.55), "Def_FPS_HitSparks")

    for i in range(12):
        _sp_mesh(f"Def_FPS_Shell_{i:02d}", f"{AK47_PKG}/SM_FPS_Shell_762", (0.65, 0.65, 0.65), "Def_FPS_Shell")
    for i in range(12):
        _sp_mesh(f"Def_FPS_Tracer_{i:02d}", f"{DEF_PKG}/SM_Def_Tracer", (1.0, 3.64, 3.64), "Def_FPS_Tracer")
    for i in range(3):
        _sp_mesh(f"Def_FPS_GP25_{i:02d}", f"{DEF_PKG}/SM_Def_Tracer", (0.32, 1.8, 1.8), "Def_FPS_GP25")
    for i in range(6):
        _sp_mesh(f"Def_FPS_Crate_{i:02d}", f"{AK47_PKG}/SM_FPS_SupplyCrate", (1.0, 1.0, 1.0), "Def_FPS_Crate", collision=True)
    import recon_drone_player
    recon_drone_player.init_recon_drone_pool_in_editor()
    unreal.EditorLevelLibrary.select_nothing()


RENDER_PROFILE_GROUND = (
    "r.VSync 0",
    "r.VSyncEditor 0",
    "r.EarlyZPass 3",
    "r.EarlyZPassMovable 1",
    "sg.ShadowQuality 1",
    "sg.FoliageQuality 1",
    "r.ViewDistanceScale 0.90",
    "r.StaticMeshLODDistanceScale 1.25",
    "r.Shadow.DistanceScale 0.25",
    "r.Shadow.CSM.MaxCascades 1",
    "foliage.LODDistanceScale 0.70",
    "r.ScreenPercentage 84",
    "r.SSR.Quality 0",
    "r.AmbientOcclusionLevels 0",
    "r.MotionBlurQuality 0",
    "r.HZBOcclusion 1",
)
RENDER_PROFILE_HIGH = (
    "r.VSync 0",
    "r.VSyncEditor 0",
    "r.EarlyZPass 3",
    "r.EarlyZPassMovable 1",
    "sg.ShadowQuality 1",
    "sg.FoliageQuality 1",
    "r.ViewDistanceScale 0.85",
    "r.StaticMeshLODDistanceScale 1.25",
    "r.Shadow.DistanceScale 0.28",
    "r.Shadow.CSM.MaxCascades 1",
    "foliage.LODDistanceScale 0.55",
    "r.ScreenPercentage 85",
    "r.SSR.Quality 0",
    "r.AmbientOcclusionLevels 0",
    "r.MotionBlurQuality 0",
    "r.HZBOcclusion 1",
)


class FirstPersonSoldierAK47:
    """Grounded Soldier Player with PBR AK-47, Health, Ammo, Reload, ADS, GP-25 & Supply Crates."""

    WEAPON_DAMAGE = {
        "FPV_KAMIKAZE": 46.0,
        "LOITERING_WING": 42.0,
        "SQUAD_LEADER": 40.0,
        "USV_NAVAL": 38.0,
        "DRONE_GENERAL": 32.0,
        "UGV_GROUND": 20.0,
        "BTR_APC": 9.0,
    }

    def __init__(self, runtime):
        self.rt = runtime
        self.w_sim = runtime.w_sim
        self.sx, self.sy, self.sz = runtime.sx, runtime.sy, runtime.sz
        self.rng = random.Random()

        self.fps_cam = None
        self.arms = None
        self.arms_comp = None
        self.ak_body = None
        self.ak_mag = None
        self.ak_mag2 = None
        self.ak_bolt = None
        self.muzzle_light = None
        self.muzzle_sparks = None
        self.muzzle_smoke = None
        self.pool_hit_sparks = []
        self.c_hit_sparks = 0
        self.pool_shells = []
        self.pool_fps_tracers = []
        self.pool_gp25 = []
        self.pool_crates = []
        self.pawn = None
        self._sky_dome_actor = None
        self._was_fg = False
        self._ov_prev_cursor = None
        self._arty_shake_queue = []
        self._arty_shake_t = 0.0
        self._arty_shake_dur = 0.0
        self._arty_shake_amp = 0.0
        self._arty_shake_phase = 0.0
        self._arty_off_p = 0.0
        self._arty_off_y = 0.0
        self._arty_off_r = 0.0
        self._arty_off_z = 0.0
        self._arty_shake_peak_deg = 0.0

        self.sight_y_cm = 0.0
        self.sight_z_cm = 2.55
        self.muzzle_xyz_cm = (37.2, 0.15, -0.87)
        self.vm_hip_loc = [26.0, 11.0, -7.5]
        self.vm_hip_rot = [1.5, -5.0, 12.0]
        self.vm_reload_loc = [-2.0, -4.0, 3.5]
        self.vm_reload_rot = [6.0, 8.0, 15.0]
        try:
            if os.path.exists(AK47_MANIFEST):
                with open(AK47_MANIFEST, "r", encoding="utf-8") as _mf:
                    mt = json.load(_mf).get("metrics", {})
                self.sight_y_cm = float(mt.get("sight_y_cm", self.sight_y_cm))
                self.sight_z_cm = float(mt.get("sight_z_cm", self.sight_z_cm))
                if mt.get("muzzle_xyz_cm"):
                    self.muzzle_xyz_cm = tuple(float(v) for v in mt["muzzle_xyz_cm"])
        except Exception:
            pass

        self.reload_mf = {
            "fps": 24,
            "frames": 96,
            "anim_len_s": 4.0,
            "body_bone": "bn_AK_Grip_05",
            "magA_bone": "bn_AK_magazin_055",
            "magB_bone": "bn_AK_magazin1_056",
            "bolt_bone": "bn_AK_receiver_09",
            "magA_visible_frames": [0, 47],
            "magB_visible_frames": [4, 96],
        }
        try:
            if os.path.exists(RELOAD_ANIM_MANIFEST):
                with open(RELOAD_ANIM_MANIFEST, "r", encoding="utf-8") as _rf:
                    self.reload_mf.update(json.load(_rf))
        except Exception:
            pass

        for a in unreal.GameplayStatics.get_all_actors_of_class(self.w_sim, unreal.Actor):
            if not a:
                continue
            try:
                if (not self._sky_dome_actor) and ("SkyDome" in a.get_name() or "SkyDome" in a.get_actor_label()):
                    self._sky_dome_actor = a
                    try:
                        sc_d = getattr(a, "static_mesh_component", None)
                        if sc_d:
                            sc_d.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
                            sc_d.set_editor_property("can_ever_affect_navigation", False)
                            sc_d.set_cull_distance(0.0)
                            sm_d = sc_d.get_editor_property("static_mesh")
                            b_r = float(getattr(sm_d.get_bounds(), "sphere_radius", 5000.0) or 5000.0) if sm_d else 5000.0
                            cur_sc = sc_d.get_world_scale()
                            cur_r = b_r * max(abs(float(cur_sc.x)), abs(float(cur_sc.y)), 1.0)
                            if cur_r < 950000.0:
                                mult = 980000.0 / max(1.0, b_r)
                                a.set_actor_scale3d(unreal.Vector(mult, mult, mult))
                    except Exception:
                        pass
            except Exception:
                pass
            ts = {str(t) for t in a.tags}
            if "DefFPS" not in ts:
                continue
            if "Def_FPS_Cam" in ts:
                self.fps_cam = a
            elif "Def_FPS_Arms" in ts:
                self.arms = a
                self.arms_comp = a.skeletal_mesh_component
            elif "Def_FPS_Body" in ts:
                self.ak_body = a
            elif "Def_FPS_Mag" in ts:
                self.ak_mag = a
            elif "Def_FPS_Mag2" in ts:
                self.ak_mag2 = a
            elif "Def_FPS_Bolt" in ts:
                self.ak_bolt = a
            elif "Def_FPS_MuzzleLight" in ts:
                self.muzzle_light = a
            elif "Def_FPS_MuzzleSparks" in ts:
                self.muzzle_sparks = a
            elif "Def_FPS_MuzzleSmoke" in ts:
                self.muzzle_smoke = a
            elif "Def_FPS_HitSparks" in ts:
                self.pool_hit_sparks.append(a)
            elif "Def_FPS_Shell" in ts:
                self.pool_shells.append(a)
            elif "Def_FPS_Tracer" in ts:
                self.pool_fps_tracers.append(a)
            elif "Def_FPS_GP25" in ts:
                self.pool_gp25.append(a)
            elif "Def_FPS_Crate" in ts:
                self.pool_crates.append(a)

        self.anim_reload = unreal.load_asset(f"{AK47_PKG}/A_FPS_Reload_AK")
        self.anim_len = float(self.reload_mf.get("anim_len_s", 4.0))
        self._rig_ready = False
        self._rig_frames = 0
        self._rel_bones = {}
        if self.arms_comp and self.anim_reload:
            try:
                al = float(self.anim_reload.get_editor_property("sequence_length"))
                if al > 0.1:
                    self.anim_len = al
            except Exception:
                pass
            self.arms_comp.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
            self.arms_comp.set_animation(self.anim_reload)
            self.arms_comp.set_position(0.0, False)
            self.arms_comp.stop()

        self.audio = BFBC2WarTapesAudio()
        self._burst_count = 0
        self._was_firing = False
        self._reload_stage = 0
        self._ai_breach_sfx_cd = 0.0
        self._next_step_phase = math.pi
        self._shot_idx = 0
        self._reload_stage = 0
        self._breach_sfx_idx = 0
        self._ai_breach_sfx_cd = 0.0
        self.player_flare_cd = 0.0

        self.snd_shot = unreal.load_asset(f"{AK47_PKG}/SFX_AK47_Shot")
        self.snd_reload = unreal.load_asset(f"{AK47_PKG}/SFX_AK47_Reload")
        self.snd_empty = unreal.load_asset(f"{AK47_PKG}/SFX_AK47_Empty")
        self.snd_hurt = unreal.load_asset(f"{AK47_PKG}/SFX_Player_Hurt")
        self.snd_gp25 = unreal.load_asset("/Game/StarterContent/Audio/Explosion01")

        self.pc = unreal.GameplayStatics.get_player_controller(self.w_sim, 0)
        self.pawn = unreal.GameplayStatics.get_player_pawn(self.w_sim, 0)
        self._cursor_hidden = False
        self._prev_keys = {}
        self._suppress_cursor_lock_on_tick = False

        self.active_shells = []
        self.active_fps_tracers = []
        self.active_gp25 = []
        self.crates = []
        self.c_shell = 0
        self.c_fps_tracer = 0
        self.c_gp25 = 0
        self.tracer_mat = unreal.load_asset(f"{DEF_PKG}/M_Def_Tracer_Warm")
        self._tracer_base_len_cm = 160.0
        self._tracer_thick_scale = 3.64
        sm_tr = unreal.load_asset(f"{DEF_PKG}/SM_Def_Tracer")
        if sm_tr:
            bb_t = sm_tr.get_bounds().box_extent
            if bb_t.x > 1.0:
                self._tracer_base_len_cm = 2.0 * float(bb_t.x)
            if bb_t.y > 0.05:
                self._tracer_thick_scale = 8.0 / (2.0 * float(bb_t.y))
        self.elev_cm = 0.0
        self.render_profile = None
        self._prof_timer = 0.0
        self._piloting_cam = False

        from recon_drone_player import PlayerReconDroneController
        self.recon_drone = PlayerReconDroneController(self)

        self.reset()

    def ensure_camera_pilot(self, enable: bool, force: bool = False) -> None:
        try:
            from recon_drone_player import get_viewport_fov_driver
            drv = get_viewport_fov_driver()
            if enable and self.fps_cam:
                if force or (not self._piloting_cam) or (not drv.is_perspective_locked()):
                    unreal.EditorLevelLibrary.pilot_level_actor(self.fps_cam)
                    self._piloting_cam = True
                    self._last_fov = -1.0
            elif not enable:
                if self.fps_cam and self.fps_cam.camera_component:
                    self.fps_cam.camera_component.set_field_of_view(86.0)
                    self.fps_cam.camera_component.set_editor_property("post_process_blend_weight", 0.0)
                if self._piloting_cam or drv.is_perspective_locked():
                    unreal.EditorLevelLibrary.eject_pilot_level_actor()
                drv.apply_fov(90.0, update_stored=True)
                self._piloting_cam = False
                self._last_fov = -1.0
        except Exception:
            pass

    def _hide_spectator_sphere(self):
        if getattr(self, "_spectator_hidden", False):
            return
        self.pc = unreal.GameplayStatics.get_player_controller(self.w_sim, 0)
        self.pawn = unreal.GameplayStatics.get_player_pawn(self.w_sim, 0)
        if self.pawn:
            try:
                self.pawn.set_actor_hidden_in_game(True)
                for cmp in self.pawn.get_components_by_class(unreal.PrimitiveComponent):
                    cmp.set_visibility(False, True)
                    cmp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            except Exception:
                pass
        if self.pc:
            try:
                self.pc.set_ignore_move_input(True)
                self.pc.set_ignore_look_input(True)
                if self.fps_cam:
                    self.pc.set_view_target_with_blend(self.fps_cam, 0.0)
            except Exception:
                pass
        if self.pawn and self.pc:
            self._spectator_hidden = True

    def _set_cursor_hidden(self, hide: bool):
        if hide == self._cursor_hidden:
            return
        try:
            if hide:
                for _ in range(4):
                    if _U32.ShowCursor(False) < 0:
                        break
                self._cursor_hidden = True
            else:
                for _ in range(4):
                    if _U32.ShowCursor(True) >= 0:
                        break
                self._cursor_hidden = False
        except Exception:
            self._cursor_hidden = False

    def cleanup(self):
        self._set_cursor_hidden(False)
        try:
            if getattr(self, "recon_drone", None):
                self.recon_drone.cleanup()
        except Exception:
            pass
        self.ensure_camera_pilot(False)
        try:
            if getattr(self.rt, "arch_breach", None):
                self.rt.arch_breach.reset()
        except Exception:
            pass
        try:
            if getattr(self, "audio", None):
                self.audio.close()
        except Exception:
            pass
        try:
            if self.pc:
                self.pc.set_ignore_move_input(False)
                self.pc.set_ignore_look_input(False)
        except Exception:
            pass

    def _edge(self, vk: int) -> bool:
        cur = _key_down(vk)
        prev = self._prev_keys.get(vk, False)
        self._prev_keys[vk] = cur
        return cur and (not prev)

    def _edge_any(self, *vks: int) -> bool:
        fired = False
        for vk in vks:
            if self._edge(vk):
                fired = True
        return fired

    def _get_trace_ignores(self) -> list:
        cand = (
            self.pawn,
            self.fps_cam,
            self.arms,
            self.ak_body,
            self.ak_mag,
            self.ak_mag2,
            self.ak_bolt,
            self.muzzle_sparks,
            self.muzzle_smoke,
            self.muzzle_light,
            self._sky_dome_actor,
        )
        return [a for a in cand if a]

    def _ground_trace_z(self, x_w: float, y_w: float, ref_z: float) -> float:
        ignores = self._get_trace_ignores()
        h = unreal.SystemLibrary.sphere_trace_single(
            self.w_sim,
            unreal.Vector(x_w, y_w, ref_z + 55.0),
            unreal.Vector(x_w, y_w, ref_z - 2200.0),
            26.0,
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            False,
            ignores,
            unreal.DrawDebugTrace.NONE,
            True,
        )
        if h:
            return float(h.to_tuple()[5].z)
        return self.rt._fast_ground_z(x_w, y_w)

    def deploy_at_safe(self, rx: float, ry: float, yaw_deg: float = 142.0, z_hint: float = None):
        """Finds an obstacle-free street/rooftop spot near `(rx, ry)` before deploying the soldier."""
        if z_hint is not None:
            self.deploy_at(rx, ry, yaw_deg=yaw_deg, z_hint=z_hint)
            return
        ignores = self._get_trace_ignores()
        ab = getattr(self.rt, "arch_breach", None)
        offsets = [(0.0, 0.0)]
        for rad in (350.0, 750.0, 1250.0, 1850.0, 2500.0):
            for k in range(8):
                ang = k * (math.pi / 4.0)
                offsets.append((math.cos(ang) * rad, math.sin(ang) * rad))
        best_rx, best_ry = float(rx), float(ry)
        for ox, oy in offsets:
            cx, cy = float(rx) + ox, float(ry) + oy
            wx, wy = cx + self.sx, cy + self.sy
            if self.rt._fast_ground_z(wx, wy) < (RIVER_Z_CM + self.sz + 45.0):
                continue
            gz = self._ground_trace_z(wx, wy, self.rt._fast_ground_z(wx, wy) + 120.0)
            waist_z = max(gz, RIVER_Z_CM + self.sz + 35.0) + 95.0
            hw = unreal.SystemLibrary.sphere_trace_single(
                self.w_sim,
                unreal.Vector(wx, wy, waist_z),
                unreal.Vector(wx + 2.0, wy, waist_z),
                30.0,
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False,
                ignores,
                unreal.DrawDebugTrace.NONE,
                True,
            )
            if (not hw) or (not bool(hw.to_tuple()[1])) or (ab and ab.passable(wx, wy, waist_z)):
                best_rx, best_ry = cx, cy
                break
        self.deploy_at(best_rx, best_ry, yaw_deg=yaw_deg, z_hint=z_hint)

    def deploy_at(self, rx: float, ry: float, yaw_deg: float = 145.0, z_hint: float = None):
        wx, wy = rx + self.sx, ry + self.sy
        base_z = (z_hint + self.sz) if z_hint is not None else self.rt._fast_ground_z(wx, wy)
        gz = self._ground_trace_z(wx, wy, base_z + 120.0)
        self.x, self.y, self.z = wx, wy, max(gz, RIVER_Z_CM + self.sz + 35.0)
        self.vz = 0.0
        self.grounded = True
        self.yaw = float(yaw_deg)
        self.pitch = 4.0

    def _setup_crates(self):
        self.crates = []
        if getattr(self.rt, "sandbox_p6_mode", False):
            spots = [
                (-9150.0,  24850.0),  # Univermag plaza crate
                (-550.0,   22650.0),  # Panel #81-W courtyard crate
                (-17150.0, 33650.0),  # Himchistka / Laundromat square crate
                (-3150.0,  33250.0),  # Svetlyachok road crate
            ]
        else:
            spots = [
                (26050.0, -24550.0),  # Cafe Pripyat courtyard crate
                (31350.0, -25250.0),  # Pier AT emplacement crate
                (-16800.0, 26500.0),  # Southwest defense road crate
                (18200.0,  22800.0),  # Residential sector crate
            ]
        for idx, ca in enumerate(self.pool_crates):
            if idx >= len(spots):
                self.rt._hide(ca)
                continue
            cx = spots[idx][0] + self.sx
            cy = spots[idx][1] + self.sy
            cz = self._ground_trace_z(cx, cy, self.rt._fast_ground_z(cx, cy) + 80.0)
            self.rt._show(ca)
            ca.set_actor_location_and_rotation(unreal.Vector(cx, cy, cz), unreal.Rotator(0.0, 0.0, 25.0 * idx), False, True)
            self.crates.append({"act": ca, "x": cx, "y": cy, "z": cz, "cd": 0.0})

    def reset(self):
        self._spectator_hidden = False
        self._last_anim_pos = -1.0
        self._magA_vis = None
        self._magB_vis = None
        self._gz_cache = None
        self._vm_shown = None
        self._last_fov = -1.0
        self._hide_spectator_sphere()
        if getattr(self.rt, "sandbox_p6_mode", False):
            # Deploy right inside District P6 (Univermag Plaza looking toward P6 Garrison & Toyota-AA / Stugna-P / Windows!)
            self.deploy_at_safe(-8900.0, 24500.0, yaw_deg=-152.0)
        else:
            # Start near Cafe Pripyat courtyard looking NW toward incoming corridors & defenders!
            self.deploy_at(25800.0, -24800.0, yaw_deg=142.0)
        self.eye_h = 168.0
        self.crouched = False
        self.sprinting = False
        self.speed_2d = 0.0

        self.hp = 100.0
        self.max_hp = 100.0
        self.armor = 50.0
        self.max_armor = 50.0
        self.medkits = 2
        self.downed = False
        self.respawn_t = 0.0

        self.mag_size = 30
        self.mag_ammo = 30
        self.reserve_ammo = 180
        self.max_reserve = 300
        self.grenades = 3
        self.full_auto = True

        self.fire_cd = 0.0
        self.reload_t = 0.0
        self.reload_dur = 3.0
        self.ads = False
        self.ads_alpha = 0.0
        self.recoil_pitch = 0.0
        self.recoil_yaw = 0.0
        self.recoil_back = 0.0
        self.recoil_back_v = 0.0
        self.kick_roll = 0.0
        self.kick_roll_v = 0.0
        self.kick_z = 0.0
        self.kick_z_v = 0.0
        self.cam_shake_t = 0.0
        self.cam_shake_roll = 0.0
        self._arty_shake_queue = []
        self._arty_shake_t = 0.0
        self._arty_shake_dur = 0.0
        self._arty_shake_amp = 0.0
        self._arty_shake_phase = 0.0
        self._arty_off_p = 0.0
        self._arty_off_y = 0.0
        self._arty_off_r = 0.0
        self._arty_off_z = 0.0
        self._arty_shake_peak_deg = 0.0
        self.bolt_t = 0.0
        self.flash_t = 0.0
        self.hitmarker_t = 0.0
        self.kill_marker = False
        self.dmg_flash_t = 0.0
        self.bob_phase = 0.0
        self._next_step_phase = math.pi
        self._burst_count = 0
        self._was_firing = False
        self._reload_stage = 0
        self._ai_breach_sfx_cd = 0.0
        self.spread_deg = 0.6
        self.player_kills = 0
        self.match_shots_fired = 0
        self.match_aa_hits = 0
        self.match_mothership_kills = 0
        self.match_fpv_kills = 0
        self.match_flares_launched = 0
        self.match_downed_count = 0
        self.near_crate = False
        self.overview_mode = False
        self.mouse_locked = True
        self._prev_cursor_xy = None
        self.status_banner = ""
        self.status_banner_t = 0.0

        for s in self.pool_shells:
            self.rt._hide(s)
        for t in self.pool_fps_tracers:
            self.rt._hide(t)
        for g in self.pool_gp25:
            self.rt._hide(g)
        self.active_shells.clear()
        self.active_fps_tracers.clear()
        self.active_gp25.clear()
        self.elev_cm = 0.0
        self._prof_timer = 0.0
        if getattr(self, "recon_drone", None):
            self.recon_drone.reset()
        self.ensure_camera_pilot(True)
        self._update_render_profile(force=True)
        self._setup_crates()
        self._show_viewmodel(True)
        self._sync_camera_and_viewmodel(0.016)
        if not os.environ.get("PRIPYAT_FPS_DRY_RUN"):
            try:
                self.audio.set_loop("war_city_ambience_loop")
            except Exception:
                pass

    def _show_viewmodel(self, show: bool):
        want = bool(show)
        if getattr(self, "_vm_shown", None) is want:
            return
        self._vm_shown = want
        self._magA_vis = None
        self._magB_vis = None
        self._last_vm_pose_sig = None
        if want:
            for a in (self.arms, self.ak_body, self.ak_bolt):
                self.rt._show(a)
        else:
            for a in (self.arms, self.ak_body, self.ak_mag, self.ak_mag2, self.ak_bolt):
                self.rt._hide(a)
            if self.arms_comp:
                self.arms_comp.set_visibility(False, True)

    def set_banner(self, txt: str, dur: float = 2.4):
        self.status_banner = txt
        self.status_banner_t = dur

    def start_reload(self) -> bool:
        if self.downed or self.reload_t > 0.0 or self.mag_ammo >= self.mag_size or self.reserve_ammo <= 0:
            return False
        self.reload_t = self.reload_dur
        self._reload_stage = 1
        self.audio.play("reload_grab")
        return True

    def play_nearby_wall_breach(self, hx: float, hy: float, hz: float) -> None:
        if self._ai_breach_sfx_cd > 0.0:
            return
        d = math.sqrt((hx - self.x) ** 2 + (hy - self.y) ** 2 + (hz - self.z) ** 2)
        if d < 2400.0:
            self.audio.play(f"wall_breach_{(self._breach_sfx_idx % 2) + 1}")
            self._breach_sfx_idx += 1
            self._ai_breach_sfx_cd = 0.40
        elif d < 7500.0:
            self.audio.play("wall_breach_far")
            self._ai_breach_sfx_cd = 0.40

    def use_medkit(self) -> bool:
        if self.downed or self.medkits <= 0 or self.hp >= self.max_hp:
            return False
        self.medkits -= 1
        self.hp = min(self.max_hp, self.hp + 55.0)
        self.audio.play("resupply")
        self.set_banner(f"Аптечка использована (+55 HP) | Осталось: {self.medkits}", 2.0)
        return True

    def on_supply_boat_arrived(self):
        self.reserve_ammo = min(self.max_reserve, self.reserve_ammo + 60)
        self.grenades = min(6, self.grenades + 1)
        self.audio.play("resupply")
        self.set_banner("Катер доставил БК бойцу: +60 патр. 7.62 и +1 ВОГ-25!", 3.0)

    def hurt_player(self, raw_dmg: float, source_ru: str = ""):
        if self.downed or self.rt.game_over:
            return
        dmg = float(raw_dmg)
        if self.armor > 0.0:
            abs_arm = min(self.armor, dmg * 0.55)
            self.armor -= abs_arm
            dmg -= abs_arm
        self.hp = max(0.0, self.hp - dmg)
        self.dmg_flash_t = 0.42
        self.audio.play("hurt")
        if self.hp <= 0.0:
            self.downed = True
            self.match_downed_count += 1
            self.respawn_t = 4.0
            self.reload_t = 0.0
            self._reload_stage = 0
            self.set_banner(f"БОЕЦ РАНЕН ({source_ru})! Передислокация к штабу через 4 с...", 4.0)

    def trigger_artillery_blast_shake(self, imp_xyz, n_shells: int = 2, is_bldg_hit: bool = False):
        """Queues speed-of-sound delayed seismic/concussion shake when player is near 122mm blasts."""
        ix, iy, iz = float(imp_xyz[0]), float(imp_xyz[1]), float(imp_xyz[2])
        rd = getattr(self, "recon_drone", None)
        drone_active = bool(rd and getattr(rd, "active", False))
        tier_mul = 0.85 if int(n_shells) <= 4 else (1.15 if int(n_shells) <= 9 else 1.42)
        if is_bldg_hit:
            tier_mul *= 1.15

        if drone_active:
            d_dr_m = math.sqrt((ix - float(rd.x)) ** 2 + (iy - float(rd.y)) ** 2 + (iz - float(rd.z)) ** 2) * 0.01
            if d_dr_m <= 115.0:
                atten_d = (1.0 - d_dr_m / 115.0) ** 1.35
                jolt = 0.35 * tier_mul * atten_d
                try:
                    rd.pitch = max(-85.0, min(15.0, float(rd.pitch) + self.rng.uniform(-1.0, 1.0) * jolt))
                    rd.yaw = float(rd.yaw) + self.rng.uniform(-0.8, 0.8) * jolt
                except Exception:
                    pass
            return

        if self.overview_mode:
            return
        d_sol_m = math.sqrt((ix - self.x) ** 2 + (iy - self.y) ** 2 + (iz - (self.z + 100.0)) ** 2) * 0.01
        max_r_m = 165.0
        if d_sol_m > max_r_m:
            return
        delay_s = min(0.55, max(0.0, d_sol_m / 343.0))
        atten = (1.0 - d_sol_m / max_r_m) ** 1.40
        amp = min(2.6, 1.85 * tier_mul * atten)
        dur_s = min(1.15, 0.48 + 0.36 * tier_mul * atten)
        if len(self._arty_shake_queue) >= 16:
            self._arty_shake_queue.pop(0)
        self._arty_shake_queue.append([delay_s, amp, dur_s, bool(is_bldg_hit)])

    def _tick_artillery_blast_shake(self, dt: float):
        if self._arty_shake_queue:
            rem_q = []
            for item in self._arty_shake_queue:
                item[0] -= dt
                if item[0] <= 0.0:
                    amp = float(item[1])
                    dur_s = float(item[2])
                    self._arty_shake_amp = min(2.8, math.hypot(self._arty_shake_amp, amp))
                    self._arty_shake_dur = max(self._arty_shake_dur - self._arty_shake_t, dur_s)
                    self._arty_shake_t = 0.0
                    self.recoil_back_v += 24.0 * amp
                    self.kick_roll_v += self.rng.uniform(-1.0, 1.0) * 42.0 * amp
                    self.kick_z_v -= 26.0 * amp
                else:
                    rem_q.append(item)
            self._arty_shake_queue = rem_q

        if self._arty_shake_dur > 0.0 and self._arty_shake_t < self._arty_shake_dur:
            self._arty_shake_t += dt
            self._arty_shake_phase += dt
            env = self._arty_shake_amp * ((1.0 - min(1.0, self._arty_shake_t / max(0.05, self._arty_shake_dur))) ** 1.65)
            ph = self._arty_shake_phase
            self._arty_off_p = env * (1.35 * math.sin(ph * 54.0) + 0.75 * math.cos(ph * 148.0))
            self._arty_off_y = env * (0.95 * math.cos(ph * 47.0 + 0.8) + 0.55 * math.sin(ph * 133.0))
            self._arty_off_r = env * (1.85 * math.sin(ph * 41.0 + 1.4) + 0.70 * math.cos(ph * 119.0))
            self._arty_off_z = env * (6.2 * math.sin(ph * 51.0) + 2.8 * math.cos(ph * 127.0))
            mag_deg = math.sqrt(self._arty_off_p ** 2 + self._arty_off_y ** 2 + self._arty_off_r ** 2)
            if mag_deg > self._arty_shake_peak_deg:
                self._arty_shake_peak_deg = mag_deg
        else:
            self._arty_off_p = 0.0
            self._arty_off_y = 0.0
            self._arty_off_r = 0.0
            self._arty_off_z = 0.0
            self._arty_shake_amp = 0.0
            self._arty_shake_t = 0.0
            self._arty_shake_dur = 0.0

    def _eye_loc_rot(self):
        cam_p = max(-85.0, min(85.0, self.pitch + self.recoil_pitch + self._arty_off_p))
        cam_y = self.yaw + self.recoil_yaw + self._arty_off_y
        cam_r = (self.cam_shake_roll if self.cam_shake_t > 0.0 else 0.0) + self._arty_off_r
        bob_z = ((math.sin(self.bob_phase) * (2.6 if self.sprinting else 1.5)) if (self.grounded and self.speed_2d > 40.0 and not self.ads) else 0.0) + self._arty_off_z
        return unreal.Vector(self.x, self.y, self.z + self.eye_h + bob_z), unreal.Rotator(cam_r, cam_p, cam_y)

    def _eject_shell(self, w_loc, w_rot):
        if not self.pool_shells:
            return
        sh = self.pool_shells[self.c_shell % len(self.pool_shells)]
        self.c_shell += 1
        self.active_shells = [s for s in self.active_shells if s["act"] != sh]
        self.rt._show(sh)
        btf = unreal.Transform(w_loc, w_rot, unreal.Vector(1.0, 1.0, 1.0))
        sp_loc = unreal.MathLibrary.transform_location(btf, unreal.Vector(4.0, 3.4, 1.2))
        rv = unreal.MathLibrary.get_right_vector(w_rot)
        uv = unreal.MathLibrary.get_up_vector(w_rot)
        fv = unreal.MathLibrary.get_forward_vector(w_rot)
        vx = rv.x * 165.0 + uv.x * 135.0 - fv.x * 40.0 + self.rng.uniform(-25.0, 25.0)
        vy = rv.y * 165.0 + uv.y * 135.0 - fv.y * 40.0 + self.rng.uniform(-25.0, 25.0)
        vz = rv.z * 165.0 + uv.z * 135.0 - fv.z * 40.0 + self.rng.uniform(20.0, 60.0)
        sh.set_actor_location_and_rotation(sp_loc, w_rot, False, True)
        self.active_shells.append({
            "act": sh, "x": sp_loc.x, "y": sp_loc.y, "z": sp_loc.z,
            "vx": vx, "vy": vy, "vz": vz, "t": 0.0, "dur": 0.85,
            "rx": 0.0, "ry": 0.0, "vr": self.rng.uniform(650.0, 1100.0),
        })

    def fire_shot(self) -> bool:
        if self.downed or self.overview_mode or self.reload_t > 0.0 or self.fire_cd > 0.0:
            return False
        if self.mag_ammo <= 0:
            self.fire_cd = 0.22
            self.audio.play("empty")
            if self.reserve_ammo > 0:
                self.start_reload()
            return False

        self.mag_ammo -= 1
        self.match_shots_fired += 1
        self.fire_cd = 0.105  # ~570 RPM authentic AK-47 cyclic rate
        self.bolt_t = 0.065
        self.flash_t = 0.040
        kick_mul = 0.52 if self.ads else 1.0
        self.recoil_back = min(5.5, self.recoil_back + 2.4 * kick_mul)
        self.recoil_back_v += 42.0 * kick_mul
        self.kick_roll_v += self.rng.uniform(-1.6, 1.6) * 28.0 * kick_mul
        self.kick_z_v += 0.6 * 32.0 * kick_mul
        self.cam_shake_t = 0.060
        self.cam_shake_roll = self.rng.choice((-0.35, 0.35)) * kick_mul
        self.recoil_pitch = min(14.0, self.recoil_pitch + self.rng.uniform(0.9, 1.65) * kick_mul)
        self.recoil_yaw += self.rng.uniform(-0.65, 0.65) * kick_mul
        self.spread_deg = min(4.2, self.spread_deg + (0.28 if self.ads else 0.65))

        self.audio.play(f"shot_{(self._shot_idx % 3) + 1}")
        self._shot_idx += 1
        self._burst_count += 1
        self._was_firing = True

        eye_loc, eye_rot = self._eye_loc_rot()
        fv = unreal.MathLibrary.get_forward_vector(eye_rot)
        rv = unreal.MathLibrary.get_right_vector(eye_rot)
        uv = unreal.MathLibrary.get_up_vector(eye_rot)

        # Randomize slight ballistic dispersion inside cone
        sp_rad = math.radians(self.spread_deg * (0.22 if self.ads else 0.75))
        sx_a = self.rng.uniform(-sp_rad, sp_rad)
        sy_a = self.rng.uniform(-sp_rad, sp_rad)
        dx = fv.x + rv.x * sx_a + uv.x * sy_a
        dy = fv.y + rv.y * sx_a + uv.y * sy_a
        dz = fv.z + rv.z * sx_a + uv.z * sy_a
        dl = max(1e-5, math.sqrt(dx * dx + dy * dy + dz * dz))
        dx, dy, dz = dx / dl, dy / dl, dz / dl

        # World raycast to find max solid distance (ignoring breached arch holes)
        max_range = 150000.0 if getattr(self.rt, "sandbox_p6_mode", False) else 32000.0
        world_hit = None
        trace_start = eye_loc
        trace_end = unreal.Vector(eye_loc.x + dx * max_range, eye_loc.y + dy * max_range, eye_loc.z + dz * max_range)
        ab = getattr(self.rt, "arch_breach", None)
        ignores_shot = list(self._get_trace_ignores())
        rd_ig = getattr(self, "recon_drone", None)
        if rd_ig is not None:
            if dz > 0.08 and hasattr(rd_ig, "_get_long_ray_ignores"):
                ignores_shot.extend(rd_ig._get_long_ray_ignores())
            for _ig_a in (getattr(rd_ig, "drone_act", None), getattr(rd_ig, "player_body_act", None)):
                if _ig_a:
                    ignores_shot.append(_ig_a)
            for _ca in getattr(rd_ig, "carrier_fpv_actors", []) or []:
                if _ca:
                    ignores_shot.append(_ca)
            if getattr(rd_ig, "fpv", None):
                for _fd in getattr(rd_ig.fpv, "drones", []) or []:
                    if _fd.get("act"):
                        ignores_shot.append(_fd["act"])
        for _step in range(3):
            h = unreal.SystemLibrary.line_trace_single(
                self.w_sim, trace_start, trace_end,
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False, ignores_shot,
                unreal.DrawDebugTrace.NONE, True,
            )
            if not h:
                world_hit = None
                break
            cand = h.to_tuple()[5]
            if ab and ab.passable(cand.x, cand.y, cand.z):
                trace_start = unreal.Vector(cand.x + dx * 25.0, cand.y + dy * 25.0, cand.z + dz * 25.0)
                world_hit = None
                continue
            world_hit = cand
            break
        world_dist = max_range
        if world_hit:
            world_dist = max(40.0, math.sqrt((world_hit.x - eye_loc.x) ** 2 + (world_hit.y - eye_loc.y) ** 2 + (world_hit.z - eye_loc.z) ** 2))

        # Ray-cone intersection (checks unoccluded enemies, enemy FPVs, and Enemy Mothership up to world_dist)
        pool_e = self.rt.enemies + ([self.rt.general_unit] if self.rt.general_unit else [])
        best_e = None
        best_fpv = None
        hit_mothership = False
        best_d = world_dist
        for e in pool_e:
            vx, vy, vz = e["x"] - eye_loc.x, e["y"] - eye_loc.y, e["z"] - eye_loc.z
            proj = vx * dx + vy * dy + vz * dz
            if proj < 60.0 or proj > best_d:
                continue
            perp2 = max(0.0, (vx * vx + vy * vy + vz * vz) - proj * proj)
            hit_r_cm = {
                "FPV_KAMIKAZE": 85.0,
                "LOITERING_WING": 145.0,
                "SQUAD_LEADER": 165.0,
                "DRONE_GENERAL": 260.0,
                "UGV_GROUND": 155.0,
                "BTR_APC": 265.0,
                "USV_NAVAL": 220.0,
            }.get(e["kind"], 110.0)
            eff_r = max(hit_r_cm, proj * 0.028)
            if perp2 <= eff_r * eff_r:
                best_d = proj
                best_e = e

        rd = getattr(self, "recon_drone", None)
        if rd and getattr(rd, "fpv", None):
            for fd in getattr(rd.fpv, "drones", []):
                q = fd.get("quad")
                if not q:
                    continue
                vx, vy, vz = float(q.x_cm) - eye_loc.x, float(q.y_cm) - eye_loc.y, float(q.z_cm) - eye_loc.z
                proj = vx * dx + vy * dy + vz * dz
                if proj < 60.0 or proj > best_d:
                    continue
                perp2 = max(0.0, (vx * vx + vy * vy + vz * vz) - proj * proj)
                eff_r = max(105.0, proj * 0.022)
                if perp2 <= eff_r * eff_r:
                    best_d = proj
                    best_e = None
                    best_fpv = fd

        if rd and rd.deployed and (not rd.active) and float(getattr(rd, "downed_respawn_t", 0.0)) <= 0.0:
            vx, vy, vz = float(rd.x) - eye_loc.x, float(rd.y) - eye_loc.y, float(rd.z) - eye_loc.z
            proj = vx * dx + vy * dy + vz * dz
            if 120.0 <= proj <= best_d:
                perp2 = max(0.0, (vx * vx + vy * vy + vz * vz) - proj * proj)
                eff_r = max(235.0, proj * 0.018)
                if perp2 <= eff_r * eff_r:
                    best_d = proj
                    best_e = None
                    best_fpv = None
                    hit_mothership = True

        muzzle_loc = self._current_muzzle_loc(eye_loc, eye_rot)
        start_pt = (muzzle_loc.x, muzzle_loc.y, muzzle_loc.z)

        def _spawn_hit_sparks(pt_xyz):
            if not self.pool_hit_sparks:
                return
            d_cam = math.sqrt((pt_xyz[0] - eye_loc.x) ** 2 + (pt_xyz[1] - eye_loc.y) ** 2 + (pt_xyz[2] - eye_loc.z) ** 2)
            if d_cam > 12000.0:
                return
            em = self.pool_hit_sparks[self.c_hit_sparks % len(self.pool_hit_sparks)]
            self.c_hit_sparks += 1
            em.set_actor_location(unreal.Vector(*pt_xyz), False, True)
            if em.particle_system_component:
                em.particle_system_component.activate(True)

        if hit_mothership and rd:
            end_pt = (float(rd.x), float(rd.y), float(rd.z))
            self._spawn_fps_tracer(start_pt, end_pt)
            _spawn_hit_sparks(end_pt)
            _, killed_ms = rd.apply_player_weapon_hit(34.0, "ak47", "БОЕЦ [АК-47]")
            self.match_aa_hits += 1
            self.audio.play("bullet_hit")
            self.hitmarker_t = 0.20
            self.kill_marker = bool(killed_ms)
            if killed_ms:
                self.player_kills += 1
                self.match_mothership_kills += 1
        elif best_fpv and rd and getattr(rd, "fpv", None):
            qf = best_fpv["quad"]
            end_pt = (float(qf.x_cm), float(qf.y_cm), float(qf.z_cm))
            self._spawn_fps_tracer(start_pt, end_pt)
            _spawn_hit_sparks(end_pt)
            _, killed_fpv = rd.fpv.apply_player_weapon_hit(best_fpv, 38.0, "ak47", "БОЕЦ [АК-47]")
            self.match_aa_hits += 1
            self.audio.play("bullet_hit")
            self.hitmarker_t = 0.20
            self.kill_marker = bool(killed_fpv)
            if killed_fpv:
                self.player_kills += 1
                self.match_fpv_kills += 1
        elif best_e:
            end_pt = (best_e["x"], best_e["y"], best_e["z"])
            self._spawn_fps_tracer(start_pt, end_pt)
            _spawn_hit_sparks(end_pt)
            dmg = self.WEAPON_DAMAGE.get(best_e["kind"], 35.0)
            best_e["hp"] -= dmg
            self.audio.play("bullet_hit")
            self.hitmarker_t = 0.17
            self.kill_marker = (best_e["hp"] <= 0.0)
            if best_e["hp"] <= 0.0:
                self.player_kills += 1
                kf = getattr(self.rt, "kill_feed", None)
                if kf is not None:
                    ek = str(best_e.get("kind", ""))
                    kf.record_direct_kill(
                        "БОЕЦ [АК-47]",
                        "ak47",
                        ek,
                        team="FRIENDLY",
                        is_hvt=(ek in ("DRONE_GENERAL", "SQUAD_LEADER", "BTR_APC")),
                    )
                self.rt._kill_enemy(best_e, hit_vfx=True, bounty_mul=1.5)
                if best_e is not self.rt.general_unit:
                    self.rt.enemies = [x for x in self.rt.enemies if x is not best_e]
        else:
            if world_hit:
                end_pt = (world_hit.x, world_hit.y, world_hit.z)
                _spawn_hit_sparks(end_pt)
                self.rt.destr_eng._spawn_smoke_puff(
                    world_hit.x, world_hit.y, world_hit.z + 8.0, 0.0, 0.0, 55.0, sc0=0.45, sc1=1.25, dur=0.55, is_dust=True
                )
            else:
                end_pt = (eye_loc.x + dx * 18000.0, eye_loc.y + dy * 18000.0, eye_loc.z + dz * 18000.0)
            self._spawn_fps_tracer(start_pt, end_pt)

        if self.ak_body:
            self._eject_shell(self.ak_body.get_actor_location(), self.ak_body.get_actor_rotation())
        if self.muzzle_sparks and self.muzzle_sparks.particle_system_component:
            self.muzzle_sparks.set_actor_location_and_rotation(muzzle_loc, eye_rot, False, True)
            self.muzzle_sparks.particle_system_component.activate(True)
        if self.muzzle_smoke and self.muzzle_smoke.particle_system_component and (self._shot_idx % 2 == 1):
            smoke_loc = unreal.Vector(
                muzzle_loc.x + fv.x * 22.0 - uv.x * 4.0,
                muzzle_loc.y + fv.y * 22.0 - uv.y * 4.0,
                muzzle_loc.z + fv.z * 22.0 - uv.z * 4.0,
            )
            self.muzzle_smoke.set_actor_location_and_rotation(smoke_loc, eye_rot, False, True)
            self.muzzle_smoke.particle_system_component.activate(True)
        if self.muzzle_light:
            self.muzzle_light.set_actor_hidden_in_game(False)
            self.muzzle_light.set_actor_location(muzzle_loc, False, True)
            self.muzzle_light.point_light_component.set_intensity(8.0)

        if self.mag_ammo == 0 and self.reserve_ammo > 0:
            self.start_reload()
        return True

    def _spawn_fps_tracer(self, start_pt, end_pt):
        if not self.pool_fps_tracers:
            return
        dx, dy, dz = end_pt[0] - start_pt[0], end_pt[1] - start_pt[1], end_pt[2] - start_pt[2]
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dist < 300.0:
            return
        ux, uy, uz = dx / dist, dy / dist, dz / dist
        head0 = 60.0
        streak_len = min(800.0, max(200.0, dist * 0.35))
        act = self.pool_fps_tracers[self.c_fps_tracer % len(self.pool_fps_tracers)]
        self.c_fps_tracer += 1
        self.active_fps_tracers = [t for t in self.active_fps_tracers if t["act"] != act]
        self.rt._show(act)
        smc = act.static_mesh_component
        if smc:
            if self.tracer_mat:
                smc.set_material(0, self.tracer_mat)
            smc.set_world_scale3d(
                unreal.Vector(streak_len / self._tracer_base_len_cm, self._tracer_thick_scale, self._tracer_thick_scale)
            )
        yaw = math.degrees(math.atan2(uy, ux))
        pitch = math.degrees(math.atan2(uz, max(1e-4, math.hypot(ux, uy))))
        rot = unreal.Rotator(roll=0.0, pitch=pitch, yaw=yaw)
        mid_d = head0 - 0.5 * streak_len
        act.set_actor_location_and_rotation(
            unreal.Vector(start_pt[0] + ux * mid_d, start_pt[1] + uy * mid_d, start_pt[2] + uz * mid_d),
            rot, False, True,
        )
        self.active_fps_tracers.append({
            "act": act,
            "sx": start_pt[0], "sy": start_pt[1], "sz": start_pt[2],
            "ux": ux, "uy": uy, "uz": uz,
            "rot": rot,
            "head": head0,
            "max_dist": dist,
            "len": streak_len,
            "speed": 26000.0,
        })

    def _tick_fps_tracers(self, dt: float):
        rem = []
        for tr in self.active_fps_tracers:
            tr["head"] += tr["speed"] * dt
            if tr["head"] >= tr["max_dist"]:
                self.rt._hide(tr["act"])
                continue
            cur_len = min(tr["len"], tr["head"])
            mid_d = tr["head"] - 0.5 * cur_len
            smc = tr["act"].static_mesh_component
            if smc:
                smc.set_world_scale3d(
                    unreal.Vector(cur_len / self._tracer_base_len_cm, self._tracer_thick_scale, self._tracer_thick_scale)
                )
            tr["act"].set_actor_location_and_rotation(
                unreal.Vector(tr["sx"] + tr["ux"] * mid_d, tr["sy"] + tr["uy"] * mid_d, tr["sz"] + tr["uz"] * mid_d),
                tr["rot"], False, True,
            )
            rem.append(tr)
        self.active_fps_tracers = rem

    def _update_render_profile(self, force: bool = False):
        if getattr(self, "recon_drone", None) and self.recon_drone.active:
            self.recon_drone._update_zoom_cvar(force=force)
            return
        self.elev_cm = self.z - self.rt._fast_ground_z(self.x, self.y)
        if self.render_profile is None:
            target = "HIGH" if self.elev_cm > 1000.0 else "GROUND"
        elif self.elev_cm > 1000.0:
            target = "HIGH"
        elif self.elev_cm < 700.0:
            target = "GROUND"
        else:
            target = self.render_profile
        if force or target != self.render_profile:
            self.render_profile = target
            cvars = RENDER_PROFILE_HIGH if target == "HIGH" else RENDER_PROFILE_GROUND
            for cv in cvars:
                unreal.SystemLibrary.execute_console_command(self.w_sim, cv)

    def fire_gp25(self) -> bool:
        if self.downed or self.overview_mode or self.grenades <= 0 or not self.pool_gp25:
            return False
        self.grenades -= 1
        eye_loc, eye_rot = self._eye_loc_rot()
        fv = unreal.MathLibrary.get_forward_vector(eye_rot)
        gp = self.pool_gp25[self.c_gp25 % len(self.pool_gp25)]
        self.c_gp25 += 1
        self.active_gp25 = [g for g in self.active_gp25 if g["act"] != gp]
        self.rt._show(gp)
        sp_loc = eye_loc + fv * 55.0
        gp.set_actor_location_and_rotation(sp_loc, eye_rot, False, True)
        self.active_gp25.append({
            "act": gp, "x": sp_loc.x, "y": sp_loc.y, "z": sp_loc.z,
            "vx": fv.x * 4600.0, "vy": fv.y * 4600.0, "vz": fv.z * 4600.0 + 360.0, "t": 0.0,
        })
        self.audio.play("gp25_launch")
        self.recoil_pitch = min(14.0, self.recoil_pitch + 3.2)
        return True

    def _detonate_gp25(self, gx: float, gy: float, gz: float, bkey: str = None, hit_info=None):
        fl_z = self.rt._fast_ground_z(gx, gy)
        self.rt._trigger_vfx_exp((gx, gy, gz), scale_val=1.15)
        self.rt.destr_eng.spawn_detonation_vfx((gx, gy, gz), fl_z, scale_mul=1.25, emit_rising_plume=True)
        if hasattr(self.rt, "spawn_scorch_decal"):
            hit_norm = (0.0, 0.0, 1.0)
            if hit_info and hit_info[0]:
                try:
                    hn = hit_info[0][7]
                    hit_norm = (float(hn.x), float(hn.y), float(hn.z))
                except Exception:
                    pass
            try:
                self.rt.spawn_scorch_decal((gx, gy, gz), hit_norm, radius_cm=215.0)
            except Exception:
                pass
        d_me = math.sqrt((gx - self.x) ** 2 + (gy - self.y) ** 2 + (gz - self.z) ** 2)
        gp_delay_s = min(1.5, max(0.0, d_me / 34300.0))
        breached = bool(hit_info and getattr(self.rt, "arch_breach", None) and self.rt.arch_breach.make_breach(*hit_info))
        if breached:
            if d_me < 4800.0:
                self.audio.play_delayed(f"wall_breach_{(self._breach_sfx_idx % 2) + 1}", gp_delay_s)
                self._breach_sfx_idx += 1
            else:
                self.audio.play_delayed("wall_breach_far", gp_delay_s)
        else:
            self.audio.play_delayed("gp25_boom" if d_me < 4500.0 else "gp25_boom_far", gp_delay_s)
        self.audio.play_delayed("arty_canyon_echo_far", gp_delay_s + 0.20)

        if d_me < 1500.0:
            s_pow = max(0.35, 1.0 - d_me / 1500.0)
            self.recoil_pitch = min(14.0, self.recoil_pitch + 2.5 * s_pow)
            self.kick_roll_v += self.rng.choice((-1.0, 1.0)) * 38.0 * s_pow
            self.cam_shake_t = max(self.cam_shake_t, 0.14)
            self.cam_shake_roll = self.rng.choice((-0.85, 0.85)) * s_pow

        hit_bk = bkey
        if hit_bk is None:
            best_bk, best_d = None, 260.0
            for bk in self.rt.bldg_boxes:
                d_b = self.rt._dist_to_box_2d(gx, gy, bk)
                if d_b <= best_d:
                    best_d = d_b
                    best_bk = bk
            hit_bk = best_bk
        if hit_bk is not None:
            self.rt._damage_building_structure(
                hit_bk, (gx, gy, gz), struct_dmg=20.0, breach_panels=0, cause_ru="ВОГ-25 бойца"
            )

        rad = 850.0
        rem = []
        hit_any = False
        for e in self.rt.enemies:
            d = math.sqrt((e["x"] - gx) ** 2 + (e["y"] - gy) ** 2 + (e["z"] - gz) ** 2)
            if d <= rad:
                dmg = 240.0 * max(0.35, 1.0 - d / rad)
                e["hp"] -= dmg
                hit_any = True
                if e["hp"] <= 0.0:
                    self.player_kills += 1
                    kf = getattr(self.rt, "kill_feed", None)
                    if kf is not None:
                        ek = str(e.get("kind", ""))
                        kf.record_direct_kill(
                            "БОЕЦ [ГП-25]",
                            "gp25",
                            ek,
                            team="FRIENDLY",
                            is_hvt=(ek in ("DRONE_GENERAL", "SQUAD_LEADER", "BTR_APC")),
                        )
                    self.rt._kill_enemy(e, hit_vfx=True, bounty_mul=1.5)
                    continue
            rem.append(e)
        self.rt.enemies = rem
        killed_any = False
        rd = getattr(self, "recon_drone", None)
        if rd and getattr(rd, "fpv", None):
            for fd in list(getattr(rd.fpv, "drones", [])):
                qf = fd.get("quad")
                if not qf:
                    continue
                d_f = math.sqrt((float(qf.x_cm) - gx) ** 2 + (float(qf.y_cm) - gy) ** 2 + (float(qf.z_cm) - gz) ** 2)
                if d_f <= rad:
                    hit_any = True
                    self.match_aa_hits += 1
                    _, kf_b = rd.fpv.apply_player_weapon_hit(fd, 140.0, "gp25", "БОЕЦ [ГП-25]")
                    if kf_b:
                        self.player_kills += 1
                        self.match_fpv_kills += 1
                        killed_any = True
        if rd and rd.deployed and (not rd.active) and float(getattr(rd, "downed_respawn_t", 0.0)) <= 0.0:
            d_ms = math.sqrt((float(rd.x) - gx) ** 2 + (float(rd.y) - gy) ** 2 + (float(rd.z) - gz) ** 2)
            if d_ms <= rad * 1.15:
                hit_any = True
                self.match_aa_hits += 1
                _, km_b = rd.apply_player_weapon_hit(115.0, "gp25", "БОЕЦ [ГП-25]")
                if km_b:
                    self.player_kills += 1
                    self.match_mothership_kills += 1
                    killed_any = True
        if hit_any:
            self.hitmarker_t = 0.22
            self.kill_marker = True or killed_any

    def step_physics(self, dt: float, move_fwd: float = 0.0, move_right: float = 0.0, sprint: bool = False, crouch: bool = False, jump: bool = False):
        if self.downed or self.overview_mode:
            return
        self.crouched = bool(crouch)
        self.sprinting = bool(sprint and move_fwd > 0.1 and not self.ads and not self.crouched and self.reload_t <= 0.0)
        target_eye = 106.0 if self.crouched else 168.0
        self.eye_h += (target_eye - self.eye_h) * min(1.0, 12.0 * dt)

        spd = 260.0 if self.crouched else (410.0 if self.ads else (710.0 if self.sprinting else 460.0))
        yr = math.radians(self.yaw)
        fx, fy = math.cos(yr), math.sin(yr)
        rx, ry = -fy, fx
        mx = fx * move_fwd + rx * move_right
        my = fy * move_fwd + ry * move_right
        mlen = math.hypot(mx, my)
        if mlen > 1e-4:
            mx /= mlen
            my /= mlen
        self.speed_2d = (mlen > 1e-4) * spd

        if mlen > 1e-4:
            ignores = self._get_trace_ignores()
            step_x = mx * spd * dt
            step_y = my * spd * dt
            waist_z = self.z + 95.0
            ab = getattr(self.rt, "arch_breach", None)
            hw = unreal.SystemLibrary.sphere_trace_single(
                self.w_sim,
                unreal.Vector(self.x, self.y, waist_z),
                unreal.Vector(self.x + step_x * 1.4, self.y + step_y * 1.4, waist_z),
                32.0,
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False,
                ignores,
                unreal.DrawDebugTrace.NONE,
                True,
            )
            if hw:
                nx_try, ny_try = self.x + step_x, self.y + step_y
                if not (ab and ab.passable(nx_try, ny_try, self.z + 60.0) and ab.passable(nx_try, ny_try, self.z + 150.0)):
                    ht = hw.to_tuple()
                    start_pen = bool(ht[1])
                    hn = ht[7]
                    if start_pen:
                        # Do not slide against -SweepDir on initial overlap; probe destination clearance instead
                        hw_dst = unreal.SystemLibrary.sphere_trace_single(
                            self.w_sim,
                            unreal.Vector(nx_try, ny_try, waist_z),
                            unreal.Vector(nx_try + mx * 6.0, ny_try + my * 6.0, waist_z),
                            22.0,
                            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                            False,
                            ignores,
                            unreal.DrawDebugTrace.NONE,
                            True,
                        )
                        if hw_dst and bool(hw_dst.to_tuple()[1]):
                            step_x, step_y = 0.0, 0.0
                    elif abs(float(hn.z)) < 0.72:
                        hn_len = math.hypot(float(hn.x), float(hn.y))
                        if hn_len > 1e-4:
                            wnx, wny = float(hn.x) / hn_len, float(hn.y) / hn_len
                            dot = step_x * wnx + step_y * wny
                            if dot < 0.0:
                                step_x -= wnx * dot
                                step_y -= wny * dot
                                if math.hypot(step_x, step_y) > 1e-3:
                                    nx_sl, ny_sl = self.x + step_x, self.y + step_y
                                    if not (ab and ab.passable(nx_sl, ny_sl, self.z + 60.0) and ab.passable(nx_sl, ny_sl, self.z + 150.0)):
                                        hw2 = unreal.SystemLibrary.sphere_trace_single(
                                            self.w_sim,
                                            unreal.Vector(self.x, self.y, waist_z),
                                            unreal.Vector(self.x + step_x * 1.35, self.y + step_y * 1.35, waist_z),
                                            30.0,
                                            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                                            False,
                                            ignores,
                                            unreal.DrawDebugTrace.NONE,
                                            True,
                                        )
                                        if hw2 and abs(float(hw2.to_tuple()[7].z)) < 0.72:
                                            step_x, step_y = 0.0, 0.0
            nx, ny = self.x + step_x, self.y + step_y
            # Prevent wading out into deep Pripyat River bottom
            if self.rt._fast_ground_z(nx, ny) >= (RIVER_Z_CM + self.sz + 45.0):
                self.x, self.y = nx, ny
            self.bob_phase += dt * (11.5 if self.sprinting else 8.2)
            if self.grounded and self.bob_phase >= self._next_step_phase:
                self._next_step_phase += math.pi
                self.audio.play(f"footstep_{self.rng.randint(1, 4)}")

        # Vertical ground check with 48cm stair/rubble step-up & smooth gravity
        was_grounded = self.grounded
        gz_c = getattr(self, "_gz_cache", None)
        if (
            mlen <= 1e-4
            and self.grounded
            and (not jump)
            and gz_c is not None
            and abs(self.x - gz_c[0]) < 2.0
            and abs(self.y - gz_c[1]) < 2.0
            and gz_c[3] < 0.35
        ):
            gz = float(gz_c[2])
            self._gz_cache = (gz_c[0], gz_c[1], gz, float(gz_c[3]) + dt)
        else:
            gz = self._ground_trace_z(self.x, self.y, self.z)
            self._gz_cache = (self.x, self.y, float(gz), 0.0)
        if self.grounded and jump:
            self.vz = 640.0
            self.grounded = False
        if self.grounded and (gz - self.z) <= 52.0 and (self.z - gz) <= 42.0:
            self.z = gz
            self.vz = 0.0
        else:
            self.grounded = False
            self.vz -= 1960.0 * dt
            self.z += self.vz * dt
            if self.z <= gz:
                self.z = gz
                self.vz = 0.0
                self.grounded = True
        if (not was_grounded) and self.grounded:
            self.audio.play(f"footstep_{self.rng.randint(1, 4)}")

    def _anim_comp_tf(self, bn: str, t: float):
        tf = unreal.Transform()
        b = bn
        for _ in range(64):
            if not b or str(b) == "None":
                break
            loc = unreal.AnimationLibrary.get_bone_pose_for_time(self.anim_reload, str(b), float(t), False)
            tf = unreal.MathLibrary.compose_transforms(tf, loc)
            b = self.arms_comp.get_parent_bone(b)
        return tf

    def _current_muzzle_loc(self, eye_loc, eye_rot):
        if self.ak_body:
            gtf = unreal.Transform(self.ak_body.get_actor_location(), self.ak_body.get_actor_rotation(), unreal.Vector(1.0, 1.0, 1.0))
            return unreal.MathLibrary.transform_location(gtf, unreal.Vector(*self.muzzle_xyz_cm))
        return eye_loc + unreal.MathLibrary.get_forward_vector(eye_rot) * 55.0

    def _sync_camera_and_viewmodel(self, dt: float):
        if self.overview_mode or (getattr(self, "recon_drone", None) and self.recon_drone.active):
            self._show_viewmodel(False)
            return
        if not self._piloting_cam:
            self.ensure_camera_pilot(True)
        self._show_viewmodel(True)
        eye_loc, eye_rot = self._eye_loc_rot()
        if self.downed:
            eye_loc = unreal.Vector(self.x, self.y, self.z + 32.0)
            eye_rot = unreal.Rotator(18.0, 22.0, self.yaw)

        # Spring-damper recoil & weapon kick (`BF:BC` punchy feel)
        sdt = min(0.033, max(0.001, dt))
        k_sp, c_sp = 420.0, 38.0
        for attr_x, attr_v in (("recoil_back", "recoil_back_v"), ("kick_roll", "kick_roll_v"), ("kick_z", "kick_z_v")):
            xv = getattr(self, attr_x)
            vv = getattr(self, attr_v)
            vv += (-k_sp * xv - c_sp * vv) * sdt
            xv += vv * sdt
            if abs(xv) < 1e-4 and abs(vv) < 1e-3:
                xv = vv = 0.0
            setattr(self, attr_x, max(-2.5, min(6.5, xv)))
            setattr(self, attr_v, vv)

        # Crisp bolt recoil curve: snaps back in 0.025s (`t` 0.065->0.040) & returns by 0.065s (`t` 0.040->0)
        bolt_back = 0.0
        if self.bolt_t > 0.0:
            if self.bolt_t > 0.040:
                u = (0.065 - self.bolt_t) / 0.025
            else:
                u = self.bolt_t / 0.040
            bolt_back = -5.4 * max(0.0, min(1.0, u))

        reloading = self.reload_t > 0.0
        fov = 86.0 - 22.0 * self.ads_alpha
        fov_changed = abs(fov - float(getattr(self, "_last_fov", -1.0))) > 0.02

        pose_sig = (
            round(float(eye_loc.x), 2),
            round(float(eye_loc.y), 2),
            round(float(eye_loc.z), 2),
            round(float(eye_rot.pitch), 3),
            round(float(eye_rot.yaw), 3),
            round(float(eye_rot.roll), 3),
            round(float(self.ads_alpha), 4),
            round(float(self.recoil_back), 4),
            round(float(self.kick_roll), 4),
            round(float(self.kick_z), 4),
            round(float(self.bob_phase), 3),
            round(float(bolt_back), 4),
            bool(reloading),
            bool(self.sprinting),
        )
        if (not fov_changed) and (not reloading) and pose_sig == getattr(self, "_last_vm_pose_sig", None):
            return
        self._last_vm_pose_sig = pose_sig

        if self.fps_cam:
            self.fps_cam.set_actor_location_and_rotation(eye_loc, eye_rot, False, True)
            if fov_changed and self.fps_cam.camera_component:
                self.fps_cam.camera_component.set_field_of_view(fov)
        applied_fast = False
        try:
            from recon_drone_player import get_viewport_fov_driver
            drv = get_viewport_fov_driver()
            applied_fast = drv.apply_camera_pose(
                eye_loc.x,
                eye_loc.y,
                eye_loc.z,
                eye_rot.pitch,
                eye_rot.yaw,
                eye_rot.roll,
            )
            if not applied_fast:
                unreal.EditorLevelLibrary.set_level_viewport_camera_info(eye_loc, eye_rot)
            if fov_changed:
                drv.apply_fov(fov, update_stored=True)
                self._last_fov = fov
        except Exception:
            if not applied_fast:
                unreal.EditorLevelLibrary.set_level_viewport_camera_info(eye_loc, eye_rot)

        # Interpolate skeletal hands + AKM pose cleanly between Hip-Fire, Iron-Sight ADS, Sprint & Reload
        def _ss(x: float) -> float:
            c = max(0.0, min(1.0, x))
            return c * c * (3.0 - 2.0 * c)

        a = self.ads_alpha
        hip = tuple(self.vm_hip_loc)
        ads_p = (34.0, -self.sight_y_cm, -self.sight_z_cm)
        lx = hip[0] + (ads_p[0] - hip[0]) * a - self.recoil_back
        ly = hip[1] + (ads_p[1] - hip[1]) * a
        lz = hip[2] + (ads_p[2] - hip[2]) * a + self.kick_z * (1.0 - 0.55 * a)

        sprint_a = 1.0 if (self.sprinting and not self.ads) else 0.0
        ly += -3.5 * sprint_a
        lz += -2.8 * sprint_a
        sway_y = math.sin(self.bob_phase * 0.5) * 0.45 * (1.0 - 0.85 * a)
        sway_z = abs(math.cos(self.bob_phase * 0.5)) * 0.40 * (1.0 - 0.85 * a)

        pitch_gun = (self.vm_hip_rot[0] * (1.0 - a)) + (self.recoil_back * 1.1) - (10.0 * sprint_a)
        yaw_gun = (self.vm_hip_rot[1] * (1.0 - a)) - (24.0 * sprint_a)
        roll_gun = (self.vm_hip_rot[2] * (1.0 - a)) + self.kick_roll * (1.0 - 0.5 * a)

        anim_pos = 0.0
        frame_now = 0.0
        if reloading:
            p = max(0.0, min(1.0, 1.0 - (self.reload_t / self.reload_dur)))
            env = _ss(p / 0.15) * (1.0 - _ss((p - 0.85) / 0.15))
            lx += self.vm_reload_loc[0] * env
            ly += self.vm_reload_loc[1] * env
            lz += self.vm_reload_loc[2] * env
            pitch_gun += self.vm_reload_rot[0] * env
            yaw_gun += self.vm_reload_rot[1] * env
            roll_gun += self.vm_reload_rot[2] * env
            anim_pos = p * self.anim_len
            frame_now = p * float(self.reload_mf.get("frames", 96))

        cam_tf = unreal.Transform(eye_loc, eye_rot, unreal.Vector(1.0, 1.0, 1.0))
        gun_loc = unreal.MathLibrary.transform_location(cam_tf, unreal.Vector(lx, ly + sway_y, lz - sway_z))
        gun_rot = unreal.MathLibrary.transform_rotation(cam_tf, unreal.Rotator(roll_gun, pitch_gun, yaw_gun))
        gun_tf = unreal.Transform(gun_loc, gun_rot, unreal.Vector(1.0, 1.0, 1.0))

        if self.arms:
            self.arms.set_actor_location_and_rotation(gun_loc, gun_rot, False, True)

        magA_b = self.reload_mf["magA_bone"]
        magB_b = self.reload_mf["magB_bone"]
        bolt_b = self.reload_mf["bolt_bone"]
        body_b = self.reload_mf.get("body_bone", "bn_AK_Grip_05")

        if self.arms_comp:
            if not self._rig_ready:
                for bn in (magA_b, magB_b, bolt_b, body_b):
                    if self.arms_comp.get_bone_index(bn) == -1:
                        bnames = [str(self.arms_comp.get_bone_name(i)) for i in range(self.arms_comp.get_num_bones())]
                        raise RuntimeError(f"Missing bone {bn} in SK_FPS_Arms! Bones={bnames}")
                self._rel_bones[magA_b] = unreal.MathLibrary.invert_transform(self._anim_comp_tf(magA_b, 0.0))
                self._rel_bones[bolt_b] = unreal.MathLibrary.invert_transform(self._anim_comp_tf(bolt_b, 0.0))
                self._rel_bones[body_b] = unreal.MathLibrary.invert_transform(self._anim_comp_tf(body_b, 0.0))
                self._rel_bones[magB_b] = unreal.MathLibrary.invert_transform(self._anim_comp_tf(magB_b, self.anim_len))
                self._rig_ready = True
            if reloading or getattr(self, "_last_anim_pos", -1.0) != 0.0:
                self.arms_comp.set_position(anim_pos, False)
                self._last_anim_pos = anim_pos

        def _bone_part_tf(bn: str, extra_x: float = 0.0):
            if reloading and self._rig_ready and self.arms_comp and bn in self._rel_bones:
                s_now = self.arms_comp.get_socket_transform(bn, unreal.RelativeTransformSpace.RTS_COMPONENT)
                delta = unreal.MathLibrary.compose_transforms(self._rel_bones[bn], s_now)
                if extra_x != 0.0:
                    delta = unreal.MathLibrary.compose_transforms(
                        delta, unreal.Transform(unreal.Vector(extra_x, 0.0, 0.0), unreal.Rotator(0.0, 0.0, 0.0), unreal.Vector(1.0, 1.0, 1.0))
                    )
                return unreal.MathLibrary.compose_transforms(delta, gun_tf)
            if extra_x != 0.0:
                return unreal.MathLibrary.compose_transforms(
                    unreal.Transform(unreal.Vector(extra_x, 0.0, 0.0), unreal.Rotator(0.0, 0.0, 0.0), unreal.Vector(1.0, 1.0, 1.0)),
                    gun_tf,
                )
            return gun_tf

        if self.ak_body:
            if reloading:
                tf_body = _bone_part_tf(body_b)
                self.ak_body.set_actor_location_and_rotation(tf_body.translation, tf_body.rotation.rotator(), False, True)
            else:
                self.ak_body.set_actor_location_and_rotation(gun_loc, gun_rot, False, True)

        mA_w = self.reload_mf.get("magA_visible_frames", [0, 47])
        mB_w = self.reload_mf.get("magB_visible_frames", [4, 96])
        show_magA = (not reloading) or (mA_w[0] <= frame_now <= mA_w[1])
        show_magB = reloading and (mB_w[0] <= frame_now <= mB_w[1])

        if self.ak_mag:
            if show_magA != getattr(self, "_magA_vis", None):
                self._magA_vis = show_magA
                if show_magA:
                    self.rt._show(self.ak_mag)
                else:
                    self.rt._hide(self.ak_mag)
            if show_magA:
                if reloading:
                    tf_a = _bone_part_tf(magA_b)
                    self.ak_mag.set_actor_location_and_rotation(tf_a.translation, tf_a.rotation.rotator(), False, True)
                else:
                    self.ak_mag.set_actor_location_and_rotation(gun_loc, gun_rot, False, True)

        if self.ak_mag2:
            if show_magB != getattr(self, "_magB_vis", None):
                self._magB_vis = show_magB
                if show_magB:
                    self.rt._show(self.ak_mag2)
                else:
                    self.rt._hide(self.ak_mag2)
            if show_magB:
                tf_b = _bone_part_tf(magB_b)
                self.ak_mag2.set_actor_location_and_rotation(tf_b.translation, tf_b.rotation.rotator(), False, True)

        if self.ak_bolt:
            if (not reloading) and bolt_back == 0.0:
                self.ak_bolt.set_actor_location_and_rotation(gun_loc, gun_rot, False, True)
            else:
                tf_bt = _bone_part_tf(bolt_b, extra_x=bolt_back)
                self.ak_bolt.set_actor_location_and_rotation(tf_bt.translation, tf_bt.rotation.rotator(), False, True)

    def tick(self, dt: float):
        self._hide_spectator_sphere()

        # Decay timers
        if self.fire_cd > 0.0:
            self.fire_cd = max(0.0, self.fire_cd - dt)
        if self._ai_breach_sfx_cd > 0.0:
            self._ai_breach_sfx_cd = max(0.0, self._ai_breach_sfx_cd - dt)
        if self.bolt_t > 0.0:
            self.bolt_t = max(0.0, self.bolt_t - dt)
        if self.cam_shake_t > 0.0:
            self.cam_shake_t = max(0.0, self.cam_shake_t - dt)
            if self.cam_shake_t <= 0.0:
                self.cam_shake_roll = 0.0
        if self.flash_t > 0.0:
            self.flash_t = max(0.0, self.flash_t - dt)
            if self.muzzle_light:
                if self.flash_t <= 0.0:
                    self.muzzle_light.point_light_component.set_intensity(0.0)
                    self.muzzle_light.set_actor_hidden_in_game(True)
                elif self.flash_t < 0.022:
                    self.muzzle_light.point_light_component.set_intensity(3.0)
        if self.hitmarker_t > 0.0:
            self.hitmarker_t = max(0.0, self.hitmarker_t - dt)
        if self.player_flare_cd > 0.0:
            self.player_flare_cd = max(0.0, self.player_flare_cd - dt)
        if self.dmg_flash_t > 0.0:
            self.dmg_flash_t = max(0.0, self.dmg_flash_t - dt)
        if self.status_banner_t > 0.0:
            self.status_banner_t = max(0.0, self.status_banner_t - dt)

        self.recoil_pitch = max(0.0, self.recoil_pitch - 24.0 * dt)
        self.recoil_yaw *= max(0.0, 1.0 - 16.0 * dt)
        self.spread_deg = max(0.55, self.spread_deg - 7.5 * dt)

        if self.reload_t > 0.0:
            self.reload_t = max(0.0, self.reload_t - dt)
            p_rel = 1.0 - (self.reload_t / max(0.01, self.reload_dur))
            if self._reload_stage == 1 and p_rel >= 0.34:
                self.audio.play("reload_mag_out")
                self._reload_stage = 2
            if self._reload_stage == 2 and p_rel >= 0.56:
                self.audio.play("reload_mag_in")
                self._reload_stage = 3
            if self._reload_stage == 3 and p_rel >= 0.78:
                self.audio.play("reload_bolt")
                self._reload_stage = 4
            if self.reload_t <= 0.0:
                self._reload_stage = 0
                need = self.mag_size - self.mag_ammo
                take = min(need, self.reserve_ammo)
                self.mag_ammo += take
                self.reserve_ammo -= take

        if self.downed:
            self.respawn_t -= dt
            if self.respawn_t <= 0.0:
                self.downed = False
                self.hp = 100.0
                self.armor = 40.0
                self.mag_ammo = 30
                self.reserve_ammo = max(self.reserve_ammo, 150)
                if getattr(self.rt, "sandbox_p6_mode", False):
                    self.deploy_at_safe(-8900.0, 24500.0, yaw_deg=-152.0)
                    self.set_banner("Боец вернулся в строй (Район Р6 — Универмаг)!", 2.5)
                else:
                    self.deploy_at(25800.0, -24800.0, yaw_deg=142.0)
                    self.set_banner("Боец вернулся в строй у штаба «Кафе Припять»!", 2.5)

        # Update supply crates & resupply check
        self.near_crate = False
        near_c = None
        for cr in self.crates:
            if cr["cd"] > 0.0:
                cr["cd"] = max(0.0, cr["cd"] - dt)
            if math.sqrt((cr["x"] - self.x) ** 2 + (cr["y"] - self.y) ** 2 + (cr["z"] - self.z) ** 2) < 280.0 and cr["cd"] <= 0.0:
                self.near_crate = True
                near_c = cr

        # Check foreground UE4 input
        def _read_move_inputs():
            fwd_v = (1.0 if (_key_down(0x57) or _key_down(0x26)) else 0.0) - (1.0 if (_key_down(0x53) or _key_down(0x28)) else 0.0)
            rgt_v = (1.0 if (_key_down(0x44) or _key_down(0x27)) else 0.0) - (1.0 if (_key_down(0x41) or _key_down(0x25)) else 0.0)
            spr_v = _key_down(0xA0) or _key_down(0x10)
            crc_v = _key_down(0xA2) or _key_down(0x11) or _key_down(0x43)
            jmp_v = self._edge(0x20)
            return fwd_v, rgt_v, spr_v, crc_v, jmp_v

        is_fg, win_rc = _fg_info()
        if is_fg and (not getattr(self, "_was_fg", False)) and (not self.overview_mode):
            self.ensure_camera_pilot(True, force=True)
        if (not is_fg) or self.overview_mode or (not self.mouse_locked):
            self._set_cursor_hidden(False)
        if is_fg and (not self._suppress_cursor_lock_on_tick):
            if self._edge(0x09):  # [Tab] toggle mouse lock / Commander Tablet cursor
                self.mouse_locked = not self.mouse_locked
                self._prev_cursor_xy = None
                self.set_banner("Мышь освобождена — ходьба WASD активна (Клик ЛКМ или Tab вернуться)" if not self.mouse_locked else "Боевой захват мыши [АК-47]", 2.2)
            if self._edge(0x56):  # [V] toggle FPS <-> Tactical Overlook
                if self.recon_drone.active:
                    self.recon_drone.exit(play_sfx=False)
                self.overview_mode = not self.overview_mode
                if self.overview_mode:
                    self.ensure_camera_pilot(False)
                    self._set_cursor_hidden(False)
                    self._ov_prev_cursor = None
                    self.rt.exit_manual_control()
                else:
                    self.mouse_locked = True
                    self._prev_cursor_xy = None
                    self.ensure_camera_pilot(True)
                    try:
                        unreal.EditorLevelLibrary.editor_set_game_view(True)
                    except Exception:
                        pass
                    self._sync_camera_and_viewmodel(dt)
            if self._edge(0x54):  # [T] toggle Recon Drone / FPV Goggles <-> Soldier
                self.recon_drone.toggle()
            elif self._edge_any(0x31, 0x61):  # [1] Always return to AK-47 Soldier
                if self.overview_mode:
                    self.overview_mode = False
                    self.mouse_locked = True
                    self._prev_cursor_xy = None
                    self.ensure_camera_pilot(True)
                if self.recon_drone.active:
                    self.recon_drone.exit(play_sfx=True)
            elif self._edge_any(0x32, 0x62):  # [2] Enter Recon Drone (or return from 4:3 FPV Goggles to Recon)
                if self.overview_mode:
                    self.overview_mode = False
                if not self.recon_drone.active:
                    self.recon_drone.enter()
                elif self.recon_drone.fpv_goggles_active:
                    self.recon_drone.fpv.exit_goggles(play_sfx=True)
            elif self._edge_any(0x33, 0x63):  # [3] Enter / Launch / Cycle 4:3 FPV Goggles from any mode
                if self.overview_mode:
                    self.overview_mode = False
                if getattr(self.recon_drone, "fpv", None):
                    if self.recon_drone.fpv_goggles_active:
                        self.recon_drone.fpv.cycle_goggles_drone()
                    else:
                        if not self.recon_drone.active:
                            self.recon_drone.enter()
                        self.recon_drone.fpv.enter_or_launch_goggles()
            if self._edge(0x79):  # [F10] Toggle UE4 native FPS/Unit stats
                unreal.SystemLibrary.execute_console_command(self.w_sim, "stat fps")
                unreal.SystemLibrary.execute_console_command(self.w_sim, "stat unit")
                self.set_banner("Переключён счётчик FPS UE4 ([F10])", 1.8)
            if self._edge(0x70):  # F1
                if self.recon_drone.active:
                    self.recon_drone.exit(play_sfx=False)
                self.overview_mode = False
                self.mouse_locked = True
                self._prev_cursor_xy = None
                if getattr(self.rt, "sandbox_p6_mode", False):
                    self.deploy_at_safe(-8900.0, 24500.0, yaw_deg=-152.0)
                else:
                    self.deploy_at_safe(25800.0, -24800.0, yaw_deg=142.0)
            elif self._edge(0x71):  # F2
                if getattr(self.rt, "sandbox_p6_mode", False):
                    if self.recon_drone.active:
                        self.recon_drone.exit(play_sfx=False)
                    self.overview_mode = False
                    self.mouse_locked = True
                    self._prev_cursor_xy = None
                    self.deploy_at_safe(-350.0, 22600.0, yaw_deg=155.0)
                else:
                    bi75 = self.rt.destr_eng.all_coords.get("res_75")
                    if bi75:
                        if self.recon_drone.active:
                            self.recon_drone.exit(play_sfx=False)
                        self.overview_mode = False
                        self.mouse_locked = True
                        self._prev_cursor_xy = None
                        cx, cy, _ = bi75["building_center_ue4_cm"]
                        self.deploy_at_safe(cx - 2800.0, cy + 2800.0, yaw_deg=-135.0)
            elif self._edge(0x72):  # F3
                if getattr(self.rt, "sandbox_p6_mode", False):
                    if self.recon_drone.active:
                        self.recon_drone.exit(play_sfx=False)
                    self.overview_mode = False
                    self.mouse_locked = True
                    self._prev_cursor_xy = None
                    self.deploy_at_safe(-17050.0, 32600.0, yaw_deg=-140.0)
                else:
                    bi29 = self.rt.destr_eng.all_coords.get("res_29")
                    if bi29 and 1 not in self.rt.destr_eng.bldg_state["res_29"]["collapsed_wings"]:
                        if self.recon_drone.active:
                            self.recon_drone.exit(play_sfx=False)
                        self.overview_mode = False
                        self.mouse_locked = True
                        self._prev_cursor_xy = None
                        cx, cy, _ = bi29["building_center_ue4_cm"]
                        self.deploy_at_safe(cx, cy, yaw_deg=140.0, z_hint=self.rt.bldg_roof_z["res_29"] + 40.0)
            elif self._edge(0x73):  # F4
                if self.recon_drone.active:
                    self.recon_drone.exit(play_sfx=False)
                self.overview_mode = False
                self.mouse_locked = True
                self._prev_cursor_xy = None
                if getattr(self.rt, "sandbox_p6_mode", False):
                    bi_u = self.rt.destr_eng.all_coords.get("univermag")
                    if bi_u:
                        ux, uy, _ = bi_u["building_center_ue4_cm"]
                        self.deploy_at_safe(ux - 100.0, uy + 100.0, yaw_deg=140.0, z_hint=self.rt.bldg_roof_z.get("univermag", 1100.0) + 40.0)
                else:
                    self.deploy_at_safe(-2200.0, 2600.0, yaw_deg=-45.0)

            fwd, rgt, spr, crc, jmp = _read_move_inputs()
            if self.overview_mode:
                self._step_overview_camera(dt, fwd, rgt, spr)
            elif self.recon_drone.active:
                in_gog = bool(self.recon_drone.fpv_goggles_active)
                fwd_d = (1.0 if (_key_down(0x57) or (in_gog and _key_down(0x26))) else 0.0) - (1.0 if (_key_down(0x53) or (in_gog and _key_down(0x28))) else 0.0)
                rgt_d = (1.0 if (_key_down(0x44) or (in_gog and _key_down(0x27))) else 0.0) - (1.0 if (_key_down(0x41) or (in_gog and _key_down(0x25))) else 0.0)
                self.recon_drone.step_active(dt, True, win_rc, fwd_d, rgt_d, spr)
            else:
                self._ov_prev_cursor = None
                # Unconditional WASD / Arrow movement & combat keys even when cursor is unlocked!
                self.ads = _key_down(0x02) and self.mouse_locked and (self.reload_t <= 0.0) and (not self.downed)
                self.ads_alpha += ((1.0 if self.ads else 0.0) - self.ads_alpha) * min(1.0, 14.0 * dt)

                self.step_physics(dt, fwd, rgt, spr, crc, jmp)

                if self._edge(0x52):  # R
                    self.start_reload()
                if self._edge(0x42):  # B: Toggle Mothership Bot AI in P6, else Fire Mode
                    if getattr(self.rt, "sandbox_p6_mode", False) and getattr(self, "recon_drone", None):
                        self.recon_drone.bot_enabled = not bool(self.recon_drone.bot_enabled)
                        st_s = "ВКЛ (ИИ атакует Р6 и Бойца!)" if self.recon_drone.bot_enabled else "ОТКЛ (мирный режим)"
                        self.set_banner(f"Бот «БПЛА-матка»: {st_s}", 2.2)
                    else:
                        self.full_auto = not self.full_auto
                        self.set_banner("Режим огня: АВТОМАТ (АВТ)" if self.full_auto else "Режим огня: ОДИНОЧНЫЙ (ОД)", 1.6)
                if self._edge(0x4E):  # N: Fire Mode toggle
                    self.full_auto = not self.full_auto
                    self.set_banner("Режим огня: АВТОМАТ (АВТ)" if self.full_auto else "Режим огня: ОДИНОЧНЫЙ (ОД)", 1.6)
                if self._edge(0x58):  # X: Player launches RSP-30 Signal Flare toward Mothership/sky
                    self.launch_player_signal_flare()
                if self._edge(0x48):  # H medkit
                    self.use_medkit()
                g_pressed = self._edge(0x47)
                f_pressed = self._edge(0x46)
                if g_pressed or f_pressed or self._edge(0x04):  # G / F / MMB GP-25
                    self.fire_gp25()
                    if g_pressed or f_pressed:
                        try:
                            unreal.EditorLevelLibrary.editor_set_game_view(True)
                        except Exception:
                            pass
                if near_c and (_key_down(0x45) or (self.mag_ammo + self.reserve_ammo < 120)):
                    near_c["cd"] = 18.0
                    self.reserve_ammo = min(self.max_reserve, self.reserve_ammo + 90)
                    self.grenades = min(6, self.grenades + 1)
                    self.hp = min(self.max_hp, self.hp + 45.0)
                    self.armor = min(self.max_armor, self.armor + 25.0)
                    self.audio.play("resupply")
                    self.set_banner("Ящик: +90 патр. 7.62, +1 ГП-25, +45 HP, +25 Брони!", 2.5)

                lmb_edge = self._edge(0x01)
                relocked_now = False
                if (not self.mouse_locked) and lmb_edge and win_rc:
                    pt_click = _POINT()
                    _U32.GetCursorPos(ctypes.byref(pt_click))
                    in_vp = (win_rc[0] + 45 < pt_click.x < win_rc[2] - 45) and (win_rc[1] + 105 < pt_click.y < win_rc[3] - 45)
                    if self._was_fg and in_vp:
                        self.mouse_locked = True
                        self._prev_cursor_xy = None
                        relocked_now = True
                        self.set_banner("Боевой захват мыши [АК-47] ([Tab] освободить курсор)", 1.6)

                if self.mouse_locked and win_rc:
                    self._set_cursor_hidden(True)
                    cx = (win_rc[0] + win_rc[2]) // 2
                    cy = (win_rc[1] + win_rc[3]) // 2
                    pt = _POINT()
                    _U32.GetCursorPos(ctypes.byref(pt))
                    if self._prev_cursor_xy is not None:
                        sens = 0.10 if self.ads else 0.16
                        self.yaw += (pt.x - cx) * sens
                        self.pitch = max(-84.0, min(84.0, self.pitch - (pt.y - cy) * sens))
                    if pt.x != cx or pt.y != cy:
                        _U32.SetCursorPos(cx, cy)
                    self._prev_cursor_xy = (cx, cy)

                    if not relocked_now:
                        if self.full_auto:
                            if _key_down(0x01):
                                self.fire_shot()
                        elif lmb_edge:
                            self.fire_shot()
        elif (not self.overview_mode) and getattr(self, "recon_drone", None) and self.recon_drone.active:
            self.recon_drone.step_active(dt, False, None, 0.0, 0.0, False)
        elif (not self.overview_mode) and (not self.grounded):
            self.step_physics(dt, 0.0, 0.0, False, self.crouched, False)

        self._was_fg = bool(is_fg)

        # Play BFBC2 post-burst outdoor urban canyon tail when trigger releases or mag empties after >= 2 shots
        actively_firing = bool(is_fg and self.mouse_locked and (not self.overview_mode) and (not (getattr(self, "recon_drone", None) and self.recon_drone.active)) and _key_down(0x01) and self.reload_t <= 0.0 and not self.downed and self.mag_ammo > 0)
        if self._was_firing and (not actively_firing):
            if self._burst_count >= 2:
                self.audio.play("tail")
                self.audio.play_delayed("ak_urban_echo", 0.08)
            elif self._burst_count == 1:
                self.audio.play_delayed("ak_urban_echo", 0.06)
            self._burst_count = 0
            self._was_firing = False

        # Tick brass shell casings
        rem_sh = []
        for s in self.active_shells:
            s["t"] += dt
            if s["t"] >= s["dur"]:
                self.rt._hide(s["act"])
                continue
            s["vz"] -= 980.0 * dt
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            s["z"] += s["vz"] * dt
            s["rx"] += s["vr"] * dt
            s["ry"] += s["vr"] * 0.7 * dt
            s["act"].set_actor_location_and_rotation(unreal.Vector(s["x"], s["y"], s["z"]), unreal.Rotator(s["rx"], s["ry"], 0.0), False, True)
            rem_sh.append(s)
        self.active_shells = rem_sh

        # Tick GP-25 ballistic grenades with wall/building trace
        if self.active_gp25:
            rem_gp = []
            ignores_gp = self._get_trace_ignores()
            ab = getattr(self.rt, "arch_breach", None)
            for g in self.active_gp25:
                g["t"] += dt
                nx = g["x"] + g["vx"] * dt
                ny = g["y"] + g["vy"] * dt
                nz = g["z"] + g["vz"] * dt
                vz_cur = g["vz"]
                g["vz"] -= 980.0 * dt
                hit = False
                hit_bk = None
                det_xyz = None
                hit_info = None

                hw_g = unreal.SystemLibrary.line_trace_single(
                    self.w_sim,
                    unreal.Vector(g["x"], g["y"], g["z"]),
                    unreal.Vector(nx, ny, nz),
                    unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                    False,
                    ignores_gp,
                    unreal.DrawDebugTrace.NONE,
                    True,
                )
                if hw_g:
                    tup_g = hw_g.to_tuple()
                    hp = tup_g[5]
                    if not (ab and ab.passable(hp.x, hp.y, hp.z)):
                        det_xyz = (float(hp.x), float(hp.y), float(hp.z))
                        hit_info = (tup_g, (g["vx"], g["vy"], vz_cur))
                        best_d = 150.0
                        for bk in self.rt.bldg_boxes:
                            db = self.rt._dist_to_box_2d(det_xyz[0], det_xyz[1], bk)
                            if db <= best_d:
                                best_d = db
                                hit_bk = bk
                        hit = True
                if not hit:
                    for e in self.rt.enemies:
                        if (e["x"] - nx) ** 2 + (e["y"] - ny) ** 2 + (e["z"] - nz) ** 2 < 260.0 ** 2:
                            hit = True
                            break

                fl_z = self.rt._fast_ground_z(nx, ny)
                if hit or nz <= fl_z + 18.0 or g["t"] > 4.0:
                    self.rt._hide(g["act"])
                    if det_xyz is None:
                        det_xyz = (nx, ny, max(nz, fl_z + 25.0))
                    self._detonate_gp25(det_xyz[0], det_xyz[1], det_xyz[2], bkey=hit_bk, hit_info=hit_info)
                    continue
                g["x"], g["y"], g["z"] = nx, ny, nz
                g["act"].set_actor_location(unreal.Vector(nx, ny, nz), False, True)
                rem_gp.append(g)
            self.active_gp25 = rem_gp

        self._prof_timer += dt
        if self._prof_timer >= 0.5:
            self._prof_timer = 0.0
            self._update_render_profile(force=False)
            if not self.overview_mode:
                try:
                    from recon_drone_player import get_viewport_fov_driver
                    if not get_viewport_fov_driver().is_in_game_view():
                        unreal.EditorLevelLibrary.editor_set_game_view(True)
                except Exception:
                    pass

        self._tick_fps_tracers(dt)
        self._tick_artillery_blast_shake(dt)
        if getattr(self, "recon_drone", None) and (not self.recon_drone.active):
            self.recon_drone.step_idle_loiter(dt)
        self._sync_camera_and_viewmodel(dt)

    def _step_overview_camera(self, dt: float, fwd: float, rgt: float, spr: bool):
        info = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
        if not info or info[0] is None:
            return
        cam_l, cam_r = info
        if _key_down(0x02):  # RMB look in overview mode
            pt = _POINT()
            _U32.GetCursorPos(ctypes.byref(pt))
            if self._ov_prev_cursor is not None:
                dx_c = pt.x - self._ov_prev_cursor[0]
                dy_c = pt.y - self._ov_prev_cursor[1]
                cam_r.yaw += dx_c * 0.22
                cam_r.pitch = max(-85.0, min(85.0, cam_r.pitch - dy_c * 0.22))
            self._ov_prev_cursor = (pt.x, pt.y)
        else:
            self._ov_prev_cursor = None

        up = (1.0 if (_key_down(0x45) or _key_down(0x20)) else 0.0) - (1.0 if (_key_down(0x51) or _key_down(0xA2) or _key_down(0x11)) else 0.0)
        if abs(fwd) > 1e-4 or abs(rgt) > 1e-4 or abs(up) > 1e-4:
            spd = 4800.0 if spr else 2200.0
            yr, pr = math.radians(cam_r.yaw), math.radians(cam_r.pitch)
            fx, fy, fz = math.cos(yr) * math.cos(pr), math.sin(yr) * math.cos(pr), math.sin(pr)
            rx, ry = -math.sin(yr), math.cos(yr)
            nx = cam_l.x + (fx * fwd + rx * rgt) * spd * dt
            ny = cam_l.y + (fy * fwd + ry * rgt) * spd * dt
            nz = cam_l.z + (fz * fwd + up) * spd * dt
            nx = max(-36000.0 + self.sx, min(48000.0 + self.sx, nx))
            ny = max(-43000.0 + self.sy, min(48000.0 + self.sy, ny))
            nz = max(180.0 + self.sz, min(24000.0 + self.sz, nz))
            cam_l = unreal.Vector(nx, ny, nz)
        unreal.EditorLevelLibrary.set_level_viewport_camera_info(cam_l, cam_r)

    def launch_player_signal_flare(self) -> bool:
        """Fires an RSP-30 signal flare toward the Enemy Mothership (or crosshair ray) to cue allied P6 AA."""
        ad_mgr = getattr(self.rt, "air_defense", None) if self.rt else None
        if ad_mgr is None or self.downed:
            return False
        if self.player_flare_cd > 0.0:
            self.set_banner(f"Сигнальная ракета перезаряжается ({self.player_flare_cd:.1f} с)...", 1.4)
            return False
        rd = getattr(self, "recon_drone", None)
        if rd and rd.deployed and (not rd.active) and float(getattr(rd, "downed_respawn_t", 0.0)) <= 0.0:
            tgt_xyz = (float(rd.x), float(rd.y), float(rd.z))
        else:
            yr, pr = math.radians(self.yaw), math.radians(max(-15.0, self.pitch))
            tgt_xyz = (
                self.x + math.cos(yr) * math.cos(pr) * 45000.0,
                self.y + math.sin(yr) * math.cos(pr) * 45000.0,
                self.z + max(6500.0, math.sin(pr) * 45000.0),
            )
        fl = ad_mgr.launch_signal_flare((self.x, self.y, self.z), tgt_xyz, shooter_id="PLAYER_RSP30", spotter_kind="INFANTRY")
        self.player_flare_cd = 8.0
        if fl is not None:
            self.match_flares_launched += 1
        self.audio.play("reload_bolt")
        self.set_banner("🚀 ЗАПУЩЕНА СИГНАЛЬНАЯ РАКЕТА ПВО! Наведение ЗУ-23 на БПЛА-матку!", 2.4)
        return fl is not None

    def _build_pve_bot_hud(self) -> dict:
        if not getattr(self.rt, "sandbox_p6_mode", False):
            return {}
        rd = getattr(self, "recon_drone", None)
        if not rd or (not getattr(rd, "bot_ai", None)):
            return {}
        out = dict(rd.bot_ai.hud_dict())
        markers = []
        if (not rd.active) and (not self.overview_mode) and (not self.downed):
            eye_loc, eye_rot = self._eye_loc_rot()
            cf = unreal.MathLibrary.get_forward_vector(eye_rot)
            cr = unreal.MathLibrary.get_right_vector(eye_rot)
            cu = unreal.MathLibrary.get_up_vector(eye_rot)
            cur_fov = 86.0 - 24.0 * float(self.ads_alpha)
            tan_v = math.tan(math.radians(cur_fov * 0.5))
            tan_h = tan_v * (16.0 / 9.0)

            def _proj(wx: float, wy: float, wz: float):
                dx, dy, dz = wx - eye_loc.x, wy - eye_loc.y, wz - eye_loc.z
                fwd_d = dx * cf.x + dy * cf.y + dz * cf.z
                if fwd_d <= 80.0:
                    return None
                r_d = dx * cr.x + dy * cr.y + dz * cr.z
                u_d = dx * cu.x + dy * cu.y + dz * cu.z
                u = 0.5 + 0.5 * (r_d / max(1.0, fwd_d * tan_h))
                v = 0.5 - 0.5 * (u_d / max(1.0, fwd_d * tan_v))
                if -0.05 <= u <= 1.05 and -0.05 <= v <= 1.05:
                    dist_m = math.sqrt(dx * dx + dy * dy + dz * dz) * 0.01
                    return u, v, dist_m
                return None

            if rd.deployed and float(getattr(rd, "downed_respawn_t", 0.0)) <= 0.0:
                pr_m = _proj(float(rd.x), float(rd.y), float(rd.z))
                if pr_m is not None:
                    markers.append({
                        "kind": "MOTHERSHIP",
                        "label": "МАТКА",
                        "u": round(pr_m[0], 4),
                        "v": round(pr_m[1], 4),
                        "dist_m": round(pr_m[2], 1),
                        "hp_pct": round(float(rd.hp) / max(1.0, float(rd.max_hp)), 3),
                    })
            if getattr(rd, "fpv", None):
                for fd in getattr(rd.fpv, "drones", []):
                    q = fd.get("quad")
                    if not q:
                        continue
                    pr_f = _proj(float(q.x_cm), float(q.y_cm), float(q.z_cm))
                    if pr_f is not None and pr_f[2] <= 550.0:
                        markers.append({
                            "kind": "FPV",
                            "label": f"FPV#{fd['id']}",
                            "u": round(pr_f[0], 4),
                            "v": round(pr_f[1], 4),
                            "dist_m": round(pr_f[2], 1),
                        })
        out["markers"] = markers
        return out

    def hud_dict(self) -> dict:
        return {
            "active": True,
            "x": round(self.x - self.sx, 0),
            "y": round(self.y - self.sy, 0),
            "yaw": round(self.yaw, 1),
            "hp": int(round(self.hp)),
            "max_hp": int(self.max_hp),
            "armor": int(round(self.armor)),
            "medkits": int(self.medkits),
            "mag": int(self.mag_ammo),
            "mag_size": int(self.mag_size),
            "reserve": int(self.reserve_ammo),
            "grenades": int(self.grenades),
            "full_auto": bool(self.full_auto),
            "ads": bool(self.ads),
            "reloading": bool(self.reload_t > 0.0),
            "reload_pct": round(1.0 - self.reload_t / self.reload_dur, 2) if self.reload_t > 0.0 else 0.0,
            "spread": round(self.spread_deg, 2),
            "hitmarker": bool(self.hitmarker_t > 0.0),
            "kill_marker": bool(self.kill_marker),
            "dmg_flash": bool(self.dmg_flash_t > 0.0),
            "downed": bool(self.downed),
            "respawn_s": round(self.respawn_t, 1),
            "near_crate": bool(self.near_crate),
            "mouse_locked": bool(self.mouse_locked),
            "overview": bool(self.overview_mode),
            "drone_mode": bool(self.recon_drone.active) if getattr(self, "recon_drone", None) else False,
            "recon_drone": self.recon_drone.hud_dict() if getattr(self, "recon_drone", None) else {},
            "pve_bot": self._build_pve_bot_hud(),
            "kills": int(self.player_kills),
            "arty_shake_peak_deg": round(float(getattr(self, "_arty_shake_peak_deg", 0.0)), 3),
            "banner": self.status_banner if self.status_banner_t > 0.0 else "",
        }
