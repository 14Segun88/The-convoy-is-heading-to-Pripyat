"""CLI for training an SB3 PPO-compatible policy via Behavior Cloning from flight demos."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.navigation.bc_trainer import BehaviorCloningTrainer
from src.navigation.map_builder import discover_demo_dirs
from src.utils.config import PROJECT_ROOT, load_config


def parse_args() -> argparse.Namespace:
    """Parse CLI options for Behavior Cloning training."""
    parser = argparse.ArgumentParser(
        description="Train CnnPolicy from recorded Keyboard+Mouse flight demos (outputs PPO-compatible .zip)."
    )
    parser.add_argument(
        "--demos-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "demos" / "coastal_village"),
        help="Directory containing demo_* folders (or single demo folder).",
    )
    parser.add_argument(
        "--map",
        type=str,
        default=str(PROJECT_ROOT / "configs" / "maps" / "coastal_village.yaml"),
        help="Map YAML path associated with the demonstrations.",
    )
    parser.add_argument(
        "--epochs",
        type=int,
        default=20,
        help="Number of supervised BC epochs (default: 20).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=64,
        help="Training batch size (default: 64).",
    )
    parser.add_argument(
        "--lr",
        type=float,
        default=3e-4,
        help="AdamW learning rate (default: 3e-4).",
    )
    parser.add_argument(
        "--min-action-norm",
        type=float,
        default=0.0,
        help="Optional minimum L2 action norm to filter idle hover frames (default: 0.0).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(PROJECT_ROOT / "data" / "models" / "navigation" / "bc_model"),
        help="Output model path (without .zip extension).",
    )
    parser.add_argument(
        "--device",
        choices=("auto", "cuda", "cpu"),
        default="auto",
        help="PyTorch compute device (default: auto).",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Disable Rich progress bar.",
    )
    return parser.parse_args()


def main() -> int:
    """Execute Behavior Cloning training on recorded demonstrations."""
    args = parse_args()
    demo_dirs = discover_demo_dirs(args.demos_dir)
    if not demo_dirs:
        raise FileNotFoundError(
            f"No recorded demos found in {args.demos_dir}. Record a flight first with record_flight.py."
        )

    out_path = Path(args.output)
    cfg = load_config()
    cfg.env.map_config_path = args.map
    cfg.ppo.device = args.device
    cfg.paths.model_dir = str(out_path.parent)

    with BehaviorCloningTrainer(config=cfg) as bc:
        metrics = bc.train(
            demo_dirs=demo_dirs,
            epochs=args.epochs,
            batch_size=args.batch_size,
            learning_rate=args.lr,
            min_action_norm=args.min_action_norm,
            output_name=out_path.stem,
            enable_progress=not args.no_progress,
        )
        print(
            f"Behavior Cloning complete ({metrics['samples']} samples on {metrics['device']}): "
            f"train_loss={metrics['train_loss']:.4f}, val_loss={metrics['val_loss']:.4f}, "
            f"val_mae={metrics['val_mae']:.3f} -> {metrics['model_path']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
