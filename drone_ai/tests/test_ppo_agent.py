"""End-to-end CUDA PPO CnnPolicy smoke test on MockFlightSimulator."""

from __future__ import annotations

from pathlib import Path

import torch

from src.navigation.ppo_agent import NavigationTrainer
from src.utils.config import ControllerConfig, EnvConfig, PPOConfig, PathsConfig, Stage1Config


def test_ppo_cuda_train_save_load_evaluate(tmp_path: Path) -> None:
    """Train PPO CnnPolicy for 128 steps on CUDA, save, reload, and evaluate."""
    assert torch.cuda.is_available(), "CUDA GPU (GTX 1650) must be available for Stage 1 test"

    model_dir = tmp_path / "models"
    log_dir = tmp_path / "logs"

    cfg = Stage1Config(
        controller=ControllerConfig(backend="dry_run"),
        env=EnvConfig(mode="mock", max_steps=15, step_interval_s=0.0),
        ppo=PPOConfig(
            n_steps=64,
            batch_size=32,
            n_epochs=2,
            n_stack=4,
            checkpoint_freq=64,
            device="cuda",
        ),
        paths=PathsConfig(
            model_dir=str(model_dir),
            log_dir=str(log_dir),
            screenshot_dir=str(tmp_path / "screenshots"),
        ),
    )

    with NavigationTrainer(config=cfg) as trainer:
        assert trainer.device == "cuda"
        assert trainer.model.device.type == "cuda"
        assert trainer.env.observation_space.shape == (12, 84, 84)
        assert trainer.model.get_env().observation_space.shape == (12, 84, 84)

        final_path = trainer.train(total_timesteps=128)
        assert final_path.exists()
        checkpoints = list(model_dir.glob("ppo_drone_*_steps.zip"))
        assert len(checkpoints) >= 1

        trainer.load(str(final_path))
        metrics = trainer.evaluate(n_episodes=2, deterministic=True)
        assert len(metrics["episode_rewards"]) == 2
        assert len(metrics["episode_lengths"]) == 2
        assert isinstance(metrics["mean_reward"], float)
        assert metrics["mean_length"] > 0.0
