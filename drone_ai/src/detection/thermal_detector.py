"""Thermal-vision target detector and outdoor/indoor HUD overlay for Recon & Kamikaze drones."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

from ..navigation.tactical_hud import _load_font
from .clock_sectors import ClockSectorReport
from .live_evaluator import _measure_text

_ZONE_COLORS_RGB: Dict[str, Tuple[int, int, int]] = {
    "outdoor": (239, 68, 68),
    "indoor": (245, 158, 11),
}


def _roi_pixel_bounds(
    roi_norm: Optional[Tuple[float, float, float, float]],
    img_w: int,
    img_h: int,
) -> Optional[Tuple[int, int, int, int]]:
    """Clamp normalized (x1, y1, x2, y2) ROI coordinates into pixel bounds."""
    if roi_norm is None or img_w <= 0 or img_h <= 0:
        return None
    x1_n, y1_n, x2_n, y2_n = (max(0.0, min(1.0, float(v))) for v in roi_norm)
    rx1 = max(0, min(img_w - 1, int(round(min(x1_n, x2_n) * img_w))))
    ry1 = max(0, min(img_h - 1, int(round(min(y1_n, y2_n) * img_h))))
    rx2 = max(rx1 + 1, min(img_w, int(round(max(x1_n, x2_n) * img_w))))
    ry2 = max(ry1 + 1, min(img_h, int(round(max(y1_n, y2_n) * img_h))))
    return rx1, ry1, rx2, ry2


def is_thermal_frame(frame_rgb: np.ndarray, max_color_diff: float = 12.0) -> bool:
    """Return True when the frame appears monochrome/thermal (low inter-channel color spread)."""
    arr = np.asarray(frame_rgb)
    if arr.ndim == 2:
        return True
    if arr.ndim != 3 or arr.shape[2] < 3:
        return False
    sample = arr[::4, ::4, :3] if (arr.shape[0] >= 16 and arr.shape[1] >= 16) else arr[..., :3]
    arr_f = sample.astype(np.float32)
    diff_rg = np.abs(arr_f[..., 0] - arr_f[..., 1])
    diff_gb = np.abs(arr_f[..., 1] - arr_f[..., 2])
    mean_disp = float(0.5 * (diff_rg.mean() + diff_gb.mean()))
    return mean_disp <= float(max_color_diff)


class ThermalTargetDetector:
    """Detects hot white thermal signatures while filtering HUD text and center reticle."""

    def __init__(
        self,
        min_brightness: int = 185,
        min_peak_brightness: int = 202,
        min_local_contrast: float = 38.0,
        min_area_px: int = 4,
        max_area_ratio: float = 0.025,
        min_fill_ratio: float = 0.28,
        mask_center_reticle: bool = True,
        reticle_radius_ratio: float = 0.055,
        mask_hud_corners: bool = True,
        far_min_brightness: Optional[int] = None,
        far_min_peak_brightness: Optional[int] = None,
        far_min_local_contrast: Optional[float] = None,
        far_min_area_px: int = 1,
        mask_sky_horizon: bool = True,
    ) -> None:
        self.min_brightness = int(min_brightness)
        self.min_peak_brightness = int(min_peak_brightness)
        self.min_local_contrast = float(min_local_contrast)
        self.min_area_px = int(min_area_px)
        self.max_area_ratio = float(max_area_ratio)
        self.min_fill_ratio = float(min_fill_ratio)
        self.mask_center_reticle = bool(mask_center_reticle)
        self.reticle_radius_ratio = float(reticle_radius_ratio)
        self.mask_hud_corners = bool(mask_hud_corners)
        self.far_min_brightness = (
            int(far_min_brightness) if far_min_brightness is not None else None
        )
        self.far_min_peak_brightness = (
            int(far_min_peak_brightness) if far_min_peak_brightness is not None else None
        )
        self.far_min_local_contrast = (
            float(far_min_local_contrast) if far_min_local_contrast is not None else None
        )
        self.far_min_area_px = max(1, int(far_min_area_px))
        self.mask_sky_horizon = bool(mask_sky_horizon)

    @staticmethod
    def _estimate_zone(
        gray: np.ndarray,
        bbox: Tuple[int, int, int, int],
        building_boxes: Optional[Sequence[Tuple[float, float, float, float]]],
    ) -> Tuple[str, str]:
        x1, y1, x2, y2 = bbox
        cx = 0.5 * (x1 + x2)
        cy = 0.5 * (y1 + y2)

        if building_boxes:
            for bx1, by1, bx2, by2 in building_boxes:
                if bx1 <= cx <= bx2 and by1 <= cy <= by2:
                    return "indoor", "yolo_building"

        h_img, w_img = gray.shape[:2]
        bw = max(4, x2 - x1)
        bh = max(4, y2 - y1)
        pad_x = max(4, int(round(bw * 0.45)))
        pad_y = max(4, int(round(bh * 0.45)))

        ox1 = max(0, x1 - pad_x)
        oy1 = max(0, y1 - pad_y)
        ox2 = min(w_img, x2 + pad_x)
        oy2 = min(h_img, y2 + pad_y)

        patch = gray[oy1:oy2, ox1:ox2]
        if patch.size == 0:
            return "outdoor", "default_outdoor"

        ring_mask = np.ones(patch.shape, dtype=bool)
        ix1, iy1 = x1 - ox1, y1 - oy1
        ix2, iy2 = x2 - ox1, y2 - oy1
        ring_mask[max(0, iy1) : max(0, iy2), max(0, ix1) : max(0, ix2)] = False
        ring_pixels = patch[ring_mask]
        if ring_pixels.size > 0 and float(np.mean(ring_pixels < 75)) >= 0.55:
            return "indoor", "thermal_window_heuristic"
        return "outdoor", "default_outdoor"

    def detect(
        self,
        frame_rgb: np.ndarray,
        building_boxes: Optional[Sequence[Tuple[float, float, float, float]]] = None,
        allow_center: bool = False,
        roi_norm: Optional[Tuple[float, float, float, float]] = None,
    ) -> List[Dict[str, Any]]:
        """Detect white-hot thermal targets in an RGB/grayscale image."""
        arr = np.asarray(frame_rgb, dtype=np.uint8)
        if arr.ndim == 2:
            gray = arr
        else:
            gray = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2GRAY)

        img_h, img_w = gray.shape[:2]
        if img_h == 0 or img_w == 0:
            return []

        ksize = int(round(img_w * 0.03))
        ksize = max(15, min(51, ksize)) | 1

        small_w = max(8, img_w // 4)
        small_h = max(8, img_h // 4)
        small_k = max(5, int(round(ksize / 4.0))) | 1
        gray_small = cv2.resize(gray, (small_w, small_h), interpolation=cv2.INTER_AREA)
        bg_small = cv2.GaussianBlur(gray_small, (small_k, small_k), 0)
        bg = cv2.resize(bg_small, (img_w, img_h), interpolation=cv2.INTER_LINEAR)
        local_delta = gray.astype(np.float32) - bg.astype(np.float32)

        has_far_tier = (
            self.far_min_brightness is not None
            and self.far_min_peak_brightness is not None
            and self.far_min_local_contrast is not None
        )
        hot_bool = (gray >= self.min_brightness) & (local_delta >= self.min_local_contrast)
        if has_far_tier:
            hot_bool = hot_bool | (
                (gray >= int(self.far_min_brightness))
                & (local_delta >= float(self.far_min_local_contrast))
            )
        hot_mask = hot_bool.astype(np.uint8) * 255

        if self.mask_sky_horizon and img_h >= 24:
            row_means = gray.mean(axis=1)
            non_sky = np.flatnonzero(row_means >= 30.0)
            sky_y = int(non_sky[0]) if non_sky.size > 0 else img_h
            if 8 <= sky_y < img_h:
                hot_mask[: min(img_h, sky_y + 8), :] = 0

        if self.mask_hud_corners:
            # Bottom-left enemy counter
            hot_mask[int(img_h * 0.72) :, : int(img_w * 0.22)] = 0
            # Bottom-center drone role label
            hot_mask[int(img_h * 0.92) :, int(img_w * 0.36) : int(img_w * 0.64)] = 0
            # Top-right battery icon
            hot_mask[: int(img_h * 0.12), int(img_w * 0.92) :] = 0
            if img_h > 8:
                hot_mask[:2, :] = 0
                hot_mask[-2:, :] = 0

        if self.mask_center_reticle and not allow_center:
            arm = max(6, int(round(self.reticle_radius_ratio * min(img_w, img_h))))
            thick = max(6, int(round(0.012 * min(img_w, img_h))))
            cx0, cy0 = img_w // 2, img_h // 2
            cv2.line(hot_mask, (cx0 - arm, cy0 - arm), (cx0 + arm, cy0 + arm), 0, thickness=thick)
            cv2.line(hot_mask, (cx0 - arm, cy0 + arm), (cx0 + arm, cy0 - arm), 0, thickness=thick)

        roi_px = _roi_pixel_bounds(roi_norm, img_w, img_h)
        if roi_px is not None:
            rx1, ry1, rx2, ry2 = roi_px
            hot_mask[:ry1, :] = 0
            hot_mask[ry2:, :] = 0
            hot_mask[:, :rx1] = 0
            hot_mask[:, rx2:] = 0

        kernel = np.ones((3, 3), dtype=np.uint8)
        hot_closed = cv2.morphologyEx(hot_mask, cv2.MORPH_CLOSE, kernel)

        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
            hot_closed, connectivity=8
        )

        max_area = float(self.max_area_ratio * img_w * img_h)
        min_req_area = (
            min(self.min_area_px, self.far_min_area_px)
            if has_far_tier
            else self.min_area_px
        )
        detections: List[Dict[str, Any]] = []

        for cid in range(1, num_labels):
            x = int(stats[cid, cv2.CC_STAT_LEFT])
            y = int(stats[cid, cv2.CC_STAT_TOP])
            w = int(stats[cid, cv2.CC_STAT_WIDTH])
            h = int(stats[cid, cv2.CC_STAT_HEIGHT])
            area = int(stats[cid, cv2.CC_STAT_AREA])

            if area < min_req_area or area > max_area or w <= 0 or h <= 0:
                continue

            aspect = w / float(h)
            fill_ratio = area / float(w * h)
            if not (0.2 <= aspect <= 4.5) or fill_ratio < self.min_fill_ratio:
                continue

            sub_labels = labels[y : y + h, x : x + w]
            comp_mask = sub_labels == cid
            peak_val = float(gray[y : y + h, x : x + w][comp_mask].max())
            peak_contrast = float(local_delta[y : y + h, x : x + w][comp_mask].max())
            ok_std = (
                area >= self.min_area_px
                and peak_val >= self.min_peak_brightness
                and peak_contrast >= self.min_local_contrast
            )
            ok_far = (
                has_far_tier
                and area >= self.far_min_area_px
                and peak_val >= int(self.far_min_peak_brightness)
                and peak_contrast >= float(self.far_min_local_contrast)
            )
            if not (ok_std or ok_far):
                continue

            pad = 3
            px1 = max(0, x - pad)
            py1 = max(0, y - pad)
            px2 = min(img_w, x + w + pad)
            py2 = min(img_h, y + h + pad)

            base_bright = (
                min(self.min_brightness, int(self.far_min_brightness))
                if (ok_far and not ok_std)
                else self.min_brightness
            )
            bright_score = max(0.0, min(1.0, (peak_val - base_bright) / 60.0))
            contrast_score = max(
                0.0, min(1.0, (peak_contrast - self.min_local_contrast) / 90.0)
            )
            conf = 0.50 + 0.49 * (0.55 * bright_score + 0.45 * contrast_score)
            conf = max(0.50, min(0.99, float(conf)))

            zone, zone_source = self._estimate_zone(
                gray=gray,
                bbox=(px1, py1, px2, py2),
                building_boxes=building_boxes,
            )

            detections.append(
                {
                    "bbox": (float(px1), float(py1), float(px2), float(py2)),
                    "center": (0.5 * (px1 + px2), 0.5 * (py1 + py2)),
                    "confidence": round(conf, 4),
                    "class": 0,
                    "class_name": "soldier",
                    "thermal_peak": round(peak_val, 1),
                    "local_contrast": round(peak_contrast, 1),
                    "zone": zone,
                    "zone_source": zone_source,
                }
            )

        detections.sort(key=lambda d: float(d["confidence"]), reverse=True)
        return detections


class ThermalTemporalFilter:
    """Confirm thermal-only detections across two consecutive frames to reject 1-frame grain."""

    def __init__(self, max_match_dist_px: float = 28.0) -> None:
        self.max_match_dist_px = max(1.0, float(max_match_dist_px))
        self._prev_centers: List[Tuple[float, float]] = []

    def reset(self) -> None:
        """Clear temporal history after pause or non-thermal frames."""
        self._prev_centers.clear()

    def filter(self, detections: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Keep YOLO detections immediately and require 2-frame continuity for thermal-only boxes."""
        confirmed: List[Dict[str, Any]] = []
        for det in detections:
            src = str(det.get("detector_source", "")).lower()
            cx, cy = float(det["center"][0]), float(det["center"][1])
            if "yolo" in src:
                confirmed.append(dict(det))
                continue
            if any(
                math.hypot(cx - px, cy - py) <= self.max_match_dist_px
                for px, py in self._prev_centers
            ):
                confirmed.append(dict(det))

        self._prev_centers = [
            (float(d["center"][0]), float(d["center"][1])) for d in detections
        ]
        confirmed.sort(key=lambda d: float(d.get("confidence", 0.0)), reverse=True)
        return confirmed


def _draw_centered_pill(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    text: str,
    fill_rgb: Tuple[int, int, int],
    text_rgb: Tuple[int, int, int],
    font: Any,
    img_w: int,
    img_h: int,
    min_y: int,
) -> None:
    tw, th = _measure_text(draw, text, font)
    pw, ph = tw + 8, th + 4
    px1 = max(2, min(img_w - pw - 2, cx - pw // 2))
    py1 = max(min_y, min(img_h - ph - 2, cy - ph // 2))
    draw.rectangle([px1, py1, px1 + pw, py1 + ph], fill=fill_rgb)
    draw.text((px1 + 4, py1 + 1), text, fill=text_rgb, font=font)


def render_thermal_recon_hud(
    frame_rgb: np.ndarray,
    detections: Sequence[Mapping[str, Any]],
    locked_idx: Optional[int] = None,
    steering_hint: Optional[str] = None,
    fps: float = 0.0,
    roi_norm: Optional[Tuple[float, float, float, float]] = None,
    sector_report: Optional[ClockSectorReport] = None,
    title: Optional[str] = None,
    telemetry: Optional[Mapping[str, Any]] = None,
) -> np.ndarray:
    """Render recon/kamikaze HUD boxes, compass, and optional live Acro control telemetry bar."""
    img = Image.fromarray(np.asarray(frame_rgb, dtype=np.uint8)).convert("RGB")
    img_w, img_h = img.size
    draw = ImageDraw.Draw(img)

    font_banner = _load_font(15, bold=True)
    font_label = _load_font(13, bold=True)
    font_small = _load_font(12, bold=True)
    banner_h = 30
    footer_h = 34 if telemetry is not None else 0
    usable_bottom = img_h - footer_h

    if telemetry is not None:
        cone_r_norm = float(telemetry.get("lock_cone_radius_norm", 0.55))
        if cone_r_norm > 0.0:
            cx_c, cy_c = img_w // 2, img_h // 2
            rx_cone = int(round(cone_r_norm * img_w * 0.5))
            ry_cone = int(round(cone_r_norm * img_h * 0.5))
            cone_color = (250, 204, 21) if telemetry.get("engaged") else (56, 189, 248)
            for deg in range(0, 360, 15):
                draw.arc(
                    [cx_c - rx_cone, cy_c - ry_cone, cx_c + rx_cone, cy_c + ry_cone],
                    start=deg,
                    end=deg + 8,
                    fill=cone_color,
                    width=1,
                )

    roi_px = _roi_pixel_bounds(roi_norm, img_w, img_h)
    if roi_px is not None:
        rx1, ry1, rx2, ry2 = roi_px
        roi_color = (34, 211, 238)
        draw.rectangle([rx1, ry1, rx2 - 1, ry2 - 1], outline=roi_color, width=2)
        roi_text = "ЗОНА ОБУЧЕНИЯ"
        rtw, rth = _measure_text(draw, roi_text, font_label)
        rbx1 = max(0, min(img_w - (rtw + 8), rx1))
        rby1 = max(banner_h, ry1)
        draw.rectangle([rbx1, rby1, rbx1 + rtw + 8, rby1 + rth + 4], fill=roi_color)
        draw.text((rbx1 + 4, rby1 + 1), roi_text, fill=(15, 23, 42), font=font_label)

    outdoor_count = sum(
        1 for d in detections if d.get("detector_source") != "district_yolo" and d.get("zone") != "indoor"
    )
    indoor_count = sum(
        1 for d in detections if d.get("detector_source") != "district_yolo" and d.get("zone") == "indoor"
    )

    for idx, det in enumerate(detections):
        zone = str(det.get("zone", "outdoor"))
        conf = float(det.get("confidence", 0.0))
        det_src = str(det.get("detector_source", "")).lower()
        is_locked = locked_idx is not None and idx == locked_idx

        if det_src in ("kamikaze_rgb_yolo", "kamikaze_rgb_tracker"):
            cls_name = str(det.get("class_name", "")).strip().lower()
            rgb_cls_meta = {
                "soldier": ("БОЕЦ", (239, 68, 68)),
                "window_opening": ("ОКНО", (245, 158, 11)),
                "boat": ("ЛОДКА", (56, 189, 248)),
                "vehicle": ("ТЕХНИКА", (249, 115, 22)),
                "point_lock": ("ТОЧКА", (168, 85, 247)),
            }
            cls_ru, color = rgb_cls_meta.get(cls_name, ("ЦЕЛЬ", _ZONE_COLORS_RGB["outdoor"]))
            text_rgb = (15, 23, 42) if cls_name in ("window_opening", "boat") else (255, 255, 255)
        elif det_src == "district_yolo":
            cls_name = str(det.get("class_name", "")).strip().lower()
            dist_meta = {
                "district_1_west_pier": ("Р1 ПИРС", (239, 68, 68), (255, 255, 255)),
                "district_2_harbor": ("Р2 ПОРТ", (250, 204, 21), (15, 23, 42)),
                "district_3_fuel": ("Р3 ТОПЛИВО", (34, 211, 238), (15, 23, 42)),
                "district_4_village": ("Р4 ДЕРЕВНЯ", (34, 197, 94), (15, 23, 42)),
            }
            cls_ru, color, text_rgb = dist_meta.get(cls_name, ("РАЙОН", (56, 189, 248), (15, 23, 42)))
        else:
            color = _ZONE_COLORS_RGB.get(zone, _ZONE_COLORS_RGB["outdoor"])
            cls_ru = ""
            text_rgb = (255, 255, 255)

        x1, y1, x2, y2 = (float(v) for v in det["bbox"])
        x1_i = max(0, min(img_w - 1, int(round(x1))))
        y1_i = max(0, min(img_h - 1, int(round(y1))))
        x2_i = max(x1_i + 1, min(img_w, int(round(x2))))
        y2_i = max(y1_i + 1, min(img_h, int(round(y2))))

        if is_locked:
            lock_color = (250, 204, 21)
            draw.rectangle(
                [max(0, x1_i - 3), max(0, y1_i - 3), min(img_w, x2_i + 3), min(img_h, y2_i + 3)],
                outline=lock_color,
                width=2,
            )
            cx_i = int(round(0.5 * (x1_i + x2_i)))
            cy_i = int(round(0.5 * (y1_i + y2_i)))
            draw.line([(img_w // 2, img_h // 2), (cx_i, cy_i)], fill=lock_color, width=2)

        draw.rectangle([x1_i, y1_i, x2_i, y2_i], outline=color, width=2)

        prefix = "ЗАХВАТ " if is_locked else ""
        if cls_ru:
            label_text = f"{prefix}{cls_ru} {conf * 100:.0f}%"
        else:
            zone_ru = "ДОМ" if zone == "indoor" else "УЛИЦА"
            ai_prefix = "AI " if "yolo" in det_src else ""
            label_text = f"{prefix}{ai_prefix}{zone_ru} {conf * 100:.0f}%"
        tw, th = _measure_text(draw, label_text, font_label)
        badge_w = tw + 8
        badge_h = th + 4
        bx1 = max(0, min(img_w - badge_w, x1_i))
        by1 = (
            y1_i - badge_h
            if y1_i - badge_h >= banner_h
            else min(img_h - badge_h, max(banner_h, y1_i + 2))
        )
        draw.rectangle([bx1, by1, bx1 + badge_w, by1 + badge_h], fill=color)
        draw.text((bx1 + 4, by1 + 1), label_text, fill=text_rgb, font=font_label)

    if sector_report is not None:
        cx_c, cy_c = img_w // 2, img_h // 2
        radius = max(55, min(115, int(round(0.16 * min(img_w, img_h)))))
        draw.ellipse(
            [cx_c - radius, cy_c - radius, cx_c + radius, cy_c + radius],
            outline=(100, 116, 139),
            width=1,
        )
        sec_coords = {
            "12": (cx_c, cy_c - radius - 12),
            "3": (cx_c + radius + 34, cy_c),
            "6": (cx_c, cy_c + radius + 12),
            "9": (cx_c - radius - 34, cy_c),
        }
        for sec, (sx, sy) in sec_coords.items():
            cnt = int(sector_report.sector_counts.get(sec, 0))
            if cnt > 0:
                pill_text = f"{sec}ч: {cnt}"
                pill_bg = (239, 68, 68)
            else:
                pill_text = f"{sec}ч: НЕТ"
                pill_bg = (16, 185, 129)
            _draw_centered_pill(
                draw, sx, sy, pill_text, pill_bg, (255, 255, 255), font_label, img_w, img_h, banner_h + 2
            )

        presence_text = "ЦЕЛЬ ЕСТЬ" if sector_report.has_targets else "ЦЕЛЕЙ НЕТ"
        presence_bg = (239, 68, 68) if sector_report.has_targets else (16, 185, 129)
        ptw, pth = _measure_text(draw, presence_text, font_label)
        p_w, p_h = ptw + 10, pth + 4
        px1 = max(4, img_w - p_w - 8)
        py1 = banner_h + 6
        draw.rectangle([px1, py1, px1 + p_w, py1 + p_h], fill=presence_bg)
        draw.text((px1 + 5, py1 + 1), presence_text, fill=(255, 255, 255), font=font_label)

    draw.rectangle([0, 0, img_w, banner_h], fill=(15, 23, 42))
    banner_title = title if title else "Тепловизор Принцессы"
    banner_text = (
        f"{banner_title} | Цели: {len(detections)} "
        f"(Улица: {outdoor_count} / Дом: {indoor_count}) | FPS: {fps:.1f}"
    )
    if steering_hint:
        banner_text += f" | {steering_hint}"
    draw.text((10, 6), banner_text, fill=(241, 245, 249), font=font_banner)

    if telemetry is not None:
        engaged = bool(telemetry.get("engaged", False))
        engage_lbl = str(telemetry.get("engage_key", "F6")).upper()
        elapsed_s = float(telemetry.get("engage_elapsed_s", 0.0))
        focus_ok = bool(telemetry.get("focus_ok", True))
        held_keys = {str(k).lower() for k in (telemetry.get("held_keys") or [])}
        sent_dx = int(telemetry.get("sent_dx", 0))
        sent_dy = int(telemetry.get("sent_dy", 0))
        pitch_ratio = max(-1.0, min(1.0, float(telemetry.get("pitch_budget_ratio", 0.0))))
        err_xy = telemetry.get("error_xy") or (0.0, 0.0)
        err_vel = telemetry.get("error_vel") or (0.0, 0.0)
        ex_v, ey_v = float(err_xy[0]), float(err_xy[1])
        vx_v, vy_v = float(err_vel[0]), float(err_vel[1])

        # Draw estimated Focus of Expansion (true flight-path impact point) as cyan diamond
        foe_norm = telemetry.get("foe_norm")
        if foe_norm is not None:
            fx = int(round(img_w * 0.5 * (1.0 + float(foe_norm[0]))))
            fy = int(round(img_h * 0.5 * (1.0 + float(foe_norm[1]))))
            fx = max(6, min(img_w - 6, fx))
            fy = max(banner_h + 6, min(usable_bottom - 6, fy))
            foe_col = (34, 211, 238)
            r_d = 7
            draw.polygon([(fx, fy - r_d), (fx + r_d, fy), (fx, fy + r_d), (fx - r_d, fy)], outline=foe_col, width=2)
            draw.line([(fx - 11, fy), (fx - 5, fy)], fill=foe_col, width=1)
            draw.line([(fx + 5, fy), (fx + 11, fy)], fill=foe_col, width=1)

        # Draw actual mouse SendInput vector arrow from crosshair
        if sent_dx != 0 or sent_dy != 0:
            cx_c, cy_c = img_w // 2, img_h // 2
            vx_px = max(-70, min(70, sent_dx * 5))
            vy_px = max(-70, min(70, sent_dy * 5))
            tip_x = max(4, min(img_w - 4, cx_c + vx_px))
            tip_y = max(banner_h + 4, min(usable_bottom - 4, cy_c + vy_px))
            vec_col = (244, 63, 94)
            draw.line([(cx_c, cy_c), (tip_x, tip_y)], fill=vec_col, width=3)
            draw.ellipse([tip_x - 4, tip_y - 4, tip_x + 4, tip_y + 4], fill=vec_col)

        # Prominent F6 status pill top-left below banner
        f6_text = (
            f"АВТО-АТАКА {engage_lbl} · {elapsed_s:.1f}s"
            if engaged
            else f"РУЧНОЙ ({engage_lbl}=АТАКА)"
        )
        f6_bg = (220, 38, 38) if engaged else (51, 65, 85)
        ftw, fth = _measure_text(draw, f6_text, font_label)
        fx1 = 88 if img_w >= 800 else 8
        fy1 = banner_h + 6
        draw.rectangle([fx1, fy1, fx1 + ftw + 12, fy1 + fth + 6], fill=f6_bg)
        draw.text((fx1 + 6, fy1 + 2), f6_text, fill=(255, 255, 255), font=font_label)

        # Bottom 34px live control telemetry bar
        fy0 = img_h - footer_h
        draw.rectangle([0, fy0, img_w, img_h], fill=(15, 23, 42))
        draw.line([(0, fy0), (img_w, fy0)], fill=(51, 65, 85), width=1)

        cur_x = 8
        for k_ch, k_lbl in (("w", "W"), ("a", "A"), ("d", "D")):
            active_k = k_ch in held_keys
            k_bg = (34, 197, 94) if active_k else (51, 65, 85)
            k_fg = (15, 23, 42) if active_k else (148, 163, 184)
            draw.rectangle([cur_x, fy0 + 6, cur_x + 26, fy0 + 28], fill=k_bg)
            draw.text((cur_x + 7, fy0 + 9), k_lbl, fill=k_fg, font=font_small)
            cur_x += 30

        cur_x += 6
        foc_txt = "FOCUS:OK" if focus_ok else "FOCUS:НЕТ"
        foc_bg = (22, 163, 74) if focus_ok else (220, 38, 38)
        f_tw, _ = _measure_text(draw, foc_txt, font_small)
        draw.rectangle([cur_x, fy0 + 6, cur_x + f_tw + 10, fy0 + 28], fill=foc_bg)
        draw.text((cur_x + 5, fy0 + 9), foc_txt, fill=(255, 255, 255), font=font_small)
        cur_x += f_tw + 18

        mouse_txt = f"МЫШЬ dx:{sent_dx:+d} dy:{sent_dy:+d}px"
        m_col = (250, 204, 21) if (sent_dx != 0 or sent_dy != 0) else (148, 163, 184)
        m_tw, _ = _measure_text(draw, mouse_txt, font_small)
        draw.text((cur_x, fy0 + 9), mouse_txt, fill=m_col, font=font_small)
        cur_x += m_tw + 16

        # Pitch budget bar [-100% .. +100%]
        bar_lbl = "ТАНГАЖ"
        bl_tw, _ = _measure_text(draw, bar_lbl, font_small)
        draw.text((cur_x, fy0 + 9), bar_lbl, fill=(148, 163, 184), font=font_small)
        cur_x += bl_tw + 6
        bar_w = 84
        bx0 = cur_x
        by0 = fy0 + 10
        by1 = fy0 + 24
        bmid = bx0 + bar_w // 2
        draw.rectangle([bx0, by0, bx0 + bar_w, by1], fill=(30, 41, 59), outline=(71, 85, 105), width=1)
        fill_px = int(round(pitch_ratio * (bar_w // 2 - 1)))
        if fill_px > 0:
            draw.rectangle([bmid, by0 + 1, bmid + fill_px, by1 - 1], fill=(56, 189, 248))
        elif fill_px < 0:
            draw.rectangle([bmid + fill_px, by0 + 1, bmid, by1 - 1], fill=(249, 115, 22))
        draw.line([(bmid, by0), (bmid, by1)], fill=(226, 232, 240), width=1)
        cur_x += bar_w + 14

        err_txt = f"ERR ex:{ex_v:+.2f} ey:{ey_v:+.2f} | VEL vx:{vx_v:+.2f} vy:{vy_v:+.2f}"
        if telemetry.get("roll_deg") is not None:
            roll_v = float(telemetry["roll_deg"])
            src_tag = str(telemetry.get("track_src", "")).upper()
            src_sfx = f" [{src_tag}]" if src_tag else ""
            err_txt = f"КРЕН:{roll_v:+.0f}° | {err_txt}{src_sfx}"
        draw.text((cur_x, fy0 + 9), err_txt, fill=(226, 232, 240), font=font_small)

    return np.asarray(img, dtype=np.uint8)
