# Детальный план реализации проекта ИИ-управления роем дронов

## 📅 Общая временная шкала: 8-10 недель

---

## 🎯 Этап 1: Базовая навигация (1-2 недели)

### Цель
Научить дрон "Принцесса" автономно летать по картам FPV Kamikaze Drone, избегая препятствий и выполняя базовые маршруты.

### Неделя 1: Настройка окружения и захват данных

#### День 1-2: Подготовка Python-окружения
```bash
# Создание виртуального окружения
conda create -n drone-ai python=3.11 -y
conda activate drone-ai

# Установка основных библиотек
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
pip install stable-baselines3[extra]
pip install gymnasium
pip install mss pillow opencv-python numpy
pip install pydirectinput pyautogui keyboard
pip install tensorboard matplotlib
```

**Задачи:**
- ✅ Создать структуру проекта
- ✅ Настроить Git-репозиторий
- ✅ Проверить работу CUDA на GTX 1650
- ✅ Создать requirements.txt

**Файлы для создания:**
```
drone_ai/
├── src/
│   ├── __init__.py
│   ├── screen_capture.py
│   ├── game_controller.py
│   ├── navigation/
│   │   ├── __init__.py
│   │   ├── ppo_agent.py
│   │   └── environment.py
│   ├── detection/
│   │   └── __init__.py
│   ├── coordination/
│   │   └── __init__.py
│   └── utils/
│       ├── __init__.py
│       └── config.py
├── tests/
├── data/
│   ├── screenshots/
│   ├── models/
│   └── logs/
├── notebooks/
├── requirements.txt
└── README.md
```

#### День 3-4: Реализация захвата экрана

**Файл:** [`screen_capture.py`](src/screen_capture.py:1)

```python
import mss
import numpy as np
import cv2
from typing import Tuple, Optional

class ScreenCapture:
    """Захват экрана игры в реальном времени"""
    
    def __init__(self, monitor_index: int = 1, 
                 target_size: Tuple[int, int] = (640, 480)):
        self.sct = mss.mss()
        self.monitor = self.sct.monitors[monitor_index]
        self.target_size = target_size
        
    def capture(self) -> np.ndarray:
        """Захватить один кадр и преобразовать в RGB массив"""
        screenshot = self.sct.grab(self.monitor)
        frame = np.array(screenshot)
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2RGB)
        frame = cv2.resize(frame, self.target_size)
        return frame
    
    def capture_region(self, x: int, y: int, 
                      width: int, height: int) -> np.ndarray:
        """Захватить определённую область экрана"""
        region = {
            "top": self.monitor["top"] + y,
            "left": self.monitor["left"] + x,
            "width": width,
            "height": height
        }
        screenshot = self.sct.grab(region)
        return np.array(screenshot)
```

**Задачи:**
- ✅ Определить координаты окна игры
- ✅ Реализовать захват на 30+ FPS
- ✅ Добавить предобработку изображений
- ✅ Протестировать на разных разрешениях

#### День 5-7: Эмуляция управления

**Файл:** [`game_controller.py`](src/game_controller.py:1)

```python
import pydirectinput
import time
from typing import Dict
from enum import Enum

class DroneAction(Enum):
    """Возможные действия дрона"""
    FORWARD = 'w'
    BACKWARD = 's'
    LEFT = 'a'
    RIGHT = 'd'
    UP = 'space'
    DOWN = 'ctrl'
    YAW_LEFT = 'q'
    YAW_RIGHT = 'e'
    THERMAL_VISION = 't'
    SWITCH_DRONE = 'tab'

class GameController:
    """Управление дроном через эмуляцию клавиатуры"""
    
    def __init__(self, key_hold_time: float = 0.05):
        self.key_hold_time = key_hold_time
        pydirectinput.PAUSE = 0.01  # Минимальная задержка
        
    def execute_action(self, action: DroneAction, 
                      duration: float = None):
        """Выполнить действие дрона"""
        if duration is None:
            duration = self.key_hold_time
            
        pydirectinput.keyDown(action.value)
        time.sleep(duration)
        pydirectinput.keyUp(action.value)
        
    def move(self, forward: float, right: float, 
            up: float, yaw: float):
        """
        Комплексное движение дрона
        Все значения от -1.0 до 1.0
        """
        actions = []
        
        if forward > 0.1:
            actions.append((DroneAction.FORWARD, forward * 0.1))
        elif forward < -0.1:
            actions.append((DroneAction.BACKWARD, abs(forward) * 0.1))
            
        if right > 0.1:
            actions.append((DroneAction.RIGHT, right * 0.1))
        elif right < -0.1:
            actions.append((DroneAction.LEFT, abs(right) * 0.1))
            
        if up > 0.1:
            actions.append((DroneAction.UP, up * 0.1))
        elif up < -0.1:
            actions.append((DroneAction.DOWN, abs(up) * 0.1))
            
        if yaw > 0.1:
            actions.append((DroneAction.YAW_RIGHT, yaw * 0.1))
        elif yaw < -0.1:
            actions.append((DroneAction.YAW_LEFT, abs(yaw) * 0.1))
        
        # Выполнить все действия параллельно
        for action, duration in actions:
            self.execute_action(action, duration)
```

**Задачи:**
- ✅ Проверить все клавиши управления в игре
- ✅ Реализовать плавное управление
- ✅ Добавить безопасные паузы
- ✅ Протестировать задержки ввода

### Неделя 2: Обучение с подкреплением (PPO)

#### День 8-10: Создание игрового окружения

**Файл:** [`navigation/environment.py`](src/navigation/environment.py:1)

```python
import gymnasium as gym
from gymnasium import spaces
import numpy as np
from typing import Tuple, Dict, Any
from ..screen_capture import ScreenCapture
from ..game_controller import GameController

class DroneNavigationEnv(gym.Env):
    """Gym-окружение для обучения навигации дрона"""
    
    metadata = {'render_modes': ['human']}
    
    def __init__(self, render_mode: str = None):
        super().__init__()
        
        # Инициализация захвата и управления
        self.screen_capture = ScreenCapture(target_size=(84, 84))
        self.controller = GameController()
        
        # Пространство наблюдений: RGB кадр 84x84x3
        self.observation_space = spaces.Box(
            low=0, high=255,
            shape=(84, 84, 3),
            dtype=np.uint8
        )
        
        # Пространство действий: [forward, right, up, yaw]
        self.action_space = spaces.Box(
            low=-1.0, high=1.0,
            shape=(4,),
            dtype=np.float32
        )
        
        self.render_mode = render_mode
        self.episode_step = 0
        self.max_steps = 1000
        
    def reset(self, seed: int = None, options: Dict = None) -> Tuple[np.ndarray, Dict]:
        """Сброс окружения в начальное состояние"""
        super().reset(seed=seed)
        
        # Перезапуск миссии (ESC -> выбор карты)
        # TODO: автоматизировать перезапуск
        
        self.episode_step = 0
        observation = self.screen_capture.capture()
        info = {}
        
        return observation, info
    
    def step(self, action: np.ndarray) -> Tuple[np.ndarray, float, bool, bool, Dict]:
        """Выполнить действие и получить результат"""
        # Выполнить действие
        forward, right, up, yaw = action
        self.controller.move(forward, right, up, yaw)
        
        # Получить новое наблюдение
        observation = self.screen_capture.capture()
        
        # Вычислить награду
        reward = self._calculate_reward(observation)
        
        # Проверить условия завершения
        self.episode_step += 1
        terminated = self._check_crash(observation)
        truncated = self.episode_step >= self.max_steps
        
        info = {
            'episode_step': self.episode_step,
            'crashed': terminated
        }
        
        return observation, reward, terminated, truncated, info
    
    def _calculate_reward(self, observation: np.ndarray) -> float:
        """
        Функция награды:
        - Штраф за столкновения (красные области)
        - Награда за движение вперёд
        - Штраф за время (стимул быстрее выполнять задачу)
        """
        reward = 0.0
        
        # Базовая награда за выживание
        reward += 0.1
        
        # Штраф за красные пиксели (повреждения)
        red_pixels = np.sum(observation[:, :, 0] > 200)
        if red_pixels > 100:
            reward -= 5.0
            
        # Штраф за время
        reward -= 0.01
        
        return reward
    
    def _check_crash(self, observation: np.ndarray) -> bool:
        """Проверка столкновения по визуальным признакам"""
        # Простая эвристика: много красного = крах
        red_ratio = np.sum(observation[:, :, 0] > 200) / observation.size
        return red_ratio > 0.3
```

**Задачи:**
- ✅ Реализовать пространство наблюдений
- ✅ Реализовать пространство действий
- ✅ Создать функцию награды
- ✅ Добавить детекцию столкновений

#### День 11-14: Обучение PPO-агента

**Файл:** [`navigation/ppo_agent.py`](src/navigation/ppo_agent.py:1)

```python
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv, VecFrameStack
from stable_baselines3.common.callbacks import CheckpointCallback, EvalCallback
from .environment import DroneNavigationEnv
import torch

class NavigationTrainer:
    """Тренер для обучения навигации дрона"""
    
    def __init__(self, model_save_path: str = './data/models/navigation'):
        self.model_save_path = model_save_path
        
        # Создать окружение
        env = DroneNavigationEnv()
        self.env = DummyVecEnv([lambda: env])
        self.env = VecFrameStack(self.env, n_stack=4)  # Stack 4 кадра
        
        # Создать модель PPO
        self.model = PPO(
            "CnnPolicy",
            self.env,
            learning_rate=3e-4,
            n_steps=2048,
            batch_size=64,
            n_epochs=10,
            gamma=0.99,
            gae_lambda=0.95,
            clip_range=0.2,
            ent_coef=0.01,
            verbose=1,
            tensorboard_log="./data/logs/navigation",
            device='cuda' if torch.cuda.is_available() else 'cpu'
        )
        
    def train(self, total_timesteps: int = 100000):
        """Обучить агента"""
        # Колбэки для сохранения
        checkpoint_callback = CheckpointCallback(
            save_freq=10000,
            save_path=self.model_save_path,
            name_prefix='ppo_drone'
        )
        
        # Обучение
        self.model.learn(
            total_timesteps=total_timesteps,
            callback=checkpoint_callback
        )
        
        # Сохранить финальную модель
        self.model.save(f"{self.model_save_path}/final_model")
        
    def load(self, model_path: str):
        """Загрузить обученную модель"""
        self.model = PPO.load(model_path, env=self.env)
        
    def evaluate(self, n_episodes: int = 10):
        """Оценить производительность агента"""
        total_rewards = []
        
        for episode in range(n_episodes):
            obs = self.env.reset()
            episode_reward = 0
            done = False
            
            while not done:
                action, _ = self.model.predict(obs, deterministic=True)
                obs, reward, done, info = self.env.step(action)
                episode_reward += reward
                
            total_rewards.append(episode_reward)
            print(f"Episode {episode + 1}: {episode_reward}")
            
        avg_reward = sum(total_rewards) / len(total_rewards)
        print(f"Average reward over {n_episodes} episodes: {avg_reward}")
```

**Задачи:**
- ✅ Настроить гиперпараметры PPO
- ✅ Реализовать колбэки для сохранения
- ✅ Добавить TensorBoard логирование
- ✅ Запустить обучение на 100k шагов

**Скрипт запуска обучения:**

```python
# train_navigation.py
from src.navigation.ppo_agent import NavigationTrainer

if __name__ == '__main__':
    trainer = NavigationTrainer()
    trainer.train(total_timesteps=100000)
```

### Метрики успеха этапа 1:
- ✅ Дрон может пролететь 500+ метров без столкновений
- ✅ Средняя награда за эпизод > 50
- ✅ FPS системы > 20
- ✅ Время реакции < 100ms

---

## 🔍 Этап 2: Детекция целей (1 неделя)

### Цель
Научить систему обнаруживать и классифицировать цели на экране: солдаты, техника, РЭБ, ПВО.

### День 15-16: Сбор датасета

**Задачи:**
- ✅ Запустить игру в режиме разведки
- ✅ Записать 500+ скриншотов с целями
- ✅ Вручную разметить солдат (используя LabelImg или CVAT)
- ✅ Создать классы: `soldier`, `vehicle`, `reb`, `air_defense`

**Файл:** [`data/dataset_collector.py`](data/dataset_collector.py:1)

```python
import cv2
import os
import time
from src.screen_capture import ScreenCapture
import keyboard

class DatasetCollector:
    """Сбор датасета для обучения детектора"""
    
    def __init__(self, save_dir: str = './data/screenshots'):
        self.capture = ScreenCapture()
        self.save_dir = save_dir
        os.makedirs(save_dir, exist_ok=True)
        self.counter = 0
        
    def collect(self):
        """Собирать скриншоты по нажатию F9"""
        print("Запущен сборщик датасета. Нажмите F9 для захвата, ESC для выхода")
        
        while True:
            if keyboard.is_pressed('f9'):
                frame = self.capture.capture()
                filename = f"{self.save_dir}/screenshot_{self.counter:05d}.jpg"
                cv2.imwrite(filename, cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
                print(f"Сохранён: {filename}")
                self.counter += 1
                time.sleep(0.5)  # Антидребезг
                
            if keyboard.is_pressed('esc'):
                break
                
        print(f"Собрано {self.counter} скриншотов")

if __name__ == '__main__':
    collector = DatasetCollector()
    collector.collect()
```

**Структура датасета:**
```
data/
└── yolo_dataset/
    ├── images/
    │   ├── train/
    │   └── val/
    ├── labels/
    │   ├── train/
    │   └── val/
    └── dataset.yaml
```

**dataset.yaml:**
```yaml
train: ./data/yolo_dataset/images/train
val: ./data/yolo_dataset/images/val

nc: 4
names: ['soldier', 'vehicle', 'reb', 'air_defense']
```

### День 17-19: Обучение YOLO v8

**Файл:** [`detection/yolo_trainer.py`](src/detection/yolo_trainer.py:1)

```python
from ultralytics import YOLO
import torch

class TargetDetector:
    """Детектор целей на основе YOLO v8"""
    
    def __init__(self, model_path: str = None):
        if model_path:
            self.model = YOLO(model_path)
        else:
            # Используем предобученную модель
            self.model = YOLO('yolov8x.pt')
            
    def train(self, data_yaml: str = './data/yolo_dataset/dataset.yaml',
              epochs: int = 100, imgsz: int = 640):
        """Обучить модель на кастомном датасете"""
        results = self.model.train(
            data=data_yaml,
            epochs=epochs,
            imgsz=imgsz,
            batch=16,
            device=0 if torch.cuda.is_available() else 'cpu',
            project='./data/models/yolo',
            name='target_detection',
            patience=20,
            save=True,
            plots=True
        )
        return results
    
    def detect(self, image, conf_threshold: float = 0.5):
        """Детекция целей на изображении"""
        results = self.model.predict(
            image,
            conf=conf_threshold,
            device=0 if torch.cuda.is_available() else 'cpu'
        )
        
        detections = []
        for result in results:
            boxes = result.boxes
            for box in boxes:
                x1, y1, x2, y2 = box.xyxy[0].cpu().numpy()
                conf = float(box.conf[0])
                cls = int(box.cls[0])
                
                detections.append({
                    'bbox': (x1, y1, x2, y2),
                    'confidence': conf,
                    'class': cls,
                    'class_name': self.model.names[cls]
                })
                
        return detections
    
    def validate(self):
        """Валидация модели"""
        metrics = self.model.val()
        return metrics
```

**Скрипт обучения:**

```python
# train_detector.py
from src.detection.yolo_trainer import TargetDetector

if __name__ == '__main__':
    detector = TargetDetector()
    detector.train(epochs=100)
    
    # Валидация
    metrics = detector.validate()
    print(f"mAP50: {metrics.box.map50}")
    print(f"mAP50-95: {metrics.box.map}")
```

### День 20-21: Интеграция детектора

**Файл:** [`detection/target_tracker.py`](src/detection/target_tracker.py:1)

```python
import numpy as np
from typing import List, Dict
from collections import defaultdict
import time

class Target:
    """Представление обнаруженной цели"""
    def __init__(self, id: int, class_name: str, bbox: tuple, 
                 confidence: float, timestamp: float):
        self.id = id
        self.class_name = class_name
        self.bbox = bbox  # (x1, y1, x2, y2)
        self.confidence = confidence
        self.timestamp = timestamp
        self.last_seen = timestamp
        self.positions = [self._get_center(bbox)]
        
    def _get_center(self, bbox):
        x1, y1, x2, y2 = bbox
        return ((x1 + x2) / 2, (y1 + y2) / 2)
    
    def update(self, bbox: tuple, confidence: float, timestamp: float):
        """Обновить позицию цели"""
        self.bbox = bbox
        self.confidence = confidence
        self.last_seen = timestamp
        self.positions.append(self._get_center(bbox))
        
    def get_velocity(self):
        """Оценить скорость движения цели"""
        if len(self.positions) < 2:
            return (0, 0)
        last = self.positions[-1]
        prev = self.positions[-2]
        return (last[0] - prev[0], last[1] - prev[1])

class TargetTracker:
    """Отслеживание целей между кадрами"""
    
    def __init__(self, max_distance: float = 50.0, 
                 max_age: float = 2.0):
        self.targets: Dict[int, Target] = {}
        self.next_id = 0
        self.max_distance = max_distance
        self.max_age = max_age
        
    def update(self, detections: List[Dict]) -> List[Target]:
        """Обновить трекер новыми детекциями"""
        current_time = time.time()
        
        # Удалить устаревшие цели
        self._remove_old_targets(current_time)
        
        # Сопоставить детекции с существующими целями
        unmatched_detections = []
        
        for detection in detections:
            bbox = detection['bbox']
            center = self._get_center(bbox)
            
            # Найти ближайшую существующую цель
            matched_id = self._find_closest_target(center)
            
            if matched_id is not None:
                # Обновить существующую цель
                self.targets[matched_id].update(
                    bbox,
                    detection['confidence'],
                    current_time
                )
            else:
                # Создать новую цель
                unmatched_detections.append(detection)
                
        # Добавить новые цели
        for detection in unmatched_detections:
            target = Target(
                self.next_id,
                detection['class_name'],
                detection['bbox'],
                detection['confidence'],
                current_time
            )
            self.targets[self.next_id] = target
            self.next_id += 1
            
        return list(self.targets.values())
    
    def _get_center(self, bbox):
        x1, y1, x2, y2 = bbox
        return ((x1 + x2) / 2, (y1 + y2) / 2)
    
    def _find_closest_target(self, center):
        """Найти ближайшую цель к данной точке"""
        min_distance = float('inf')
        closest_id = None
        
        for target_id, target in self.targets.items():
            target_center = target.positions[-1]
            distance = np.sqrt(
                (center[0] - target_center[0])**2 +
                (center[1] - target_center[1])**2
            )
            
            if distance < min_distance and distance < self.max_distance:
                min_distance = distance
                closest_id = target_id
                
        return closest_id
    
    def _remove_old_targets(self, current_time):
        """Удалить цели, которые давно не обновлялись"""
        to_remove = []
        for target_id, target in self.targets.items():
            if current_time - target.last_seen > self.max_age:
                to_remove.append(target_id)
                
        for target_id in to_remove:
            del self.targets[target_id]
    
    def get_active_targets(self) -> List[Target]:
        """Получить список активных целей"""
        return list(self.targets.values())
```

### Метрики успеха этапа 2:
- ✅ mAP50 > 0.7 на валидационном наборе
- ✅ FPS детекции > 15
- ✅ Precision > 0.8 для класса 'soldier'
- ✅ Устойчивое отслеживание целей между кадрами

---

## 🧠 Этап 3: Тактическое планирование (2 недели)

### Цель
Реализовать систему построения карты целей, приоритизации и планирования маршрутов.

### Неделя 3: Построение карты целей

#### День 22-24: Глобальная карта

**Файл:** [`coordination/target_map.py`](src/coordination/target_map.py:1)

```python
import numpy as np
from typing import List, Dict, Tuple
from dataclasses import dataclass
import time

@dataclass
class MapTarget:
    """Цель на глобальной карте"""
    id: int
    position: Tuple[float, float, float]  # x, y, z в мировых координатах
    type: str  # soldier, vehicle, reb, air_defense
    threat_level: float  # 0-10
    priority: float  # 0-10
    status: str  # 'active', 'assigned', 'destroyed'
    assigned_drone: int = None
    last_update: float = 0.0
    
class GlobalTargetMap:
    """Глобальная карта всех обнаруженных целей"""
    
    def __init__(self):
        self.targets: Dict[int, MapTarget] = {}
        self.next_id = 0
        self.threat_scores = {
            'reb': 10,
            'air_defense': 10,
            'vehicle': 6,
            'soldier': 4
        }
        
    def add_target(self, position: Tuple[float, float, float],
                   target_type: str) -> int:
        """Добавить новую цель на карту"""
        target_id = self.next_id
        self.next_id += 1
        
        threat = self.threat_scores.get(target_type, 1)
        
        target = MapTarget(
            id=target_id,
            position=position,
            type=target_type,
            threat_level=threat,
            priority=self._calculate_priority(threat, position),
            status='active',
            last_update=time.time()
        )
        
        self.targets[target_id] = target
        return target_id
    
    def update_target(self, target_id: int, 
                     position: Tuple[float, float, float] = None,
                     status: str = None):
        """Обновить информацию о цели"""
        if target_id not in self.targets:
            return
            
        target = self.targets[target_id]
        
        if position:
            target.position = position
        if status:
            target.status = status
            
        target.last_update = time.time()
        
        # Пересчитать приоритет
        target.priority = self._calculate_priority(
            target.threat_level,
            target.position
        )
    
    def _calculate_priority(self, threat: float, 
                           position: Tuple[float, float, float]) -> float:
        """
        Расчёт приоритета цели
        P = T * 0.6 + D * 0.3 - Dist * 0.1
        
        T = Threat level (уровень угрозы)
        D = Damage potential (потенциал урона)
        Dist = Distance (расстояние до базы)
        """
        # Примерный расчёт расстояния от базы (0, 0, 0)
        distance = np.sqrt(sum(p**2 for p in position))
        
        # Нормализация расстояния (предполагаем макс 1000 метров)
        norm_distance = min(distance / 1000.0, 1.0)
        
        priority = (
            threat * 0.6 +
            threat * 0.3 -  # Урон пропорционален угрозе
            norm_distance * 0.1
        )
        
        return max(0, min(10, priority))
    
    def get_high_priority_targets(self, min_priority: float = 7.0) -> List[MapTarget]:
        """Получить цели с высоким приоритетом"""
        return [
            target for target in self.targets.values()
            if target.priority >= min_priority and target.status == 'active'
        ]
    
    def get_unassigned_targets(self) -> List[MapTarget]:
        """Получить неназначенные цели"""
        return [
            target for target in self.targets.values()
            if target.status == 'active' and target.assigned_drone is None
        ]
    
    def assign_target(self, target_id: int, drone_id: int):
        """Назначить цель дрону"""
        if target_id in self.targets:
            self.targets[target_id].assigned_drone = drone_id
            self.targets[target_id].status = 'assigned'
    
    def mark_destroyed(self, target_id: int):
        """Отметить цель как уничтоженную"""
        if target_id in self.targets:
            self.targets[target_id].status = 'destroyed'
```

#### День 25-26: Планирование маршрутов

**Файл:** [`coordination/path_planner.py`](src/coordination/path_planner.py:1)

```python
import numpy as np
from typing import List, Tuple
import heapq

class AStarPlanner:
    """Планировщик маршрутов A*"""
    
    def __init__(self, grid_size: Tuple[int, int] = (100, 100),
                 obstacle_map: np.ndarray = None):
        self.grid_size = grid_size
        self.obstacle_map = obstacle_map
        
        if obstacle_map is None:
            self.obstacle_map = np.zeros(grid_size, dtype=bool)
    
    def plan(self, start: Tuple[int, int], 
            goal: Tuple[int, int]) -> List[Tuple[int, int]]:
        """
        Планирование кратчайшего пути от start до goal
        Возвращает список координат (x, y)
        """
        # Проверка валидности
        if not self._is_valid(start) or not self._is_valid(goal):
            return []
        
        # A* алгоритм
        open_set = []
        heapq.heappush(open_set, (0, start))
        
        came_from = {}
        g_score = {start: 0}
        f_score = {start: self._heuristic(start, goal)}
        
        while open_set:
            current = heapq.heappop(open_set)[1]
            
            if current == goal:
                return self._reconstruct_path(came_from, current)
            
            for neighbor in self._get_neighbors(current):
                tentative_g = g_score[current] + 1
                
                if neighbor not in g_score or tentative_g < g_score[neighbor]:
                    came_from[neighbor] = current
                    g_score[neighbor] = tentative_g
                    f_score[neighbor] = tentative_g + self._heuristic(neighbor, goal)
                    heapq.heappush(open_set, (f_score[neighbor], neighbor))
        
        return []  # Путь не найден
    
    def _is_valid(self, pos: Tuple[int, int]) -> bool:
        """Проверка валидности позиции"""
        x, y = pos
        if x < 0 or x >= self.grid_size[0]:
            return False
        if y < 0 or y >= self.grid_size[1]:
            return False
        return not self.obstacle_map[x, y]
    
    def _get_neighbors(self, pos: Tuple[int, int]) -> List[Tuple[int, int]]:
        """Получить соседей (8-связность)"""
        x, y = pos
        neighbors = []
        
        for dx in [-1, 0, 1]:
            for dy in [-1, 0, 1]:
                if dx == 0 and dy == 0:
                    continue
                    
                nx, ny = x + dx, y + dy
                if self._is_valid((nx, ny)):
                    neighbors.append((nx, ny))
                    
        return neighbors
    
    def _heuristic(self, pos: Tuple[int, int], 
                  goal: Tuple[int, int]) -> float:
        """Эвристика (евклидово расстояние)"""
        return np.sqrt((pos[0] - goal[0])**2 + (pos[1] - goal[1])**2)
    
    def _reconstruct_path(self, came_from: dict, 
                         current: Tuple[int, int]) -> List[Tuple[int, int]]:
        """Восстановить путь"""
        path = [current]
        while current in came_from:
            current = came_from[current]
            path.append(current)
        return path[::-1]
```

### Неделя 4: Интеграция разведчика

#### День 27-30: Полная интеграция "Принцессы"

**Файл:** [`coordination/princess_drone.py`](src/coordination/princess_drone.py:1)

```python
from ..navigation.ppo_agent import NavigationTrainer
from ..detection.yolo_trainer import TargetDetector
from ..detection.target_tracker import TargetTracker
from .target_map import GlobalTargetMap
from .path_planner import AStarPlanner
from ..screen_capture import ScreenCapture
from ..game_controller import GameController
import time

class PrincessDrone:
    """
    Дрон "Принцесса" - главный разведывательный и координирующий дрон
    """
    
    def __init__(self):
        # Навигация
        self.navigator = NavigationTrainer()
        self.navigator.load('./data/models/navigation/final_model')
        
        # Детекция
        self.detector = TargetDetector('./data/models/yolo/target_detection/weights/best.pt')
        self.tracker = TargetTracker()
        
        # Координация
        self.target_map = GlobalTargetMap()
        self.path_planner = AStarPlanner()
        
        # Управление
        self.screen_capture = ScreenCapture()
        self.controller = GameController()
        
        # Состояние
        self.mode = 'reconnaissance'  # reconnaissance, monitoring
        self.current_patrol_point = 0
        self.patrol_points = self._generate_patrol_points()
        
    def _generate_patrol_points(self):
        """Сгенерировать точки патрулирования карты"""
        # Предопределённые точки для полного покрытия карты
        return [
            (10, 10), (10, 50), (10, 90),
            (50, 10), (50, 50), (50, 90),
            (90, 10), (90, 50), (90, 90)
        ]
    
    def run_reconnaissance(self):
        """Запустить режим разведки"""
        print("Дрон 'Принцесса' начинает разведку...")
        
        while True:
            # Захват кадра
            frame = self.screen_capture.capture()
            
            # Детекция целей
            detections = self.detector.detect(frame, conf_threshold=0.6)
            
            # Обновить трекер
            targets = self.tracker.update(detections)
            
            # Добавить новые цели на карту
            for target in targets:
                # Конвертировать экранные координаты в мировые
                world_pos = self._screen_to_world(target.positions[-1])
                
                # Проверить, есть ли уже такая цель
                existing = self._find_existing_target(world_pos)
                
                if existing is None:
                    self.target_map.add_target(world_pos, target.class_name)
                else:
                    self.target_map.update_target(existing, position=world_pos)
            
            # Навигация к следующей точке патрулирования
            current_goal = self.patrol_points[self.current_patrol_point]
            
            # Выполнить шаг навигации
            action = self._navigate_to_point(current_goal)
            self.controller.move(*action)
            
            # Проверить достижение точки
            if self._reached_point(current_goal):
                self.current_patrol_point = (self.current_patrol_point + 1) % len(self.patrol_points)
                print(f"Достигнута точка {current_goal}, переход к следующей")
            
            # Вывести статистику
            active_targets = len(self.target_map.get_unassigned_targets())
            print(f"Обнаружено целей: {active_targets}")
            
            time.sleep(0.05)  # 20 FPS
    
    def _screen_to_world(self, screen_pos: Tuple[float, float]) -> Tuple[float, float, float]:
        """Конвертировать экранные координаты в мировые (приблизительно)"""
        # TODO: Реализовать точную конвертацию
        # Для прототипа используем простую нормализацию
        x, y = screen_pos
        return (x / 10, y / 10, 0)
    
    def _find_existing_target(self, position: Tuple[float, float, float]) -> int:
        """Найти существующую цель рядом с данной позицией"""
        threshold = 5.0  # метры
        
        for target_id, target in self.target_map.targets.items():
            distance = np.sqrt(sum((a - b)**2 for a, b in zip(position, target.position)))
            if distance < threshold:
                return target_id
        
        return None
    
    def _navigate_to_point(self, goal: Tuple[int, int]) -> np.ndarray:
        """Навигация к точке с использованием обученного агента"""
        # Получить действие от PPO-агента
        obs = self.screen_capture.capture()
        action, _ = self.navigator.model.predict(obs, deterministic=True)
        return action
    
    def _reached_point(self, goal: Tuple[int, int]) -> bool:
        """Проверить достижение целевой точки"""
        # TODO: Реализовать проверку позиции
        # Для прототипа используем таймер
        return False
    
    def get_target_report(self) -> dict:
        """Получить отчёт о целях для координатора"""
        return {
            'total_targets': len(self.target_map.targets),
            'active_targets': self.target_map.get_unassigned_targets(),
            'high_priority': self.target_map.get_high_priority_targets(),
            'destroyed': [t for t in self.target_map.targets.values() if t.status == 'destroyed']
        }
```

### Метрики успеха этапа 3:
- ✅ Полное покрытие карты за < 10 минут
- ✅ Обнаружение > 90% целей
- ✅ Точность конвертации координат < 5 метров
- ✅ Корректная приоритизация критических целей (РЭБ, ПВО)

---

## 🎯 Этап 4: Координация дронов (2 недели)

### Цель
Реализовать систему назначения задач боевым дронам через венгерский алгоритм.

### Неделя 5: Координатор

#### День 31-35: Реализация координатора

**Файл:** [`coordination/coordinator.py`](src/coordination/coordinator.py:1)

```python
import numpy as np
from scipy.optimize import linear_sum_assignment
from typing import List, Dict, Tuple
from dataclasses import dataclass
import time

@dataclass
class Drone:
    """Представление боевого дрона"""
    id: int
    type: str  # 'striker', 'kamikaze'
    position: Tuple[float, float, float]
    status: str  # 'idle', 'en_route', 'attacking', 'destroyed'
    assigned_target: int = None
    ammunition: List[str] = None
    speed: float = 20.0  # м/с
    
class DroneCoordinator:
    """Координатор для назначения целей дронам"""
    
    def __init__(self, target_map):
        self.target_map = target_map
        self.drones: Dict[int, Drone] = {}
        self.next_drone_id = 0
        
    def register_drone(self, drone_type: str, position: Tuple[float, float, float],
                      ammunition: List[str]) -> int:
        """Зарегистрировать новый дрон"""
        drone_id = self.next_drone_id
        self.next_drone_id += 1
        
        drone = Drone(
            id=drone_id,
            type=drone_type,
            position=position,
            status='idle',
            ammunition=ammunition
        )
        
        self.drones[drone_id] = drone
        print(f"Дрон {drone_id} ({drone_type}) зарегистрирован")
        return drone_id
    
    def assign_targets(self):
        """
        Назначить цели дронам используя венгерский алгоритм
        
        Матрица стоимости C[i][j] = стоимость назначения дрона i на цель j
        C(i→j) = d(i,j) / v_i + λ·T_j − μ·P_j
        
        d = расстояние
        v = скорость дрона
        T = угроза цели
        P = приоритет
        λ, μ = веса (подбираются экспериментально)
        """
        # Получить доступные дроны и цели
        available_drones = [
            d for d in self.drones.values() 
            if d.status == 'idle'
        ]
        
        unassigned_targets = self.target_map.get_unassigned_targets()
        
        if not available_drones or not unassigned_targets:
            return
        
        # Построить матрицу стоимости
        n_drones = len(available_drones)
        n_targets = len(unassigned_targets)
        
        # Если дронов больше чем целей, обрезать
        # Если целей больше, некоторые останутся неназначенными
        size = max(n_drones, n_targets)
        cost_matrix = np.full((size, size), 1e6)  # Большое число для пустых ячеек
        
        lambda_threat = 0.4
        mu_priority = 0.6
        
        for i, drone in enumerate(available_drones):
            for j, target in enumerate(unassigned_targets):
                # Расстояние
                distance = self._calculate_distance(drone.position, target.position)
                
                # Проверка совместимости вооружения
                if not self._is_weapon_suitable(drone, target):
                    continue  # Оставляем высокую стоимость
                
                # Расчёт стоимости
                time_to_reach = distance / drone.speed
                cost = (
                    time_to_reach +
                    lambda_threat * target.threat_level -
                    mu_priority * target.priority
                )
                
                cost_matrix[i, j] = cost
        
        # Применить венгерский алгоритм
        row_ind, col_ind = linear_sum_assignment(cost_matrix)
        
        # Назначить дроны на цели
        assignments = []
        for i, j in zip(row_ind, col_ind):
            if i < n_drones and j < n_targets:
                if cost_matrix[i, j] < 1e5:  # Валидное назначение
                    drone = available_drones[i]
                    target = unassigned_targets[j]
                    
                    # Назначить
                    drone.assigned_target = target.id
                    drone.status = 'en_route'
                    self.target_map.assign_target(target.id, drone.id)
                    
                    assignments.append((drone.id, target.id))
                    print(f"Дрон {drone.id} назначен на цель {target.id} ({target.type})")
        
        return assignments
    
    def _calculate_distance(self, pos1: Tuple[float, float, float],
                           pos2: Tuple[float, float, float]) -> float:
        """Евклидово расстояние"""
        return np.sqrt(sum((a - b)**2 for a, b in zip(pos1, pos2)))
    
    def _is_weapon_suitable(self, drone: Drone, target) -> bool:
        """Проверить подходит ли вооружение дрона для цели"""
        # Striker эффективен против солдат и лёгкой техники
        if drone.type == 'striker':
            return target.type in ['soldier', 'vehicle']
        
        # Kamikaze эффективен против тяжёлой техники и укреплений
        if drone.type == 'kamikaze':
            return target.type in ['vehicle', 'reb', 'air_defense']
        
        return True
    
    def update_drone_status(self, drone_id: int, status: str,
                           position: Tuple[float, float, float] = None):
        """Обновить статус дрона"""
        if drone_id not in self.drones:
            return
        
        drone = self.drones[drone_id]
        drone.status = status
        
        if position:
            drone.position = position
        
        # Если дрон уничтожил цель
        if status == 'idle' and drone.assigned_target:
            self.target_map.mark_destroyed(drone.assigned_target)
            drone.assigned_target = None
    
    def get_statistics(self) -> dict:
        """Получить статистику координатора"""
        return {
            'total_drones': len(self.drones),
            'idle_drones': sum(1 for d in self.drones.values() if d.status == 'idle'),
            'active_drones': sum(1 for d in self.drones.values() if d.status != 'idle'),
            'destroyed_drones': sum(1 for d in self.drones.values() if d.status == 'destroyed')
        }
```

#### День 36-37: Интеграция с "Принцессой"

**Файл:** [`main_system.py`](main_system.py:1)

```python
from src.coordination.princess_drone import PrincessDrone
from src.coordination.coordinator import DroneCoordinator
import threading
import time

class DroneSwarmSystem:
    """Главная система управления роем дронов"""
    
    def __init__(self):
        # Инициализация "Принцессы"
        self.princess = PrincessDrone()
        
        # Инициализация координатора
        self.coordinator = DroneCoordinator(self.princess.target_map)
        
        # Регистрация боевых дронов
        self._register_combat_drones()
        
        self.running = False
        
    def _register_combat_drones(self):
        """Зарегистрировать боевые дроны"""
        # 2 Striker дрона
        self.coordinator.register_drone(
            'striker',
            position=(0, 0, 50),
            ammunition=['VOG-17M', 'RGD-5']
        )
        self.coordinator.register_drone(
            'striker',
            position=(0, 0, 50),
            ammunition=['VOG-17M', 'RGD-5']
        )
        
        # 2 Kamikaze дрона
        self.coordinator.register_drone(
            'kamikaze',
            position=(0, 0, 50),
            ammunition=['PG-7VS', 'TBG-7B']
        )
        self.coordinator.register_drone(
            'kamikaze',
            position=(0, 0, 50),
            ammunition=['IEDW1']
        )
    
    def start(self):
        """Запустить систему"""
        self.running = True
        
        # Поток для "Принцессы" (разведка)
        princess_thread = threading.Thread(target=self._princess_loop)
        princess_thread.start()
        
        # Поток для координатора (назначение)
        coordinator_thread = threading.Thread(target=self._coordinator_loop)
        coordinator_thread.start()
        
        # Главный поток (мониторинг)
        self._monitoring_loop()
    
    def _princess_loop(self):
        """Основной цикл разведчика"""
        try:
            self.princess.run_reconnaissance()
        except KeyboardInterrupt:
            self.running = False
    
    def _coordinator_loop(self):
        """Основной цикл координатора"""
        while self.running:
            # Назначить цели каждые 2 секунды
            self.coordinator.assign_targets()
            time.sleep(2.0)
    
    def _monitoring_loop(self):
        """Цикл мониторинга системы"""
        while self.running:
            # Получить отчёты
            princess_report = self.princess.get_target_report()
            coord_stats = self.coordinator.get_statistics()
            
            # Вывести статус
            print("\n" + "="*50)
            print("СТАТУС СИСТЕМЫ")
            print("="*50)
            print(f"Целей обнаружено: {princess_report['total_targets']}")
            print(f"Активных целей: {len(princess_report['active_targets'])}")
            print(f"Высокий приоритет: {len(princess_report['high_priority'])}")
            print(f"Уничтожено: {len(princess_report['destroyed'])}")
            print("-"*50)
            print(f"Всего дронов: {coord_stats['total_drones']}")
            print(f"В ожидании: {coord_stats['idle_drones']}")
            print(f"В бою: {coord_stats['active_drones']}")
            print(f"Потеряно: {coord_stats['destroyed_drones']}")
            print("="*50)
            
            time.sleep(5.0)
    
    def stop(self):
        """Остановить систему"""
        self.running = False

if __name__ == '__main__':
    system = DroneSwarmSystem()
    
    try:
        system.start()
    except KeyboardInterrupt:
        print("\nОстановка системы...")
        system.stop()
```

### Метрики успеха этапа 4:
- ✅ Время назначения < 1 секунда
- ✅ Оптимальность назначений > 80%
- ✅ Отсутствие конфликтов (две цели на один дрон)
- ✅ Корректная приоритизация критических целей

---

## ⚔️ Этап 5: Боевые дроны (2-3 недели)

### Цель
Обучить Striker и Kamikaze дронов выполнять атаки на назначенные цели.

### Неделя 6-7: Striker дроны

#### День 38-42: Обучение сброса боеприпасов

**Файл:** [`combat/striker_env.py`](src/combat/striker_env.py:1)

```python
import gymnasium as gym
from gymnasium import spaces
import numpy as np

class StrikerEnv(gym.Env):
    """Окружение для обучения Striker дрона"""
    
    def __init__(self):
        super().__init__()
        
        # Наблюдения: изображение + позиция цели
        self.observation_space = spaces.Dict({
            'image': spaces.Box(low=0, high=255, shape=(84, 84, 3), dtype=np.uint8),
            'target_relative': spaces.Box(low=-1, high=1, shape=(3,), dtype=np.float32),
            'altitude': spaces.Box(low=0, high=1, shape=(1,), dtype=np.float32)
        })
        
        # Действия: [движение, высота, сброс]
        self.action_space = spaces.Dict({
            'movement': spaces.Box(low=-1, high=1, shape=(4,), dtype=np.float32),
            'drop': spaces.Discrete(2)  # 0 = не сбрасывать, 1 = сбросить
        })
        
    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        # Сброс в начальную позицию
        observation = self._get_observation()
        info = {}
        return observation, info
    
    def step(self, action):
        # Выполнить движение
        movement = action['movement']
        should_drop = action['drop']
        
        # TODO: Эмулировать движение и сброс
        
        observation = self._get_observation()
        reward = self._calculate_reward(should_drop)
        terminated = False
        truncated = False
        info = {}
        
        return observation, reward, terminated, truncated, info
    
    def _calculate_reward(self, dropped):
        """
        Награда за точный сброс:
        - Большая награда за попадание в цель
        - Штраф за сброс мимо цели
        - Награда за правильное позиционирование
        """
        reward = 0.0
        
        if dropped:
            # Проверить попадание
            hit = self._check_hit()
            if hit:
                reward += 100.0
            else:
                reward -= 10.0
        else:
            # Награда за приближение к оптимальной позиции
            reward += self._positioning_reward()
        
        return reward
    
    def _check_hit(self):
        # TODO: Детектировать попадание по визуальным эффектам
        return False
    
    def _positioning_reward(self):
        # Награда за правильное позиционирование
        return 0.1
    
    def _get_observation(self):
        # TODO: Получить наблюдение из игры
        return {
            'image': np.zeros((84, 84, 3), dtype=np.uint8),
            'target_relative': np.zeros(3, dtype=np.float32),
            'altitude': np.array([0.5], dtype=np.float32)
        }
```

**Обучение:**

```python
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv

# Создать окружение
env = DummyVecEnv([lambda: StrikerEnv()])

# Создать модель
model = PPO(
    "MultiInputPolicy",
    env,
    learning_rate=3e-4,
    n_steps=2048,
    batch_size=64,
    verbose=1,
    tensorboard_log="./data/logs/striker"
)

# Обучить
model.learn(total_timesteps=200000)
model.save("./data/models/striker/final_model")
```

#### День 43-44: Kamikaze дроны

**Файл:** [`combat/kamikaze_env.py`](src/combat/kamikaze_env.py:1)

```python
import gymnasium as gym
from gymnasium import spaces
import numpy as np

class KamikazeEnv(gym.Env):
    """Окружение для обучения Kamikaze дрона"""
    
    def __init__(self):
        super().__init__()
        
        # Наблюдения: изображение + расстояние до цели
        self.observation_space = spaces.Dict({
            'image': spaces.Box(low=0, high=255, shape=(84, 84, 3), dtype=np.uint8),
            'target_distance': spaces.Box(low=0, high=1, shape=(1,), dtype=np.float32),
            'target_bearing': spaces.Box(low=-1, high=1, shape=(2,), dtype=np.float32)
        })
        
        # Действия: направление полёта
        self.action_space = spaces.Box(low=-1, high=1, shape=(4,), dtype=np.float32)
        
    def step(self, action):
        # Выполнить действие
        # TODO: Управление дроном
        
        observation = self._get_observation()
        reward = self._calculate_reward()
        
        # Завершение при столкновении с целью
        terminated = self._check_impact()
        truncated = False
        info = {}
        
        return observation, reward, terminated, truncated, info
    
    def _calculate_reward(self):
        """
        Награда:
        - Очень большая награда за точное попадание в цель
        - Награда за приближение к цели
        - Штраф за столкновение с препятствиями
        """
        reward = 0.0
        
        # Проверить попадание
        if self._check_impact():
            hit_accuracy = self._calculate_hit_accuracy()
            reward += 200.0 * hit_accuracy
        else:
            # Награда за приближение
            distance_reward = self._distance_reward()
            reward += distance_reward
        
        return reward
    
    def _check_impact(self):
        # TODO: Детектировать столкновение
        return False
    
    def _calculate_hit_accuracy(self):
        # Точность попадания (0-1)
        return 0.0
    
    def _distance_reward(self):
        # Награда за уменьшение расстояния до цели
        return 0.1
    
    def _get_observation(self):
        return {
            'image': np.zeros((84, 84, 3), dtype=np.uint8),
            'target_distance': np.array([0.5], dtype=np.float32),
            'target_bearing': np.zeros(2, dtype=np.float32)
        }
```

### Неделя 8: Интеграция боевых дронов

#### День 45-51: Полная интеграция

**Файл:** [`combat/combat_drone.py`](src/combat/combat_drone.py:1)

```python
from stable_baselines3 import PPO
from ..game_controller import GameController
from ..screen_capture import ScreenCapture
import numpy as np

class CombatDrone:
    """Базовый класс для боевого дрона"""
    
    def __init__(self, drone_id: int, drone_type: str, model_path: str):
        self.id = drone_id
        self.type = drone_type
        self.model = PPO.load(model_path)
        self.controller = GameController()
        self.screen_capture = ScreenCapture()
        self.target = None
        
    def set_target(self, target):
        """Установить целевую цель"""
        self.target = target
        print(f"Дрон {self.id} получил цель: {target.id} ({target.type})")
    
    def execute_attack(self):
        """Выполнить атаку на цель"""
        if self.target is None:
            return False
        
        print(f"Дрон {self.id} атакует цель {self.target.id}")
        
        # Подлететь к цели
        while not self._reached_target():
            obs = self._get_observation()
            action, _ = self.model.predict(obs, deterministic=True)
            self._execute_action(action)
        
        # Выполнить атаку
        success = self._perform_attack()
        
        if success:
            print(f"Дрон {self.id} успешно уничтожил цель {self.target.id}")
        else:
            print(f"Дрон {self.id} промахнулся по цели {self.target.id}")
        
        return success
    
    def _reached_target(self):
        """Проверить достижение цели"""
        # TODO: Проверка расстояния до цели
        return False
    
    def _get_observation(self):
        """Получить наблюдение для модели"""
        frame = self.screen_capture.capture()
        # TODO: Добавить дополнительные данные
        return frame
    
    def _execute_action(self, action):
        """Выполнить действие"""
        # TODO: Конвертировать action в команды управления
        pass
    
    def _perform_attack(self):
        """Выполнить атаку (зависит от типа дрона)"""
        raise NotImplementedError

class StrikerDrone(CombatDrone):
    """Striker дрон с боеприпасами"""
    
    def __init__(self, drone_id: int):
        super().__init__(
            drone_id,
            'striker',
            './data/models/striker/final_model'
        )
        
    def _perform_attack(self):
        """Сбросить боеприпас"""
        # Нажать клавишу сброса
        self.controller.execute_action(DroneAction.DROP_AMMO)
        # TODO: Проверить попадание
        return True

class KamikazeDrone(CombatDrone):
    """Kamikaze дрон"""
    
    def __init__(self, drone_id: int):
        super().__init__(
            drone_id,
            'kamikaze',
            './data/models/kamikaze/final_model'
        )
        
    def _perform_attack(self):
        """Врезаться в цель"""
        # Kamikaze просто летит в цель на максимальной скорости
        # Атака завершается автоматически при столкновении
        return True
```

### Метрики успеха этапа 5:
- ✅ Точность попаданий Striker > 70%
- ✅ Точность попаданий Kamikaze > 85%
- ✅ Время выполнения атаки < 30 секунд
- ✅ Выживаемость дронов > 60%

---

## 🔄 Этап 6: Интеграция и тестирование (1 неделя)

### Цель
Объединить все модули, протестировать на всех картах, оптимизировать производительность.

### День 52-54: Финальная интеграция

**Обновление:** [`main_system.py`](main_system.py:1)

```python
from src.combat.combat_drone import StrikerDrone, KamikazeDrone
import threading

class DroneSwarmSystem:
    # ... предыдущий код ...
    
    def _register_combat_drones(self):
        """Зарегистрировать боевые дроны с реальными объектами"""
        # 2 Striker дрона
        striker1 = StrikerDrone(0)
        striker2 = StrikerDrone(1)
        
        self.combat_drones = {
            0: striker1,
            1: striker2
        }
        
        # Зарегистрировать в координаторе
        self.coordinator.register_drone(
            'striker',
            position=(0, 0, 50),
            ammunition=['VOG-17M', 'RGD-5']
        )
        self.coordinator.register_drone(
            'striker',
            position=(0, 0, 50),
            ammunition=['VOG-17M', 'RGD-5']
        )
        
        # 2 Kamikaze дрона
        kamikaze1 = KamikazeDrone(2)
        kamikaze2 = KamikazeDrone(3)
        
        self.combat_drones[2] = kamikaze1
        self.combat_drones[3] = kamikaze2
        
        self.coordinator.register_drone(
            'kamikaze',
            position=(0, 0, 50),
            ammunition=['PG-7VS', 'TBG-7B']
        )
        self.coordinator.register_drone(
            'kamikaze',
            position=(0, 0, 50),
            ammunition=['IEDW1']
        )
    
    def _combat_drones_loop(self):
        """Цикл выполнения атак боевыми дронами"""
        while self.running:
            # Получить дроны с назначенными целями
            for drone_id, drone_data in self.coordinator.drones.items():
                if drone_data.status == 'en_route' and drone_data.assigned_target:
                    # Получить боевой дрон
                    combat_drone = self.combat_drones.get(drone_id)
                    
                    if combat_drone:
                        # Получить цель
                        target = self.princess.target_map.targets.get(
                            drone_data.assigned_target
                        )
                        
                        if target:
                            # Установить цель
                            combat_drone.set_target(target)
                            
                            # Выполнить атаку в отдельном потоке
                            attack_thread = threading.Thread(
                                target=self._execute_attack,
                                args=(drone_id, combat_drone)
                            )
                            attack_thread.start()
            
            time.sleep(1.0)
    
    def _execute_attack(self, drone_id: int, combat_drone):
        """Выполнить атаку"""
        success = combat_drone.execute_attack()
        
        if success:
            self.coordinator.update_drone_status(drone_id, 'idle')
        else:
            self.coordinator.update_drone_status(drone_id, 'destroyed')
    
    def start(self):
        """Запустить систему"""
        self.running = True
        
        # Поток для "Принцессы"
        princess_thread = threading.Thread(target=self._princess_loop)
        princess_thread.daemon = True
        princess_thread.start()
        
        # Поток для координатора
        coordinator_thread = threading.Thread(target=self._coordinator_loop)
        coordinator_thread.daemon = True
        coordinator_thread.start()
        
        # Поток для боевых дронов
        combat_thread = threading.Thread(target=self._combat_drones_loop)
        combat_thread.daemon = True
        combat_thread.start()
        
        # Главный поток (мониторинг)
        self._monitoring_loop()
```

### День 55-56: Тестирование на всех картах

**Файл:** [`tests/full_system_test.py`](tests/full_system_test.py:1)

```python
from main_system import DroneSwarmSystem
import time

class SystemTester:
    """Тестирование системы на всех картах"""
    
    MAPS = [
        "Прибрежный посёлок",
        "Промсталь",
        "Рабочий посёлок",
        "Пограничная деревня",
        "Город-призрак",
        "Окопная пустошь",
        "Железнодорожный фронтир",
        "Южная ремонтная база",
        "Мёртвая земля",
        "Старая деревня",
        "Длинное поле",
        "Котельная станция 7",
        "Военный аэродром",
        "Тихие воды"
    ]
    
    def __init__(self):
        self.results = {}
        
    def test_all_maps(self):
        """Протестировать на всех картах"""
        for map_name in self.MAPS:
            print(f"\n{'='*60}")
            print(f"ТЕСТ КАРТЫ: {map_name}")
            print('='*60)
            
            # TODO: Автоматически выбрать карту в игре
            input(f"Загрузите карту '{map_name}' и нажмите Enter...")
            
            # Запустить систему
            system = DroneSwarmSystem()
            
            start_time = time.time()
            
            try:
                # Запустить на 5 минут
                timeout = 300  # 5 минут
                system.start_with_timeout(timeout)
                
            except KeyboardInterrupt:
                pass
            
            end_time = time.time()
            
            # Собрать статистику
            report = system.princess.get_target_report()
            stats = system.coordinator.get_statistics()
            
            self.results[map_name] = {
                'time': end_time - start_time,
                'targets_found': report['total_targets'],
                'targets_destroyed': len(report['destroyed']),
                'drones_lost': stats['destroyed_drones'],
                'efficiency': len(report['destroyed']) / max(report['total_targets'], 1)
            }
            
            system.stop()
            
            print(f"\nРезультаты для '{map_name}':")
            print(f"  Время: {self.results[map_name]['time']:.1f} сек")
            print(f"  Целей найдено: {self.results[map_name]['targets_found']}")
            print(f"  Целей уничтожено: {self.results[map_name]['targets_destroyed']}")
            print(f"  Эффективность: {self.results[map_name]['efficiency']*100:.1f}%")
            
        # Итоговый отчёт
        self._print_summary()
    
    def _print_summary(self):
        """Вывести итоговый отчёт"""
        print("\n" + "="*60)
        print("ИТОГОВЫЙ ОТЧЁТ")
        print("="*60)
        
        total_efficiency = sum(r['efficiency'] for r in self.results.values()) / len(self.results)
        total_targets = sum(r['targets_destroyed'] for r in self.results.values())
        avg_time = sum(r['time'] for r in self.results.values()) / len(self.results)
        
        print(f"Средняя эффективность: {total_efficiency*100:.1f}%")
        print(f"Всего уничтожено целей: {total_targets}")
        print(f"Среднее время на карту: {avg_time:.1f} сек")
        print("="*60)

if __name__ == '__main__':
    tester = SystemTester()
    tester.test_all_maps()
```

### День 57-58: Оптимизация производительности

**Задачи:**
- ✅ Профилирование узких мест
- ✅ Оптимизация захвата экрана (понижение разрешения)
- ✅ Оптимизация YOLO (использование TensorRT)
- ✅ Многопоточность для параллельной обработки
- ✅ Кэширование результатов

**Файл:** [`utils/performance.py`](src/utils/performance.py:1)

```python
import cProfile
import pstats
import io
from functools import wraps
import time

def profile_function(func):
    """Декоратор для профилирования функции"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        pr = cProfile.Profile()
        pr.enable()
        
        result = func(*args, **kwargs)
        
        pr.disable()
        s = io.StringIO()
        ps = pstats.Stats(pr, stream=s).sort_stats('cumulative')
        ps.print_stats()
        
        print(s.getvalue())
        return result
    
    return wrapper

class PerformanceMonitor:
    """Мониторинг производительности системы"""
    
    def __init__(self):
        self.metrics = {
            'fps': [],
            'detection_time': [],
            'navigation_time': [],
            'total_time': []
        }
        self.last_time = time.time()
        
    def update(self, metric_name: str, value: float):
        """Обновить метрику"""
        if metric_name in self.metrics:
            self.metrics[metric_name].append(value)
            
            # Оставить только последние 100 значений
            if len(self.metrics[metric_name]) > 100:
                self.metrics[metric_name].pop(0)
    
    def get_average(self, metric_name: str) -> float:
        """Получить среднее значение метрики"""
        if metric_name in self.metrics and self.metrics[metric_name]:
            return sum(self.metrics[metric_name]) / len(self.metrics[metric_name])
        return 0.0
    
    def print_stats(self):
        """Вывести статистику"""
        print("\n" + "="*40)
        print("СТАТИСТИКА ПРОИЗВОДИТЕЛЬНОСТИ")
        print("="*40)
        for metric, values in self.metrics.items():
            if values:
                avg = sum(values) / len(values)
                print(f"{metric}: {avg:.2f}")
        print("="*40)
```

### Метрики успеха этапа 6:
- ✅ FPS системы > 20
- ✅ Общая эффективность > 75% на всех картах
- ✅ Время выполнения миссии < 10 минут
- ✅ Потери дронов < 30%

---

## 📊 Итоговая временная шкала

| Этап | Неделя | Дни | Основные задачи |
|------|--------|-----|-----------------|
| 1 | 1-2 | 1-14 | Навигация: захват экрана, управление, обучение PPO |
| 2 | 3 | 15-21 | Детекция: сбор датасета, обучение YOLO, трекинг |
| 3 | 4-5 | 22-30 | Планирование: карта целей, A*, интеграция "Принцессы" |
| 4 | 5-6 | 31-37 | Координация: координатор, венгерский алгоритм |
| 5 | 6-8 | 38-51 | Боевые дроны: Striker, Kamikaze, интеграция |
| 6 | 9 | 52-58 | Интеграция: тестирование, оптимизация |

**Общее время:** 8-9 недель (58 дней)

---

## 🎯 Ключевые результаты

После завершения всех 6 этапов будет создана полнофункциональная система:

1. **Дрон "Принцесса"** — автономно патрулирует карту, обнаруживает цели, строит карту угроз
2. **Координатор** — оптимально назначает цели боевым дронам
3. **Боевые дроны** — автономно атакуют назначенные цели
4. **Полная автоматизация** — от разведки до уничтожения всех целей

### Технические достижения:
- Обученные RL-агенты (PPO/DQN)
- Кастомная YOLO-модель для детекции
- Координатор с венгерским алгоритмом
- Система планирования маршрутов (A*)
- Многопоточная архитектура

### Применимость:
- Офлайн-режим против ботов
- Тестирование на 14 различных картах
- Масштабируемость (легко добавить новые типы дронов)
