# -*- coding: utf-8 -*-
"""
Hierarchical RL Drone General & Tactical Group Leaders (`Pripyat Defense` Sim-to-UE4 Contract):

3-Tier Command Architecture:
  Tier 1: `Дрон-Генерал` (Strategic MALE UAV) — continuously airborne, chooses time-of-day (Day/Night),
          main & flank corridors, doctrine, group budgets, and re-assigns priorities mid-wave.
  Tier 2: `Руководители групп` (Tactical Orlan/ZALA Relay UAVs) — supervise specific strike groups
          (Air Swarm, Armored UGV/BTR, Flank, River USV, Artillery Spotter). Losing a Group Leader
          disrupts its subordinates' coordination & breaks artillery lock!
  Tier 3: Strike Units (`LOITERING_WING`, `FPV_KAMIKAZE`, `BTR_APC`, `UGV_GROUND`, `USV_NAVAL`, `ARTILLERY_CREW`).

Dual-Backend Policy Net (`torch` on host Python 3.13 + pure `math` in UE 4.27 Python 3.7.7)
with non-blocking background weight persistence (`save_async`).
"""

from __future__ import annotations

import json
import math
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

try:
    import torch
    import torch.nn as nn
    import torch.optim as optim
    HAS_TORCH = True
except ImportError:
    torch = None  # type: ignore
    nn = None     # type: ignore
    optim = None  # type: ignore
    HAS_TORCH = False

WEIGHTS_DIR = Path(__file__).resolve().parent / "weights"
WEIGHTS_PATH = WEIGHTS_DIR / "general_rl.pt"
JSON_WEIGHTS_PATH = WEIGHTS_DIR / "general_rl_weights.json"
LOG_PATH = WEIGHTS_DIR / "training_log.json"

CORRIDOR_NAMES_RU = [
    "C0 Восточное поле",
    "C1 Южный лес",
    "C2 Юго-Зап. въезд",
    "C3 Просп. Ленина Юг",
    "C4 Просп. Ленина Север",
    "C5 Река Припять (БЭК)",
]

DOCTRINES = [
    "FPV_SWARM",
    "COMBINED_UGV_FPV",
    "ARTILLERY_SIEGE",
    "RIVER_BLOCKADE",
]

DOCTRINE_NAMES_RU = {
    "FPV_SWARM": "Рой БПЛА-камикадзе",
    "COMBINED_UGV_FPV": "Штурм БТР/НРТК + БПЛА",
    "ARTILLERY_SIEGE": "Осадная арта + корректировка",
    "RIVER_BLOCKADE": "Блокада реки (БЭК + фланги)",
}


@dataclass
class DefenseWorldSnapshot:
    corridor_defense: List[float]   # len 6
    corridor_ew: List[float]        # len 6
    intact_ratio: float
    pier_hp_ratio: float
    human_squads_norm: float
    wave_norm: float
    last_was_night: float
    last_reward_norm: float

    def to_list(self) -> List[float]:
        return (
            [float(v) for v in self.corridor_defense[:6]]
            + [float(v) for v in self.corridor_ew[:6]]
            + [
                float(self.intact_ratio),
                float(self.pier_hp_ratio),
                float(self.human_squads_norm),
                float(self.wave_norm),
                float(self.last_was_night),
                float(self.last_reward_norm),
            ]
        )

    def to_tensor(self):
        return torch.tensor(self.to_list(), dtype=torch.float32)


@dataclass
class SquadAllocation:
    group_id: str        # "GRP_MAIN_AIR" | "GRP_MAIN_ARMOR" | "GRP_FLANK" | "GRP_NAVAL" | "GRP_ARTY"
    leader_name_ru: str
    branch: str          # "FPV_KAMIKAZE" | "LOITERING_WING" | "UGV_GROUND" | "BTR_APC" | "USV_NAVAL" | "ARTILLERY_CREW"
    corridor_idx: int    # 0..5
    count: int
    role_ru: str
    ew_mitigation: bool = False


@dataclass
class WaveOrder:
    wave_num: int
    time_choice: str
    main_corridor: int
    flank_corridor: int
    doctrine: str
    allocations: List[SquadAllocation]
    total_drones: int
    artillery_salvage_count: int
    reason_ru: str
    rl_episode: int
    rl_loss: float


def _softmax(logits: List[float]) -> List[float]:
    m = max(logits)
    ex = [math.exp(max(-40.0, min(40.0, v - m))) for v in logits]
    s = sum(ex) or 1.0
    return [v / s for v in ex]


def _sample_cat(probs: List[float], rng: random.Random) -> int:
    u = rng.random()
    c = 0.0
    for i, p in enumerate(probs):
        c += p
        if u <= c:
            return i
    return len(probs) - 1


def _argmax(vals: List[float]) -> int:
    return max(range(len(vals)), key=lambda i: vals[i])


if HAS_TORCH:
    class _GeneralPolicyNet(nn.Module):
        def __init__(self, in_dim: int = 18):
            super().__init__()
            self.trunk = nn.Sequential(
                nn.Linear(in_dim, 48),
                nn.Tanh(),
                nn.Linear(48, 48),
                nn.Tanh(),
            )
            self.head_time = nn.Linear(48, 2)
            self.head_main = nn.Linear(48, 5)
            self.head_flank = nn.Linear(48, 6)
            self.head_doc = nn.Linear(48, 4)
            self.head_val = nn.Linear(48, 1)

        def forward(self, x: torch.Tensor):
            h = self.trunk(x)
            return (
                self.head_time(h),
                self.head_main(h),
                self.head_flank(h),
                self.head_doc(h),
                self.head_val(h).squeeze(-1),
            )
else:
    class _PureLinear:
        """Exact Linear(in_f, out_f) matching PyTorch layout `weight[out][in]`, `bias[out]`."""

        def __init__(self, in_f: int, out_f: int, rng: random.Random):
            lim = 1.0 / math.sqrt(float(in_f))
            self.in_f = in_f
            self.out_f = out_f
            self.weight = [[rng.uniform(-lim, lim) for _ in range(in_f)] for _ in range(out_f)]
            self.bias = [rng.uniform(-lim, lim) for _ in range(out_f)]

        def forward(self, x: List[float]) -> List[float]:
            out = []
            for o in range(self.out_f):
                row = self.weight[o]
                s = self.bias[o]
                for i in range(self.in_f):
                    s += row[i] * x[i]
                out.append(s)
            return out

        def backward(self, x: List[float], grad_out: List[float], lr: float) -> List[float]:
            grad_in = [0.0] * self.in_f
            for o in range(self.out_f):
                go = max(-1.0, min(1.0, grad_out[o]))
                row = self.weight[o]
                for i in range(self.in_f):
                    grad_in[i] += row[i] * go
                    row[i] -= lr * go * x[i]
                self.bias[o] -= lr * go
            return grad_in

        def to_dict(self) -> Dict:
            return {"weight": [list(r) for r in self.weight], "bias": list(self.bias)}

        def from_dict(self, d: Dict) -> None:
            self.weight = [[float(v) for v in row] for row in d["weight"]]
            self.bias = [float(v) for v in d["bias"]]

    class _PurePolicyNet:
        def __init__(self, in_dim: int = 18, seed: int = 2026):
            rng = random.Random(seed)
            self.l0 = _PureLinear(in_dim, 48, rng)
            self.l1 = _PureLinear(48, 48, rng)
            self.head_time = _PureLinear(48, 2, rng)
            self.head_main = _PureLinear(48, 5, rng)
            self.head_flank = _PureLinear(48, 6, rng)
            self.head_doc = _PureLinear(48, 4, rng)
            self.head_val = _PureLinear(48, 1, rng)

        def forward_with_cache(self, x: List[float]):
            z0 = self.l0.forward(x)
            h0 = [math.tanh(v) for v in z0]
            z1 = self.l1.forward(h0)
            h1 = [math.tanh(v) for v in z1]
            return (
                self.head_time.forward(h1),
                self.head_main.forward(h1),
                self.head_flank.forward(h1),
                self.head_doc.forward(h1),
                self.head_val.forward(h1)[0],
                (x, h0, h1),
            )

        def state_json(self) -> Dict:
            return {
                "trunk.0": self.l0.to_dict(),
                "trunk.2": self.l1.to_dict(),
                "head_time": self.head_time.to_dict(),
                "head_main": self.head_main.to_dict(),
                "head_flank": self.head_flank.to_dict(),
                "head_doc": self.head_doc.to_dict(),
                "head_val": self.head_val.to_dict(),
            }

        def load_json(self, d: Dict) -> None:
            self.l0.from_dict(d["trunk.0"])
            self.l1.from_dict(d["trunk.2"])
            self.head_time.from_dict(d["head_time"])
            self.head_main.from_dict(d["head_main"])
            self.head_flank.from_dict(d["head_flank"])
            self.head_doc.from_dict(d["head_doc"])
            self.head_val.from_dict(d["head_val"])


class DroneGeneralRL:
    """Hierarchical RL Strategist (`Дрон-Генерал`) with non-blocking persistence."""

    def __init__(self, lr: float = 3e-3, seed: Optional[int] = None):
        eff_seed = (int(time.time() * 1000) & 0x7FFFFFFF) if seed is None else int(seed)
        self.rng = random.Random(eff_seed)
        self.lr = lr
        self._save_lock = threading.Lock()
        if HAS_TORCH:
            torch.manual_seed(eff_seed)
            self.net = _GeneralPolicyNet(18)
            self.opt = optim.Adam(self.net.parameters(), lr=lr)
        else:
            self.pure_net = _PurePolicyNet(18, seed=eff_seed)
        self.episode_count = 0
        self.last_loss = 0.0
        self.last_reward = 0.0
        self.history: List[Dict] = []
        self._pending_step = None
        self.load()

    def _export_torch_to_json_dict(self) -> Dict:
        return {
            "trunk.0": {"weight": self.net.trunk[0].weight.detach().cpu().tolist(), "bias": self.net.trunk[0].bias.detach().cpu().tolist()},
            "trunk.2": {"weight": self.net.trunk[2].weight.detach().cpu().tolist(), "bias": self.net.trunk[2].bias.detach().cpu().tolist()},
            "head_time": {"weight": self.net.head_time.weight.detach().cpu().tolist(), "bias": self.net.head_time.bias.detach().cpu().tolist()},
            "head_main": {"weight": self.net.head_main.weight.detach().cpu().tolist(), "bias": self.net.head_main.bias.detach().cpu().tolist()},
            "head_flank": {"weight": self.net.head_flank.weight.detach().cpu().tolist(), "bias": self.net.head_flank.bias.detach().cpu().tolist()},
            "head_doc": {"weight": self.net.head_doc.weight.detach().cpu().tolist(), "bias": self.net.head_doc.bias.detach().cpu().tolist()},
            "head_val": {"weight": self.net.head_val.weight.detach().cpu().tolist(), "bias": self.net.head_val.bias.detach().cpu().tolist()},
        }

    def _import_json_dict_to_torch(self, d: Dict) -> None:
        with torch.no_grad():
            for mod, key in [
                (self.net.trunk[0], "trunk.0"),
                (self.net.trunk[2], "trunk.2"),
                (self.net.head_time, "head_time"),
                (self.net.head_main, "head_main"),
                (self.net.head_flank, "head_flank"),
                (self.net.head_doc, "head_doc"),
                (self.net.head_val, "head_val"),
            ]:
                if key in d:
                    mod.weight.copy_(torch.tensor(d[key]["weight"], dtype=torch.float32))
                    mod.bias.copy_(torch.tensor(d[key]["bias"], dtype=torch.float32))

    def load(self) -> None:
        WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)
        if HAS_TORCH:
            pt_mtime = WEIGHTS_PATH.stat().st_mtime if WEIGHTS_PATH.exists() else -1.0
            js_mtime = JSON_WEIGHTS_PATH.stat().st_mtime if JSON_WEIGHTS_PATH.exists() else -1.0
            if js_mtime >= pt_mtime and JSON_WEIGHTS_PATH.exists():
                try:
                    data = json.loads(JSON_WEIGHTS_PATH.read_text(encoding="utf-8"))
                    self._import_json_dict_to_torch(data["weights"])
                    self.episode_count = int(data.get("episodes", 0))
                    self.last_reward = float(data.get("last_reward", 0.0))
                except Exception:
                    pass
            elif WEIGHTS_PATH.exists():
                try:
                    ckpt = torch.load(WEIGHTS_PATH, map_location="cpu", weights_only=True)
                    self.net.load_state_dict(ckpt["model"])
                    self.episode_count = int(ckpt.get("episodes", 0))
                    self.last_reward = float(ckpt.get("last_reward", 0.0))
                except Exception:
                    pass
        elif JSON_WEIGHTS_PATH.exists():
            try:
                data = json.loads(JSON_WEIGHTS_PATH.read_text(encoding="utf-8"))
                self.pure_net.load_json(data["weights"])
                self.episode_count = int(data.get("episodes", 0))
                self.last_reward = float(data.get("last_reward", 0.0))
            except Exception:
                pass

        if LOG_PATH.exists():
            try:
                self.history = json.loads(LOG_PATH.read_text(encoding="utf-8"))[-100:]
            except Exception:
                self.history = []

    def _snapshot_for_disk(self) -> Dict:
        if HAS_TORCH:
            w_dict = self._export_torch_to_json_dict()
            pt_state = {
                "model": {k: v.detach().cpu().clone() for k, v in self.net.state_dict().items()},
                "episodes": self.episode_count,
                "last_reward": self.last_reward,
            }
        else:
            w_dict = self.pure_net.state_json()
            pt_state = None
        return {
            "json_payload": {"episodes": self.episode_count, "last_reward": self.last_reward, "weights": w_dict},
            "hist_payload": [dict(h) for h in self.history[-80:]],
            "pt_state": pt_state,
        }

    def _write_disk_snapshot(self, snap: Dict) -> None:
        with self._save_lock:
            WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)
            if snap["pt_state"] is not None and HAS_TORCH:
                torch.save(snap["pt_state"], WEIGHTS_PATH)
            JSON_WEIGHTS_PATH.write_text(json.dumps(snap["json_payload"], ensure_ascii=False), encoding="utf-8")
            LOG_PATH.write_text(json.dumps(snap["hist_payload"], ensure_ascii=False, indent=2), encoding="utf-8")

    def save(self) -> None:
        self._write_disk_snapshot(self._snapshot_for_disk())

    def save_async(self) -> None:
        snap = self._snapshot_for_disk()
        threading.Thread(target=self._write_disk_snapshot, args=(snap,), daemon=True).start()

    def plan_wave(self, wave_num: int, snap: DefenseWorldSnapshot, explore: bool = True) -> WaveOrder:
        if HAS_TORCH:
            state_t = snap.to_tensor().unsqueeze(0)
            with torch.no_grad():
                l_time, l_main, l_flank, l_doc, _ = self.net(state_t)
                lt = l_time[0].tolist()
                lm = l_main[0].tolist()
                lf = l_flank[0].tolist()
                ld = l_doc[0].tolist()
            state_ref = state_t
        else:
            x_vec = snap.to_list()
            lt, lm, lf, ld, _, _ = self.pure_net.forward_with_cache(x_vec)
            state_ref = x_vec

        adj_main = [
            lm[c_i] + 0.55 * (1.0 - snap.corridor_defense[c_i]) - 0.65 * snap.corridor_ew[c_i]
            for c_i in range(5)
        ]

        if explore:
            a_time = _sample_cat(_softmax(lt), self.rng)
            a_main = _sample_cat(_softmax(adj_main), self.rng)
            a_flank = _sample_cat(_softmax(lf), self.rng)
            a_doc = _sample_cat(_softmax(ld), self.rng)
        else:
            a_time = _argmax(lt)
            a_main = _argmax(adj_main)
            a_flank = _argmax(lf)
            a_doc = _argmax(ld)

        if a_flank == a_main:
            a_flank = 5 if a_main != 5 else 0

        time_choice = "NIGHT" if a_time == 1 else "DAY"
        doctrine = DOCTRINES[a_doc]

        scale = 1.0 + 0.34 * max(0, wave_num - 1)
        budget = max(8, int(round(10 * scale)))

        if doctrine == "FPV_SWARM":
            n_air = max(5, int(round(budget * 0.56)))
            n_ground = max(2, int(round(budget * 0.24)))
            n_usv = max(1, int(round(budget * 0.12)))
            n_arty = max(1, wave_num // 2 + 1)
        elif doctrine == "COMBINED_UGV_FPV":
            n_ground = max(4, int(round(budget * 0.44)))
            n_air = max(4, int(round(budget * 0.40)))
            n_usv = max(1, int(round(budget * 0.12)))
            n_arty = max(1, (wave_num + 1) // 2)
        elif doctrine == "ARTILLERY_SIEGE":
            n_air = max(4, int(round(budget * 0.38)))
            n_ground = max(2, int(round(budget * 0.24)))
            n_usv = max(1, int(round(budget * 0.10)))
            n_arty = min(4, max(2, wave_num // 2 + 1))
        else:
            n_usv = max(2, int(round(budget * 0.28)))
            n_air = max(4, int(round(budget * 0.42)))
            n_ground = max(2, int(round(budget * 0.22)))
            n_arty = max(1, (wave_num + 1) // 2)

        if wave_num == 1:
            n_air, n_ground, n_usv, n_arty = max(5, n_air), max(3, n_ground), max(1, n_usv), 1

        air_main = max(3, int(math.ceil(n_air * 0.65)))
        n_loiter_main = max(1, air_main // 3)
        n_fpv_main = max(2, air_main - n_loiter_main)
        n_fpv_flank = max(1, n_air - air_main)
        flank_land = a_flank if a_flank < 5 else ((a_main + 2) % 5)

        n_btr = max(1, 1 + (n_ground >= 5) + (wave_num >= 3))
        n_ugv_main = max(1, (n_ground - n_btr + 1) // 2)
        n_ugv_flank = max(1, n_ground // 2) if n_ground >= 3 else 0

        ew_main = snap.corridor_ew[a_main] > 0.35
        ew_flank = snap.corridor_ew[flank_land] > 0.35
        siege_salvos = 1 if doctrine == "ARTILLERY_SIEGE" else 0
        gamma_corr = (a_main + 1) % 5
        if gamma_corr == flank_land:
            gamma_corr = (a_main + 3) % 5

        allocs = [
            # Team Alpha: Main Corridor Hunter-Killer (Recon + Loiter + 6-DOF FPV + Standby D-30 Arty)
            SquadAllocation("GRP_TEAM_ALPHA", "Связка «Альфа» (Разведчик)", "LOITERING_WING", a_main, n_loiter_main, "Барражирующие крылья Герань", ew_main),
            SquadAllocation("GRP_TEAM_ALPHA", "Связка «Альфа» (Разведчик)", "FPV_KAMIKAZE",   a_main, max(3, n_fpv_main), "Ударный рой 6-DOF FPV", ew_main),
            SquadAllocation("GRP_TEAM_ALPHA", "Связка «Альфа» (Разведчик)", "ARTILLERY_CREW", a_main, siege_salvos, "Батарея Д-30 по вызову", False),
            # Ground Armored Group
            SquadAllocation("GRP_MAIN_ARMOR", "Орлан-2 (Броня)", "BTR_APC",    a_main, n_btr,      "БТР-80 огневой поддержки", False),
            SquadAllocation("GRP_MAIN_ARMOR", "Орлан-2 (Броня)", "UGV_GROUND", a_main, n_ugv_main, "Роботы НРТК Уран-9", False),
            # Team Beta: Flank Hunter-Killer (Recon + 6-DOF FPV + Standby D-30 Arty)
            SquadAllocation("GRP_TEAM_BETA",  "Связка «Бета» (Разведчик)",  "FPV_KAMIKAZE",   flank_land, max(2, n_fpv_flank), "Фланговая связка 6-DOF FPV", ew_flank),
            SquadAllocation("GRP_TEAM_BETA",  "Связка «Бета» (Разведчик)",  "ARTILLERY_CREW", flank_land, 0, "Батарея Д-30 по вызову", False),
        ]
        if wave_num >= 2:
            allocs.append(SquadAllocation("GRP_TEAM_GAMMA", "Связка «Гамма» (Разведчик)", "FPV_KAMIKAZE", gamma_corr, max(2, wave_num), "Охотничья связка 6-DOF FPV", False))
            allocs.append(SquadAllocation("GRP_TEAM_GAMMA", "Связка «Гамма» (Разведчик)", "ARTILLERY_CREW", gamma_corr, 0, "Батарея Д-30 по вызову", False))
        if n_ugv_flank > 0:
            allocs.append(SquadAllocation("GRP_MAIN_ARMOR", "Орлан-2 (Броня)", "UGV_GROUND", flank_land, n_ugv_flank, "Фланговые НРТК", False))
        allocs.append(SquadAllocation("GRP_NAVAL", "Связка «Река» (ZALA)", "USV_NAVAL", 5, n_usv, "Стелс-БЭК (удар по пристани)", False))

        time_ru = "Ночь (скрытность БПЛА)" if time_choice == "NIGHT" else "День (корректировка арты)"
        n_teams = 2 + (1 if wave_num >= 2 else 0)
        reason_ru = (
            f"Волна {wave_num}: {time_ru} | {DOCTRINE_NAMES_RU[doctrine]} | "
            f"Связок Развед+FPV+Арта: {n_teams} | Главный удар: {CORRIDOR_NAMES_RU[a_main]}, фланг: {CORRIDOR_NAMES_RU[a_flank]}. "
            f"Силы: {n_loiter_main} Крылья, {max(3, n_fpv_main) + max(2, n_fpv_flank) + (max(2, wave_num) if wave_num >= 2 else 0)} FPV, "
            f"{n_btr} БТР-80, {n_ugv_main + n_ugv_flank} НРТК, {n_usv} БЭК, {n_arty} бат. Д-30."
        )

        order = WaveOrder(
            wave_num=wave_num,
            time_choice=time_choice,
            main_corridor=a_main,
            flank_corridor=a_flank,
            doctrine=doctrine,
            allocations=allocs,
            total_drones=n_loiter_main + n_fpv_main + n_fpv_flank + n_btr + n_ugv_main + n_ugv_flank + n_usv,
            artillery_salvage_count=n_arty,
            reason_ru=reason_ru,
            rl_episode=self.episode_count,
            rl_loss=round(self.last_loss, 4),
        )
        self._pending_step = (state_ref, a_time, a_main, a_flank, a_doc, order)
        return order

    def record_wave_outcome(self, reward: float, damage_dealt: float, bldgs_destroyed: int, drones_lost: int, sync_save: bool = False) -> float:
        """Executes online Actor-Critic update with Huber/clipped value loss & async persistence."""
        if self._pending_step is None:
            return 0.0
        state_ref, a_time, a_main, a_flank, a_doc, order = self._pending_step
        self._pending_step = None

        r_clamped = max(-25.0, min(25.0, float(reward)))

        if HAS_TORCH:
            self.opt.zero_grad()
            l_time, l_main, l_flank, l_doc, v_pred = self.net(state_ref)
            r_tensor = torch.tensor([r_clamped], dtype=torch.float32)
            advantage = torch.clamp(r_tensor - v_pred.detach(), -4.0, 4.0)

            dist_t = torch.distributions.Categorical(logits=l_time[0])
            dist_m = torch.distributions.Categorical(logits=l_main[0])
            dist_f = torch.distributions.Categorical(logits=l_flank[0])
            dist_d = torch.distributions.Categorical(logits=l_doc[0])

            logp = (
                dist_t.log_prob(torch.tensor(a_time))
                + dist_m.log_prob(torch.tensor(a_main))
                + dist_f.log_prob(torch.tensor(a_flank))
                + dist_d.log_prob(torch.tensor(a_doc))
            )
            entropy = dist_t.entropy() + dist_m.entropy() + dist_f.entropy() + dist_d.entropy()
            val_loss = torch.nn.functional.smooth_l1_loss(v_pred, r_tensor, beta=2.0)
            loss = -(logp * advantage.squeeze(0)) - 0.015 * entropy + 0.5 * val_loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(self.net.parameters(), 1.0)
            self.opt.step()
            loss_val = float(loss.item())
        else:
            lt, lm, lf, ld, v_pred, (x_v, h0, h1) = self.pure_net.forward_with_cache(state_ref)
            adv = max(-4.0, min(4.0, r_clamped - v_pred))
            pt, pm, pf, pd = _softmax(lt), _softmax(lm), _softmax(lf), _softmax(ld)
            gt = [-adv * ((1.0 if i == a_time else 0.0) - pt[i]) for i in range(2)]
            gm = [-adv * ((1.0 if i == a_main else 0.0) - pm[i]) for i in range(5)]
            gf = [-adv * ((1.0 if i == a_flank else 0.0) - pf[i]) for i in range(6)]
            gd = [-adv * ((1.0 if i == a_doc else 0.0) - pd[i]) for i in range(4)]
            gv = [max(-2.0, min(2.0, v_pred - r_clamped))]

            gh1_t = self.pure_net.head_time.backward(h1, gt, self.lr)
            gh1_m = self.pure_net.head_main.backward(h1, gm, self.lr)
            gh1_f = self.pure_net.head_flank.backward(h1, gf, self.lr)
            gh1_d = self.pure_net.head_doc.backward(h1, gd, self.lr)
            gh1_v = self.pure_net.head_val.backward(h1, gv, self.lr)
            gh1 = [(gh1_t[i] + gh1_m[i] + gh1_f[i] + gh1_d[i] + gh1_v[i]) * (1.0 - h1[i] * h1[i]) for i in range(48)]
            gh0 = self.pure_net.l1.backward(h0, gh1, self.lr)
            gh0_t = [gh0[i] * (1.0 - h0[i] * h0[i]) for i in range(48)]
            self.pure_net.l0.backward(x_v, gh0_t, self.lr)
            err = abs(r_clamped - v_pred)
            loss_val = abs(adv) + (0.5 * err * err if err < 2.0 else 2.0 * (err - 1.0))

        self.episode_count += 1
        self.last_loss = loss_val
        self.last_reward = float(reward)
        self.history.append({
            "episode": self.episode_count,
            "ts": round(time.time(), 1),
            "wave": order.wave_num,
            "time_choice": order.time_choice,
            "main_corridor": order.main_corridor,
            "flank_corridor": order.flank_corridor,
            "doctrine": order.doctrine,
            "reward": round(float(reward), 2),
            "damage_dealt": round(float(damage_dealt), 1),
            "bldgs_destroyed": int(bldgs_destroyed),
            "drones_lost": int(drones_lost),
            "loss": round(self.last_loss, 4),
        })
        if sync_save:
            self.save()
        else:
            self.save_async()
        return self.last_loss
