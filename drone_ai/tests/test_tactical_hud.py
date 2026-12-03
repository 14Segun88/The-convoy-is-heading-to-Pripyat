"""Unit and integration tests for TacticalHUD rendering and Rich progress callback."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from src.navigation.ppo_agent import NavigationTrainer
from src.navigation.tactical_hud import (
    RichTrainingProgressCallback,
    TacticalHUDDisplay,
    render_tactical_frame,
)
from src.navigation.tactical_map import TacticalMap
from src.utils.config import ControllerConfig, EnvConfig, PPOConfig, PathsConfig, Stage1Config


def test_render_tactical_frame_draws_green_visited_cell(tmp_path: Path) -> None:
    """Verify Battleship + Clock HUD renders RGB frame with green visited squares."""
    tmap = TacticalMap.default_coastal_village()
    tmap.reset_session()
    tmap.add_target(500.0, 240.0, "Перекрёсток", priority=1.0)
    tel, _, _ = tmap.update_pose(152.0, 593.0, 35.0, 45.0)

    frame = render_tactical_frame(tmap, tel)
    assert frame.shape == (520, 860, 3)
    assert frame.dtype == np.uint8

    # Check center pixel of visited cell B6 (col=1, row=5 -> px around 44 + 1.5*46 = 113, 38 + 5.5*46 = 291)
    sample_patch = frame[275:285, 95:105]
    assert float(sample_patch[:, :, 1].mean()) > float(sample_patch[:, :, 0].mean())
    assert float(sample_patch[:, :, 1].mean()) > float(sample_patch[:, :, 2].mean())

    snap_file = tmp_path / "hud.png"
    hud = TacticalHUDDisplay(show_window=False, snapshot_path=str(snap_file))
    hud.update(tmap, tel, force=True)
    hud.close()
    assert snap_file.exists()
    with Image.open(snap_file) as img:
        assert img.size == (860, 520)


def test_rich_progress_callback_with_ppo_mock_run(tmp_path: Path) -> None:
    """Verify RichTrainingProgressCallback runs cleanly and writes final HUD snapshot."""
    snap_file = tmp_path / "train_hud.png"
    cfg = Stage1Config(
        controller=ControllerConfig(backend="dry_run"),
        env=EnvConfig(mode="mock", max_steps=20, step_interval_s=0.0),
        ppo=PPOConfig(
            n_steps=32,
            batch_size=16,
            n_epochs=1,
            n_stack=4,
            checkpoint_freq=64,
            device="cpu",
        ),
        paths=PathsConfig(
            model_dir=str(tmp_path / "models"),
            log_dir=str(tmp_path / "logs"),
            screenshot_dir=str(tmp_path / "shots"),
        ),
    )

    hud = TacticalHUDDisplay(show_window=False, snapshot_path=str(snap_file))
    cb = RichTrainingProgressCallback(
        total_timesteps=64,
        hud_display=hud,
        hud_update_every=16,
        enable_live=True,
    )

    with NavigationTrainer(config=cfg) as trainer:
        trainer.model.verbose = 0
        final_path = trainer.train(total_timesteps=64, extra_callbacks=[cb])
        assert final_path.exists()
        assert snap_file.exists()
