"""Procedural Blender 5.2 generator for Godot 4 FPV Drone Swarm MVP 3D assets (.glb + .blend).

Run headless via:
    D:\\Blender\\blender.exe --background --python godot_sim\\blender_assets\\generate_assets.py
"""

from __future__ import annotations

import math
from pathlib import Path
import sys

import bpy
import bmesh
from mathutils import Vector


SCRIPT_DIR = Path(__file__).resolve().parent
OUT_MODELS_DIR = SCRIPT_DIR.parent / "assets" / "models"
OUT_BLEND_DIR = SCRIPT_DIR / "blend_sources"


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_material(
    name: str,
    rgba: tuple[float, float, float, float],
    roughness: float = 0.65,
    metallic: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = rgba
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = float(roughness)
        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = float(metallic)
    return mat


def assign_material(obj: bpy.types.Object, mat: bpy.types.Material) -> None:
    if obj.data.materials:
        obj.data.materials[0] = mat
    else:
        obj.data.materials.append(mat)


def add_box(
    name: str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    mat: bpy.types.Material,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=center, rotation=rot_euler)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (size[0], size[1], size[2])
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    assign_material(obj, mat)
    return obj


def add_cylinder(
    name: str,
    center: tuple[float, float, float],
    radius: float,
    depth: float,
    mat: bpy.types.Material,
    vertices: int = 16,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=vertices,
        radius=radius,
        depth=depth,
        location=center,
        rotation=rot_euler,
    )
    obj = bpy.context.active_object
    obj.name = name
    assign_material(obj, mat)
    return obj


def add_sphere(
    name: str,
    center: tuple[float, float, float],
    radius: float,
    mat: bpy.types.Material,
    segments: int = 16,
    ring_count: int = 10,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=segments,
        ring_count=ring_count,
        radius=radius,
        location=center,
    )
    obj = bpy.context.active_object
    obj.name = name
    assign_material(obj, mat)
    return obj


def export_glb_and_blend(stem: str) -> Path:
    OUT_MODELS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_BLEND_DIR.mkdir(parents=True, exist_ok=True)

    # Select all mesh objects
    bpy.ops.object.select_all(action="DESELECT")
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH":
            obj.select_set(True)

    blend_path = OUT_BLEND_DIR / f"{stem}.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

    glb_path = OUT_MODELS_DIR / f"{stem}.glb"
    bpy.ops.export_scene.gltf(
        filepath=str(glb_path),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=True,
    )
    print(f"[BLENDER] Exported {glb_path} ({glb_path.stat().st_size} bytes)")
    return glb_path


def build_patrol_boat() -> Path:
    """14m patrol boat facing +Y (maps to -Z forward in Godot), origin at waterline center."""
    clear_scene()
    m_hull = make_material("BoatHull", (0.22, 0.26, 0.31, 1.0), roughness=0.55, metallic=0.25)
    m_keel = make_material("BoatKeelRed", (0.48, 0.14, 0.12, 1.0), roughness=0.60, metallic=0.1)
    m_deck = make_material("BoatDeck", (0.34, 0.36, 0.38, 1.0), roughness=0.75)
    m_cabin = make_material("BoatCabin", (0.76, 0.78, 0.80, 1.0), roughness=0.45, metallic=0.1)
    m_glass = make_material("BoatGlass", (0.06, 0.10, 0.16, 1.0), roughness=0.12, metallic=0.3)
    m_dark = make_material("BoatDarkMetal", (0.14, 0.15, 0.17, 1.0), roughness=0.45, metallic=0.55)
    m_orange = make_material("BoatAccent", (0.85, 0.35, 0.08, 1.0), roughness=0.50)

    # Tapered hull mesh using bmesh (length 14m: y in [-7, +7], beam 4.0m)
    mesh = bpy.data.meshes.new("HullMesh")
    obj = bpy.data.objects.new("BoatHull", mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()

    # Cross sections along Y: (y, half_beam_top, half_beam_bot, z_bot, z_top)
    sections = [
        (-6.8, 1.85, 1.40, -0.55, 1.35),
        (-3.5, 2.05, 1.55, -0.60, 1.40),
        (1.0, 2.00, 1.45, -0.55, 1.48),
        (4.5, 1.25, 0.65, -0.40, 1.65),
        (7.2, 0.08, 0.04, -0.10, 1.85),
    ]
    rings = []
    for y, hbt, hbb, zb, zt in sections:
        v0 = bm.verts.new((-hbt, y, zt))
        v1 = bm.verts.new((hbt, y, zt))
        v2 = bm.verts.new((hbb, y, zb))
        v3 = bm.verts.new((-hbb, y, zb))
        rings.append((v0, v1, v2, v3))

    for i in range(len(rings) - 1):
        a = rings[i]
        b = rings[i + 1]
        for k in range(4):
            kn = (k + 1) % 4
            bm.faces.new((a[k], a[kn], b[kn], b[k]))
    bm.faces.new(rings[0][::-1])  # transom
    bm.faces.new(rings[-1])       # bow cap
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    assign_material(obj, m_hull)

    # Red waterline stripe
    add_box("WaterlineBand", (0.0, -0.6, 0.15), (4.15, 10.6, 0.35), m_keel)
    # Deck surface
    add_box("MainDeck", (0.0, -0.8, 1.42), (3.55, 10.4, 0.12), m_deck)
    # Main bridge / deckhouse (bright light gray so visible against dark water!)
    add_box("CabinLower", (0.0, -0.5, 2.25), (2.70, 4.6, 1.65), m_cabin)
    add_box("BridgeUpper", (0.0, -0.2, 3.35), (2.25, 3.1, 1.05), m_cabin)
    # Bridge dark glass band
    add_box("BridgeWindows", (0.0, 0.15, 3.45), (2.32, 2.55, 0.45), m_glass)
    # Radar mast & crossbar
    add_cylinder("RadarMast", (0.0, -0.7, 4.95), 0.11, 2.3, m_dark, vertices=12)
    add_box("RadarBar", (0.0, -0.7, 5.85), (1.85, 0.18, 0.14), m_cabin)
    add_box("RadarScanner", (0.0, -0.5, 5.30), (1.10, 0.24, 0.22), m_orange)
    # Bow turret & barrel
    add_cylinder("BowTurret", (0.0, 3.6, 1.85), 0.58, 0.65, m_dark, vertices=16)
    add_cylinder(
        "BowBarrel",
        (0.0, 4.6, 1.95),
        0.07,
        1.8,
        m_dark,
        vertices=10,
        rot_euler=(math.radians(82.0), 0.0, 0.0),
    )
    # Stern engine housing / life raft accents
    add_box("SternEngineBox", (0.0, -5.0, 1.90), (2.10, 2.20, 0.95), m_dark)
    add_cylinder("LifeRaftL", (-1.45, -2.1, 2.05), 0.26, 0.85, m_orange, vertices=12, rot_euler=(math.radians(90.0), 0.0, 0.0))
    add_cylinder("LifeRaftR", (1.45, -2.1, 2.05), 0.26, 0.85, m_orange, vertices=12, rot_euler=(math.radians(90.0), 0.0, 0.0))

    return export_glb_and_blend("patrol_boat")


def build_coastal_building() -> Path:
    """2-story building (14m x 10m x 8.2m) with real pass-through open windows on floors 1 and 2."""
    clear_scene()
    m_wall = make_material("ConcreteWall", (0.72, 0.69, 0.63, 1.0), roughness=0.85)
    m_trim = make_material("ConcreteTrim", (0.48, 0.46, 0.43, 1.0), roughness=0.80)
    m_interior = make_material("InteriorFloor", (0.28, 0.27, 0.26, 1.0), roughness=0.90)
    m_frame = make_material("WindowFrame", (0.16, 0.15, 0.14, 1.0), roughness=0.70)

    w, d, t = 14.0, 10.0, 0.45
    floor_h = 4.0
    total_h = 8.0

    # Ground slab, 2nd-floor slab, roof slab
    add_box("Floor1Slab", (0.0, 0.0, 0.15), (w, d, 0.30), m_interior)
    add_box("Floor2Slab", (0.0, 0.0, floor_h), (w - 0.1, d - 0.1, 0.30), m_interior)
    add_box("RoofSlab", (0.0, 0.0, total_h + 0.15), (w + 0.2, d + 0.2, 0.32), m_trim)

    # Roof parapet walls
    add_box("ParapetF", (0.0, d * 0.5, total_h + 0.60), (w + 0.2, 0.30, 0.65), m_trim)
    add_box("ParapetB", (0.0, -d * 0.5, total_h + 0.60), (w + 0.2, 0.30, 0.65), m_trim)
    add_box("ParapetL", (-w * 0.5, 0.0, total_h + 0.60), (0.30, d, 0.65), m_trim)
    add_box("ParapetR", (w * 0.5, 0.0, total_h + 0.60), (0.30, d, 0.65), m_trim)

    # Back wall (solid) + Side walls (solid with simple pillar accents)
    add_box("BackWall", (0.0, -d * 0.5 + t * 0.5, total_h * 0.5), (w, t, total_h), m_wall)
    add_box("LeftWall", (-w * 0.5 + t * 0.5, 0.0, total_h * 0.5), (t, d, total_h), m_wall)
    add_box("RightWall", (w * 0.5 - t * 0.5, 0.0, total_h * 0.5), (t, d, total_h), m_wall)

    # Front wall (+Y face, which faces -Z in Godot) WITH 4 REAL OPEN WINDOWS!
    # Window openings: X in [-4.7..-2.1] (center -3.4, width 2.6m) and [+2.1..+4.7] (center +3.4, width 2.6m)
    # Floor 1 window Z: [1.1 .. 3.1] (height 2.0m), Floor 2 window Z: [5.1 .. 7.1] (height 2.0m)
    fy = d * 0.5 - t * 0.5
    # Vertical wall piers on front facade
    piers_x = [(-7.0, -4.7), (-2.1, 2.1), (4.7, 7.0)]
    for idx, (x0, x1) in enumerate(piers_x):
        cx = 0.5 * (x0 + x1)
        pw = x1 - x0
        add_box(f"FrontPier_{idx}", (cx, fy, total_h * 0.5), (pw, t, total_h), m_wall)

    # Horizontal spandrels above/between/below the 2 window columns
    win_cols = [(-4.7, -2.1), (2.1, 4.7)]
    spandrels_z = [(0.0, 1.1), (3.1, 5.1), (7.1, 8.0)]
    for ci, (x0, x1) in enumerate(win_cols):
        cx = 0.5 * (x0 + x1)
        ww = x1 - x0
        for si, (z0, z1) in enumerate(spandrels_z):
            cz = 0.5 * (z0 + z1)
            sh = z1 - z0
            add_box(f"FrontSpandrel_{ci}_{si}", (cx, fy, cz), (ww, t, sh), m_wall)
        # Subtle dark sill / header trim around each opening for visual clarity
        for fi, (wz0, wz1) in enumerate([(1.1, 3.1), (5.1, 7.1)]):
            add_box(f"WinSill_{ci}_{fi}", (cx, fy + 0.08, wz0 - 0.05), (ww + 0.2, t + 0.16, 0.12), m_frame)
            add_box(f"WinHead_{ci}_{fi}", (cx, fy + 0.08, wz1 + 0.05), (ww + 0.2, t + 0.16, 0.12), m_frame)

    return export_glb_and_blend("coastal_building")


def build_soldier() -> Path:
    """1.80m soldier silhouette facing +Y, origin at ground between boots."""
    clear_scene()
    m_uni = make_material("SoldierUniform", (0.24, 0.28, 0.19, 1.0), roughness=0.85)
    m_vest = make_material("SoldierVest", (0.18, 0.21, 0.15, 1.0), roughness=0.80)
    m_skin = make_material("SoldierSkin", (0.72, 0.56, 0.44, 1.0), roughness=0.70)
    m_helmet = make_material("SoldierHelmet", (0.19, 0.23, 0.16, 1.0), roughness=0.65)
    m_gear = make_material("SoldierGear", (0.10, 0.10, 0.11, 1.0), roughness=0.50, metallic=0.4)

    # Legs + boots
    add_cylinder("LegL", (-0.12, 0.0, 0.43), 0.085, 0.86, m_uni, vertices=12)
    add_cylinder("LegR", (0.12, 0.0, 0.43), 0.085, 0.86, m_uni, vertices=12)
    add_box("BootL", (-0.12, 0.05, 0.07), (0.14, 0.26, 0.14), m_gear)
    add_box("BootR", (0.12, 0.05, 0.07), (0.14, 0.26, 0.14), m_gear)
    # Torso & vest
    add_box("Torso", (0.0, 0.0, 1.15), (0.44, 0.24, 0.62), m_uni)
    add_box("ArmorVest", (0.0, 0.01, 1.18), (0.47, 0.28, 0.46), m_vest)
    # Arms
    add_cylinder("ArmL", (-0.28, 0.08, 1.16), 0.065, 0.52, m_uni, vertices=10, rot_euler=(math.radians(32.0), 0.0, 0.0))
    add_cylinder("ArmR", (0.28, 0.08, 1.16), 0.065, 0.52, m_uni, vertices=10, rot_euler=(math.radians(32.0), 0.0, 0.0))
    # Head & helmet
    add_sphere("Head", (0.0, 0.0, 1.60), 0.12, m_skin, segments=14, ring_count=10)
    add_sphere("Helmet", (0.0, -0.01, 1.66), 0.14, m_helmet, segments=14, ring_count=10)
    # Rifle held forward
    add_box("RifleBody", (0.06, 0.34, 1.12), (0.06, 0.78, 0.10), m_gear)

    return export_glb_and_blend("soldier")


def build_fpv_kamikaze() -> Path:
    """0.48m FPV Kamikaze quadrotor facing +Y, origin at CG."""
    clear_scene()
    m_carbon = make_material("CarbonFrame", (0.10, 0.11, 0.12, 1.0), roughness=0.45, metallic=0.2)
    m_warhead = make_material("WarheadOlive", (0.26, 0.32, 0.20, 1.0), roughness=0.55, metallic=0.25)
    m_motor = make_material("MotorMetal", (0.55, 0.57, 0.60, 1.0), roughness=0.30, metallic=0.80)
    m_prop = make_material("PropDisc", (0.18, 0.18, 0.20, 1.0), roughness=0.35)
    m_cam = make_material("CamLens", (0.05, 0.14, 0.26, 1.0), roughness=0.10, metallic=0.3)

    add_box("BodyPlate", (0.0, 0.0, 0.0), (0.10, 0.22, 0.045), m_carbon)
    add_box("BatteryTop", (0.0, -0.02, 0.045), (0.08, 0.14, 0.045), m_carbon)
    # Warhead underslung facing +Y
    add_cylinder("Warhead", (0.0, 0.04, -0.055), 0.042, 0.26, m_warhead, vertices=14, rot_euler=(math.radians(90.0), 0.0, 0.0))
    # Tilted nose FPV camera
    add_box("NoseCam", (0.0, 0.12, 0.03), (0.042, 0.042, 0.042), m_cam, rot_euler=(math.radians(25.0), 0.0, 0.0))
    # X-arms & motors
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            angle = math.atan2(sy, sx)
            add_box(
                f"Arm_{int(sx)}_{int(sy)}",
                (sx * 0.11, sy * 0.11, -0.005),
                (0.28, 0.024, 0.012),
                m_carbon,
                rot_euler=(0.0, 0.0, angle),
            )
            mx, my = sx * 0.20, sy * 0.20
            add_cylinder(f"Motor_{int(sx)}_{int(sy)}", (mx, my, 0.018), 0.024, 0.032, m_motor, vertices=12)
            add_cylinder(f"Prop_{int(sx)}_{int(sy)}", (mx, my, 0.038), 0.105, 0.005, m_prop, vertices=18)

    return export_glb_and_blend("fpv_kamikaze")


def build_recon_princess() -> Path:
    """0.95m Recon drone 'Princess' facing +Y, white/gray body + thermal gimbal."""
    clear_scene()
    m_shell = make_material("PrincessShell", (0.82, 0.84, 0.86, 1.0), roughness=0.38, metallic=0.15)
    m_dark = make_material("PrincessDark", (0.14, 0.15, 0.17, 1.0), roughness=0.45, metallic=0.4)
    m_lens = make_material("ThermalLens", (0.08, 0.18, 0.22, 1.0), roughness=0.10, metallic=0.6)

    add_box("Fuselage", (0.0, 0.0, 0.04), (0.28, 0.42, 0.11), m_shell)
    add_sphere("ThermalGimbal", (0.0, 0.12, -0.07), 0.085, m_dark, segments=16, ring_count=12)
    add_cylinder("ThermalOptic", (0.0, 0.19, -0.07), 0.042, 0.04, m_lens, vertices=14, rot_euler=(math.radians(90.0), 0.0, 0.0))

    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            angle = math.atan2(sy, sx)
            add_box(
                f"Arm_{int(sx)}_{int(sy)}",
                (sx * 0.22, sy * 0.22, 0.02),
                (0.50, 0.042, 0.024),
                m_dark,
                rot_euler=(0.0, 0.0, angle),
            )
            mx, my = sx * 0.38, sy * 0.38
            add_cylinder(f"Motor_{int(sx)}_{int(sy)}", (mx, my, 0.045), 0.036, 0.045, m_dark, vertices=14)
            add_cylinder(f"Prop_{int(sx)}_{int(sy)}", (mx, my, 0.075), 0.21, 0.007, m_shell, vertices=20)

    return export_glb_and_blend("recon_princess")


def main() -> None:
    build_patrol_boat()
    build_coastal_building()
    build_soldier()
    build_fpv_kamikaze()
    build_recon_princess()
    print("[BLENDER] All 5 MVP assets generated successfully.")


if __name__ == "__main__":
    main()
