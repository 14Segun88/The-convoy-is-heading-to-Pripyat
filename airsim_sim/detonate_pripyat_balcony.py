# -*- coding: utf-8 -*-
"""
Triggers an explosive FPV warhead detonation on the target multi-story balcony &
floor wall panel inside the running Unreal Engine 4.27 Editor (Play-In-Editor / Simulate),
waking & blasting the Voronoi concrete chunks, shattering window glass, and spawning
a fireball + rising smoke plume!

Usage (while UE4Editor is in Alt+P Play or Alt+S Simulate mode):
  D:\\venvs\\drone_ai\\Scripts\\python.exe airsim_sim\\detonate_pripyat_balcony.py          # Floor 3 balcony
  D:\\venvs\\drone_ai\\Scripts\\python.exe airsim_sim\\detonate_pripyat_balcony.py --floor 2 # Floor 2 balcony
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ue4_editor_bridge import run_in_live_editor

BLAST_TEMPLATE = r"""
import json, unreal

with open("D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ue4_placed_coords.json", "r") as f:
    coords = json.load(f)

bx, by, bz = coords["balcony_blast_ue4_cm"]
target_floor = __FLOOR__
if target_floor == 2:
    bz -= 296.0
blast_pos = unreal.Vector(float(bx), float(by), float(bz))

# Find active PIE/Simulate world if running, else Editor world
worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
w = worlds[0] if worlds else unreal.EditorLevelLibrary.get_editor_world()

# Spawn StarterContent explosion fireball + persistent fire & smoke!
for p_path in [
    "/Game/StarterContent/Particles/P_Explosion",
    "/Game/StarterContent/Particles/P_Fire",
    "/Game/StarterContent/Particles/P_Smoke",
]:
    ps = unreal.EditorAssetLibrary.load_asset(p_path)
    if ps:
        unreal.GameplayStatics.spawn_emitter_at_location(w, ps, blast_pos)

# Wake and blast all nearby destructible balcony, wall & glass chunks!
actors = unreal.GameplayStatics.get_all_actors_of_class(w, unreal.StaticMeshActor)
blasted = 0
floor_tag = f"Floor_{target_floor}"
for act in actors:
    if not act:
        continue
    tags = [str(x) for x in act.tags]
    if "DestructiblePripyatChunk" in tags and floor_tag in tags:
        smc = act.static_mesh_component
        dist = act.get_actor_location().distance(blast_pos)
        if dist < 540.0 and smc:
            smc.set_simulate_physics(True)
            smc.wake_rigid_body()
            smc.add_radial_impulse(blast_pos, 540.0, 1250.0, unreal.RadialImpulseFalloff.RIF_LINEAR, True)
            blasted += 1

print(f"DETONATED FPV WARHEAD ON FLOOR {target_floor} AT ({bx:.0f}, {by:.0f}, {bz:.0f}) -> SHATTERED {blasted} CONCRETE & GLASS CHUNKS!")
"""

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--floor", type=int, choices=[2, 3], default=3)
    args = ap.parse_args()
    code = BLAST_TEMPLATE.replace("__FLOOR__", str(args.floor))
    res = run_in_live_editor(code)
    for item in res.get("output", []):
        print(item.get("output", ""))
