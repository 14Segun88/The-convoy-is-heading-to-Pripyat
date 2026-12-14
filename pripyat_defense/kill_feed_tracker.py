# -*- coding: utf-8 -*-
"""
CS:GO + Dota 2 Style Combat Kill Feed & Salvo Destruction Tracker (`kill_feed_tracker.py`):
Pure-Python zero-UE4-dependency tracker shared between combat systems (D-30 Artillery,
Mothership FPV Kamikaze Swarm, AA defense, and Player AK-47/GP-25) and the HUD overlay.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple


P6_BKEY_SHORT_RU: Dict[str, str] = {
    "res_100": "д.№1",
    "res_93": "д.№2",
    "res_94": "д.№3",
    "res_85": "д.№4",
    "res_76": "д.№5",
    "res_70": "д.№6",
    "res_78": "д.№7",
    "res_72": "д.№8",
    "res_81_w": "д.№9",
    "res_81_e": "д.№10",
    "res_95": "д.№11",
    "res_92_ew": "д.№12",
    "res_92_ns": "д.№13",
    "himchistka": "Химчистка",
    "gastronom": "Гастроном",
    "svetlyachok": "Светлячок",
    "univermag": "Универмаг",
    "knigi": "Книги",
    "kafe_pripyat": "Кафе Припять",
}

TARGET_CLS_RU: Dict[str, str] = {
    "pickup_aa": "ПИКАП ПВО",
    "aa_system": "ПВО ЗУ-23",
    "minigun": "ВУЛКАН 20мм",
    "stugna_p": "СТУГНА-П",
    "soldier": "СОЛДАТ",
    "PLAYER_SOLDIER": "БОЕЦ [ВЫ]",
    "ENEMY_FPV": "FPV МАТКИ",
    "ENEMY_MOTHERSHIP": "БПЛА-МАТКА (ИИ)",
    "FPV_KAMIKAZE": "FPV ВРАГА",
    "LOITERING_WING": "ГЕРАНЬ-2",
    "UGV_GROUND": "УРАН-9",
    "BTR_APC": "БТР-80",
    "USV_NAVAL": "БЭК КАТЕР",
    "SQUAD_LEADER": "ZALA-КОМАНДИР",
    "DRONE_GENERAL": "ДРОН-ГЕНЕРАЛ",
}

CLS_ORDER: Tuple[str, ...] = ("pickup_aa", "aa_system", "stugna_p", "minigun", "soldier")
_CLS_RANK: Dict[str, int] = {k: idx for idx, k in enumerate(CLS_ORDER)}
HVT_SET = {"pickup_aa", "aa_system", "stugna_p", "minigun", "ENEMY_MOTHERSHIP", "DRONE_GENERAL", "SQUAD_LEADER", "BTR_APC"}
SURFACE_SHORT_RU: Dict[str, str] = {"roof": "крыша", "window": "окно", "ground": "улица"}


def format_victim_label(cls_nm: str, surface: str = "", bkey: str = "", count: int = 1) -> str:
    base = TARGET_CLS_RU.get(cls_nm, str(cls_nm).upper())
    if count > 1:
        base = f"{base} ×{count}"
    parts: List[str] = []
    if surface in ("roof", "window"):
        parts.append(SURFACE_SHORT_RU[surface])
    elif cls_nm == "soldier" and (not bkey):
        parts.append("улица")
    bk_ru = P6_BKEY_SHORT_RU.get(str(bkey or ""), "")
    if bk_ru:
        parts.append(bk_ru)
    if parts:
        return f"{base} ({' '.join(parts)})"
    return base


def streak_tier(kills: int) -> Tuple[str, str]:
    k = int(kills)
    if k == 2:
        return ("DOUBLE KILL", "ДВОЙНОЕ ПОРАЖЕНИЕ")
    if k == 3:
        return ("TRIPLE KILL", "ТРОЙНОЕ ПОРАЖЕНИЕ")
    if k == 4:
        return ("ULTRA KILL", "УЛЬТРА-НАКРЫТИЕ")
    if k >= 5:
        return ("RAMPAGE", "ПОЛНОЕ НАКРЫТИЕ ЗАЛПОМ")
    return ("", "")


class KillFeedTracker:
    """Tracks per-salvo breakdown cards, CS:GO kill feed rows, and Dota 2 streak callouts."""

    ROW_TTL_S = 9.0
    SALVO_HOLD_DONE_S = 11.5
    SALVO_HOLD_ZERO_S = 5.5
    STREAK_TTL_S = 4.2
    MAX_EVENTS = 16
    MAX_HUD_ROWS = 7
    MAX_HISTORY = 400

    def __init__(self) -> None:
        self.seq: int = 0
        self.sim_t: float = 0.0
        self.events: List[dict] = []
        self.match_history: List[dict] = []
        self.salvos: Dict[str, dict] = {}
        self.streak_banner: Optional[dict] = None
        self.totals: Dict[str, int] = {
            "all": 0,
            "arty": 0,
            "fpv": 0,
            "ak": 0,
            "lost_drones": 0,
            "fpv_downed": 0,
            "mothership_downed": 0,
        }
        self._direct_streak_count: int = 0
        self._direct_streak_until: float = -99.0
        self._direct_by_cls: Dict[str, int] = {}
        self.reset()

    def reset(self) -> None:
        self.sim_t = 0.0
        self.events = []
        self.match_history = []
        self.salvos = {}
        self.streak_banner = None
        self.totals = {
            "all": 0,
            "arty": 0,
            "fpv": 0,
            "ak": 0,
            "lost_drones": 0,
            "fpv_downed": 0,
            "mothership_downed": 0,
        }
        self._direct_streak_count = 0
        self._direct_streak_until = -99.0
        self._direct_by_cls = {}

    def _append_event(self, ev: dict) -> None:
        self.events.append(ev)
        if len(self.events) > self.MAX_EVENTS:
            self.events = self.events[-self.MAX_EVENTS:]
        hist_ev = dict(ev)
        hist_ev["t"] = round(self.sim_t, 1)
        hist_ev.pop("expires_t", None)
        self.match_history.append(hist_ev)
        if len(self.match_history) > self.MAX_HISTORY:
            self.match_history = self.match_history[-self.MAX_HISTORY:]

    def _next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def format_breakdown(self, by_cls: dict) -> str:
        if not by_cls:
            return ""
        items = [(str(k), int(v)) for k, v in by_cls.items() if int(v) > 0]
        items.sort(key=lambda kv: (_CLS_RANK.get(kv[0], 99), kv[0]))
        return ", ".join(f"{TARGET_CLS_RU.get(k, str(k).upper())} ×{v}" for k, v in items)

    def tick(self, dt: float) -> None:
        self.sim_t += max(0.0, float(dt))
        if (not self.events) and (not self.salvos) and (self.streak_banner is None):
            return
        now = self.sim_t
        if self.events:
            self.events = [ev for ev in self.events if ev["expires_t"] > now]
        if self.salvos:
            self.salvos = {
                k: sv
                for k, sv in self.salvos.items()
                if not ((sv["done"] and now >= sv["expires_t"]) or ((now - sv["started_t"]) > 95.0))
            }
        if self.streak_banner is not None and now >= self.streak_banner["expires_t"]:
            self.streak_banner = None

    def start_salvo(self, kind: str, salvo_id: int, total_units: int, stage_ru: str = "", team: str = "FRIENDLY") -> str:
        k_up = "ARTY" if str(kind).upper() == "ARTY" else "FPV"
        t_up = "ENEMY" if str(team).upper() == "ENEMY" else "FRIENDLY"
        sid = int(salvo_id)
        key = f"{k_up}_{t_up}_{sid}"
        # Drop older completed zero-kill salvos of same type+team so the HUD stays clean
        self.salvos = {
            sk: sv
            for sk, sv in self.salvos.items()
            if not (sv["kind"] == k_up and sv.get("team", "FRIENDLY") == t_up and sv["done"] and sv["kills"] == 0 and sv["lost_aa"] == 0)
        }
        self.salvos[key] = {
            "key": key,
            "kind": k_up,
            "team": t_up,
            "id": sid,
            "stage_ru": str(stage_ru or ""),
            "total_units": max(1, int(total_units)),
            "resolved_units": 0,
            "kills": 0,
            "damaged": 0,
            "suppressed": 0,
            "lost_aa": 0,
            "by_cls": {},
            "best_streak": 1,
            "started_t": self.sim_t,
            "updated_t": self.sim_t,
            "done": False,
            "expires_t": self.sim_t + 95.0,
        }
        return key

    def record_salvo_unit_resolved(
        self,
        kind: str,
        salvo_id: int,
        killed_items: list,
        weapon: str,
        attacker_ru: str,
        damaged_extra: int = 0,
        suppressed_extra: int = 0,
        shot_down: bool = False,
        shot_down_by_ru: str = "",
        drone_id: int = 0,
        team: str = "",
    ) -> None:
        k_up = "ARTY" if str(kind).upper() == "ARTY" else "FPV"
        sid = int(salvo_id)
        t_hint = "ENEMY" if str(team).upper() == "ENEMY" else ("FRIENDLY" if team else "")
        key = ""
        if t_hint:
            cand = f"{k_up}_{t_hint}_{sid}"
            if cand in self.salvos:
                key = cand
        else:
            for cand_t in ("FRIENDLY", "ENEMY"):
                cand = f"{k_up}_{cand_t}_{sid}"
                if cand in self.salvos:
                    key = cand
                    break
        if not key:
            key = self.start_salvo(k_up, sid, 1, stage_ru="", team=(t_hint or "FRIENDLY"))
        sv = self.salvos[key]
        t_up = str(sv.get("team", t_hint or "FRIENDLY"))
        sv["resolved_units"] += 1
        sv["updated_t"] = self.sim_t
        sv["damaged"] += max(0, int(damaged_extra))
        sv["suppressed"] += max(0, int(suppressed_extra))

        if shot_down:
            sv["lost_aa"] += 1
            if t_up == "FRIENDLY":
                self.totals["lost_drones"] += 1
            else:
                self.totals["fpv_downed"] += 1
            shot_ev_team = "FRIENDLY" if t_up == "ENEMY" else "ENEMY"
            self._append_event({
                "id": self._next_seq(),
                "team": shot_ev_team,
                "attacker": str(shot_down_by_ru or "ПВО Р6"),
                "weapon": "enemy_aa",
                "badge": "",
                "victim": (f"✖ FPV МАТКИ #{int(drone_id)}" if t_up == "ENEMY" else (f"✖ FPV-ДРОН #{int(drone_id)}" if drone_id else "✖ FPV-ДРОН")),
                "count": 1,
                "is_hvt": False,
                "expires_t": self.sim_t + self.ROW_TTL_S,
            })

        if killed_items:
            n_k = len(killed_items)
            sv["kills"] += n_k
            if t_up == "FRIENDLY":
                self.totals["all"] += n_k
                tot_key = "arty" if k_up == "ARTY" else "fpv"
                self.totals[tot_key] += n_k

            for it in killed_items:
                cls_nm = str(it.get("cls", "soldier"))
                sv["by_cls"][cls_nm] = int(sv["by_cls"].get(cls_nm, 0)) + 1

            hvts = [it for it in killed_items if str(it.get("cls", "")) in HVT_SET]
            hvts.sort(key=lambda it: _CLS_RANK.get(str(it.get("cls", "")), 99))
            soldiers = [it for it in killed_items if str(it.get("cls", "")) not in HVT_SET]

            for it in hvts:
                cls_nm = str(it.get("cls", ""))
                badge = (
                    "ОБРУШ." if it.get("collapse")
                    else ("ВЗРЫВ БК" if it.get("cookoff") else ("ПРЯМОЕ" if it.get("direct") else ""))
                )
                self._append_event({
                    "id": self._next_seq(),
                    "team": t_up,
                    "attacker": str(attacker_ru),
                    "weapon": str(weapon),
                    "badge": badge,
                    "victim": format_victim_label(cls_nm, str(it.get("surface", "")), str(it.get("bkey", "")), count=1),
                    "count": 1,
                    "is_hvt": True,
                    "expires_t": self.sim_t + self.ROW_TTL_S,
                })

            if soldiers:
                if len(soldiers) <= 2:
                    for it in soldiers:
                        cls_nm = str(it.get("cls", "soldier"))
                        badge = "ОБРУШ." if it.get("collapse") else ("ПРЯМОЕ" if it.get("direct") else "")
                        self._append_event({
                            "id": self._next_seq(),
                            "team": t_up,
                            "attacker": str(attacker_ru),
                            "weapon": str(weapon),
                            "badge": badge,
                            "victim": format_victim_label(cls_nm, str(it.get("surface", "")), str(it.get("bkey", "")), count=1),
                            "count": 1,
                            "is_hvt": False,
                            "expires_t": self.sim_t + self.ROW_TTL_S,
                        })
                else:
                    grouped: Dict[Tuple[str, bool], List[dict]] = {}
                    for it in soldiers:
                        g_key = (str(it.get("bkey", "")), bool(it.get("collapse")))
                        grouped.setdefault(g_key, []).append(it)
                    for (bk, col_flag), grp in grouped.items():
                        cls_nm = str(grp[0].get("cls", "soldier"))
                        surf0 = str(grp[0].get("surface", "")) if len(grp) == 1 else ""
                        self._append_event({
                            "id": self._next_seq(),
                            "team": t_up,
                            "attacker": str(attacker_ru),
                            "weapon": str(weapon),
                            "badge": ("ОБРУШ." if col_flag else "НАКРЫТИЕ"),
                            "victim": format_victim_label(cls_nm, surf0, bk, count=len(grp)),
                            "count": len(grp),
                            "is_hvt": False,
                            "expires_t": self.sim_t + self.ROW_TTL_S,
                        })

            if t_up == "FRIENDLY" and sv["kills"] >= 2 and sv["kills"] > sv["best_streak"]:
                sv["best_streak"] = sv["kills"]
                t_en, t_ru = streak_tier(sv["kills"])
                src_ru = f"ЗАЛП Д-30 #{sid}" if k_up == "ARTY" else f"ЗАЛП РОЯ FPV #{sid}"
                self.streak_banner = {
                    "seq": self._next_seq(),
                    "tier_en": t_en,
                    "tier_ru": t_ru,
                    "kills": int(sv["kills"]),
                    "kind": k_up,
                    "source_ru": src_ru,
                    "breakdown_ru": self.format_breakdown(sv["by_cls"]),
                    "expires_t": self.sim_t + self.STREAK_TTL_S,
                }

        if sv["resolved_units"] >= sv["total_units"] and (not sv["done"]):
            sv["done"] = True
            hold_s = self.SALVO_HOLD_DONE_S if (sv["kills"] > 0 or sv["lost_aa"] > 0) else self.SALVO_HOLD_ZERO_S
            sv["expires_t"] = self.sim_t + hold_s

    def record_direct_kill(
        self,
        attacker_ru: str,
        weapon: str,
        victim_cls: str,
        victim_label_override: str = "",
        team: str = "FRIENDLY",
        badge: str = "",
        is_hvt: bool = False,
    ) -> None:
        t_up = "ENEMY" if str(team).upper() == "ENEMY" else "FRIENDLY"
        v_lbl = victim_label_override or format_victim_label(str(victim_cls), "", "", count=1)
        self._append_event({
            "id": self._next_seq(),
            "team": t_up,
            "attacker": str(attacker_ru),
            "weapon": str(weapon),
            "badge": str(badge or ""),
            "victim": v_lbl,
            "count": 1,
            "is_hvt": bool(is_hvt or (str(victim_cls) in HVT_SET)),
            "expires_t": self.sim_t + self.ROW_TTL_S,
        })

        if t_up == "ENEMY":
            self.totals["lost_drones"] += 1
            return

        self.totals["all"] += 1
        self.totals["ak"] += 1
        v_str = str(victim_cls)
        if v_str == "ENEMY_FPV":
            self.totals["fpv_downed"] += 1
        elif v_str == "ENEMY_MOTHERSHIP":
            self.totals["mothership_downed"] += 1
        if self.sim_t <= self._direct_streak_until:
            self._direct_streak_count += 1
        else:
            self._direct_streak_count = 1
            self._direct_by_cls = {}
        self._direct_streak_until = self.sim_t + 5.0
        self._direct_by_cls[str(victim_cls)] = int(self._direct_by_cls.get(str(victim_cls), 0)) + 1

        if self._direct_streak_count >= 2:
            t_en, t_ru = streak_tier(self._direct_streak_count)
            self.streak_banner = {
                "seq": self._next_seq(),
                "tier_en": t_en,
                "tier_ru": t_ru,
                "kills": int(self._direct_streak_count),
                "kind": "AK",
                "source_ru": str(attacker_ru),
                "breakdown_ru": self.format_breakdown(self._direct_by_cls),
                "expires_t": self.sim_t + self.STREAK_TTL_S,
            }

    def hud_dict(self) -> dict:
        now = self.sim_t
        rows_out = [
            {
                "id": int(ev["id"]),
                "team": ev["team"],
                "attacker": ev["attacker"],
                "weapon": ev["weapon"],
                "badge": ev["badge"],
                "victim": ev["victim"],
                "count": int(ev["count"]),
                "is_hvt": bool(ev["is_hvt"]),
                "rem_s": round(max(0.0, ev["expires_t"] - now), 2),
            }
            for ev in self.events[-self.MAX_HUD_ROWS:]
            if ev["expires_t"] > now
        ]

        best_by_kind: Dict[str, dict] = {}
        for k_up in ("ARTY", "FPV"):
            cands = [sv for sv in self.salvos.values() if sv["kind"] == k_up]
            if not cands:
                continue
            active_c = [sv for sv in cands if not sv["done"]]
            if active_c:
                chosen = max(active_c, key=lambda sv: (sv["started_t"], sv["id"]))
            else:
                nonzero = [sv for sv in cands if sv["kills"] > 0 or sv["lost_aa"] > 0]
                pool = nonzero if nonzero else cands
                chosen = max(pool, key=lambda sv: (sv["updated_t"], sv["kills"], sv["id"]))
            best_by_kind[k_up] = chosen

        ordered_salvos = sorted(best_by_kind.values(), key=lambda sv: (sv["updated_t"], sv["id"]), reverse=True)
        salvos_out = [
            {
                "key": sv["key"],
                "kind": sv["kind"],
                "team": sv.get("team", "FRIENDLY"),
                "id": int(sv["id"]),
                "stage_ru": sv["stage_ru"],
                "resolved": min(int(sv["resolved_units"]), int(sv["total_units"])),
                "total": int(sv["total_units"]),
                "done": bool(sv["done"]),
                "kills": int(sv["kills"]),
                "damaged": int(sv["damaged"]),
                "suppressed": int(sv["suppressed"]),
                "lost_aa": int(sv["lost_aa"]),
                "breakdown_ru": self.format_breakdown(sv["by_cls"]),
                "rem_s": round(max(0.0, sv["expires_t"] - now), 1),
            }
            for sv in ordered_salvos
        ]

        streak_out = None
        if self.streak_banner is not None and self.streak_banner["expires_t"] > now:
            streak_out = dict(self.streak_banner)
            streak_out["rem_s"] = round(max(0.0, self.streak_banner["expires_t"] - now), 2)
            streak_out.pop("expires_t", None)

        return {
            "rows": rows_out,
            "salvos": salvos_out,
            "streak": streak_out,
            "totals": dict(self.totals),
        }
