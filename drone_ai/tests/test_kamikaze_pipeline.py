"""Unit tests for Kamikaze RGB dataset conversion, YOLO batch curation, and RGB policy gating."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

from run_recon_kamikaze import PolicyFrameStacker, should_process_kamikaze_rgb_frame
from src.detection.kamikaze_dataset import (
    action_row_to_vector,
    build_kamikaze_bc_dataset,
    crop_kamikaze_4x3,
    extract_kamikaze_yolo_batch,
    is_kamikaze_fpv_frame,
    resolve_confirmed_kill_sorties,
)
from src.navigation.bc_trainer import DemoStackDataset
from src.utils.config import PROJECT_ROOT


def _write_rgb_frame(path: Path, color: tuple[int, int, int], width: int = 960, height: int = 540) -> None:
    arr = np.zeros((height, width, 3), dtype=np.uint8)
    margin = width // 12
    arr[:, margin : width - margin, 0] = color[0]
    arr[:, margin : width - margin, 1] = color[1]
    arr[:, margin : width - margin, 2] = color[2]
    Image.fromarray(arr).save(path, quality=92)


def test_crop_kamikaze_4x3_and_action_row_to_vector() -> None:
    """Verify 4:3 pillarbox removal on 16:9 captures and KeyboardMouse action vector signs."""
    pillarboxed = np.zeros((540, 960, 3), dtype=np.uint8)
    pillarboxed[:, 80:880, 1] = 140
    cropped = crop_kamikaze_4x3(pillarboxed)
    assert cropped.shape == (540, 800, 3)

    full_16x9 = np.full((540, 960, 3), 120, dtype=np.uint8)
    assert crop_kamikaze_4x3(full_16x9).shape == (540, 960, 3)

    vec = action_row_to_vector({"keys": ["w", "d"], "dx": 30, "dy": -30}, mouse_scale_px=60.0)
    assert vec.dtype == np.float32
    assert np.allclose(vec, np.array([0.5, 0.5, 1.0, 1.0], dtype=np.float32))

    clamped = action_row_to_vector({"keys": ["s", "a"], "dx": -240, "dy": 240}, mouse_scale_px=60.0)
    assert np.allclose(clamped, np.array([-1.0, -1.0, -1.0, -1.0], dtype=np.float32))


def test_kamikaze_bc_dataset_and_yolo_batch_pipeline(tmp_path: Path) -> None:
    """Verify BC export, bad-JSON resilience, confirmed-kill resolution, and cropped YOLO batch."""
    kdir = tmp_path / "kamikaze_rgb_demos"
    kl = tmp_path / "kill_log.jsonl"

    # Sortie 001: tiny 3-frame glitch fragment (< min_frames)
    s1 = kdir / "sortie_001"
    s1.mkdir(parents=True)
    for i in range(3):
        _write_rgb_frame(s1 / f"frame_{i:05d}.jpg", (180, 80, 40), width=480, height=270)
    (s1 / "meta.json").write_text(
        json.dumps({"sortie_id": "sortie_001", "target": {"target_tag": "tag_a", "zone": "indoor"}}),
        encoding="utf-8",
    )

    # Sortie 002: valid 18-frame confirmed indoor kill with 1 corrupted actions.jsonl line
    s2 = kdir / "sortie_002"
    s2.mkdir(parents=True)
    action_lines = []
    for i in range(18):
        fname = f"frame_{i:05d}.jpg"
        _write_rgb_frame(s2 / fname, (40 + i * 8, 130, 200), width=480, height=270)
        action_lines.append(json.dumps({"frame": fname, "ts": 10.0 + i * 0.25, "keys": ["w"], "dx": 12, "dy": -6}))
    action_lines.insert(5, "{corrupted_json_line")
    (s2 / "actions.jsonl").write_text("\n".join(action_lines) + "\n", encoding="utf-8")
    (s2 / "meta.json").write_text(
        json.dumps({"sortie_id": "sortie_002", "target": {"target_tag": "tag_indoor_kill", "zone": "indoor"}}),
        encoding="utf-8",
    )

    # Sortie 003: valid 20-frame non-kill sortie (outdoor)
    s3 = kdir / "sortie_003"
    s3.mkdir(parents=True)
    lines3 = []
    for i in range(20):
        fname = f"frame_{i:05d}.jpg"
        _write_rgb_frame(s3 / fname, (200, 180 - i * 4, 60), width=480, height=270)
        lines3.append(json.dumps({"frame": fname, "ts": 50.0 + i * 0.25, "keys": ["w", "a"], "dx": -18, "dy": 0}))
    (s3 / "actions.jsonl").write_text("\n".join(lines3) + "\n", encoding="utf-8")
    (s3 / "meta.json").write_text(
        json.dumps({"sortie_id": "sortie_003", "target": {"target_tag": "tag_out", "zone": "outdoor"}}),
        encoding="utf-8",
    )

    kl.write_text(
        json.dumps(
            {
                "before": {"target_tag": "tag_indoor_kill", "zone": "indoor"},
                "kamikaze_sortie_id": "sortie_002",
                "after_image": "after_kill_0001.jpg",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    resolved = resolve_confirmed_kill_sorties(kdir, kl, min_frames=15)
    assert "sortie_002" in resolved
    assert resolved["sortie_002"]["zone"] == "indoor"

    bc_out = tmp_path / "bc_out"
    bc_stats = build_kamikaze_bc_dataset(kdir, bc_out, kill_log_path=kl, obs_size=(84, 84), min_frames=15)
    assert bc_stats["sorties_exported"] == 2
    assert bc_stats["confirmed_sorties_exported"] == 1
    assert bc_stats["total_frames"] == 38
    assert bc_stats["bad_json_rows"] == 1

    ds = DemoStackDataset([bc_out / "sortie_002", bc_out / "sortie_003"], n_stack=4)
    assert len(ds) == 38
    obs, act = ds[0]
    assert tuple(obs.shape) == (12, 84, 84)
    assert tuple(act.shape) == (4,)

    yolo_out = tmp_path / "yolo_batch1"
    yolo_stats = extract_kamikaze_yolo_batch(
        kdir,
        yolo_out,
        kill_log_path=kl,
        count=8,
        kill_tail_frames=4,
        min_sortie_frames=18,
    )
    assert yolo_stats["selected_count"] == 7
    assert yolo_stats["confirmed_kill_frames"] == 4
    assert (yolo_out / "classes.txt").exists()
    assert (yolo_out / "manifest.json").exists()
    assert (yolo_out / "contact_sheet.jpg").exists()
    sample_img = next(yolo_out.glob("kill_indoor_sortie_002_*.jpg"))
    assert Image.open(sample_img).size == (400, 270)


def test_kamikaze_rgb_frame_gating_and_stacker_crop() -> None:
    """Verify RGB gate pauses on thermal and 16:9 Recon daylight RGB, activating only on 4:3 FPV."""
    thermal = np.full((540, 960, 3), 110, dtype=np.uint8)
    assert is_kamikaze_fpv_frame(thermal) is False
    ok_th, reason_th = should_process_kamikaze_rgb_frame(thermal, require_game_focus=False)
    assert not ok_th
    assert "Камикадзе" in reason_th

    recon_daylight_16x9 = np.zeros((540, 960, 3), dtype=np.uint8)
    recon_daylight_16x9[:, :, 0] = 45
    recon_daylight_16x9[:, :, 1] = 135
    recon_daylight_16x9[:, :, 2] = 205
    assert is_kamikaze_fpv_frame(recon_daylight_16x9) is False
    ok_day, reason_day = should_process_kamikaze_rgb_frame(recon_daylight_16x9, require_game_focus=False)
    assert not ok_day
    assert "Камикадзе" in reason_day

    color = np.zeros((540, 960, 3), dtype=np.uint8)
    color[:, 80:880, 0] = 35
    color[:, 80:880, 1] = 120
    color[:, 80:880, 2] = 210
    assert is_kamikaze_fpv_frame(color) is True
    ok_rgb, reason_rgb = should_process_kamikaze_rgb_frame(color, require_game_focus=False)
    assert ok_rgb
    assert reason_rgb == ""

    stacker = PolicyFrameStacker((12, 84, 84), crop_4x3=True)
    obs1 = stacker.push_and_build(color)
    assert obs1.shape == (12, 84, 84)
    # After 4:3 crop, there should be no pure black sidebar columns at x=0 in the latest frame
    assert float(obs1[9:12, :, 0].mean()) > 10.0
    stacker.reset()
    assert int(stacker._buf[-1].sum()) == 0


def test_prepare_kamikaze_dataset_cli_help() -> None:
    """Verify prepare_kamikaze_dataset.py --help exits cleanly."""
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "prepare_kamikaze_dataset.py"), "--help"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--bc-out" in proc.stdout
    assert "--yolo-batch-out" in proc.stdout
