# -*- coding: utf-8 -*-
"""Backwards-compatible wrapper delegating School & Detsad strikes to unified `strike_pripyat_building.py`."""

import argparse
from strike_pripyat_building import run_artillery, run_drone, run_reset

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="50/50 Two-Wing School & Kindergarten Destruction Controller")
    ap.add_argument("--building", choices=["school", "detsad"], required=True)
    ap.add_argument("--mode", choices=["drone", "artillery", "reset"], required=True)
    ap.add_argument("--wing", type=int, choices=[0, 1, 2], default=0)
    args = ap.parse_args()

    if args.mode == "drone":
        run_drone(args.building, args.wing)
    elif args.mode == "artillery":
        run_artillery(args.building, args.wing)
    else:
        run_reset()
