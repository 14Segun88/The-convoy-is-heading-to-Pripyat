# -*- coding: utf-8 -*-
"""Inspect object names and bounding boxes inside downloaded PolyHaven glTF assets."""
import bpy
import json
from pathlib import Path
from mathutils import Vector

root = Path(r"D:\AirSim_UE4\Assets\PolyHaven")
report = {}

for sub in sorted(root.iterdir()):
    if not sub.is_dir():
        continue
    gltfs = list(sub.glob("*.gltf")) + list(sub.glob("*.glb"))
    if not gltfs:
        continue
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(gltfs[0]))
    objs = []
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            bbox = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
            xs = [v.x for v in bbox]
            ys = [v.y for v in bbox]
            zs = [v.z for v in bbox]
            objs.append({
                "name": obj.name,
                "size_m": [round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2), round(max(zs) - min(zs), 2)],
                "min_m": [round(min(xs), 2), round(min(ys), 2), round(min(zs), 2)],
                "materials": [m.name for m in obj.data.materials if m],
            })
    report[sub.name] = objs

out_file = Path(r"D:\AirSim_UE4\Assets\PolyHaven\kit_inspection.json")
out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
print("WROTE", out_file, "with", len(report), "assets")
