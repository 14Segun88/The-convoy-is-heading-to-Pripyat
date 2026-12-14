# -*- coding: utf-8 -*-
r"""
Battlefield: Bad Company 2 ("Destruction 2.0") Live 2-Building Showcase (`bc2_showcase_1_demo.bat`):
Demonstrates all 5 Frostbite Destruction 2.0 pillars side-by-side in Central Pripyat (`WASD + RMB` unlocked!):

  1. 9-Story Walkable Residential Panel House `res_29` (`50% / 50%`, `P9_88`):
     - Wing 1 FPV Drone Breach -> Jagged concrete blast crater with 26+ bent steel rebar rods & twisted balcony,
       opening straight into the wallpaper & parquet rooms!
     - Wing 1 Heavy Artillery -> 1.05s concrete groan & shudder + 1st-floor window dust jets -> 12 deg leaning
       pancake descent into warm concrete dust curtain -> seamless swap inside dust to sculpted walkable
       `SM_BC2_Ruin_P9_88_W1` + 9-story interior fracture cross-section `SM_BC2_P9_88_SeamScar` on surviving Wing 2!
     - Wing 2 FPV Drone Breach -> Jagged rebar crater on remaining half!
     - Wing 2 Heavy Artillery -> 1.05s groan -> leaning collapse into dust -> sculpted `SM_BC2_Ruin_P9_88_W2`!

  2. Public Landmark Dom Byta «Yubileyny» (`dom_byta`, `100%` Full Collapse, 65m next door!):
     - FPV Drone Breach -> Shatters storefront bay & snaps in 3D jagged rebar `BC2_BreachCollar`!
     - Heavy Artillery -> 1.05s cavernous hall groan & column cracking -> progressive wide-span collapse into
       plaza dust wall -> seamless swap to 54m x 46m sculpted `SM_BC2_Ruin_DomByta` mountain + soft curling
       `T_Smoke_SubUV` fluid-simulation smoke column drifting high off the edge of the map!
"""

from __future__ import annotations

import time
import strike_pripyat_building as spb


def run_bc2_showcase() -> None:
    print("=" * 78)
    print(" ЭТАЛОН BATTLEFIELD: BAD COMPANY 2 (DESTRUCTION 2.0) — 2 ЗДАНИЯ В ЦЕНТРЕ ПРИПЯТИ")
    print(" 1) 9-этажная входимая панелька №29 (50% / 50%)   2) Дом быта «Юбилейный» (100%)")
    print(" Свободный полёт камеры (WASD + ПКМ) разблокирован на всём протяжении показа!")
    print("=" * 78, flush=True)

    print("[ПОДГОТОВКА] Сброс сцены в исходное целое состояние...", flush=True)
    spb.run_reset()
    time.sleep(0.6)

    # 1. 9-Story Walkable Panel House `res_29` — Wing 1 (first 50%)
    print("\n[1/2] >>> 9-этажная входимая панелька №29 (Первые 50% — Крыло 1) <<<", flush=True)
    print("  -> Удар FPV-дрона: рваный пролом стены с бетонными зубьями, арматурой и видом в комнаты...", flush=True)
    spb.run_drone(
        "res_29", wing=1, force_frame=True,
        hud_banner="[BC2 Эталон 1/2] 9-этажка №29 (Крыло 1): Рваный пролом FPV-дрона с арматурой",
    )
    time.sleep(3.2)

    print("  -> Залп артиллерии: 1 с стон и дрожь бетона -> крен 12° в завесу пыли -> скульптированный завал + срез 9 этажей!", flush=True)
    spb.run_artillery(
        "res_29", wing=1, force_frame=False,
        hud_banner="[BC2 Эталон 1/2] 9-этажка №29 (Крыло 1): Надлом -> Крен в пыль -> Скульптированные руины (50%)",
    )
    time.sleep(4.6)

    # 2. 9-Story Walkable Panel House `res_29` — Wing 2 (remaining 50%)
    print("\n[1/2] >>> 9-этажная входимая панелька №29 (Вторые 50% — Крыло 2) <<<", flush=True)
    print("  -> Удар FPV-дрона по уцелевшей половине дома...", flush=True)
    spb.run_drone(
        "res_29", wing=2, force_frame=False,
        hud_banner="[BC2 Эталон 1/2] 9-этажка №29 (Крыло 2): Рваный пролом второй половины",
    )
    time.sleep(2.8)

    print("  -> Залп артиллерии: надлом и обрушение второй половины дома в скульптированный завал...", flush=True)
    spb.run_artillery(
        "res_29", wing=2, force_frame=False,
        hud_banner="[BC2 Эталон 1/2] 9-этажка №29 (Крыло 2): Обрушение оставшихся 50% + текстурный SubUV-дым",
    )
    time.sleep(4.8)

    # 3. Public Landmark Dom Byta «Yubileyный» (`dom_byta`, 100%)
    print("\n[2/2] >>> Дом быта «Юбилейный» (100% общественное здание) <<<", flush=True)
    print("  -> Удар FPV-дрона по фасаду: выбивание секции с рваным воротником бетона и арматуры...", flush=True)
    spb.run_drone(
        "dom_byta", wing=1, force_frame=True,
        hud_banner="[BC2 Эталон 2/2] Дом быта «Юбилейный»: Рваный пролом фасада FPV-дроном",
    )
    time.sleep(3.2)

    print("  -> Залп артиллерии: стон несущих колонн -> оседание в пылевой вал -> цельная гора руин + уход дыма по ветру!", flush=True)
    spb.run_artillery(
        "dom_byta", wing=1, force_frame=False,
        hud_banner="[BC2 Эталон 2/2] Дом быта «Юбилейный»: Надлом колонн -> Завал руин + унос SubUV-дыма за карту",
    )

    print("\n" + "=" * 78)
    print(" ПОКАЗ ЗАВЕРШЁН! Пыль оседает вокруг скульптированных завалов, а текстурный дым уходит в небо и за край карты.")
    print(" Подлетите вплотную (WASD + ПКМ), чтобы осмотреть слоёные плиты, арматуру и проломы, или запустите bc2_showcase_2_reset.bat.")
    print("=" * 78, flush=True)


if __name__ == "__main__":
    run_bc2_showcase()
