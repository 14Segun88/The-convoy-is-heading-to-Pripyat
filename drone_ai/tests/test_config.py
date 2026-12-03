"""Unit tests for Stage 1 YAML configuration serialization and loading."""

from __future__ import annotations

from pathlib import Path

from src.utils.config import Stage1Config, load_config, save_config


def test_config_yaml_round_trip(tmp_path: Path) -> None:
    """Verify Stage1Config saves to YAML and reloads with tuple types intact."""
    cfg = Stage1Config()
    cfg.capture.target_size = (320, 240)
    cfg.capture.roi = (10, 20, 300, 200)
    cfg.env.mode = "mock"
    cfg.env.auto_reset_sequence = ("esc", "enter")
    cfg.controller.backend = "dry_run"

    yaml_path = tmp_path / "stage1.yaml"
    save_config(cfg, yaml_path)
    loaded = load_config(yaml_path)

    assert loaded.capture.target_size == (320, 240)
    assert isinstance(loaded.capture.target_size, tuple)
    assert loaded.capture.roi == (10, 20, 300, 200)
    assert isinstance(loaded.capture.roi, tuple)
    assert loaded.env.mode == "mock"
    assert loaded.env.auto_reset_sequence == ("esc", "enter")
    assert isinstance(loaded.env.auto_reset_sequence, tuple)
    assert loaded.controller.backend == "dry_run"
