"""Interactive screenshot dataset collector with duplicate filtering and metadata log."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import time
from typing import Optional, Tuple, Union

import numpy as np
from PIL import Image
from rich.console import Console
from rich.live import Live
from rich.table import Table

from ..screen_capture import ScreenCapture
from .flight_recorder import KeyboardStateTracker

_IMG_PATTERN = re.compile(r"^img_(\d+)\.(?:jpg|jpeg|png)$", re.IGNORECASE)


class ScreenshotCollector:
    """Save numbered high-res screenshots from the game window for YOLO labeling."""

    def __init__(
        self,
        save_dir: Union[str, Path],
        screen_capture: Optional[ScreenCapture] = None,
        min_frame_diff: float = 3.0,
        image_format: str = "jpg",
        jpeg_quality: int = 92,
    ) -> None:
        self.save_dir = Path(save_dir)
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self.screen_capture = screen_capture or ScreenCapture(
            target_size=(1280, 720),
            auto_detect_window=True,
        )
        self.min_frame_diff = float(min_frame_diff)
        fmt = image_format.lower().lstrip(".")
        if fmt not in ("jpg", "jpeg", "png"):
            raise ValueError(f"Unsupported image_format: {image_format!r}")
        self.image_format = "jpg" if fmt in ("jpg", "jpeg") else "png"
        self.jpeg_quality = int(jpeg_quality)

        self._prev_frame: Optional[np.ndarray] = None
        self._next_index: int = self._discover_next_index()
        self.saved_count: int = 0
        self.last_saved_path: Optional[Path] = None

    def _discover_next_index(self) -> int:
        """Resume numbering after the highest existing img_NNNNN.* in save_dir."""
        max_idx = 0
        for item in self.save_dir.iterdir():
            m = _IMG_PATTERN.match(item.name)
            if m:
                max_idx = max(max_idx, int(m.group(1)))
        return max_idx + 1

    def capture_one(
        self,
        tag: str = "manual",
        skip_if_similar: bool = False,
    ) -> Optional[Path]:
        """Capture one frame, filter duplicates if requested, and log metadata."""
        frame = self.screen_capture.capture()
        if self._prev_frame is None:
            frame_diff = 255.0
        else:
            diff = np.abs(frame.astype(np.float32) - self._prev_frame.astype(np.float32))
            frame_diff = float(np.mean(diff))

        if skip_if_similar and self._prev_frame is not None and frame_diff < self.min_frame_diff:
            return None

        filename = f"img_{self._next_index:05d}.{self.image_format}"
        out_path = self.save_dir / filename
        img = Image.fromarray(frame)
        if self.image_format == "jpg":
            img.save(out_path, format="JPEG", quality=self.jpeg_quality)
        else:
            img.save(out_path, format="PNG")

        record = {
            "filename": filename,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "width": int(frame.shape[1]),
            "height": int(frame.shape[0]),
            "tag": tag,
            "frame_diff": round(frame_diff, 3),
        }
        with (self.save_dir / "metadata.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

        self._prev_frame = frame
        self._next_index += 1
        self.saved_count += 1
        self.last_saved_path = out_path
        return out_path

    def run_interactive(
        self,
        burst_interval_s: float = 1.5,
        auto_burst: bool = False,
        max_seconds: Optional[float] = None,
    ) -> int:
        """Poll F9 (manual), F8 (toggle auto-burst), and F12 (exit) with Rich live status."""
        tracker = KeyboardStateTracker(["f8", "f9", "f12"])
        console = Console()
        burst_on = bool(auto_burst)
        last_burst_ts = 0.0
        start_ts = time.perf_counter()

        def _status_table() -> Table:
            tbl = Table(show_header=True, header_style="bold cyan")
            for col in ("Автосбор (F8)", "Сохранено", "Последний файл", "Горячие клавиши"):
                tbl.add_column(col, justify="center")
            tbl.add_row(
                "[bold green]ВКЛ[/]" if burst_on else "[dim]ВЫКЛ[/]",
                str(self.saved_count),
                self.last_saved_path.name if self.last_saved_path else "-",
                "F9: кадр | F8: авто | F12: выход",
            )
            return tbl

        with Live(_status_table(), console=console, auto_refresh=False) as live:
            live.refresh()
            while True:
                now = time.perf_counter()
                if max_seconds is not None and (now - start_ts) >= max_seconds:
                    break

                tracker.poll()
                if tracker.was_just_pressed("f12"):
                    break
                if tracker.was_just_pressed("f8"):
                    burst_on = not burst_on
                    live.update(_status_table(), refresh=True)
                if tracker.was_just_pressed("f9"):
                    self.capture_one(tag="manual", skip_if_similar=False)
                    live.update(_status_table(), refresh=True)

                if burst_on and (now - last_burst_ts) >= burst_interval_s:
                    last_burst_ts = now
                    if self.capture_one(tag="burst", skip_if_similar=True) is not None:
                        live.update(_status_table(), refresh=True)

                time.sleep(0.05)

        return self.saved_count
