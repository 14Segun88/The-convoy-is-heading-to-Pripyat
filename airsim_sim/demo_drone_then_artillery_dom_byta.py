# -*- coding: utf-8 -*-
"""
Runs the Free-Camera Dom Byta two-stage sequence (zero window minimize, 100% free WASD camera!):
  1) 5.0s clearly visible FPV Kamikaze Drone strike -> 10s free-camera inspection pause
  2) 3 slow 2.3s falling 203mm artillery shells -> rolling concrete dust & 6-piece roof collapse!
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from strike_dom_byta import exec_artillery_salvo, exec_drone_strike

if __name__ == "__main__":
    exec_drone_strike(reset_first=True)
    print("10s free-flight pause — fly around the breached 3rd-floor hall with WASD + Right Mouse Button!")
    time.sleep(10.0)
    exec_artillery_salvo()
