# -*- coding: utf-8 -*-
"""
Headless Blender builder for 122mm D-30 artillery ground & building craters:
  - Generates 6 procedural PBR textures (Diffuse + DirectX Normal) in
    D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/breach_kit/textures/
  - Exports 2 low-poly opaque FBX meshes with Blender +Z = outward normal:
    1) SM_Artillery_GroundCrater.fbx (~7.30 m diameter S.T.A.L.K.E.R. soil + concrete rim)
    2) SM_Artillery_BuildingCrater.fbx (~7.30 m recessed cavity bowl + concrete rim + rebar)
"""

from __future__ import annotations

import math
import os
import random
import struct
import zlib
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

OUT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\breach_kit")
TEX_DIR = OUT_DIR / "textures"


def _write_png_rgba(path: Path, w: int, h: int, pixels_rgba: bytearray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = bytearray()
    stride = w * 4
    for y in range(h):
        rows.append(0)
        off = y * stride
        rows.extend(pixels_rgba[off : off + stride])

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        body = ctype + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 6)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.write_bytes(png_bytes)


def _hash2(ix: int, iy: int, seed: int) -> float:
    n = (ix * 374761393 + iy * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    n = (n ^ (n >> 16)) & 0xFFFFFFFF
    return n / 4294967295.0


def _vnoise(x: float, y: float, period: int, seed: int) -> float:
    fx = math.floor(x)
    fy = math.floor(y)
    tx = x - fx
    ty = y - fy
    ux = tx * tx * (3.0 - 2.0 * tx)
    uy = ty * ty * (3.0 - 2.0 * ty)
    ix0 = int(fx) % period
    iy0 = int(fy) % period
    ix1 = (ix0 + 1) % period
    iy1 = (iy0 + 1) % period
    v00 = _hash2(ix0, iy0, seed)
    v10 = _hash2(ix1, iy0, seed)
    v01 = _hash2(ix0, iy1, seed)
    v11 = _hash2(ix1, iy1, seed)
    vx0 = v00 + (v10 - v00) * ux
    vx1 = v01 + (v11 - v01) * ux
    return vx0 + (vx1 - vx0) * uy


def _fbm_tile(u: float, v: float, base_freq: int, octaves: int, seed: int) -> float:
    amp = 0.5
    freq = base_freq
    acc = 0.0
    norm = 0.0
    for oc in range(octaves):
        acc += amp * _vnoise(u * freq, v * freq, freq, seed + oc * 131)
        norm += amp
        amp *= 0.5
        freq *= 2
    return acc / max(1e-6, norm)


def _height_to_normal_rgba(heights: list, w: int, h: int, strength: float, wrap: bool = True) -> bytearray:
    out = bytearray(w * h * 4)
    for y in range(h):
        ym = (y - 1) % h if wrap else max(0, y - 1)
        yp = (y + 1) % h if wrap else min(h - 1, y + 1)
        y_off = y * w
        for x in range(w):
            xm = (x - 1) % w if wrap else max(0, x - 1)
            xp = (x + 1) % w if wrap else min(w - 1, x + 1)
            hx = heights[y_off + xp] - heights[y_off + xm]
            hy = heights[yp * w + x] - heights[ym * w + x]
            # UE4 DirectX normal convention: -X right, +Y down (flip green vs OpenGL)
            nx = -hx * strength
            ny = hy * strength
            nz = 1.0
            inv_l = 1.0 / math.sqrt(nx * nx + ny * ny + nz * nz)
            i4 = (y_off + x) * 4
            out[i4] = max(0, min(255, int((nx * inv_l * 0.5 + 0.5) * 255.0)))
            out[i4 + 1] = max(0, min(255, int((ny * inv_l * 0.5 + 0.5) * 255.0)))
            out[i4 + 2] = max(0, min(255, int((nz * inv_l * 0.5 + 0.5) * 255.0)))
            out[i4 + 3] = 255
    return out


def _lerp_rgb(c0: tuple, c1: tuple, t: float) -> tuple:
    t = max(0.0, min(1.0, t))
    return (
        c0[0] + (c1[0] - c0[0]) * t,
        c0[1] + (c1[1] - c0[1]) * t,
        c0[2] + (c1[2] - c0[2]) * t,
    )


def generate_crater_textures() -> None:
    TEX_DIR.mkdir(parents=True, exist_ok=True)

    # 1. T_Arty_EarthCrater_D / _N (512x512)
    w, h = 512, 512
    diff = bytearray(w * h * 4)
    hfield = [0.0] * (w * h)
    c_pit = (20.0, 18.0, 14.0)
    c_slope0 = (48.0, 42.0, 31.0)
    c_slope1 = (68.0, 59.0, 43.0)
    c_rim = (84.0, 74.0, 54.0)
    c_turf = (46.0, 47.0, 39.0)

    for y in range(h):
        v = (y + 0.5) / h
        dy = v * 2.0 - 1.0
        for x in range(w):
            u = (x + 0.5) / w
            dx = u * 2.0 - 1.0
            r = math.hypot(dx, dy)
            ang = math.atan2(dy, dx)
            lobe = (
                1.0
                + 0.085 * math.cos(3.0 * ang + 0.4)
                - 0.065 * math.sin(5.0 * ang - 0.9)
                + 0.04 * math.cos(8.0 * ang + 1.7)
            )
            r_norm = min(1.05, r / max(0.35, 0.92 * lobe))

            fbm_macro = _fbm_tile(u, v, 14, 3, 101)
            fbm_clod = _fbm_tile(u, v, 40, 3, 211)
            fbm_gravel = _fbm_tile(u, v, 112, 2, 313)
            furrow = 0.5 + 0.5 * math.cos(18.0 * ang + 3.2 * fbm_macro + 2.5 * r)
            crevice = max(0.0, 1.0 - abs(fbm_clod - 0.48) * 10.0)

            # Sculpted bowl profile + high-frequency clod & gravel micro-relief
            bowl = -0.35 * max(0.0, 1.0 - (r_norm / 0.68) ** 2) + 0.28 * math.exp(-((r_norm - 0.72) / 0.14) ** 2)
            micro = (
                0.24 * (fbm_macro - 0.5)
                + 0.28 * (fbm_clod - 0.5)
                + 0.16 * (fbm_gravel - 0.5)
                + 0.12 * (furrow - 0.5) * min(1.0, r_norm * 1.4)
            )
            hval = bowl + micro - 0.18 * crevice
            hfield[y * w + x] = hval

            if r_norm < 0.24:
                rgb = _lerp_rgb(c_pit, c_slope0, (r_norm / 0.24) * 0.45)
            elif r_norm < 0.62:
                t = (r_norm - 0.24) / 0.38
                rgb = _lerp_rgb(c_slope0, c_slope1, t)
            elif r_norm < 0.86:
                t = (r_norm - 0.62) / 0.24
                rgb = _lerp_rgb(c_slope1, c_rim, math.sin(t * math.pi * 0.75))
            else:
                t = min(1.0, (r_norm - 0.86) / 0.14)
                rgb = _lerp_rgb(c_rim, c_turf, t)

            shade = 0.66 + 0.36 * fbm_macro + 0.34 * fbm_clod + 0.22 * (fbm_gravel - 0.5) - 0.28 * crevice
            idx4 = (y * w + x) * 4
            diff[idx4] = max(0, min(255, int(rgb[0] * shade)))
            diff[idx4 + 1] = max(0, min(255, int(rgb[1] * shade)))
            diff[idx4 + 2] = max(0, min(255, int(rgb[2] * shade)))
            diff[idx4 + 3] = 255

    norm_e = _height_to_normal_rgba(hfield, w, h, strength=8.5, wrap=False)
    _write_png_rgba(TEX_DIR / "T_Arty_EarthCrater_D.png", w, h, diff)
    _write_png_rgba(TEX_DIR / "T_Arty_EarthCrater_N.png", w, h, norm_e)

    # 2. T_Arty_ConcreteRubble_D / _N (256x256)
    wc, hc = 256, 256
    diff_c = bytearray(wc * hc * 4)
    hf_c = [0.0] * (wc * hc)
    for y in range(hc):
        v = (y + 0.5) / hc
        for x in range(wc):
            u = (x + 0.5) / wc
            f1 = _fbm_tile(u, v, 6, 4, 307)
            f2 = _fbm_tile(u, v, 24, 3, 409)
            crack = max(0.0, 1.0 - abs(f1 - 0.51) * 18.0)
            pit = 1.0 if f2 < 0.26 else 0.0
            hf_c[y * wc + x] = 0.55 * f1 + 0.30 * f2 - 0.45 * crack - 0.22 * pit
            tone = 0.82 + 0.34 * f1 + 0.14 * (f2 - 0.5) - 0.36 * crack - 0.16 * pit
            idx4 = (y * wc + x) * 4
            diff_c[idx4] = max(0, min(255, int(88.0 * tone)))
            diff_c[idx4 + 1] = max(0, min(255, int(89.0 * tone)))
            diff_c[idx4 + 2] = max(0, min(255, int(83.0 * tone)))
            diff_c[idx4 + 3] = 255

    norm_c = _height_to_normal_rgba(hf_c, wc, hc, strength=7.2, wrap=True)
    _write_png_rgba(TEX_DIR / "T_Arty_ConcreteRubble_D.png", wc, hc, diff_c)
    _write_png_rgba(TEX_DIR / "T_Arty_ConcreteRubble_N.png", wc, hc, norm_c)

    # 3. T_Arty_BldgCavity_D / _N (512x512)
    diff_b = bytearray(w * h * 4)
    hf_b = [0.0] * (w * h)
    c_soot = (21.0, 20.0, 19.0)
    c_brick = (68.0, 63.0, 57.0)
    c_panel = (104.0, 105.0, 99.0)
    for y in range(h):
        v = (y + 0.5) / h
        dy = v * 2.0 - 1.0
        for x in range(w):
            u = (x + 0.5) / w
            dx = u * 2.0 - 1.0
            r_norm = min(1.0, math.hypot(dx, dy) / 0.96)
            f1 = _fbm_tile(u, v, 16, 4, 521)
            f2 = _fbm_tile(u, v, 48, 3, 641)
            f3 = _fbm_tile(u, v, 96, 2, 751)
            crack = max(0.0, 1.0 - abs(f1 - 0.49) * 14.0)
            hf_b[y * w + x] = 0.50 * f1 + 0.35 * f2 + 0.15 * f3 - 0.50 * crack

            if r_norm < 0.34:
                rgb = _lerp_rgb(c_soot, c_brick, (r_norm / 0.34) * 0.40)
            elif r_norm < 0.74:
                t = (r_norm - 0.34) / 0.40
                rgb = _lerp_rgb(c_brick, c_panel, t * 0.65)
            else:
                t = (r_norm - 0.74) / 0.26
                rgb = _lerp_rgb(_lerp_rgb(c_brick, c_panel, 0.65), c_panel, t)

            soot_streaks = 1.0 - 0.35 * max(0.0, math.cos(14.0 * math.atan2(dy, dx) + 2.8 * f1)) * (1.0 - r_norm)
            shade = (0.76 + 0.44 * f1 + 0.16 * (f2 - 0.5) - 0.34 * crack) * soot_streaks
            idx4 = (y * w + x) * 4
            diff_b[idx4] = max(0, min(255, int(rgb[0] * shade)))
            diff_b[idx4 + 1] = max(0, min(255, int(rgb[1] * shade)))
            diff_b[idx4 + 2] = max(0, min(255, int(rgb[2] * shade)))
            diff_b[idx4 + 3] = 255

    norm_b = _height_to_normal_rgba(hf_b, w, h, strength=9.2, wrap=False)
    _write_png_rgba(TEX_DIR / "T_Arty_BldgCavity_D.png", w, h, diff_b)
    _write_png_rgba(TEX_DIR / "T_Arty_BldgCavity_N.png", w, h, norm_b)


def _make_mat(name: str, rgba: tuple, roughness: float, metallic: float = 0.0):
    m = bpy.data.materials.new(name=name)
    m.use_nodes = True
    bs = m.node_tree.nodes.get("Principled BSDF")
    if bs:
        bs.inputs["Base Color"].default_value = rgba
        bs.inputs["Roughness"].default_value = roughness
        bs.inputs["Metallic"].default_value = metallic
    return m


def _export_fbx(obj, out_path: Path) -> int:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.fbx(
        filepath=str(out_path),
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="FACE",
        add_leaf_bones=False,
        bake_anim=False,
        path_mode="STRIP",
    )
    return len(obj.data.polygons)


def _assign_planar_uvs(bm: bmesh.types.BMesh, span_m: float) -> None:
    uv_layer = bm.loops.layers.uv.verify()
    inv_span = 1.0 / max(0.1, span_m)
    for face in bm.faces:
        for loop in face.loops:
            co = loop.vert.co
            loop[uv_layer].uv = (0.5 + co.x * inv_span, 0.5 + co.y * inv_span)


def _assign_box_uvs(bm: bmesh.types.BMesh, faces: list, tile_scale: float = 1.2) -> None:
    uv_layer = bm.loops.layers.uv.verify()
    for face in faces:
        n = face.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for loop in face.loops:
            co = loop.vert.co
            if az >= ax and az >= ay:
                u, v = co.x * tile_scale, co.y * tile_scale
            elif ax >= ay:
                u, v = co.y * tile_scale, co.z * tile_scale
            else:
                u, v = co.x * tile_scale, co.z * tile_scale
            loop[uv_layer].uv = (u % 1.0, v % 1.0)


def build_ground_crater() -> int:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(20090814)

    m_earth = _make_mat("M_Arty_EarthCrater", (0.18, 0.17, 0.13, 1.0), roughness=0.93)
    m_conc = _make_mat("M_Arty_ConcreteRubble", (0.44, 0.45, 0.42, 1.0), roughness=0.90)

    # 1. Lobed S.T.A.L.K.E.R. earth crater mesh (7.30 m nominal rim diameter, 7.84 m skirt)
    bm_e = bmesh.new()
    n_sec = 32
    r_rings = [0.0, 0.55, 1.15, 1.78, 2.38, 2.95, 3.62, 3.92]
    z_rings = [0.035, 0.045, 0.14, 0.28, 0.40, 0.33, 0.01, -0.16]

    center_v = bm_e.verts.new((0.0, 0.0, z_rings[0]))
    ring_verts = []
    for ri in range(1, len(r_rings)):
        r0 = r_rings[ri]
        z0 = z_rings[ri]
        row = []
        for si in range(n_sec):
            ang = 2.0 * math.pi * si / n_sec
            if r0 >= 1.14:
                lobe = (
                    1.0
                    + 0.10 * math.cos(3.0 * ang + 0.4)
                    - 0.075 * math.sin(5.0 * ang - 0.9)
                    + 0.045 * math.cos(8.0 * ang + 1.7)
                )
            else:
                lobe = 1.0
            rr = r0 * lobe
            dz = rng.uniform(-0.032, 0.032) if 1 <= ri <= 5 else 0.0
            row.append(bm_e.verts.new((rr * math.cos(ang), rr * math.sin(ang), z0 + dz)))
        ring_verts.append(row)

    # Inner fan triangles
    r0_vs = ring_verts[0]
    for si in range(n_sec):
        sn = (si + 1) % n_sec
        bm_e.faces.new((center_v, r0_vs[si], r0_vs[sn]))

    # Concentric quad bands
    for bi in range(len(ring_verts) - 1):
        ra = ring_verts[bi]
        rb = ring_verts[bi + 1]
        for si in range(n_sec):
            sn = (si + 1) % n_sec
            bm_e.faces.new((ra[si], rb[si], rb[sn], ra[sn]))

    bmesh.ops.recalc_face_normals(bm_e, faces=bm_e.faces)
    for f in bm_e.faces:
        f.smooth = True
    _assign_planar_uvs(bm_e, span_m=7.90)
    me_e = bpy.data.meshes.new("GroundEarth_M")
    bm_e.to_mesh(me_e)
    bm_e.free()
    ob_e = bpy.data.objects.new("GroundEarth", me_e)
    ob_e.data.materials.append(m_earth)
    bpy.context.collection.objects.link(ob_e)

    # 2. Five broken grey concrete/asphalt slab chunks along the inner slope/rim
    bm_c = bmesh.new()
    slab_angles = [0.35, 1.55, 2.95, 4.25, 5.45]
    for ang in slab_angles:
        rr = rng.uniform(1.85, 2.85)
        sx = rng.uniform(0.55, 0.85)
        sy = rng.uniform(0.45, 0.72)
        sz = rng.uniform(0.14, 0.24)
        rot = Euler((
            rng.uniform(-0.35, 0.35),
            rng.uniform(-0.35, 0.35),
            ang + rng.uniform(-0.5, 0.5),
        ), "XYZ").to_matrix().to_4x4()
        loc = Vector((rr * math.cos(ang), rr * math.sin(ang), rng.uniform(0.14, 0.25)))
        xf = Matrix.Translation(loc) @ rot @ Matrix.Diagonal((sx, sy, sz, 1.0))
        ret = bmesh.ops.create_cube(bm_c, size=1.0, matrix=xf)
        for v in ret["verts"]:
            v.co.x += rng.uniform(-0.06, 0.06)
            v.co.y += rng.uniform(-0.06, 0.06)
            v.co.z += rng.uniform(-0.035, 0.035)
    bmesh.ops.recalc_face_normals(bm_c, faces=bm_c.faces)
    _assign_box_uvs(bm_c, list(bm_c.faces), tile_scale=1.15)
    me_c = bpy.data.meshes.new("GroundRubble_M")
    bm_c.to_mesh(me_c)
    bm_c.free()
    ob_c = bpy.data.objects.new("GroundRubble", me_c)
    ob_c.data.materials.append(m_conc)
    bpy.context.collection.objects.link(ob_c)

    bpy.ops.object.select_all(action="DESELECT")
    ob_e.select_set(True)
    ob_c.select_set(True)
    bpy.context.view_layer.objects.active = ob_e
    bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = "SM_Artillery_GroundCrater"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return _export_fbx(ob, OUT_DIR / "SM_Artillery_GroundCrater.fbx")


def build_building_crater() -> int:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(20090815)

    m_cav = _make_mat("M_Arty_BldgCavity", (0.14, 0.13, 0.12, 1.0), roughness=0.95)
    m_conc = _make_mat("M_Arty_ConcreteRubble", (0.44, 0.45, 0.42, 1.0), roughness=0.90)
    m_reb = _make_mat("M_Breach_Rebar", (0.24, 0.12, 0.06, 1.0), roughness=0.55, metallic=0.65)

    # 1. Submesh 1 (M_Arty_BldgCavity): 24-sector x 6-ring concave recessed blast bowl + interior slab shards
    bm_b = bmesh.new()
    n_sec = 24
    r_rings = [0.0, 0.85, 1.65, 2.35, 2.95, 3.32]
    z_rings = [-1.08, -0.96, -0.68, -0.32, 0.06, -0.08]
    c_vert = bm_b.verts.new((0.0, 0.0, z_rings[0] + rng.uniform(-0.04, 0.04)))
    rings = []
    for ri in range(1, len(r_rings)):
        r0 = r_rings[ri]
        z0 = z_rings[ri]
        row = []
        for si in range(n_sec):
            ang = 2.0 * math.pi * si / n_sec
            lobe = 1.0 + 0.06 * math.cos(4.0 * ang + 0.3) - 0.04 * math.sin(7.0 * ang)
            rr = r0 * lobe
            dz = rng.uniform(-0.09, 0.09) if ri < 5 else rng.uniform(-0.03, 0.03)
            dx_j = rng.uniform(-0.07, 0.07) if ri < 5 else 0.0
            dy_j = rng.uniform(-0.07, 0.07) if ri < 5 else 0.0
            row.append(bm_b.verts.new((rr * math.cos(ang) + dx_j, rr * math.sin(ang) + dy_j, z0 + dz)))
        rings.append(row)

    for si in range(n_sec):
        sn = (si + 1) % n_sec
        f = bm_b.faces.new((c_vert, rings[0][si], rings[0][sn]))
        f.smooth = True
    for bi in range(len(rings) - 1):
        ra, rb = rings[bi], rings[bi + 1]
        for si in range(n_sec):
            sn = (si + 1) % n_sec
            f = bm_b.faces.new((ra[si], rb[si], rb[sn], ra[sn]))
            f.smooth = True

    # 6 tilted broken interior slab shards inside the cavity
    for si_sh in range(6):
        ang = 2.0 * math.pi * si_sh / 6.0 + rng.uniform(-0.25, 0.25)
        rr = rng.uniform(0.90, 2.05)
        rot = Euler((
            rng.uniform(-0.55, 0.55),
            rng.uniform(-0.55, 0.55),
            ang,
        ), "XYZ").to_matrix().to_4x4()
        loc = Vector((rr * math.cos(ang), rr * math.sin(ang), rng.uniform(-0.82, -0.40)))
        xf = Matrix.Translation(loc) @ rot @ Matrix.Diagonal((0.75, 0.52, 0.14, 1.0))
        ret = bmesh.ops.create_cube(bm_b, size=1.0, matrix=xf)
        for v in ret["verts"]:
            v.co.x += rng.uniform(-0.05, 0.05)
            v.co.y += rng.uniform(-0.05, 0.05)

    bmesh.ops.recalc_face_normals(bm_b, faces=bm_b.faces)
    _assign_planar_uvs(bm_b, span_m=7.30)
    me_b = bpy.data.meshes.new("BldgCavity_M")
    bm_b.to_mesh(me_b)
    bm_b.free()
    ob_b = bpy.data.objects.new("BldgCavity", me_b)
    ob_b.data.materials.append(m_cav)
    bpy.context.collection.objects.link(ob_b)

    # 2. Submesh 2 (M_Arty_ConcreteRubble): 26 fractured rim chunks around r=2.65..3.50 m
    bm_c = bmesh.new()
    n_chunks = 26
    rim_anchors = []
    for i in range(n_chunks):
        ang = 2.0 * math.pi * i / n_chunks + rng.uniform(-0.07, 0.07)
        rr = rng.uniform(2.65, 3.45)
        cx, cy = rr * math.cos(ang), rr * math.sin(ang)
        cz = rng.uniform(-0.08, 0.18)
        rim_anchors.append((Vector((cx, cy, cz)), Vector((-math.cos(ang), -math.sin(ang), 0.15)).normalized()))
        sx = rng.uniform(0.45, 0.88)
        sy = rng.uniform(0.42, 0.82)
        sz = rng.uniform(0.24, 0.42)
        rot = Euler((
            rng.uniform(-0.35, 0.35),
            rng.uniform(-0.35, 0.35),
            ang + rng.uniform(-0.4, 0.4),
        ), "XYZ").to_matrix().to_4x4()
        xf = Matrix.Translation(Vector((cx, cy, cz))) @ rot @ Matrix.Diagonal((sx, sy, sz, 1.0))
        ret = bmesh.ops.create_cube(bm_c, size=1.0, matrix=xf)
        for v in ret["verts"]:
            v.co.x += rng.uniform(-0.07, 0.07)
            v.co.y += rng.uniform(-0.07, 0.07)
            v.co.z += rng.uniform(-0.06, 0.06)
    bmesh.ops.recalc_face_normals(bm_c, faces=bm_c.faces)
    _assign_box_uvs(bm_c, list(bm_c.faces), tile_scale=1.10)
    me_c = bpy.data.meshes.new("BldgRubble_M")
    bm_c.to_mesh(me_c)
    bm_c.free()
    ob_c = bpy.data.objects.new("BldgRubble", me_c)
    ob_c.data.materials.append(m_conc)
    bpy.context.collection.objects.link(ob_c)

    # 3. Submesh 3 (M_Breach_Rebar): 14 bent 2-segment rebar rods protruding from rim
    bm_r = bmesh.new()
    step_idx = [int(i * n_chunks / 14) % n_chunks for i in range(14)]
    for idx in step_idx:
        p, inward = rim_anchors[idx]
        l1 = rng.uniform(0.28, 0.48)
        l2 = rng.uniform(0.26, 0.46)
        bend = math.radians(rng.uniform(18.0, 42.0) * rng.choice((-1.0, 1.0)))
        d1 = Vector((
            inward.x + rng.uniform(-0.20, 0.20),
            inward.y + rng.uniform(-0.20, 0.20),
            rng.uniform(-0.22, 0.25),
        )).normalized()
        q1 = d1.to_track_quat("Z", "Y").to_matrix().to_4x4()
        start = p - d1 * 0.12
        mid = start + d1 * l1
        bmesh.ops.create_cone(
            bm_r, cap_ends=True, cap_tris=False, segments=6,
            radius1=0.012, radius2=0.012, depth=l1,
            matrix=Matrix.Translation(0.5 * (start + mid)) @ q1,
        )
        d2 = (Euler((bend * 0.6, bend * 0.5, bend), "XYZ").to_matrix() @ d1).normalized()
        q2 = d2.to_track_quat("Z", "Y").to_matrix().to_4x4()
        end = mid + d2 * l2
        bmesh.ops.create_cone(
            bm_r, cap_ends=True, cap_tris=False, segments=6,
            radius1=0.012, radius2=0.010, depth=l2,
            matrix=Matrix.Translation(0.5 * (mid + end)) @ q2,
        )
    bmesh.ops.recalc_face_normals(bm_r, faces=bm_r.faces)
    me_r = bpy.data.meshes.new("BldgRebar_M")
    bm_r.to_mesh(me_r)
    bm_r.free()
    ob_r = bpy.data.objects.new("BldgRebar", me_r)
    ob_r.data.materials.append(m_reb)
    bpy.context.collection.objects.link(ob_r)

    bpy.ops.object.select_all(action="DESELECT")
    ob_b.select_set(True)
    ob_c.select_set(True)
    ob_r.select_set(True)
    bpy.context.view_layer.objects.active = ob_b
    bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = "SM_Artillery_BuildingCrater"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return _export_fbx(ob, OUT_DIR / "SM_Artillery_BuildingCrater.fbx")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    generate_crater_textures()
    f_gnd = build_ground_crater()
    f_bld = build_building_crater()
    print(f"ARTILLERY_CRATER_KIT_OK=1 ground_faces={f_gnd} bldg_faces={f_bld}", flush=True)


if __name__ == "__main__":
    main()
