
import math, os, time, unreal
ART_DIR = r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864"

rt = globals().get("_DEF_RT")
eng = globals().get("_PRI_ENG")
w_sim = rt.w_sim
arty = rt.fps_player.recon_drone.arty

unreal.SystemLibrary.execute_console_command(w_sim, "t.IdleWhenNotForeground 0")
unreal.SystemLibrary.execute_console_command(w_sim, "t.MaxFPS 120")

# Warmup 40 ticks
for _ in range(40):
    rt.tick(1.0 / 60.0)

def _snap(name, cam_xyz, target_xyz):
    dx = target_xyz[0] - cam_xyz[0]
    dy = target_xyz[1] - cam_xyz[1]
    dz = target_xyz[2] - cam_xyz[2]
    pitch = math.degrees(math.atan2(dz, max(1.0, math.hypot(dx, dy))))
    yaw = math.degrees(math.atan2(dy, dx))
    unreal.EditorLevelLibrary.set_level_viewport_camera_info(
        unreal.Vector(*cam_xyz),
        unreal.Rotator(0.0, pitch, yaw),
    )
    for _ in range(4):
        rt.tick(1.0 / 60.0)
    out_p = os.path.join(ART_DIR, name)
    unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, out_p)
    for _ in range(4):
        rt.tick(1.0 / 60.0)
    return out_p

# -------------------------------------------------------------------------
# TEST 1: 9-Story Tower (`res_94`) Flat Face Hit + 64-Frame Artillery Burst
# -------------------------------------------------------------------------
bc94 = eng.all_coords["res_94"]["building_center_ue4_cm"]
cx94, cy94, gz94 = bc94[0] + rt.sx, bc94[1] + rt.sy, bc94[2] + rt.sz

# Inject controlled soldiers inside 6-apt zone on North face (-Y) + 1 control on South face (+Y)
t1_front = []
for ix_o in (-200.0, 520.0):
    for fl in (6, 7, 8):
        it = {
            "id": f"TEST_94_F_{len(t1_front)}", "train_cls": "soldier", "surface": "window",
            "x": cx94 + ix_o, "y": cy94 - 1150.0, "z": gz94 + fl * 310.0 + 30.0,
            "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_94",
        }
        rt.p6_placements.append(it)
        t1_front.append(it)

t1_back = {
    "id": "TEST_94_BACK", "train_cls": "soldier", "surface": "window",
    "x": cx94 + 200.0, "y": cy94 + 1200.0, "z": gz94 + 7 * 310.0 + 30.0,
    "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_94",
}
rt.p6_placements.append(t1_back)

imp94 = (cx94 + 320.0, cy94 - 1340.0, gz94 + 7.5 * 310.0)
norm94 = (0.0, -1.0, 0.05)
sh94 = {
    "mission_id": None, "act": None, "start_xyz": (cx94, cy94 - 10000.0, gz94 + 8000.0),
    "imp_xyz": imp94, "norm_xyz": norm94, "tgt_aim_xyz": imp94, "hit_tup": None,
    "fire_delay": 0.0, "t": 1.0, "dur": 1.0, "shot_played": True, "whistle_played": True,
}
arty._detonate_shell(sh94)

# Frame mid-explosion at t=0.25s (step 15 frames at 60Hz)
for _ in range(15):
    rt.tick(1.0 / 60.0)

n_active_flips = len(rt.active_arty_flips)
n_active_shocks = len(eng.active_shocks)
print(f"MID_BURST active_flips={n_active_flips} active_shocks={n_active_shocks}", flush=True)
assert n_active_flips >= 2, f"Expected >=2 active 64-frame flipbooks, got {n_active_flips}"
assert n_active_shocks == 0, f"Expected 0 Blender 3D shock rings, got {n_active_shocks}"

p_shot1 = _snap(
    "ue4_arty_6apt_01_explosion_burst.png",
    (cx94 - 1850.0, cy94 - 4600.0, gz94 + 2950.0),
    (cx94 + 380.0, cy94 - 1250.0, gz94 + 2450.0),
)

# Let blast clear (135 frames = 2.25s)
fps_samples = []
for _ in range(135):
    rt.tick(1.0 / 60.0)
    fps_samples.append(float(rt.live_fps))

t1_dead = sum(1 for it in t1_front if not it["alive"])
print(f"TEST1_RES94 front_dead={t1_dead}/{len(t1_front)} back_alive={t1_back['alive']}", flush=True)
assert t1_dead == len(t1_front), f"Expected all {len(t1_front)} front targets destroyed, got {t1_dead}"
assert t1_back["alive"], "Expected opposite-face control soldier on res_94 to survive!"

p_shot2 = _snap(
    "ue4_arty_6apt_02_highrise_6apt_breach.png",
    (cx94 + 200.0, cy94 - 4100.0, gz94 + 2500.0),
    (cx94 + 420.0, cy94 - 900.0, gz94 + 2250.0),
)

# -------------------------------------------------------------------------
# TEST 2A: 9-Story Tower (`res_93`) Corner Wrap-Around Check
# -------------------------------------------------------------------------
bc93 = eng.all_coords["res_93"]["building_center_ue4_cm"]
cx93, cy93, gz93 = bc93[0] + rt.sx, bc93[1] + rt.sy, bc93[2] + rt.sz
obb93 = rt.arch_breach.make_six_apartment_breach(None, (cx93 + 1280.0, cy93 - 1280.0, gz93 + 6.5 * 310.0), (0.7, -0.7, 0.0))
print(f"TEST2A_RES93_CORNER ok={bool(obb93)} is_corner={obb93.get('is_corner') if obb93 else None}", flush=True)
assert obb93 and obb93["is_corner"], "Expected corner wrap-around OBB on res_93 corner hit!"

# -------------------------------------------------------------------------
# TEST 2B: Wide 2-Row Building (`res_85`, `P9_88`) 1-Row Corridor-Bounded Check
# -------------------------------------------------------------------------
bc85 = eng.all_coords["res_85"]["building_center_ue4_cm"]
cx85, cy85, gz85 = bc85[0] + rt.sx, bc85[1] + rt.sy, bc85[2] + rt.sz

# Struck Front row (+Y, `ly in [+220 .. +780]`) vs Opposite Back row (-Y, `ly in [-780 .. -220]`)
w_front = []
w_back = []
for bx_o in (-520.0, 0.0, 520.0):
    for fl in (4, 5, 6):
        it_f = {
            "id": f"TEST_85_F_{len(w_front)}", "train_cls": "soldier", "surface": "window",
            "x": cx85 + bx_o, "y": cy85 + 520.0, "z": gz85 + fl * 320.0 + 30.0,
            "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85",
        }
        it_b = {
            "id": f"TEST_85_B_{len(w_back)}", "train_cls": "soldier", "surface": "window",
            "x": cx85 + bx_o, "y": cy85 - 520.0, "z": gz85 + fl * 320.0 + 30.0,
            "hp": 100.0, "max_hp": 100.0, "alive": True, "act": None, "bkey": "res_85",
        }
        rt.p6_placements.append(it_f)
        rt.p6_placements.append(it_b)
        w_front.append(it_f)
        w_back.append(it_b)

imp85 = (cx85 + 150.0, cy85 + 880.0, gz85 + 5.5 * 320.0)
sh85 = {
    "mission_id": None, "act": None, "start_xyz": (cx85, cy85 + 10000.0, gz85 + 8000.0),
    "imp_xyz": imp85, "norm_xyz": (0.0, 1.0, 0.05), "tgt_aim_xyz": imp85, "hit_tup": None,
    "fire_delay": 0.0, "t": 1.0, "dur": 1.0, "shot_played": True, "whistle_played": True,
}
arty._detonate_shell(sh85)

for _ in range(140):
    rt.tick(1.0 / 60.0)
    fps_samples.append(float(rt.live_fps))

wf_dead = sum(1 for it in w_front if not it["alive"])
wb_alive = sum(1 for it in w_back if it["alive"])
print(f"TEST2B_RES85 front_dead={wf_dead}/{len(w_front)} back_alive={wb_alive}/{len(w_back)}", flush=True)
assert wf_dead == len(w_front), f"Expected 100% of struck 6-apartment row killed, got {wf_dead}/{len(w_front)}"
assert wb_alive == len(w_back), f"Expected opposite apartment row across corridor 100% intact, got {wb_alive}/{len(w_back)}"

p_shot3 = _snap(
    "ue4_arty_6apt_03_wide_facade_6apt.png",
    (cx85 - 1050.0, cy85 + 3350.0, gz85 + 2150.0),
    (cx85 + 150.0, cy85 + 420.0, gz85 + 1700.0),
)

# Interior hallway view (looking down X=-2200 -> X=+2200 at central corridor Z=fl5 to verify 1 row intact!)
p_shot4 = _snap(
    "ue4_arty_6apt_04_wide_corridor_one_row.png",
    (cx85 - 2450.0, cy85 + 15.0, gz85 + 5 * 320.0 + 135.0),
    (cx85 + 400.0, cy85 + 240.0, gz85 + 5 * 320.0 + 100.0),
)

avg_fps = sum(fps_samples) / max(1, len(fps_samples))
min_fps = min(fps_samples) if fps_samples else 0.0
print(f"GTX1650_FPS avg={avg_fps:.2f} min={min_fps:.2f} live={rt.live_fps:.2f}", flush=True)
print("VERIFY_6APT_COMPLETE=1", flush=True)
