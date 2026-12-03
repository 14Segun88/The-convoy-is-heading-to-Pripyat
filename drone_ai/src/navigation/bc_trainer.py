"""Offline Behavior Cloning trainer producing SB3 PPO-compatible CnnPolicy checkpoints."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
from rich.progress import (
    BarColumn,
    Progress,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
import torch
from torch.utils.data import DataLoader, Dataset, random_split

from ..utils.config import ControllerConfig, EnvConfig, Stage1Config
from .map_builder import discover_demo_dirs
from .ppo_agent import NavigationTrainer


class DemoStackDataset(Dataset):
    """Dataset of stacked CHW frame sequences matching SB3 VecFrameStack + VecTransposeImage."""

    def __init__(
        self,
        demo_dirs: Sequence[Union[str, Path]],
        n_stack: int = 4,
        min_action_norm: float = 0.0,
    ) -> None:
        self.n_stack = max(1, int(n_stack))
        self._sessions: List[Tuple[np.ndarray, np.ndarray]] = []
        self._index: List[Tuple[int, int]] = []

        for d_dir in demo_dirs:
            d_path = Path(d_dir)
            frames_path = d_path / "frames.npy"
            actions_path = d_path / "actions.npy"
            if not frames_path.exists() or not actions_path.exists():
                continue

            frames = np.load(frames_path)
            actions = np.load(actions_path)
            n = min(len(frames), len(actions))
            if n == 0:
                continue

            sess_idx = len(self._sessions)
            self._sessions.append((frames[:n].astype(np.uint8, copy=False), actions[:n].astype(np.float32, copy=False)))
            for step_i in range(n):
                if min_action_norm > 0.0 and float(np.linalg.norm(actions[step_i])) < min_action_norm:
                    continue
                self._index.append((sess_idx, step_i))

        if not self._index:
            raise ValueError("No usable demonstration samples found in provided demo directories.")

    def __len__(self) -> int:
        return len(self._index)

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, torch.Tensor]:
        sess_idx, step_i = self._index[idx]
        frames, actions = self._sessions[sess_idx]
        h, w, c = frames.shape[1:]

        # Zero-pad indices < 0 to match SB3 VecFrameStack(channels_last) + VecTransposeImage
        chw_chunks: List[np.ndarray] = []
        for offset in range(self.n_stack - 1, -1, -1):
            src_i = step_i - offset
            if src_i < 0:
                chw_chunks.append(np.zeros((c, h, w), dtype=np.uint8))
            else:
                chw_chunks.append(np.transpose(frames[src_i], (2, 0, 1)))

        stacked_chw = np.concatenate(chw_chunks, axis=0)
        return (
            torch.from_numpy(np.ascontiguousarray(stacked_chw)),
            torch.from_numpy(actions[step_i].copy()),
        )


class BehaviorCloningTrainer:
    """Train SB3 PPO CnnPolicy via supervised Behavior Cloning from human flight demos."""

    def __init__(
        self,
        config: Optional[Stage1Config] = None,
        model_save_path: Optional[str] = None,
        device: Optional[str] = None,
    ) -> None:
        base_cfg = config or Stage1Config()
        # Use lightweight mock/dry_run env purely to construct the SB3 PPO policy & spaces
        bc_env_cfg = replace(base_cfg.env, mode="mock", step_interval_s=0.0)
        bc_ctrl_cfg = replace(base_cfg.controller, backend="dry_run")
        self.config = replace(
            base_cfg,
            env=bc_env_cfg,
            controller=bc_ctrl_cfg,
        )
        if model_save_path is not None:
            self.config.paths.model_dir = model_save_path
        if device is not None:
            self.config.ppo.device = device

        self.trainer = NavigationTrainer(config=self.config)
        self.device = torch.device(self.trainer.device)

    def train(
        self,
        demo_dirs: Sequence[Union[str, Path]],
        epochs: int = 20,
        batch_size: int = 64,
        learning_rate: float = 3e-4,
        val_split: float = 0.15,
        min_action_norm: float = 0.0,
        output_name: str = "bc_model",
        enable_progress: bool = True,
        seed: int = 42,
    ) -> Dict[str, Any]:
        """Run supervised BC epochs on CUDA/CPU and save an SB3 PPO-compatible .zip."""
        dataset = DemoStackDataset(
            demo_dirs=demo_dirs,
            n_stack=self.config.ppo.n_stack,
            min_action_norm=min_action_norm,
        )
        n_total = len(dataset)
        val_len = max(1, int(round(n_total * val_split))) if (n_total >= 8 and val_split > 0.0) else 0
        train_len = n_total - val_len

        if val_len > 0:
            gen = torch.Generator().manual_seed(seed)
            train_ds, val_ds = random_split(dataset, [train_len, val_len], generator=gen)
            val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False)
        else:
            train_ds = dataset
            val_loader = None

        train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True)

        policy = self.trainer.model.policy
        optimizer = torch.optim.AdamW(policy.parameters(), lr=learning_rate, weight_decay=1e-4)
        criterion = torch.nn.SmoothL1Loss()

        save_dir = Path(self.trainer.model_save_path)
        save_dir.mkdir(parents=True, exist_ok=True)
        out_stem = save_dir / output_name

        best_val_loss = float("inf")
        last_train_loss = 0.0
        last_val_loss = 0.0
        last_val_mae = 0.0

        progress = (
            Progress(
                TextColumn("[bold cyan]Behavior Cloning[/]"),
                BarColumn(bar_width=24),
                TaskProgressColumn(),
                TextColumn("{task.fields[stats]}"),
                TimeElapsedColumn(),
            )
            if enable_progress
            else None
        )

        if progress is not None:
            progress.start()
            task_id = progress.add_task("bc", total=max(1, epochs), stats="init...")
        else:
            task_id = None

        try:
            for epoch in range(1, epochs + 1):
                policy.set_training_mode(True)
                train_loss_sum = 0.0
                train_count = 0

                for obs_b, act_b in train_loader:
                    obs_b = obs_b.to(self.device)
                    act_b = act_b.to(self.device)

                    dist = policy.get_distribution(obs_b)
                    pred = dist.mode()
                    loss = criterion(pred, act_b)

                    optimizer.zero_grad()
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(policy.parameters(), 1.0)
                    optimizer.step()

                    bs = int(obs_b.shape[0])
                    train_loss_sum += float(loss.item()) * bs
                    train_count += bs

                last_train_loss = train_loss_sum / max(1, train_count)

                if val_loader is not None:
                    policy.set_training_mode(False)
                    val_loss_sum = 0.0
                    val_mae_sum = 0.0
                    val_count = 0
                    with torch.no_grad():
                        for obs_b, act_b in val_loader:
                            obs_b = obs_b.to(self.device)
                            act_b = act_b.to(self.device)
                            pred = policy.get_distribution(obs_b).mode()
                            v_loss = criterion(pred, act_b)
                            mae = torch.mean(torch.abs(pred - act_b))
                            bs = int(obs_b.shape[0])
                            val_loss_sum += float(v_loss.item()) * bs
                            val_mae_sum += float(mae.item()) * bs
                            val_count += bs
                    last_val_loss = val_loss_sum / max(1, val_count)
                    last_val_mae = val_mae_sum / max(1, val_count)
                    score = last_val_loss
                else:
                    last_val_loss = last_train_loss
                    last_val_mae = 0.0
                    score = last_train_loss

                if score <= best_val_loss:
                    best_val_loss = score
                    self.trainer.model.save(str(out_stem))

                if progress is not None and task_id is not None:
                    progress.update(
                        task_id,
                        advance=1,
                        stats=f"ep {epoch}/{epochs} | train={last_train_loss:.4f} | val={last_val_loss:.4f} | mae={last_val_mae:.3f}",
                    )
        finally:
            if progress is not None:
                progress.stop()

        zip_path = Path(f"{out_stem}.zip")
        if zip_path.exists():
            self.trainer.load(str(zip_path))

        return {
            "epochs": int(epochs),
            "samples": int(n_total),
            "train_loss": float(last_train_loss),
            "val_loss": float(last_val_loss),
            "val_mae": float(last_val_mae),
            "device": str(self.device),
            "model_path": str(zip_path),
        }

    def close(self) -> None:
        """Release underlying NavigationTrainer environment."""
        self.trainer.close()

    def __enter__(self) -> "BehaviorCloningTrainer":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
