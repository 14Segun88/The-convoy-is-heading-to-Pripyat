import unreal, json
import pripyat_60hz_core as p60

_DEF_RT.sandbox_p6_mode = True
_DEF_RT.stage2_seed = 101
_DEF_RT.reset_match()
rd = _DEF_RT.fps_player.recon_drone
if not rd.active:
    rd.enter()
rd.cur_zoom = 1.0
rd.target_zoom = 1.0
rd._update_zoom_cvar(force=True)
rd._apply_camera()

for _ in range(90):
    _DEF_RT.tick(0.033)

unreal.SystemLibrary.execute_console_command(_DEF_RT.w_sim, "profilegpu")

all_b = p60._load_all_48_buildings()
rec_map = {}
for bk, bi in all_b.items():
    in_p6 = (bk in p60.Pripyat60HzEngine.P6_BUILDING_KEYS)
    for r in bi.get("actors", []):
        rec_map[r["label"]] = (bk, in_p6, r.get("tier", "facade"))

vis_p6 = 0
vis_nonp6 = 0
nonp6_ld0 = 0
nonp6_ccd0 = 0
nonp6_not_hidden = 0
p6_core_ld0 = 0
for a in unreal.GameplayStatics.get_all_actors_of_class(_DEF_RT.w_sim, unreal.StaticMeshActor):
    rh = p60._match_actor_rec(a, rec_map)
    if not rh:
        continue
    smc = a.static_mesh_component
    cd = float(smc.get_editor_property("ld_max_draw_distance")) if smc else -1.0
    ccd = float(smc.get_editor_property("cached_max_draw_distance")) if smc else -1.0
    if rh[1]:
        vis_p6 += 1
        if rh[2] == "core" and cd == 0.0:
            p6_core_ld0 += 1
    else:
        vis_nonp6 += 1
        if cd == 0.0:
            nonp6_ld0 += 1
        if ccd == 0.0:
            nonp6_ccd0 += 1
        if not bool(a.get_editor_property("hidden")):
            nonp6_not_hidden += 1

print("CULL_STATS=" + json.dumps({
    "p6": vis_p6,
    "p6_core_ld0": p6_core_ld0,
    "nonp6": vis_nonp6,
    "nonp6_ld0": nonp6_ld0,
    "nonp6_ccd0": nonp6_ccd0,
    "nonp6_not_hidden": nonp6_not_hidden,
    "fps": round(_DEF_RT.live_fps, 1),
    "inf_ms": round(_DEF_RT.infantry.last_tick_ms, 2),
    "aa_ms": round(_DEF_RT.air_defense.last_tick_ms, 2),
}))
