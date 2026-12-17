
import math, time, unreal
rt = globals().get("_DEF_RT")
eng = globals().get("_PRI_ENG")
w_sim = rt.w_sim
fps = rt.fps_player
recon = fps.recon_drone
arty = recon.arty
fpv = recon.fpv

fps.overview_mode = True
fps.ensure_camera_pilot(False)
fps._show_viewmodel(False)
unreal.SystemLibrary.execute_console_command(w_sim, "t.IdleWhenNotForeground 0")
unreal.SystemLibrary.execute_console_command(w_sim, "t.MaxFPS 120")

ignores = arty._get_world_only_ignores()
tup = hp = hn = None
for a in unreal.GameplayStatics.get_all_actors_of_class(w_sim, unreal.StaticMeshActor):
    if not a:
        continue
    nm = a.get_name()
    lbl = a.get_actor_label()
    if any(tag in nm or tag in lbl for tag in ("P9_88", "P9_60", "T16_26", "K5_56", "K5_44")):
        orig, ext = a.get_actor_bounds(False)
        bx, by, bz = float(orig.x), float(orig.y), float(orig.z) + 420.0
        ex, ey = float(ext.x), float(ext.y)
        for sx, sy, sz in (
            (bx - ex - 2400.0, by, bz),
            (bx + ex + 2400.0, by, bz),
            (bx, by - ey - 2400.0, bz),
            (bx, by + ey + 2400.0, bz),
        ):
            h = unreal.SystemLibrary.line_trace_single(
                w_sim,
                unreal.Vector(sx, sy, sz),
                unreal.Vector(bx, by, bz),
                unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                False,
                ignores,
                unreal.DrawDebugTrace.NONE,
                True,
            )
            if h:
                t_cand = h.to_tuple()
                n_cand = t_cand[7]
                act_cand = t_cand[9]
                cn = act_cand.get_name() if act_cand else ""
                if (abs(float(n_cand.z)) < 0.45) and (not cn.startswith("Pripyat_Trees_")):
                    tup, hp, hn = t_cand, t_cand[5], n_cand
                    break
        if tup is not None:
            break
assert tup is not None, "Line trace missed all residential buildings"

recon.x = float(hp.x) + float(hn.x) * 6500.0
recon.y = float(hp.y) + float(hn.y) * 6500.0
recon.z = float(hp.z) + 2500.0

sh_bldg = {
    "mission_id": 9901,
    "idx": 0,
    "tgt_aim_xyz": (float(hp.x), float(hp.y), float(hp.z)),
    "fire_delay": 0.0,
    "shot_played": False,
    "flight_played": False,
    "whistle_played": False,
    "t": 0.0,
    "dur": 2.40,
    "start_xyz": (float(hp.x) + float(hn.x) * 5000.0, float(hp.y) + float(hn.y) * 5000.0, float(hp.z) + 12000.0),
    "imp_xyz": (float(hp.x), float(hp.y), float(hp.z)),
    "norm_xyz": (float(hn.x), float(hn.y), float(hn.z)),
    "hit_tup": tup,
    "vel_xyz": (-float(hn.x) * 200.0, -float(hn.y) * 200.0, -450.0),
    "act": None,
}
arty.active_shells.append(sh_bldg)

saw_flight = False
saw_whistle = False
for _ in range(70):
    arty.tick(0.04)
    if sh_bldg.get("flight_played"):
        saw_flight = True
    if sh_bldg.get("whistle_played"):
        saw_whistle = True
    if arty.last_impact_sfx_key:
        break

assert saw_flight and saw_whistle
assert arty.last_impact_sfx_key in ("arty_bldg_boom_1", "arty_bldg_boom_2", "arty_bldg_boom_far"), arty.last_impact_sfx_key
arty_bldg_sfx = arty.last_impact_sfx_key

g_tup = None
gx = float(hp.x) + float(hn.x) * 1400.0
gy = float(hp.y) + float(hn.y) * 1400.0
gh_z = float(rt._fast_ground_z(gx, gy))
for d_probe in (1200.0, 1600.0, 2000.0, 2500.0, 3200.0):
    px = float(hp.x) + float(hn.x) * d_probe
    py = float(hp.y) + float(hn.y) * d_probe
    pz = float(rt._fast_ground_z(px, py))
    gh = unreal.SystemLibrary.line_trace_single(
        w_sim,
        unreal.Vector(px, py, pz + 800.0),
        unreal.Vector(px, py, pz - 400.0),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
        False,
        ignores,
        unreal.DrawDebugTrace.NONE,
        True,
    )
    if gh:
        gt_c = gh.to_tuple()
        ga = gt_c[9]
        gn_z = abs(float(gt_c[7].z))
        gz_hit = float(gt_c[5].z)
        ga_nm = ga.get_name() if ga else ""
        if ga_nm.startswith("Pripyat_City_S") and gn_z > 0.85 and abs(gz_hit - pz) < 120.0:
            gx, gy, gh_z, g_tup = px, py, gz_hit, gt_c
            break
assert g_tup is not None, "Could not find Pripyat_City_S open ground hit"

sh_gnd = {
    "mission_id": 9902,
    "idx": 1,
    "tgt_aim_xyz": (gx, gy, gh_z),
    "fire_delay": 0.0,
    "shot_played": True,
    "flight_played": True,
    "whistle_played": True,
    "t": 2.35,
    "dur": 2.40,
    "start_xyz": (gx, gy, gh_z + 1000.0),
    "imp_xyz": (gx, gy, gh_z),
    "norm_xyz": (0.0, 0.0, 1.0),
    "hit_tup": g_tup,
    "vel_xyz": (0.0, 0.0, -450.0),
    "act": None,
}
arty.last_impact_sfx_key = ""
arty._detonate_shell(sh_gnd)
assert arty.last_impact_sfx_key in ("arty_boom_close", "arty_boom_far"), arty.last_impact_sfx_key
arty_gnd_sfx = arty.last_impact_sfx_key

fpv._last_boom_sfx_t = -10.0
fpv.last_fpv_boom_sfx_key = ""
fake_q = type("Q", (), {"vx_mps": -float(hn.x) * 25.0, "vy_mps": -float(hn.y) * 25.0, "vz_mps": -8.0})()
fake_drone = {
    "id": 999,
    "act": None,
    "quad": fake_q,
    "surface": "window",
    "cls_ru": "Боец",
    "target_xyz": (float(hp.x), float(hp.y), float(hp.z)),
}
fpv._detonate_fpv(fake_drone, (float(hp.x), float(hp.y), float(hp.z)), (float(hn.x), float(hn.y), float(hn.z)), tup, shot_down=False)
assert fpv.last_fpv_boom_sfx_key in ("fpv_bldg_boom_1", "fpv_bldg_boom_2", "fpv_bldg_boom_far"), fpv.last_fpv_boom_sfx_key
fpv_bldg_sfx = fpv.last_fpv_boom_sfx_key

t0 = time.perf_counter()
fps.audio.play("arty_shell_flight_1")
fps.audio.play_delayed("arty_bldg_boom_1", 0.05)
fps.audio.play_delayed("bldg_rubble_cascade", 0.12)
disp_ms = round((time.perf_counter() - t0) * 1000.0, 4)
assert disp_ms < 1.0
assert fps.audio.open_voices == 24

bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz
cam_xyz = (cx85 - 3950.0, cy85 + 3350.0, gz85 + 2200.0)
tgt_xyz = (cx85 - 3025.0, cy85 + 350.0, gz85 + 1720.0)
dx, dy, dz = tgt_xyz[0] - cam_xyz[0], tgt_xyz[1] - cam_xyz[1], tgt_xyz[2] - cam_xyz[2]
pitch = math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy))))
yaw = math.degrees(math.atan2(dy, dx))
unreal.EditorLevelLibrary.set_level_viewport_camera_info(unreal.Vector(*cam_xyz), unreal.Rotator(0.0, pitch, yaw))
unreal.EditorLevelLibrary.editor_set_game_view(True)

print(
    f"PIE_AUDIO_TRIGGERS_OK flight={saw_flight} whistle={saw_whistle} "
    f"arty_bldg={arty_bldg_sfx} arty_gnd={arty_gnd_sfx} fpv_bldg={fpv_bldg_sfx} "
    f"dispatch_ms={disp_ms} voices={fps.audio.open_voices}",
    flush=True,
)
