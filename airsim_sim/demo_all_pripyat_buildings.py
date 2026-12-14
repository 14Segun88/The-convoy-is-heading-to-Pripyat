# -*- coding: utf-8 -*-
r"""
Grand Tour Showcase Script: Sequential FPV Drone Breach -> Artillery Collapse across ALL 13 Destructible Pripyat Buildings!

Sequence (in one continuous `Simulate` session — every destroyed building stays in ruins as you tour the city,
and `WASD + RMB` free camera flight remains unlocked at all times!):

  1.  [100%]   Дом быта «Юбилейный» (`dom_byta`)          : Дрон -> Артиллерия (100%)
  2.  [50/50]  Школа №1 (`school`)                        : Крыло 1 (Дрон -> Арта 50%) -> Крыло 2 (Дрон -> Арта 50%)
  3.  [50/50]  Детский сад (`detsad`)                     : Крыло 1 (Дрон -> Арта 50%) -> Крыло 2 (Дрон -> Арта 50%)
  4.  [50/50]  Кинотеатр «Прометей» (`prometey`)          : Фойе 50% (Дрон -> Арта) -> Кинозал 50% (Дрон -> Арта)
  5.  [50/50]  Кафе «Припять» (`kafe_pripyat`)            : Зал 50% (Дрон -> Арта) -> Терраса/причал 50% (Дрон -> Арта)
  6.  [50/50]  Поликлиника МСЧ-126 (`poliklinika`)        : Корпус 1 50% (Дрон -> Арта) -> Корпус 2 50% (Дрон -> Арта)
  7.  [100%]   Магазин «Книги» (`knigi`)                  : Дрон -> Артиллерия (100%)
  8.  [100%]   Магазин «Светлячок» (`svetlyachok`)        : Дрон -> Артиллерия (100%)
  9.  [100%]   «Универмаг» (`univermag`)                  : Дрон -> Артиллерия (100%)
  10. [100%]   «Химчистка» / Прачечная (`himchistka`)     : Дрон -> Артиллерия (100%)
  11. [100%]   Павильон «КБО» (`kbo`)                     : Дрон -> Артиллерия (100%)
  12. [100%]   Магазин «Берізка» (`berizka`)              : Дрон -> Артиллерия (100%)
  13. [100%]   Магазин «Гастроном» (`gastronom`)          : Дрон -> Артиллерия (100%)

Usage:
  "D:\venvs\drone_ai\Scripts\python.exe" airsim_sim\demo_all_pripyat_buildings.py
  "D:\venvs\drone_ai\Scripts\python.exe" airsim_sim\demo_all_pripyat_buildings.py --start-from prometey
  "D:\venvs\drone_ai\Scripts\python.exe" airsim_sim\demo_all_pripyat_buildings.py --only prometey poliklinika knigi
"""

from __future__ import annotations

import argparse
import math
import time

import strike_dom_byta as sdb
import strike_pripyat_building as spb


TOUR_ORDER = [
    ("dom_byta",     "Дом быта «Юбилейный» (100%)",             1),
    ("school",       "Школа №1 (50% / 50%)",                    2),
    ("detsad",       "Детский сад «Золотой ключик» (50% / 50%)", 2),
    ("prometey",     "Кинотеатр «Прометей» (50% / 50%)",        2),
    ("kafe_pripyat", "Кафе «Припять» (50% / 50%)",              2),
    ("poliklinika",  "Поликлиника МСЧ-126 (50% / 50%)",         2),
    ("knigi",        "Магазин «Книги» (100%)",                  1),
    ("svetlyachok",  "Магазин «Светлячок» (100%)",              1),
    ("univermag",    "«Универмаг» (100%)",                      1),
    ("himchistka",   "«Химчистка» / Прачечная (100%)",          1),
    ("kbo",          "Павильон «КБО» (100%)",                   1),
    ("berizka",      "Магазин «Берізка» (100%)",                1),
    ("gastronom",    "Магазин «Гастроном» (100%)",              1),
]


def _frame_dom_byta_editor() -> None:
    """Positions Editor viewport cleanly in front of Dom Byta before entering Simulate."""
    remote = spb._open_remote()
    try:
        cmd = (
            "import json, math, unreal\n"
            "with open('D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/dom_byta/dom_byta_ue4_coords.json') as f:\n"
            "    bcx, bcy, bgz = json.load(f)['building_center_ue4_cm']\n"
            "cam_l = unreal.Vector(bcx + 2350.0, bcy + 8200.0, bgz + 2450.0)\n"
            "dx, dy, dz = bcx - cam_l.x, bcy - cam_l.y, (bgz + 1350.0) - cam_l.z\n"
            "cam_r = unreal.Rotator(0.0, math.degrees(math.atan2(dz, math.hypot(dx, dy))), math.degrees(math.atan2(dy, dx)))\n"
            "unreal.EditorLevelLibrary.set_level_viewport_camera_info(cam_l, cam_r)\n"
        )
        remote.run_command(cmd, unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
    finally:
        remote.stop()


def _hud_print(msg: str) -> None:
    remote = spb._open_remote()
    try:
        cmd = (
            "import unreal\n"
            "_ws = unreal.EditorLevelLibrary.get_pie_worlds(False)\n"
            "_w = _ws[0] if _ws else unreal.EditorLevelLibrary.get_editor_world()\n"
            f"unreal.SystemLibrary.print_string(_w, {msg!r}, True, False, unreal.LinearColor(1.0, 0.88, 0.25, 1.0), 8.0)\n"
        )
        remote.run_command(cmd, unattended=True, exec_mode=spb.ue_remote.MODE_EXEC_FILE, raise_on_failure=False)
    finally:
        remote.stop()


def run_grand_tour(
    targets: list[tuple[str, str, int]],
    pause_breach: float = 1.2,
    pause_wing: float = 2.0,
    pause_bldg: float = 2.4,
    reset_at_start: bool = True,
) -> None:
    total = len(targets)
    print("=" * 78)
    print(f" ЗАПУСК ПОЛНОЙ ПРОВЕРКИ РАЗРУШАЕМОСТИ ({total} ЗДАНИЙ ПРИПЯТИ: ДРОН -> АРТА)")
    print(" Свободный полёт камеры (WASD + ПКМ) остаётся разблокированным на всём маршруте!")
    print("=" * 78, flush=True)

    if reset_at_start:
        print("[ПОДГОТОВКА] Сброс всех 13 зданий в исходное целое состояние...", flush=True)
        spb.run_reset()
        time.sleep(0.6)

    for idx, (bkey, title_ru, nwings) in enumerate(targets, start=1):
        print(f"\n[{idx}/{total}] >>> {title_ru} [{bkey}] <<<", flush=True)

        if nwings == 2:
            # First 50% wing: frame the whole building cleanly once, then Drone -> Artillery!
            banner_1 = f"[{idx}/{total}] {title_ru} — Первые 50% (Крыло 1: Дрон -> Арта)"
            print(f"  -> Этап 1/2 (первые 50%): Удар FPV-дрона...", flush=True)
            spb.run_drone(bkey, wing=1, force_frame=True, hud_banner=banner_1)
            time.sleep(pause_breach)

            print(f"  -> Этап 1/2 (первые 50%): Залп артиллерии и обрушение Крыла 1...", flush=True)
            spb.run_artillery(bkey, wing=1, force_frame=False)
            time.sleep(pause_wing)

            # Second 50% wing: keep current camera angle so user watches the remaining 50% get hit!
            banner_2 = f"[{idx}/{total}] {title_ru} — Вторые 50% (Крыло 2: Дрон -> Арта)"
            print(f"  -> Этап 2/2 (оставшиеся 50%): Удар FPV-дрона по целому Крылу 2...", flush=True)
            spb.run_drone(bkey, wing=2, force_frame=False, hud_banner=banner_2)
            time.sleep(pause_breach)

            print(f"  -> Этап 2/2 (оставшиеся 50%): Залп артиллерии и обрушение Крыла 2...", flush=True)
            spb.run_artillery(bkey, wing=2, force_frame=False)
            time.sleep(pause_bldg)
        else:
            # 100% full-collapse building: frame building once, then Drone -> Artillery!
            banner = f"[{idx}/{total}] {title_ru} — Дрон -> Полное обрушение артой"
            print(f"  -> Удар FPV-дрона по фасаду...", flush=True)
            spb.run_drone(bkey, wing=1, force_frame=True, hud_banner=banner)
            time.sleep(pause_breach)

            print(f"  -> Залп артиллерии и 100% обрушение здания...", flush=True)
            spb.run_artillery(bkey, wing=1, force_frame=False)
            time.sleep(pause_bldg)

    _hud_print(f"Проверка завершена: все {total} зданий поражены дроном и артиллерией!")
    print("\n" + "=" * 78)
    print(f" ГОТОВО! Все {total} зданий последовательно поражены FPV-дроном и артиллерией.")
    print(" Вы можете свободно облететь руины по городу (WASD + ПКМ) или нажать all_buildings_2_reset.bat для сброса.")
    print("=" * 78, flush=True)


RESIDENTIAL_SAMPLE = [
    ("res_29",    "9-этажная панелька №29 (50% / 50%)",       2),
    ("res_69_w",  "5-этажная хрущёвка №69-З (50% / 50%)",     2),
    ("res_12",    "16-этажная высотка №12 «Свечка» (100%)",   1),
]


def main() -> None:
    all_res = [
        (rk, f"Жилой дом {rk.upper()}", (1 if rk in {"res_12", "res_18_nw", "res_18_se", "res_26", "res_93", "res_94", "res_100"} else 2))
        for rk in spb.RESIDENTIAL_BUILDINGS
    ]
    full_catalog = TOUR_ORDER + all_res
    all_keys = [t[0] for t in full_catalog]
    ap = argparse.ArgumentParser(description="Sequential Drone + Artillery Showcase across Pripyat Buildings")
    ap.add_argument("--start-from", choices=all_keys, default=None, help="Начать обход с указанного здания")
    ap.add_argument("--only", nargs="+", choices=all_keys, default=None, help="Проверить только выбранный список зданий")
    ap.add_argument("--residential-sample", action="store_true", help="Показать 3 типовых новых жилых дома (9-эт., 5-эт., 16-эт.)")
    ap.add_argument("--include-residential", action="store_true", help="Обойти все 13 общественных зданий + все 35 новых жилых домов (48 объектов)")
    ap.add_argument("--pause-breach", type=float, default=1.2, help="Пауза (сек) после удара дрона перед залпом арты")
    ap.add_argument("--pause-wing", type=float, default=2.0, help="Пауза (сек) между первой и второй половиной 50/50")
    ap.add_argument("--pause-bldg", type=float, default=2.4, help="Пауза (сек) после обрушения перед переходом к следующему зданию")
    ap.add_argument("--no-initial-reset", action="store_true", help="Не сбрасывать сцену перед стартом")
    args = ap.parse_args()

    if args.residential_sample:
        selected = list(RESIDENTIAL_SAMPLE)
    elif args.include_residential:
        selected = list(full_catalog)
    else:
        selected = list(TOUR_ORDER)

    if args.only:
        only_set = set(args.only)
        selected = [t for t in full_catalog if t[0] in only_set]
    elif args.start_from:
        idx0 = next(i for i, t in enumerate(full_catalog) if t[0] == args.start_from)
        selected = full_catalog[idx0:]

    run_grand_tour(
        targets=selected,
        pause_breach=args.pause_breach,
        pause_wing=args.pause_wing,
        pause_bldg=args.pause_bldg,
        reset_at_start=(not args.no_initial_reset and not args.start_from),
    )


if __name__ == "__main__":
    main()
