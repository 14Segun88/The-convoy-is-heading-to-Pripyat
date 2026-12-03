# Drone AI — Автономная связка «Разведчик + Камикадзе» (FPV Kamikaze Drone)

Система компьютерного зрения и управления для игры **FPV Kamikaze Drone** (Windows, GPU NVIDIA GTX 1650 4 GB VRAM, Python 3.13 + PyTorch CUDA 12.6, основной бэкенд управления `keyboard_mouse`, аварийная остановка **F12**).

Проект объединяет два дрона:
1. **Разведчик («Принцесса» / тепловизор)** — обзор, детекция пехоты и техники в тепловизоре (улица и укрытия 1–4 этажей), запись демонстраций тренера (`coach_recorder.py`) и построение тактической карты.
2. **Камикадзе (цветной FPV RGB + Acro)** — распознавание целей по аналоговому цветному FPV-потоку `4:3`, автопилот подлёта (Behavior Cloning) и терминальное Acro-наведение (`F6`).

---

## Текущий статус разработки

| Этап | Компонент | Статус | Ключевой результат |
| --- | --- | --- | --- |
| Этап 1 | Захват экрана, `GameController`, карты, `mock`-PPO | Готово | [calibrate_stage1.py](calibrate_stage1.py), [train_navigation.py](train_navigation.py), [configs/maps/coastal_village.yaml](configs/maps/coastal_village.yaml) |
| Этап 2 | Тепловизионный разведчик (этажи 1–4) | Готово | Модель `thermal_soldier_4floors` (`best.pt`), 595 кадров, турель + сектора часов |
| Этап 3 | RGB-камикадзе (`YOLO v2` + `BC` + Acro-ассист) | В активном тестировании | Модель `kamikaze_rgb_v2` (5 классов), `kamikaze_bc_pilot.zip` (125 вылетов), ассист по `F6` без свала в левый крен |
| Этап 4 | Сквозная связка **Разведчик ↔ `R` ↔ Камикадзе ↔ счётчик убийств** | Следующий шаг | Запуск оркестратора после подтверждения стабильного попадания в режиме ассиста `F6` |

---

## Окружение и хранение данных

Виртуальное окружение Python 3.13 (PyTorch CUDA 12.6) и все тяжёлые датасеты/веса вынесены на диск `D:` для экономии места на `C:`:

```powershell
D:\venvs\drone_ai\Scripts\Activate.ps1
# либо напрямую без активации:
D:\venvs\drone_ai\Scripts\python.exe <скрипт.py>
```

- Корневая папка датасетов, бэкапов и весов: **`D:\drone_ai_demos`**
- При работе со скриптами в PowerShell 5.1 не используется `&&` (вместо этого `; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }`).

---

## Обученные модели (`D:\drone_ai_demos\models`)

| Назначение | Актуальный файл | Размер | Основные показатели |
| --- | --- | --- | --- |
| **Тепловизор разведчика (актуальная, 4 этажа)** | `D:\drone_ai_demos\models\yolo\thermal_soldier_4floors\weights\best.pt` | `6.20 MB` | 595 кадров; Floor 4 cover Recall `60.9%` (`P=70.0%`), outdoor Recall `63.6%` (`P=77.8%`), Floors 1–3 `P=83.1% / R=90.8%`, `5.7 ms` |
| Тепловизор разведчика (архив 3 этажей / базовый) | `D:\drone_ai_demos\models\yolo\thermal_soldier_3floors\weights\best.pt`, `thermal_soldier_v1\weights\best.pt` | `6.20 MB` | Сохранённые базовые чекпоинты |
| **RGB-детектор камикадзе (актуальный v2)** | `D:\drone_ai_demos\models\yolo\kamikaze_rgb_v2\weights\best.pt` | `6.19 MB` | 5 классов: `0:soldier`, `1:window_opening`, `2:boat`, `3:building`, `4:vehicle`; 273 кадра (`batch1` 113 + `batch2` 80 + `batch2_fpv_aug` 80); на чистом FPV `window_opening mAP50 = 0.593` (`P=73.3% / R=55.2%`), `11.6 ms` |
| RGB-детектор камикадзе (базовый v1) | `D:\drone_ai_demos\models\yolo\kamikaze_rgb_v1\weights\best.pt` | `6.19 MB` | Обучен на `batch1` (113 кадров, `mAP50=0.321`) |
| **BC-пилот подлёта камикадзе** | `D:\drone_ai_demos\models\kamikaze\kamikaze_bc_pilot.zip` | `6.95 MB` | 125 вылетов (21 подтверждённое убийство), 11 248 кадров `84×84` (обрезка 4:3), `val_mae = 0.156` |

---

## Быстрый старт — `.bat`-лаунчеры (в корне `drone_ai\`)

### 1. Разведчик (тепловизор)
- **`start_recon_yolo_4floors.bat`** — **актуальный живой запуск** разведки (модель `thermal_soldier_4floors`, HUD, сектора часов, звук).
- **`start_recon_yolo_3floors.bat`** / **`start_recon_yolo.bat`** — предыдущие конфигурации тепловизора.
- **`start_recon_dry.bat`** / **`start_recon_live.bat`** — базовые dry/live режимы `run_recon_kamikaze.py`.
- **`start_recon_train_zone.bat`**, **`start_floor2_mid.bat`**, **`start_floor3_far.bat`**, **`start_recon_long_train.bat`** — тренировка/сбор этажей 1–3.
- **`start_coach_recorder.bat`** — пассивная запись демонстраций тренера (`coach_recorder.py`: `F8` сохраняет кадр после уничтожения в `after_kill/`, не загрязняя негативы YOLO).
- **`train_thermal_4floors.bat`** (также `train_thermal_3floors.bat`, `train_thermal_yolo.bat`) — обучение тепловизионной YOLO-модели.

### 2. Камикадзе (цветной FPV RGB + Acro)
- **`start_kamikaze_assist_live.bat`** — **основной боевой полуавтоматический режим**:
  1. Подлетаешь к цели вручную (пока в ожидании — `ОЖИДАНИЕ (F6=АВТО)`).
  2. Выравниваешь крылья, наводишь крестик примерно на цель и нажимаешь **`F6`** (высокий сигнал `1200 Гц`).
  3. **Убираешь руку с `W` и мыши** — бот удерживает газ `W`, доводит цель рысканием `A`/`D` и мягким тангажом.
  4. Повторный **`F6`** (`520 Гц`) возвращает ручное управление, **`F12`** — мгновенная аварийная остановка.
- **`test_kamikaze_hybrid_dry.bat`** — безопасный сухой тест `YOLO RGB v2 + BC` (HUD можно свободно перетащить на 2-й монитор, фокус окна игры не требуется).
- **`start_kamikaze_hybrid_live.bat`** — полный авто-гибрид (`BC` на дальнем подлёте + `Acro homing` при появлении цели).
- **`test_kamikaze_bc_dry.bat`** / **`start_kamikaze_bc_live.bat`** — тест и боевой запуск чистого `BC`-пилота.

### 3. Сбор, разметка и обучение RGB-камикадзе
- **`start_rgb_soldier_capture.bat`** — пассивный сбор цветных 16:9 скриншотов в игре (`capture_rgb_batch.py`: `F6` = укрытие, `F7` = улица, `F10` = стоп, защита от тепловизионных кадров).
- **`start_kamikaze_labeler.bat`** / **`start_kamikaze_labeler_batch2.bat`** — локальный десктопный разметчик (`label_kamikaze_yolo.py`: автопродолжение, поддержка EN/RU-раскладки и стрелок, `0` = пустой фон, `Space`/`→` = далее).
- **`train_kamikaze_rgb_v2.bat`** (ранее `train_kamikaze_rgb_yolo.bat`) — обучение 5-классовой `YOLOv8` с добавлением аналоговых FPV-аугментаций (`src/detection/fpv_augment.py`).
- **`train_kamikaze_bc.bat`** — обучение `Behavior Cloning` по записанным вылетам камикадзе.

---

## Подтверждённая физика игры и логика управления Acro

В игре **FPV Kamikaze Drone** подтверждены следующие особенности (по реальным записям и эмпирической проверке на 40 вылетах):

1. **Сигнатура камеры:**
   - **Камикадзе FPV** — всегда кадр `4:3` внутри `16:9` с чёрными полосами по краям (`960×540` → активная область `800×540` по `x ∈ [80..880)`).
   - **Разведчик** (тепловизор и дневной RGB) — полный кадр `16:9`.
   - Фильтр `is_kamikaze_fpv_frame` в `src/detection/kamikaze_dataset.py` активирует пайплайн камикадзе строго при наличии `4:3` рамок и цветного центра.
2. **Полётная модель (только Acro):**
   - В игре доступен только режим **Acro** (автовыравнивания углов нет).
   - **`W`** — газ; при отпускании `W` дрон сразу падает. Для компенсации аппаратного `keyUp('w')` при снятии пальца пользователя после `F6` в `KeyboardMouseBackend` добавлен параметр `key_reassert_interval_s = 0.15` (активен в `--kamikaze-rgb`).
   - **Полярность мыши и рыскания:** мышь вверх (`dy < 0`, `forward > 0`) задирает нос вверх; мышь вниз (`dy > 0`, `forward < 0`) опускает нос вниз; `D` крутит нос вправо, `A` — влево.
3. **Защита от свала в левую спираль (`KamikazeHomingController.compute_acro_action`):**
   - **Крылья ровно (`right = 0.0`):** крен мышью `dx` в терминальном наведении отключён, так как в Acro он оставляет крылья заваленными набок даже при `dx = 0`.
   - **Чистое рыскание (`A`/`D`):** ШИМ-импульсы (`period = 0.16 с`, амплитуда `±0.80`) + тормоз при быстром сближении к центру (`ex * dex < -0.25`).
   - **Ограниченный тангаж (`forward`):** мёртвая зона `0.07`, тормоз по скорости сближения и накопленный бюджет тангажа (`_acro_pitch_accum` в пределах `±0.60`), без сглаживания мыши (`smoothing_alpha = 1.0`).
   - **Захват цели по перекрестию (`center_priority=True`):** при нажатии `F6` захватывается ближайшая к крестику цель (конус `radial <= 0.55`, удержание цели `140 px`), без перепрыгивания на лодки у края кадра; при переключении `F6` работает дублированный перехват (`pynput` + Win32 `GetAsyncKeyState`).

---

## Ключевые CLI-скрипты и структура проекта

- [run_recon_kamikaze.py](run_recon_kamikaze.py) — единый боевой/тестовый раннер (`--mode image | recon | kamikaze`, `--kamikaze-rgb`, `--engage-key f6`, `--hud-topmost`, `--hud-size`, турель, BC + Acro homing).
- [prepare_kamikaze_dataset.py](prepare_kamikaze_dataset.py) — экспорт BC-датасета (`4:3`) и отбор терминальных кадров для YOLO (`src/detection/kamikaze_dataset.py`).
- [capture_rgb_batch.py](capture_rgb_batch.py) — пассивный сбор цветных RGB-скриншотов без тепловизора.
- [label_kamikaze_yolo.py](label_kamikaze_yolo.py) — локальный разметчик боксов YOLO ([src/detection/yolo_labeler.py](src/detection/yolo_labeler.py)).
- [coach_recorder.py](coach_recorder.py) — запись сессий тренера для Разведчика и Камикадзе ([src/detection/coach_capture.py](src/detection/coach_capture.py)).
- Основные пакеты в `src/`:
  - `src/detection/` — тепловизорный детектор, сектора часов, конвертер датасета камикадзе, локальный разметчик, аналоговая FPV-аугментация, тренер `TargetDetector`.
  - `src/control/` — `KamikazeHomingController` (стандартный и Acro-режимы), `SmartReconController` (турель и этажи).
  - `src/game_controller.py` — `GameController`, `KeyboardMouseBackend` (с `key_reassert_interval_s`), `VirtualGamepadBackend`, `DryRunBackend`.
  - `src/screen_capture.py`, `src/navigation/`, `src/swarm/`, `src/utils/`.
- Базовый слой **Этапа 1** (`calibrate_stage1.py`, `collect_screenshots.py`, `record_flight.py`, `build_map_from_demos.py`, `train_bc.py`, `train_navigation.py`, ViGEmBus `gamepad`, `configs/maps/coastal_village.yaml`, `tensorboard --logdir data/logs/navigation`) полностью сохранён и совместим.

---

## Тесты и безопасность

Запуск ключевых модульных тестов (тепловизор, наведение, Acro RGB, локальный разметчик, контроллер):

```powershell
D:\venvs\drone_ai\Scripts\python.exe -m pytest tests/test_kamikaze_labeler.py tests/test_kamikaze_pipeline.py tests/test_thermal_and_homing.py tests/test_game_controller.py -q
```

Полный прогон всех тестов проекта (`tests/`):

```powershell
D:\venvs\drone_ai\Scripts\python.exe -m pytest tests -q
```

**Правила безопасности:**
- **F12** в любой момент немедленно сбрасывает оси/клавиши в нейтраль (`emergency_stopped = True`).
- **Q** / **Esc** или закрытие окна HUD корректно останавливают цикл и отпускают все кнопки.
- Все `.bat`-лаунчеры используют только чистый **ASCII + Windows CRLF** и никогда не запускают обучение при старте боевого/сухого режима.
