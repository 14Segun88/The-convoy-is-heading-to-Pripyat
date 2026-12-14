# -*- coding: utf-8 -*-
r"""
Generates the full updated tactical city map of In-Game Pripyat (`S.T.A.L.K.E.R.: Call of Pripyat` in UE 4.27)
merging all 48 destructible buildings + all 36 outer/static buildings from `pripyat_all_footprints.json` (84 buildings total),
with exact user District P6 boundaries & numbering (1..13 + 4 pink key landmarks), plus numbered houses 14..N across P1..P5.

Outputs:
  - c:\Users\123\Desktop\Наталья проф\pripyat_defense\pripyat_city_map_streets_districts.png
  - c:\Users\123\Desktop\Наталья проф\pripyat_defense\pripyat_districts.json
  - C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864\pripyat_city_map_streets_districts.png
"""

from __future__ import annotations

import json
import math
import shutil
import textwrap
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

DEF_DIR = Path(__file__).resolve().parent
READY_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready")
TERRAIN_RGB_PATH = READY_DIR / "textures" / "terrain_pripyat_rgb.png"
FOOTPRINTS_JSON = DEF_DIR / "pripyat_all_footprints.json"

OUT_MAP_PNG = DEF_DIR / "pripyat_city_map_streets_districts.png"
OUT_DISTRICTS_JSON = DEF_DIR / "pripyat_districts.json"
ARTIFACT_DIR = Path(r"C:\Users\123\.gemini\antigravity\brain\b359da5a-027c-4696-939b-3e31945ac864")
ARTIFACT_MAP_PNG = ARTIFACT_DIR / "pripyat_city_map_streets_districts.png"
ARTIFACT_MAP_MD = ARTIFACT_DIR / "pripyat_city_map.md"

TERRAIN_MIN_CM = -60000.0
TERRAIN_SPAN_CM = 120000.0

# Expanded 980m x 980m square crop so all outer/background Pripyat buildings are visible
CROP_X_MIN_CM = -53000.0
CROP_X_MAX_CM = 45000.0
CROP_Y_MIN_CM = -51500.0
CROP_Y_MAX_CM = 46500.0

LANDMARK_LABELS_RU: Dict[str, str] = {
    "prometey": "Кинотеатр «Прометей»",
    "kafe_pripyat": "Кафе «Припять» (Штаб)",
    "poliklinika": "Поликлиника МСЧ-126",
    "knigi": "Магазин «Книги»",
    "svetlyachok": "Маг. «Светлячок»",
    "univermag": "Универмаг",
    "himchistka": "Химчистка / Прачечная",
    "kbo": "Павильон КБО",
    "berizka": "Магазин «Берёзка»",
    "gastronom": "Гастроном",
    "school": "Школа №1",
    "detsad": "Детский сад",
    "dom_byta": "Дом быта «Юбилейный»",
}

# Exact user numbering 1..13 in District P6 (matching media_1796860279949_5a221c4b.jpg)
P6_USER_NUMBERING: Dict[str, int] = {
    "res_100": 1,
    "res_93": 2,
    "res_94": 3,
    "res_85": 4,
    "res_76": 5,
    "res_70": 6,
    "res_78": 7,
    "res_72": 8,
    "res_81_w": 9,
    "res_81_e": 10,
    "res_95": 11,
    "res_92_ew": 12,
    "res_92_ns": 13,
}

DISTRICTS_SPEC = [
    {
        "id": "D1_pier_cafe",
        "short": "Р1",
        "title_ru": "Район 1: Пристань и Кафе «Припять»",
        "desc_ru": "Восточная набережная, речная бухта, штаб обороны и высотки у берега",
        "color_hex": "#38bdf8",
        "buildings": ["kafe_pripyat", "res_18_nw", "res_18_se", "res_26"],
        "badge_xy": (35500.0, -17500.0),
    },
    {
        "id": "D2_north_prometey",
        "short": "Р2",
        "title_ru": "Район 2: Север — «Прометей» и Школа",
        "desc_ru": "Северный квартал: к/т «Прометей», КБО, Школа №1, северные высотки",
        "color_hex": "#f59e0b",
        "buildings": ["prometey", "school", "kbo", "res_12", "res_14", "res_20", "res_23"],
        "badge_xy": (-4500.0, -45500.0),
    },
    {
        "id": "D3_east_hospital",
        "short": "Р3",
        "title_ru": "Район 3: Восток — Поликлиника МСЧ-126",
        "desc_ru": "Восточный жилой массив: больница, «Берёзка», «Книги», внешние корпуса",
        "color_hex": "#22c55e",
        "buildings": [
            "poliklinika",
            "berizka",
            "knigi",
            "res_42",
            "res_69_w",
            "res_69_e",
            "res_75",
            "res_82",
            "res_90",
        ],
        "badge_xy": (32500.0, 12000.0),
    },
    {
        "id": "D4_center_dombyta",
        "short": "Р4",
        "title_ru": "Район 4: Центр — Дом Быта и Детсад",
        "desc_ru": "Центральный проспект: Дом быта «Юбилейный», Детсад, центральные дома",
        "color_hex": "#a855f7",
        "buildings": [
            "dom_byta",
            "detsad",
            "res_29",
            "res_46",
            "res_48",
            "res_52",
            "res_63",
            "res_66",
        ],
        "badge_xy": (-2500.0, -5200.0),
    },
    {
        "id": "D5_west_avenue",
        "short": "Р5",
        "title_ru": "Район 5: Западный проспект",
        "desc_ru": "Западный жилой пояс: внешняя застройка вдоль Западного проспекта",
        "color_hex": "#fb923c",
        "buildings": ["res_45", "res_50", "res_62"],
        "badge_xy": (-43000.0, 2500.0),
    },
    {
        "id": "D6_south_market",
        "short": "Р6",
        "title_ru": "Район 6: Юг — Универмаг и Прачечная",
        "desc_ru": "Дома №1–13 (высотки 1–3, широкие 4–13) и 4 ключевых здания (розовые)",
        "color_hex": "#3b82f6",
        "buildings": [
            "himchistka",
            "gastronom",
            "svetlyachok",
            "univermag",
            "res_100",
            "res_93",
            "res_94",
            "res_85",
            "res_76",
            "res_70",
            "res_78",
            "res_72",
            "res_81_w",
            "res_81_e",
            "res_95",
            "res_92_ew",
            "res_92_ns",
        ],
        "badge_xy": (-12000.0, 39800.0),
    },
]

STREETS_META = [
    {
        "id": "WEST_AVE",
        "name_ru": "Западный проспект",
        "pts_cm": [(-27500.0, -34000.0), (-27500.0, 34500.0)],
        "label_xy": (-28800.0, -3500.0),
        "angle_deg": 90,
    },
    {
        "id": "CENTER_PROSPECT",
        "name_ru": "Центральный проспект",
        "pts_cm": [(-15000.0, 29000.0), (12000.0, -6000.0)],
        "label_xy": (2200.0, 4600.0),
        "angle_deg": 50,
    },
    {
        "id": "NORTH_KURCHATOVA",
        "name_ru": "Ул. Курчатова (Северная)",
        "pts_cm": [(-27500.0, -31000.0), (14000.0, -31000.0)],
        "label_xy": (-12000.0, -31200.0),
        "angle_deg": 0,
    },
    {
        "id": "EAST_HOSPITAL_AVE",
        "name_ru": "Восточный проезд (к МСЧ-126)",
        "pts_cm": [(19000.0, -18000.0), (21200.0, 26000.0)],
        "label_xy": (20800.0, 22500.0),
        "angle_deg": -82,
    },
    {
        "id": "RIVER_EMBANKMENT",
        "name_ru": "Набережная р. Припять",
        "pts_cm": [(21500.0, -31500.0), (28500.0, -23000.0), (31500.0, -12000.0)],
        "label_xy": (24800.0, -20500.0),
        "angle_deg": -52,
    },
    {
        "id": "SOUTH_RING_ROAD",
        "name_ru": "Южное кольцо и объездная",
        "pts_cm": [(-27500.0, 34500.0), (14000.0, 34500.0)],
        "label_xy": (-8000.0, 35500.0),
        "angle_deg": 0,
    },
]


def _hex_to_rgb(hx: str) -> Tuple[int, int, int]:
    h = hx.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _load_all_48_buildings() -> Dict[str, dict]:
    merged: Dict[str, dict] = {}
    for p in (
        READY_DIR / "school_detsad" / "school_detsad_ue4_coords.json",
        READY_DIR / "pripyat_landmarks" / "pripyat_landmarks_ue4_coords.json",
        READY_DIR / "residential_kit" / "residential_ue4_coords.json",
    ):
        d = json.loads(p.read_text(encoding="utf-8"))
        for bk, b in d.get("buildings", {}).items():
            merged[bk] = b
    db = json.loads((READY_DIR / "dom_byta" / "dom_byta_ue4_coords.json").read_text(encoding="utf-8"))
    merged["dom_byta"] = {
        "key": "dom_byta",
        "title": "Дом быта «Юбилейный»",
        "num_wings": 1,
        "building_center_ue4_cm": db["building_center_ue4_cm"],
        "actors": [{**a, "wing": 1} for a in db.get("actors", [])],
    }
    return merged


def _wing_polygons_cm(bkey: str, binfo: dict, fp_info: dict | None) -> List[List[Tuple[float, float]]]:
    if fp_info and fp_info.get("static_poly_cm") and bkey not in ("res_81_e", "res_81_w", "res_92_ew", "res_92_ns"):
        poly = [(float(p[0]), float(p[1])) for p in fp_info["static_poly_cm"]]
        if len(poly) >= 3:
            return [poly]

    acts = binfo.get("actors", [])
    cx0, cy0, _ = binfo["building_center_ue4_cm"]
    if not acts:
        return [[(cx0 - 650.0, cy0 - 650.0), (cx0 + 650.0, cy0 - 650.0), (cx0 + 650.0, cy0 + 650.0), (cx0 - 650.0, cy0 + 650.0)]]

    by_wing: Dict[str, List[Tuple[float, float]]] = {}
    for a in acts:
        wk = str(a.get("wing", 1))
        ax, ay, _ = a["ue4_loc_cm"]
        by_wing.setdefault(wk, []).append((float(ax), float(ay)))

    polys: List[List[Tuple[float, float]]] = []
    for pts in by_wing.values():
        arr = np.array(pts, dtype=np.float32)
        if len(arr) >= 3:
            if bkey in ("dom_byta", "prometey", "poliklinika", "univermag"):
                hull = cv2.convexHull(arr).reshape(-1, 2)
                mean_pt = hull.mean(axis=0)
                padded = []
                for px, py in hull:
                    vx, vy = float(px - mean_pt[0]), float(py - mean_pt[1])
                    d = max(1.0, math.hypot(vx, vy))
                    padded.append((float(px + (vx / d) * 260.0), float(py + (vy / d) * 260.0)))
                polys.append(padded)
            else:
                rect = cv2.minAreaRect(arr)
                (rcx, rcy), (rw, rh), rang = rect
                # Ensure full residential corridor span along primary axis (at least 44 m)
                lbl0 = str(acts[0].get("label", ""))
                span_min = 6000.0 if "_P9_" in lbl0 else (4400.0 if "_K5_" in lbl0 else 2200.0)
                if rw >= rh:
                    rw = max(rw + 560.0, span_min)
                    rh = max(rh + 520.0, 1450.0)
                else:
                    rh = max(rh + 560.0, span_min)
                    rw = max(rw + 520.0, 1450.0)
                box = cv2.boxPoints(((rcx, rcy), (rw, rh), rang))
                polys.append([(float(p[0]), float(p[1])) for p in box])
        else:
            xmn, ymn = arr.min(axis=0)
            xmx, ymx = arr.max(axis=0)
            polys.append([
                (float(xmn - 350.0), float(ymn - 350.0)),
                (float(xmx + 350.0), float(ymn - 350.0)),
                (float(xmx + 350.0), float(ymx + 350.0)),
                (float(xmn - 350.0), float(ymx + 350.0)),
            ])
    return polys


def _building_category(bk: str, title: str, height_m: float = 0.0) -> str:
    if bk in LANDMARK_LABELS_RU:
        return "landmark"
    if ("16 эт" in title) or (height_m >= 38.0):
        return "highrise_9"
    return "wide_building"


def _cm_to_map_px(x_cm: float, y_cm: float, map_w: int, map_h: int) -> Tuple[float, float]:
    nx = (x_cm - CROP_X_MIN_CM) / (CROP_X_MAX_CM - CROP_X_MIN_CM)
    ny = (y_cm - CROP_Y_MIN_CM) / (CROP_Y_MAX_CM - CROP_Y_MIN_CM)
    return (nx * map_w, ny * map_h)


def _draw_dashed_polygon(draw: ImageDraw.ImageDraw, pts: List[Tuple[float, float]], color: Tuple[int, int, int], width: int = 3, dash: int = 16, gap: int = 10) -> None:
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        seg_len = math.hypot(x1 - x0, y1 - y0)
        if seg_len < 1.0:
            continue
        ux, uy = (x1 - x0) / seg_len, (y1 - y0) / seg_len
        pos = 0.0
        while pos < seg_len:
            end = min(seg_len, pos + dash)
            draw.line([(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)], fill=color, width=width)
            pos += dash + gap


def _draw_text_halo(
    draw: ImageDraw.ImageDraw,
    xy: Tuple[float, float],
    text: str,
    font: ImageFont.ImageFont,
    fill: Tuple[int, int, int],
    halo: Tuple[int, int, int] = (8, 12, 18),
    anchor: str = "mm",
) -> None:
    x, y = xy
    for ox, oy in ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1), (0, 2), (2, 0), (-2, 0), (0, -2)):
        draw.text((x + ox, y + oy), text, font=font, fill=halo, anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def _draw_angled_street_label(
    base_rgba: Image.Image,
    xy: Tuple[float, float],
    text: str,
    font: ImageFont.ImageFont,
    angle_deg: float,
    fill: Tuple[int, int, int] = (241, 245, 249),
) -> None:
    tmp = Image.new("RGBA", (420, 46), (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    _draw_text_halo(d, (210, 23), text, font, fill=fill, halo=(10, 15, 24), anchor="mm")
    rot = tmp.rotate(angle_deg, resample=Image.BICUBIC, expand=True)
    rw, rh = rot.size
    base_rgba.alpha_composite(rot, (int(round(xy[0] - rw * 0.5)), int(round(xy[1] - rh * 0.5))))


def main() -> None:
    buildings_raw = _load_all_48_buildings()
    assert len(buildings_raw) == 48, f"Expected 48 destructible buildings, found {len(buildings_raw)}"

    fp_data = json.loads(FOOTPRINTS_JSON.read_text(encoding="utf-8")) if FOOTPRINTS_JSON.exists() else {"destructibles": {}, "static_buildings": []}
    fp_des = fp_data.get("destructibles", {})
    fp_ext = fp_data.get("static_buildings", [])

    # Deep copy DISTRICTS_SPEC so static outer buildings can be attached cleanly to P1..P5
    districts_work = [dict(d, buildings=list(d["buildings"])) for d in DISTRICTS_SPEC]
    assigned = [bk for ds in districts_work for bk in ds["buildings"]]
    assert len(assigned) == 48 and set(assigned) == set(buildings_raw.keys()), (
        f"Mismatch buildings vs districts: missing={set(buildings_raw.keys()) - set(assigned)}, "
        f"extra={set(assigned) - set(buildings_raw.keys())}"
    )

    ter_rgb = cv2.imread(str(TERRAIN_RGB_PATH), cv2.IMREAD_COLOR)
    assert ter_rgb is not None, f"Missing {TERRAIN_RGB_PATH}"
    th, tw = ter_rgb.shape[:2]

    u0 = int(round(((CROP_X_MIN_CM - TERRAIN_MIN_CM) / TERRAIN_SPAN_CM) * tw))
    u1 = int(round(((CROP_X_MAX_CM - TERRAIN_MIN_CM) / TERRAIN_SPAN_CM) * tw))
    v0 = int(round(((CROP_Y_MIN_CM - TERRAIN_MIN_CM) / TERRAIN_SPAN_CM) * th))
    v1 = int(round(((CROP_Y_MAX_CM - TERRAIN_MIN_CM) / TERRAIN_SPAN_CM) * th))
    crop_bgr = ter_rgb[max(0, v0):min(th, v1), max(0, u0):min(tw, u1)]

    MAP_SIZE = 1600
    HDR_H = 96
    SIDE_W = 620
    CANVAS_W = MAP_SIZE + SIDE_W
    CANVAS_H = HDR_H + MAP_SIZE

    crop_resized = cv2.resize(crop_bgr, (MAP_SIZE, MAP_SIZE), interpolation=cv2.INTER_CUBIC)
    lab = cv2.cvtColor(crop_resized, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    l_enh = clahe.apply(l_ch)
    enh_bgr = cv2.cvtColor(cv2.merge((l_enh, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
    enh_rgb = cv2.cvtColor(enh_bgr, cv2.COLOR_BGR2RGB).astype(np.float32)

    gray_r = enh_rgb.mean(axis=2)
    chroma = enh_rgb.max(axis=2) - enh_rgb.min(axis=2)
    road_mask = np.clip((gray_r - 92.0) / 48.0, 0.0, 1.0) * np.clip(1.0 - chroma / 26.0, 0.0, 1.0)
    enh_rgb = enh_rgb * (1.0 - 0.25 * road_mask[:, :, None]) + np.array([156.0, 168.0, 184.0]) * (0.25 * road_mask[:, :, None])

    yy_g, xx_g = np.mgrid[0:MAP_SIZE, 0:MAP_SIZE]
    xw = CROP_X_MIN_CM + (xx_g / float(MAP_SIZE)) * (CROP_X_MAX_CM - CROP_X_MIN_CM)
    yw = CROP_Y_MIN_CM + (yy_g / float(MAP_SIZE)) * (CROP_Y_MAX_CM - CROP_Y_MIN_CM)
    shore_x = np.where(yw < -23000.0, 29500.0 + (-23000.0 - yw) * 0.20, 30500.0 + (yw + 23000.0) * 0.95)
    in_bay = (xw > shore_x) & (yw < -6000.0) & (gray_r < 95.0)
    water_m = cv2.GaussianBlur(in_bay.astype(np.float32), (17, 17), 4.0)
    enh_rgb = enh_rgb * (1.0 - 0.72 * water_m[:, :, None]) + np.array([22.0, 68.0, 128.0]) * (0.72 * water_m[:, :, None])
    enh_rgb = np.clip(enh_rgb * 0.88 + 10.0, 0, 255).astype(np.uint8)

    map_rgba = Image.fromarray(enh_rgb, mode="RGB").convert("RGBA")

    f_hdr = _load_font(r"C:\Windows\Fonts\segoeuib.ttf", 27)
    f_sub = _load_font(r"C:\Windows\Fonts\segoeui.ttf", 15)
    f_dist_badge = _load_font(r"C:\Windows\Fonts\segoeuib.ttf", 20)
    f_street = _load_font(r"C:\Windows\Fonts\segoeuib.ttf", 14)
    f_land = _load_font(r"C:\Windows\Fonts\segoeuib.ttf", 13)
    f_num_p6 = _load_font(r"C:\Windows\Fonts\segoeuib.ttf", 16)
    f_num = _load_font(r"C:\Windows\Fonts\consolab.ttf", 12)
    f_grid = _load_font(r"C:\Windows\Fonts\consolab.ttf", 12)
    f_side_h = _load_font(r"C:\Windows\Fonts\segoeuib.ttf", 19)
    f_side_b = _load_font(r"C:\Windows\Fonts\segoeuib.ttf", 15)
    f_side_s = _load_font(r"C:\Windows\Fonts\segoeui.ttf", 13)

    buildings_json_out: Dict[str, dict] = {}
    for bk, bi in buildings_raw.items():
        fp_i = fp_des.get(bk)
        wpolys = _wing_polygons_cm(bk, bi, fp_i)
        hm = float(fp_i["height_m"]) if fp_i else 24.0
        cat = _building_category(bk, str(bi.get("title", bk)), height_m=hm)
        buildings_json_out[bk] = {
            "key": bk,
            "title_ru": LANDMARK_LABELS_RU.get(bk, str(bi.get("title", bk))),
            "category": cat,
            "height_m": round(hm, 1),
            "is_destructible": True,
            "center_ue4_cm": [round(float(v), 1) for v in bi["building_center_ue4_cm"]],
            "wing_polys_ue4_cm": [[[round(x, 1), round(y, 1)] for x, y in poly] for poly in wpolys],
        }

    # Pre-compute P1..P5 centroids from their core 48-buildings to assign the 36 outer static buildings
    p15_centers = {}
    for ds in districts_work:
        if ds["id"] == "D6_south_market":
            continue
        cxs = [buildings_json_out[b]["center_ue4_cm"][0] for b in ds["buildings"]]
        cys = [buildings_json_out[b]["center_ue4_cm"][1] for b in ds["buildings"]]
        p15_centers[ds["id"]] = (float(np.mean(cxs)), float(np.mean(cys)))

    for ex in fp_ext:
        ek = ex["id"]
        cx, cy = float(ex["center_ue4_cm"][0]), float(ex["center_ue4_cm"][1])
        hm = float(ex.get("height_m", 22.0))
        cat = "highrise_9" if hm >= 35.0 else "wide_building"
        # Assign to closest P1..P5 district (keep P6 clean to user's 1..13 + 4 key buildings!)
        if cy > 20000.0 and cx < -28000.0:
            best_did = "D5_west_avenue"
        elif cy > 25000.0 and cx > -12000.0:
            best_did = "D3_east_hospital"
        elif cy > 39000.0 and cx < -12000.0:
            best_did = "D5_west_avenue"
        else:
            best_did = min(p15_centers.keys(), key=lambda did: math.hypot(p15_centers[did][0] - cx, p15_centers[did][1] - cy))
        next(d for d in districts_work if d["id"] == best_did)["buildings"].append(ek)
        buildings_json_out[ek] = {
            "key": ek,
            "title_ru": f"Дом (внеш.) {ek}",
            "category": cat,
            "height_m": round(hm, 1),
            "is_destructible": False,
            "center_ue4_cm": [round(cx, 1), round(cy, 1), 0.0],
            "wing_polys_ue4_cm": [[[round(float(p[0]), 1), round(float(p[1]), 1)] for p in ex["rect_cm"]]],
        }

    # Assign display numbers: P6 uses exact 1..13; P1..P5 non-landmarks receive 14..N ordered top-to-bottom, left-to-right
    for bk, num in P6_USER_NUMBERING.items():
        buildings_json_out[bk]["map_num"] = num
    other_houses = [
        (bk, bi) for bk, bi in buildings_json_out.items()
        if (bk not in P6_USER_NUMBERING) and (bi["category"] != "landmark")
    ]
    other_houses.sort(key=lambda kv: (round(kv[1]["center_ue4_cm"][1] / 4000.0), kv[1]["center_ue4_cm"][0]))
    for idx_h, (bk, bi) in enumerate(other_houses, start=14):
        bi["map_num"] = idx_h

    # Layer 1: Semi-transparent District Zones + Convex Hulls
    zone_overlay = Image.new("RGBA", (MAP_SIZE, MAP_SIZE), (0, 0, 0, 0))
    zd = ImageDraw.Draw(zone_overlay)
    districts_json_out = []
    for ds in districts_work:
        col_rgb = _hex_to_rgb(ds["color_hex"])
        all_pts_cm = []
        for bk in ds["buildings"]:
            buildings_json_out[bk]["district_id"] = ds["id"]
            for poly in buildings_json_out[bk]["wing_polys_ue4_cm"]:
                all_pts_cm.extend(poly)
        arr_cm = np.array(all_pts_cm, dtype=np.float32)
        hull_cm = cv2.convexHull(arr_cm).reshape(-1, 2)
        mean_cm = hull_cm.mean(axis=0)
        pad_dist = 1850.0 if ds["id"] == "D6_south_market" else 2100.0
        pad_cm = []
        for hx_cm, hy_cm in hull_cm:
            vx, vy = float(hx_cm - mean_cm[0]), float(hy_cm - mean_cm[1])
            d = max(1.0, math.hypot(vx, vy))
            pad_cm.append((float(hx_cm + (vx / d) * pad_dist), float(hy_cm + (vy / d) * pad_dist)))

        pad_px = [_cm_to_map_px(px_c, py_c, MAP_SIZE, MAP_SIZE) for px_c, py_c in pad_cm]
        zd.polygon(pad_px, fill=(*col_rgb, 40))
        _draw_dashed_polygon(zd, pad_px, (*col_rgb, 230), width=4 if ds["id"] == "D6_south_market" else 3, dash=16, gap=9)

        xs_d = [p[0] for p in pad_cm]
        ys_d = [p[1] for p in pad_cm]
        districts_json_out.append({
            "id": ds["id"],
            "short": ds["short"],
            "title_ru": ds["title_ru"],
            "desc_ru": ds["desc_ru"],
            "color_hex": ds["color_hex"],
            "buildings": ds["buildings"],
            "center_ue4_cm": [round(float(arr_cm[:, 0].mean()), 1), round(float(arr_cm[:, 1].mean()), 1)],
            "bbox_ue4_cm": [round(min(xs_d), 1), round(min(ys_d), 1), round(max(xs_d), 1), round(max(ys_d), 1)],
            "polygon_ue4_cm": [[round(x, 1), round(y, 1)] for x, y in pad_cm],
        })

    map_rgba = Image.alpha_composite(map_rgba, zone_overlay)
    md = ImageDraw.Draw(map_rgba)

    # Layer 2: 100 m Metric Coordinate Grid
    for gx_cm in range(-50000, 45001, 10000):
        px, _ = _cm_to_map_px(gx_cm, CROP_Y_MIN_CM, MAP_SIZE, MAP_SIZE)
        md.line([(px, 0), (px, MAP_SIZE)], fill=(148, 163, 184, 50), width=1)
        _draw_text_halo(md, (px + 4, 16), f"{gx_cm // 100:+d}м", f_grid, fill=(148, 163, 184), anchor="la")
    for gy_cm in range(-50000, 46001, 10000):
        _, py = _cm_to_map_px(CROP_X_MIN_CM, gy_cm, MAP_SIZE, MAP_SIZE)
        md.line([(0, py), (MAP_SIZE, py)], fill=(148, 163, 184, 50), width=1)
        _draw_text_halo(md, (8, py - 4), f"{gy_cm // 100:+d}м", f_grid, fill=(148, 163, 184), anchor="ld")

    # Layer 3: Street Labels
    for st in STREETS_META:
        lpx = _cm_to_map_px(st["label_xy"][0], st["label_xy"][1], MAP_SIZE, MAP_SIZE)
        _draw_angled_street_label(map_rgba, lpx, st["name_ru"], f_street, st["angle_deg"], fill=(224, 242, 254))
    md = ImageDraw.Draw(map_rgba)

    # Layer 4: All 84 Buildings matching user color legend:
    #   Pink (#ec4899) = Key landmarks
    #   Yellow (#facc15) = High-rises / towers (#1, #2, #3, etc.)
    #   Slate-Blue (#64748b fill + #38bdf8/#3b82f6 border + Blue number) = Wide residential buildings
    cat_styles = {
        "landmark": ((236, 72, 153), (255, 255, 255)),
        "highrise_9": ((250, 204, 21), (133, 77, 14)),
        "wide_building": ((71, 85, 105), (56, 189, 248)),
    }
    for bk, bi in buildings_json_out.items():
        cat = bi["category"]
        fill_c, out_c = cat_styles[cat]
        is_p6_wide = (bk in P6_USER_NUMBERING) and (cat == "wide_building")
        if is_p6_wide:
            out_c = (59, 130, 246)
            fill_c = (100, 116, 139)
        for poly in bi["wing_polys_ue4_cm"]:
            pts_px = [_cm_to_map_px(x, y, MAP_SIZE, MAP_SIZE) for x, y in poly]
            sh_px = [(x + 3.0, y + 3.0) for x, y in pts_px]
            md.polygon(sh_px, fill=(4, 7, 12))
            md.polygon(pts_px, fill=fill_c, outline=out_c, width=3 if is_p6_wide else 2)

    # Labels: Numbers for all houses (1..13 bold sky-blue inside P6; 14..N across P1..P5), pink/white names for key buildings
    for bk, bi in buildings_json_out.items():
        if bi["category"] == "landmark":
            continue
        cx, cy = _cm_to_map_px(bi["center_ue4_cm"][0], bi["center_ue4_cm"][1], MAP_SIZE, MAP_SIZE)
        num = int(bi.get("map_num", 0))
        if bk in P6_USER_NUMBERING:
            _draw_text_halo(md, (cx, cy), str(num), f_num_p6, fill=(56, 189, 248), halo=(4, 8, 16), anchor="mm")
        else:
            _draw_text_halo(md, (cx, cy), str(num), f_num, fill=(147, 197, 253), halo=(4, 8, 16), anchor="mm")

    for bk, bi in buildings_json_out.items():
        if bi["category"] != "landmark":
            continue
        cx, cy = _cm_to_map_px(bi["center_ue4_cm"][0], bi["center_ue4_cm"][1], MAP_SIZE, MAP_SIZE)
        _draw_text_halo(md, (cx, cy - 16), bi["title_ru"], f_land, fill=(253, 164, 212), halo=(10, 6, 16), anchor="mm")

    px_hq, py_hq = _cm_to_map_px(34250.0, -25500.0, MAP_SIZE, MAP_SIZE)
    md.ellipse([px_hq - 8, py_hq - 8, px_hq + 8, py_hq + 8], fill=(56, 189, 248), outline=(255, 255, 255), width=2)
    _draw_text_halo(md, (px_hq, py_hq + 17), "ПРИСТАНЬ / ШТАБ", f_num, fill=(125, 211, 252), anchor="mm")
    rx_lbl, ry_lbl = _cm_to_map_px(39000.0, -32000.0, MAP_SIZE, MAP_SIZE)
    _draw_text_halo(md, (rx_lbl, ry_lbl), "р. ПРИПЯТЬ", f_street, fill=(96, 165, 250), anchor="mm")

    for ds in districts_work:
        bx, by = _cm_to_map_px(ds["badge_xy"][0], ds["badge_xy"][1], MAP_SIZE, MAP_SIZE)
        col_rgb = _hex_to_rgb(ds["color_hex"])
        md.rounded_rectangle([bx - 24, by - 16, bx + 24, by + 16], radius=6, fill=(11, 17, 26), outline=col_rgb, width=3)
        md.text((bx, by), ds["short"], font=f_dist_badge, fill=col_rgb, anchor="mm")

    cx_c, cy_c = MAP_SIZE - 66, 74
    md.ellipse([cx_c - 32, cy_c - 32, cx_c + 32, cy_c + 32], fill=(10, 16, 24), outline=(56, 189, 248), width=2)
    md.polygon([(cx_c, cy_c - 22), (cx_c + 6, cy_c), (cx_c - 6, cy_c)], fill=(239, 68, 68))
    md.polygon([(cx_c, cy_c + 22), (cx_c + 6, cy_c), (cx_c - 6, cy_c)], fill=(203, 213, 225))
    _draw_text_halo(md, (cx_c, cy_c - 42), "С", f_num, fill=(248, 113, 113), anchor="mm")
    _draw_text_halo(md, (cx_c, cy_c + 42), "Ю", f_num, fill=(203, 213, 225), anchor="mm")
    _draw_text_halo(md, (cx_c - 42, cy_c), "З", f_num, fill=(203, 213, 225), anchor="mm")
    _draw_text_halo(md, (cx_c + 42, cy_c), "В", f_num, fill=(203, 213, 225), anchor="mm")

    px_100m = MAP_SIZE * (10000.0 / (CROP_X_MAX_CM - CROP_X_MIN_CM))
    sx0, sy0 = 26, MAP_SIZE - 34
    md.rectangle([sx0 - 8, sy0 - 24, sx0 + int(px_100m * 2) + 28, sy0 + 16], fill=(10, 16, 24), outline=(51, 65, 85), width=1)
    md.rectangle([sx0, sy0 - 4, sx0 + int(px_100m), sy0 + 4], fill=(248, 250, 252))
    md.rectangle([sx0 + int(px_100m), sy0 - 4, sx0 + int(px_100m * 2), sy0 + 4], fill=(56, 189, 248))
    md.text((sx0, sy0 - 13), "0", font=f_grid, fill=(226, 232, 240), anchor="mm")
    md.text((sx0 + px_100m, sy0 - 13), "100 м", font=f_grid, fill=(226, 232, 240), anchor="mm")
    md.text((sx0 + px_100m * 2, sy0 - 13), "200 м", font=f_grid, fill=(125, 211, 252), anchor="mm")

    final = Image.new("RGB", (CANVAS_W, CANVAS_H), (13, 18, 26))
    fd = ImageDraw.Draw(final)
    fd.rectangle([0, 0, CANVAS_W, HDR_H], fill=(17, 25, 38))
    fd.line([(0, HDR_H - 2), (CANVAS_W, HDR_H - 2)], fill=(56, 189, 248), width=2)
    fd.text(
        (28, 32),
        f"КАРТА ПРИПЯТИ — ВСЕ {len(buildings_json_out)} ЗДАНИЙ, НУМЕРАЦИЯ №1–{13 + len(other_houses)} И 6 РАЙОНОВ",
        font=f_hdr,
        fill=(248, 250, 252),
        anchor="lm",
    )
    fd.text(
        (28, 68),
        "980×980 м • Р6 (синий): №1–13 (1–3 жёлтые высотки, 4–13 широкие) + 4 ключевых (розовые); №14+ — дома города",
        font=f_sub,
        fill=(148, 163, 184),
        anchor="lm",
    )
    final.paste(map_rgba.convert("RGB"), (0, HDR_H))

    sx = MAP_SIZE
    fd.rectangle([sx, HDR_H, CANVAS_W, CANVAS_H], fill=(17, 24, 34))
    fd.line([(sx, HDR_H), (sx, CANVAS_H)], fill=(51, 65, 85), width=2)

    cur_y = HDR_H + 26
    fd.text((sx + 24, cur_y), "РАЙОНЫ ГОРОДА (ДЛЯ НЕЙРОСЕТИ БПЛА)", font=f_side_h, fill=(125, 211, 252), anchor="lm")
    cur_y += 30

    for ds in districts_work:
        col_rgb = _hex_to_rgb(ds["color_hex"])
        fd.rounded_rectangle([sx + 22, cur_y, sx + SIDE_W - 22, cur_y + 132], radius=8, fill=(24, 33, 46), outline=col_rgb, width=2)
        fd.rounded_rectangle([sx + 34, cur_y + 12, sx + 74, cur_y + 38], radius=4, fill=col_rgb)
        fd.text((sx + 54, cur_y + 25), ds["short"], font=f_side_b, fill=(10, 14, 20), anchor="mm")
        fd.text((sx + 84, cur_y + 25), ds["title_ru"].split(": ", 1)[1], font=f_side_b, fill=(248, 250, 252), anchor="lm")
        d_lines = textwrap.wrap(ds["desc_ru"], width=58)[:2]
        for li, ln_txt in enumerate(d_lines):
            fd.text((sx + 34, cur_y + 56 + li * 18), ln_txt, font=f_side_s, fill=(203, 213, 225), anchor="lm")
        b_preview = []
        for b in ds["buildings"][:5]:
            if b in LANDMARK_LABELS_RU:
                b_preview.append(LANDMARK_LABELS_RU[b].replace(" (Штаб)", "").replace("Магазин ", "Маг. "))
            else:
                b_preview.append(f"№{buildings_json_out[b]['map_num']}")
        txt_b = ", ".join(b_preview)
        if len(ds["buildings"]) > 5:
            txt_b += f" (+ещё {len(ds['buildings']) - 5})"
        fd.text((sx + 34, cur_y + 106), f"Зданий ({len(ds['buildings'])}): {txt_b}", font=f_side_s, fill=(148, 163, 184), anchor="lm")
        cur_y += 142

    cur_y += 12
    fd.text((sx + 24, cur_y), "УСЛОВНЫЕ ОБОЗНАЧЕНИЯ И КЛАССЫ", font=f_side_h, fill=(253, 224, 71), anchor="lm")
    cur_y += 28

    legend_items = [
        ((236, 72, 153), "Ключевые здания районов (розовый — 13 шт.)"),
        ((250, 204, 21), "Многоэтажки / башни (жёлтый: в Р6 №1, 2, 3)"),
        ((100, 116, 139), "Широкие дома (Р6: №4–13; город: №14–71)"),
        ((56, 189, 248), "Номера домов (1–13 в Р6; 14+ по городу)"),
        ((200, 212, 228), "Улицы и проспекты Припяти"),
        ((32, 92, 168), "Река Припять и бухта пристани"),
    ]
    for col_l, txt_l in legend_items:
        fd.rectangle([sx + 28, cur_y - 8, sx + 52, cur_y + 8], fill=col_l, outline=(255, 255, 255), width=1)
        fd.text((sx + 66, cur_y), txt_l, font=f_side_s, fill=(226, 232, 240), anchor="lm")
        cur_y += 30

    final.save(OUT_MAP_PNG, optimize=True)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(OUT_MAP_PNG, ARTIFACT_MAP_PNG)

    max_num = 13 + len(other_houses)
    payload = {
        "world_bounds_cm": {
            "terrain_min_cm": TERRAIN_MIN_CM,
            "terrain_span_cm": TERRAIN_SPAN_CM,
            "crop_cm": [CROP_X_MIN_CM, CROP_Y_MIN_CM, CROP_X_MAX_CM, CROP_Y_MAX_CM],
        },
        "total_buildings": len(buildings_json_out),
        "p6_numbering": P6_USER_NUMBERING,
        "streets": STREETS_META,
        "districts": districts_json_out,
        "buildings": buildings_json_out,
    }
    OUT_DISTRICTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Also update pripyat_city_map.md artifact
    md_lines = [
        f"# Обновлённая карта Припяти: все {len(buildings_json_out)} зданий и нумерация №1–{max_num}",
        "",
        "Карта расширена на весь игровой уровень (`980×980 м`), добавлены все 36 недостающих внешних домов, широкие корпуса показаны в полный размер, а район **Р6** размечен точно по вашим номерам `№1–13`:",
        "- **Жёлтые (высотные башни):** `№1` (`res_100`), `№2` (`res_93`), `№3` (`res_94`).",
        "- **Синие (широкие дома Р6):** `№4`–`№13` (`res_85`, `res_76`, `res_70`, `res_78`, `res_72`, `res_81_w`, `res_81_e`, `res_95`, `res_92_ew`, `res_92_ns`).",
        "- **Розовые (ключевые здания Р6):** `Химчистка / Прачечная`, `Гастроном`, `Маг. «Светлячок»`, `Универмаг`.",
        f"- **Остальной город (Р1–Р5):** пронумерован `№14`–`№{max_num}` + розовые ключевые здания.",
        "",
        f"![Обновлённая карта игровой Припяти]({ARTIFACT_MAP_PNG.as_posix()})",
    ]
    ARTIFACT_MAP_MD.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"PRIPYAT_CITY_MAP_OK=1 total_buildings={len(buildings_json_out)} max_num={max_num} districts={len(districts_json_out)}")


if __name__ == "__main__":
    main()
