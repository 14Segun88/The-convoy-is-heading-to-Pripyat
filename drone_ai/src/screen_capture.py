"""Real-time screen and game-window capture using mss and Win32 window detection."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import ctypes
import re
import sys
import threading
import time
from typing import Callable, Deque, Dict, List, Optional, Sequence, Tuple

import cv2
import mss
import numpy as np

_DPI_INITIALIZED = False


def _ensure_dpi_awareness() -> None:
    """Enable Per-Monitor DPI awareness on Windows so Win32 coords match mss pixels."""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED or sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    _DPI_INITIALIZED = True


@dataclass(frozen=True)
class WindowRect:
    """Client-area rectangle of a detected desktop window in physical screen pixels."""

    left: int
    top: int
    width: int
    height: int
    title: str
    hwnd: int = 0

    def as_mss_region(self) -> Dict[str, int]:
        """Convert rectangle into an mss grab region dictionary."""
        return {
            "left": int(self.left),
            "top": int(self.top),
            "width": int(self.width),
            "height": int(self.height),
        }


def find_game_window(
    keywords: Sequence[str] = ("FPVKamikazeDrone", "FPV Kamikaze"),
) -> Optional[WindowRect]:
    """Find the first visible non-minimized window matching any title keyword."""
    if sys.platform != "win32":
        return None
    _ensure_dpi_awareness()

    try:
        import win32gui
    except ImportError:
        return None

    lowered = [kw.lower() for kw in keywords if kw]
    if not lowered:
        return None

    matches: List[WindowRect] = []

    def _enum_cb(hwnd: int, _ctx: object) -> bool:
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd) or ""
        title_l = title.lower()
        if not any(kw in title_l for kw in lowered):
            return True
        try:
            _, _, w, h = win32gui.GetClientRect(hwnd)
            if w <= 0 or h <= 0:
                return True
            left, top = win32gui.ClientToScreen(hwnd, (0, 0))
        except Exception:
            return True
        matches.append(WindowRect(left=left, top=top, width=w, height=h, title=title, hwnd=hwnd))
        return False

    try:
        win32gui.EnumWindows(_enum_cb, None)
    except Exception:
        return None
    return matches[0] if matches else None


class ScreenCapture:
    """Capture frames from the game window or monitor and preprocess for vision/RL.

    When ``grayscale=True``, frames are returned with shape ``(H, W, 1)`` so they remain
    compatible with standard image/CNN pipelines. Otherwise shape is ``(H, W, 3)`` RGB.
    """

    def __init__(
        self,
        monitor_index: int = 1,
        target_size: Tuple[int, int] = (640, 480),
        window_title_keywords: Sequence[str] = ("FPVKamikazeDrone", "FPV Kamikaze"),
        auto_detect_window: bool = True,
        grayscale: bool = False,
        normalize: bool = False,
        roi: Optional[Tuple[int, int, int, int]] = None,
        frame_source: Optional[Callable[[], np.ndarray]] = None,
        preserve_hot_peaks: bool = False,
        prefer_dxgi: bool = False,
        dxgi_target_fps: int = 60,
    ) -> None:
        _ensure_dpi_awareness()
        self.monitor_index = monitor_index
        self.target_size = (int(target_size[0]), int(target_size[1]))
        self.window_title_keywords = tuple(window_title_keywords)
        self.auto_detect_window = auto_detect_window
        self.grayscale = grayscale
        self.normalize = normalize
        self.roi = roi
        self.frame_source = frame_source
        self.preserve_hot_peaks = bool(preserve_hot_peaks)
        self.prefer_dxgi = bool(prefer_dxgi)
        self.dxgi_target_fps = max(15, int(dxgi_target_fps))

        self._thread_local = threading.local()
        self._sct_lock = threading.Lock()
        self._sct_instances: List[mss.base.MSSBase] = []
        self._dxcam = None
        self._dxcam_region: Optional[Tuple[int, int, int, int]] = None
        self._dxcam_device_idx: int = -1
        self._dxcam_output_idx: int = -1
        self._dxcam_failed: bool = False
        self.capture_backend: str = "mss"
        self.dxcam_error: str = ""
        self._timestamps: Deque[float] = deque(maxlen=60)
        self._window_rect: Optional[WindowRect] = None
        if self.auto_detect_window and self.frame_source is None:
            self.refresh_window()

    def _get_sct(self) -> mss.base.MSSBase:
        """Lazily create a thread-local mss instance and track it for cleanup."""
        sct = getattr(self._thread_local, "sct", None)
        if sct is None:
            sct_cls = getattr(mss, "MSS", mss.mss)
            sct = sct_cls()
            self._thread_local.sct = sct
            with self._sct_lock:
                self._sct_instances.append(sct)
        return sct

    def refresh_window(self) -> Optional[WindowRect]:
        """Re-scan desktop windows for the target game client area."""
        old_rect = self._window_rect
        if not self.auto_detect_window or self.frame_source is not None:
            self._window_rect = None
            return None
        self._window_rect = find_game_window(self.window_title_keywords)
        if self._window_rect != old_rect:
            self._stop_dxcam()
        return self._window_rect

    def _stop_dxcam(self) -> None:
        """Stop and release any active dxcam Desktop Duplication stream."""
        cam = self._dxcam
        self._dxcam = None
        self._dxcam_region = None
        self._dxcam_device_idx = -1
        self._dxcam_output_idx = -1
        if cam is not None:
            try:
                cam.stop()
            except Exception:
                pass
            try:
                cam.release()
            except Exception:
                pass

    @staticmethod
    def _resolve_dxcam_device_output(
        dxcam_mod: object,
        mon: Dict[str, object],
    ) -> Tuple[int, int]:
        """Resolve matching (device_idx, output_idx) across multi-GPU systems via dxcam.output_info()."""
        info = str(getattr(dxcam_mod, "output_info", lambda: "")() or "")
        entries: List[Tuple[int, int, int, int, bool]] = []
        for line in info.splitlines():
            m = re.search(
                r"Device\[(\d+)\]\s+Output\[(\d+)\]:\s*Res:\((\d+),\s*(\d+)\).*Primary:(True|False)",
                line,
            )
            if m:
                entries.append(
                    (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5) == "True")
                )
        if not entries:
            return 0, 0
        mw, mh = int(mon.get("width", 0)), int(mon.get("height", 0))  # type: ignore[arg-type]
        m_prim = mon.get("is_primary")
        for dev_i, out_i, rw, rh, is_prim in entries:
            if rw == mw and rh == mh and (m_prim is None or bool(m_prim) == is_prim):
                return dev_i, out_i
        for dev_i, out_i, rw, rh, _ in entries:
            if rw == mw and rh == mh:
                return dev_i, out_i
        if m_prim is True:
            for dev_i, out_i, _, _, is_prim in entries:
                if is_prim:
                    return dev_i, out_i
        return entries[0][0], entries[0][1]

    def _ensure_dxcam(self, region: Dict[str, int]) -> bool:
        """Lazily initialize or reconfigure dxcam Desktop Duplication for region."""
        if not self.prefer_dxgi or self._dxcam_failed or sys.platform != "win32":
            return False
        monitors = self._get_sct().monitors
        if len(monitors) <= 1:
            return False
        rcx = int(region["left"]) + int(region["width"]) // 2
        rcy = int(region["top"]) + int(region["height"]) // 2
        mon_idx = self.monitor_index if 1 <= self.monitor_index < len(monitors) else 1
        for idx in range(1, len(monitors)):
            m = monitors[idx]
            if (
                int(m["left"]) <= rcx < int(m["left"]) + int(m["width"])
                and int(m["top"]) <= rcy < int(m["top"]) + int(m["height"])
            ):
                mon_idx = idx
                break
        mon = monitors[mon_idx]
        m_left, m_top = int(mon["left"]), int(mon["top"])
        m_w, m_h = int(mon["width"]), int(mon["height"])
        rx1 = max(0, min(m_w - 2, int(region["left"]) - m_left))
        ry1 = max(0, min(m_h - 2, int(region["top"]) - m_top))
        rx2 = max(rx1 + 2, min(m_w, int(region["left"]) - m_left + int(region["width"])))
        ry2 = max(ry1 + 2, min(m_h, int(region["top"]) - m_top + int(region["height"])))
        if (rx2 - rx1) < 32 or (ry2 - ry1) < 32:
            return False
        desired_region = (rx1, ry1, rx2, ry2)
        try:
            import dxcam

            device_idx, output_idx = self._resolve_dxcam_device_output(dxcam, mon)
            if (
                self._dxcam is not None
                and self._dxcam_region == desired_region
                and self._dxcam_device_idx == device_idx
                and self._dxcam_output_idx == output_idx
            ):
                return True
            self._stop_dxcam()
            cam = dxcam.create(device_idx=device_idx, output_idx=output_idx, output_color="RGB")
            cam.start(region=desired_region, target_fps=self.dxgi_target_fps, video_mode=True)
            self._dxcam = cam
            self._dxcam_region = desired_region
            self._dxcam_device_idx = device_idx
            self._dxcam_output_idx = output_idx
            self.capture_backend = f"dxcam(d{device_idx}:o{output_idx})"
            self.dxcam_error = ""
            return True
        except Exception as exc:
            self._stop_dxcam()
            self._dxcam_failed = True
            self.capture_backend = "mss"
            self.dxcam_error = f"{type(exc).__name__}: {exc}"
            return False

    @property
    def window_rect(self) -> Optional[WindowRect]:
        """Return currently detected game window rectangle, if any."""
        return self._window_rect

    def get_monitors(self) -> List[Dict[str, int]]:
        """Return list of monitor dicts reported by mss."""
        return list(self._get_sct().monitors)

    def _get_base_region(self) -> Dict[str, int]:
        """Return active window client bounds or fallback monitor bounds."""
        if self._window_rect is not None:
            return self._window_rect.as_mss_region()
        monitors = self._get_sct().monitors
        if 0 <= self.monitor_index < len(monitors):
            idx = self.monitor_index
        else:
            idx = 1 if len(monitors) > 1 else 0
        m = monitors[idx]
        return {
            "left": int(m["left"]),
            "top": int(m["top"]),
            "width": int(m["width"]),
            "height": int(m["height"]),
        }

    def _apply_roi(self, base: Dict[str, int]) -> Dict[str, int]:
        """Apply optional relative ROI (x, y, width, height) clamped to base region."""
        if self.roi is None:
            return base
        rx, ry, rw, rh = self.roi
        rx_c = max(0, min(int(rx), base["width"] - 1))
        ry_c = max(0, min(int(ry), base["height"] - 1))
        rw_c = max(1, min(int(rw), base["width"] - rx_c))
        rh_c = max(1, min(int(rh), base["height"] - ry_c))
        return {
            "left": base["left"] + rx_c,
            "top": base["top"] + ry_c,
            "width": rw_c,
            "height": rh_c,
        }

    @staticmethod
    def _to_rgb(raw: np.ndarray) -> np.ndarray:
        """Normalize raw frame array into contiguous 3-channel uint8 RGB."""
        if raw.ndim == 2:
            return cv2.cvtColor(raw, cv2.COLOR_GRAY2RGB)
        if raw.ndim == 3 and raw.shape[2] == 4:
            return cv2.cvtColor(raw, cv2.COLOR_BGRA2RGB)
        if raw.ndim == 3 and raw.shape[2] == 3:
            return np.asarray(raw, dtype=np.uint8)
        raise ValueError(f"Unsupported frame shape: {raw.shape}")

    @staticmethod
    def _downscale_preserve_hot(
        rgb_frame: np.ndarray, target_w: int, target_h: int
    ) -> np.ndarray:
        """Downscale with INTER_AREA while preserving pinpoint hot thermal outliers."""
        base = cv2.resize(rgb_frame, (target_w, target_h), interpolation=cv2.INTER_AREA)
        h, w = rgb_frame.shape[:2]
        sx = max(1, int(round(w / float(target_w))))
        sy = max(1, int(round(h / float(target_h))))

        gray = (
            rgb_frame
            if rgb_frame.ndim == 2
            else cv2.cvtColor(rgb_frame[..., :3], cv2.COLOR_RGB2GRAY)
        )
        row_means = gray.mean(axis=1)
        non_sky = np.flatnonzero(row_means >= 30.0)
        sky_y = int(non_sky[0]) if non_sky.size > 0 else h

        bg_small = cv2.GaussianBlur(
            cv2.resize(
                gray,
                (max(8, w // 8), max(8, h // 8)),
                interpolation=cv2.INTER_AREA,
            ),
            (9, 9),
            0,
        )
        bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)
        hot_src = (gray >= 170) & ((gray.astype(np.float32) - bg.astype(np.float32)) >= 48.0)
        if sky_y >= 8:
            hot_src[: min(h, sky_y + 8), :] = False
        if not np.any(hot_src):
            return base

        # Drop isolated 1-pixel UE5 film grain before preserving true tiny targets.
        nbr = cv2.boxFilter(
            hot_src.astype(np.uint8), ddepth=cv2.CV_16S, ksize=(3, 3), normalize=False
        )
        hot_clean = (hot_src & (nbr >= 2)).astype(np.uint8)
        if not np.any(hot_clean):
            return base

        k = cv2.getStructuringElement(cv2.MORPH_RECT, (sx, sy))
        dil_rgb = cv2.dilate(rgb_frame, k)
        dil_hot = cv2.dilate(hot_clean, k)
        hot_down = cv2.resize(dil_hot, (target_w, target_h), interpolation=cv2.INTER_NEAREST) > 0
        peak_down = cv2.resize(dil_rgb, (target_w, target_h), interpolation=cv2.INTER_NEAREST)
        out = base.copy()
        out[hot_down] = np.maximum(out[hot_down], peak_down[hot_down])
        return out

    def _preprocess(self, rgb_frame: np.ndarray) -> np.ndarray:
        """Resize, convert color mode, and optionally normalize frame."""
        target_w, target_h = self.target_size
        h, w = rgb_frame.shape[:2]
        if (w, h) != (target_w, target_h):
            if self.preserve_hot_peaks and (w > target_w or h > target_h):
                rgb_frame = self._downscale_preserve_hot(rgb_frame, target_w, target_h)
            else:
                interp = cv2.INTER_AREA if (w > target_w or h > target_h) else cv2.INTER_LINEAR
                rgb_frame = cv2.resize(rgb_frame, (target_w, target_h), interpolation=interp)

        if self.grayscale:
            out = cv2.cvtColor(rgb_frame, cv2.COLOR_RGB2GRAY)[..., np.newaxis]
        else:
            out = rgb_frame

        if self.normalize:
            return out.astype(np.float32) / 255.0
        return out.astype(np.uint8, copy=False)

    def capture(self) -> np.ndarray:
        """Capture one frame, preprocess to target_size, and update rolling FPS."""
        if self.frame_source is not None:
            rgb = self._to_rgb(np.asarray(self.frame_source()))
            if self.roi is not None:
                rx, ry, rw, rh = self.roi
                h, w = rgb.shape[:2]
                x0 = max(0, min(int(rx), w - 1))
                y0 = max(0, min(int(ry), h - 1))
                x1 = max(x0 + 1, min(x0 + int(rw), w))
                y1 = max(y0 + 1, min(y0 + int(rh), h))
                rgb = rgb[y0:y1, x0:x1]
        else:
            region = self._apply_roi(self._get_base_region())
            target_w, target_h = self.target_size
            rgb = None
            if self._ensure_dxcam(region) and self._dxcam is not None:
                try:
                    raw_rgb = self._dxcam.get_latest_frame()
                    if raw_rgb is not None and raw_rgb.size > 0:
                        if (
                            not self.preserve_hot_peaks
                            and (raw_rgb.shape[1] > target_w or raw_rgb.shape[0] > target_h)
                        ):
                            rgb = cv2.resize(
                                raw_rgb, (target_w, target_h), interpolation=cv2.INTER_LINEAR
                            )
                        else:
                            rgb = np.asarray(raw_rgb, dtype=np.uint8)
                except Exception:
                    rgb = None
            if rgb is None:
                shot = self._get_sct().grab(region)
                raw = np.asarray(shot)
                if (
                    not self.preserve_hot_peaks
                    and raw.ndim == 3
                    and raw.shape[2] == 4
                    and (raw.shape[1] > target_w or raw.shape[0] > target_h)
                ):
                    resized_bgra = cv2.resize(
                        raw, (target_w, target_h), interpolation=cv2.INTER_LINEAR
                    )
                    rgb = cv2.cvtColor(resized_bgra, cv2.COLOR_BGRA2RGB)
                else:
                    rgb = self._to_rgb(raw)

        frame = self._preprocess(rgb)
        self._timestamps.append(time.perf_counter())
        return frame

    def capture_region(self, x: int, y: int, width: int, height: int) -> np.ndarray:
        """Capture a raw RGB uint8 sub-region relative to the active window or monitor."""
        if width <= 0 or height <= 0:
            raise ValueError("width and height must be positive")
        if self.frame_source is not None:
            rgb = self._to_rgb(np.asarray(self.frame_source()))
            h, w = rgb.shape[:2]
            x0 = max(0, min(int(x), w - 1))
            y0 = max(0, min(int(y), h - 1))
            x1 = max(x0 + 1, min(x0 + int(width), w))
            y1 = max(y0 + 1, min(y0 + int(height), h))
            return np.ascontiguousarray(rgb[y0:y1, x0:x1])

        base = self._get_base_region()
        region = {
            "left": base["left"] + int(x),
            "top": base["top"] + int(y),
            "width": int(width),
            "height": int(height),
        }
        shot = self._get_sct().grab(region)
        return self._to_rgb(np.asarray(shot))

    def get_fps(self) -> float:
        """Return rolling capture FPS over the recent capture window."""
        if len(self._timestamps) < 2:
            return 0.0
        elapsed = self._timestamps[-1] - self._timestamps[0]
        if elapsed <= 0:
            return 0.0
        return (len(self._timestamps) - 1) / elapsed

    def benchmark(self, n_frames: int = 60) -> Dict[str, float]:
        """Measure capture throughput (FPS) and frame latency statistics in ms."""
        if n_frames <= 0:
            raise ValueError("n_frames must be positive")
        latencies_ms: List[float] = []
        t_start = time.perf_counter()
        for _ in range(n_frames):
            t0 = time.perf_counter()
            self.capture()
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        total_s = time.perf_counter() - t_start
        arr = np.asarray(latencies_ms, dtype=np.float64)
        return {
            "frames": float(n_frames),
            "total_s": float(total_s),
            "fps": float(n_frames / total_s) if total_s > 0 else 0.0,
            "avg_ms": float(np.mean(arr)),
            "p95_ms": float(np.percentile(arr, 95)),
            "min_ms": float(np.min(arr)),
            "max_ms": float(np.max(arr)),
        }

    def close(self) -> None:
        """Release all DXGI and mss capture handles opened by this instance."""
        self._stop_dxcam()
        with self._sct_lock:
            instances = list(self._sct_instances)
            self._sct_instances.clear()
        for sct in instances:
            try:
                sct.close()
            except Exception:
                pass
        if hasattr(self._thread_local, "sct"):
            delattr(self._thread_local, "sct")

    def __enter__(self) -> "ScreenCapture":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
