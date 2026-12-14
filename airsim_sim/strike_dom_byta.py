# -*- coding: utf-8 -*-
"""Delegates Dom Byta strikes to the upgraded Native 60-Hz Pyroclastic & Wind-Smoke Engine!"""

import argparse
import time
from strike_pripyat_building import run_artillery, run_drone, run_reset


def exec_drone_strike(reset_first: bool = False) -> None:
    if reset_first:
        run_reset()
        time.sleep(0.4)
    run_drone("dom_byta", wing=1, force_frame=False)


def exec_artillery_salvo() -> None:
    run_artillery("dom_byta", wing=1, force_frame=False)


def exec_reset() -> None:
    run_reset()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Dom Byta 60-Hz Destruction Controller")
    ap.add_argument("--mode", choices=["drone", "artillery", "both", "reset"], required=True)
    ap.add_argument("--pause", type=float, default=3.0)
    args = ap.parse_args()

    if args.mode == "drone":
        run_drone("dom_byta", wing=1)
    elif args.mode == "artillery":
        run_artillery("dom_byta", wing=1)
    elif args.mode == "both":
        run_drone("dom_byta", wing=1)
        time.sleep(args.pause)
        run_artillery("dom_byta", wing=1)
    else:
        run_reset()
