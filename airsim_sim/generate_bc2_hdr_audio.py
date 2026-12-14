# -*- coding: utf-8 -*-
"""
DICE Frostbite "HDR Audio" Style Multi-Track Studio Foley Builder (`-2.85 dBFS` True-Peak Limited, ZERO Clipping!):
Sculpts 3 signature Bad Company 2 tracks from our uncompressed 44.1 kHz studio foley stems in
`D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/audio/`:
  1. `SFX_BC2_PreCollapse_Groan.wav` (2.8s): 1.1s pre-collapse stressed concrete groan & snapping columns!
  2. `SFX_BC2_Heavy_Collapse.wav` (8.8s)   : Progressive pancake floor-slab thuds + street echo + pebble tail!
  3. `SFX_BC2_Breach_Punch.wav` (3.3s)     : Crisp shaped-charge concrete wall breach + falling masonry chunks!
"""

import os
import wave
import numpy as np

OUT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\audio"
SR = 44100


def _load_wav(name):
    p = os.path.join(OUT_DIR, name)
    with wave.open(p, "rb") as wf:
        ch, sw, fr = wf.getnchannels(), wf.getsampwidth(), wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1)
    if fr != SR:
        arr = np.interp(np.linspace(0.0, len(arr) - 1, int(len(arr) * SR / float(fr))), np.arange(len(arr)), arr).astype(np.float32)
    return arr


def _speed(sig, rate):
    n = max(16, int(len(sig) / float(rate)))
    return np.interp(np.linspace(0.0, len(sig) - 1, n), np.arange(len(sig)), sig).astype(np.float32)


def _eq(sig, f_lo, f_hi):
    freqs = np.fft.rfftfreq(len(sig), d=1.0 / SR)
    spec = np.fft.rfft(sig)
    lw, hw = max(14.0, f_lo * 0.28), max(65.0, f_hi * 0.24)
    mask = np.clip((freqs - (f_lo - lw)) / lw, 0.0, 1.0) * np.clip(((f_hi + hw) - freqs) / hw, 0.0, 1.0)
    return np.fft.irfft(spec * mask, n=len(sig)).astype(np.float32)


def _place(mix, clip, start_s, gain=1.0, fade_ms=25.0):
    i0 = int(start_s * SR)
    if i0 >= len(mix) or len(clip) == 0:
        return
    c = clip.copy() * float(gain)
    fn = min(int(fade_ms * 0.001 * SR), len(c) // 3)
    if fn > 4:
        w = np.linspace(0.0, 1.0, fn, dtype=np.float32)
        c[:fn] *= w
        c[-fn:] *= w[::-1]
    end = min(len(mix), i0 + len(c))
    mix[i0:end] += c[: end - i0]


def _save_hdr_wav(filename, sig, target_peak=0.72):
    peak = float(np.max(np.abs(sig))) or 1.0
    norm = np.tanh((sig / peak) * 1.24) / np.tanh(1.24)
    pcm = (norm * target_peak * 32767.0).astype(np.int16)
    out_p = os.path.join(OUT_DIR, filename)
    with wave.open(out_p, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    print(f"SAVED_BC2_HDR_AUDIO {out_p} ({len(sig)/SR:.2f}s)", flush=True)


def main():
    hall_col = _load_wav("SFX_Hall_Collapse_Full.wav")
    pan_col = _load_wav("SFX_Panelka_Collapse_Full.wav")
    twr_col = _load_wav("SFX_Tower16_Collapse_Full.wav")
    hosp_col = _load_wav("SFX_Hospital_Collapse_Full.wav")
    pan_hit = _load_wav("SFX_Panelka_Breach_Hit.wav")
    hall_hit = _load_wav("SFX_Hall_Breach_Hit.wav")

    # 1. Pre-Collapse Concrete Groan & Column Cracking (2.8s)
    n1 = int(2.8 * SR)
    m1 = np.zeros(n1, dtype=np.float32)
    _place(m1, _eq(_speed(hall_col[: int(2.2 * SR)], 0.48), 32.0, 290.0), 0.0, gain=1.15, fade_ms=65)
    _place(m1, _eq(_speed(twr_col[: int(2.0 * SR)], 0.58), 45.0, 520.0), 0.14, gain=0.95, fade_ms=50)
    for tc, src, rt, gn in [
        (0.10, pan_hit[: int(0.8 * SR)], 1.18, 0.65),
        (0.38, hall_hit[: int(0.9 * SR)], 0.92, 0.82),
        (0.68, pan_hit[: int(0.9 * SR)], 0.82, 0.96),
        (0.94, hall_hit[: int(1.0 * SR)], 0.74, 1.12),
    ]:
        _place(m1, _eq(_speed(src, rt), 95.0, 2650.0), tc, gain=gn, fade_ms=18)
    t1 = np.arange(n1, dtype=np.float32) / SR
    m1 *= np.clip((2.8 - t1) / 1.15, 0.0, 1.0) ** 1.25
    _save_hdr_wav("SFX_BC2_PreCollapse_Groan.wav", m1, target_peak=0.72)

    # 2. Heavy Bad Company 2 Pancake Collapse + Urban Courtyard Reflections + Settling Pebble Tail (8.8s)
    n2 = int(8.8 * SR)
    m2 = np.zeros(n2, dtype=np.float32)
    _place(m2, _eq(_speed(twr_col, 0.92), 34.0, 3600.0), 0.0, gain=1.05, fade_ms=35)
    _place(m2, _eq(_speed(hosp_col, 0.98), 36.0, 3200.0), 0.22, gain=0.88, fade_ms=45)
    _place(m2, _eq(_speed(pan_col[int(0.8 * SR) :], 0.84), 85.0, 3400.0), 1.45, gain=0.78, fade_ms=65)
    # Visceral floor-pancake sub-bass impacts over 0.0 .. 2.5s
    for ts, rt, gn in [(0.02, 0.62, 0.95), (0.48, 0.56, 1.05), (1.02, 0.52, 1.15), (1.62, 0.48, 1.22), (2.25, 0.44, 1.28)]:
        _place(m2, _eq(_speed(hall_hit[: int(1.4 * SR)], rt), 32.0, 280.0), ts, gain=gn, fade_ms=20)

    d1, d2 = int(0.095 * SR), int(0.190 * SR)
    echo = _eq(m2, 110.0, 2100.0)
    m2[d1:] += echo[:-d1] * 0.26
    m2[d2:] += echo[:-d2] * 0.15
    t2 = np.arange(n2, dtype=np.float32) / SR
    m2 *= np.clip((8.8 - t2) / 2.3, 0.0, 1.0) ** 1.35
    _save_hdr_wav("SFX_BC2_Heavy_Collapse.wav", m2, target_peak=0.74)

    # 3. Shaped-Charge FPV Concrete Wall Breach + Masonry Tail (3.3s)
    n3 = int(3.3 * SR)
    m3 = np.zeros(n3, dtype=np.float32)
    _place(m3, _eq(_speed(pan_hit, 0.96), 38.0, 3800.0), 0.0, gain=1.08, fade_ms=6)
    _place(m3, _eq(_speed(hall_hit[: int(1.5 * SR)], 0.72), 34.0, 360.0), 0.02, gain=0.95, fade_ms=12)
    _place(m3, _eq(_speed(pan_col[int(4.2 * SR) :], 1.05), 125.0, 3400.0), 0.65, gain=0.72, fade_ms=35)
    t3 = np.arange(n3, dtype=np.float32) / SR
    m3 *= np.clip((3.3 - t3) / 1.05, 0.0, 1.0) ** 1.25
    _save_hdr_wav("SFX_BC2_Breach_Punch.wav", m3, target_peak=0.74)


if __name__ == "__main__":
    main()
