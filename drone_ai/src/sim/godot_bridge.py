"""TCP NDJSON bridge client and process launcher for the Godot 4 FPV Drone Swarm Simulator."""

from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
from PIL import Image


DEFAULT_BRIDGE_HOST = "127.0.0.1"
DEFAULT_BRIDGE_PORT = 19850


def find_godot_executable(extra_paths: Sequence[str | Path] = ()) -> Optional[Path]:
    """Locate portable Godot 4 executable on D:\\Godot, C:\\Godot, or PATH."""
    candidates: List[Path] = [Path(p) for p in extra_paths]
    env_exe = os.environ.get("GODOT_EXE", "").strip()
    if env_exe:
        candidates.append(Path(env_exe))

    for folder in (Path(r"D:\Godot"), Path(r"C:\Godot")):
        if folder.is_dir():
            for exe in sorted(folder.glob("Godot_v4*_win64.exe"), reverse=True):
                if "_console" not in exe.name.lower():
                    candidates.append(exe)
            for exe in sorted(folder.glob("Godot*.exe"), reverse=True):
                if "_console" not in exe.name.lower():
                    candidates.append(exe)

    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def default_godot_project_dir() -> Path:
    """Return workspace-level godot_sim/ project directory."""
    # drone_ai/src/sim/godot_bridge.py -> parents[3] is workspace root
    return Path(__file__).resolve().parents[3] / "godot_sim"


def launch_godot_sim(
    godot_exe: Optional[str | Path] = None,
    project_dir: Optional[str | Path] = None,
    port: int = DEFAULT_BRIDGE_PORT,
    headless: bool = False,
) -> subprocess.Popen:
    """Launch the Godot 4 simulator process listening on the requested TCP bridge port."""
    exe = Path(godot_exe) if godot_exe else find_godot_executable()
    if exe is None or not exe.is_file():
        raise FileNotFoundError(
            "Godot 4 executable not found. Install portable Godot 4 into D:\\Godot or set GODOT_EXE."
        )
    proj = Path(project_dir) if project_dir else default_godot_project_dir()
    if not (proj / "project.godot").is_file():
        raise FileNotFoundError(f"Godot project.godot not found in {proj}")

    cmd = [str(exe), "--path", str(proj)]
    if headless:
        cmd.append("--headless")
    cmd.extend(["--", f"--bridge-port={int(port)}"])
    return subprocess.Popen(cmd, cwd=str(proj))


def decode_jpeg_b64(b64_str: str) -> Optional[np.ndarray]:
    """Decode base64 JPEG from Godot SimBridge into an HxWx3 uint8 RGB numpy array."""
    if not b64_str:
        return None
    raw = base64.b64decode(b64_str)
    with Image.open(io.BytesIO(raw)) as im:
        return np.asarray(im.convert("RGB"), dtype=np.uint8)


class GodotSimClient:
    """Synchronous low-latency NDJSON TCP client for Godot 4 SimBridge."""

    def __init__(
        self,
        host: str = DEFAULT_BRIDGE_HOST,
        port: int = DEFAULT_BRIDGE_PORT,
        timeout_s: float = 20.0,
        connect_wait_s: float = 60.0,
    ) -> None:
        self.host = str(host)
        self.port = int(port)
        self.timeout_s = float(timeout_s)
        self.connect_wait_s = float(connect_wait_s)
        self._sock: Optional[socket.socket] = None
        self._rfile: Optional[Any] = None

    def connect(self, wait_s: Optional[float] = None) -> None:
        """Connect to running Godot SimBridge, retrying until ready or wait_s elapses."""
        budget = self.connect_wait_s if wait_s is None else float(wait_s)
        deadline = time.monotonic() + max(0.2, budget)
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=self.timeout_s)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(self.timeout_s)
                self._sock = sock
                self._rfile = sock.makefile("r", encoding="utf-8", newline="\n")
                resp = self.ping()
                if resp.get("ok"):
                    return
            except OSError as exc:
                last_err = exc
                self.close()
                time.sleep(0.15)
        raise ConnectionError(
            f"Could not connect to Godot SimBridge at {self.host}:{self.port}: {last_err}"
        )

    def close(self) -> None:
        """Close TCP connection cleanly."""
        if self._rfile is not None:
            try:
                self._rfile.close()
            except Exception:
                pass
            self._rfile = None
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def __enter__(self) -> "GodotSimClient":
        self.connect()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def request(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Send one JSON command line and return parsed JSON response dict."""
        if self._sock is None or self._rfile is None:
            raise ConnectionError("GodotSimClient is not connected.")
        wire = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        self._sock.sendall(wire)
        line = self._rfile.readline()
        if not line:
            raise ConnectionError("Godot SimBridge closed the connection.")
        return json.loads(line)

    def ping(self) -> Dict[str, Any]:
        return self.request({"cmd": "ping"})

    def set_config(
        self,
        time_scale: Optional[float] = None,
        step_mode: Optional[bool] = None,
        camera_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        msg: Dict[str, Any] = {"cmd": "set_config"}
        if time_scale is not None:
            msg["time_scale"] = float(time_scale)
        if step_mode is not None:
            msg["step_mode"] = bool(step_mode)
        if camera_mode is not None:
            msg["camera_mode"] = str(camera_mode)
        return self.request(msg)

    def reset(
        self,
        scenario: str = "single_boat",
        seed: int = 0,
        step_mode: Optional[bool] = None,
        want_frames: Sequence[str] = (),
    ) -> Dict[str, Any]:
        msg: Dict[str, Any] = {
            "cmd": "reset",
            "scenario": str(scenario),
            "seed": int(seed),
            "want_frames": list(want_frames),
        }
        if step_mode is not None:
            msg["step_mode"] = bool(step_mode)
        return self.request(msg)

    def step(
        self,
        units: Mapping[str, Mapping[str, float]],
        n_ticks: int = 2,
        want_frames: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Advance physics synchronously by n_ticks (each 1/60s) and return full state."""
        return self.request(
            {
                "cmd": "step",
                "n_ticks": int(n_ticks),
                "units": dict(units),
                "want_frames": list(want_frames),
            }
        )

    def control(
        self,
        units: Mapping[str, Mapping[str, float]],
        want_frames: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Send real-time control commands without pausing Godot's live 60 FPS loop."""
        return self.request(
            {
                "cmd": "control",
                "units": dict(units),
                "want_frames": list(want_frames),
            }
        )

    def get_state(self, want_frames: Sequence[str] = ()) -> Dict[str, Any]:
        return self.request({"cmd": "state", "want_frames": list(want_frames)})
