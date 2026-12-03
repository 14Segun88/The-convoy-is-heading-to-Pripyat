"""Tactical HUD renderer (Battleship grid + analog Clock) and Rich terminal progress bar."""

from __future__ import annotations

from functools import lru_cache
import math
from pathlib import Path
import time
from typing import Dict, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from rich.console import Console, Group
from rich.live import Live
from rich.progress import (
    BarColumn,
    Progress,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.table import Table
from stable_baselines3.common.callbacks import BaseCallback

from .tactical_map import TacticalMap, TacticalTelemetry, azimuth_deg

_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
)


@lru_cache(maxsize=16)
def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    """Load a Cyrillic-capable Windows TrueType font with safe fallback."""
    candidates = list(_FONT_CANDIDATES)
    if bold:
        candidates = [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
        ] + candidates
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _map_to_grid_px(
    x: float,
    y: float,
    tactical_map: TacticalMap,
    gx0: int,
    gy0: int,
    g_size: int,
) -> Tuple[int, int]:
    """Convert map meters (x, y) to HUD pixel coordinates inside the square grid."""
    px = int(round(gx0 + (x / max(1.0, tactical_map.width_m)) * g_size))
    py = int(round(gy0 + (y / max(1.0, tactical_map.height_m)) * g_size))
    return px, py


def render_tactical_frame(
    tactical_map: TacticalMap,
    telemetry: TacticalTelemetry,
    width: int = 860,
    height: int = 520,
) -> np.ndarray:
    """Render Battleship 10x10 tactical grid (left) and Clock + telemetry (right) in RGB."""
    canvas = np.full((height, width, 3), (18, 24, 34), dtype=np.uint8)

    # Left panel: Battleship 10x10 grid square
    gx0, gy0, g_size = 44, 38, 460
    cell_w = g_size / tactical_map.grid_cols
    cell_h = g_size / tactical_map.grid_rows

    # Panel base background
    cv2.rectangle(canvas, (gx0, gy0), (gx0 + g_size, gy0 + g_size), (28, 37, 50), -1)

    # Water bay polygon on West side
    if len(tactical_map.water_polygon) >= 3:
        pts = np.array(
            [_map_to_grid_px(px, py, tactical_map, gx0, gy0, g_size) for px, py in tactical_map.water_polygon],
            dtype=np.int32,
        )
        cv2.fillPoly(canvas, [pts], (24, 52, 82))

    # Green shaded visited Battleship cells
    for row in range(tactical_map.grid_rows):
        for col in range(tactical_map.grid_cols):
            visits = int(tactical_map.visit_counts[row, col])
            if visits <= 0:
                continue
            x0 = int(round(gx0 + col * cell_w)) + 1
            y0 = int(round(gy0 + row * cell_h)) + 1
            x1 = int(round(gx0 + (col + 1) * cell_w)) - 1
            y1 = int(round(gy0 + (row + 1) * cell_h)) - 1
            intensity = min(1.0, 0.35 + 0.15 * math.log1p(visits))
            color = (
                int(20 + 25 * intensity),
                int(95 + 125 * intensity),
                int(45 + 40 * intensity),
            )
            cv2.rectangle(canvas, (x0, y0), (x1, y1), color, -1)

    # Grid lines
    for c in range(tactical_map.grid_cols + 1):
        px = int(round(gx0 + c * cell_w))
        cv2.line(canvas, (px, gy0), (px, gy0 + g_size), (62, 76, 94), 1)
    for r in range(tactical_map.grid_rows + 1):
        py = int(round(gy0 + r * cell_h))
        cv2.line(canvas, (gx0, py), (gx0 + g_size, py), (62, 76, 94), 1)

    # Highlight active drone cell border in bright yellow
    ax0 = int(round(gx0 + telemetry.grid_col * cell_w)) + 1
    ay0 = int(round(gy0 + telemetry.grid_row * cell_h)) + 1
    ax1 = int(round(gx0 + (telemetry.grid_col + 1) * cell_w)) - 1
    ay1 = int(round(gy0 + (telemetry.grid_row + 1) * cell_h)) - 1
    cv2.rectangle(canvas, (ax0, ay0), (ax1, ay1), (250, 204, 21), 2)

    # Road corridors
    for road in tactical_map.roads:
        if len(road.points) < 2:
            continue
        rpts = [
            _map_to_grid_px(px, py, tactical_map, gx0, gy0, g_size)
            for px, py in road.points
        ]
        thick = max(6, int(round((road.width_m / tactical_map.width_m) * g_size * 0.45)))
        for i in range(len(rpts) - 1):
            cv2.line(canvas, rpts[i], rpts[i + 1], (115, 112, 102), thick, cv2.LINE_AA)
            cv2.line(canvas, rpts[i], rpts[i + 1], (218, 175, 80), 1, cv2.LINE_AA)

    # Road waypoints
    for wp in tactical_map.waypoints:
        wx, wy = _map_to_grid_px(wp.x, wp.y, tactical_map, gx0, gy0, g_size)
        reached = wp.name in tactical_map.reached_waypoints
        wp_color = (74, 222, 128) if reached else (56, 189, 248)
        cv2.circle(canvas, (wx, wy), 5, wp_color, -1 if reached else 2, cv2.LINE_AA)

    # Spawn (S) and Initial Target (T)
    sx, sy = _map_to_grid_px(*tactical_map.spawn_point, tactical_map, gx0, gy0, g_size)
    cv2.circle(canvas, (sx, sy), 7, (250, 204, 21), 2, cv2.LINE_AA)
    tx, ty = _map_to_grid_px(*tactical_map.initial_target, tactical_map, gx0, gy0, g_size)
    cv2.circle(canvas, (tx, ty), 7, (239, 68, 68), 2, cv2.LINE_AA)

    # Dynamic targets
    for target in tactical_map.targets.values():
        mx, my = _map_to_grid_px(target.x, target.y, tactical_map, gx0, gy0, g_size)
        cv2.drawMarker(canvas, (mx, my), (248, 113, 113), cv2.MARKER_DIAMOND, 10, 2)

    # Flight trail
    if len(tactical_map.trail) >= 2:
        tpts = np.array(
            [_map_to_grid_px(px, py, tactical_map, gx0, gy0, g_size) for px, py in tactical_map.trail],
            dtype=np.int32,
        )
        cv2.polylines(canvas, [tpts], False, (167, 243, 208), 2, cv2.LINE_AA)

    # Drone icon + heading arrow
    dx_px, dy_px = _map_to_grid_px(telemetry.x, telemetry.y, tactical_map, gx0, gy0, g_size)
    hdg_rad = math.radians(telemetry.heading_deg)
    tip_x = int(round(dx_px + 18 * math.sin(hdg_rad)))
    tip_y = int(round(dy_px - 18 * math.cos(hdg_rad)))
    cv2.arrowedLine(canvas, (dx_px, dy_px), (tip_x, tip_y), (56, 189, 248), 2, cv2.LINE_AA, tipLength=0.45)
    cv2.circle(canvas, (dx_px, dy_px), 6, (34, 197, 94), -1, cv2.LINE_AA)
    cv2.circle(canvas, (dx_px, dy_px), 6, (255, 255, 255), 1, cv2.LINE_AA)

    # Right panel separator & analog clock face
    cv2.line(canvas, (520, 12), (520, height - 12), (48, 60, 78), 1)
    clk_cx, clk_cy, clk_r = 690, 146, 92
    cv2.circle(canvas, (clk_cx, clk_cy), clk_r, (28, 37, 50), -1, cv2.LINE_AA)
    cv2.circle(canvas, (clk_cx, clk_cy), clk_r, (88, 104, 128), 2, cv2.LINE_AA)

    # 12 hour ticks
    for hour_idx in range(12):
        ang = math.radians(hour_idx * 30.0)
        r_in = clk_r - (12 if hour_idx % 3 == 0 else 7)
        x_in = int(round(clk_cx + r_in * math.sin(ang)))
        y_in = int(round(clk_cy - r_in * math.cos(ang)))
        x_out = int(round(clk_cx + clk_r * math.sin(ang)))
        y_out = int(round(clk_cy - clk_r * math.cos(ang)))
        cv2.line(canvas, (x_in, y_in), (x_out, y_out), (148, 163, 184), 2 if hour_idx % 3 == 0 else 1, cv2.LINE_AA)

    # Green clock hand: drone clock bearing from map center
    clk_rad = math.radians(telemetry.clock_angle_deg)
    hx = int(round(clk_cx + (clk_r - 18) * math.sin(clk_rad)))
    hy = int(round(clk_cy - (clk_r - 18) * math.cos(clk_rad)))
    cv2.line(canvas, (clk_cx, clk_cy), (hx, hy), (34, 197, 94), 4, cv2.LINE_AA)

    # Thin cyan hand: drone nose heading
    nx = int(round(clk_cx + (clk_r - 28) * math.sin(hdg_rad)))
    ny = int(round(clk_cy - (clk_r - 28) * math.cos(hdg_rad)))
    cv2.arrowedLine(canvas, (clk_cx, clk_cy), (nx, ny), (56, 189, 248), 2, cv2.LINE_AA, tipLength=0.3)

    # Red dot on rim: bearing from map center to initial target (12:00)
    tgt_center_ang = azimuth_deg(tactical_map.clock_reference, tactical_map.initial_target)
    tgt_rad = math.radians(tgt_center_ang)
    rx = int(round(clk_cx + (clk_r - 4) * math.sin(tgt_rad)))
    ry = int(round(clk_cy - (clk_r - 4) * math.cos(tgt_rad)))
    cv2.circle(canvas, (rx, ry), 5, (239, 68, 68), -1, cv2.LINE_AA)
    cv2.circle(canvas, (clk_cx, clk_cy), 5, (241, 245, 249), -1, cv2.LINE_AA)

    # Telemetry box background
    cv2.rectangle(canvas, (536, 276), (844, 504), (26, 34, 46), -1)
    cv2.rectangle(canvas, (536, 276), (844, 504), (54, 68, 88), 1)

    # Overlay crisp anti-aliased Cyrillic text with Pillow
    pil_img = Image.fromarray(canvas)
    draw = ImageDraw.Draw(pil_img)
    font_title = _load_font(15, bold=True)
    font_axis = _load_font(13, bold=True)
    font_body = _load_font(13, bold=False)
    font_small = _load_font(11, bold=False)

    # Battleship headers A-J and 1-10
    for c in range(tactical_map.grid_cols):
        letter = chr(ord("A") + c)
        cx_t = gx0 + c * cell_w + cell_w * 0.5 - 4
        draw.text((cx_t, 14), letter, fill=(203, 213, 225), font=font_axis)
    for r in range(tactical_map.grid_rows):
        num = str(r + 1)
        cy_t = gy0 + r * cell_h + cell_h * 0.5 - 8
        x_off = 14 if len(num) == 2 else 20
        draw.text((x_off, cy_t), num, fill=(203, 213, 225), font=font_axis)

    # Landmarks on grid
    for lm in tactical_map.landmarks:
        lx, ly = _map_to_grid_px(lm.x, lm.y, tactical_map, gx0, gy0, g_size)
        draw.text((lx + 4, ly - 6), lm.name, fill=(203, 213, 225), font=font_small)

    draw.text((sx + 10, sy + 6), "S (08:30)", fill=(250, 204, 21), font=font_small)
    draw.text((tx + 10, ty - 7), "T (12:00)", fill=(248, 113, 113), font=font_small)

    # Clock numbers 12, 3, 6, 9 + header + legend
    draw.text((592, 14), "ЧАСЫ (ОРИЕНТИР)", fill=(241, 245, 249), font=font_title)
    draw.text((clk_cx - 8, clk_cy - clk_r + 14), "12", fill=(226, 232, 240), font=font_axis)
    draw.text((clk_cx + clk_r - 22, clk_cy - 8), "3", fill=(226, 232, 240), font=font_axis)
    draw.text((clk_cx - 4, clk_cy + clk_r - 28), "6", fill=(226, 232, 240), font=font_axis)
    draw.text((clk_cx - clk_r + 14, clk_cy - 8), "9", fill=(226, 232, 240), font=font_axis)
    draw.text((544, 248), "Зелён: дрон  Голуб: курс  Красн: цель", fill=(148, 163, 184), font=font_small)

    # Russian telemetry lines
    road_label = telemetry.nearest_road or "нет"
    road_state = "на дороге" if telemetry.on_road else f"{telemetry.road_distance_m:.0f} м до дороги"
    lines = [
        (f"Карта: {tactical_map.name}", (248, 250, 252), font_title),
        (f"Размер: {tactical_map.width_m:.0f}x{tactical_map.height_m:.0f} м (кв. 100 м)", (148, 163, 184), font_small),
        (f"Квадрат (Морской бой): {telemetry.grid_cell}", (74, 222, 128), font_axis),
        (f"Часы (от центра): {telemetry.clock_str} ({telemetry.clock_angle_deg:.0f}°)", (74, 222, 128), font_axis),
        (f"Курс: {telemetry.heading_deg:.0f}°   Высота: {telemetry.z:.0f} м", (56, 189, 248), font_body),
        (f"До цели 12:00: {telemetry.target_distance_m:.0f} м (на {telemetry.target_clock_str})", (248, 113, 113), font_body),
        (f"Дорога: {road_label} ({road_state})", (250, 204, 21), font_body),
        (f"Покрытие: {telemetry.visited_cells}/{telemetry.total_cells} кв. ({telemetry.coverage_pct:.1f}%)", (74, 222, 128), font_body),
        (f"Точки дорог: {telemetry.waypoints_reached}/{telemetry.total_waypoints}", (203, 213, 225), font_body),
    ]
    ty_cursor = 286
    for text, color, fnt in lines:
        draw.text((548, ty_cursor), text, fill=color, font=fnt)
        ty_cursor += 23

    return np.asarray(pil_img, dtype=np.uint8)


class TacticalHUDDisplay:
    """Manage optional OpenCV floating HUD window and PNG snapshot exports."""

    def __init__(
        self,
        show_window: bool = False,
        snapshot_path: Optional[str] = None,
        window_name: str = "Princess Drone - Tactical HUD",
        min_interval_s: float = 0.1,
    ) -> None:
        self.show_window = show_window
        self.snapshot_path = snapshot_path
        self.window_name = window_name
        self.min_interval_s = min_interval_s
        self._last_draw_ts: float = 0.0
        self._window_failed: bool = False

    def update(
        self,
        tactical_map: TacticalMap,
        telemetry: TacticalTelemetry,
        force: bool = False,
    ) -> Optional[np.ndarray]:
        """Render HUD frame if throttled interval elapsed, update window and snapshot."""
        now = time.perf_counter()
        if not force and (now - self._last_draw_ts) < self.min_interval_s:
            return None
        self._last_draw_ts = now

        frame_rgb = render_tactical_frame(tactical_map, telemetry)

        if self.snapshot_path:
            out_path = Path(self.snapshot_path)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(frame_rgb).save(out_path)

        if self.show_window and not self._window_failed:
            try:
                frame_bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
                cv2.imshow(self.window_name, frame_bgr)
                cv2.waitKey(1)
            except Exception:
                self._window_failed = True

        return frame_rgb

    def close(self) -> None:
        """Close OpenCV window safely if opened."""
        if self.show_window and not self._window_failed:
            try:
                cv2.destroyWindow(self.window_name)
            except Exception:
                pass


class RichTrainingProgressCallback(BaseCallback):
    """Live Rich terminal progress bar + tactical telemetry & optional HUD window."""

    def __init__(
        self,
        total_timesteps: int,
        hud_display: Optional[TacticalHUDDisplay] = None,
        hud_update_every: int = 10,
        enable_live: bool = True,
        verbose: int = 0,
    ) -> None:
        super().__init__(verbose=verbose)
        self.total_timesteps = max(1, int(total_timesteps))
        self.hud_display = hud_display
        self.hud_update_every = max(1, int(hud_update_every))
        self.enable_live = enable_live

        self._console = Console()
        self._progress: Optional[Progress] = None
        self._task_id = None
        self._live: Optional[Live] = None
        self._start_time: float = 0.0
        self._episodes: int = 0
        self._last_info: Dict[str, object] = {}

    def _build_status_table(self) -> Table:
        """Build single-row tactical telemetry summary table below the progress bar."""
        table = Table(show_header=True, header_style="bold cyan", box=None, pad_edge=False)
        for col_name in ("Квадрат", "Часы", "Дорога", "Покрытие", "Точки", "Эпизод", "Ср. награда", "FPS"):
            table.add_column(col_name, justify="center")

        elapsed = max(1e-3, time.perf_counter() - self._start_time)
        fps = self.num_timesteps / elapsed

        ep_rew = "-"
        if hasattr(self.model, "ep_info_buffer") and len(self.model.ep_info_buffer) > 0:
            mean_r = sum(ep["r"] for ep in self.model.ep_info_buffer) / len(self.model.ep_info_buffer)
            ep_rew = f"{mean_r:.1f}"

        cell = str(self._last_info.get("grid_cell", "-"))
        clk = str(self._last_info.get("clock_str", "-"))
        road = str(self._last_info.get("nearest_road", "-"))
        on_road = bool(self._last_info.get("on_road", False))
        road_str = f"{road} (*)" if on_road else road
        visited = self._last_info.get("visited_cells", 0)
        total_c = self._last_info.get("total_cells", 100)
        cov = float(self._last_info.get("coverage_pct", 0.0))
        wps = self._last_info.get("waypoints_reached", 0)
        tot_wps = self._last_info.get("total_waypoints", 0)

        table.add_row(
            cell,
            clk,
            road_str,
            f"{visited}/{total_c} ({cov:.0f}%)",
            f"{wps}/{tot_wps}",
            str(self._episodes),
            ep_rew,
            f"{fps:.1f}",
        )
        return table

    def _refresh_live(self) -> None:
        """Update progress bar and tactical status table in terminal."""
        if self._progress is None or self._task_id is None:
            return
        self._progress.update(self._task_id, completed=min(self.num_timesteps, self.total_timesteps))
        if self._live is not None:
            self._live.update(Group(self._progress, self._build_status_table()), refresh=True)

    def _on_training_start(self) -> None:
        """Start Rich Live display."""
        self._start_time = time.perf_counter()
        if not self.enable_live:
            return
        self._progress = Progress(
            TextColumn("[bold green]Обучение Принцессы[/]"),
            BarColumn(bar_width=28),
            TaskProgressColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=self._console,
        )
        self._task_id = self._progress.add_task("ppo", total=self.total_timesteps)
        self._live = Live(
            Group(self._progress, self._build_status_table()),
            console=self._console,
            auto_refresh=False,
        )
        self._live.start()

    def _get_tactical_snapshot(self) -> Optional[Tuple[TacticalMap, TacticalTelemetry]]:
        """Extract TacticalMap and latest telemetry from wrapped training environment."""
        try:
            env = self.training_env
            while hasattr(env, "venv"):
                env = env.venv
            envs = getattr(env, "envs", None)
            if not envs:
                return None
            base = envs[0]
            while hasattr(base, "env"):
                base = base.env
            if hasattr(base, "get_tactical_snapshot"):
                return base.get_tactical_snapshot()
        except Exception:
            return None
        return None

    def _on_step(self) -> bool:
        """Track episode completions, update Rich progress bar, and refresh HUD."""
        dones = self.locals.get("dones")
        if dones is not None and len(dones) > 0 and bool(dones[0]):
            self._episodes += 1

        infos = self.locals.get("infos")
        if infos and len(infos) > 0 and isinstance(infos[0], dict):
            self._last_info = infos[0]

        if self.hud_display is not None and (self.num_timesteps % self.hud_update_every == 0):
            snap = self._get_tactical_snapshot()
            if snap is not None:
                self.hud_display.update(snap[0], snap[1])

        if self.enable_live and (self.num_timesteps % self.hud_update_every == 0):
            self._refresh_live()

        return True

    def _on_training_end(self) -> None:
        """Save final HUD snapshot and stop Rich Live cleanly."""
        if self.hud_display is not None:
            snap = self._get_tactical_snapshot()
            if snap is not None:
                self.hud_display.update(snap[0], snap[1], force=True)
            self.hud_display.close()

        if self._live is not None:
            self._refresh_live()
            self._live.stop()
            self._live = None
            self._console.print()
