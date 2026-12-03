"""Configuration dataclasses and YAML I/O for Stage 1 drone navigation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Type, TypeVar, Union, get_args, get_origin, get_type_hints
import yaml

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
T = TypeVar("T")


def _default_button_map() -> Dict[str, str]:
    """Return default button/key mapping for discrete and fallback actions."""
    return {
        "THERMAL_VISION": "XUSB_GAMEPAD_Y",
        "SWITCH_DRONE": "XUSB_GAMEPAD_RIGHT_SHOULDER",
        "DROP_PAYLOAD": "XUSB_GAMEPAD_A",
        "RESET_MISSION": "XUSB_GAMEPAD_START",
        "FORWARD": "w",
        "BACKWARD": "s",
        "LEFT": "a",
        "RIGHT": "d",
        "UP": "space",
        "DOWN": "ctrl",
        "YAW_LEFT": "q",
        "YAW_RIGHT": "e",
    }


@dataclass
class CaptureConfig:
    """Screen capture and preprocessing configuration."""

    monitor_index: int = 1
    window_title_keywords: Tuple[str, ...] = ("FPVKamikazeDrone", "FPV Kamikaze")
    auto_detect_window: bool = True
    target_size: Tuple[int, int] = (640, 480)
    grayscale: bool = False
    normalize: bool = False
    roi: Optional[Tuple[int, int, int, int]] = None


@dataclass
class ControllerConfig:
    """Flight controller backend, axis scaling, smoothing, and safety settings."""

    backend: str = "gamepad"
    smoothing_alpha: float = 0.35
    deadzone: float = 0.05
    throttle_hover_bias: float = 0.0
    throttle_scale: float = 1.0
    pitch_scale: float = 1.0
    roll_scale: float = 1.0
    yaw_scale: float = 1.0
    invert_pitch: bool = False
    invert_roll: bool = False
    invert_throttle: bool = False
    invert_yaw: bool = False
    key_hold_time: float = 0.05
    action_step_duration: float = 0.05
    mouse_sensitivity_px: float = 24.0
    mouse_substeps: int = 1
    mouse_substep_interval_s: float = 0.014
    yaw_pulse_max_s: float = 0.0
    yaw_pulse_min_s: float = 0.0
    yaw_pulse_cooldown_s: float = 0.0
    mouse_tick_px: int = 0
    yaw_roll_ff_px_per_s: float = 0.0
    throttle_pwm_period_s: float = 0.0
    throttle_pwm_min_pulse_s: float = 0.025
    require_game_focus: bool = False
    key_reassert_interval_s: float = 0.0
    emergency_stop_key: str = "f12"
    button_map: Dict[str, str] = field(default_factory=_default_button_map)


@dataclass
class EnvConfig:
    """Gymnasium navigation environment, reward weights, and crash thresholds."""

    mode: str = "live"
    obs_width: int = 84
    obs_height: int = 84
    max_steps: int = 1000
    step_interval_s: float = 0.05
    survival_reward: float = 0.1
    time_penalty: float = 0.01
    motion_reward_weight: float = 0.15
    smoothness_penalty_weight: float = 0.02
    damage_penalty: float = 5.0
    crash_penalty: float = 20.0
    red_damage_threshold: float = 0.05
    red_crash_threshold: float = 0.25
    black_brightness_threshold: float = 12.0
    static_noise_std_threshold: float = 45.0
    static_saturation_threshold: float = 20.0
    frozen_diff_threshold: float = 1.0
    crash_consecutive_frames: int = 5
    frozen_consecutive_frames: int = 20
    reset_wait_s: float = 1.5
    auto_reset_sequence: Tuple[str, ...] = ()
    map_config_path: Optional[str] = str(PROJECT_ROOT / "configs" / "maps" / "coastal_village.yaml")
    new_cell_reward: float = 1.5
    road_corridor_reward: float = 0.08
    road_waypoint_reward: float = 3.0
    cruise_speed_mps: float = 18.0
    strafe_speed_mps: float = 9.0
    vertical_speed_mps: float = 6.0
    yaw_rate_dps: float = 75.0


@dataclass
class PPOConfig:
    """PPO training hyperparameters and callback schedule."""

    learning_rate: float = 3e-4
    n_steps: int = 2048
    batch_size: int = 64
    n_epochs: int = 10
    gamma: float = 0.99
    gae_lambda: float = 0.95
    clip_range: float = 0.2
    ent_coef: float = 0.01
    n_stack: int = 4
    checkpoint_freq: int = 10000
    eval_freq: int = 20000
    n_eval_episodes: int = 5
    device: str = "auto"


@dataclass
class PathsConfig:
    """Artifact and data output directories."""

    model_dir: str = str(PROJECT_ROOT / "data" / "models" / "navigation")
    log_dir: str = str(PROJECT_ROOT / "data" / "logs" / "navigation")
    screenshot_dir: str = str(PROJECT_ROOT / "data" / "screenshots")


@dataclass
class Stage1Config:
    """Top-level configuration bundle for Stage 1 navigation."""

    capture: CaptureConfig = field(default_factory=CaptureConfig)
    controller: ControllerConfig = field(default_factory=ControllerConfig)
    env: EnvConfig = field(default_factory=EnvConfig)
    ppo: PPOConfig = field(default_factory=PPOConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)


def _to_serializable(obj: Any) -> Any:
    """Convert dataclasses and tuples into YAML-friendly dicts and lists."""
    if is_dataclass(obj):
        return {k: _to_serializable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, tuple):
        return [_to_serializable(item) for item in obj]
    if isinstance(obj, list):
        return [_to_serializable(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _to_serializable(v) for k, v in obj.items()}
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _is_tuple_type(annotation: Any) -> bool:
    """Check whether a type annotation represents a Tuple or Optional[Tuple]."""
    origin = get_origin(annotation)
    if origin is tuple:
        return True
    if origin is Union:
        return any(get_origin(arg) is tuple for arg in get_args(annotation))
    return False


def _from_dict(cls: Type[T], data: Dict[str, Any]) -> T:
    """Recursively instantiate a dataclass from a raw dictionary."""
    kwargs: Dict[str, Any] = {}
    type_hints = get_type_hints(cls)
    field_map = {f.name: f for f in fields(cls)}

    for name, f_obj in field_map.items():
        if name not in data:
            continue
        raw_val = data[name]
        default_val = getattr(cls(), name)
        if is_dataclass(default_val) and isinstance(raw_val, dict):
            kwargs[name] = _from_dict(type(default_val), raw_val)
        elif raw_val is not None and isinstance(raw_val, list):
            if isinstance(default_val, tuple) or _is_tuple_type(type_hints.get(name)):
                kwargs[name] = tuple(raw_val)
            else:
                kwargs[name] = raw_val
        elif isinstance(default_val, dict) and isinstance(raw_val, dict):
            merged = dict(default_val)
            merged.update(raw_val)
            kwargs[name] = merged
        else:
            kwargs[name] = raw_val

    return cls(**kwargs)


def save_config(config: Stage1Config, path: Union[str, Path]) -> Path:
    """Save Stage1Config as human-readable YAML."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(_to_serializable(config), fh, allow_unicode=True, sort_keys=False)
    return out_path


def load_config(path: Optional[Union[str, Path]] = None) -> Stage1Config:
    """Load Stage1Config from YAML, or return defaults if path is None."""
    if path is None:
        return Stage1Config()
    in_path = Path(path)
    with in_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping in {in_path}, got {type(raw).__name__}")
    return _from_dict(Stage1Config, raw)
