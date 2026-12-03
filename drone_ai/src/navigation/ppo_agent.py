"""PPO trainer wrapper using Stable-Baselines3 CnnPolicy and CUDA acceleration."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback, CallbackList, CheckpointCallback, EvalCallback
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import DummyVecEnv, VecEnv, VecFrameStack, VecTransposeImage
import torch

from ..utils.config import Stage1Config
from .environment import DroneNavigationEnv


class NavigationTrainer:
    """Manage vectorized DroneNavigationEnv wrapping, PPO training, saving, and evaluation."""

    def __init__(
        self,
        model_save_path: Optional[str] = None,
        config: Optional[Stage1Config] = None,
        mode: Optional[str] = None,
        backend: Optional[str] = None,
        device: Optional[str] = None,
        log_dir: Optional[str] = None,
    ) -> None:
        self.config = config or Stage1Config()
        if mode is not None:
            self.config.env.mode = mode
        if backend is not None:
            self.config.controller.backend = backend
        if model_save_path is not None:
            self.config.paths.model_dir = model_save_path
        if log_dir is not None:
            self.config.paths.log_dir = log_dir
        if device is not None:
            self.config.ppo.device = device

        self.model_save_path = str(self.config.paths.model_dir)
        self.log_dir = str(self.config.paths.log_dir)
        self.device = self._resolve_device(self.config.ppo.device)

        self.env: VecEnv = self._build_vec_env()
        self.model = self._create_model()

    @staticmethod
    def _resolve_device(requested: str) -> str:
        """Resolve 'auto' to 'cuda' if available, else 'cpu'."""
        if requested.lower() == "auto":
            return "cuda" if torch.cuda.is_available() else "cpu"
        return requested

    def _build_vec_env(self) -> VecEnv:
        """Create Monitor -> DummyVecEnv -> VecFrameStack -> VecTransposeImage pipeline."""

        def _make_env() -> Monitor:
            base_env = DroneNavigationEnv(
                env_config=self.config.env,
                capture_config=self.config.capture,
                controller_config=self.config.controller,
                mode=self.config.env.mode,
            )
            return Monitor(base_env)

        venv: VecEnv = DummyVecEnv([_make_env])
        venv = VecFrameStack(venv, n_stack=self.config.ppo.n_stack)
        venv = VecTransposeImage(venv)
        return venv

    def _create_model(self) -> PPO:
        """Instantiate PPO CnnPolicy with configured hyperparameters."""
        ppo_cfg = self.config.ppo
        Path(self.log_dir).mkdir(parents=True, exist_ok=True)
        return PPO(
            "CnnPolicy",
            self.env,
            learning_rate=ppo_cfg.learning_rate,
            n_steps=ppo_cfg.n_steps,
            batch_size=ppo_cfg.batch_size,
            n_epochs=ppo_cfg.n_epochs,
            gamma=ppo_cfg.gamma,
            gae_lambda=ppo_cfg.gae_lambda,
            clip_range=ppo_cfg.clip_range,
            ent_coef=ppo_cfg.ent_coef,
            verbose=1,
            tensorboard_log=self.log_dir,
            device=self.device,
        )

    def train(
        self,
        total_timesteps: int = 100000,
        eval_env: Optional[VecEnv] = None,
        progress_bar: bool = False,
        extra_callbacks: Optional[List[BaseCallback]] = None,
    ) -> Path:
        """Train PPO agent with periodic checkpoints and safe interruption saving."""
        save_dir = Path(self.model_save_path)
        save_dir.mkdir(parents=True, exist_ok=True)
        Path(self.log_dir).mkdir(parents=True, exist_ok=True)

        callbacks: List[BaseCallback] = [
            CheckpointCallback(
                save_freq=max(1, self.config.ppo.checkpoint_freq),
                save_path=str(save_dir),
                name_prefix="ppo_drone",
            )
        ]

        if eval_env is not None:
            callbacks.append(
                EvalCallback(
                    eval_env,
                    best_model_save_path=str(save_dir / "best_model"),
                    log_path=str(Path(self.log_dir) / "eval"),
                    eval_freq=max(1, self.config.ppo.eval_freq),
                    n_eval_episodes=self.config.ppo.n_eval_episodes,
                    deterministic=True,
                )
            )

        if extra_callbacks:
            callbacks.extend(extra_callbacks)

        callback_list = CallbackList(callbacks)
        final_stem = save_dir / "final_model"

        try:
            self.model.learn(
                total_timesteps=int(total_timesteps),
                callback=callback_list,
                progress_bar=progress_bar,
            )
            self.model.save(str(final_stem))
        except KeyboardInterrupt:
            interrupted_stem = save_dir / "interrupted_model"
            self.model.save(str(interrupted_stem))
            return Path(f"{interrupted_stem}.zip")

        return Path(f"{final_stem}.zip")

    def load(self, model_path: str) -> None:
        """Load a saved PPO checkpoint bound to the current vectorized environment."""
        self.model = PPO.load(model_path, env=self.env, device=self.device)

    def evaluate(
        self,
        n_episodes: int = 10,
        deterministic: bool = True,
    ) -> Dict[str, Any]:
        """Run deterministic/stochastic evaluation episodes and return summary metrics."""
        if n_episodes <= 0:
            raise ValueError("n_episodes must be positive")

        episode_rewards: List[float] = []
        episode_lengths: List[int] = []

        obs = self.env.reset()
        ep_reward = 0.0
        ep_len = 0

        while len(episode_rewards) < n_episodes:
            action, _ = self.model.predict(obs, deterministic=deterministic)
            obs, rewards, dones, _infos = self.env.step(action)
            ep_reward += float(rewards[0])
            ep_len += 1
            if bool(dones[0]):
                episode_rewards.append(ep_reward)
                episode_lengths.append(ep_len)
                ep_reward = 0.0
                ep_len = 0

        rew_arr = np.asarray(episode_rewards, dtype=np.float64)
        len_arr = np.asarray(episode_lengths, dtype=np.float64)
        return {
            "mean_reward": float(np.mean(rew_arr)),
            "std_reward": float(np.std(rew_arr)),
            "mean_length": float(np.mean(len_arr)),
            "episode_rewards": episode_rewards,
            "episode_lengths": episode_lengths,
        }

    def get_base_env(self) -> Optional[DroneNavigationEnv]:
        """Unwrap VecTransposeImage -> VecFrameStack -> DummyVecEnv -> Monitor -> DroneNavigationEnv."""
        env: Any = self.env
        while hasattr(env, "venv"):
            env = env.venv
        envs = getattr(env, "envs", None)
        if not envs:
            return None
        base = envs[0]
        while hasattr(base, "env"):
            base = base.env
        return base if isinstance(base, DroneNavigationEnv) else None

    def close(self) -> None:
        """Close the wrapped vectorized environment and controller safely."""
        if getattr(self, "env", None) is not None:
            self.env.close()

    def __enter__(self) -> "NavigationTrainer":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
