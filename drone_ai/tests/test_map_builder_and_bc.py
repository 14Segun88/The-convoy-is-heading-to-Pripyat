"""Tests for map reconstruction from demos and CUDA Behavior Cloning -> PPO handoff."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch

from src.navigation.bc_trainer import BehaviorCloningTrainer
from src.navigation.map_builder import build_map_from_demos
from src.navigation.ppo_agent import NavigationTrainer
from src.navigation.tactical_map import TacticalMap
from src.utils.config import PROJECT_ROOT, ControllerConfig, EnvConfig, PPOConfig, PathsConfig, Stage1Config


def _create_synthetic_demo(demo_dir: Path, n_frames: int = 96) -> None:
    """Create a synthetic demo directory with turning road trajectory and correlated actions."""
    demo_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    frames = np.zeros((n_frames, 84, 84, 3), dtype=np.uint8)
    actions = np.zeros((n_frames, 4), dtype=np.float32)

    lines = []
    # L-shaped path from south entrance (500, 880) north to (500, 240) then west to (180, 240)
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        if t < 0.65:
            u = t / 0.65
            x = 500.0
            y = 880.0 - u * (880.0 - 240.0)
            act = (0.6, 0.0, 0.2, 0.0)
        else:
            u = (t - 0.65) / 0.35
            x = 500.0 - u * (500.0 - 180.0)
            y = 240.0
            act = (0.5, -0.2, 0.1, -0.4)

        frame = np.full((84, 84, 3), 135, dtype=np.uint8)
        band = int((i * 5) % 60)
        frame[band : band + 12, :, :] = 175
        frame[:, :, 1] = np.clip(frame[:, :, 1].astype(np.int32) + int(rng.integers(0, 10)), 0, 255)
        frames[i] = frame
        actions[i] = act
        lines.append(json.dumps({"step": i, "x": x, "y": y, "z": 35.0, "action": list(act)}))

    np.save(demo_dir / "frames.npy", frames)
    np.save(demo_dir / "actions.npy", actions)
    (demo_dir / "raw_inputs.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_build_map_from_demos_and_preview(tmp_path: Path) -> None:
    """Verify demo trajectories simplify into road corridors, waypoints, and preview PNG."""
    demo_dir = tmp_path / "demo_01"
    _create_synthetic_demo(demo_dir, n_frames=60)

    base_yaml = PROJECT_ROOT / "configs" / "maps" / "coastal_village.yaml"
    out_yaml = tmp_path / "coastal_recorded.yaml"
    preview_png = tmp_path / "preview.png"

    rebuilt = build_map_from_demos(
        demo_dirs=[demo_dir],
        base_map_path=base_yaml,
        output_yaml_path=out_yaml,
        epsilon_m=20.0,
        replace_existing_roads=True,
        preview_png_path=preview_png,
    )

    assert out_yaml.exists()
    assert preview_png.exists()
    reloaded = TacticalMap.from_yaml(out_yaml)
    assert len(reloaded.roads) == 1
    assert reloaded.roads[0].id == "recorded_road_1"
    assert len(reloaded.roads[0].points) >= 3
    assert len(reloaded.waypoints) >= 4

    with Image.open(preview_png) as img:
        assert img.size == (860, 520)


def test_behavior_cloning_cuda_and_ppo_handoff(tmp_path: Path) -> None:
    """Train BC policy on CUDA, save bc_model.zip, and evaluate via NavigationTrainer.load."""
    assert torch.cuda.is_available(), "CUDA GPU (GTX 1650) must be available"

    demo_dir = tmp_path / "demo_bc"
    _create_synthetic_demo(demo_dir, n_frames=96)

    model_dir = tmp_path / "models"
    cfg = Stage1Config(
        controller=ControllerConfig(backend="dry_run"),
        env=EnvConfig(mode="mock", max_steps=15, step_interval_s=0.0),
        ppo=PPOConfig(n_steps=64, batch_size=32, n_epochs=2, n_stack=4, device="cuda"),
        paths=PathsConfig(
            model_dir=str(model_dir),
            log_dir=str(tmp_path / "logs"),
            screenshot_dir=str(tmp_path / "shots"),
        ),
    )

    with BehaviorCloningTrainer(config=cfg) as bc:
        metrics = bc.train(
            demo_dirs=[demo_dir],
            epochs=3,
            batch_size=16,
            output_name="bc_model",
            enable_progress=False,
        )
        assert metrics["samples"] == 96
        assert "cuda" in metrics["device"]
        assert np.isfinite(metrics["train_loss"])
        assert np.isfinite(metrics["val_loss"])
        bc_zip = Path(metrics["model_path"])
        assert bc_zip.exists()

    # Load BC checkpoint directly into PPO NavigationTrainer and run evaluation
    with NavigationTrainer(config=cfg) as trainer:
        trainer.load(str(bc_zip))
        eval_metrics = trainer.evaluate(n_episodes=1, deterministic=True)
        assert len(eval_metrics["episode_rewards"]) == 1
        assert eval_metrics["mean_length"] > 0.0
