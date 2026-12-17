# Инструкция для ИИ-агента и пользователя: полное восстановление проекта «Оборона Припяти» (v0.3-cpp-hunter-ppo-native) с GitHub

> **Назначение документа:** Этот файл содержит исчерпывающие команды и точные контрольные суммы для того, чтобы любой агент или пользователь мог на чистом диске **1-в-1** скачать с GitHub и запустить последнюю рабочую версию игры **«Оборона Припяти»** (включая нативный `.exe`-билд `WindowsNoEditor`, полный C++-проект UE 4.27, обученные веса PPO/YOLOv8 и 80-кадровый датасет помещений).

---

## 1. Где лежит эталонная версия на GitHub

- **Репозиторий:** `https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat.git`
- **Отдельная ветка (код, C++, конфиги, веса PPO, разметка, скрипты):** `v0.3-cpp-hunter-ppo-native`
- **GitHub Release с бинарными ассетами (`.exe`, UE4 `Content`, плагин `AirSim`, веса `.pt`, датасет):**
  `https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat/releases/tag/v0.3-cpp-hunter-ppo-native`
- **Движок UE 4.27 (оставлен локально на диске):** `D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Build\BatchFiles\Build.bat`

### Что именно зафиксировано в ветке `v0.3-cpp-hunter-ppo-native`
1. **ИИ дрон-охотник (`HunterPPO`):** 3 выделенных дрона-охотника персонально на главного героя (`ГГ`) + 7 общих камикадзе. Обучено по 80-кадровой разметке интерьеров + `configs/p6_indoor_nav_graph.json` (`pripyat_defense/weights/hunter_ppo_policy.json` + `hunter_ppo.pt`). Охотники облетают фоновую застройку Р4, выходят по улицам Р6 к дому `ГГ`, влетают в подъезд, ходят по лестницам и комнатам всех этажей до контакта на этаже `ГГ`. Верифицировано в нативном UE4 C++ (`-P6TestHunterPPO80`, 50% личного состава Р6 на паузе, активная половина на равных): **`81.82%`** контакта (`9/11` разрешившихся: `8` попаданий по `ГГ`, `1` сбит `ГГ`, `2` сбиты ПВО, `1` таймаут), **`43` прохода по лестницам**, **`38` осмотров комнат**, **`117.62 FPS`**.
2. **Сверху убраны метки дронов:** отключены прицельный крест и обводки (ромбы) над летящими FPV-дронами и сигнальной ракетой РСП-30 в воздушном пространстве.
3. **Перенесена на C++:** вся боевая симуляция перенесена в нативный модуль UE 4.27 `Blocks` (`PripyatP6CombatManager`, `PripyatALifeDefense`, `PripyatMothershipPPO`, `PripyatFpvKamikaze`, `PripyatSoldierPawn`, `PripyatP6HUD`) и собрана в самостоятельный `.exe` (`WindowsNoEditor`) без Python/Tkinter-моста (`114–118 FPS`).
4. **Улучшены трассера:** усилены длина, толщина и яркость трассеров АК-47 и ПВО, добавлена стрельба стрелков с АК-47 по летящим FPV, 3D-ракета тревоги РСП-30, индивидуальный объёмный звук каждого вооружения и звук FPV с эффектом Доплера.
5. **Убрана панель здоровья / патронов:** нижняя панель HP, брони и БК удалена с экрана бойца для чистого обзора.

---

## 2. Состав GitHub Release `v0.3-cpp-hunter-ppo-native` (5 проверенных архивов)

| Архив | Файлов | Точный размер (байт) | SHA-256 | Что внутри / куда распаковывается | URL |
| :--- | ---: | ---: | :--- | :--- | :--- |
| `PripyatP6_WindowsNoEditor_v0.3.zip` | 102 | `920819656` (878.2 МБ) | `d9733a56432de853d535e468fa21c436ed5d209c0269ae46d6764af6c50242f6` | Готовая игра `.exe` (`Blocks.exe`, `.pak`, `Configs\PripyatP6\`) -> `WindowsNoEditor` | [Скачать](https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat/releases/download/v0.3-cpp-hunter-ppo-native/PripyatP6_WindowsNoEditor_v0.3.zip) |
| `PripyatP6_UE4_Content_Core_v0.3.zip` | 721 | `1159934440` (1106.2 МБ) | `002683446242503bb64c913d531939668b6d53fe4522b0cdde0a41b0cc84b05b` | Карта и паки `Content\{FlyingCPP,PripyatScans,RealPripyat,RealismPack,StarterContent}` -> `DroneFactorySim\` | [Скачать](https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat/releases/download/v0.3-cpp-hunter-ppo-native/PripyatP6_UE4_Content_Core_v0.3.zip) |
| `PripyatP6_UE4_Content_Pripyat2009_v0.3.zip` | 2190 | `1451702943` (1384.5 МБ) | `20f4e0ed842fba553b9378611279578dc3399cdc10a6132e5349602e6572a9d7` | Здания, текстуры 2K/4K, аудио, PBR-киты `Content\Pripyat2009` -> `DroneFactorySim\` | [Скачать](https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat/releases/download/v0.3-cpp-hunter-ppo-native/PripyatP6_UE4_Content_Pripyat2009_v0.3.zip) |
| `PripyatP6_UE4_Plugin_AirSim_v0.3.zip` | 1452 | `157784091` (150.5 МБ) | `fda8b287c6f925818c3573ff7fccec65187d0dc1cf29a963bef6e126aa54e090` | Плагин `Plugins\AirSim` (без `Intermediate`) -> `DroneFactorySim\` | [Скачать](https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat/releases/download/v0.3-cpp-hunter-ppo-native/PripyatP6_UE4_Plugin_AirSim_v0.3.zip) |
| `PripyatP6_Models_And_IndoorDataset_v0.3.zip` | 678 | `222142715` (211.9 МБ) | `b0028a3b6fc16a7e47c63499f1f1197a56ca03bbeebb40623f9295a6a7cce5ef` | Веса YOLOv8 `pripyat_*`, `hunter_ppo.pt`, 80 PNG-кадров и бекап разметки -> `D:\drone_ai_demos\` | [Скачать](https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat/releases/download/v0.3-cpp-hunter-ppo-native/PripyatP6_Models_And_IndoorDataset_v0.3.zip) |

---

## 3. Инструкция для ИИ-агента: пошаговое восстановление (Windows PowerShell 5.1)

> **Правило PowerShell 5.1:** Не используйте `&&` или `||`; используйте `;` и проверку `$LASTEXITCODE`.  
> **SSL в Git для Windows:** Если `git clone` выдаст `schannel: SEC_E_UNTRUSTED_ROOT`, используйте флаг `-c http.sslBackend=openssl`.  
> **Место на диске:** Для **Варианта А** (только игра `.exe`) нужно ~`2.0 ГБ` свободного места (`C:` или `D:`). Для **Варианта Б** (весь проект C++ + UE 4.27 + датасет) нужно ~`5.5 ГБ` на `D:` (архивы скачиваются и удаляются по одному через временную папку).

### Вариант А — Быстрый запуск готовой игры `.exe` 1-в-1 (без сборки в UE 4.27)

1. Клонируйте ветку `v0.3-cpp-hunter-ppo-native`:
```powershell
$dstRepo = "C:\Users\123\Desktop\Наталья проф"
git -c http.sslBackend=openssl clone -b v0.3-cpp-hunter-ppo-native --single-branch https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat.git "$dstRepo"
```
*(Если папка `Наталья проф` уже существует и не пуста, клонируйте во временную папку или в `D:\PripyatP6_Repo`.)*

2. Запустите скрипт восстановления в режиме `game`:
```powershell
cd "$dstRepo"
python .\restore_pripyat_from_git.py --mode game
```
Скрипт автоматически:
- прочтёт `release_manifest.json`,
- скачает `PripyatP6_WindowsNoEditor_v0.3.zip` и проверит SHA-256 (`d9733a56...`),
- распакует сборку в `C:\PripyatGameBuild\WindowsNoEditor` (или автоматически в `D:\PripyatGameBuild\WindowsNoEditor`, если на `C:` меньше `1.6 ГБ`),
- разложит все 5 актуальных конфигов (`hunter_ppo_policy.json`, `mothership_ppo_policy.json`, `p6_garrison_and_buildings.json`, `p6_indoor_nav_graph.json`, `p6_native_config.json`) в `DroneFactorySim\Configs\PripyatP6\`.

3. Запустите игру:
```powershell
.\start_pripyat_p6_exe.bat
```
Или напрямую:
```powershell
Start-Process -FilePath "C:\PripyatGameBuild\WindowsNoEditor\DroneFactorySim\Binaries\Win64\Blocks.exe" -ArgumentList '"/Game/FlyingCPP/Maps/PripyatP6NativeMap?game=/Script/Blocks.PripyatP6GameMode"','-ResX=1600','-ResY=900','-WINDOWED'
```

### Вариант Б — Полное восстановление C++ исходников UE 4.27 + перекомпиляция + веса и датасет

1. Клонируйте ветку `v0.3-cpp-hunter-ppo-native` (если ещё не клонировали):
```powershell
$dstRepo = "D:\PripyatP6_Repo"
git -c http.sslBackend=openssl clone -b v0.3-cpp-hunter-ppo-native --single-branch https://github.com/14Segun88/The-convoy-is-heading-to-Pripyat.git "$dstRepo"
cd "$dstRepo"
```

2. Запустите восстановление в режиме `full`:
```powershell
python .\restore_pripyat_from_git.py --mode full --ue4-project-dir "D:\AirSim_UE4\Projects\DroneFactorySim" --demos-dir "D:\drone_ai_demos"
```
Скрипт скачает по очереди (с проверкой SHA-256 и удалением `.zip` сразу после распаковки):
- `WindowsNoEditor` -> `C:\PripyatGameBuild\WindowsNoEditor` (или `D:\...`),
- `Content` + `Plugins\AirSim` -> `D:\AirSim_UE4\Projects\DroneFactorySim\`,
- исходники `ue4_cpp_source\DroneFactorySim\*` (`.uproject`, `Config\*.ini`, `Configs\PripyatP6\*.json`, `Source\Blocks\*`) -> `D:\AirSim_UE4\Projects\DroneFactorySim\`,
- веса `hunter_ppo.pt`, `pripyat_p6_recon_v1\weights\best.pt` и 80 PNG-кадров с разметкой -> `D:\drone_ai_demos\`.

3. При необходимости пересобрать C++ модуль `Blocks` с нуля (используя сохранённый движок `D:\AirSim_UE4\EpicGames\UE_4.27`):
```powershell
$env:TEMP = "D:\drone_ai_demos\_tmp"
$env:TMP  = "D:\drone_ai_demos\_tmp"
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
& "D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Build\BatchFiles\Build.bat" Blocks Win64 Development "D:\AirSim_UE4\Projects\DroneFactorySim\DroneFactorySim.uproject" -WaitMutex -NoHotReload
if ($LASTEXITCODE -eq 0) {
    $dstExe = "C:\PripyatGameBuild\WindowsNoEditor\DroneFactorySim\Binaries\Win64\Blocks.exe"
    if (Test-Path $dstExe) { Remove-Item $dstExe -Force }
    Copy-Item "D:\AirSim_UE4\Projects\DroneFactorySim\Binaries\Win64\Blocks.exe" $dstExe -Force
}
```

4. *(Опционально)* Проверка автотеста `-P6TestHunterPPO80` после восстановления или правки C++:
```powershell
Start-Process -FilePath "C:\PripyatGameBuild\WindowsNoEditor\DroneFactorySim\Binaries\Win64\Blocks.exe" -ArgumentList '"/Game/FlyingCPP/Maps/PripyatP6NativeMap?game=/Script/Blocks.PripyatP6GameMode"','-P6TestHunterPPO80','-ResX=1600','-ResY=900','-WINDOWED' -Wait
Get-Content "D:\drone_ai_demos\hunter_ppo_ue4_verify.json"
```
Ожидаемый эталон: `"policy_loaded": true`, `"paused_personnel": 36`, `"hunters_launched": 12`, `"player_engagement_pct" >= 80.0`, `"hunters_timed_out" <= 2`.

---

## 4. Как управлять игрой и смотреть глазами ИИ дрона-охотника

- **`1`** — камера от первого лица за бойца (ГГ с АК-47 / ГП-25).
- **`2`** или **`T`** — камера БПЛА-матки сверху (`F` — тепловизор FLIR, колесо мыши — зум).
- **`3`** — камера **`ОЧКИ FPV 4:3`** (в режиме `АВТО-ДОВОДКА ИИ` без захвата ручного управления):
  - Зайдите ГГ в любой дом и подождите ~`8 с` до запуска тройки охотников (`Ох:3/3`).
  - Нажмите **`3`**, затем листайте дроны клавишами **`Q` / `E`**, пока в нижней строке OSD не появится **`ЦЕЛЬ: ИГРОК (ПОИСК ИИ)`** — вы будете видеть в реальном времени от первого лица, как нейросеть `HunterPPO` ищет ваш этаж и влетает в подъезд.
  - **Не нажимайте `F6` и `P`** во время наблюдения (`F6` включает ручной режим Acro, `P` ставит бой на паузу).
- **`Tab`** — тактический планшет / освобождение курсора; **`Esc`** — выход.
