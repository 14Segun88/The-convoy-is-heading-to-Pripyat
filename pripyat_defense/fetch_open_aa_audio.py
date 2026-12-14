# -*- coding: utf-8 -*-
"""
CC0 1.0 Open-Source Anti-Aircraft (23mm ZU-23 & 20mm Vulcan), Tracer Whiz & NPC AK-47 Audio Pipeline
(`fetch_open_aa_audio.py`):
  - Downloads real studio/field CC0 1.0 recordings from Internet Archive
    (`Red_Library_Guns_Artillery` & `SSE_Library_GUNS`) into
    `D:/AirSim_UE4/StalkerPripyat2009/raw_cc0_audio/aa_cc0/` and batch-decodes via
    Blender `aud` into 44.1 kHz 16-bit stereo PCM.
  - ZERO synthetic sine waves or monotonous single-slice comb pasting.
  - Masters 8 crisp, non-clipping 44.1 kHz 16-bit stereo WAVs into
    `D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ak47_kit/`:
      * SFX_AA_ZU23_Burst_Close.wav  (+ SFX_AA_Autocannon_Burst.wav alias)
      * SFX_AA_ZU23_Burst_Far.wav
      * SFX_AA_Vulcan_Burst_Close.wav
      * SFX_AA_Vulcan_Burst_Far.wav
      * SFX_AA_Tracer_Whiz.wav
      * SFX_AA_Reload_Clank.wav
      * SFX_AK47_NPC_Burst_Close.wav
      * SFX_AK47_NPC_Burst_Far.wav
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import wave

import numpy as np

SR = 44100
RAW_ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\raw_cc0_audio")
RAW_AA_DIR = RAW_ROOT / "aa_cc0"
DECODED_DIR = RAW_ROOT / "_decoded44k"
AK_KIT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit")
BLENDER_EXE = r"D:\Blender\blender.exe"

ARCHIVE_AA_SOURCES = [
    {
        "key": "red_auto_arty",
        "filename": "R12-33-Large_Automatic_Artillery.wav",
        "url": "https://archive.org/download/Red_Library_Guns_Artillery/" + urllib.parse.quote("R12-33-Large Automatic Artillery.wav"),
    },
    {
        "key": "red_large_small_guns",
        "filename": "R30-05-Large_and_Small_Guns_Firing.wav",
        "url": "https://archive.org/download/Red_Library_Guns_Artillery/" + urllib.parse.quote("R30-05-Large and Small Guns Firing.wav"),
    },
    {
        "key": "sse_50cal",
        "filename": "GUNAuto_50_cal_Browning_machine_gun_CS_USC.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/AUTOMATIC/" + urllib.parse.quote("GUNAuto_50 cal Browning machine gun_CS_USC.wav"),
    },
    {
        "key": "sse_large_mg",
        "filename": "GUNAuto_Large_machine_gun_CS_USC.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/AUTOMATIC/" + urllib.parse.quote("GUNAuto_Large machine gun_CS_USC.wav"),
    },
    {
        "key": "sse_mg_echo",
        "filename": "GUNAuto_Machine_gun_bursts_with_echo_CS_USC.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/AUTOMATIC/" + urllib.parse.quote("GUNAuto_Machine gun bursts with echo_CS_USC.wav"),
    },
    {
        "key": "sse_50cal_receiving",
        "filename": "GUNAuto_On_the_receiving_end_of_a_50_cal_Browning_CS_USC.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/AUTOMATIC/" + urllib.parse.quote("GUNAuto_On the receiving end of a 50 cal Browning_CS_USC.wav"),
    },
    {
        "key": "sse_gatling",
        "filename": "GUNAntq_Gatling_gun_fire_CS_USC.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/ANTIQUE/" + urllib.parse.quote("GUNAntq_Gatling gun fire_CS_USC.wav"),
    },
    {
        "key": "sse_active_rifle",
        "filename": "GUNRif_Active_rifle_fire_CS_USC.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/RIFLE/" + urllib.parse.quote("GUNRif_Active rifle fire_CS_USC.wav"),
    },
    {
        "key": "sse_rifle_bullets_fly",
        "filename": "GUNRif_Rifle_bullets_flying_over_and_hitting_objects_CS_USC.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/RIFLE/" + urllib.parse.quote("GUNRif_Rifle bullets flying over and hitting objects_CS_USC.wav"),
    },
]


def _is_valid_riff_wav(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 16384:
        return False
    try:
        with path.open("rb") as f:
            hdr = f.read(12)
        return hdr[:4] == b"RIFF" and hdr[8:12] == b"WAVE"
    except Exception:
        return False


def _download_one(src: dict) -> dict:
    dst = RAW_AA_DIR / src["filename"]
    if _is_valid_riff_wav(dst):
        return {"key": src["key"], "file": str(dst), "cached": True, "bytes": dst.stat().st_size}

    last_err = None
    for attempt in range(1, 3):
        try:
            req = urllib.request.Request(src["url"], headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=35) as resp:
                data = resp.read()
            if len(data) < 16384 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
                raise RuntimeError(f"Invalid WAV ({len(data)} bytes) from {src['url']}")
            dst.write_bytes(data)
            return {"key": src["key"], "file": str(dst), "cached": False, "bytes": len(data)}
        except Exception as exc:
            last_err = exc
            time.sleep(1.2 * attempt)
    raise RuntimeError(f"Failed downloading {src['url']}: {last_err}")


def _batch_decode_via_blender(files: list[Path]) -> None:
    todo: list[tuple[str, str]] = []
    for p in files:
        wav44 = DECODED_DIR / f"{p.stem}_44k.wav"
        if (not wav44.exists()) or wav44.stat().st_size < 4096 or wav44.stat().st_mtime < p.stat().st_mtime:
            todo.append((str(p), str(wav44)))
    if not todo:
        return
    if not os.path.exists(BLENDER_EXE):
        raise RuntimeError(f"Missing Blender executable at {BLENDER_EXE}")

    expr = (
        "import wave, numpy as np, aud\n"
        f"pairs = {todo!r}\n"
        "for src, dst in pairs:\n"
        "    snd = aud.Sound(src).resample(44100, False).rechannel(2)\n"
        "    arr = np.asarray(snd.data(), dtype=np.float32)\n"
        "    if arr.ndim == 1:\n"
        "        arr = np.stack([arr, arr], axis=1)\n"
        "    elif arr.shape[1] == 1:\n"
        "        arr = np.concatenate([arr, arr], axis=1)\n"
        "    elif arr.shape[1] > 2:\n"
        "        arr = arr[:, :2]\n"
        "    pcm = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)\n"
        "    with wave.open(dst, 'wb') as wf:\n"
        "        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(44100); wf.writeframes(pcm.tobytes())\n"
        "print('BLENDER_AA_DECODED_OK=' + str(len(pairs)), flush=True)\n"
    )
    script_p = DECODED_DIR / "_decode_aa_batch.py"
    script_p.write_text(expr, encoding="utf-8")
    subprocess.run([BLENDER_EXE, "-b", "--python", str(script_p)], check=True)


def _read_wav_st(path: Path) -> np.ndarray:
    if not path.exists():
        return np.zeros((0, 2), dtype=np.float32)
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2 or sr != SR or ch != 2 or not raw:
        raise RuntimeError(f"Unexpected decoded WAV format in {path}: ch={ch} sr={sr} sw={sw}")
    return (np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0).reshape(-1, 2)


def _load_src(raw_path: Path) -> np.ndarray:
    wav44 = DECODED_DIR / f"{raw_path.stem}_44k.wav"
    if not wav44.exists():
        _batch_decode_via_blender([raw_path])
    return _read_wav_st(wav44)


def _resamp(st: np.ndarray, ratio: float) -> np.ndarray:
    if len(st) < 4 or abs(ratio - 1.0) < 1e-4:
        return st.copy()
    n_out = max(4, int(round(len(st) * ratio)))
    xp = np.linspace(0.0, 1.0, len(st), endpoint=True)
    xq = np.linspace(0.0, 1.0, n_out, endpoint=True)
    l = np.interp(xq, xp, st[:, 0])
    r = np.interp(xq, xp, st[:, 1])
    return np.stack([l, r], axis=1).astype(np.float32)


def _fft_bp(st: np.ndarray, lo_hz: float, hi_hz: float) -> np.ndarray:
    if len(st) < 16:
        return st.copy()
    n = len(st)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    mask = np.ones_like(freqs, dtype=np.float32)
    if lo_hz > 1.0:
        mask *= np.clip((freqs - lo_hz * 0.5) / max(1.0, lo_hz * 0.6), 0.0, 1.0)
    if hi_hz < SR * 0.49:
        mask *= np.clip((hi_hz * 1.30 - freqs) / max(1.0, hi_hz * 0.42), 0.0, 1.0)
    out = np.empty_like(st)
    for ch in range(2):
        out[:, ch] = np.fft.irfft(np.fft.rfft(st[:, ch]) * mask, n=n)
    return out


def _extract_loudest_window(st: np.ndarray, dur_s: float, min_gap_s: float = 0.0, after_s: float = 0.0) -> np.ndarray:
    if len(st) == 0:
        return st
    i_start = min(len(st) - 1, max(0, int(after_s * SR)))
    sub = st[i_start:]
    k = min(len(sub), max(256, int(dur_s * SR)))
    if len(sub) <= k:
        return sub.copy()
    env = np.max(np.abs(sub), axis=1)
    win = min(len(env), max(128, int(0.08 * SR)))
    cs = np.cumsum(np.insert(env * env, 0, 0.0))
    rms = np.sqrt(np.maximum(0.0, (cs[win:] - cs[:-win]) / float(win)))
    # Pick loudest active transient cluster with slight pre-roll (12 ms)
    pk_i = int(np.argmax(rms))
    thr = float(rms[pk_i]) * 0.45
    hits = np.flatnonzero(rms[max(0, pk_i - int(0.35 * SR)) : pk_i + 1] >= thr)
    local_on = max(0, (pk_i - int(0.35 * SR) + int(hits[0])) if len(hits) else pk_i)
    i0 = max(0, local_on - int(0.012 * SR))
    if i0 + k > len(sub):
        i0 = max(0, len(sub) - k)
    return sub[i0 : i0 + k].copy()


def _find_peaks(st: np.ndarray, min_spacing_s: float = 0.25, rel_thresh: float = 0.28) -> list[int]:
    env = np.max(np.abs(st), axis=1)
    pk = float(np.max(env)) if len(env) else 0.0
    if pk <= 1e-6:
        return [0]
    sp = int(min_spacing_s * SR)
    cand = np.flatnonzero(env >= pk * rel_thresh)
    peaks: list[int] = []
    idx = 0
    while idx < len(cand):
        s = int(cand[idx])
        lpk = s + int(np.argmax(env[s : min(len(env), s + sp)]))
        peaks.append(lpk)
        while idx < len(cand) and cand[idx] < lpk + sp:
            idx += 1
    return peaks or [int(np.argmax(env))]


def _place(dst: np.ndarray, src: np.ndarray, t0_s: float, gain: float = 1.0, pan_l: float = 1.0, pan_r: float = 1.0, fi_ms: float = 4.0, fo_ms: float = 30.0) -> None:
    if len(src) == 0:
        return
    i0 = max(0, int(round(t0_s * SR)))
    if i0 >= len(dst):
        return
    n = min(len(src), len(dst) - i0)
    if n <= 16:
        return
    seg = src[:n].copy()
    fi = min(n // 4, int(fi_ms * 0.001 * SR))
    fo = min(n // 3, int(fo_ms * 0.001 * SR))
    if fi > 1:
        seg[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    if fo > 1:
        seg[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
    dst[i0 : i0 + n, 0] += seg[:, 0] * (gain * pan_l)
    dst[i0 : i0 + n, 1] += seg[:, 1] * (gain * pan_r)


def _master_save(path: Path, st: np.ndarray, drive: float = 1.45, target_peak: float = 0.90) -> dict:
    st = st.astype(np.float32)
    st = st - np.mean(st, axis=0, keepdims=True)
    fi = min(len(st) // 6, int(0.004 * SR))
    fo = min(len(st) // 3, int(0.055 * SR))
    if fi > 2:
        st[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    if fo > 2:
        st[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
    pk0 = float(np.max(np.abs(st))) if len(st) else 0.0
    if pk0 > 1e-6:
        st = st / pk0
    shaped = np.tanh(st * float(drive)) / np.tanh(float(drive))
    pk = float(np.max(np.abs(shaped))) if len(shaped) else 0.0
    if pk > 1e-6:
        shaped = shaped * (float(target_peak) / pk)
    pcm = np.clip(np.round(shaped * 32767.0), -32767, 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    rms = float(np.sqrt(np.mean(shaped ** 2))) if len(shaped) else 0.0
    sp = np.abs(np.fft.rfft(shaped[:, 0]))
    fr = np.fft.rfftfreq(len(shaped), d=1.0 / SR)
    centroid = float(np.sum(fr * sp) / max(1e-9, np.sum(sp)))
    return {
        "file": str(path),
        "dur_s": len(shaped) / float(SR),
        "rms": rms,
        "peak": float(np.max(np.abs(shaped))),
        "centroid_hz": centroid,
    }


def build_all() -> list:
    RAW_AA_DIR.mkdir(parents=True, exist_ok=True)
    DECODED_DIR.mkdir(parents=True, exist_ok=True)
    AK_KIT_DIR.mkdir(parents=True, exist_ok=True)

    with ThreadPoolExecutor(max_workers=4) as ex:
        dl = list(ex.map(_download_one, ARCHIVE_AA_SOURCES))
    for item in dl:
        tag = "CACHED" if item["cached"] else "DOWNLOADED"
        print(f"[{tag}] {item['key']:22s} ({item['bytes']} bytes)", flush=True)

    (RAW_AA_DIR / "LICENSES_AA_CC0.json").write_text(
        json.dumps(ARCHIVE_AA_SOURCES, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    raw_paths = [RAW_AA_DIR / s["filename"] for s in ARCHIVE_AA_SOURCES]
    _batch_decode_via_blender(raw_paths)

    r_auto_arty = _load_src(RAW_AA_DIR / "R12-33-Large_Automatic_Artillery.wav")
    r_50cal = _load_src(RAW_AA_DIR / "GUNAuto_50_cal_Browning_machine_gun_CS_USC.wav")
    r_lmg = _load_src(RAW_AA_DIR / "GUNAuto_Large_machine_gun_CS_USC.wav")
    r_mg_echo = _load_src(RAW_AA_DIR / "GUNAuto_Machine_gun_bursts_with_echo_CS_USC.wav")
    r_50_recv = _load_src(RAW_AA_DIR / "GUNAuto_On_the_receiving_end_of_a_50_cal_Browning_CS_USC.wav")
    r_gatling = _load_src(RAW_AA_DIR / "GUNAntq_Gatling_gun_fire_CS_USC.wav")
    r_act_rif = _load_src(RAW_AA_DIR / "GUNRif_Active_rifle_fire_CS_USC.wav")
    r_rif_fly = _load_src(RAW_AA_DIR / "GUNRif_Rifle_bullets_flying_over_and_hitting_objects_CS_USC.wav")

    ak_raw = _read_wav_st(DECODED_DIR / "ak47_44k.wav")
    clip1 = _read_wav_st(DECODED_DIR / "clipload1_44k.wav")
    clip2 = _read_wav_st(DECODED_DIR / "clipload2_44k.wav")
    eqclk = _read_wav_st(DECODED_DIR / "equipmentclicks_44k.wav")
    metal = _read_wav_st(DECODED_DIR / "bfh1_metal_falling_02_44k.wav")
    gunrel = _read_wav_st(DECODED_DIR / "gunreload1_44k.wav")

    report = []

    # 1) ZU-23 Twin 23mm Autocannon Burst Close (~1.60s): real R12-33 auto-arty punch + .50cal Browning supersonic crack
    zu_base = _extract_loudest_window(r_auto_arty, 1.35)
    zu_50 = _extract_loudest_window(r_50cal, 1.25)
    zu_echo = _extract_loudest_window(r_mg_echo, 1.15)
    zu_c = np.zeros((int(1.60 * SR), 2), dtype=np.float32)
    _place(zu_c, _fft_bp(zu_base, 110.0, 14500.0), 0.0, gain=0.68, pan_l=1.0, pan_r=0.95)
    _place(zu_c, _fft_bp(zu_50, 260.0, 15000.0), 0.006, gain=1.35, pan_l=0.94, pan_r=1.0)
    _place(zu_c, _fft_bp(zu_echo, 300.0, 7400.0), 0.14, gain=0.40, pan_l=0.80, pan_r=1.0)
    report.append(("SFX_AA_ZU23_Burst_Close", _master_save(AK_KIT_DIR / "SFX_AA_ZU23_Burst_Close.wav", zu_c, drive=1.50, target_peak=0.91)))
    shutil.copyfile(str(AK_KIT_DIR / "SFX_AA_ZU23_Burst_Close.wav"), str(AK_KIT_DIR / "SFX_AA_Autocannon_Burst.wav"))

    # 2) ZU-23 Distant Rolling Burst (~1.75s): real distant autocannon decay across urban blocks
    zu_f = np.zeros((int(1.75 * SR), 2), dtype=np.float32)
    _place(zu_f, _fft_bp(zu_c, 55.0, 3400.0), 0.0, gain=0.95)
    _place(zu_f, _fft_bp(zu_echo, 90.0, 2600.0), 0.18, gain=0.55, pan_l=1.0, pan_r=0.82)
    report.append(("SFX_AA_ZU23_Burst_Far", _master_save(AK_KIT_DIR / "SFX_AA_ZU23_Burst_Far.wav", zu_f, drive=1.45, target_peak=0.84)))

    # 3) M134/M61 Vulcan Rotary Cannon Close (~1.25s): real high-ROF Gatling + heavy MG tear (zero sine hum!)
    gat_burst = _extract_loudest_window(r_gatling, 1.05)
    lmg_burst = _extract_loudest_window(r_lmg, 1.05)
    vul_c = np.zeros((int(1.25 * SR), 2), dtype=np.float32)
    _place(vul_c, _fft_bp(_resamp(gat_burst, 0.78), 95.0, 14000.0), 0.0, gain=0.95, pan_l=0.96, pan_r=1.0)
    _place(vul_c, _fft_bp(lmg_burst, 75.0, 12500.0), 0.015, gain=0.68, pan_l=1.0, pan_r=0.94)
    _place(vul_c, _fft_bp(zu_echo[: int(0.85 * SR)], 120.0, 4800.0), 0.12, gain=0.28)
    report.append(("SFX_AA_Vulcan_Burst_Close", _master_save(AK_KIT_DIR / "SFX_AA_Vulcan_Burst_Close.wav", vul_c, drive=1.55, target_peak=0.90)))

    # 4) Vulcan Distant Brrrt (~1.35s)
    vul_f = np.zeros((int(1.35 * SR), 2), dtype=np.float32)
    _place(vul_f, _fft_bp(vul_c, 70.0, 3600.0), 0.0, gain=0.92)
    _place(vul_f, _fft_bp(vul_c[:, ::-1], 80.0, 2400.0), 0.14, gain=0.36)
    report.append(("SFX_AA_Vulcan_Burst_Far", _master_save(AK_KIT_DIR / "SFX_AA_Vulcan_Burst_Far.wav", vul_f, drive=1.48, target_peak=0.83)))

    # 5) Supersonic Tracer Whiz / Crack (~0.75s): real .50 cal & rifle bullet flyby (zero sine sweep!)
    wh_50 = _extract_loudest_window(r_50_recv, 0.65)
    wh_rif = _extract_loudest_window(r_rif_fly, 0.65)
    whiz = np.zeros((int(0.75 * SR), 2), dtype=np.float32)
    _place(whiz, _fft_bp(wh_50, 180.0, 14000.0), 0.0, gain=0.92, pan_l=1.05, pan_r=0.72)
    _place(whiz, _fft_bp(wh_rif, 240.0, 13500.0), 0.04, gain=0.84, pan_l=0.72, pan_r=1.05)
    report.append(("SFX_AA_Tracer_Whiz", _master_save(AK_KIT_DIR / "SFX_AA_Tracer_Whiz.wav", whiz, drive=1.40, target_peak=0.86)))

    # 6) AA Ammo-Box / Breech Metallic Reload Clank (~1.45s)
    rel_c = np.zeros((int(1.45 * SR), 2), dtype=np.float32)
    _place(rel_c, _fft_bp(metal[: int(0.55 * SR)], 120.0, 9500.0), 0.02, gain=0.92, pan_l=1.0, pan_r=0.78)
    _place(rel_c, clip1[: int(0.45 * SR)], 0.28, gain=0.88, pan_l=0.82, pan_r=1.0)
    _place(rel_c, clip2[: int(0.45 * SR)], 0.72, gain=0.92, pan_l=1.0, pan_r=0.86)
    _place(rel_c, gunrel[-int(0.42 * SR) :] if len(gunrel) > int(0.42 * SR) else eqclk[: int(0.42 * SR)], 0.96, gain=0.88)
    report.append(("SFX_AA_Reload_Clank", _master_save(AK_KIT_DIR / "SFX_AA_Reload_Clank.wav", rel_c, drive=1.42, target_peak=0.86)))

    # 7) Crisp Close/Mid NPC AK-47 3-Round Outdoor Burst (~1.05s) using distinct live-fire shot peaks
    pks = _find_peaks(ak_raw, min_spacing_s=0.25, rel_thresh=0.28)
    rif_layer = _extract_loudest_window(r_act_rif, 0.85)
    ak_close = np.zeros((int(1.05 * SR), 2), dtype=np.float32)
    for k in range(3):
        p_idx = pks[k % len(pks)]
        i0 = max(0, p_idx - int(0.008 * SR))
        seg = ak_raw[i0 : i0 + int(0.42 * SR)]
        _place(ak_close, _fft_bp(seg, 75.0, 12500.0), k * 0.105, gain=0.98)
    _place(ak_close, _fft_bp(rif_layer[: int(0.55 * SR)], 140.0, 9500.0), 0.02, gain=0.45)
    _place(ak_close, _fft_bp(zu_echo[: int(0.45 * SR)], 180.0, 4200.0), 0.18, gain=0.22)
    report.append(("SFX_AK47_NPC_Burst_Close", _master_save(AK_KIT_DIR / "SFX_AK47_NPC_Burst_Close.wav", ak_close, drive=1.42, target_peak=0.88)))

    # 8) Distant NPC AK-47 3-Round Burst (~1.15s) preserving crack & urban slapback
    ak_far = np.zeros((int(1.15 * SR), 2), dtype=np.float32)
    _place(ak_far, _fft_bp(ak_close, 95.0, 4400.0), 0.0, gain=0.92)
    _place(ak_far, _fft_bp(zu_echo[: int(0.55 * SR)], 150.0, 3200.0), 0.24, gain=0.38)
    report.append(("SFX_AK47_NPC_Burst_Far", _master_save(AK_KIT_DIR / "SFX_AK47_NPC_Burst_Far.wav", ak_far, drive=1.40, target_peak=0.82)))

    min_centroids = {
        "SFX_AA_ZU23_Burst_Close": 1650.0,
        "SFX_AA_Vulcan_Burst_Close": 1800.0,
        "SFX_AK47_NPC_Burst_Close": 2100.0,
    }
    for name, r in report:
        min_c = min_centroids.get(name, 800.0)
        ok = (
            (0.025 < r["rms"] < 0.48)
            and (0.60 <= r["peak"] <= 0.95)
            and (r["dur_s"] >= 0.45)
            and (r["centroid_hz"] >= min_c)
        )
        print(
            f"[{'OK' if ok else 'BAD'}] {Path(r['file']).name:30s} dur={r['dur_s']:.2f}s rms={r['rms']:.4f} peak={r['peak']:.4f} centroid={r['centroid_hz']:.0f}Hz",
            flush=True,
        )
        if not ok:
            raise RuntimeError(f"AA Audio QA failed ({name}): {r}")
    print(f"AA_CC0_AUDIO_OK=1 count={len(report)}", flush=True)
    return report


if __name__ == "__main__":
    build_all()
