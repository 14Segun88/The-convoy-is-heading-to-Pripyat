"""CLI entry point for training and evaluating Stage 1 PPO navigation agent."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

from src.navigation.ppo_agent import NavigationTrainer
from src.navigation.tactical_hud import RichTrainingProgressCallback, TacticalHUDDisplay
from src.utils.config import load_config


def parse_args() -> argparse.Namespace:
    """Parse command-line options for Stage 1 training and evaluation."""
    parser = argparse.ArgumentParser(
        description="Stage 1 PPO training and evaluation for Princess drone navigation."
    )
    parser.add_argument(
        "--mode",
        choices=("live", "mock"),
        default=None,
        help="Environment mode: 'mock' synthetic simulator or 'live' game window.",
    )
    parser.add_argument(
        "--map",
        type=str,
        default=None,
        help="Path to tactical map YAML (default: configs/maps/coastal_village.yaml).",
    )
    parser.add_argument(
        "--timesteps",
        type=int,
        default=100000,
        help="Total PPO training timesteps (default: 100000).",
    )
    parser.add_argument(
        "--n-steps",
        type=int,
        default=None,
        help="Override PPO rollout buffer n_steps.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help="Override PPO minibatch size.",
    )
    parser.add_argument(
        "--n-epochs",
        type=int,
        default=None,
        help="Override PPO optimization epochs per update.",
    )
    parser.add_argument(
        "--backend",
        choices=("gamepad", "keyboard", "keyboard_mouse", "dry_run"),
        default=None,
        help="Override flight control backend.",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Optional path to Stage1Config YAML file.",
    )
    parser.add_argument(
        "--save-dir",
        type=str,
        default=None,
        help="Override directory for saving model checkpoints.",
    )
    parser.add_argument(
        "--log-dir",
        type=str,
        default=None,
        help="Override directory for TensorBoard logs.",
    )
    parser.add_argument(
        "--resume",
        type=str,
        default=None,
        help="Path to a saved .zip model to resume training or evaluate.",
    )
    parser.add_argument(
        "--eval-only",
        action="store_true",
        help="Skip training and evaluate the loaded (or final_model.zip) model.",
    )
    parser.add_argument(
        "--n-eval-episodes",
        type=int,
        default=None,
        help="Number of evaluation episodes to run.",
    )
    parser.add_argument(
        "--device",
        choices=("auto", "cuda", "cpu"),
        default=None,
        help="PyTorch compute device (default: auto).",
    )
    parser.add_argument(
        "--show-hud",
        action="store_true",
        help="Open floating Tactical HUD window (Battleship grid + analog Clock).",
    )
    parser.add_argument(
        "--save-hud-snapshot",
        nargs="?",
        const="__DEFAULT__",
        default=None,
        help="Save Tactical HUD PNG snapshot (optional path; default data/screenshots/tactical_map.png).",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Disable Rich live terminal progress bar and tactical status table.",
    )
    return parser.parse_args()


def main() -> int:
    """Run Stage 1 PPO training and/or evaluation."""
    args = parse_args()
    cfg = load_config(args.config)

    if args.mode is not None:
        cfg.env.mode = args.mode
    if args.map is not None:
        cfg.env.map_config_path = args.map
    if args.backend is not None:
        cfg.controller.backend = args.backend
    if args.n_steps is not None:
        cfg.ppo.n_steps = args.n_steps
    if args.batch_size is not None:
        cfg.ppo.batch_size = args.batch_size
    if args.n_epochs is not None:
        cfg.ppo.n_epochs = args.n_epochs
    if args.save_dir is not None:
        cfg.paths.model_dir = args.save_dir
    if args.log_dir is not None:
        cfg.paths.log_dir = args.log_dir
    if args.device is not None:
        cfg.ppo.device = args.device

    n_eval = args.n_eval_episodes if args.n_eval_episodes is not None else cfg.ppo.n_eval_episodes
    snapshot_path: Optional[str] = None
    if args.save_hud_snapshot == "__DEFAULT__":
        snapshot_path = str(Path(cfg.paths.screenshot_dir) / "tactical_map.png")
    elif args.save_hud_snapshot is not None:
        snapshot_path = args.save_hud_snapshot

    with NavigationTrainer(config=cfg) as trainer:
        base_env = trainer.get_base_env()
        map_name = base_env.tactical_map.name if base_env is not None else "-"
        print(
            f"Initialized NavigationTrainer | mode={cfg.env.mode} map='{map_name}' "
            f"backend={cfg.controller.backend} device={trainer.device} "
            f"obs_shape={trainer.env.observation_space.shape}"
        )

        if args.resume:
            print(f"Loading model from: {args.resume}")
            trainer.load(args.resume)
        elif args.eval_only:
            default_model = Path(cfg.paths.model_dir) / "final_model.zip"
            if not default_model.exists():
                raise FileNotFoundError(
                    f"Model not found at {default_model}. Pass --resume <path>."
                )
            print(f"Loading model from: {default_model}")
            trainer.load(str(default_model))

        if not args.eval_only:
            hud_display: Optional[TacticalHUDDisplay] = None
            if args.show_hud or snapshot_path is not None:
                hud_display = TacticalHUDDisplay(
                    show_window=args.show_hud,
                    snapshot_path=snapshot_path,
                )

            if not args.no_progress:
                # Suppress SB3 ASCII rollout tables so Rich live progress bar renders cleanly
                trainer.model.verbose = 0

            progress_cb = RichTrainingProgressCallback(
                total_timesteps=args.timesteps,
                hud_display=hud_display,
                hud_update_every=10,
                enable_live=not args.no_progress,
            )
            saved_path = trainer.train(
                total_timesteps=args.timesteps,
                extra_callbacks=[progress_cb],
            )
            print(f"Training finished. Model saved to: {saved_path}")
            if snapshot_path:
                print(f"Tactical HUD snapshot saved to: {snapshot_path}")

            if base_env is not None and (snap := base_env.get_tactical_snapshot()) is not None:
                _, tel = snap
                print(
                    f"Final tactical state: cell={tel.grid_cell}, clock={tel.clock_str}, "
                    f"road={tel.nearest_road} ({'on_road' if tel.on_road else f'{tel.road_distance_m:.0f}m'}), "
                    f"coverage={tel.visited_cells}/{tel.total_cells} ({tel.coverage_pct:.1f}%), "
                    f"waypoints={tel.waypoints_reached}/{tel.total_waypoints}"
                )

        if n_eval > 0:
            metrics = trainer.evaluate(n_episodes=n_eval, deterministic=True)
            print(
                f"Evaluation ({n_eval} episodes): "
                f"mean_reward={metrics['mean_reward']:.2f} "
                f"(std={metrics['std_reward']:.2f}), "
                f"mean_length={metrics['mean_length']:.1f}"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
