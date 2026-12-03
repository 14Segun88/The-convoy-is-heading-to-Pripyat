"""Run the Python Drone Swarm AI (Princess Thermal Recon + Kamikaze IMU-Acro) against Godot 4."""

from __future__ import annotations

import argparse
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from src.detection.thermal_detector import ThermalTargetDetector
from src.sim.godot_bridge import (
    DEFAULT_BRIDGE_HOST,
    DEFAULT_BRIDGE_PORT,
    GodotSimClient,
    decode_jpeg_b64,
    launch_godot_sim,
)
from src.sim.imu_guidance import AcroCommand, ImuAcroGuidance
from src.swarm.mission_coordinator import ReconKamikazeCoordinator


YOLO_CLASS_MAP: Dict[str, int] = {
    "soldier": 0,
    "window_opening": 1,
    "boat": 2,
    "building": 3,
    "vehicle": 4,
}


def _select_strike_target(
    state: Dict[str, Any],
    preferred_zone: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[List[float]]]:
    """Choose active strike target and optional window entry gate for indoor targets."""
    all_targets = state.get("targets", [])
    alive_phys = [t for t in all_targets if t.get("alive") and t.get("class_name") != "window_opening"]
    if not alive_phys:
        return None, None

    if preferred_zone in ("outdoor", "indoor"):
        z_filt = [t for t in alive_phys if t.get("zone") == preferred_zone]
        if z_filt:
            alive_phys = z_filt

    # Prioritize nearest outdoor boat/soldier first unless scenario is pure indoor
    alive_phys.sort(
        key=lambda t: (
            0 if t.get("zone") == "outdoor" else 1,
            float(t.get("dist_from_kamikaze_m", 9999.0)),
        )
    )
    chosen = alive_phys[0]

    window_gate: Optional[List[float]] = None
    if chosen.get("zone") == "indoor":
        # Pair with nearest window_opening to build clean 2-stage fly-through corridor
        wins = [t for t in all_targets if t.get("class_name") == "window_opening"]
        if wins:
            cpos = np.asarray(chosen["pos"], dtype=np.float64)
            wins.sort(key=lambda w: float(np.linalg.norm(np.asarray(w["pos"], dtype=np.float64) - cpos)))
            window_gate = list(wins[0]["pos"])
    return chosen, window_gate


def _save_synthetic_yolo_sample(
    export_dir: Path,
    sample_idx: int,
    frame_rgb: np.ndarray,
    targets: Sequence[Dict[str, Any]],
    cam_key: str,
) -> bool:
    """Save one synthetic camera frame + exact ground-truth YOLO label file."""
    img_dir = export_dir / "images"
    lbl_dir = export_dir / "labels"
    img_dir.mkdir(parents=True, exist_ok=True)
    lbl_dir.mkdir(parents=True, exist_ok=True)

    h, w = frame_rgb.shape[:2]
    lines: List[str] = []
    for t in targets:
        if not t.get("alive"):
            continue
        cls_id = YOLO_CLASS_MAP.get(str(t.get("class_name", "")), -1)
        if cls_id < 0:
            continue
        cam = t.get(cam_key, {})
        if not cam.get("visible"):
            continue
        x1, y1, x2, y2 = [float(v) for v in cam["bbox"]]
        fw, fh = [float(v) for v in cam.get("frame_size", [w, h])]
        xc = max(0.0, min(1.0, (0.5 * (x1 + x2)) / max(1.0, fw)))
        yc = max(0.0, min(1.0, (0.5 * (y1 + y2)) / max(1.0, fh)))
        bw = max(0.002, min(1.0, (x2 - x1) / max(1.0, fw)))
        bh = max(0.002, min(1.0, (y2 - y1) / max(1.0, fh)))
        lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}")

    stem = f"{cam_key}_{sample_idx:05d}"
    Image.fromarray(frame_rgb).save(img_dir / f"{stem}.jpg", quality=92)
    (lbl_dir / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return True


def _compute_princess_tracking_cmd(
    princess_tel: Dict[str, Any],
    focus_pos: Sequence[float],
) -> Dict[str, float]:
    """Keep Recon drone Princess pointed steadily at the active battle focus."""
    ppos = np.asarray(princess_tel["pos"], dtype=np.float64)
    fpos = np.asarray(focus_pos, dtype=np.float64)
    rel = fpos - ppos
    horiz = float(np.hypot(rel[0], rel[2]))
    des_yaw = float(np.degrees(np.arctan2(rel[0], -rel[2]))) % 360.0
    cur_yaw = float(princess_tel.get("yaw_deg", 0.0)) % 360.0
    yaw_err = ((des_yaw - cur_yaw + 180.0) % 360.0) - 180.0

    des_gimbal = float(np.degrees(np.arctan2(rel[1], max(1.0, horiz))))
    cur_gimbal = float(princess_tel.get("gimbal_pitch_deg", -30.0))
    gimbal_err = des_gimbal - cur_gimbal

    return {
        "vx": 0.0,
        "vy": 0.0,
        "vz": 0.0,
        "yaw_rate": max(-1.0, min(1.0, yaw_err / 25.0)),
        "gimbal_rate": max(-1.0, min(1.0, gimbal_err / 20.0)),
    }


def run_swarm_episodes(
    client: GodotSimClient,
    scenarios: Sequence[str],
    episodes_per_scenario: int = 3,
    perception: str = "vision_imu",
    step_mode: bool = False,
    ticks_per_step: int = 2,
    time_scale: float = 1.0,
    camera_mode: str = "kamikaze",
    verify_thermal_recon: bool = True,
    export_yolo_dir: Optional[Path] = None,
    seed_start: int = 101,
) -> Dict[str, Any]:
    """Run Princess Thermal Recon + Kamikaze IMU-Acro strikes and collect hit-rate metrics."""
    guidance = ImuAcroGuidance()
    thermal_det = ThermalTargetDetector(min_brightness=174, min_peak_brightness=188, min_local_contrast=32.0)
    coordinator = ReconKamikazeCoordinator(min_confirm_frames=2)

    if not step_mode:
        client.set_config(time_scale=time_scale, step_mode=False, camera_mode=camera_mode)
    else:
        client.set_config(step_mode=True, camera_mode=camera_mode)

    results: List[Dict[str, Any]] = []
    exported_count = 0
    thermal_frames_checked = 0
    thermal_dets_total = 0
    ep_global = 0

    for scen in scenarios:
        for ep_i in range(episodes_per_scenario):
            ep_global += 1
            seed = seed_start + ep_global * 17
            guidance.reset()
            want_init = ["princess_1"] if verify_thermal_recon else []
            state = client.reset(scenario=scen, seed=seed, step_mode=step_mode, want_frames=want_init)

            if verify_thermal_recon:
                th_b64 = str(state.get("frames_b64", {}).get("princess_1", ""))
                th_rgb = decode_jpeg_b64(th_b64)
                if th_rgb is not None:
                    dets = thermal_det.detect(th_rgb)
                    thermal_frames_checked += 1
                    thermal_dets_total += len(dets)
                    p_tel = state["units"]["princess_1"]
                    coordinator.register_detections(
                        dets,
                        frame_size=(th_rgb.shape[1], th_rgb.shape[0]),
                        drone_x=float(p_tel["pos"][0]) + 150.0,
                        drone_y=float(p_tel["pos"][2]) + 200.0,
                        heading_deg=float(p_tel.get("yaw_deg", 0.0)),
                    )

            t_wall0 = time.perf_counter()
            step_i = 0
            last_mode = "init"
            dt_step = ticks_per_step / 60.0 if step_mode else (1.0 / 30.0)
            prev_sim_t = float(state.get("t", 0.0))

            while not state.get("done", False) and step_i < 1200:
                step_i += 1
                k_tel = state["units"]["kamikaze_1"]
                p_tel = state["units"]["princess_1"]
                tgt, win_gate = _select_strike_target(
                    state,
                    preferred_zone=("indoor" if scen == "window_strike" else None),
                )

                cur_sim_t = float(state.get("t", 0.0))
                dt_now = max(1.0 / 120.0, cur_sim_t - prev_sim_t) if cur_sim_t > prev_sim_t else dt_step
                prev_sim_t = cur_sim_t

                if tgt is None:
                    cmd = AcroCommand(throttle=0.46, pitch_rate=0.0, roll_rate=0.0, yaw_rate=0.0, mode="idle")
                    p_cmd = {"vx": 0.0, "vy": 0.0, "vz": 0.0, "yaw_rate": 0.0, "gimbal_rate": 0.0}
                else:
                    p_cmd = _compute_princess_tracking_cmd(p_tel, tgt["pos"])
                    cam_k = tgt.get("in_cam_kamikaze", {})
                    use_bearing = (
                        perception == "vision_imu"
                        and win_gate is None
                        and bool(cam_k.get("visible", False))
                    )
                    if use_bearing:
                        ex, ey = cam_k["err_xy"]
                        cmd = guidance.compute_bearing_strike(
                            drone_tel=k_tel,
                            err_xy=(float(ex), float(ey)),
                            dt=dt_now,
                        )
                    else:
                        cmd = guidance.compute_3d_strike(
                            drone_tel=k_tel,
                            target_pos=tgt["pos"],
                            target_vel=tgt.get("vel", (0.0, 0.0, 0.0)),
                            window_gate_pos=win_gate,
                        )
                last_mode = cmd.mode

                want_frames: List[str] = []
                if export_yolo_dir is not None and (step_i % 6 == 0):
                    want_frames = ["kamikaze_1", "princess_1"]
                elif verify_thermal_recon and (step_i == 15):
                    want_frames = ["princess_1"]

                units_payload = {
                    "kamikaze_1": cmd.to_bridge_dict(),
                    "princess_1": p_cmd,
                }
                if step_mode:
                    state = client.step(units=units_payload, n_ticks=ticks_per_step, want_frames=want_frames)
                else:
                    state = client.control(units=units_payload, want_frames=want_frames)
                    time.sleep(0.016)

                if want_frames and "frames_b64" in state:
                    fb = state["frames_b64"]
                    if export_yolo_dir is not None:
                        k_img = decode_jpeg_b64(str(fb.get("kamikaze_1", "")))
                        if k_img is not None:
                            exported_count += 1
                            _save_synthetic_yolo_sample(
                                export_yolo_dir, exported_count, k_img, state.get("targets", []), "in_cam_kamikaze"
                            )
                        p_img = decode_jpeg_b64(str(fb.get("princess_1", "")))
                        if p_img is not None:
                            exported_count += 1
                            _save_synthetic_yolo_sample(
                                export_yolo_dir, exported_count, p_img, state.get("targets", []), "in_cam_princess"
                            )
                    if verify_thermal_recon and "princess_1" in fb:
                        th_img = decode_jpeg_b64(str(fb.get("princess_1", "")))
                        if th_img is not None:
                            dets = thermal_det.detect(th_img)
                            thermal_frames_checked += 1
                            thermal_dets_total += len(dets)

            ep_res = {
                "scenario": scen,
                "episode": ep_i + 1,
                "seed": seed,
                "hit": bool(state.get("hit", False)),
                "hit_target_id": str(state.get("hit_target_id", "")),
                "fail_reason": str(state.get("fail_reason", "")),
                "min_dist_m": float(state.get("min_dist_m", 999.0)),
                "sim_time_s": float(state.get("t", 0.0)),
                "wall_time_s": round(time.perf_counter() - t_wall0, 2),
                "mode": last_mode,
            }
            results.append(ep_res)
            status = f"HIT ({ep_res['hit_target_id']})" if ep_res["hit"] else f"MISS ({ep_res['fail_reason']}, min={ep_res['min_dist_m']:.2f}m)"
            print(
                f"[{scen} #{ep_i + 1}/{episodes_per_scenario}] {status} | "
                f"sim={ep_res['sim_time_s']:.2f}s wall={ep_res['wall_time_s']:.2f}s mode={last_mode}",
                flush=True,
            )
            if not step_mode:
                # Brief pause so user sees the explosion in live 3D view before next sortie
                time.sleep(0.85)

    hits = sum(1 for r in results if r["hit"])
    summary = {
        "episodes": len(results),
        "hits": hits,
        "hit_rate_pct": round(100.0 * hits / max(1, len(results)), 1),
        "thermal_frames_checked": thermal_frames_checked,
        "thermal_detections_total": thermal_dets_total,
        "exported_yolo_samples": exported_count,
        "results": results,
    }
    print(
        f"\n=== GODOT SWARM SUMMARY: {hits}/{len(results)} HITS ({summary['hit_rate_pct']:.1f}%) | "
        f"Princess FLIR dets={thermal_dets_total} across {thermal_frames_checked} frames ===",
        flush=True,
    )
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Python Swarm AI against Godot 4 FPV Simulator.")
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=["pripyat_city", "pripyat_port", "single_boat"],
        choices=["single_boat", "coastal_swarm", "window_strike", "pripyat_city", "pripyat_port"],
        help="Scenarios to run sequentially.",
    )
    parser.add_argument("--episodes", type=int, default=3, help="Episodes per scenario.")
    parser.add_argument(
        "--perception",
        choices=["vision_imu", "oracle_3d"],
        default="vision_imu",
        help="vision_imu uses bearing-only 2D camera projection + IMU for outdoor dives; oracle_3d uses full 3D.",
    )
    parser.add_argument("--attach", action="store_true", help="Attach to an already running Godot 4 instance.")
    parser.add_argument("--headless", action="store_true", help="Launch Godot 4 in headless mode (no GPU window).")
    parser.add_argument("--fast", action="store_true", help="Run deterministic fast synchronous step mode.")
    parser.add_argument("--ticks-per-step", type=int, default=2, help="Physics ticks (1/60s) per step in --fast mode.")
    parser.add_argument("--time-scale", type=float, default=1.0, help="Realtime simulation speed multiplier.")
    parser.add_argument(
        "--camera",
        choices=["kamikaze", "princess", "overview"],
        default="kamikaze",
        help="Initial Godot display camera view.",
    )
    parser.add_argument("--host", default=DEFAULT_BRIDGE_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_BRIDGE_PORT)
    parser.add_argument("--export-yolo-dir", default="", help="Optional folder to save synthetic YOLO dataset.")
    parser.add_argument("--no-thermal-check", action="store_true", help="Skip Princess FLIR JPEG checks (faster headless).")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    proc = None
    try:
        if not args.attach:
            print(f"Launching Godot 4 simulator (headless={args.headless}, port={args.port})...", flush=True)
            proc = launch_godot_sim(port=args.port, headless=args.headless)

        with GodotSimClient(host=args.host, port=args.port) as client:
            export_dir = Path(args.export_yolo_dir) if args.export_yolo_dir else None
            run_swarm_episodes(
                client=client,
                scenarios=args.scenarios,
                episodes_per_scenario=max(1, int(args.episodes)),
                perception=args.perception,
                step_mode=bool(args.fast or args.headless),
                ticks_per_step=max(1, int(args.ticks_per_step)),
                time_scale=float(args.time_scale),
                camera_mode=args.camera,
                verify_thermal_recon=(not args.no_thermal_check and not args.headless),
                export_yolo_dir=export_dir,
            )
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4.0)
            except Exception:
                proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
