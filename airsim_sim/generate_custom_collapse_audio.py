# -*- coding: utf-8 -*-
"""
Builds 100% REAL STUDIO-FOLEY building demolition soundtracks (ZERO synthetic sine waves!)
by slicing, resampling, EQ-sculpting, and multi-track arranging genuine uncompressed studio
recordings exported from Unreal StarterContent (`Collapse01.WAV`, `Collapse02.WAV`,
`Explosion01.WAV`, `Explosion02.WAV`, `Fire_Sparks01.WAV`, `Smoke01.WAV`):

  1. School (`SFX_School_Collapse_Full.wav`, 7.8s & `SFX_School_Breach_Hit.wav`, 2.6s):
     4-story masonry & snapping-timber cascade with school-corridor slapback reflections.
  2. Kindergarten (`SFX_Detsad_Collapse_Full.wav`, 7.4s & `SFX_Detsad_Breach_Hit.wav`, 2.5s):
     Dense, heavy, staccato 2-story brick-wall collapse with rolling masonry tail.
  3. Wide-Span Hall (`SFX_Hall_Collapse_Full.wav`, 8.2s & `SFX_Hall_Breach_Hit.wav`, 2.7s):
     For Kinoteatr "Prometey" & Kafe "Pripyat" (50/50): cavernous auditorium truss groan,
     heavy span slab drops, snapping wooden seating/paneling, and warm wide-hall reflections.
  4. Multi-Story Hospital (`SFX_Hospital_Collapse_Full.wav`, 8.4s & `SFX_Hospital_Breach_Hit.wav`, 2.7s):
     For Poliklinika MSCh-126 (50/50): 5-story progressive concrete-slab pancake avalanche
     with deep structural sub-thuds and long corridor dust/rubble tail.
  5. Commercial Store / Pavilion (`SFX_Shop_Collapse_Full.wav`, 7.5s & `SFX_Shop_Breach_Hit.wav`, 2.5s):
     For Knigi, Svetlyachok, Univermag, Himchistka, KBO, Berizka, Gastronom (100%):
     Punchy 1-2 story storefront & concrete roof-slab collapse with timber shelving crunch
     and tumbling masonry rubble tail.
"""

import os
import wave
import numpy as np

RAW_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\audio\raw_studio\Game\StarterContent\Audio"
OUT_DIR = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\audio"
os.makedirs(OUT_DIR, exist_ok=True)
SR = 44100


def _load_wav_mono(name):
    p = os.path.join(RAW_DIR, name)
    if not os.path.exists(p):
        # Case-insensitive fallback
        for fn in os.listdir(RAW_DIR):
            if fn.lower() == name.lower():
                p = os.path.join(RAW_DIR, fn)
                break
    with wave.open(p, "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        fr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        arr = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1)
    if fr != SR:
        new_n = int(len(arr) * SR / float(fr))
        arr = np.interp(np.linspace(0.0, len(arr) - 1, new_n), np.arange(len(arr)), arr).astype(np.float32)
    return arr


def _resample_speed(sig, rate):
    new_len = max(16, int(len(sig) / float(rate)))
    idx = np.linspace(0.0, len(sig) - 1, new_len)
    return np.interp(idx, np.arange(len(sig)), sig).astype(np.float32)


def _eq_band(sig, f_lo, f_hi):
    freqs = np.fft.rfftfreq(len(sig), d=1.0 / SR)
    spec = np.fft.rfft(sig)
    lo_w = max(18.0, f_lo * 0.30)
    hi_w = max(80.0, f_hi * 0.25)
    mask = np.clip((freqs - (f_lo - lo_w)) / lo_w, 0.0, 1.0) * np.clip(((f_hi + hi_w) - freqs) / hi_w, 0.0, 1.0)
    return np.fft.irfft(spec * mask, n=len(sig)).astype(np.float32)


def _place(mix, clip, start_s, gain=1.0, fade_ms=22.0):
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


def _save_wav(filename, sig):
    peak = float(np.max(np.abs(sig))) or 1.0
    norm = np.tanh((sig / peak) * 1.35) * 0.93
    pcm = (norm * 32767.0).astype(np.int16)
    out_p = os.path.join(OUT_DIR, filename)
    with wave.open(out_p, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    print(f"SAVED_REAL_FOLEY {out_p} ({len(sig)/SR:.2f}s)", flush=True)


def main():
    col1 = _load_wav_mono("Collapse01.WAV")
    col2 = _load_wav_mono("Collapse02.WAV")
    exp1 = _load_wav_mono("Explosion01.WAV")
    exp2 = _load_wav_mono("Explosion02.WAV")
    sparks = _load_wav_mono("Fire_Sparks01.WAV")
    smoke = _load_wav_mono("Smoke01.WAV")

    # Strictly band-limited dry wood/rafter crackle (180..2700 Hz -> zero high metallic/crystal ring!)
    wood_crackle = _eq_band(sparks, 180.0, 2700.0)

    # =========================================================================
    # 1. SCHOOL (7.8s & 2.6s)
    # =========================================================================
    n_sc = int(7.8 * SR)
    sc_mix = np.zeros(n_sc, dtype=np.float32)
    _place(sc_mix, _eq_band(_resample_speed(col2, 0.56), 42.0, 750.0), 0.0, gain=0.85, fade_ms=60)
    _place(sc_mix, _eq_band(_resample_speed(smoke, 0.72), 60.0, 1400.0), 0.15, gain=0.55, fade_ms=80)
    for t0, src, rate, g in [
        (0.02, col2, 1.14, 0.95), (0.78, col1, 1.22, 0.90), (1.62, col2, 1.06, 1.05),
        (2.55, col1, 0.94, 1.12), (3.48, col2, 1.18, 1.15), (4.35, col1, 0.86, 1.18), (5.15, col2, 0.98, 0.95),
    ]:
        _place(sc_mix, _eq_band(_resample_speed(src[: int(2.6 * SR)], rate), 75.0, 4400.0), t0, gain=g, fade_ms=35)
    for t_thud, rate, g in [(0.85, 0.62, 0.65), (2.60, 0.55, 0.78), (4.40, 0.50, 0.88)]:
        _place(sc_mix, _eq_band(_resample_speed(exp2[: int(2.0 * SR)], rate), 38.0, 380.0), t_thud, gain=g, fade_ms=25)
    _place(sc_mix, _resample_speed(wood_crackle, 0.88)[: int(5.8 * SR)], 0.20, gain=0.72, fade_ms=50)
    _place(sc_mix, _eq_band(_resample_speed(col2[int(1.1 * SR) :], 0.85), 90.0, 3700.0), 4.95, gain=0.82, fade_ms=60)
    d1, d2 = int(0.068 * SR), int(0.128 * SR)
    refl = _eq_band(sc_mix, 140.0, 2300.0)
    sc_mix[d1:] += refl[:-d1] * 0.28
    sc_mix[d2:] += refl[:-d2] * 0.16
    sc_mix *= np.clip((7.8 - np.arange(n_sc, dtype=np.float32) / SR) / 1.45, 0.0, 1.0) ** 1.2
    _save_wav("SFX_School_Collapse_Full.wav", sc_mix)

    nb = int(2.6 * SR)
    sc_hit = np.zeros(nb, dtype=np.float32)
    _place(sc_hit, _eq_band(_resample_speed(col2[: int(2.4 * SR)], 1.20), 85.0, 4500.0), 0.0, gain=1.0, fade_ms=10)
    _place(sc_hit, _resample_speed(wood_crackle[: int(2.2 * SR)], 0.92), 0.05, gain=0.65, fade_ms=15)
    sc_hit *= np.clip((2.6 - np.arange(nb, dtype=np.float32) / SR) / 0.8, 0.0, 1.0)
    _save_wav("SFX_School_Breach_Hit.wav", sc_hit)

    # =========================================================================
    # 2. KINDERGARTEN (7.4s & 2.5s)
    # =========================================================================
    n_kd = int(7.4 * SR)
    kd_mix = np.zeros(n_kd, dtype=np.float32)
    _place(kd_mix, _eq_band(_resample_speed(col1, 0.62), 55.0, 1100.0), 0.0, gain=0.90, fade_ms=45)
    _place(kd_mix, _eq_band(_resample_speed(smoke, 0.82), 80.0, 1800.0), 0.10, gain=0.60, fade_ms=60)
    crunch_a = col1[int(0.08 * SR) : int(1.45 * SR)]
    crunch_b = col2[int(0.05 * SR) : int(1.55 * SR)]
    rng = np.random.default_rng(77)
    for k in range(14):
        t0 = 0.04 + k * 0.37 + float(rng.uniform(-0.04, 0.04))
        src = crunch_a if k % 2 == 0 else crunch_b
        rate = float(rng.uniform(0.92, 1.34))
        gain = 0.72 + 0.35 * np.sin(min(1.0, t0 / 5.2) * np.pi)
        _place(kd_mix, _eq_band(_resample_speed(src, rate), 95.0, 4100.0), t0, gain=gain, fade_ms=28)
    for t_drop, src_e, rate_e, g_e in [(1.15, exp1, 0.58, 0.82), (2.95, exp2, 0.54, 0.90), (4.55, exp1, 0.52, 0.95)]:
        _place(kd_mix, _eq_band(_resample_speed(src_e[: int(1.9 * SR)], rate_e), 42.0, 420.0), t_drop, gain=g_e, fade_ms=22)
    _place(kd_mix, _eq_band(_resample_speed(col1[int(1.2 * SR) :], 0.92), 110.0, 3800.0), 4.65, gain=0.85, fade_ms=50)
    _place(kd_mix, _eq_band(_resample_speed(col2[int(1.3 * SR) :], 1.08), 140.0, 4000.0), 5.10, gain=0.70, fade_ms=50)
    kd_mix *= np.clip((7.4 - np.arange(n_kd, dtype=np.float32) / SR) / 1.40, 0.0, 1.0) ** 1.2
    _save_wav("SFX_Detsad_Collapse_Full.wav", kd_mix)

    nb_k = int(2.5 * SR)
    kd_hit = np.zeros(nb_k, dtype=np.float32)
    _place(kd_hit, _eq_band(_resample_speed(col1[: int(2.3 * SR)], 1.08), 80.0, 4200.0), 0.0, gain=1.05, fade_ms=10)
    _place(kd_hit, _eq_band(_resample_speed(exp2[: int(1.4 * SR)], 0.65), 45.0, 480.0), 0.02, gain=0.65, fade_ms=15)
    kd_hit *= np.clip((2.5 - np.arange(nb_k, dtype=np.float32) / SR) / 0.75, 0.0, 1.0)
    _save_wav("SFX_Detsad_Breach_Hit.wav", kd_hit)

    # =========================================================================
    # 3. WIDE-SPAN HALL: Kinoteatr "Prometey" & Kafe "Pripyat" (8.2s & 2.7s)
    # =========================================================================
    n_hl = int(8.2 * SR)
    hl_mix = np.zeros(n_hl, dtype=np.float32)
    # Deep wide-span cinema roof-girder groan & sub-bass resonance
    _place(hl_mix, _eq_band(_resample_speed(col2, 0.49), 36.0, 620.0), 0.0, gain=0.95, fade_ms=70)
    _place(hl_mix, _eq_band(_resample_speed(col1, 0.58), 50.0, 980.0), 0.25, gain=0.80, fade_ms=70)
    _place(hl_mix, _eq_band(_resample_speed(smoke, 0.66), 55.0, 1300.0), 0.15, gain=0.62, fade_ms=85)
    # Cascading auditorium roof slabs & foyer masonry pillars
    for t0, src, rate, g in [
        (0.05, col1, 0.88, 1.00), (0.95, col2, 0.82, 1.08), (1.95, col1, 0.76, 1.15),
        (3.05, col2, 0.94, 1.18), (4.10, col1, 0.84, 1.12), (5.15, col2, 0.90, 0.95),
    ]:
        _place(hl_mix, _eq_band(_resample_speed(src[: int(2.8 * SR)], rate), 60.0, 3900.0), t0, gain=g, fade_ms=40)
    # Massive auditorium span slams
    for t_sl, src_e, rate_e, g_e in [(0.75, exp2, 0.48, 0.85), (2.35, exp1, 0.46, 0.95), (4.25, exp2, 0.44, 1.02)]:
        _place(hl_mix, _eq_band(_resample_speed(src_e[: int(2.1 * SR)], rate_e), 34.0, 340.0), t_sl, gain=g_e, fade_ms=28)
    _place(hl_mix, _resample_speed(wood_crackle, 0.78)[: int(6.2 * SR)], 0.25, gain=0.68, fade_ms=55)
    _place(hl_mix, _eq_band(_resample_speed(col1[int(1.0 * SR) :], 0.80), 85.0, 3500.0), 5.20, gain=0.88, fade_ms=65)
    # Wide cinema-hall acoustic reflections (96ms & 188ms warm low-passed slapback)
    dh1, dh2 = int(0.096 * SR), int(0.188 * SR)
    refl_h = _eq_band(hl_mix, 110.0, 1950.0)
    hl_mix[dh1:] += refl_h[:-dh1] * 0.32
    hl_mix[dh2:] += refl_h[:-dh2] * 0.19
    hl_mix *= np.clip((8.2 - np.arange(n_hl, dtype=np.float32) / SR) / 1.55, 0.0, 1.0) ** 1.2
    _save_wav("SFX_Hall_Collapse_Full.wav", hl_mix)

    nb_h = int(2.7 * SR)
    hl_hit = np.zeros(nb_h, dtype=np.float32)
    _place(hl_hit, _eq_band(_resample_speed(col2[: int(2.5 * SR)], 0.96), 70.0, 4100.0), 0.0, gain=1.05, fade_ms=10)
    _place(hl_hit, _eq_band(_resample_speed(exp1[: int(1.5 * SR)], 0.58), 40.0, 420.0), 0.03, gain=0.70, fade_ms=15)
    hl_hit *= np.clip((2.7 - np.arange(nb_h, dtype=np.float32) / SR) / 0.85, 0.0, 1.0)
    _save_wav("SFX_Hall_Breach_Hit.wav", hl_hit)

    # =========================================================================
    # 4. MULTI-STORY HOSPITAL: Poliklinika MSCh-126 (8.4s & 2.7s)
    # =========================================================================
    n_hp = int(8.4 * SR)
    hp_mix = np.zeros(n_hp, dtype=np.float32)
    _place(hp_mix, _eq_band(_resample_speed(col1, 0.50), 38.0, 780.0), 0.0, gain=0.95, fade_ms=65)
    _place(hp_mix, _eq_band(_resample_speed(smoke, 0.62), 55.0, 1500.0), 0.10, gain=0.68, fade_ms=80)
    # 5 distinct progressive concrete-floor pancake waves across the 5-story hospital wing
    for idx_w, (t0, src, rate, g) in enumerate([
        (0.04, col1, 0.98, 1.00),
        (1.12, col2, 0.92, 1.08),
        (2.26, col1, 0.86, 1.15),
        (3.45, col2, 0.80, 1.22),
        (4.68, col1, 0.75, 1.25),
    ]):
        _place(hp_mix, _eq_band(_resample_speed(src[: int(2.7 * SR)], rate), 65.0, 4000.0), t0, gain=g, fade_ms=32)
        e_src = exp1 if idx_w % 2 == 0 else exp2
        _place(hp_mix, _eq_band(_resample_speed(e_src[: int(1.8 * SR)], 0.52), 36.0, 360.0), t0 + 0.18, gain=0.75, fade_ms=24)
    _place(hp_mix, _eq_band(_resample_speed(col2[int(1.0 * SR) :], 0.82), 95.0, 3600.0), 5.35, gain=0.90, fade_ms=60)
    dp1 = int(0.078 * SR)
    refl_p = _eq_band(hp_mix, 125.0, 2100.0)
    hp_mix[dp1:] += refl_p[:-dp1] * 0.24
    hp_mix *= np.clip((8.4 - np.arange(n_hp, dtype=np.float32) / SR) / 1.60, 0.0, 1.0) ** 1.2
    _save_wav("SFX_Hospital_Collapse_Full.wav", hp_mix)

    nb_p = int(2.7 * SR)
    hp_hit = np.zeros(nb_p, dtype=np.float32)
    _place(hp_hit, _eq_band(_resample_speed(col1[: int(2.5 * SR)], 1.02), 75.0, 4200.0), 0.0, gain=1.05, fade_ms=10)
    _place(hp_hit, _eq_band(_resample_speed(exp2[: int(1.5 * SR)], 0.60), 42.0, 450.0), 0.02, gain=0.72, fade_ms=15)
    hp_hit *= np.clip((2.7 - np.arange(nb_p, dtype=np.float32) / SR) / 0.85, 0.0, 1.0)
    _save_wav("SFX_Hospital_Breach_Hit.wav", hp_hit)

    # =========================================================================
    # 5. COMMERCIAL SHOP / PAVILION: Knigi, Svetlyachok, Univermag, Himchistka, KBO, Berizka, Gastronom (7.5s & 2.5s)
    # =========================================================================
    n_sh = int(7.5 * SR)
    sh_mix = np.zeros(n_sh, dtype=np.float32)
    _place(sh_mix, _eq_band(_resample_speed(col2, 0.60), 48.0, 950.0), 0.0, gain=0.92, fade_ms=50)
    _place(sh_mix, _eq_band(_resample_speed(smoke, 0.78), 70.0, 1650.0), 0.12, gain=0.58, fade_ms=65)
    rng_s = np.random.default_rng(314)
    for k in range(11):
        t0 = 0.03 + k * 0.44 + float(rng_s.uniform(-0.04, 0.04))
        src = col2 if k % 2 == 0 else col1
        rate = float(rng_s.uniform(0.88, 1.24))
        gain = 0.78 + 0.36 * np.sin(min(1.0, t0 / 5.0) * np.pi)
        _place(sh_mix, _eq_band(_resample_speed(src[: int(2.1 * SR)], rate), 80.0, 4100.0), t0, gain=gain, fade_ms=30)
    for t_sl, src_e, rate_e, g_e in [(0.90, exp2, 0.56, 0.84), (2.55, exp1, 0.52, 0.92), (4.20, exp2, 0.50, 0.96)]:
        _place(sh_mix, _eq_band(_resample_speed(src_e[: int(1.9 * SR)], rate_e), 40.0, 400.0), t_sl, gain=g_e, fade_ms=22)
    _place(sh_mix, _resample_speed(wood_crackle, 0.94)[: int(5.2 * SR)], 0.18, gain=0.62, fade_ms=45)
    _place(sh_mix, _eq_band(_resample_speed(col1[int(1.1 * SR) :], 0.88), 100.0, 3800.0), 4.80, gain=0.86, fade_ms=55)
    sh_mix *= np.clip((7.5 - np.arange(n_sh, dtype=np.float32) / SR) / 1.40, 0.0, 1.0) ** 1.2
    _save_wav("SFX_Shop_Collapse_Full.wav", sh_mix)

    nb_s = int(2.5 * SR)
    sh_hit = np.zeros(nb_s, dtype=np.float32)
    _place(sh_hit, _eq_band(_resample_speed(col2[: int(2.3 * SR)], 1.12), 80.0, 4300.0), 0.0, gain=1.05, fade_ms=10)
    _place(sh_hit, _resample_speed(wood_crackle[: int(2.0 * SR)], 0.96), 0.04, gain=0.58, fade_ms=14)
    sh_hit *= np.clip((2.5 - np.arange(nb_s, dtype=np.float32) / SR) / 0.75, 0.0, 1.0)
    _save_wav("SFX_Shop_Breach_Hit.wav", sh_hit)

    # =========================================================================
    # 6. RESIDENTIAL PANEL HOUSE (5/9-story): Concrete panels + metal balconies + room woodwork (8.0s & 2.6s)
    # =========================================================================
    n_pn = int(8.0 * SR)
    pn_mix = np.zeros(n_pn, dtype=np.float32)
    _place(pn_mix, _eq_band(_resample_speed(col2, 0.53), 40.0, 820.0), 0.0, gain=0.92, fade_ms=60)
    _place(pn_mix, _eq_band(_resample_speed(smoke, 0.68), 60.0, 1550.0), 0.12, gain=0.62, fade_ms=75)
    for t0, src, rate, g in [
        (0.03, col2, 1.08, 1.00), (0.88, col1, 0.96, 1.08), (1.85, col2, 0.88, 1.15),
        (2.90, col1, 0.82, 1.20), (4.00, col2, 0.92, 1.15), (5.05, col1, 0.86, 0.98),
    ]:
        _place(pn_mix, _eq_band(_resample_speed(src[: int(2.6 * SR)], rate), 68.0, 4200.0), t0, gain=g, fade_ms=34)
    for t_sl, src_e, rate_e, g_e in [(0.70, exp1, 0.55, 0.80), (2.20, exp2, 0.50, 0.92), (3.95, exp1, 0.48, 0.98)]:
        _place(pn_mix, _eq_band(_resample_speed(src_e[: int(1.9 * SR)], rate_e), 38.0, 380.0), t_sl, gain=g_e, fade_ms=25)
    _place(pn_mix, _resample_speed(wood_crackle, 0.86)[: int(5.8 * SR)], 0.16, gain=0.74, fade_ms=50)
    _place(pn_mix, _eq_band(_resample_speed(col2[int(1.0 * SR) :], 0.84), 95.0, 3700.0), 5.10, gain=0.88, fade_ms=60)
    dpn = int(0.072 * SR)
    refl_pn = _eq_band(pn_mix, 130.0, 2200.0)
    pn_mix[dpn:] += refl_pn[:-dpn] * 0.25
    pn_mix *= np.clip((8.0 - np.arange(n_pn, dtype=np.float32) / SR) / 1.50, 0.0, 1.0) ** 1.2
    _save_wav("SFX_Panelka_Collapse_Full.wav", pn_mix)

    nb_pn = int(2.6 * SR)
    pn_hit = np.zeros(nb_pn, dtype=np.float32)
    _place(pn_hit, _eq_band(_resample_speed(col2[: int(2.4 * SR)], 1.14), 78.0, 4400.0), 0.0, gain=1.08, fade_ms=10)
    _place(pn_hit, _resample_speed(wood_crackle[: int(2.1 * SR)], 0.92), 0.03, gain=0.70, fade_ms=14)
    _place(pn_hit, _eq_band(_resample_speed(exp2[: int(1.4 * SR)], 0.62), 44.0, 460.0), 0.02, gain=0.68, fade_ms=15)
    pn_hit *= np.clip((2.6 - np.arange(nb_pn, dtype=np.float32) / SR) / 0.80, 0.0, 1.0)
    _save_wav("SFX_Panelka_Breach_Hit.wav", pn_hit)

    # =========================================================================
    # 7. 16-STORY HIGH-RISE TOWER ("Fujiyama"): Deep monumental 16-floor roar (8.8s & 2.8s)
    # =========================================================================
    n_tw = int(8.8 * SR)
    tw_mix = np.zeros(n_tw, dtype=np.float32)
    _place(tw_mix, _eq_band(_resample_speed(col1, 0.46), 34.0, 680.0), 0.0, gain=1.00, fade_ms=70)
    _place(tw_mix, _eq_band(_resample_speed(col2, 0.52), 45.0, 920.0), 0.30, gain=0.90, fade_ms=70)
    _place(tw_mix, _eq_band(_resample_speed(smoke, 0.58), 50.0, 1450.0), 0.15, gain=0.72, fade_ms=85)
    for idx_t, (t0, src, rate, g) in enumerate([
        (0.04, col1, 0.94, 1.02), (1.05, col2, 0.88, 1.10), (2.10, col1, 0.82, 1.18),
        (3.20, col2, 0.76, 1.24), (4.35, col1, 0.72, 1.28), (5.45, col2, 0.80, 1.10),
    ]):
        _place(tw_mix, _eq_band(_resample_speed(src[: int(2.8 * SR)], rate), 58.0, 3950.0), t0, gain=g, fade_ms=36)
        es = exp2 if idx_t % 2 == 0 else exp1
        _place(tw_mix, _eq_band(_resample_speed(es[: int(2.0 * SR)], 0.46), 32.0, 340.0), t0 + 0.16, gain=0.82, fade_ms=26)
    _place(tw_mix, _resample_speed(wood_crackle, 0.80)[: int(6.4 * SR)], 0.22, gain=0.68, fade_ms=55)
    _place(tw_mix, _eq_band(_resample_speed(col1[int(0.9 * SR) :], 0.78), 88.0, 3550.0), 5.65, gain=0.92, fade_ms=65)
    dtw = int(0.088 * SR)
    refl_tw = _eq_band(tw_mix, 115.0, 2000.0)
    tw_mix[dtw:] += refl_tw[:-dtw] * 0.28
    tw_mix *= np.clip((8.8 - np.arange(n_tw, dtype=np.float32) / SR) / 1.65, 0.0, 1.0) ** 1.2
    _save_wav("SFX_Tower16_Collapse_Full.wav", tw_mix)

    nb_tw = int(2.8 * SR)
    tw_hit = np.zeros(nb_tw, dtype=np.float32)
    _place(tw_hit, _eq_band(_resample_speed(col1[: int(2.5 * SR)], 0.98), 72.0, 4200.0), 0.0, gain=1.08, fade_ms=10)
    _place(tw_hit, _eq_band(_resample_speed(exp1[: int(1.6 * SR)], 0.56), 38.0, 430.0), 0.02, gain=0.75, fade_ms=15)
    tw_hit *= np.clip((2.8 - np.arange(nb_tw, dtype=np.float32) / SR) / 0.85, 0.0, 1.0)
    _save_wav("SFX_Tower16_Breach_Hit.wav", tw_hit)

    print("ALL_7_REAL_STUDIO_FOLEY_PROFILES_OK=1", flush=True)


if __name__ == "__main__":
    main()
