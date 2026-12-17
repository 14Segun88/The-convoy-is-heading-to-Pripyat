# -*- coding: utf-8 -*-
"""
Volumetric Pripyat Urban Combat Audio Remaster (`remaster_volumetric_combat_audio.py`):
- Backs up pre-volumetric WAVs into `ue4_ready/audio_pre_volumetric_backup/` on first run
  and always masters cleanly from backup (100% idempotent).
- Masters 3D point-source sounds into 1-channel MONO with sub-bass punch (40-85 Hz)
  and concrete-canyon early/late slapback reflections so UE 4.27 3D spatialization +
  distance LPF creates authentic, deep, volumetric urban acoustics.
- Masters 1st-person AK-47, GP-25 launch, and War City Ambience into wide 2-channel
  STEREO with asymmetric L/R Haas concrete courtyard reflections.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import wave
import numpy as np

SR = 44100
READY_ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready")
AK_DIR = READY_ROOT / "ak47_kit"
AUD_DIR = READY_ROOT / "audio"
BACKUP_ROOT = READY_ROOT / "audio_pre_volumetric_backup"

STEREO_WIDE = {
    "SFX_AK47_Shot.wav",
    "SFX_AK47_Shot_1.wav",
    "SFX_AK47_Shot_2.wav",
    "SFX_AK47_Shot_3.wav",
    "SFX_AK47_Tail.wav",
    "SFX_GP25_Launch.wav",
    "SFX_War_City_Ambience_Loop.wav",
}

HEAVY_BLASTS = {
    "SFX_Arty_Impact_Close.wav",
    "SFX_Arty_Impact_Far.wav",
    "SFX_Arty_Bldg_Blast_1.wav",
    "SFX_Arty_Bldg_Blast_2.wav",
    "SFX_Arty_Bldg_Blast_Far.wav",
    "SFX_FPV_Bldg_Blast_1.wav",
    "SFX_FPV_Bldg_Blast_2.wav",
    "SFX_GP25_Boom.wav",
    "SFX_Wall_Breach_1.wav",
    "SFX_Wall_Breach_2.wav",
    "SFX_Bldg_Rubble_Cascade.wav",
}

SHELL_FLIGHT = {
    "SFX_Arty_Distant_Fire.wav",
    "SFX_Arty_Shell_Flight_1.wav",
    "SFX_Arty_Shell_Flight_2.wav",
    "SFX_Arty_Incoming_Whistle.wav",
    "SFX_Arty_Incoming_Whistle_2.wav",
    "SFX_Arty_Canyon_Echo.wav",
}

GUN_3D = {
    "SFX_AA_ZU23_Burst_Close.wav",
    "SFX_AA_ZU23_Burst_Far.wav",
    "SFX_AA_Autocannon_Burst.wav",
    "SFX_AA_Vulcan_Burst_Close.wav",
    "SFX_AA_Vulcan_Burst_Far.wav",
    "SFX_AA_Tracer_Whiz.wav",
    "SFX_AA_Reload_Clank.wav",
    "SFX_AK47_NPC_Burst_Close.wav",
    "SFX_AK47_NPC_Burst_Far.wav",
    "SFX_AK47_Urban_Echo.wav",
    "SFX_SignalFlare_Launch.wav",
    "SFX_SignalFlare_Burn.wav",
    "SFX_FPV_Dive_Scream.wav",
}


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2 or not raw:
        return np.zeros((0, 1), dtype=np.float32), sr
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch >= 2:
        n = (len(pcm) // ch) * ch
        pcm = pcm[:n].reshape(-1, ch)
    else:
        pcm = pcm.reshape(-1, 1)
    return pcm, sr


def _write_wav(path: Path, data: np.ndarray, sr: int) -> None:
    arr = np.clip(data, -0.99, 0.99)
    pcm = (arr * 32767.0).astype(np.int16)
    ch = 1 if pcm.ndim == 1 else pcm.shape[1]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _lowpass_fft(sig: np.ndarray, sr: int, cutoff_hz: float) -> np.ndarray:
    n = len(sig)
    if n < 8:
        return sig.copy()
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    H = 1.0 / (1.0 + np.power(freqs / max(20.0, cutoff_hz), 4))
    spec = np.fft.rfft(sig) * H
    return np.fft.irfft(spec, n=n).astype(np.float32)


def _highpass_fft(sig: np.ndarray, sr: int, cutoff_hz: float) -> np.ndarray:
    return sig - _lowpass_fft(sig, sr, cutoff_hz)


def _add_taps(sig: np.ndarray, sr: int, taps: list[tuple[float, float, float]]) -> np.ndarray:
    """Adds damped early/late reflection taps: list of (delay_s, gain, lp_hz)."""
    out = sig.copy()
    for d_s, g, lp in taps:
        shift = int(d_s * sr)
        if shift <= 0 or shift >= len(sig):
            continue
        wet = _lowpass_fft(sig, sr, lp) if lp < 16000.0 else sig
        out[shift:] += wet[: len(sig) - shift] * g
    return out


def _master_heavy_blast(mono: np.ndarray, sr: int) -> np.ndarray:
    n = len(mono)
    # 1. Sub-bass punch boost (38..90 Hz) on initial 350ms + harmonic body
    sub = _lowpass_fft(mono, sr, 90.0)
    sub = _highpass_fft(sub, sr, 32.0)
    t_env = np.exp(-np.arange(n, dtype=np.float32) / (0.35 * sr))
    sub_drive = np.tanh(sub * (1.8 + 1.4 * t_env)) * 0.58

    # 2. Urban concrete-canyon diffused slapback reflections
    taps = [
        (0.037, 0.24, 3200.0),
        (0.079, 0.19, 2600.0),
        (0.134, 0.14, 2100.0),
        (0.211, 0.11, 1700.0),
        (0.318, 0.08, 1300.0),
        (0.460, 0.05, 950.0),
    ]
    out = mono + sub_drive
    out = _add_taps(out, sr, taps)
    # Soft limit to -0.7 dBFS
    peak = max(1e-4, float(np.max(np.abs(out))))
    out = np.tanh((out / peak) * 1.38) * 0.91
    return out.astype(np.float32)


def _master_shell_flight(mono: np.ndarray, sr: int) -> np.ndarray:
    body = _lowpass_fft(_highpass_fft(mono, sr, 110.0), sr, 600.0) * 0.35
    out = _add_taps(mono + body, sr, [(0.065, 0.22, 2600.0), (0.148, 0.15, 1900.0), (0.275, 0.09, 1350.0)])
    peak = max(1e-4, float(np.max(np.abs(out))))
    return (np.tanh((out / peak) * 1.22) * 0.88).astype(np.float32)


def _master_gun_3d(mono: np.ndarray, sr: int) -> np.ndarray:
    # Muzzle punch (90..210 Hz) + supersonic mechanical crack (2.0..5.2 kHz)
    thump = _lowpass_fft(_highpass_fft(mono, sr, 85.0), sr, 210.0) * 0.42
    crack = _lowpass_fft(_highpass_fft(mono, sr, 1900.0), sr, 5400.0) * 0.24
    out = _add_taps(mono + thump + crack, sr, [(0.034, 0.22, 3400.0), (0.076, 0.15, 2500.0), (0.142, 0.09, 1800.0)])
    peak = max(1e-4, float(np.max(np.abs(out))))
    return (np.tanh((out / peak) * 1.28) * 0.90).astype(np.float32)


def _master_wide_stereo(data: np.ndarray, sr: int) -> np.ndarray:
    base_l = data[:, 0]
    base_r = data[:, 1] if data.shape[1] >= 2 else data[:, 0]
    mid = 0.5 * (base_l + base_r)
    body = _lowpass_fft(_highpass_fft(mid, sr, 75.0), sr, 190.0) * 0.34
    dry_l = base_l + body
    dry_r = base_r + body
    # Asymmetric L/R Haas urban reflections
    out_l = _add_taps(dry_l, sr, [(0.029, 0.23, 3500.0), (0.083, 0.15, 2600.0), (0.167, 0.09, 1850.0)])
    out_r = _add_taps(dry_r, sr, [(0.037, 0.23, 3400.0), (0.097, 0.15, 2500.0), (0.189, 0.09, 1750.0)])
    # Mild cross-reflection depth
    sh1 = int(0.051 * sr)
    if sh1 < len(mid):
        wet_c = _lowpass_fft(mid, sr, 2400.0) * 0.12
        out_l[sh1:] += wet_c[: len(mid) - sh1]
        out_r[sh1:] -= wet_c[: len(mid) - sh1] * 0.65
    st = np.stack([out_l, out_r], axis=-1)
    peak = max(1e-4, float(np.max(np.abs(st))))
    return (np.tanh((st / peak) * 1.25) * 0.91).astype(np.float32)


def _ensure_backup(src_dir: Path, sub: str) -> Path:
    bdir = BACKUP_ROOT / sub
    bdir.mkdir(parents=True, exist_ok=True)
    for wav in src_dir.glob("*.wav"):
        bk = bdir / wav.name
        if not bk.exists():
            shutil.copy2(wav, bk)
    return bdir


def main():
    bk_ak = _ensure_backup(AK_DIR, "ak47_kit")
    bk_aud = _ensure_backup(AUD_DIR, "audio")

    processed_mono, processed_stereo = 0, 0

    for src in sorted(bk_ak.glob("*.wav")):
        data, sr = _read_wav(src)
        if data.shape[0] < 64:
            continue
        dst = AK_DIR / src.name
        nm = src.name
        if nm in STEREO_WIDE:
            out = _master_wide_stereo(data, sr)
            _write_wav(dst, out, sr)
            processed_stereo += 1
        elif nm in HEAVY_BLASTS:
            mono = data.mean(axis=1)
            _write_wav(dst, _master_heavy_blast(mono, sr), sr)
            processed_mono += 1
        elif nm in SHELL_FLIGHT:
            mono = data.mean(axis=1)
            _write_wav(dst, _master_shell_flight(mono, sr), sr)
            processed_mono += 1
        elif nm in GUN_3D:
            mono = data.mean(axis=1)
            _write_wav(dst, _master_gun_3d(mono, sr), sr)
            processed_mono += 1
        # Leave UI beeps, footsteps, reload foley untouched

    for src in sorted(bk_aud.glob("*.wav")):
        data, sr = _read_wav(src)
        if data.shape[0] < 64:
            continue
        dst = AUD_DIR / src.name
        nm = src.name
        if ("Breach_Hit" in nm) or ("Collapse_Full" in nm) or nm.startswith("SFX_BC2_"):
            mono = data.mean(axis=1)
            _write_wav(dst, _master_heavy_blast(mono, sr), sr)
            processed_mono += 1

    print(f"VOLUMETRIC_AUDIO_OK=1 mono_3d={processed_mono} stereo_wide={processed_stereo}")


if __name__ == "__main__":
    main()
