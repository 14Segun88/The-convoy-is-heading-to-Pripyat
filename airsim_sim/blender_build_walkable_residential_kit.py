# -*- coding: utf-8 -*-
"""
Authentic Soviet Pripyat Walkable & Destructible Residential Architecture Generator (Blender 5.2):
Rebuilds all 6 residential series (`113` shared StaticMeshes across 35 buildings) to match real
S.T.A.L.K.E.R. Call of Pripyat architecture — ZERO "Lego" colors, ZERO "thread/barcode" UVs,
ZERO flipped/culled roofs or wall piers, and real precast concrete dog-leg staircases (`марши ЛМ`)!

Architectural & Geometry Guarantees:
  1. Algebraic Outward Normal Verification on EVERY Polygon (`cross_normal . expected_normal > 0`,
     NEVER calling `recalc_face_normals` on unwelded quads -> 100% solid visible roofs, walls & stairs!).
  2. Exact 3D Planar & Panel-Aligned UV Projection:
     - Precast panel facades (`wall_house_white_01`, `wall_house_red_01`) map 1 full mortar-bordered
       concrete panel per structural bay x 1 story (`3.20 m`) -> crisp horizontal & vertical panel joints!
     - Ceramic tile Khrushchevkas (`tile_walls_green_01`, `tile_walls_white_01`), floral wallpaper,
       herringbone parquet, and concrete stair treads (`crete_stupeni_b`) use true `(horizontal, Z)` UVs!
  3. Authentic Soviet Pripyat Exterior & Walkable Interior:
     - Weathered mossy concrete plinth (`crete_walls_old_01`), concrete entrance steps & cantilevered
       porch canopy (`козырёк подъезда`).
     - Deep `22 cm` recessed window reveals (`четверти`), protruding concrete sills (`отливы`), and
       weathered wooden Soviet T-transom window frames (lower sash open for drone/camera flight!).
     - Clean vertical stacks (`стояки`) of weathered concrete & ceramic-tiled loggias/balconies
       (`tile_walls_white_01` / `crete_beton_4` — NO toy primary red/blue/green Lego cubes!).
     - Real precast concrete stairs (`марши ЛМ`): continuous sloped concrete waist slab/soffit underneath
       + joined treads & risers (`crete_stupeni_b`) + steel handrails & balusters (`перила`)!
     - Technical attic frieze (`техэтаж` with square attic vents + overhanging concrete cornice `карниз`),
       solid bitumen tar flat roof (`roof_smola`), roof ventilation chimneys (`вентшахты`), and solid
       walled concrete Stairwell Roof-Exit Penthouse (`будка выхода на крышу`)!
"""

import json
import math
import os
import bmesh
import bpy
import numpy as np
from mathutils import Vector

READY_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready"
OUT_DIR = os.path.join(READY_DIR, "residential_kit")
os.makedirs(OUT_DIR, exist_ok=True)

MAT_NAMES = [
    "M_Pri_wall_wall_house_white_01_opa",     # 0: Precast white-gray Pripyat concrete panel (with mortar border)
    "M_Pri_wall_wall_house_red_01_opa",       # 1: Precast red-ochre Pripyat concrete panel (with mortar border)
    "M_Pri_tile_tile_walls_green_01_opa",     # 2: Khrushchevka weathered sea-green ceramic facade tile
    "M_Pri_crete_crete_walls_02_opa",         # 3: Structural gray poured concrete (columns, stair stringers, coping)
    "M_Pri_wall_wall_wallpaper_03_opa",       # 4: Interior apartment floral Soviet wallpaper
    "M_Pri_wall_wall_stucco_05_opa",          # 5: Peeling Soviet stairwell & corridor plaster (`штукатурка подъезда`)
    "M_Pri_floor_floor_parket_01_opa",        # 6: Herringbone wooden parquet room floor
    "M_Pri_floor_floor_tile_02_opa",          # 7: Stairwell landing & balcony concrete tile floor
    "M_Pri_wall_wall_ceiling_01_opa",         # 8: Whitewashed concrete ceiling & stair soffit
    "M_Pri_crete_crete_stupeni_b_opa",        # 9: Clean precast concrete stair tread (`ступень ЛМ`)
    "M_Pri_wood_wood_white_painted_01_opa",   # 10: Weathered white wooden Soviet window & door frames
    "M_Pri_tile_tile_walls_white_01_opa",     # 11: Weathered off-white ceramic tile balcony screen (`экран балкона`)
    "M_Pri_crete_crete_beton_4_opa",          # 12: Weathered gray precast concrete balcony screen & window sill
    "M_Pri_crete_crete_walls_old_01_opa",     # 13: Mossy weathered concrete foundation plinth (`цоколь`)
    "M_Pri_mtl_mtl_rust_dark_opa",            # 14: Dark rusted steel handrails, balusters & roof antennas
    "M_Pri_roof_roof_smola_opa",              # 15: Bitumen tar flat roof (`рубероид / смола`)
    "M_Pri_crete_crete_beton_8_opa",          # 16: Molded concrete roof cornice & attic frieze (`карниз`)
]

PANEL_MATS = {0, 1}


class BoxBuilder:
    """Outward-normal-verified 3D architectural builder with exact planar & precast-panel UV projection."""

    def __init__(self):
        # Each entry: (verts_tuple, mat_idx, expected_normal_xyz, optional_uvs_list)
        self.faces = []

    def add_quad(self, p0, p1, p2, p3, mat_idx, exp_nrm, uvs=None):
        v0, v1, v2, v3 = Vector(p0), Vector(p1), Vector(p2), Vector(p3)
        cn = (v1 - v0).cross(v2 - v0)
        if cn.length_squared < 1e-10:
            return
        en = Vector(exp_nrm)
        pts = [tuple(p0), tuple(p1), tuple(p2), tuple(p3)]
        uv_out = list(uvs) if uvs is not None else None
        if cn.dot(en) < 0.0:
            pts.reverse()
            if uv_out is not None:
                uv_out.reverse()
        self.faces.append((pts, mat_idx, (float(en.x), float(en.y), float(en.z)), uv_out))

    def add_box(self, x0, x1, y0, y1, z0, z1, m_side, m_top=None, m_bot=None, m_front=None, m_back=None, panel_uv_x=False, panel_uv_y=False):
        if x1 - x0 < 0.008 or y1 - y0 < 0.008 or z1 - z0 < 0.008:
            return
        mt = m_side if m_top is None else m_top
        mb = m_side if m_bot is None else m_bot
        mf = m_side if m_front is None else m_front  # -Y face
        mk = m_side if m_back is None else m_back    # +Y face

        uv_p = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        uv_fy = uv_p if (panel_uv_x and mf in PANEL_MATS) else None
        uv_ky = uv_p if (panel_uv_x and mk in PANEL_MATS) else None
        uv_sx = uv_p if (panel_uv_y and m_side in PANEL_MATS) else None

        # Bottom (-Z), Top (+Z), Front (-Y), Back (+Y), Left (-X), Right (+X)
        self.add_quad((x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0), mb, (0.0, 0.0, -1.0))
        self.add_quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), mt, (0.0, 0.0, 1.0))
        self.add_quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), mf, (0.0, -1.0, 0.0), uvs=uv_fy)
        self.add_quad((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1), mk, (0.0, 1.0, 0.0), uvs=uv_ky)
        self.add_quad((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1), m_side, (-1.0, 0.0, 0.0), uvs=uv_sx)
        self.add_quad((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1), m_side, (1.0, 0.0, 0.0), uvs=uv_sx)

    def add_panel_uv_quad_x(self, xa, xb, y_plane, za, zb, ny_sign, mat_idx, bx0, bx1, fz0, fz1):
        """Adds an X-aligned facade sub-quad whose UV maps cleanly into `[0..1]x[0..1]` of the whole bay panel `[bx0..bx1]x[fz0..fz1]`!"""
        if xb - xa < 0.01 or zb - za < 0.01:
            return
        bw = max(0.2, bx1 - bx0)
        fh = max(0.2, fz1 - fz0)
        u0, u1 = (xa - bx0) / bw, (xb - bx0) / bw
        v0, v1 = (za - fz0) / fh, (zb - fz0) / fh
        if ny_sign < 0:
            self.add_quad(
                (xa, y_plane, za), (xb, y_plane, za), (xb, y_plane, zb), (xa, y_plane, zb),
                mat_idx, (0.0, -1.0, 0.0), uvs=[(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            )
        else:
            self.add_quad(
                (xb, y_plane, za), (xa, y_plane, za), (xa, y_plane, zb), (xb, y_plane, zb),
                mat_idx, (0.0, 1.0, 0.0), uvs=[(1.0 - u1, v0), (1.0 - u0, v0), (1.0 - u0, v1), (1.0 - u1, v1)]
            )

    def add_panel_uv_quad_y(self, x_plane, ya, yb, za, zb, nx_sign, mat_idx, by0, by1, fz0, fz1):
        """Adds a Y-aligned facade sub-quad mapped into `[0..1]x[0..1]` of `[by0..by1]x[fz0..fz1]`."""
        if yb - ya < 0.01 or zb - za < 0.01:
            return
        bw = max(0.2, by1 - by0)
        fh = max(0.2, fz1 - fz0)
        u0, u1 = (ya - by0) / bw, (yb - by0) / bw
        v0, v1 = (za - fz0) / fh, (zb - fz0) / fh
        if nx_sign < 0:
            self.add_quad(
                (x_plane, yb, za), (x_plane, ya, za), (x_plane, ya, zb), (x_plane, yb, zb),
                mat_idx, (-1.0, 0.0, 0.0), uvs=[(1.0 - u1, v0), (1.0 - u0, v0), (1.0 - u0, v1), (1.0 - u1, v1)]
            )
        else:
            self.add_quad(
                (x_plane, ya, za), (x_plane, yb, za), (x_plane, yb, zb), (x_plane, ya, zb),
                mat_idx, (1.0, 0.0, 0.0), uvs=[(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            )

    def add_stair_flight_y(self, x0, x1, y_start, y_end, z_start, z_end, rail_x_side=1, n_steps=9):
        """
        Authentic Soviet Precast Concrete Stair Flight (`марш ЛМ`):
          - Continuous sloped reinforced-concrete waist slab (`косоур`, thickness 18 cm) underneath!
          - Solid joined concrete treads & risers (`crete_stupeni_b`, ZERO floating gaps between steps!).
          - Steel handrail + vertical balusters (`перила`) along the inner stairwell shaft edge!
        """
        dy = (y_end - y_start) / float(n_steps)
        dz = (z_end - z_start) / float(n_steps)
        dir_y = 1.0 if dy >= 0 else -1.0
        waist_d = 0.18

        # 1) Continuous sloped concrete soffit (underside) & side stringer cheeks!
        p_s_top = (y_start, z_start)
        p_e_top = (y_end, z_end)
        p_s_bot = (y_start, z_start - waist_d)
        p_e_bot = (y_end, z_end - waist_d)

        # Underside whitewashed soffit normal points downward (-Z, -dir_y * dz)
        n_soffit = (0.0, float(dir_y * abs(dz)), -abs(dy))
        self.add_quad(
            (x0, p_s_bot[0], p_s_bot[1]), (x1, p_s_bot[0], p_s_bot[1]),
            (x1, p_e_bot[0], p_e_bot[1]), (x0, p_e_bot[0], p_e_bot[1]),
            8, n_soffit
        )
        # Left (-X) & Right (+X) concrete stringer waist cheeks
        self.add_quad(
            (x0, p_s_bot[0], p_s_bot[1]), (x0, p_e_bot[0], p_e_bot[1]),
            (x0, p_e_top[0], p_e_top[1]), (x0, p_s_top[0], p_s_top[1]),
            3, (-1.0, 0.0, 0.0)
        )
        self.add_quad(
            (x1, p_s_bot[0], p_s_bot[1]), (x1, p_s_top[0], p_s_top[1]),
            (x1, p_e_top[0], p_e_top[1]), (x1, p_e_bot[0], p_e_bot[1]),
            3, (1.0, 0.0, 0.0)
        )

        # 2) Solid joined precast steps sitting directly on the sloped waist slab!
        for s in range(n_steps):
            ya = y_start + s * dy
            yb = y_start + (s + 1) * dy
            ylo, yhi = min(ya, yb), max(ya, yb)
            z_riser_bot = z_start + s * dz - 0.02
            z_tread_top = z_start + (s + 1) * dz
            # Single clean step tread UV (`1` step = `[0..1] x [0..0.25]` of `crete_stupeni_b` so no dark multi-bars!)
            tread_uv = [(0.0, 0.02), (1.0, 0.02), (1.0, 0.24), (0.0, 0.24)]
            self.add_quad((x0, ylo, z_tread_top), (x1, ylo, z_tread_top), (x1, yhi, z_tread_top), (x0, yhi, z_tread_top), 9, (0.0, 0.0, 1.0), uvs=tread_uv)
            # Vertical riser facing `-dir_y` + side triangles covered by box sides
            y_riser = ya
            self.add_quad((x0, y_riser, z_riser_bot), (x1, y_riser, z_riser_bot), (x1, y_riser, z_tread_top), (x0, y_riser, z_tread_top), 3, (0.0, -dir_y, 0.0))
            self.add_quad((x0, ylo, z_riser_bot), (x0, yhi, z_riser_bot), (x0, yhi, z_tread_top), (x0, ylo, z_tread_top), 3, (-1.0, 0.0, 0.0))
            self.add_quad((x1, ylo, z_riser_bot), (x1, ylo, z_tread_top), (x1, yhi, z_tread_top), (x1, yhi, z_riser_bot), 3, (1.0, 0.0, 0.0))

        # 3) Inner steel balustrade posts & sloped continuous top handrail (`перила`, height 0.92 m)!
        rx = (x1 - 0.05) if rail_x_side > 0 else (x0 + 0.05)
        for s_p in (0, n_steps // 2, n_steps - 1):
            yp = y_start + (s_p + 0.5) * dy
            zp = z_start + (s_p + 1) * dz
            self.add_box(rx - 0.02, rx + 0.02, yp - 0.02, yp + 0.02, zp, zp + 0.92, 14)
        # Sloped top steel rail bar
        rz0, rz1 = z_start + 0.96, z_end + 0.96
        self.add_quad((rx - 0.03, y_start, rz0), (rx + 0.03, y_start, rz0), (rx + 0.03, y_end, rz1), (rx - 0.03, y_end, rz1), 14, (0.0, 0.0, 1.0))
        self.add_quad((rx - 0.03, y_start, rz0 - 0.04), (rx - 0.03, y_end, rz1 - 0.04), (rx + 0.03, y_end, rz1 - 0.04), (rx + 0.03, y_start, rz0 - 0.04), 14, (0.0, 0.0, -1.0))
        self.add_quad((rx - 0.03, y_start, rz0 - 0.04), (rx - 0.03, y_start, rz0), (rx - 0.03, y_end, rz1), (rx - 0.03, y_end, rz1 - 0.04), 14, (-1.0, 0.0, 0.0))
        self.add_quad((rx + 0.03, y_start, rz0 - 0.04), (rx + 0.03, y_end, rz1 - 0.04), (rx + 0.03, y_end, rz1), (rx + 0.03, y_start, rz0), 14, (1.0, 0.0, 0.0))

    def add_soviet_panel_wall_x(self, x0, x1, y0, y1, z0, z1, ox0, ox1, oz0, oz1, m_ext, m_int, ext_is_front=True, has_soviet_transom=True, has_sill=True):
        """
        Builds a thick exterior/interior X-wall (`[x0..x1] x [y0..y1] x [z0..z1]`) with opening `[ox0..ox1]x[oz0..oz1]`:
          - Outer precast panel face uses exact bay-aligned `[0..1]x[0..1]` panel UV so mortar joints frame the bay!
          - Deep concrete window/door reveal jambs + protruding concrete window sill (`отлив`)!
          - Authentic Soviet T-shaped wooden window frame (`верхняя форточка/фрамуга` + center mullion on upper transom,
            leaving the main lower opening wide open for drone/camera pass-through!).
        """
        y_ext = y0 if ext_is_front else y1
        y_int = y1 if ext_is_front else y0
        ny_ext = -1.0 if ext_is_front else 1.0
        ny_int = -ny_ext

        # 4 wall segments around opening: Left [x0..ox0], Right [ox1..x1], Bottom [z0..oz0], Top [oz1..z1]
        segs = []
        if ox0 > x0 + 0.02:
            segs.append((x0, ox0, z0, z1))
        if ox1 < x1 - 0.02:
            segs.append((ox1, x1, z0, z1))
        if oz0 > z0 + 0.02:
            segs.append((ox0, ox1, z0, oz0))
        if oz1 < z1 - 0.02:
            segs.append((ox0, ox1, oz1, z1))

        for sa_x, sb_x, sa_z, sb_z in segs:
            if m_ext in PANEL_MATS:
                # Outer face mapped to full bay panel `[x0..x1] x [z0..z1]`!
                self.add_panel_uv_quad_x(sa_x, sb_x, y_ext, sa_z, sb_z, ny_ext, m_ext, x0, x1, z0, z1)
                # Inner face & thickness caps
                self.add_quad((sa_x, y_int, sa_z), (sb_x, y_int, sa_z), (sb_x, y_int, sb_z), (sa_x, y_int, sb_z), m_int, (0.0, ny_int, 0.0))
                self.add_quad((sa_x, y0, sa_z), (sa_x, y1, sa_z), (sb_x, y1, sa_z), (sb_x, y0, sa_z), 3, (0.0, 0.0, -1.0))
                self.add_quad((sa_x, y0, sb_z), (sb_x, y0, sb_z), (sb_x, y1, sb_z), (sa_x, y1, sb_z), 3, (0.0, 0.0, 1.0))
                self.add_quad((sa_x, y1, sa_z), (sa_x, y0, sa_z), (sa_x, y0, sb_z), (sa_x, y1, sb_z), 3, (-1.0, 0.0, 0.0))
                self.add_quad((sb_x, y0, sa_z), (sb_x, y1, sa_z), (sb_x, y1, sb_z), (sb_x, y0, sb_z), 3, (1.0, 0.0, 0.0))
            else:
                mf = m_ext if ext_is_front else m_int
                mk = m_int if ext_is_front else m_ext
                self.add_box(sa_x, sb_x, y0, y1, sa_z, sb_z, m_ext, m_front=mf, m_back=mk)

        # Deep recessed concrete reveal lining + weathered wooden Soviet frame (`переплёт`) recessed 14 cm inside!
        ry0 = (y0 + 0.12) if ext_is_front else (y1 - 0.22)
        ry1 = (y0 + 0.22) if ext_is_front else (y1 - 0.12)
        j = 0.065
        self.add_box(ox0, ox0 + j, ry0, ry1, oz0, oz1, 10)
        self.add_box(ox1 - j, ox1, ry0, ry1, oz0, oz1, 10)
        self.add_box(ox0, ox1, ry0, ry1, oz1 - j, oz1, 10)
        if oz0 > z0 + 0.18:
            self.add_box(ox0, ox1, ry0, ry1, oz0, oz0 + j, 10)
            if has_sill:
                sy0 = (y0 - 0.09) if ext_is_front else (y1 - 0.02)
                sy1 = (y0 + 0.02) if ext_is_front else (y1 + 0.09)
                self.add_box(ox0 - 0.08, ox1 + 0.08, sy0, sy1, oz0 - 0.05, oz0 + 0.02, 12)
        # Soviet upper transom (`фрамуга` bar 38 cm below top of window + upper fortocka divider)
        if has_soviet_transom and (oz1 - oz0) >= 1.35:
            zt_bar = oz1 - 0.40
            x_mid = 0.5 * (ox0 + ox1)
            self.add_box(ox0 + j, ox1 - j, ry0 + 0.01, ry1 - 0.01, zt_bar - 0.03, zt_bar + 0.03, 10)
            self.add_box(x_mid - 0.03, x_mid + 0.03, ry0 + 0.01, ry1 - 0.01, zt_bar + 0.03, oz1 - j, 10)

    def add_wall_x_with_opening(self, x0, x1, y0, y1, z0, z1, ox0, ox1, oz0, oz1, m_front, m_back, m_frame=10):
        """Interior doorway/partition wall along X."""
        self.add_soviet_panel_wall_x(
            x0, x1, y0, y1, z0, z1, ox0, ox1, oz0, oz1,
            m_front, m_back, ext_is_front=True, has_soviet_transom=False, has_sill=False
        )

    def add_wall_y_with_opening(self, x0, x1, y0, y1, z0, z1, oy0, oy1, oz0, oz1, m_neg_x, m_pos_x=None, ext_neg_x=True, has_transom=False):
        """Wall running along Y (`[x0..x1] x [y0..y1] x [z0..z1]`) with opening `[oy0..oy1] x [oz0..oz1]`."""
        mp = m_neg_x if m_pos_x is None else m_pos_x
        m_ext = m_neg_x if ext_neg_x else mp
        m_int = mp if ext_neg_x else m_neg_x
        x_ext = x0 if ext_neg_x else x1
        x_int = x1 if ext_neg_x else x0
        nx_ext = -1.0 if ext_neg_x else 1.0
        nx_int = -nx_ext

        segs = []
        if oy0 > y0 + 0.02:
            segs.append((y0, oy0, z0, z1))
        if oy1 < y1 - 0.02:
            segs.append((oy1, y1, z0, z1))
        if oz0 > z0 + 0.02:
            segs.append((oy0, oy1, z0, oz0))
        if oz1 < z1 - 0.02:
            segs.append((oy0, oy1, oz1, z1))

        for sa_y, sb_y, sa_z, sb_z in segs:
            if m_ext in PANEL_MATS:
                self.add_panel_uv_quad_y(x_ext, sa_y, sb_y, sa_z, sb_z, nx_ext, m_ext, y0, y1, z0, z1)
                self.add_quad((x_int, sa_y, sa_z), (x_int, sb_y, sa_z), (x_int, sb_y, sb_z), (x_int, sa_y, sb_z), m_int, (nx_int, 0.0, 0.0))
                self.add_quad((x0, sa_y, sa_z), (x0, sb_y, sa_z), (x1, sb_y, sa_z), (x1, sa_y, sa_z), 3, (0.0, 0.0, -1.0))
                self.add_quad((x0, sa_y, sb_z), (x1, sa_y, sb_z), (x1, sb_y, sb_z), (x0, sb_y, sb_z), 3, (0.0, 0.0, 1.0))
                self.add_quad((x0, sa_y, sa_z), (x1, sa_y, sa_z), (x1, sa_y, sb_z), (x0, sa_y, sb_z), 3, (0.0, -1.0, 0.0))
                self.add_quad((x1, sb_y, sa_z), (x0, sb_y, sa_z), (x0, sb_y, sb_z), (x1, sb_y, sb_z), 3, (0.0, 1.0, 0.0))
            else:
                self.add_box(x0, x1, sa_y, sb_y, sa_z, sb_z, m_neg_x)

        j = 0.06
        self.add_box(x0 + 0.04, x1 - 0.04, oy0, oy0 + j, oz0, oz1, 10)
        self.add_box(x0 + 0.04, x1 - 0.04, oy1 - j, oy1, oz0, oz1, 10)
        self.add_box(x0 + 0.04, x1 - 0.04, oy0, oy1, oz1 - j, oz1, 10)
        if oz0 > z0 + 0.18:
            self.add_box(x0 - 0.05, x1 + 0.05, oy0 - 0.05, oy1 + 0.05, oz0 - 0.04, oz0 + 0.02, 12)
        if has_transom and (oz1 - oz0) >= 1.35:
            zt = oz1 - 0.38
            self.add_box(x0 + 0.05, x1 - 0.05, oy0 + j, oy1 - j, zt - 0.03, zt + 0.03, 10)

    def add_balcony(self, xc, y_wall, outward_sign, z_fl, width=3.40, depth=1.35, screen_mat=11):
        """
        Authentic Soviet Pripyat Precast Concrete Balcony / Loggia (`плита + бетонный/кафельный экран + стальной поручень`):
        Weathered off-white ceramic tile (`11`) or precast gray concrete (`12`) — ZERO bright Lego primary colors!
        """
        x0, x1 = xc - width * 0.5, xc + width * 0.5
        if outward_sign < 0:
            ya, yb = y_wall - depth, y_wall
            yp0, yp1 = ya, ya + 0.09
        else:
            ya, yb = y_wall, y_wall + depth
            yp0, yp1 = yb - 0.09, yb
        # Cantilevered concrete floor slab (`16 cm` thick, whitewashed underside)
        self.add_box(x0, x1, ya, yb, z_fl - 0.16, z_fl + 0.02, 3, m_top=7, m_bot=8)
        # Precast balcony parapet screen suspended 8 cm above slab on steel posts (authentic Soviet drainage gap!)
        for px in (x0 + 0.08, xc, x1 - 0.08):
            self.add_box(px - 0.025, px + 0.025, yp0 + 0.01, yp1 - 0.01, z_fl + 0.02, z_fl + 1.06, 14)
        self.add_box(x0, x1, yp0, yp1, z_fl + 0.10, z_fl + 0.96, screen_mat)
        self.add_box(x0, x0 + 0.09, ya, yb, z_fl + 0.10, z_fl + 0.96, screen_mat)
        self.add_box(x1 - 0.09, x1, ya, yb, z_fl + 0.10, z_fl + 0.96, screen_mat)
        # Weathered dark rusted steel handrail at 1.05 m
        self.add_box(x0 - 0.02, x1 + 0.02, yp0 - 0.02, yp1 + 0.02, z_fl + 1.02, z_fl + 1.08, 14)
        self.add_box(x0 - 0.02, x0 + 0.09, ya, yb, z_fl + 1.02, z_fl + 1.08, 14)
        self.add_box(x1 - 0.09, x1 + 0.02, ya, yb, z_fl + 1.02, z_fl + 1.08, 14)

    def export_centered_fbx(self, name, bpy_mats, fixed_pivot=None):
        if not self.faces:
            return None
        bm = bmesh.new()
        used_map = {}
        local_mats = []
        uv_lay = bm.loops.layers.uv.new("UVMap")

        all_pts = np.array([pt for pts, _, _, _ in self.faces for pt in pts], dtype=np.float64)
        if fixed_pivot is not None:
            ctr = np.array(fixed_pivot, dtype=np.float64)
        else:
            ctr = 0.5 * (all_pts.min(axis=0) + all_pts.max(axis=0))

        for pts, mi, exp_nrm, custom_uvs in self.faces:
            if mi not in used_map:
                used_map[mi] = len(local_mats)
                local_mats.append(mi)
            lmi = used_map[mi]
            bvs = [bm.verts.new((vx - ctr[0], vy - ctr[1], vz - ctr[2])) for vx, vy, vz in pts]
            try:
                f = bm.faces.new(bvs)
                f.material_index = lmi
            except ValueError:
                continue

            if custom_uvs is not None:
                for loop, uv_pt in zip(f.loops, custom_uvs):
                    loop[uv_lay].uv = uv_pt
            else:
                # True 3D box UV using the verified analytical outward normal (NEVER uninitialized `f.normal`!)
                ax, ay, az = abs(exp_nrm[0]), abs(exp_nrm[1]), abs(exp_nrm[2])
                sc_uv = 2.6 if mi not in (2, 11) else 1.8
                for loop, (ox, oy, oz) in zip(f.loops, pts):
                    if az >= ax and az >= ay:
                        u, v = ox / sc_uv, oy / sc_uv
                    elif ax >= ay:
                        u, v = oy / sc_uv, oz / sc_uv
                    else:
                        u, v = ox / sc_uv, oz / sc_uv
                    loop[uv_lay].uv = (u, v)

        # Update normals WITHOUT `recalc_face_normals` (which flips unwelded disconnected box faces!)
        bm.normal_update()
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()

        mnames = []
        for g_mi in local_mats:
            me.materials.append(bpy_mats[g_mi])
            mnames.append(MAT_NAMES[g_mi])

        ob = bpy.data.objects.new(name, me)
        bpy.context.collection.objects.link(ob)
        bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        out_fbx = os.path.join(OUT_DIR, f"{name}.fbx")
        bpy.ops.export_scene.fbx(
            filepath=out_fbx,
            use_selection=True,
            apply_scale_options="FBX_SCALE_ALL",
            axis_forward="-Z",
            axis_up="Y",
            use_mesh_modifiers=False,
            mesh_smooth_type="OFF",
            path_mode="STRIP",
        )
        fcnt = len(me.polygons)
        bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.meshes.remove(me)
        return {
            "name": name,
            "fbx": out_fbx.replace("\\", "/"),
            "local_offset_m": [round(float(ctr[0]), 4), round(float(ctr[1]), 4), round(float(ctr[2]), 4)],
            "materials": mnames,
            "faces": fcnt,
        }


def _build_slab_archetype(arch_key, total_len, width, n_floors, fac_mat, accent_mat, bpy_mats):
    FH = 3.20
    half_L = total_len * 0.5
    half_W = width * 0.5
    roof_z = n_floors * FH
    attic_h = 0.95 if n_floors >= 9 else 0.48
    top_deck_z = roof_z + attic_h

    t1_end = max(1, n_floors // 3)
    t2_end = max(t1_end + 1, (2 * n_floors) // 3)

    wings_manifest = {}
    for w_num in (1, 2):
        wx0 = -half_L if w_num == 1 else 0.0
        wx1 = 0.0 if w_num == 1 else half_L
        w_len = wx1 - wx0
        n_bays = max(4, int(round(w_len / 5.4)))
        bay_w = w_len / float(n_bays)
        stair_bay = n_bays // 2

        apt_builders = {(side, t_i): BoxBuilder() for side in ("Front", "Back") for t_i in range(3)}
        core_builders = [BoxBuilder() for _ in range(3)]
        roof_builder = BoxBuilder()

        sx_a = wx0 + stair_bay * bay_w + 0.24
        sx_b = wx0 + (stair_bay + 1) * bay_w - 0.24

        # Weathered concrete foundation plinth (`цоколь`, -0.65m .. +0.18m) around wing perimeter!
        cb0 = core_builders[0]
        cb0.add_box(wx0 - 0.06, sx_a - 0.35, -half_W - 0.06, -half_W + 0.32, -0.65, 0.18, 13)
        cb0.add_box(sx_b + 0.35, wx1 + 0.06, -half_W - 0.06, -half_W + 0.32, -0.65, 0.18, 13)
        cb0.add_box(wx0 - 0.06, wx1 + 0.06, half_W - 0.32, half_W + 0.06, -0.65, 0.18, 13)

        for fl in range(n_floors):
            z0 = fl * FH
            z1 = (fl + 1) * FH
            t_idx = 0 if fl < t1_end else (1 if fl < t2_end else 2)
            cb = core_builders[t_idx]

            # 1) Walkable Floor Slab (`parquet` in rooms, `tile` on stairwell landing, `whitewash` ceiling below)
            slab_bot = z0 - 0.20 if fl > 0 else -0.65
            if sx_a > wx0 + 0.05:
                cb.add_box(wx0, sx_a, -half_W + 0.04, half_W - 0.04, slab_bot, z0, 3, m_top=6, m_bot=8)
            if sx_b < wx1 - 0.05:
                cb.add_box(sx_b, wx1, -half_W + 0.04, half_W - 0.04, slab_bot, z0, 3, m_top=6, m_bot=8)

            if fl == 0:
                cb.add_box(sx_a, sx_b, -half_W + 0.04, half_W - 0.04, slab_bot, z0, 3, m_top=7, m_bot=8)
                # Authentic Soviet Entrance Porch (`крыльцо со ступенями, боковыми стенками и козырьком`)!
                cb.add_box(sx_a - 0.45, sx_b + 0.45, -half_W - 1.90, -half_W + 0.05, -0.65, 0.02, 13, m_top=7)
                cb.add_box(sx_a - 0.45, sx_a - 0.20, -half_W - 1.85, -half_W + 0.05, 0.02, 2.72, 3)
                cb.add_box(sx_b + 0.20, sx_b + 0.45, -half_W - 1.85, -half_W + 0.05, 0.02, 2.72, 3)
                cb.add_box(sx_a - 0.60, sx_b + 0.60, -half_W - 2.10, -half_W + 0.12, 2.72, 2.96, 16, m_top=15, m_bot=8)
            else:
                cb.add_box(sx_a, sx_b, -half_W + 0.04, -half_W + 2.45, slab_bot, z0, 3, m_top=7, m_bot=8)

            # 2) Precast Concrete Dog-Leg Staircase (`марши ЛМ` with solid sloped soffit & steel handrails!)
            mid_x = 0.5 * (sx_a + sx_b)
            y_land_f = -half_W + 2.45
            y_land_b = half_W - 2.25
            cb.add_box(sx_a, sx_b, y_land_b, half_W - 0.30, z0 + FH * 0.5 - 0.20, z0 + FH * 0.5, 3, m_top=7, m_bot=8)
            cb.add_stair_flight_y(sx_a + 0.06, mid_x - 0.08, y_land_f, y_land_b, z0, z0 + FH * 0.5, rail_x_side=+1, n_steps=9)
            z_top_st = top_deck_z if (fl == n_floors - 1) else z1
            cb.add_stair_flight_y(mid_x + 0.08, sx_b - 0.06, y_land_b, y_land_f, z0 + FH * 0.5, z_top_st, rail_x_side=-1, n_steps=9)

            # Stairwell plastered side walls (`stucco_05`) with wide apartment landing doorways!
            cb.add_wall_y_with_opening(sx_a - 0.24, sx_a, -half_W + 0.30, half_W - 0.30, z0, z1, -half_W + 0.50, -half_W + 2.10, z0, z0 + 2.38, 4, 5, ext_neg_x=False)
            cb.add_wall_y_with_opening(sx_b, sx_b + 0.24, -half_W + 0.30, half_W - 0.30, z0, z1, -half_W + 0.50, -half_W + 2.10, z0, z0 + 2.38, 5, 4, ext_neg_x=False)

            # 3) Gable End Wall (authentic precast panels with vertical seam!) + 50/50 Structural Seam Wall
            if w_num == 1:
                for gy0, gy1 in [(-half_W, -half_W / 3.0), (-half_W / 3.0, half_W / 3.0), (half_W / 3.0, half_W)]:
                    if abs(0.5 * (gy0 + gy1)) < 0.5:
                        cb.add_wall_y_with_opening(wx0, wx0 + 0.34, gy0, gy1, z0, z1, -0.85, 0.85, z0 + 0.90, z0 + 2.38, accent_mat, 4, ext_neg_x=True, has_transom=True)
                    else:
                        cb.add_box(wx0, wx0 + 0.34, gy0, gy1, z0, z1, accent_mat, panel_uv_y=True)
                cb.add_wall_y_with_opening(-0.18, 0.0, -half_W + 0.30, half_W - 0.30, z0, z1, -0.80, 0.80, z0, z0 + 2.38, 4, 3, ext_neg_x=False)
            else:
                cb.add_wall_y_with_opening(0.0, 0.18, -half_W + 0.30, half_W - 0.30, z0, z1, -0.80, 0.80, z0, z0 + 2.38, 3, 4, ext_neg_x=False)
                for gy0, gy1 in [(-half_W, -half_W / 3.0), (-half_W / 3.0, half_W / 3.0), (half_W / 3.0, half_W)]:
                    if abs(0.5 * (gy0 + gy1)) < 0.5:
                        cb.add_wall_y_with_opening(wx1 - 0.34, wx1, gy0, gy1, z0, z1, -0.85, 0.85, z0 + 0.90, z0 + 2.38, 4, accent_mat, ext_neg_x=False, has_transom=True)
                    else:
                        cb.add_box(wx1 - 0.34, wx1, gy0, gy1, z0, z1, accent_mat, panel_uv_y=True)

            # 4) Interior Hallway & Apartment Rooms + Authentic Soviet Pripyat Facade Panels & Vertical Balcony Stacks!
            for b_i in range(n_bays):
                bx0 = wx0 + b_i * bay_w
                bx1 = bx0 + bay_w
                bxc = 0.5 * (bx0 + bx1)

                if b_i == stair_bay:
                    fb_f = apt_builders[("Front", t_idx)]
                    fb_k = apt_builders[("Back", t_idx)]
                    if fl == 0:
                        fb_f.add_soviet_panel_wall_x(bx0, bx1, -half_W, -half_W + 0.34, z0, z1, bxc - 0.95, bxc + 0.95, z0, z0 + 2.45, 3, 5, ext_is_front=True, has_soviet_transom=False, has_sill=False)
                    else:
                        # Stairwell landing window shifted to half-landing height (`z0 + 0.65 .. z0 + 2.25`) just like real Soviet panelkas!
                        fb_f.add_soviet_panel_wall_x(bx0, bx1, -half_W, -half_W + 0.34, z0, z1, bxc - 0.88, bxc + 0.88, z0 + 0.82, z0 + 2.38, fac_mat, 5, ext_is_front=True, has_soviet_transom=True)
                    fb_k.add_soviet_panel_wall_x(bx0, bx1, half_W - 0.34, half_W, z0, z1, bxc - 0.88, bxc + 0.88, z0 + 0.95, z0 + 2.42, fac_mat, 5, ext_is_front=False, has_soviet_transom=True)
                    continue

                # Hallway spine walls (`Y = -1.18` and `Y = +1.18`)
                cb.add_wall_x_with_opening(bx0, bx1, -1.26, -1.08, z0, z1, bxc - 0.72, bxc + 0.72, z0, z0 + 2.35, 4, 5)
                cb.add_wall_x_with_opening(bx0, bx1, 1.08, 1.26, z0, z1, bxc - 0.72, bxc + 0.72, z0, z0 + 2.35, 5, 4)

                # Cross-wall between apartment rooms
                if b_i < n_bays - 1 and (b_i + 1) != stair_bay:
                    apt_builders[("Front", t_idx)].add_wall_y_with_opening(bx1 - 0.10, bx1 + 0.10, -half_W + 0.34, -1.26, z0, z1, -half_W + 1.85, -half_W + 3.25, z0, z0 + 2.32, 4, 4, ext_neg_x=False)
                    apt_builders[("Back", t_idx)].add_wall_y_with_opening(bx1 - 0.10, bx1 + 0.10, 1.26, half_W - 0.34, z0, z1, 1.85, 3.25, z0, z0 + 2.32, 4, 4, ext_neg_x=False)

                # Clean VERTICAL BALCONY COLUMNS (`стояки балконов`, NOT chaotic checkerboard!):
                has_bal_f = (fl >= 1) and (b_i % 2 == 1)
                has_bal_b = (fl >= 1) and ((b_i % 2 == 0) and b_i not in (0, n_bays - 1))
                bal_scr_mat = 11 if (n_floors >= 9) else 12  # Off-white ceramic tile on 9-story, gray concrete on 5-story!

                fb_front = apt_builders[("Front", t_idx)]
                if has_bal_f:
                    fb_front.add_soviet_panel_wall_x(bx0, bx1, -half_W, -half_W + 0.34, z0, z1, bxc - 0.72, bxc + 0.72, z0 + 0.04, z0 + 2.38, fac_mat, 4, ext_is_front=True, has_soviet_transom=True, has_sill=False)
                    fb_front.add_balcony(bxc, -half_W, -1, z0, width=min(3.55, bay_w - 0.60), depth=1.38, screen_mat=bal_scr_mat)
                else:
                    fb_front.add_soviet_panel_wall_x(bx0, bx1, -half_W, -half_W + 0.34, z0, z1, bxc - 0.98, bxc + 0.98, z0 + 0.88, z0 + 2.38, fac_mat, 4, ext_is_front=True, has_soviet_transom=True, has_sill=True)

                fb_back = apt_builders[("Back", t_idx)]
                if has_bal_b:
                    fb_back.add_soviet_panel_wall_x(bx0, bx1, half_W - 0.34, half_W, z0, z1, bxc - 0.72, bxc + 0.72, z0 + 0.04, z0 + 2.38, fac_mat, 4, ext_is_front=False, has_soviet_transom=True, has_sill=False)
                    fb_back.add_balcony(bxc, half_W, +1, z0, width=min(3.55, bay_w - 0.60), depth=1.38, screen_mat=bal_scr_mat)
                else:
                    fb_back.add_soviet_panel_wall_x(bx0, bx1, half_W - 0.34, half_W, z0, z1, bxc - 0.98, bxc + 0.98, z0 + 0.88, z0 + 2.38, fac_mat, 4, ext_is_front=False, has_soviet_transom=True, has_sill=True)

        # 5) Authentic Soviet Technical Attic Frieze (`техэтаж` + overhanging concrete cornice) + SOLID Walkable Tar Roof!
        # Ceiling over top floor (`roof_z - 0.20 .. roof_z`) + solid tar roof deck (`top_deck_z - 0.24 .. top_deck_z`)!
        y_open_0 = -half_W + 2.45
        y_open_1 = half_W - 0.30
        for z_sl, mt_sl in [(roof_z, 3), (top_deck_z, 15)]:
            if sx_a > wx0 + 0.05:
                roof_builder.add_box(wx0, sx_a, -half_W, half_W, z_sl - 0.22, z_sl, 3, m_top=mt_sl, m_bot=8)
            if sx_b < wx1 - 0.05:
                roof_builder.add_box(sx_b, wx1, -half_W, half_W, z_sl - 0.22, z_sl, 3, m_top=mt_sl, m_bot=8)
            roof_builder.add_box(sx_a, sx_b, -half_W, y_open_0, z_sl - 0.22, z_sl, 3, m_top=(7 if z_sl == top_deck_z else 3), m_bot=8)
            roof_builder.add_box(sx_a, sx_b, y_open_1, half_W, z_sl - 0.22, z_sl, 3, m_top=mt_sl, m_bot=8)

        # Technical attic perimeter walls (`roof_z .. top_deck_z`) with small attic vent apertures + wide roof cornice!
        for b_i in range(n_bays):
            bx0 = wx0 + b_i * bay_w
            bx1 = bx0 + bay_w
            bxc = 0.5 * (bx0 + bx1)
            if n_floors >= 9:
                roof_builder.add_soviet_panel_wall_x(bx0, bx1, -half_W, -half_W + 0.34, roof_z, top_deck_z, bxc - 0.32, bxc + 0.32, roof_z + 0.24, roof_z + 0.68, fac_mat, 3, ext_is_front=True, has_soviet_transom=False, has_sill=False)
                roof_builder.add_soviet_panel_wall_x(bx0, bx1, half_W - 0.34, half_W, roof_z, top_deck_z, bxc - 0.32, bxc + 0.32, roof_z + 0.24, roof_z + 0.68, fac_mat, 3, ext_is_front=False, has_soviet_transom=False, has_sill=False)
            else:
                roof_builder.add_box(bx0, bx1, -half_W, -half_W + 0.34, roof_z, top_deck_z, fac_mat)
                roof_builder.add_box(bx0, bx1, half_W - 0.34, half_W, roof_z, top_deck_z, fac_mat)

        if w_num == 1:
            roof_builder.add_box(wx0, wx0 + 0.34, -half_W, half_W, roof_z, top_deck_z, accent_mat)
        else:
            roof_builder.add_box(wx1 - 0.34, wx1, -half_W, half_W, roof_z, top_deck_z, accent_mat)

        # Overhanging concrete roof cornice (`карниз 32 см`) + 0.62m concrete roof parapet coping!
        c_out = 0.32
        wx_l = (wx0 - c_out) if w_num == 1 else wx0
        wx_r = (wx1 + c_out) if w_num == 2 else wx1
        roof_builder.add_box(wx_l, wx_r, -half_W - c_out, -half_W + 0.34, top_deck_z - 0.16, top_deck_z + 0.14, 16, m_top=3)
        roof_builder.add_box(wx_l, wx_r, half_W - 0.34, half_W + c_out, top_deck_z - 0.16, top_deck_z + 0.14, 16, m_top=3)
        roof_builder.add_box(wx0, wx1, -half_W, -half_W + 0.28, top_deck_z + 0.14, top_deck_z + 0.68, 3, m_top=12)
        roof_builder.add_box(wx0, wx1, half_W - 0.28, half_W, top_deck_z + 0.14, top_deck_z + 0.68, 3, m_top=12)
        if w_num == 1:
            roof_builder.add_box(wx0 - c_out, wx0 + 0.34, -half_W - c_out, half_W + c_out, top_deck_z - 0.16, top_deck_z + 0.14, 16, m_top=3)
            roof_builder.add_box(wx0, wx0 + 0.28, -half_W, half_W, top_deck_z + 0.14, top_deck_z + 0.68, 3, m_top=12)
        else:
            roof_builder.add_box(wx1 - 0.34, wx1 + c_out, -half_W - c_out, half_W + c_out, top_deck_z - 0.16, top_deck_z + 0.14, 16, m_top=3)
            roof_builder.add_box(wx1 - 0.28, wx1, -half_W, half_W, top_deck_z + 0.14, top_deck_z + 0.68, 3, m_top=12)

        # Solid Concrete Stairwell Exit Penthouse (`будка выхода на крышу` — thick concrete walls, overhanging tar slab, open door!)
        ph_z1 = top_deck_z + 2.65
        roof_builder.add_box(sx_a - 0.32, sx_a, -half_W + 0.70, y_open_1 + 0.32, roof_z, ph_z1, 3)
        roof_builder.add_box(sx_b, sx_b + 0.32, -half_W + 0.70, y_open_1 + 0.32, roof_z, ph_z1, 3)
        roof_builder.add_box(sx_a - 0.32, sx_b + 0.32, y_open_1, y_open_1 + 0.32, roof_z, ph_z1, 3)
        roof_builder.add_soviet_panel_wall_x(
            sx_a - 0.32, sx_b + 0.32, -half_W + 0.70, -half_W + 1.02, top_deck_z, ph_z1,
            0.5 * (sx_a + sx_b) - 0.78, 0.5 * (sx_a + sx_b) + 0.78, top_deck_z, top_deck_z + 2.22,
            3, 5, ext_is_front=True, has_soviet_transom=False, has_sill=False,
        )
        roof_builder.add_box(sx_a - 0.52, sx_b + 0.52, -half_W + 0.48, y_open_1 + 0.52, ph_z1, ph_z1 + 0.24, 16, m_top=15, m_bot=8)

        # Concrete rooftop ventilation chimneys (`вентшахты`) + TV antenna mast!
        for vx_off in (-bay_w * 1.4, bay_w * 1.4):
            vcx = 0.5 * (wx0 + wx1) + vx_off
            if wx0 + 1.8 < vcx < wx1 - 1.8 and not (sx_a - 1.2 < vcx < sx_b + 1.2):
                roof_builder.add_box(vcx - 0.85, vcx + 0.85, -0.55, 0.55, top_deck_z, top_deck_z + 1.25, 3, m_top=12)
                roof_builder.add_box(vcx - 1.02, vcx + 1.02, -0.68, 0.68, top_deck_z + 1.25, top_deck_z + 1.38, 16, m_top=15)
        ax_m = 0.5 * (wx0 + wx1) + (3.2 if w_num == 1 else -3.2)
        roof_builder.add_box(ax_m - 0.06, ax_m + 0.06, -0.06, 0.06, top_deck_z, top_deck_z + 3.4, 14)
        roof_builder.add_box(ax_m - 0.90, ax_m + 0.90, -0.03, 0.03, top_deck_z + 2.95, top_deck_z + 3.02, 14)

        fac_list = []
        for b_idx, ((side, t_i), bld) in enumerate(apt_builders.items()):
            cname = f"{arch_key}_W{w_num}_Apt_{side}_T{t_i+1}"
            inf = bld.export_centered_fbx(cname, bpy_mats)
            if inf:
                inf.update({"wing": w_num, "floor": t_i + 1, "bay": b_idx, "tier": "facade"})
                fac_list.append(inf)

        core_list = []
        for t_i, cb in enumerate(core_builders):
            cname = f"{arch_key}_W{w_num}_Core_T{t_i+1}"
            inf = cb.export_centered_fbx(cname, bpy_mats)
            if inf:
                inf.update({"wing": w_num, "floor": t_i + 1, "quadrant": t_i, "tier": "core"})
                core_list.append(inf)

        r_inf = roof_builder.export_centered_fbx(f"{arch_key}_W{w_num}_RoofExit", bpy_mats)
        if r_inf:
            r_inf.update({"wing": w_num, "floor": 4, "quadrant": 0, "tier": "roof_piece"})
            core_list.append(r_inf)

        wings_manifest[str(w_num)] = {
            "wing_local_center_m": [round(0.5 * (wx0 + wx1), 3), 0.0, 0.0],
            "facade_chunks": fac_list,
            "core_chunks": core_list,
        }

    return {
        "archetype": arch_key,
        "num_wings": 2,
        "base_L_m": total_len,
        "base_W_m": width,
        "height_m": top_deck_z,
        "n_floors": n_floors,
        "wings": wings_manifest,
    }


def _build_tower16_archetype(arch_key, side_len, n_floors, bpy_mats):
    FH = 3.10
    H = side_len * 0.5
    roof_z = n_floors * FH
    top_deck_z = roof_z + 1.05

    apt_b = {(d, h_i): BoxBuilder() for d in ("N", "S", "E", "W") for h_i in (0, 1)}
    core_b = [BoxBuilder() for _ in range(4)]
    roof_b = BoxBuilder()

    sx0, sx1 = -2.35, 2.35
    sy0, sy1 = -2.20, 3.60

    core_b[0].add_box(-H - 0.06, H + 0.06, -H - 0.06, H + 0.06, -0.65, 0.18, 13)

    for fl in range(n_floors):
        z0 = fl * FH
        z1 = (fl + 1) * FH
        ct = core_b[fl // 4]
        ht = 0 if fl < 8 else 1

        slab_bot = z0 - 0.20 if fl > 0 else -0.65
        if fl == 0:
            ct.add_box(-H + 0.04, H - 0.04, -H + 0.04, H - 0.04, slab_bot, z0, 3, m_top=6, m_bot=8)
            ct.add_box(-2.9, 2.9, -H - 2.0, -H + 0.05, -0.65, 0.02, 13, m_top=7)
            ct.add_box(-3.1, 3.1, -H - 2.15, -H + 0.12, 2.72, 2.98, 16, m_top=15, m_bot=8)
        else:
            ct.add_box(-H + 0.04, sx0, -H + 0.04, H - 0.04, slab_bot, z0, 3, m_top=6, m_bot=8)
            ct.add_box(sx1, H - 0.04, -H + 0.04, H - 0.04, slab_bot, z0, 3, m_top=6, m_bot=8)
            ct.add_box(sx0, sx1, -H + 0.04, sy0, slab_bot, z0, 3, m_top=7, m_bot=8)
            ct.add_box(sx0, sx1, sy1, H - 0.04, slab_bot, z0, 3, m_top=6, m_bot=8)

        y_mid_l = sy1 - 1.80
        ct.add_box(sx0, sx1, y_mid_l, sy1, z0 + FH * 0.5 - 0.20, z0 + FH * 0.5, 3, m_top=7, m_bot=8)
        ct.add_stair_flight_y(sx0 + 0.08, -0.08, sy0, y_mid_l, z0, z0 + FH * 0.5, rail_x_side=+1, n_steps=9)
        z_top_t = top_deck_z if (fl == n_floors - 1) else z1
        ct.add_stair_flight_y(0.08, sx1 - 0.08, y_mid_l, sy0, z0 + FH * 0.5, z_top_t, rail_x_side=-1, n_steps=9)

        ct.add_box(sx0 - 0.22, sx0, sy0, sy1, z0, z1, 5)
        ct.add_box(sx1, sx1 + 0.22, sy0, sy1, z0, z1, 5)
        ct.add_box(sx0 - 0.22, sx1 + 0.22, sy1, sy1 + 0.22, z0, z1, 5)

        ct.add_wall_y_with_opening(-4.50, -4.30, -H + 0.34, H - 0.34, z0, z1, -3.6, -1.9, z0, z0 + 2.35, 4, 5, ext_neg_x=False)
        ct.add_wall_y_with_opening(4.30, 4.50, -H + 0.34, H - 0.34, z0, z1, -3.6, -1.9, z0, z0 + 2.35, 5, 4, ext_neg_x=False)
        ct.add_wall_x_with_opening(-4.30, 4.30, 4.80, 5.00, z0, z1, -0.9, 0.9, z0, z0 + 2.35, 5, 4)
        ct.add_wall_x_with_opening(-H + 0.34, -4.50, -0.10, 0.10, z0, z1, -9.6, -8.0, z0, z0 + 2.35, 4, 4)
        ct.add_wall_x_with_opening(4.50, H - 0.34, -0.10, 0.10, z0, z1, 8.0, 9.6, z0, z0 + 2.35, 4, 4)

        fs = apt_b[("S", ht)]
        fn = apt_b[("N", ht)]
        for bx0, bx1 in [(-H, -4.4), (-4.4, 4.4), (4.4, H)]:
            bxc = 0.5 * (bx0 + bx1)
            if fl == 0 and abs(bxc) < 1.0:
                fs.add_soviet_panel_wall_x(bx0, bx1, -H, -H + 0.34, z0, z1, -1.15, 1.15, z0, z0 + 2.48, 3, 5, ext_is_front=True, has_soviet_transom=False, has_sill=False)
            elif fl >= 1 and abs(bxc) > 2.0:
                fs.add_soviet_panel_wall_x(bx0, bx1, -H, -H + 0.34, z0, z1, bxc - 0.72, bxc + 0.72, z0 + 0.04, z0 + 2.38, 1, 4, ext_is_front=True, has_soviet_transom=True, has_sill=False)
                fs.add_balcony(bxc, -H, -1, z0, width=3.8, depth=1.42, screen_mat=11)
            else:
                fs.add_soviet_panel_wall_x(bx0, bx1, -H, -H + 0.34, z0, z1, bxc - 1.05, bxc + 1.05, z0 + 0.88, z0 + 2.38, 0, 5, ext_is_front=True, has_soviet_transom=True)

            if fl >= 1 and abs(bxc) < 1.0:
                fn.add_soviet_panel_wall_x(bx0, bx1, H - 0.34, H, z0, z1, -0.80, 0.80, z0 + 0.04, z0 + 2.38, 0, 4, ext_is_front=False, has_soviet_transom=True, has_sill=False)
                fn.add_balcony(bxc, H, +1, z0, width=4.6, depth=1.50, screen_mat=11)
            else:
                fn.add_soviet_panel_wall_x(bx0, bx1, H - 0.34, H, z0, z1, bxc - 1.05, bxc + 1.05, z0 + 0.88, z0 + 2.38, 1, 4, ext_is_front=False, has_soviet_transom=True)

        fw = apt_b[("W", ht)]
        fe = apt_b[("E", ht)]
        for by0, by1 in [(-H, -4.4), (-4.4, 4.4), (4.4, H)]:
            byc = 0.5 * (by0 + by1)
            fw.add_wall_y_with_opening(-H, -H + 0.34, by0, by1, z0, z1, byc - 1.05, byc + 1.05, z0 + 0.88, z0 + 2.38, 1, 4, ext_neg_x=True, has_transom=True)
            fe.add_wall_y_with_opening(H - 0.34, H, by0, by1, z0, z1, byc - 1.05, byc + 1.05, z0 + 0.88, z0 + 2.38, 4, 1, ext_neg_x=False, has_transom=True)

    # Solid Double-Slab Technical Attic & Walkable Tar Roof + Iconic Fujiyama Crown!
    for z_sl, mt_sl in [(roof_z, 3), (top_deck_z, 15)]:
        roof_b.add_box(-H, sx0, -H, H, z_sl - 0.24, z_sl, 3, m_top=mt_sl, m_bot=8)
        roof_b.add_box(sx1, H, -H, H, z_sl - 0.24, z_sl, 3, m_top=mt_sl, m_bot=8)
        roof_b.add_box(sx0, sx1, -H, sy0, z_sl - 0.24, z_sl, 3, m_top=(7 if z_sl == top_deck_z else 3), m_bot=8)
        roof_b.add_box(sx0, sx1, sy1, H, z_sl - 0.24, z_sl, 3, m_top=mt_sl, m_bot=8)

    roof_b.add_box(-H, H, -H, -H + 0.34, roof_z, top_deck_z + 0.85, 0, m_top=12)
    roof_b.add_box(-H, H, H - 0.34, H, roof_z, top_deck_z + 0.85, 0, m_top=12)
    roof_b.add_box(-H, -H + 0.34, -H, H, roof_z, top_deck_z + 0.85, 0, m_top=12)
    roof_b.add_box(H - 0.34, H, -H, H, roof_z, top_deck_z + 0.85, 0, m_top=12)
    roof_b.add_box(-H - 0.35, H + 0.35, -H - 0.35, -H + 0.34, top_deck_z - 0.16, top_deck_z + 0.12, 16)
    roof_b.add_box(-H - 0.35, H + 0.35, H - 0.34, H + 0.35, top_deck_z - 0.16, top_deck_z + 0.12, 16)
    roof_b.add_box(-H - 0.35, -H + 0.34, -H - 0.35, H + 0.35, top_deck_z - 0.16, top_deck_z + 0.12, 16)
    roof_b.add_box(H - 0.34, H + 0.35, -H - 0.35, H + 0.35, top_deck_z - 0.16, top_deck_z + 0.12, 16)

    ph_z1 = top_deck_z + 2.80
    roof_b.add_box(sx0 - 0.32, sx0, sy0 - 0.85, sy1 + 0.32, roof_z, ph_z1, 3)
    roof_b.add_box(sx1, sx1 + 0.32, sy0 - 0.85, sy1 + 0.32, roof_z, ph_z1, 3)
    roof_b.add_box(sx0 - 0.32, sx1 + 0.32, sy1, sy1 + 0.32, roof_z, ph_z1, 3)
    roof_b.add_soviet_panel_wall_x(sx0 - 0.32, sx1 + 0.32, sy0 - 0.85, sy0 - 0.55, top_deck_z, ph_z1, -0.82, 0.82, top_deck_z, top_deck_z + 2.25, 3, 5, ext_is_front=True, has_soviet_transom=False, has_sill=False)
    roof_b.add_box(sx0 - 0.52, sx1 + 0.52, sy0 - 1.05, sy1 + 0.52, ph_z1, ph_z1 + 0.25, 16, m_top=15, m_bot=8)
    roof_b.add_box(-0.10, 0.10, 0.88, 1.10, ph_z1 + 0.25, ph_z1 + 5.0, 14)

    fac_list = []
    for idx_f, ((d, h_i), bld) in enumerate(apt_b.items()):
        cname = f"{arch_key}_W1_Apt_{d}_T{h_i+1}"
        inf = bld.export_centered_fbx(cname, bpy_mats)
        if inf:
            inf.update({"wing": 1, "floor": h_i + 1, "bay": idx_f, "tier": "facade"})
            fac_list.append(inf)

    core_list = []
    for t_i, cb in enumerate(core_b):
        cname = f"{arch_key}_W1_Core_T{t_i+1}"
        inf = cb.export_centered_fbx(cname, bpy_mats)
        if inf:
            inf.update({"wing": 1, "floor": t_i + 1, "quadrant": t_i, "tier": "core"})
            core_list.append(inf)

    r_inf = roof_b.export_centered_fbx(f"{arch_key}_W1_RoofExit", bpy_mats)
    if r_inf:
        r_inf.update({"wing": 1, "floor": 5, "quadrant": 0, "tier": "roof_piece"})
        core_list.append(r_inf)

    return {
        "archetype": arch_key,
        "num_wings": 1,
        "base_L_m": side_len,
        "base_W_m": side_len,
        "height_m": top_deck_z,
        "n_floors": n_floors,
        "wings": {"1": {"wing_local_center_m": [0.0, 0.0, 0.0], "facade_chunks": fac_list, "core_chunks": core_list}},
    }


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy_mats = [bpy.data.materials.new(mn) for mn in MAT_NAMES]

    archetypes = {}
    for akey, L, W, nf, fm, am in [
        ("P9_60",  58.0, 15.2, 9, 0, 1),
        ("P9_88",  86.0, 15.2, 9, 0, 1),
        ("P9_148", 148.0, 15.2, 9, 0, 1),
        ("K5_56",  58.0, 15.2, 5, 2, 0),
        ("K5_44",  40.0, 15.2, 5, 2, 0),
    ]:
        info = _build_slab_archetype(akey, L, W, nf, fm, am, bpy_mats)
        archetypes[akey] = info
        mcnt = sum(len(w["facade_chunks"]) + len(w["core_chunks"]) for w in info["wings"].values())
        fcnt = sum(c["faces"] for w in info["wings"].values() for c in (w["facade_chunks"] + w["core_chunks"]))
        print(f"BUILT_ARCHETYPE {akey:7s}: 50/50 (2 wings), floors={nf}, modules={mcnt}, faces={fcnt}", flush=True)

    t16 = _build_tower16_archetype("T16_26", 26.4, 16, bpy_mats)
    archetypes["T16_26"] = t16
    mcnt_t = len(t16["wings"]["1"]["facade_chunks"]) + len(t16["wings"]["1"]["core_chunks"])
    fcnt_t = sum(c["faces"] for c in (t16["wings"]["1"]["facade_chunks"] + t16["wings"]["1"]["core_chunks"]))
    print(f"BUILT_ARCHETYPE T16_26 : 100%  (1 wing),  floors=16, modules={mcnt_t}, faces={fcnt_t}", flush=True)

    mf_path = os.path.join(OUT_DIR, "residential_kit_manifest.json")
    with open(mf_path, "w", encoding="utf-8") as f:
        json.dump({"archetypes": archetypes}, f, indent=2)

    tot_m = sum(len(w["facade_chunks"]) + len(w["core_chunks"]) for a in archetypes.values() for w in a["wings"].values())
    print(f"RESIDENTIAL_KIT_OK total_shared_fbx={tot_m}", flush=True)


if __name__ == "__main__":
    main()
