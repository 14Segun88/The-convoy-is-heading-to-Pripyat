"""Console live progress bar and non-blocking Windows audio alerts for thermal recon."""

from __future__ import annotations

import sys
import threading
import time
from typing import Any, Callable, Optional, Sequence, Tuple

from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)


def _default_beep(freq_hz: int, duration_ms: int) -> None:
    """Emit a Windows audio tone safely without raising on headless setups."""
    if sys.platform != "win32":
        return
    try:
        import winsound

        winsound.Beep(int(freq_hz), int(duration_ms))
    except Exception:
        pass


class SoundNotifier:
    """Non-blocking audio notifier with cooldown for target detection, confirmation, and finish."""

    def __init__(
        self,
        enabled: bool = True,
        detect_cooldown_s: float = 1.2,
        beeper: Optional[Callable[[int, int], None]] = None,
        async_play: bool = True,
        inter_beep_gap_s: float = 0.06,
    ) -> None:
        self.enabled = bool(enabled)
        self.detect_cooldown_s = max(0.0, float(detect_cooldown_s))
        self.inter_beep_gap_s = max(0.0, float(inter_beep_gap_s))
        self._beeper = beeper or _default_beep
        self._async_play = bool(async_play)
        self._lock = threading.Lock()
        self._last_detect_ts: float = -1e9
        self._last_detect_count: int = 0

    def _play_tones(self, tones: Sequence[Tuple[int, int]], skip_if_busy: bool) -> bool:
        if not self.enabled:
            return False
        if skip_if_busy and not self._lock.acquire(blocking=False):
            return False

        def _worker(holds_lock: bool) -> None:
            got = holds_lock
            try:
                if not got:
                    self._lock.acquire()
                    got = True
                for idx, (freq_hz, duration_ms) in enumerate(tones):
                    if idx > 0 and self._async_play and self.inter_beep_gap_s > 0.0:
                        time.sleep(self.inter_beep_gap_s)
                    self._beeper(int(freq_hz), int(duration_ms))
            finally:
                if got:
                    self._lock.release()

        if self._async_play:
            threading.Thread(
                target=_worker,
                args=(skip_if_busy,),
                daemon=True,
                name="recon-sound-alert",
            ).start()
        else:
            _worker(skip_if_busy)
        return True

    def reset_detection_count(self) -> None:
        """Reset last alerted silhouette count after empty frames or pause."""
        self._last_detect_count = 0

    def play_target_detected(self, count: int = 1, now: Optional[float] = None) -> bool:
        """Play N short beeps (capped at 6) for N detected targets on appear or rising count."""
        if not self.enabled:
            return False
        beeps = max(1, min(int(count), 6))
        ts = time.monotonic() if now is None else float(now)
        rising_count = self._last_detect_count > 0 and beeps > self._last_detect_count
        if not rising_count and (ts - self._last_detect_ts) < self.detect_cooldown_s:
            return False
        self._last_detect_ts = ts
        self._last_detect_count = beeps
        tones = tuple((1050, 90) for _ in range(beeps))
        return self._play_tones(tones, skip_if_busy=(not rising_count))

    def play_target_confirmed(self) -> bool:
        """Play celebratory double-beep after zooming and confirming a target."""
        return self._play_tones(((1350, 80), (1750, 110)), skip_if_busy=False)

    def play_complete(self) -> bool:
        """Play three-tone completion chime when all recon/practice rounds finish."""
        return self._play_tones(((1050, 75), (1350, 75), (1850, 130)), skip_if_busy=False)


class ReconConsoleProgress:
    """Throttled Rich console progress bar context manager for turret practice and recon."""

    def __init__(
        self,
        total_targets: Optional[int],
        title: str = "Обучение турели",
        enabled: bool = True,
        min_update_interval_s: float = 0.12,
    ) -> None:
        self.total_targets = int(total_targets) if (total_targets is not None and int(total_targets) > 0) else None
        self.title = str(title)
        self.enabled = bool(enabled)
        self.min_update_interval_s = max(0.0, float(min_update_interval_s))
        self._progress: Optional[Progress] = None
        self._task_id: Optional[TaskID] = None
        self._last_update_ts: float = -1e9
        self._last_completed: int = -1

    def __enter__(self) -> ReconConsoleProgress:
        if not self.enabled:
            return self
        count_col = MofNCompleteColumn() if self.total_targets is not None else TaskProgressColumn()
        self._progress = Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.description}"),
            BarColumn(bar_width=26),
            count_col,
            TextColumn("{task.fields[status]}"),
            TimeElapsedColumn(),
            transient=False,
        )
        self._progress.__enter__()
        self._task_id = self._progress.add_task(
            self.title,
            total=self.total_targets,
            completed=0,
            status="ожидание...",
        )
        return self

    def update(self, completed: int, status: str, force: bool = False) -> None:
        """Update progress bar counts and live status text with update throttling."""
        if not self.enabled or self._progress is None or self._task_id is None:
            return
        comp_val = max(0, int(completed))
        now = time.monotonic()
        if (
            not force
            and comp_val == self._last_completed
            and (now - self._last_update_ts) < self.min_update_interval_s
        ):
            return
        self._last_completed = comp_val
        self._last_update_ts = now
        self._progress.update(self._task_id, completed=comp_val, status=str(status))

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._progress is not None:
            try:
                self._progress.__exit__(exc_type, exc, tb)
            finally:
                self._progress = None
                self._task_id = None
