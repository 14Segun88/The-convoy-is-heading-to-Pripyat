"""Compare W-throttle PWM experiment groups saved in data/logs/f6_runs/run_*/summary.json."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_group_name(summary: Mapping[str, Any], include_untagged: bool) -> Optional[str]:
    meta = summary.get("meta") or {}
    tag = str(meta.get("experiment_tag") or "").strip()
    duty = meta.get("w_pwm_duty")
    mode = str(meta.get("w_pwm_mode") or "").strip().lower()
    base = meta.get("w_pwm_base")
    if tag:
        return tag
    if mode == "auto":
        base_pct = int(round(float(base if base is not None else 0.85) * 100.0))
        return f"w_auto{base_pct}"
    if duty is not None:
        return f"w_{int(round(float(duty) * 100.0)):02d}"
    return "untagged" if include_untagged else None


def _avg(vals: Sequence[Optional[float]]) -> Optional[float]:
    clean = [float(v) for v in vals if v is not None]
    if not clean:
        return None
    return sum(clean) / float(len(clean))


def summarize_experiment_runs(
    summaries: Sequence[Mapping[str, Any]],
    include_untagged: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Aggregate F6 black-box summaries by experiment tag/duty group."""
    buckets: Dict[str, List[Mapping[str, Any]]] = {}
    for row in summaries:
        grp = _resolve_group_name(row, include_untagged=include_untagged)
        if grp is None:
            continue
        buckets.setdefault(grp, []).append(row)

    report: Dict[str, Dict[str, Any]] = {}
    for grp in sorted(buckets):
        rows = buckets[grp]
        cmd_duties = [
            float((r.get("meta") or {}).get("w_pwm_duty"))
            for r in rows
            if (r.get("meta") or {}).get("w_pwm_duty") is not None
        ]
        auto_bases = [
            float((r.get("meta") or {}).get("w_pwm_base") or 0.85)
            for r in rows
            if str((r.get("meta") or {}).get("w_pwm_mode") or "").lower() == "auto"
        ]
        act_w = [
            float(r["w_on_frac_actual"])
            if r.get("w_on_frac_actual") is not None
            else float(r.get("w_held_pct", 0.0)) / 100.0
            for r in rows
        ]
        reasons = Counter(str(r.get("reason", "unknown")) for r in rows)
        report[grp] = {
            "runs": len(rows),
            "cmd_w_duty": round(sum(cmd_duties) / len(cmd_duties), 3) if cmd_duties else None,
            "auto_base": round(sum(auto_bases) / len(auto_bases), 3) if auto_bases else None,
            "actual_w_frac": round(sum(act_w) / len(act_w), 3) if act_w else 0.0,
            "fps_mean": round(_avg([r.get("fps_mean") for r in rows]) or 0.0, 1),
            "duration_s_mean": round(_avg([r.get("duration_s") for r in rows]) or 0.0, 2),
            "sum_dy_mean": round(_avg([r.get("sum_sent_dy") for r in rows]) or 0.0, 1),
            "ty_n_start_mean": round(v, 4) if (v := _avg([r.get("ty_n_start") for r in rows])) is not None else None,
            "ty_n_end_mean": round(v, 4) if (v := _avg([r.get("ty_n_end") for r in rows])) is not None else None,
            "ty_n_slope_mean": round(v, 4) if (v := _avg([r.get("ty_n_slope_per_s") for r in rows])) is not None else None,
            "ey_slope_mean": round(v, 4) if (v := _avg([r.get("ey_slope_per_s") for r in rows])) is not None else None,
            "tgt_h_px_start_mean": round(v, 1) if (v := _avg([r.get("tgt_h_px_start") for r in rows])) is not None else None,
            "tgt_h_px_end_mean": round(v, 1) if (v := _avg([r.get("tgt_h_px_end") for r in rows])) is not None else None,
            "reasons": dict(reasons),
        }
    return report


def load_summaries(runs_dir: Path) -> List[Dict[str, Any]]:
    """Load all run_*/summary.json dictionaries sorted chronologically."""
    out: List[Dict[str, Any]] = []
    if not runs_dir.is_dir():
        return out
    for run_path in sorted(runs_dir.glob("run_*")):
        sum_path = run_path / "summary.json"
        if not sum_path.is_file():
            continue
        try:
            data = json.loads(sum_path.read_text(encoding="utf-8"))
            data["_run_dir"] = run_path.name
            out.append(data)
        except Exception:
            continue
    return out


def format_report_table(report: Mapping[str, Mapping[str, Any]]) -> str:
    """Format aggregated experiment metrics into an ASCII comparison table."""
    if not report:
        return "No matching experiment runs found."
    header = (
        f"{'Group':<12} {'N':>3} {'CmdW':>6} {'ActW':>6} {'FPS':>5} "
        f"{'sum_dy':>7} {'ty0->tyN':>15} {'ty/s':>8} {'ey/s':>8} {'h_px0->N':>11} Reasons"
    )
    lines = [header, "-" * len(header)]
    for grp, st in report.items():
        if st.get("auto_base") is not None:
            cmd_s = f"auto{int(round(float(st['auto_base']) * 100.0)):02d}"
        elif st["cmd_w_duty"] is not None:
            cmd_s = f"{st['cmd_w_duty'] * 100:5.0f}%"
        else:
            cmd_s = " const"
        act_s = f"{st['actual_w_frac'] * 100:5.1f}%"
        ty0 = f"{st['ty_n_start_mean']:+.3f}" if st["ty_n_start_mean"] is not None else "  n/a"
        tyn = f"{st['ty_n_end_mean']:+.3f}" if st["ty_n_end_mean"] is not None else "  n/a"
        tys = f"{st['ty_n_slope_mean']:+.4f}" if st["ty_n_slope_mean"] is not None else "     n/a"
        eys = f"{st['ey_slope_mean']:+.4f}" if st["ey_slope_mean"] is not None else "     n/a"
        h0 = f"{st['tgt_h_px_start_mean']:.0f}" if st["tgt_h_px_start_mean"] is not None else "-"
        hn = f"{st['tgt_h_px_end_mean']:.0f}" if st["tgt_h_px_end_mean"] is not None else "-"
        rs = ", ".join(f"{k}:{v}" for k, v in sorted((st.get("reasons") or {}).items()))
        lines.append(
            f"{grp:<12} {st['runs']:>3d} {cmd_s:>6} {act_s:>6} {st['fps_mean']:>5.1f} "
            f"{st['sum_dy_mean']:>+7.1f} {ty0}->{tyn:>6} {tys:>8} {eys:>8} {h0 + '->' + hn:>11} {rs}"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze W-throttle PWM experiment runs.")
    parser.add_argument(
        "--runs-dir",
        type=str,
        default=str(PROJECT_ROOT / "data" / "logs" / "f6_runs"),
        help="Path to f6_runs archive directory.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Include untagged runs alongside tagged/PWM experiment runs.",
    )
    args = parser.parse_args()
    summaries = load_summaries(Path(args.runs_dir))
    report = summarize_experiment_runs(summaries, include_untagged=bool(args.all))
    print(format_report_table(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
