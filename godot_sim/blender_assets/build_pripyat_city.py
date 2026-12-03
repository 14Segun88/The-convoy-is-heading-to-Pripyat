"""Build a full-scale Ruined Pripyat 3D city (.glb) in Blender 5.2 from real OpenStreetMap data.

Run headless via:
    D:\\Blender\\blender.exe --background --python godot_sim\\blender_assets\\build_pripyat_city.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import random
import sys

import bpy
import bmesh
from mathutils import Vector


SCRIPT_DIR = Path(__file__).resolve().parent
OSM_JSON = SCRIPT_DIR / "osm_cache" / "pripyat_osm.json"
TEX_DIR = SCRIPT_DIR / "textures"
OUT_MAPS_DIR = SCRIPT_DIR.parent / "assets" / "maps"
OUT_GLB = OUT_MAPS_DIR / "pripyat_ruined.glb"
OUT_META = OUT_MAPS_DIR / "pripyat_meta.json"

# Origin at Pripyat central corridor between Energetik Square and River Port
LAT0 = 51.4058
LON0 = 30.0600
COS_LAT0 = math.cos(math.radians(LAT0))

# Real Pripyat landmarks (lat, lon)
FERRIS_WHEEL_LL = (51.40835, 30.05580)
CENTRAL_SQ_LL = (51.40605, 30.05660)
RIVER_PORT_LL = (51.40560, 30.07150)


def ll_to_blender_xy(lat: float, lon: float) -> tuple[float, float]:
    """Convert (lat, lon) to Blender meters (X=East, Y=North). In Godot: gx=bx, gz=-by."""
    bx = (lon - LON0) * 111320.0 * COS_LAT0
    by = (lat - LAT0) * 111132.0
    return bx, by


def blender_to_godot_xyz(bx: float, by: float, bz: float) -> list[float]:
    """glTF export_yup=True maps Blender (X, Y, Z) -> Godot (X, Z, -Y)."""
    return [round(bx, 2), round(bz, 2), round(-by, 2)]


def poly_area_2d(pts: list[tuple[float, float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def point_in_poly_2d(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def make_textured_material(
    name: str,
    albedo_path: Path,
    rough_path: Path | None = None,
    roughness: float = 0.85,
    metallic: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        return mat
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = float(metallic)
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = float(roughness)

    if albedo_path.is_file():
        tex_img = nt.nodes.new("ShaderNodeTexImage")
        img = bpy.data.images.load(str(albedo_path), check_existing=True)
        img.pack()
        tex_img.image = img
        nt.links.new(tex_img.outputs["Color"], bsdf.inputs["Base Color"])

    if rough_path is not None and rough_path.is_file():
        r_img = nt.nodes.new("ShaderNodeTexImage")
        img_r = bpy.data.images.load(str(rough_path), check_existing=True)
        img_r.colorspace_settings.name = "Non-Color"
        img_r.pack()
        r_img.image = img_r
        nt.links.new(r_img.outputs["Color"], bsdf.inputs["Roughness"])

    return mat


def make_solid_material(
    name: str,
    rgba: tuple[float, float, float, float],
    roughness: float = 0.72,
    metallic: float = 0.15,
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


def _add_quad_uv(
    bm: bmesh.types.BMesh,
    uv_layer,
    p0: Vector,
    p1: Vector,
    p2: Vector,
    p3: Vector,
    uv0: tuple[float, float],
    uv1: tuple[float, float],
    uv2: tuple[float, float],
    uv3: tuple[float, float],
) -> None:
    try:
        v0 = bm.verts.new(p0)
        v1 = bm.verts.new(p1)
        v2 = bm.verts.new(p2)
        v3 = bm.verts.new(p3)
        f = bm.faces.new((v0, v1, v2, v3))
        uvs = (uv0, uv1, uv2, uv3)
        for loop, uv in zip(f.loops, uvs):
            loop[uv_layer].uv = uv
    except ValueError:
        pass


def _add_box_to_bm(
    bm: bmesh.types.BMesh,
    uv_layer,
    center: Vector,
    size: Vector,
    rot_z: float = 0.0,
    uv_scale: float = 0.12,
) -> None:
    hx, hy, hz = size.x * 0.5, size.y * 0.5, size.z * 0.5
    cz, sz = math.cos(rot_z), math.sin(rot_z)

    def _xf(lx: float, ly: float, lz: float) -> Vector:
        rx = lx * cz - ly * sz + center.x
        ry = lx * sz + ly * cz + center.y
        return Vector((rx, ry, lz + center.z))

    corners = [
        _xf(-hx, -hy, -hz),
        _xf(hx, -hy, -hz),
        _xf(hx, hy, -hz),
        _xf(-hx, hy, -hz),
        _xf(-hx, -hy, hz),
        _xf(hx, -hy, hz),
        _xf(hx, hy, hz),
        _xf(-hx, hy, hz),
    ]
    faces_idx = [
        (0, 1, 5, 4, size.x, size.z),
        (1, 2, 6, 5, size.y, size.z),
        (2, 3, 7, 6, size.x, size.z),
        (3, 0, 4, 7, size.y, size.z),
        (4, 5, 6, 7, size.x, size.y),
        (3, 2, 1, 0, size.x, size.y),
    ]
    for a, b, c, d, uw, vh in faces_idx:
        _add_quad_uv(
            bm,
            uv_layer,
            corners[a],
            corners[b],
            corners[c],
            corners[d],
            (0.0, 0.0),
            (uw * uv_scale, 0.0),
            (uw * uv_scale, vh * uv_scale),
            (0.0, vh * uv_scale),
        )


def _add_polygon_cap_uv(
    bm: bmesh.types.BMesh,
    uv_layer,
    pts_2d: list[tuple[float, float]],
    z_vals: list[float],
    uv_scale: float = 0.08,
) -> None:
    if len(pts_2d) < 3:
        return
    verts = [bm.verts.new(Vector((x, y, z))) for (x, y), z in zip(pts_2d, z_vals)]
    try:
        f = bm.faces.new(verts)
        for loop in f.loops:
            co = loop.vert.co
            loop[uv_layer].uv = (co.x * uv_scale, co.y * uv_scale)
        # Triangulate non-convex building roof polygons so Godot rendering & collisions are spotless!
        bmesh.ops.triangulate(bm, faces=[f])
    except ValueError:
        pass


def _add_rubble_mound(
    bm_rub: bmesh.types.BMesh,
    uv_rub,
    cx: float,
    cy: float,
    radius: float,
    height: float,
    rng: random.Random,
) -> None:
    """Create irregular fractured concrete rubble mound + scattered slabs."""
    n_sides = 7
    ring_pts = []
    for k in range(n_sides):
        ang = (2.0 * math.pi * k / n_sides) + rng.uniform(-0.18, 0.18)
        r = radius * rng.uniform(0.70, 1.20)
        ring_pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    peak = Vector((cx + rng.uniform(-0.8, 0.8), cy + rng.uniform(-0.8, 0.8), height))
    v_peak = bm_rub.verts.new(peak)
    ring_verts = [bm_rub.verts.new(Vector((px, py, 0.0))) for px, py in ring_pts]
    for k in range(n_sides):
        va = ring_verts[k]
        vb = ring_verts[(k + 1) % n_sides]
        try:
            f = bm_rub.faces.new((va, vb, v_peak))
            for loop in f.loops:
                co = loop.vert.co
                loop[uv_rub].uv = (co.x * 0.22, (co.y + co.z) * 0.22)
        except ValueError:
            pass
    # Add 2 tilted broken concrete slab chunks sticking out of the rubble
    for _ in range(2):
        sx = cx + rng.uniform(-radius * 0.55, radius * 0.55)
        sy = cy + rng.uniform(-radius * 0.55, radius * 0.55)
        _add_box_to_bm(
            bm_rub,
            uv_rub,
            Vector((sx, sy, height * 0.45)),
            Vector((rng.uniform(1.6, 3.2), rng.uniform(0.9, 1.8), rng.uniform(0.25, 0.55))),
            rot_z=rng.uniform(0.0, math.pi),
            uv_scale=0.25,
        )


def _add_ferris_wheel(
    bm_metal: bmesh.types.BMesh,
    uv_metal,
    bm_yellow: bmesh.types.BMesh,
    uv_yellow,
    cx: float,
    cy: float,
) -> None:
    """Build iconic 26m Pripyat Ferris Wheel at its real GPS coordinates."""
    hub_z = 14.8
    radius = 12.2
    # Two A-frame steel legs
    for side in (-1.6, 1.6):
        for dx in (-4.8, 4.8):
            mid = Vector((cx + dx * 0.5, cy + side, hub_z * 0.5))
            # Diagonal strut approximated by slender rotated beam via 2 segments
            p_bot = Vector((cx + dx, cy + side, 0.0))
            p_top = Vector((cx, cy + side, hub_z))
            steps = 4
            for s in range(steps):
                t0 = s / steps
                t1 = (s + 1) / steps
                p_mid = p_bot.lerp(p_top, 0.5 * (t0 + t1))
                _add_box_to_bm(bm_metal, uv_metal, p_mid, Vector((0.45, 0.45, hub_z / steps + 0.5)), 0.0, 0.2)
    # Axle hub
    _add_box_to_bm(bm_metal, uv_metal, Vector((cx, cy, hub_z)), Vector((1.2, 4.0, 1.2)), 0.0, 0.2)

    # Outer rim & spokes & 16 yellow weathered gondolas
    n_cabins = 16
    for k in range(n_cabins):
        ang = 2.0 * math.pi * k / n_cabins
        ang2 = 2.0 * math.pi * ((k + 1) % n_cabins) / n_cabins
        px = cx + math.cos(ang) * radius
        pz = hub_z + math.sin(ang) * radius
        px2 = cx + math.cos(ang2) * radius
        pz2 = hub_z + math.sin(ang2) * radius
        # Rim segment
        rm = Vector((0.5 * (px + px2), cy, 0.5 * (pz + pz2)))
        seg_len = math.hypot(px2 - px, pz2 - pz)
        _add_box_to_bm(bm_metal, uv_metal, rm, Vector((seg_len * 0.65, 1.35, 0.55)), 0.0, 0.2)
        # Spoke mid
        sm = Vector((0.5 * (cx + px), cy, 0.5 * (hub_z + pz)))
        _add_box_to_bm(bm_metal, uv_metal, sm, Vector((0.22, 0.22, 0.22)), 0.0, 0.2)
        # Hanging iconic yellow Pripyat cabin!
        _add_box_to_bm(bm_yellow, uv_yellow, Vector((px, cy, pz - 1.1)), Vector((1.55, 1.35, 1.45)), 0.0, 0.2)


def _add_port_crane(
    bm_metal: bmesh.types.BMesh,
    uv_metal,
    cx: float,
    cy: float,
    heading_rad: float,
) -> None:
    """Build rusted Soviet river port gantry crane overlooking the Pripyat river."""
    _add_box_to_bm(bm_metal, uv_metal, Vector((cx, cy, 3.0)), Vector((5.0, 5.0, 6.0)), heading_rad, 0.15)
    _add_box_to_bm(bm_metal, uv_metal, Vector((cx, cy, 12.0)), Vector((2.2, 2.2, 14.0)), heading_rad, 0.15)
    # Boom jutting out toward river
    bx = cx + math.cos(heading_rad) * 11.0
    by = cy + math.sin(heading_rad) * 11.0
    _add_box_to_bm(bm_metal, uv_metal, Vector((bx, by, 21.0)), Vector((22.0, 1.2, 1.4)), heading_rad, 0.15)


def _add_burned_wreck(
    bm_metal: bmesh.types.BMesh,
    uv_metal,
    cx: float,
    cy: float,
    rot_z: float,
) -> None:
    """Rusted burned truck/car wreck blocking a ruined avenue."""
    _add_box_to_bm(bm_metal, uv_metal, Vector((cx, cy, 0.85)), Vector((4.8, 2.1, 1.4)), rot_z, 0.25)
    _add_box_to_bm(bm_metal, uv_metal, Vector((cx, cy, 1.85)), Vector((2.2, 1.9, 0.9)), rot_z, 0.25)


def finish_bmesh_object(name: str, bm: bmesh.types.BMesh, mat: bpy.types.Material) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def build_pripyat() -> None:
    if not OSM_JSON.is_file():
        raise FileNotFoundError(f"OSM cache missing: {OSM_JSON}. Run fetch_pripyat_osm.py first.")

    data = json.loads(OSM_JSON.read_text(encoding="utf-8"))
    nodes: dict[int, tuple[float, float]] = {}
    ways: list[dict] = []
    for el in data.get("elements", []):
        if el.get("type") == "node":
            nodes[int(el["id"])] = ll_to_blender_xy(float(el["lat"]), float(el["lon"]))
        elif el.get("type") == "way":
            ways.append(el)

    print(f"[PRIPYAT] Loaded {len(nodes)} nodes, {len(ways)} ways from real OSM cache.", flush=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)

    # Create textured PBR materials (packed into GLB!)
    panel_mats = [
        make_textured_material(
            f"SovietPanel_{i}",
            TEX_DIR / f"soviet_panel_{i}_albedo.png",
            TEX_DIR / f"soviet_panel_{i}_rough.png",
            roughness=0.86,
        )
        for i in range(3)
    ]
    mat_roof = make_textured_material("PripyatRoof", TEX_DIR / "pripyat_roof_albedo.png", roughness=0.92)
    mat_rubble = make_textured_material("PripyatRubble", TEX_DIR / "pripyat_rubble_albedo.png", roughness=0.95)
    mat_road = make_textured_material("PripyatRoad", TEX_DIR / "pripyat_road_albedo.png", roughness=0.90)
    mat_ground = make_textured_material("PripyatGround", TEX_DIR / "pripyat_ground_albedo.png", roughness=0.95)
    mat_rust = make_solid_material("PripyatRustMetal", (0.24, 0.16, 0.12, 1.0), roughness=0.72, metallic=0.45)
    mat_yellow = make_solid_material("FerrisYellow", (0.76, 0.62, 0.16, 1.0), roughness=0.68, metallic=0.15)

    # Separate BMesh containers -> only 9 merged draw calls for the ENTIRE city!
    bms_panel = [bmesh.new() for _ in range(3)]
    uvs_panel = [bm.loops.layers.uv.new("UVMap") for bm in bms_panel]

    bm_roof = bmesh.new()
    uv_roof = bm_roof.loops.layers.uv.new("UVMap")
    bm_rubble = bmesh.new()
    uv_rubble = bm_rubble.loops.layers.uv.new("UVMap")
    bm_road = bmesh.new()
    uv_road = bm_road.loops.layers.uv.new("UVMap")
    bm_ground = bmesh.new()
    uv_ground = bm_ground.loops.layers.uv.new("UVMap")
    bm_metal = bmesh.new()
    uv_metal = bm_metal.loops.layers.uv.new("UVMap")
    bm_yellow = bmesh.new()
    uv_yellow = bm_yellow.loops.layers.uv.new("UVMap")

    # Classify OSM ways
    building_polys: list[tuple[int, list[tuple[float, float]], dict]] = []
    road_lines: list[tuple[list[tuple[float, float]], str]] = []
    water_polys: list[list[tuple[float, float]]] = []
    green_polys: list[list[tuple[float, float]]] = []

    for w in ways:
        tags = w.get("tags", {})
        nds = w.get("nodes", [])
        pts = [nodes[nid] for nid in nds if nid in nodes]
        if len(pts) < 2:
            continue

        if "building" in tags and len(pts) >= 4:
            if pts[0] == pts[-1]:
                pts = pts[:-1]
            if len(pts) >= 3:
                area = poly_area_2d(pts)
                if abs(area) >= 18.0:
                    if area < 0.0:
                        pts = list(reversed(pts))  # Ensure CCW winding for outward normals
                    building_polys.append((int(w["id"]), pts, tags))
        elif "highway" in tags:
            hw = str(tags.get("highway", ""))
            if hw in ("primary", "secondary", "tertiary", "residential", "unclassified", "service", "living_street", "pedestrian"):
                road_lines.append((pts, hw))
        elif (tags.get("natural") == "water" or tags.get("waterway") == "riverbank") and len(pts) >= 4:
            if pts[0] == pts[-1]:
                pts = pts[:-1]
            if len(pts) >= 3 and abs(poly_area_2d(pts)) >= 200.0:
                if poly_area_2d(pts) < 0.0:
                    pts = list(reversed(pts))
                water_polys.append(pts)
        elif (tags.get("landuse") in ("forest", "grass", "meadow", "recreation_ground") or tags.get("natural") == "wood" or tags.get("leisure") == "park") and len(pts) >= 4:
            if pts[0] == pts[-1]:
                pts = pts[:-1]
            if len(pts) >= 3 and abs(poly_area_2d(pts)) >= 100.0:
                green_polys.append(pts)

    print(
        f"[PRIPYAT] Parsed: {len(building_polys)} buildings, {len(road_lines)} roads, "
        f"{len(water_polys)} water bodies, {len(green_polys)} green/park zones.",
        flush=True,
    )

    # 1. Ground terrain mesh with gentle micro-undulations and depressed Pripyat River basin!
    # Keep ground plane flat under city (z=0.0) and smoothly carved below river water polygons (z=-2.5)
    gx_min, gx_max = -1100.0, 1400.0
    gy_min, gy_max = -900.0, 950.0
    grid_nx, grid_ny = 72, 56
    dx = (gx_max - gx_min) / grid_nx
    dy = (gy_max - gy_min) / grid_ny
    # Precompute water bounding boxes for fast river-basin carving
    water_bboxes = [
        (min(p[0] for p in wp), max(p[0] for p in wp), min(p[1] for p in wp), max(p[1] for p in wp), wp)
        for wp in water_polys
    ]

    def _is_in_water(x: float, y: float) -> bool:
        # Also include Eastern Pripyat River bay east of River Port (x > 840) so boats always have wide navigable water!
        if x > 860.0 and -650.0 < y < 650.0:
            return True
        for x0, x1, y0, y1, wp in water_bboxes:
            if x0 <= x <= x1 and y0 <= y <= y1 and point_in_poly_2d(x, y, wp):
                return True
        return False

    g_verts: list[list[bmesh.types.BMVert]] = []
    for iy in range(grid_ny + 1):
        row = []
        y = gy_min + iy * dy
        for ix in range(grid_nx + 1):
            x = gx_min + ix * dx
            z = -2.4 if _is_in_water(x, y) else 0.0
            row.append(bm_ground.verts.new(Vector((x, y, z))))
        g_verts.append(row)

    for iy in range(grid_ny):
        for ix in range(grid_nx):
            f = bm_ground.faces.new(
                (g_verts[iy][ix], g_verts[iy][ix + 1], g_verts[iy + 1][ix + 1], g_verts[iy + 1][ix])
            )
            for loop in f.loops:
                co = loop.vert.co
                loop[uv_ground].uv = (co.x * 0.04, co.y * 0.04)

    # 2. Build all REAL Pripyat buildings with Soviet panel UVs + 3D destruction + rubble piles!
    rng = random.Random(19860426)
    ruined_count = 0
    rubble_count = 0
    bldg_bboxes: list[tuple[float, float, float, float, list[tuple[float, float]]]] = []
    building_centers_godot: list[list[float]] = []

    for wid, pts, tags in building_polys:
        area = abs(poly_area_2d(pts))
        # Parse real floor count from OSM tags
        levels_raw = str(tags.get("building:levels", "")).strip()
        try:
            levels = max(1, min(16, int(float(levels_raw.split(";")[0]))))
        except Exception:
            if area > 1200.0:
                levels = rng.choice([5, 9, 9])
            elif area > 450.0:
                levels = rng.choice([3, 5, 5, 9])
            elif area > 140.0:
                levels = rng.choice([2, 3, 5])
            else:
                levels = rng.choice([1, 2])

        base_h = float(levels) * 3.15
        variant = abs(wid) % 3
        bm_w = bms_panel[variant]
        uv_w = uvs_panel[variant]

        # Decide whether this building has heavy 3D war/decay damage (~42% of multi-story buildings!)
        is_ruined = (levels >= 2) and (rng.random() < 0.42)
        n = len(pts)
        # Per-vertex top height: intact buildings flat; ruined buildings have collapsed jagged corner/end!
        v_heights = [base_h] * n
        collapse_start = rng.randrange(n)
        collapse_span = max(1, min(n - 1, rng.randint(1, max(1, n // 2))))
        if is_ruined:
            ruined_count += 1
            drop_floors = rng.uniform(0.32, 0.65)
            for k in range(collapse_span):
                idx = (collapse_start + k) % n
                v_heights[idx] = max(3.0, base_h * (1.0 - drop_floors * rng.uniform(0.75, 1.15)))

        # Extrude vertical walls with world-scale Soviet panel UVs (12m x 12m per texture tile)
        cum_u = 0.0
        for i in range(n):
            j = (i + 1) % n
            x0, y0 = pts[i]
            x1, y1 = pts[j]
            edge_len = math.hypot(x1 - x0, y1 - y0)
            if edge_len < 0.25:
                continue
            h0 = v_heights[i]
            h1 = v_heights[j]
            u0 = cum_u / 12.0
            u1 = (cum_u + edge_len) / 12.0
            cum_u += edge_len
            _add_quad_uv(
                bm_w,
                uv_w,
                Vector((x0, y0, -0.3)),
                Vector((x1, y1, -0.3)),
                Vector((x1, y1, h1)),
                Vector((x0, y0, h0)),
                (u0, 0.0),
                (u1, 0.0),
                (u1, h1 / 12.0),
                (u0, h0 / 12.0),
            )
            # Add rubble pile along collapsed exterior walls
            if is_ruined and (h0 < base_h * 0.82 or h1 < base_h * 0.82) and rng.random() < 0.55:
                # Outward normal of CCW edge (dx, dy) is (dy, -dx)
                nx = (y1 - y0) / edge_len
                ny = -(x1 - x0) / edge_len
                rx = 0.5 * (x0 + x1) + nx * rng.uniform(1.8, 3.8)
                ry = 0.5 * (y0 + y1) + ny * rng.uniform(1.8, 3.8)
                _add_rubble_mound(bm_rubble, uv_rubble, rx, ry, rng.uniform(2.4, 4.8), rng.uniform(1.2, 2.8), rng)
                rubble_count += 1

        # Roof cap (tilted/broken if ruined, flat + rooftop penthouse & parapet edge accents if intact)
        _add_polygon_cap_uv(bm_roof, uv_roof, pts, v_heights, uv_scale=0.09)

        cx = sum(p[0] for p in pts) / n
        cy = sum(p[1] for p in pts) / n
        building_centers_godot.append(blender_to_godot_xyz(cx, cy, base_h))
        bldg_bboxes.append((min(p[0] for p in pts), max(p[0] for p in pts), min(p[1] for p in pts), max(p[1] for p in pts), pts))

        if not is_ruined and levels >= 4 and area > 220.0:
            # Soviet elevator shaft / stair penthouse on roof
            _add_box_to_bm(
                bm_roof,
                uv_roof,
                Vector((cx, cy, base_h + 1.45)),
                Vector((rng.uniform(3.2, 5.2), rng.uniform(3.2, 5.2), 2.9)),
                rot_z=rng.uniform(0.0, math.pi),
                uv_scale=0.14,
            )
        elif is_ruined and levels >= 3:
            # Broken jagged roof slab remnants sticking up on ruined roof
            _add_box_to_bm(
                bm_rubble,
                uv_rubble,
                Vector((cx, cy, min(v_heights) + 0.65)),
                Vector((rng.uniform(3.0, 6.0), rng.uniform(2.2, 4.5), 1.3)),
                rot_z=rng.uniform(0.0, math.pi),
                uv_scale=0.22,
            )

    # 3. Cracked Pripyat avenues & streets + scattered burned vehicle wrecks
    avenue_points_godot: list[list[float]] = []
    wreck_count = 0
    for pts, hw in road_lines:
        width = 11.0 if hw in ("primary", "secondary") else (7.5 if hw in ("tertiary", "residential") else 4.2)
        half_w = width * 0.5
        cum_v = 0.0
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            seg_len = math.hypot(x1 - x0, y1 - y0)
            if seg_len < 1.0:
                continue
            if _is_in_water(0.5 * (x0 + x1), 0.5 * (y0 + y1)):
                continue
            nx = -(y1 - y0) / seg_len
            ny = (x1 - x0) / seg_len
            p0 = Vector((x0 - nx * half_w, y0 - ny * half_w, 0.08))
            p1 = Vector((x0 + nx * half_w, y0 + ny * half_w, 0.08))
            p2 = Vector((x1 + nx * half_w, y1 + ny * half_w, 0.08))
            p3 = Vector((x1 - nx * half_w, y1 - ny * half_w, 0.08))
            v0 = cum_v / 14.0
            v1 = (cum_v + seg_len) / 14.0
            cum_v += seg_len
            _add_quad_uv(bm_road, uv_road, p0, p1, p2, p3, (0.0, v0), (1.0, v0), (1.0, v1), (0.0, v1))

            if hw in ("primary", "secondary", "tertiary") and seg_len > 14.0:
                mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
                if -520.0 < mx < 650.0 and -450.0 < my < 450.0:
                    avenue_points_godot.append(blender_to_godot_xyz(mx, my, 0.1))
                    if wreck_count < 28 and rng.random() < 0.14:
                        ang = math.atan2(y1 - y0, x1 - x0) + rng.uniform(-0.35, 0.35)
                        _add_burned_wreck(bm_metal, uv_metal, mx + nx * rng.uniform(-2.0, 2.0), my + ny * rng.uniform(-2.0, 2.0), ang)
                        wreck_count += 1

    # 4. Iconic Pripyat Ferris Wheel + River Port Gantry Cranes!
    fw_x, fw_y = ll_to_blender_xy(*FERRIS_WHEEL_LL)
    _add_ferris_wheel(bm_metal, uv_metal, bm_yellow, uv_yellow, fw_x, fw_y)

    rp_x, rp_y = ll_to_blender_xy(*RIVER_PORT_LL)
    for idx, dy_crane in enumerate((-45.0, 5.0, 58.0)):
        _add_port_crane(bm_metal, uv_metal, rp_x - 14.0, rp_y + dy_crane, heading_rad=0.15 * (idx - 1))

    # 5. Compute safe overgrown tree positions (parks + abandoned courtyards, outside buildings & water!)
    def _inside_any_bldg(x: float, y: float, margin: float = 3.2) -> bool:
        for x0, x1, y0, y1, poly in bldg_bboxes:
            if (x0 - margin) <= x <= (x1 + margin) and (y0 - margin) <= y <= (y1 + margin):
                if point_in_poly_2d(x, y, poly):
                    return True
        return False

    tree_positions_godot: list[list[float]] = []
    # Sample ~700 overgrown Pripyat trees across courtyards, parks, and avenues
    for _ in range(2400):
        if len(tree_positions_godot) >= 720:
            break
        tx = rng.uniform(-680.0, 780.0)
        ty = rng.uniform(-560.0, 620.0)
        if _is_in_water(tx, ty) or _inside_any_bldg(tx, ty, margin=3.8):
            continue
        # Keep Central Square parade plaza slightly clearer so targets are readable
        csx, csy = ll_to_blender_xy(*CENTRAL_SQ_LL)
        if math.hypot(tx - csx, ty - csy) < 32.0:
            continue
        tree_positions_godot.append(blender_to_godot_xyz(tx, ty, 0.0))

    # Find genuine water spots near River Port for patrol boats!
    boat_spots_godot: list[list[float]] = []
    for _ in range(400):
        if len(boat_spots_godot) >= 12:
            break
        bx = rng.uniform(rp_x + 45.0, rp_x + 280.0)
        by = rng.uniform(rp_y - 220.0, rp_y + 220.0)
        if _is_in_water(bx, by):
            boat_spots_godot.append(blender_to_godot_xyz(bx, by, 0.0))
    if not boat_spots_godot:
        boat_spots_godot = [
            blender_to_godot_xyz(rp_x + 120.0, rp_y - 40.0, 0.0),
            blender_to_godot_xyz(rp_x + 170.0, rp_y + 60.0, 0.0),
        ]

    # Convert merged BMesh buffers to Godot-ready objects
    for i in range(3):
        finish_bmesh_object(f"Pripyat_Panels_{i}", bms_panel[i], panel_mats[i])
    finish_bmesh_object("Pripyat_Roofs", bm_roof, mat_roof)
    finish_bmesh_object("Pripyat_Rubble", bm_rubble, mat_rubble)
    finish_bmesh_object("Pripyat_Roads", bm_road, mat_road)
    finish_bmesh_object("Pripyat_Ground", bm_ground, mat_ground)
    finish_bmesh_object("Pripyat_MetalProps", bm_metal, mat_rust)
    finish_bmesh_object("Pripyat_FerrisCabins", bm_yellow, mat_yellow)

    OUT_MAPS_DIR.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.export_scene.gltf(
        filepath=str(OUT_GLB),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=True,
    )

    cs_x, cs_y = ll_to_blender_xy(*CENTRAL_SQ_LL)
    meta = {
        "name": "Ruined Pripyat (Real OpenStreetMap)",
        "origin_latlon": [LAT0, LON0],
        "buildings_total": len(building_polys),
        "buildings_ruined": ruined_count,
        "rubble_piles": rubble_count,
        "roads_total": len(road_lines),
        "burned_wrecks": wreck_count,
        "central_square": blender_to_godot_xyz(cs_x, cs_y, 0.0),
        "ferris_wheel": blender_to_godot_xyz(fw_x, fw_y, 0.0),
        "river_port": blender_to_godot_xyz(rp_x, rp_y, 0.0),
        "boat_spawns": boat_spots_godot,
        "avenue_spawns": avenue_points_godot[:80],
        "tree_positions": tree_positions_godot,
    }
    OUT_META.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(
        f"[PRIPYAT] Exported {OUT_GLB} ({OUT_GLB.stat().st_size // 1024} KB) | "
        f"buildings={len(building_polys)} (ruined={ruined_count}), rubble={rubble_count}, "
        f"wrecks={wreck_count}, trees={len(tree_positions_godot)}",
        flush=True,
    )


if __name__ == "__main__":
    build_pripyat()
