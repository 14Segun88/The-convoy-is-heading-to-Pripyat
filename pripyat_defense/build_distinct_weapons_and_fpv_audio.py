# -*- coding: utf-8 -*-
"""
Distinct CC0 Weapon & Terrifying 3D FPV/Mothership Audio Builder (`build_distinct_weapons_and_fpv_audio.py`):
Builds 1-channel MONO 44.1 kHz 16-bit PCM WAVs from cached CC0 Internet Archive / Wikimedia / Freesound recordings:
  1. SFX_FPV_Terrifying_Loop.wav    (~2.80 s) - 4-motor aggressive brushless quadcopter buzz + PID warble (seamless loop)
  2. SFX_FPV_Dive_Scream.wav        (~0.95 s) - Rising terminal dive shriek (1.30x -> 1.92x pitch ramp)
  3. SFX_Mothership_Heavy_Loop.wav  (~3.20 s) - Deep heavy hexacopter/octocopter carrier drone thrum (seamless loop)
  4. SFX_AK47_NPC_Burst_Close/Far   (~0.36 s / ~0.56 s) - Crisp single 7.62x39 AK-47 round
  5. SFX_AA_PickupHMG_Close/Far     (~0.45 s / ~0.68 s) - Heavy 12.7/14.5mm DShK/Browning single round
  6. SFX_AA_ZU23_Burst_Close/Far    (~0.54 s / ~0.88 s) - Twin-barrel 23mm ZU-23 cannon blast (double breech 18 ms)
  7. SFX_AA_Vulcan_Burst_Close/Far  (~0.98 s / ~1.22 s) - Continuous 3,950 RPM (65.8 Hz) M134/Vulcan rotary brrrt + barrel spin-down

Writes to BOTH `ue4_ready/ak47_kit/` and `ue4_ready/audio/` so UE4 picks up all sounds cleanly.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import urllib.parse
import urllib.request
import wave

import numpy as np

SR = 44100
RAW_ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\raw_cc0_audio")
DEC_MAIN = RAW_ROOT / "_decoded44k"
DEC_RECON = RAW_ROOT / "recon_drone" / "_decoded44k"
READY_ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready")
OUT_AK = READY_ROOT / "ak47_kit"
OUT_AUD = READY_ROOT / "audio"
BLENDER_EXE = r"D:\Blender\blender.exe"


def _read_mono(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2 or not raw:
        return np.zeros(0, dtype=np.float32)
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch >= 2:
        n = (len(pcm) // ch) * ch
        mono = pcm[:n].reshape(-1, ch).mean(axis=1)
    else:
        mono = pcm
    if sr != SR and len(mono) > 16:
        n_out = max(16, int(round(len(mono) * SR / float(sr))))
        xp = np.arange(len(mono), dtype=np.float32)
        xi = np.linspace(0.0, len(mono) - 1, n_out, dtype=np.float32)
        mono = np.interp(xi, xp, mono).astype(np.float32)
    return mono.astype(np.float32)


def _write_mono_wav(path: Path, mono: np.ndarray) -> dict:
    arr = np.clip(mono.astype(np.float32), -0.99, 0.99)
    pcm = np.clip(np.round(arr * 32767.0), -32767, 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    rms = float(np.sqrt(np.mean(arr * arr))) if len(arr) else 0.0
    sp = np.abs(np.fft.rfft(arr))
    fr = np.fft.rfftfreq(len(arr), d=1.0 / SR)
    cent = float(np.sum(fr * sp) / max(1e-9, np.sum(sp)))
    return {"file": path.name, "ch": 1, "dur_s": len(arr) / float(SR), "rms": rms, "cent_hz": cent}


def _lp(sig: np.ndarray, cutoff_hz: float) -> np.ndarray:
    n = len(sig)
    if n < 16:
        return sig.copy()
    fr = np.fft.rfftfreq(n, d=1.0 / SR)
    h = 1.0 / (1.0 + np.power(fr / max(20.0, cutoff_hz), 4))
    return np.fft.irfft(np.fft.rfft(sig) * h, n=n).astype(np.float32)


def _hp(sig: np.ndarray, cutoff_hz: float) -> np.ndarray:
    return sig - _lp(sig, cutoff_hz)


def _bp(sig: np.ndarray, lo_hz: float, hi_hz: float) -> np.ndarray:
    return _lp(_hp(sig, lo_hz), hi_hz)


def _resample_var(sig: np.ndarray, rate_arr: np.ndarray) -> np.ndarray:
    if len(sig) < 8:
        return sig.copy()
    pos = np.cumsum(rate_arr).astype(np.float64)
    pos = pos - pos[0]
    mask = pos < (len(sig) - 1.5)
    pos = pos[mask]
    if len(pos) < 8:
        return sig.copy()
    idx = np.arange(len(sig), dtype=np.float64)
    return np.interp(pos, idx, sig.astype(np.float64)).astype(np.float32)


def _resample_fixed(sig: np.ndarray, rate: float) -> np.ndarray:
    if len(sig) < 8 or abs(rate - 1.0) < 1e-4:
        return sig.copy()
    n_out = max(16, int(round(len(sig) / rate)))
    xp = np.arange(len(sig), dtype=np.float64)
    xq = np.linspace(0.0, len(sig) - 1.001, n_out, dtype=np.float64)
    return np.interp(xq, xp, sig.astype(np.float64)).astype(np.float32)


def _add_taps(sig: np.ndarray, taps: list[tuple[float, float, float]]) -> np.ndarray:
    out = sig.copy()
    for d_s, g, lp_hz in taps:
        sh = int(round(d_s * SR))
        if sh <= 0 or sh >= len(sig):
            continue
        wet = _lp(sig, lp_hz) if lp_hz < 18000.0 else sig
        out[sh:] += wet[: len(sig) - sh] * g
    return out


def _master_oneshot(sig: np.ndarray, drive: float = 1.35, target_peak: float = 0.90, fi_ms: float = 1.5, fo_ms: float = 45.0) -> np.ndarray:
    s = sig.astype(np.float32)
    s = s - float(np.mean(s))
    fi = min(len(s) // 6, max(2, int(fi_ms * 0.001 * SR)))
    fo = min(len(s) // 2, max(8, int(fo_ms * 0.001 * SR)))
    s[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    s[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
    pk = float(np.max(np.abs(s))) if len(s) else 0.0
    if pk > 1e-6:
        s = np.tanh((s / pk) * drive) / np.tanh(drive)
        s *= target_peak / max(1e-6, float(np.max(np.abs(s))))
    return s.astype(np.float32)


def _extract_shot_peaks(sig: np.ndarray, min_spacing_s: float = 0.20, rel_thresh: float = 0.28, win_s: float = 0.30, pre_ms: float = 4.0) -> list[np.ndarray]:
    if len(sig) < int(0.1 * SR):
        return []
    env = np.abs(sig)
    pk = float(np.max(env))
    if pk < 1e-5:
        return []
    sp = int(min_spacing_s * SR)
    pre = int(pre_ms * 0.001 * SR)
    wlen = int(win_s * SR)
    cands = np.flatnonzero(env >= pk * rel_thresh)
    slices: list[np.ndarray] = []
    idx = 0
    while idx < len(cands):
        s = int(cands[idx])
        lpk = s + int(np.argmax(env[s : min(len(env), s + int(0.04 * SR))]))
        i0 = max(0, lpk - pre)
        # Find local onset slightly before peak so attack is never clipped
        sub_pre = env[max(0, lpk - int(0.025 * SR)) : lpk + 1]
        if len(sub_pre) > 8:
            onset_rel = int(np.argmax(sub_pre >= float(env[lpk]) * 0.16))
            i0 = max(0, lpk - len(sub_pre) + 1 + onset_rel - pre)
        chunk = sig[i0 : min(len(sig), i0 + wlen)].copy()
        if len(chunk) >= int(0.06 * SR):
            fo = min(len(chunk) // 3, int(0.028 * SR))
            chunk[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
            chunk[:min(len(chunk), 44)] *= np.linspace(0.0, 1.0, min(len(chunk), 44), dtype=np.float32)
            slices.append(chunk)
        while idx < len(cands) and cands[idx] < lpk + sp:
            idx += 1
    return slices


def _make_seamless_loop(sig: np.ndarray, dur_s: float, xfade_s: float = 0.35) -> np.ndarray:
    n_out = int(round(dur_s * SR))
    xf = int(round(xfade_s * SR))
    need = n_out + xf
    if len(sig) < need:
        reps = int(np.ceil(need / float(max(1, len(sig))))) + 1
        sig = np.tile(sig, reps)
    core = sig[:n_out].copy()
    tail = sig[n_out : n_out + xf].copy()
    w = np.linspace(0.0, 1.0, xf, dtype=np.float32)
    fa = np.sin(0.5 * np.pi * w)   # fade in start
    fb = np.cos(0.5 * np.pi * w)   # fade out tail
    core[:xf] = core[:xf] * fa + tail * fb
    core = core - float(np.mean(core))
    return core


def _try_download_37mm() -> Path | None:
    dst = RAW_ROOT / "aa_cc0" / "GUNArtl_squad_37mm.wav"
    dec = DEC_MAIN / "GUNArtl_squad_37mm_44k.wav"
    if dec.exists() and dec.stat().st_size > 16000:
        return dec
    if not dst.exists():
        url = "https://archive.org/download/SSE_Library_GUNS/" + urllib.parse.quote("ARTILLERY/GUNArtl_squad firing 37mm anti tank guns_CS_USC.wav")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=18) as resp:
                data = resp.read()
            if len(data) > 16384 and data[:4] == b"RIFF":
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(data)
        except Exception as exc:
            print(f"[INFO] 37mm optional download skipped ({exc}); using cached artillery CC0.")
            return None
    if dst.exists() and os.path.exists(BLENDER_EXE):
        try:
            expr = (
                "import wave, numpy as np, aud\n"
                f"snd = aud.Sound({str(dst)!r}).resample(44100, False).rechannel(2)\n"
                "arr = np.asarray(snd.data(), dtype=np.float32)\n"
                "if arr.ndim == 1: arr = np.stack([arr, arr], axis=1)\n"
                "elif arr.shape[1] == 1: arr = np.concatenate([arr, arr], axis=1)\n"
                "else: arr = arr[:, :2]\n"
                "pcm = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)\n"
                f"with wave.open({str(dec)!r}, 'wb') as wf:\n"
                "    wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(44100); wf.writeframes(pcm.tobytes())\n"
            )
            sp = DEC_MAIN / "_decode_37mm.py"
            sp.write_text(expr, encoding="utf-8")
            subprocess.run([BLENDER_EXE, "-b", "--python", str(sp)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if dec.exists():
                return dec
        except Exception as exc:
            print(f"[INFO] 37mm decode skipped ({exc}).")
    return None


def main() -> None:
    mavic = _read_mono(DEC_RECON / "mavic_hover_cc0_44k.wav")
    prop = _read_mono(DEC_RECON / "propeller_steady_44k.wav")
    servo_cam = _read_mono(DEC_RECON / "pocket_cam_servo_44k.wav")
    ak_raw = _read_mono(DEC_MAIN / "ak47_44k.wav")
    r_50 = _read_mono(DEC_MAIN / "GUNAuto_50_cal_Browning_machine_gun_CS_USC_44k.wav")
    r_lmg = _read_mono(DEC_MAIN / "GUNAuto_Large_machine_gun_CS_USC_44k.wav")
    r_mg_echo = _read_mono(DEC_MAIN / "GUNAuto_Machine_gun_bursts_with_echo_CS_USC_44k.wav")
    r_auto_arty = _read_mono(DEC_MAIN / "R12-33-Large_Automatic_Artillery_44k.wav")
    r_arty_gun = _read_mono(DEC_MAIN / "R12-38-Large_Artillery_Gun_44k.wav")
    r_37mm_path = _try_download_37mm()
    r_37mm = _read_mono(r_37mm_path) if r_37mm_path else np.zeros(0, dtype=np.float32)

    results = []

    def emit(name: str, mono: np.ndarray) -> None:
        info = _write_mono_wav(OUT_AK / name, mono)
        shutil.copy2(OUT_AK / name, OUT_AUD / name)
        results.append(info)

    # 1. SFX_FPV_Terrifying_Loop (~2.80s mono loop)
    # Use loudest aggressive section of mavic_hover (around 10..26s where rms=0.046)
    mv_hi = mavic[int(9.0 * SR) : int(28.0 * SR)] if len(mavic) > int(28.0 * SR) else mavic
    mv_hi = mv_hi / max(1e-4, float(np.sqrt(np.mean(mv_hi * mv_hi))))
    t_len = int(3.4 * SR)
    rates = (1.26, 1.31, 1.68, 1.75)
    fpv_sum = np.zeros(t_len, dtype=np.float32)
    for k, rt in enumerate(rates):
        seg = _resample_fixed(mv_hi, rt)
        off = (k * int(0.85 * SR)) % max(1, len(seg) - t_len)
        sl = seg[off : off + t_len]
        if len(sl) < t_len:
            sl = np.resize(seg, t_len)
        fpv_sum += sl * (0.28 if k < 2 else 0.24)
    # Add high-RPM prop-tip tear & subtle 9.2 Hz aggressive quadrotor warble
    tear = _bp(fpv_sum, 1150.0, 5200.0) * 0.55
    t_ax = np.arange(t_len, dtype=np.float32) / float(SR)
    pid_mod = 0.88 + 0.12 * np.sin(2.0 * np.pi * 9.2 * t_ax) * np.sin(2.0 * np.pi * 1.4 * t_ax)
    fpv_raw = _hp((fpv_sum + tear) * pid_mod, 185.0)
    fpv_loop = _make_seamless_loop(fpv_raw, dur_s=2.80, xfade_s=0.35)
    fpv_loop = np.tanh((fpv_loop / max(1e-4, float(np.max(np.abs(fpv_loop))))) * 1.55)
    fpv_loop *= 0.90 / max(1e-4, float(np.max(np.abs(fpv_loop))))
    emit("SFX_FPV_Terrifying_Loop.wav", fpv_loop)

    # 2. SFX_FPV_Dive_Scream (~0.95s rising terminal shriek)
    n_dive = int(0.95 * SR)
    rate_curve = np.linspace(1.30, 1.94, int(n_dive * 1.15), dtype=np.float64)
    d1 = _resample_var(mv_hi[: int(2.6 * SR)], rate_curve)[:n_dive]
    d2 = _resample_var(mv_hi[int(1.2 * SR) : int(3.8 * SR)], rate_curve * 1.07)[:n_dive]
    dive_len = min(len(d1), len(d2), n_dive)
    dive = _hp(d1[:dive_len] * 0.60 + d2[:dive_len] * 0.52, 220.0)
    dive *= np.linspace(0.62, 1.25, dive_len, dtype=np.float32)
    emit("SFX_FPV_Dive_Scream.wav", _master_oneshot(dive, drive=1.55, target_peak=0.92, fi_ms=15.0, fo_ms=35.0))

    # 3. SFX_Mothership_Heavy_Loop (~3.20s deep carrier hexacopter/octocopter thrum)
    pr_sub = _bp(_resample_fixed(prop, 0.82), 55.0, 900.0)
    mv_lo1 = _bp(_resample_fixed(mv_hi, 0.66), 85.0, 1800.0)
    mv_lo2 = _bp(_resample_fixed(mv_hi, 0.72), 110.0, 1600.0)
    m_len = int(3.9 * SR)
    m_mix = np.zeros(m_len, dtype=np.float32)
    for src, wt, sh_s in ((pr_sub, 0.55, 0.0), (mv_lo1, 0.42, 0.5), (mv_lo2, 0.36, 1.3)):
        sl = np.resize(src, m_len + int(sh_s * SR))[int(sh_s * SR) : int(sh_s * SR) + m_len]
        sl = sl / max(1e-4, float(np.sqrt(np.mean(sl * sl))))
        m_mix += sl * wt
    ms_loop = _make_seamless_loop(_bp(m_mix, 62.0, 2200.0), dur_s=3.20, xfade_s=0.45)
    ms_loop = np.tanh((ms_loop / max(1e-4, float(np.max(np.abs(ms_loop))))) * 1.35)
    ms_loop *= 0.86 / max(1e-4, float(np.max(np.abs(ms_loop))))
    emit("SFX_Mothership_Heavy_Loop.wav", ms_loop)

    # 4. AK-47 NPC Single-Shot Close & Far (7.62x39 sharp rifle crack)
    ak_shots = _extract_shot_peaks(ak_raw, min_spacing_s=0.25, rel_thresh=0.35, win_s=0.32, pre_ms=3.0)
    ak_one = ak_shots[0] if ak_shots else ak_raw[: int(0.32 * SR)]
    ak_close_buf = np.zeros(int(0.36 * SR), dtype=np.float32)
    ak_close_buf[: min(len(ak_one), len(ak_close_buf))] = ak_one[: min(len(ak_one), len(ak_close_buf))]
    ak_close_buf = _hp(ak_close_buf, 115.0) + _bp(ak_close_buf, 1400.0, 4800.0) * 0.42
    ak_close_buf = _add_taps(ak_close_buf, [(0.032, 0.24, 3400.0), (0.071, 0.13, 2300.0)])
    emit("SFX_AK47_NPC_Burst_Close.wav", _master_oneshot(ak_close_buf, drive=1.42, target_peak=0.89, fi_ms=1.0, fo_ms=42.0))

    ak_far_buf = np.zeros(int(0.56 * SR), dtype=np.float32)
    ak_far_buf[: min(len(ak_one), len(ak_far_buf))] = ak_one[: min(len(ak_one), len(ak_far_buf))]
    ak_far_buf = _bp(ak_far_buf, 140.0, 2200.0)
    ak_far_buf = _add_taps(ak_far_buf, [(0.075, 0.36, 1850.0), (0.165, 0.22, 1400.0), (0.280, 0.12, 980.0)])
    emit("SFX_AK47_NPC_Burst_Far.wav", _master_oneshot(ak_far_buf, drive=1.28, target_peak=0.82, fi_ms=2.0, fo_ms=70.0))

    # 5. Pickup HMG 12.7/14.5mm Single-Shot Close & Far (.50 cal resampled 0.85x for heavy chest thump)
    hmg_shots = _extract_shot_peaks(_resample_fixed(r_50, 0.85), min_spacing_s=0.14, rel_thresh=0.45, win_s=0.38, pre_ms=4.0)
    hmg_one = hmg_shots[min(1, len(hmg_shots) - 1)] if hmg_shots else _resample_fixed(r_50[: int(0.35 * SR)], 0.85)
    hmg_close = np.zeros(int(0.45 * SR), dtype=np.float32)
    hmg_close[: min(len(hmg_one), len(hmg_close))] = hmg_one[: min(len(hmg_one), len(hmg_close))]
    hmg_punch = _bp(hmg_close, 72.0, 195.0) * 1.15
    hmg_breech = _bp(hmg_close, 950.0, 4200.0) * 0.45
    hmg_close = _add_taps(hmg_close + hmg_punch + hmg_breech, [(0.044, 0.25, 2900.0), (0.098, 0.14, 1900.0)])
    emit("SFX_AA_PickupHMG_Close.wav", _master_oneshot(hmg_close, drive=1.55, target_peak=0.92, fi_ms=1.5, fo_ms=55.0))

    hmg_far = np.zeros(int(0.68 * SR), dtype=np.float32)
    hmg_far[: min(len(hmg_one), len(hmg_far))] = hmg_one[: min(len(hmg_one), len(hmg_far))]
    hmg_far = _bp(hmg_far + _bp(hmg_far, 68.0, 190.0) * 0.75, 58.0, 1650.0)
    hmg_far = _add_taps(hmg_far, [(0.090, 0.34, 1350.0), (0.210, 0.22, 1020.0), (0.360, 0.13, 760.0)])
    emit("SFX_AA_PickupHMG_Far.wav", _master_oneshot(hmg_far, drive=1.40, target_peak=0.86, fi_ms=3.0, fo_ms=95.0))

    # 6. ZU-23-2 Twin 23mm Autocannon Blast Close & Far (massive 45-135 Hz slam + 18 ms twin breech)
    src_cannon = r_37mm if len(r_37mm) > int(0.8 * SR) else r_arty_gun
    can_a = _extract_shot_peaks(r_auto_arty, min_spacing_s=0.18, rel_thresh=0.45, win_s=0.42, pre_ms=4.0)
    can_b = _extract_shot_peaks(src_cannon, min_spacing_s=0.35, rel_thresh=0.40, win_s=0.52, pre_ms=5.0)
    zu_a = can_a[0] if can_a else r_auto_arty[: int(0.42 * SR)]
    zu_b = _resample_fixed(can_b[0] if can_b else r_arty_gun[: int(0.45 * SR)], 1.08)
    zu_close = np.zeros(int(0.54 * SR), dtype=np.float32)
    zu_close[: min(len(zu_a), len(zu_close))] += zu_a[: min(len(zu_a), len(zu_close))] * 0.78
    b_sh = int(0.018 * SR)
    n_b = min(len(zu_b), len(zu_close) - b_sh)
    zu_close[b_sh : b_sh + n_b] += zu_b[:n_b] * 0.62
    zu_sub = _bp(zu_close, 42.0, 135.0) * 1.45
    zu_snap = _bp(zu_close, 600.0, 3600.0) * 0.35
    zu_close = _add_taps(_hp(zu_close + zu_sub + zu_snap, 35.0), [(0.052, 0.24, 2100.0), (0.125, 0.14, 1450.0)])
    emit("SFX_AA_ZU23_Burst_Close.wav", _master_oneshot(zu_close, drive=1.62, target_peak=0.93, fi_ms=1.5, fo_ms=65.0))
    shutil.copy2(OUT_AK / "SFX_AA_ZU23_Burst_Close.wav", OUT_AK / "SFX_AA_Autocannon_Burst.wav")
    shutil.copy2(OUT_AK / "SFX_AA_ZU23_Burst_Close.wav", OUT_AUD / "SFX_AA_Autocannon_Burst.wav")

    zu_far = np.zeros(int(0.88 * SR), dtype=np.float32)
    zu_far[: len(zu_close)] = zu_close
    zu_far = _bp(zu_far, 38.0, 1250.0)
    zu_far = _add_taps(zu_far, [(0.110, 0.38, 1050.0), (0.240, 0.25, 820.0), (0.420, 0.15, 620.0)])
    emit("SFX_AA_ZU23_Burst_Far.wav", _master_oneshot(zu_far, drive=1.45, target_peak=0.87, fi_ms=3.5, fo_ms=130.0))

    # 7. Minigun M134 / Vulcan 3,950 RPM Rotary Cannon Cohesive Burst Close & Far (15.2 ms spacing = 65.8 Hz BRRRT)
    pool_50 = _extract_shot_peaks(r_50, min_spacing_s=0.11, rel_thresh=0.35, win_s=0.095, pre_ms=2.0)
    pool_lmg = _extract_shot_peaks(r_lmg, min_spacing_s=0.11, rel_thresh=0.35, win_s=0.095, pre_ms=2.0)
    round_pool = [s / max(1e-4, float(np.max(np.abs(s)))) for s in (pool_50 + pool_lmg) if len(s) >= 800]
    if not round_pool:
        round_pool = [r_lmg[i * 4000 : i * 4000 + 3800].copy() for i in range(6) if (i * 4000 + 3800) < len(r_lmg)]

    rng = np.random.default_rng(134)
    vul_close = np.zeros(int(0.98 * SR), dtype=np.float32)
    # Tight 45ms servo motor spin-up transient before 65.8 Hz hail
    if len(servo_cam) > int(0.18 * SR):
        srv = _bp(_resample_fixed(servo_cam[: int(0.28 * SR)], 1.45), 350.0, 4800.0)
        srv /= max(1e-4, float(np.max(np.abs(srv))))
        vul_close[: min(int(0.06 * SR), len(srv))] += srv[: min(int(0.06 * SR), len(srv))] * 0.28

    t_burst0 = 0.032
    period_s = 1.0 / 65.8  # ~15.2 ms -> 3,948 RPM tearing rotary buzz!
    for k in range(52):
        t_shot = t_burst0 + k * period_s + float(rng.uniform(-0.00055, 0.00055))
        i0 = int(round(t_shot * SR))
        if i0 >= len(vul_close) - 64:
            break
        sl = round_pool[k % len(round_pool)]
        # Alternate minor pitch variation so shots fuse into organic rotary tear without comb buzz
        if k % 3 == 1:
            sl = _resample_fixed(sl, 1.035)
        elif k % 3 == 2:
            sl = _resample_fixed(sl, 0.968)
        n_cp = min(len(sl), len(vul_close) - i0)
        vul_close[i0 : i0 + n_cp] += sl[:n_cp] * float(rng.uniform(0.32, 0.42))

    # Tail metallic barrel spin-down (~0.80..0.97s)
    if len(servo_cam) > int(0.22 * SR):
        tail_rate = np.linspace(1.75, 0.85, int(0.22 * SR), dtype=np.float64)
        spindown = _bp(_resample_var(servo_cam[: int(0.32 * SR)], tail_rate), 260.0, 3600.0)
        spindown /= max(1e-4, float(np.max(np.abs(spindown))))
        i_tail = int(0.79 * SR)
        n_tl = min(len(spindown), len(vul_close) - i_tail)
        vul_close[i_tail : i_tail + n_tl] += spindown[:n_tl] * np.linspace(0.34, 0.0, n_tl, dtype=np.float32)

    vul_close = _add_taps(_hp(vul_close, 85.0), [(0.029, 0.20, 3200.0), (0.068, 0.12, 2200.0)])
    emit("SFX_AA_Vulcan_Burst_Close.wav", _master_oneshot(vul_close, drive=1.55, target_peak=0.91, fi_ms=3.0, fo_ms=55.0))

    # Distant Vulcan horn-like brrrt (A-10/C-RAM style urban hollow groan)
    vul_far = np.zeros(int(1.22 * SR), dtype=np.float32)
    vul_far[: len(vul_close)] = vul_close
    vul_far = _bp(vul_far, 68.0, 1750.0)
    vul_far = _add_taps(vul_far, [(0.095, 0.36, 1450.0), (0.220, 0.24, 1120.0), (0.390, 0.15, 840.0), (0.580, 0.09, 640.0)])
    emit("SFX_AA_Vulcan_Burst_Far.wav", _master_oneshot(vul_far, drive=1.42, target_peak=0.85, fi_ms=6.0, fo_ms=110.0))

    print("DISTINCT_AUDIO_OK=1 count=%d" % len(results))
    for r in results:
        print(f"  {r['file']:32s} ch={r['ch']} dur={r['dur_s']:.2f}s rms={r['rms']:.3f} cent={r['cent_hz']:.0f}Hz")


if __name__ == "__main__":
    main()
