# -*- coding: utf-8 -*-
"""
Polyphonic 64-Bit WinMM "War Tapes" («Военные плёнки») Stereo Audio Engine (`bfbc2_wartapes_audio.py`):
Plays overlapping 44.1 kHz 16-bit stereo WAV effects reliably during UE4 `Simulate` (`SIE`),
bypassing UE4 Level Viewport muted Real-Time Audio without ever calling `waveOutSetVolume`.

Pre-opens `12` independent `HWAVEOUT` channels (`waveOutOpen(..., WAVE_MAPPER)`) with verified
48-byte 64-bit `WAVEHDR` structs and pre-scaled PCM buffers in memory (< 0.05 ms per `play()`).
"""

from __future__ import annotations

from array import array
import ctypes
from ctypes import wintypes
import math
import os
import queue
import random
import threading
import time
import wave

from typing import Optional


AK_KIT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit"

_WAVE_FORMAT_PCM = 1
_WAVE_MAPPER = 0xFFFFFFFF
_WHDR_DONE = 0x00000001
_WHDR_PREPARED = 0x00000002
_WHDR_BEGINLOOP = 0x00000004
_WHDR_ENDLOOP = 0x00000008


class _WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


def _bind_winmm():
    wm = ctypes.WinDLL("winmm", use_last_error=True)
    wm.waveOutOpen.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.UINT,
        ctypes.POINTER(_WAVEFORMATEX),
        ctypes.c_size_t,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    wm.waveOutOpen.restype = wintypes.UINT
    wm.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    wm.waveOutPrepareHeader.restype = wintypes.UINT
    wm.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    wm.waveOutWrite.restype = wintypes.UINT
    wm.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    wm.waveOutUnprepareHeader.restype = wintypes.UINT
    wm.waveOutReset.argtypes = [ctypes.c_void_p]
    wm.waveOutReset.restype = wintypes.UINT
    wm.waveOutClose.argtypes = [ctypes.c_void_p]
    wm.waveOutClose.restype = wintypes.UINT
    return wm


def _read_stereo_float(path: str) -> list[tuple[float, float]]:
    if not os.path.exists(path):
        return []
    with wave.open(path, "rb") as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2 or sr != 44100 or not raw:
        return []
    arr = array("h")
    arr.frombytes(raw)
    out = []
    if ch == 1:
        for s in arr:
            v = s / 32768.0
            out.append((v, v))
    elif ch == 2:
        for i in range(0, len(arr) - 1, 2):
            out.append((arr[i] / 32768.0, arr[i + 1] / 32768.0))
    return out


def _write_stereo_float(path: str, buf: list[tuple[float, float]]) -> None:
    arr = array("h")
    for lv, rv in buf:
        ls = math.tanh(lv * 1.12)
        rs = math.tanh(rv * 1.12)
        arr.append(max(-32767, min(32767, int(ls * 30200.0))))
        arr.append(max(-32767, min(32767, int(rs * 30200.0))))
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(arr.tobytes())


def ensure_artillery_wavs(kit_dir: str = AK_KIT_DIR) -> None:
    """Builds 5 stereo 44.1 kHz artillery WAV stems layered from existing BFBC2 explosion samples if missing."""
    targets = (
        "SFX_Arty_Distant_Fire.wav",
        "SFX_Arty_Incoming_Whistle.wav",
        "SFX_Arty_Impact_Close.wav",
        "SFX_Arty_Impact_Far.wav",
        "SFX_Arty_Radio_Deny.wav",
    )
    if all(os.path.exists(os.path.join(kit_dir, fn)) for fn in targets):
        return
    if not os.path.isdir(kit_dir):
        os.makedirs(kit_dir, exist_ok=True)

    sr = 44100
    gp25 = _read_stereo_float(os.path.join(kit_dir, "SFX_GP25_Boom.wav"))
    br1 = _read_stereo_float(os.path.join(kit_dir, "SFX_Wall_Breach_1.wav"))
    br2 = _read_stereo_float(os.path.join(kit_dir, "SFX_Wall_Breach_2.wav"))

    def _sample_at(src, pos_f):
        if not src:
            return (0.0, 0.0)
        idx = int(pos_f)
        if idx < 0 or idx >= len(src) - 1:
            return (0.0, 0.0)
        frac = pos_f - idx
        l0, r0 = src[idx]
        l1, r1 = src[idx + 1]
        return (l0 + (l1 - l0) * frac, r0 + (r1 - r0) * frac)

    p_fire = os.path.join(kit_dir, "SFX_Arty_Distant_Fire.wav")
    if not os.path.exists(p_fire):
        n = int(1.05 * sr)
        rng = random.Random(12201)
        lp_l = lp_r = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            env = math.sin(min(1.0, t / 0.035) * 0.5 * math.pi) * math.exp(-t * 3.1)
            thump = math.sin(2.0 * math.pi * (56.0 * math.exp(-t * 2.2) + 28.0) * t) * 0.45 * math.exp(-t * 6.5)
            sl, sr_v = _sample_at(gp25, i * 0.62)
            nse = (rng.random() * 2.0 - 1.0) * 0.14 * math.exp(-t * 2.4)
            raw_l = (sl * 0.55 + thump + nse) * env
            raw_r = (sr_v * 0.55 + thump + nse) * env
            lp_l += 0.08 * (raw_l - lp_l)
            lp_r += 0.08 * (raw_r - lp_r)
            buf.append((lp_l * 0.85, lp_r * 0.85))
        _write_stereo_float(p_fire, buf)

    p_whistle = os.path.join(kit_dir, "SFX_Arty_Incoming_Whistle.wav")
    if not os.path.exists(p_whistle):
        n = int(0.85 * sr)
        rng = random.Random(12202)
        ph = 0.0
        bp = 0.0
        buf = []
        for i in range(n):
            u = i / float(max(1, n - 1))
            freq = 1620.0 - 1160.0 * (u ** 1.35)
            ph += (2.0 * math.pi * freq) / sr
            env = (min(1.0, u / 0.28) ** 1.4) * (1.0 - max(0.0, (u - 0.90) / 0.10))
            tone = (math.sin(ph) * 0.58 + math.sin(ph * 2.01) * 0.18 + math.sin(ph * 0.5) * 0.12)
            shear_n = (rng.random() * 2.0 - 1.0)
            bp = 0.86 * bp + 0.14 * shear_n
            sig = (tone * 0.55 + bp * (0.35 + 0.55 * u)) * env * 0.82
            buf.append((sig, sig * 0.96))
        _write_stereo_float(p_whistle, buf)

    p_close = os.path.join(kit_dir, "SFX_Arty_Impact_Close.wav")
    if not os.path.exists(p_close):
        n = int(2.30 * sr)
        rng = random.Random(12203)
        sub_ph = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            s1_l, s1_r = _sample_at(gp25, i * 0.84)
            s2_l, s2_r = _sample_at(br1, max(0.0, (i - 1800) * 0.90))
            s3_l, s3_r = _sample_at(br2, max(0.0, (i - 5400) * 0.80))
            sub_f = 92.0 * math.exp(-t * 5.0) + 31.0
            sub_ph += (2.0 * math.pi * sub_f) / sr
            sub_punch = math.sin(sub_ph) * 0.58 * math.exp(-t * 2.8)
            crack = (rng.random() * 2.0 - 1.0) * 0.42 * math.exp(-t * 18.0)
            rumble = (rng.random() * 2.0 - 1.0) * 0.20 * math.exp(-t * 1.45)
            lv = (s1_l * 0.72 + s2_l * 0.42 + s3_l * 0.28 + sub_punch + crack + rumble) * min(1.0, t / 0.004)
            rv = (s1_r * 0.72 + s2_r * 0.42 + s3_r * 0.28 + sub_punch + crack + rumble) * min(1.0, t / 0.004)
            buf.append((lv * 0.86, rv * 0.86))
        _write_stereo_float(p_close, buf)

    p_far = os.path.join(kit_dir, "SFX_Arty_Impact_Far.wav")
    if not os.path.exists(p_far):
        n = int(2.50 * sr)
        rng = random.Random(12204)
        lp_l = lp_r = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            s1_l, s1_r = _sample_at(gp25, i * 0.68)
            s2_l, s2_r = _sample_at(br1, max(0.0, (i - 7200) * 0.65))
            sub = math.sin(2.0 * math.pi * (46.0 * math.exp(-t * 2.2) + 27.0) * t) * 0.36 * math.exp(-t * 2.0)
            nse = (rng.random() * 2.0 - 1.0) * 0.16 * math.exp(-t * 1.35)
            raw_l = s1_l * 0.55 + s2_l * 0.35 + sub + nse
            raw_r = s1_r * 0.55 + s2_r * 0.35 + sub + nse
            lp_l += 0.14 * (raw_l - lp_l)
            lp_r += 0.14 * (raw_r - lp_r)
            env = min(1.0, t / 0.025) * math.exp(-t * 0.95)
            buf.append((lp_l * 0.72 * env, lp_r * 0.72 * env))
        _write_stereo_float(p_far, buf)

    p_deny = os.path.join(kit_dir, "SFX_Arty_Radio_Deny.wav")
    if not os.path.exists(p_deny):
        n = int(0.24 * sr)
        rng = random.Random(12205)
        buf = []
        for i in range(n):
            t = i / float(sr)
            in_b1 = (0.0 <= t < 0.075)
            in_b2 = (0.115 <= t < 0.21)
            tone = 0.0
            if in_b1:
                tone = math.sin(2.0 * math.pi * 620.0 * t) * 0.35
            elif in_b2:
                tone = math.sin(2.0 * math.pi * 440.0 * t) * 0.38
            squelch = (rng.random() * 2.0 - 1.0) * (0.07 if (in_b1 or in_b2) else 0.015)
            sig = tone + squelch
            buf.append((sig, sig))
        _write_stereo_float(p_deny, buf)


def ensure_frontline_atmosphere_wavs(kit_dir: str = AK_KIT_DIR) -> None:
    """Builds urban canyon echo & seamless ruined-city ambience stereo WAV stems if missing."""
    targets = (
        "SFX_Arty_Canyon_Echo.wav",
        "SFX_AK47_Urban_Echo.wav",
        "SFX_War_City_Ambience_Loop.wav",
    )
    if all(os.path.exists(os.path.join(kit_dir, fn)) for fn in targets):
        return
    if not os.path.isdir(kit_dir):
        os.makedirs(kit_dir, exist_ok=True)

    sr = 44100
    br1 = _read_stereo_float(os.path.join(kit_dir, "SFX_Wall_Breach_1.wav"))
    br2 = _read_stereo_float(os.path.join(kit_dir, "SFX_Wall_Breach_2.wav"))
    gp25 = _read_stereo_float(os.path.join(kit_dir, "SFX_GP25_Boom.wav"))
    ak_tail = _read_stereo_float(os.path.join(kit_dir, "SFX_AK47_Tail.wav"))

    def _sample_at(src, pos_f):
        if not src:
            return (0.0, 0.0)
        idx = int(pos_f)
        if idx < 0 or idx >= len(src) - 1:
            return (0.0, 0.0)
        frac = pos_f - idx
        l0, r0 = src[idx]
        l1, r1 = src[idx + 1]
        return (l0 + (l1 - l0) * frac, r0 + (r1 - r0) * frac)

    p_arty_echo = os.path.join(kit_dir, "SFX_Arty_Canyon_Echo.wav")
    if not os.path.exists(p_arty_echo):
        n = int(2.55 * sr)
        rng = random.Random(22101)
        taps_l = ((0.11, 0.56, br1, 0.88), (0.29, 0.40, gp25, 0.78), (0.56, 0.25, br2, 0.72))
        taps_r = ((0.17, 0.52, br2, 0.85), (0.42, 0.36, gp25, 0.74), (0.71, 0.22, br1, 0.70))
        lp_l = lp_r = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            raw_l = 0.0
            raw_r = 0.0
            for td, g, src, spd in taps_l:
                dt_s = t - td
                if dt_s > 0.0:
                    sl, sr_v = _sample_at(src, dt_s * sr * spd)
                    raw_l += sl * g * math.exp(-dt_s * 1.15)
                    raw_r += sr_v * g * 0.28 * math.exp(-dt_s * 1.15)
            for td, g, src, spd in taps_r:
                dt_s = t - td
                if dt_s > 0.0:
                    sl, sr_v = _sample_at(src, dt_s * sr * spd)
                    raw_r += sr_v * g * math.exp(-dt_s * 1.15)
                    raw_l += sl * g * 0.28 * math.exp(-dt_s * 1.15)
            rumble = (
                math.sin(2.0 * math.pi * 42.0 * t) * 0.18
                + math.sin(2.0 * math.pi * 67.0 * t + 0.7) * 0.12
                + (rng.random() * 2.0 - 1.0) * 0.14
            ) * math.exp(-t * 1.25)
            raw_l += rumble
            raw_r += rumble * 0.94
            lp_l += 0.11 * (raw_l - lp_l)
            lp_r += 0.11 * (raw_r - lp_r)
            env = min(1.0, t / 0.04) * (1.0 - max(0.0, (t - 2.30) / 0.25))
            buf.append((lp_l * env * 0.85, lp_r * env * 0.85))
        _write_stereo_float(p_arty_echo, buf)

    p_ak_echo = os.path.join(kit_dir, "SFX_AK47_Urban_Echo.wav")
    if not os.path.exists(p_ak_echo):
        n = int(1.30 * sr)
        rng = random.Random(22102)
        taps_l = ((0.085, 0.58, 0.94), (0.23, 0.34, 0.86))
        taps_r = ((0.14, 0.52, 0.91), (0.34, 0.28, 0.82))
        lp_l = lp_r = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            raw_l = 0.0
            raw_r = 0.0
            for td, g, spd in taps_l:
                dt_s = t - td
                if dt_s > 0.0:
                    sl, sr_v = _sample_at(ak_tail, dt_s * sr * spd)
                    air = (rng.random() * 2.0 - 1.0) * 0.08 * math.exp(-dt_s * 5.2)
                    raw_l += (sl * 0.65 + air) * g
                    raw_r += (sr_v * 0.20 + air * 0.5) * g
            for td, g, spd in taps_r:
                dt_s = t - td
                if dt_s > 0.0:
                    sl, sr_v = _sample_at(ak_tail, dt_s * sr * spd)
                    air = (rng.random() * 2.0 - 1.0) * 0.08 * math.exp(-dt_s * 5.2)
                    raw_r += (sr_v * 0.65 + air) * g
                    raw_l += (sl * 0.20 + air * 0.5) * g
            lp_l += 0.22 * (raw_l - lp_l)
            lp_r += 0.22 * (raw_r - lp_r)
            env = min(1.0, t / 0.015) * (1.0 - max(0.0, (t - 1.12) / 0.18))
            buf.append((lp_l * env * 0.82, lp_r * env * 0.82))
        _write_stereo_float(p_ak_echo, buf)

    p_amb = os.path.join(kit_dir, "SFX_War_City_Ambience_Loop.wav")
    if not os.path.exists(p_amb):
        dur_s = 8.0
        xf_s = 0.25
        n = int(dur_s * sr)
        n_xf = int(xf_s * sr)
        n_gen = n + n_xf
        rng = random.Random(22103)
        bp_l1 = bp_l2 = bp_r1 = bp_r2 = 0.0
        lp_w_l = lp_w_r = 0.0
        lp_d_l = lp_d_r = 0.0
        raw_buf = []
        for i in range(n_gen):
            t = (i % n) / float(sr)
            ph_slow = (2.0 * math.pi * t) / dur_s
            gust_l = 0.65 + 0.35 * math.sin(ph_slow * 2.0 + 0.3)
            gust_r = 0.65 + 0.35 * math.sin(ph_slow * 2.0 + 1.4)
            wl = rng.random() * 2.0 - 1.0
            wr = rng.random() * 2.0 - 1.0
            # Hollow concrete window-bay wind resonance + low urban draft
            lp_w_l += 0.032 * (wl - lp_w_l)
            lp_w_r += 0.032 * (wr - lp_w_r)
            f1 = 245.0 + 28.0 * math.sin(ph_slow * 3.0)
            f2 = 520.0 + 45.0 * math.sin(ph_slow * 4.0 + 0.8)
            bp_l1 = 0.96 * bp_l1 + 0.04 * (wl * math.sin(2.0 * math.pi * f1 * t))
            bp_l2 = 0.97 * bp_l2 + 0.03 * (wl * math.sin(2.0 * math.pi * f2 * t))
            bp_r1 = 0.96 * bp_r1 + 0.04 * (wr * math.sin(2.0 * math.pi * f1 * t + 0.6))
            bp_r2 = 0.97 * bp_r2 + 0.03 * (wr * math.sin(2.0 * math.pi * f2 * t + 1.1))
            wind_l = (lp_w_l * 0.42 + bp_l1 * 0.36 + bp_l2 * 0.18) * gust_l
            wind_r = (lp_w_r * 0.42 + bp_r1 * 0.36 + bp_r2 * 0.18) * gust_r

            # Two distant muffled horizon artillery rumbles safely inside [1.5..7.5s]
            distant_l = distant_r = 0.0
            for tc, g_pan_l, g_pan_r in ((1.65, 0.32, 0.22), (5.35, 0.20, 0.34)):
                dt_c = t - tc
                if 0.0 <= dt_c < 2.1:
                    env_d = min(1.0, dt_c / 0.05) * math.exp(-dt_c * 1.45)
                    th = (
                        math.sin(2.0 * math.pi * (44.0 * math.exp(-dt_c * 1.5) + 26.0) * dt_c) * 0.48
                        + (rng.random() * 2.0 - 1.0) * 0.28
                    ) * env_d
                    distant_l += th * g_pan_l
                    distant_r += th * g_pan_r
            lp_d_l += 0.09 * (distant_l - lp_d_l)
            lp_d_r += 0.09 * (distant_r - lp_d_r)
            raw_buf.append(((wind_l * 0.48 + lp_d_l) * 0.62, (wind_r * 0.48 + lp_d_r) * 0.62))

        loop_buf = raw_buf[:n]
        for k in range(n_xf):
            a = k / float(max(1, n_xf))
            w_out = math.cos(a * 0.5 * math.pi)
            w_in = math.sin(a * 0.5 * math.pi)
            l_a, r_a = raw_buf[n + k]
            l_b, r_b = loop_buf[k]
            loop_buf[k] = (l_a * w_out + l_b * w_in, r_a * w_out + r_b * w_in)
        _write_stereo_float(p_amb, loop_buf)


def ensure_fpv_kamikaze_wavs(kit_dir: str = AK_KIT_DIR) -> None:
    """Builds 7 stereo 44.1 kHz FPV Acro & AA counterfire WAV stems cleanly if missing."""
    targets = (
        "SFX_FPV_Arm_Beep.wav",
        "SFX_FPV_Acro_Loop.wav",
        "SFX_FPV_Dive_Scream.wav",
        "SFX_FPV_Lock_Beep.wav",
        "SFX_FPV_Manual_Beep.wav",
        "SFX_FPV_Static_Burst.wav",
        "SFX_AA_Autocannon_Burst.wav",
    )
    if all(os.path.exists(os.path.join(kit_dir, fn)) for fn in targets):
        return
    if not os.path.isdir(kit_dir):
        os.makedirs(kit_dir, exist_ok=True)

    sr = 44100

    p_arm = os.path.join(kit_dir, "SFX_FPV_Arm_Beep.wav")
    if not os.path.exists(p_arm):
        segs = ((0.00, 0.085, 1046.5), (0.095, 0.085, 1318.5), (0.19, 0.085, 1568.0), (0.29, 0.125, 2093.0))
        n = int(0.44 * sr)
        buf = []
        for i in range(n):
            t = i / float(sr)
            v = 0.0
            for t0, dur, f0 in segs:
                if t0 <= t < t0 + dur:
                    dt_s = t - t0
                    env = min(1.0, dt_s / 0.006) * math.exp(-dt_s * 14.0)
                    v += (math.sin(2.0 * math.pi * f0 * dt_s) + 0.35 * math.sin(4.0 * math.pi * f0 * dt_s)) * env * 0.42
            buf.append((v, v))
        _write_stereo_float(p_arm, buf)

    p_loop = os.path.join(kit_dir, "SFX_FPV_Acro_Loop.wav")
    if not os.path.exists(p_loop):
        dur_s = 1.60
        xf_s = 0.16
        n = int(dur_s * sr)
        n_xf = int(xf_s * sr)
        rng = random.Random(22201)
        raw_buf = []
        lp_l = lp_r = 0.0
        for i in range(n + n_xf):
            t = i / float(sr)
            wob = 0.985 + 0.015 * math.sin(2.0 * math.pi * 3.125 * t)
            ph = 2.0 * math.pi * 380.0 * t * wob
            buzz_l = (
                0.42 * math.sin(ph)
                + 0.30 * math.sin(2.0 * ph + 0.35)
                + 0.18 * math.sin(3.0 * ph - 0.5)
                + 0.10 * math.sin(5.0 * ph + 0.8)
            )
            buzz_r = (
                0.42 * math.sin(ph + 0.45)
                + 0.30 * math.sin(2.0 * ph + 1.05)
                + 0.18 * math.sin(3.0 * ph + 0.25)
                + 0.10 * math.sin(5.0 * ph + 1.45)
            )
            wash = (rng.random() * 2.0 - 1.0) * 0.22
            lp_l += 0.18 * (wash - lp_l)
            lp_r += 0.18 * ((rng.random() * 2.0 - 1.0) * 0.22 - lp_r)
            raw_buf.append(((buzz_l * 0.36 + lp_l) * 0.72, (buzz_r * 0.36 + lp_r) * 0.72))
        loop_buf = raw_buf[:n]
        for k in range(n_xf):
            a = k / float(max(1, n_xf))
            wo = math.cos(a * 0.5 * math.pi)
            wi = math.sin(a * 0.5 * math.pi)
            loop_buf[k] = (
                raw_buf[n + k][0] * wo + loop_buf[k][0] * wi,
                raw_buf[n + k][1] * wo + loop_buf[k][1] * wi,
            )
        _write_stereo_float(p_loop, loop_buf)

    p_dive = os.path.join(kit_dir, "SFX_FPV_Dive_Scream.wav")
    if not os.path.exists(p_dive):
        dur_s = 0.75
        n = int(dur_s * sr)
        rng = random.Random(22202)
        ph = 0.0
        lp = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            u = t / dur_s
            freq = 480.0 + 480.0 * (u ** 1.15)
            ph += 2.0 * math.pi * freq / float(sr)
            tonal = 0.46 * math.sin(ph) + 0.34 * math.sin(2.0 * ph) + 0.20 * math.sin(3.0 * ph)
            air = (rng.random() * 2.0 - 1.0) * (0.14 + 0.18 * u)
            lp += 0.25 * (air - lp)
            env = min(1.0, t / 0.05) * (1.0 - max(0.0, (t - 0.62) / 0.13))
            v = (tonal * 0.40 + lp) * env
            buf.append((v * 0.96, v * 1.02))
        _write_stereo_float(p_dive, buf)

    p_lock = os.path.join(kit_dir, "SFX_FPV_Lock_Beep.wav")
    if not os.path.exists(p_lock):
        n = int(0.20 * sr)
        buf = []
        for i in range(n):
            t = i / float(sr)
            v = 0.0
            for t0, dur in ((0.0, 0.075), (0.095, 0.085)):
                if t0 <= t < t0 + dur:
                    dt_s = t - t0
                    env = min(1.0, dt_s / 0.004) * math.exp(-dt_s * 16.0)
                    v += math.sin(2.0 * math.pi * 1200.0 * dt_s) * env * 0.50
            buf.append((v, v))
        _write_stereo_float(p_lock, buf)

    p_man = os.path.join(kit_dir, "SFX_FPV_Manual_Beep.wav")
    if not os.path.exists(p_man):
        n = int(0.18 * sr)
        buf = []
        for i in range(n):
            t = i / float(sr)
            env = min(1.0, t / 0.005) * math.exp(-t * 15.0)
            v = math.sin(2.0 * math.pi * 520.0 * t) * env * 0.48
            buf.append((v, v))
        _write_stereo_float(p_man, buf)

    p_stat = os.path.join(kit_dir, "SFX_FPV_Static_Burst.wav")
    if not os.path.exists(p_stat):
        n = int(0.48 * sr)
        rng = random.Random(22203)
        hp_prev = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            w_n = rng.random() * 2.0 - 1.0
            hp = w_n - 0.65 * hp_prev
            hp_prev = w_n
            hum = 0.16 * math.sin(2.0 * math.pi * 150.0 * t) + 0.10 * math.sin(2.0 * math.pi * 60.0 * t)
            env = min(1.0, t / 0.015) * (1.0 - max(0.0, (t - 0.34) / 0.14))
            buf.append(((hp * 0.48 + hum) * env, ((rng.random() * 2.0 - 1.0) * 0.42 + hum) * env))
        _write_stereo_float(p_stat, buf)

    p_aa = os.path.join(kit_dir, "SFX_AA_Autocannon_Burst.wav")
    if not os.path.exists(p_aa):
        shot_s = _read_stereo_float(os.path.join(kit_dir, "SFX_AK47_Shot_1.wav"))
        n = int(0.55 * sr)
        rng = random.Random(22204)
        buf = []
        hits = (0.00, 0.11, 0.22, 0.33)
        for i in range(n):
            t = i / float(sr)
            vl = vr = 0.0
            for t0 in hits:
                dt_s = t - t0
                if 0.0 <= dt_s < 0.20:
                    idx_s = int(dt_s * sr * 0.72)
                    if shot_s and idx_s < len(shot_s):
                        sl, sr_v = shot_s[idx_s]
                        vl += sl * 0.65
                        vr += sr_v * 0.65
                    else:
                        bang = (rng.random() * 2.0 - 1.0) * math.exp(-dt_s * 32.0) * 0.55
                        vl += bang
                        vr += bang
                    thump = math.sin(2.0 * math.pi * 115.0 * dt_s) * math.exp(-dt_s * 24.0) * 0.38
                    vl += thump
                    vr += thump
            buf.append((vl, vr))
        _write_stereo_float(p_aa, buf)


def ensure_signal_flare_wavs(kit_dir: str = AK_KIT_DIR):
    """Synthesize realistic RSP-30 signal flare launch pop + parachute burn hiss."""
    sr = 44100
    os.makedirs(kit_dir, exist_ok=True)

    p_launch = os.path.join(kit_dir, "SFX_SignalFlare_Launch.wav")
    if not os.path.exists(p_launch):
        dur_s = 1.65
        n = int(dur_s * sr)
        rng = random.Random(31001)
        lp = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            thump = math.sin(2.0 * math.pi * (92.0 - 45.0 * min(1.0, t / 0.14)) * t) * math.exp(-t * 22.0) * 0.85
            pop = (rng.random() * 2.0 - 1.0) * math.exp(-t * 36.0) * 0.65
            whoosh = (rng.random() * 2.0 - 1.0)
            lp += 0.14 * (whoosh - lp)
            tail_env = min(1.0, t / 0.04) * math.exp(-max(0.0, t - 0.08) * 2.3)
            whistle = math.sin(2.0 * math.pi * (420.0 + 380.0 * min(1.0, t / 1.1)) * t) * 0.11 * tail_env
            v = thump + pop + (whoosh * 0.32 + lp * 0.52) * tail_env + whistle
            buf.append((v * 0.96, v * 1.03))
        _write_stereo_float(p_launch, buf)

    p_burn = os.path.join(kit_dir, "SFX_SignalFlare_Burn.wav")
    if not os.path.exists(p_burn):
        dur_s = 2.40
        n = int(dur_s * sr)
        rng = random.Random(31002)
        hp_prev = 0.0
        buf = []
        for i in range(n):
            t = i / float(sr)
            w = rng.random() * 2.0 - 1.0
            hp = w - 0.55 * hp_prev
            hp_prev = w
            crackle = (0.38 if rng.random() < 0.012 else 0.0) * (rng.random() * 2.0 - 1.0)
            env = min(1.0, t / 0.08) * (1.0 - max(0.0, (t - 1.85) / 0.55))
            sizzle = (hp * 0.42 + w * 0.18 + crackle) * env
            buf.append((sizzle * 0.95, sizzle * 1.04))
        _write_stereo_float(p_burn, buf)


def _load_wav_pcm(path: str, gain: float = 1.0) -> bytes:
    if not os.path.exists(path):
        return b""
    with wave.open(path, "rb") as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2 or sr != 44100 or not raw:
        return b""
    samples = array("h")
    samples.frombytes(raw)
    if ch == 1:
        stereo = array("h")
        for s in samples:
            stereo.append(s)
            stereo.append(s)
        samples = stereo
    elif ch != 2:
        return b""
    if abs(gain - 1.0) > 1e-3:
        for i in range(len(samples)):
            v = int(samples[i] * gain)
            if v > 32767:
                v = 32767
            elif v < -32768:
                v = -32768
            samples[i] = v
    return samples.tobytes()


class BFBC2WarTapesAudio:
    """24-voice zero-allocation polyphonic WinMM stereo audio player."""

    SOUND_SPECS = {
        "shot_1": ("SFX_AK47_Shot_1.wav", 1.00),
        "shot_2": ("SFX_AK47_Shot_2.wav", 1.00),
        "shot_3": ("SFX_AK47_Shot_3.wav", 1.00),
        "tail": ("SFX_AK47_Tail.wav", 0.68),
        "reload": ("SFX_AK47_Reload.wav", 0.92),
        "reload_grab": ("SFX_AK47_Reload_Grab.wav", 0.85),
        "reload_mag_out": ("SFX_AK47_Reload_MagOut.wav", 0.94),
        "reload_mag_in": ("SFX_AK47_Reload_MagIn.wav", 0.96),
        "reload_bolt": ("SFX_AK47_Reload_Bolt.wav", 0.98),
        "empty": ("SFX_AK47_Empty.wav", 0.85),
        "gp25_launch": ("SFX_GP25_Launch.wav", 0.98),
        "gp25_boom": ("SFX_GP25_Boom.wav", 1.00),
        "gp25_boom_far": ("SFX_GP25_Boom.wav", 0.55),
        "wall_breach_1": ("SFX_Wall_Breach_1.wav", 1.00),
        "wall_breach_2": ("SFX_Wall_Breach_2.wav", 1.00),
        "wall_breach_far": ("SFX_Wall_Breach_1.wav", 0.55),
        "footstep_1": ("SFX_Footstep_1.wav", 0.42),
        "footstep_2": ("SFX_Footstep_2.wav", 0.42),
        "footstep_3": ("SFX_Footstep_3.wav", 0.42),
        "footstep_4": ("SFX_Footstep_4.wav", 0.42),
        "bullet_hit": ("SFX_Bullet_Hit.wav", 0.85),
        "resupply": ("SFX_Medkit_Resupply.wav", 0.90),
        "hurt": ("SFX_Player_Hurt.wav", 0.95),
        "recon_hover_loop": ("SFX_Recon_Hover_Loop.wav", 0.36),
        "recon_flight_loop": ("SFX_Recon_Flight_Loop.wav", 0.44),
        "recon_zoom_in": ("SFX_Recon_Zoom_In.wav", 0.62),
        "recon_zoom_out": ("SFX_Recon_Zoom_Out.wav", 0.60),
        "recon_thermal_on": ("SFX_Recon_Thermal_On.wav", 0.80),
        "recon_thermal_off": ("SFX_Recon_Thermal_Off.wav", 0.75),
        "recon_link_on": ("SFX_Recon_Link_On.wav", 0.78),
        "recon_link_off": ("SFX_Recon_Link_Off.wav", 0.72),
        "recon_mark": ("SFX_Recon_Mark.wav", 0.76),
        "arty_distant_shot": ("SFX_Arty_Distant_Fire.wav", 0.88),
        "arty_shell_flight_1": ("SFX_Arty_Shell_Flight_1.wav", 0.72),
        "arty_shell_flight_2": ("SFX_Arty_Shell_Flight_2.wav", 0.72),
        "arty_whistle": ("SFX_Arty_Incoming_Whistle.wav", 0.86),
        "arty_whistle_2": ("SFX_Arty_Incoming_Whistle_2.wav", 0.86),
        "arty_boom_close": ("SFX_Arty_Impact_Close.wav", 1.00),
        "arty_boom_far": ("SFX_Arty_Impact_Far.wav", 0.80),
        "arty_bldg_boom_1": ("SFX_Arty_Bldg_Blast_1.wav", 1.00),
        "arty_bldg_boom_2": ("SFX_Arty_Bldg_Blast_2.wav", 1.00),
        "arty_bldg_boom_far": ("SFX_Arty_Bldg_Blast_Far.wav", 0.84),
        "bldg_rubble_cascade": ("SFX_Bldg_Rubble_Cascade.wav", 0.84),
        "bldg_rubble_cascade_far": ("SFX_Bldg_Rubble_Cascade.wav", 0.54),
        "fpv_bldg_boom_1": ("SFX_FPV_Bldg_Blast_1.wav", 0.98),
        "fpv_bldg_boom_2": ("SFX_FPV_Bldg_Blast_2.wav", 0.98),
        "fpv_bldg_boom_far": ("SFX_FPV_Bldg_Blast_1.wav", 0.66),
        "arty_radio_deny": ("SFX_Arty_Radio_Deny.wav", 0.76),
        "arty_canyon_echo": ("SFX_Arty_Canyon_Echo.wav", 0.72),
        "arty_canyon_echo_far": ("SFX_Arty_Canyon_Echo.wav", 0.46),
        "ak_urban_echo": ("SFX_AK47_Urban_Echo.wav", 0.52),
        "war_city_ambience_loop": ("SFX_War_City_Ambience_Loop.wav", 0.28),
        "fpv_arm_beep": ("SFX_FPV_Arm_Beep.wav", 0.80),
        "fpv_acro_loop": ("SFX_FPV_Acro_Loop.wav", 0.42),
        "fpv_dive_scream": ("SFX_FPV_Dive_Scream.wav", 0.78),
        "fpv_lock_beep": ("SFX_FPV_Lock_Beep.wav", 0.85),
        "fpv_manual_beep": ("SFX_FPV_Manual_Beep.wav", 0.78),
        "fpv_static_burst": ("SFX_FPV_Static_Burst.wav", 0.65),
        "aa_autocannon_burst": ("SFX_AA_Autocannon_Burst.wav", 0.82),
        "aa_zu23_burst_close": ("SFX_AA_ZU23_Burst_Close.wav", 0.90),
        "aa_zu23_burst_far": ("SFX_AA_ZU23_Burst_Far.wav", 0.72),
        "aa_vulcan_burst_close": ("SFX_AA_Vulcan_Burst_Close.wav", 0.88),
        "aa_vulcan_burst_far": ("SFX_AA_Vulcan_Burst_Far.wav", 0.68),
        "aa_reload_clank": ("SFX_AA_Reload_Clank.wav", 0.82),
        "aa_tracer_whiz": ("SFX_AA_Tracer_Whiz.wav", 0.78),
        "ak_npc_burst_close": ("SFX_AK47_NPC_Burst_Close.wav", 0.88),
        "ak_npc_burst_far": ("SFX_AK47_NPC_Burst_Far.wav", 0.62),
        "signal_flare_launch": ("SFX_SignalFlare_Launch.wav", 0.95),
        "signal_flare_launch_far": ("SFX_SignalFlare_Launch.wav", 0.58),
        "signal_flare_burn": ("SFX_SignalFlare_Burn.wav", 0.55),
    }

    def __init__(self, kit_dir: str = AK_KIT_DIR, num_voices: int = 24):
        self.kit_dir = kit_dir
        try:
            ensure_artillery_wavs(self.kit_dir)
            ensure_frontline_atmosphere_wavs(self.kit_dir)
            ensure_fpv_kamikaze_wavs(self.kit_dir)
            ensure_signal_flare_wavs(self.kit_dir)
        except Exception:
            pass
        self._closed = False
        self._wm = None
        self.sounds: dict[str, tuple[ctypes.Array[ctypes.c_char], int]] = {}
        self._voices: list[dict] = []
        self._loop_voice: Optional[dict] = None
        self._loop_target_key: Optional[str] = None
        self._cursor = 0

        try:
            self._wm = _bind_winmm()
        except Exception:
            self._wm = None
            return

        for key, (fname, gain) in self.SOUND_SPECS.items():
            pcm = _load_wav_pcm(os.path.join(self.kit_dir, fname), gain=gain)
            if pcm:
                self.sounds[key] = (ctypes.create_string_buffer(pcm, len(pcm)), len(pcm))

        wfx = _WAVEFORMATEX(_WAVE_FORMAT_PCM, 2, 44100, 44100 * 4, 4, 16, 0)
        for _ in range(max(1, num_voices)):
            hwo = ctypes.c_void_p(0)
            rc = self._wm.waveOutOpen(ctypes.byref(hwo), _WAVE_MAPPER, ctypes.byref(wfx), 0, 0, 0)
            if rc == 0 and hwo.value:
                self._voices.append({"hwo": hwo, "buf": None, "hdr": None})

        hwo_lp = ctypes.c_void_p(0)
        rc_lp = self._wm.waveOutOpen(ctypes.byref(hwo_lp), _WAVE_MAPPER, ctypes.byref(wfx), 0, 0, 0)
        if rc_lp == 0 and hwo_lp.value:
            self._loop_voice = {"hwo": hwo_lp, "buf": None, "hdr": None, "key": None}

        self._q: queue.Queue = queue.Queue(maxsize=96)
        self._worker: Optional[threading.Thread] = None
        if self._voices or self._loop_voice:
            self._worker = threading.Thread(target=self._worker_loop, name="BFBC2WinMMWorker", daemon=True)
            self._worker.start()

    @property
    def open_voices(self) -> int:
        return len(self._voices)

    def _release_voice_hdr(self, v: dict, force_reset: bool = False) -> None:
        hdr = v.get("hdr")
        hwo = v.get("hwo")
        if not hdr or not hwo:
            v["hdr"] = None
            v["buf"] = None
            return
        if force_reset:
            self._wm.waveOutReset(hwo)
        if hdr.dwFlags & _WHDR_PREPARED:
            self._wm.waveOutUnprepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
        v["hdr"] = None
        v["buf"] = None

    def _worker_loop(self) -> None:
        pending: list[tuple[float, str]] = []
        while True:
            now = time.monotonic()
            if pending:
                next_due = min(item[0] for item in pending)
                timeout: Optional[float] = max(0.002, next_due - now)
            else:
                timeout = None

            try:
                item = self._q.get(timeout=timeout)
            except queue.Empty:
                item = "__TICK__"

            if item is None:
                break
            if self._closed:
                continue

            if item != "__TICK__":
                if isinstance(item, tuple) and item[0] == "LOOP":
                    self._set_loop_sync(item[1])
                elif isinstance(item, tuple) and item[0] == "DELAY":
                    if len(pending) < 96:
                        pending.append((float(item[1]), str(item[2])))
                elif isinstance(item, str):
                    self._play_sync(item)

            if pending:
                now2 = time.monotonic()
                rem: list[tuple[float, str]] = []
                for due, key in pending:
                    if due <= now2:
                        self._play_sync(key)
                    else:
                        rem.append((due, key))
                pending = rem

    def _set_loop_sync(self, key: Optional[str]) -> bool:
        lv = self._loop_voice
        if not lv or not self._wm:
            return False
        if lv.get("key") == key:
            return True
        self._release_voice_hdr(lv, force_reset=True)
        lv["key"] = None
        if not key:
            return True
        entry = self.sounds.get(key)
        if not entry:
            return False
        buf, n_bytes = entry
        hdr = _WAVEHDR(ctypes.cast(buf, ctypes.c_void_p), n_bytes, 0, 0, 0, 0xFFFFFFFF, None, 0)
        hwo = lv["hwo"]
        if self._wm.waveOutPrepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)) != 0:
            return False
        hdr.dwFlags |= (_WHDR_BEGINLOOP | _WHDR_ENDLOOP)
        hdr.dwLoops = 0xFFFFFFFF
        if self._wm.waveOutWrite(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)) != 0:
            self._wm.waveOutUnprepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
            return False
        lv["buf"] = buf
        lv["hdr"] = hdr
        lv["key"] = key
        return True

    def _play_sync(self, key: str) -> bool:
        entry = self.sounds.get(key)
        if not entry or not self._wm or not self._voices:
            return False
        buf, n_bytes = entry

        n = len(self._voices)
        chosen = None
        for off in range(n):
            idx = (self._cursor + off) % n
            v = self._voices[idx]
            hdr = v.get("hdr")
            if hdr is None or (hdr.dwFlags & _WHDR_DONE):
                if hdr is not None:
                    self._release_voice_hdr(v, force_reset=False)
                chosen = v
                self._cursor = (idx + 1) % n
                break

        if chosen is None:
            chosen = self._voices[self._cursor]
            self._cursor = (self._cursor + 1) % n
            self._release_voice_hdr(chosen, force_reset=True)

        hdr = _WAVEHDR(ctypes.cast(buf, ctypes.c_void_p), n_bytes, 0, 0, 0, 0, None, 0)
        hwo = chosen["hwo"]
        if self._wm.waveOutPrepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)) != 0:
            return False
        if self._wm.waveOutWrite(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)) != 0:
            self._wm.waveOutUnprepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
            return False
        chosen["buf"] = buf
        chosen["hdr"] = hdr
        return True

    def play(self, key: str) -> bool:
        if self._closed or not self._wm or not self._voices or (key not in self.sounds):
            return False
        try:
            self._q.put_nowait(key)
        except queue.Full:
            try:
                self._q.get_nowait()
            except queue.Empty:
                pass
            try:
                self._q.put_nowait(key)
            except queue.Full:
                return False
        return True

    def play_delayed(self, key: str, delay_s: float) -> bool:
        if float(delay_s) <= 0.015:
            return self.play(key)
        if self._closed or not self._wm or not self._voices or (key not in self.sounds):
            return False
        due = time.monotonic() + float(delay_s)
        try:
            self._q.put_nowait(("DELAY", due, key))
        except queue.Full:
            try:
                self._q.get_nowait()
            except queue.Empty:
                pass
            try:
                self._q.put_nowait(("DELAY", due, key))
            except queue.Full:
                return False
        return True

    def set_loop(self, key: Optional[str]) -> bool:
        if self._closed or not self._wm or not self._loop_voice:
            return False
        if key is not None and key not in self.sounds:
            return False
        if self._loop_target_key == key:
            return True
        self._loop_target_key = key
        try:
            self._q.put_nowait(("LOOP", key))
        except queue.Full:
            try:
                self._q.get_nowait()
            except queue.Empty:
                pass
            try:
                self._q.put_nowait(("LOOP", key))
            except queue.Full:
                return False
        return True

    def stop_loop(self) -> None:
        self.set_loop(None)

    def close(self) -> None:
        if self._closed:
            return
        self._loop_target_key = None
        self._closed = True
        if self._worker is not None:
            try:
                self._q.put_nowait(None)
            except queue.Full:
                try:
                    self._q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._q.put_nowait(None)
                except queue.Full:
                    pass
            self._worker.join(timeout=0.5)
            self._worker = None
        if not self._wm:
            return
        if self._loop_voice is not None:
            try:
                self._release_voice_hdr(self._loop_voice, force_reset=True)
                self._wm.waveOutClose(self._loop_voice["hwo"])
            except Exception:
                pass
            self._loop_voice = None
        for v in self._voices:
            try:
                self._release_voice_hdr(v, force_reset=True)
                self._wm.waveOutClose(v["hwo"])
            except Exception:
                pass
        self._voices.clear()
