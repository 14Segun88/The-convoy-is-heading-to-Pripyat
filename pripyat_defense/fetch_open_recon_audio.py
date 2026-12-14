# -*- coding: utf-8 -*-
"""
Open-Source CC0 / CC BY-SA / Public Domain Recon Drone Audio Fetcher & Master (`fetch_open_recon_audio.py`):
  1. Downloads 5 verified open-source audio recordings into `D:/AirSim_UE4/StalkerPripyat2009/raw_cc0_audio/recon_drone/`
     and writes `LICENSES_RECON_OPEN.json`:
       - Freesound #743849 (CC0 1.0): DJI Mavic Mini 2 quadcopter idle hover loop by `qubodup`
       - Wikimedia Commons `Propeller-plane-flying-steady-01.wav` (CC BY-SA 4.0): steady UAV rotor texture
       - Wikimedia Commons `Pocket_camera_start_and_shut_down.ogg` (Public Domain): motorized optical zoom lens servo
       - Wikimedia Commons `Canon_T50_shutter_noise.ogg` (CC BY-SA 3.0): mechanical FLIR NUC shutter snap
       - Wikimedia Commons `Static_B.wav` (CC0 1.0): tactical radio link squelch/static
  2. Decodes all sources via headless Blender `aud` to 44.1 kHz 16-bit stereo PCM.
  3. Builds seamless equal-power crossfade-looped rotor tracks + zoom, thermal, link & laser-mark SFX into
     `D:/AirSim_UE4/StalkerPripyat2009/ue4_ready/ak47_kit/`.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request
import wave
from pathlib import Path

import numpy as np

SR = 44100
RAW_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\raw_cc0_audio\recon_drone")
AK_KIT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit")
BLENDER_EXE = r"D:\Blender\blender.exe"

RECON_OPEN_SOURCES = [
    {
        "key": "mavic_hover",
        "filename": "mavic_hover_cc0.ogg",
        "url": "https://cdn.freesound.org/previews/743/743849_9034501-hq.ogg",
        "page": "https://freesound.org/people/qubodup/sounds/743849/",
        "license": "CC0 1.0",
        "role": "DJI Mavic Mini 2 quadcopter hover loop by qubodup",
    },
    {
        "key": "prop_steady",
        "filename": "propeller_steady.wav",
        "url": "https://upload.wikimedia.org/wikipedia/commons/3/38/Propeller-plane-flying-steady-01.wav",
        "page": "https://commons.wikimedia.org/wiki/File:Propeller-plane-flying-steady-01.wav",
        "license": "CC BY-SA 4.0",
        "role": "Steady propeller airframe acoustic texture",
    },
    {
        "key": "zoom_servo",
        "filename": "pocket_cam_servo.ogg",
        "url": "https://upload.wikimedia.org/wikipedia/commons/7/7d/Pocket_camera_start_and_shut_down.ogg",
        "page": "https://commons.wikimedia.org/wiki/File:Pocket_camera_start_and_shut_down.ogg",
        "license": "Public domain",
        "role": "Motorized optical zoom lens extension/retraction servo",
    },
    {
        "key": "shutter_click",
        "filename": "canon_t50_shutter.ogg",
        "url": "https://upload.wikimedia.org/wikipedia/commons/8/88/Canon_T50_shutter_noise.ogg",
        "page": "https://commons.wikimedia.org/wiki/File:Canon_T50_shutter_noise.ogg",
        "license": "CC BY-SA 3.0",
        "role": "Mechanical FLIR NUC shutter calibration snap",
    },
    {
        "key": "radio_static",
        "filename": "radio_static_b.wav",
        "url": "https://upload.wikimedia.org/wikipedia/commons/7/77/Static_B.wav",
        "page": "https://commons.wikimedia.org/wiki/File:Static_B.wav",
        "license": "CC0 1.0",
        "role": "Radio video-link squelch & telemetry static burst",
    },
]


def _download_file(url: str, dst: Path) -> None:
    if dst.exists() and dst.stat().st_size > 256:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "PripyatDefenseReconAudio/1.0 (OpenSourceCC0AssetFetcher)"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    if not data or len(data) < 256:
        raise RuntimeError(f"Empty download from {url}")
    dst.write_bytes(data)


def _ensure_sources() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if not os.path.exists(BLENDER_EXE):
        raise RuntimeError(f"Missing Blender decoder at {BLENDER_EXE}")
    for src in RECON_OPEN_SOURCES:
        _download_file(src["url"], RAW_DIR / src["filename"])
    (RAW_DIR / "LICENSES_RECON_OPEN.json").write_text(
        json.dumps({"sources": RECON_OPEN_SOURCES}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _batch_decode_via_blender(files: list[Path]) -> None:
    decoded_dir = RAW_DIR / "_decoded44k"
    decoded_dir.mkdir(parents=True, exist_ok=True)
    todo: list[tuple[str, str]] = []
    for p in files:
        wav44 = decoded_dir / f"{p.stem}_44k.wav"
        if (not wav44.exists()) or wav44.stat().st_mtime < p.stat().st_mtime:
            todo.append((str(p), str(wav44)))
    if not todo:
        return

    expr = (
        "import wave, numpy as np, aud\n"
        f"pairs = {todo!r}\n"
        "for src, dst in pairs:\n"
        "    snd = aud.Sound(src)\n"
        "    sr = int(snd.specs[0]) or 44100\n"
        "    arr = np.asarray(snd.data(), dtype=np.float32)\n"
        "    if arr.ndim == 1:\n"
        "        arr = np.stack([arr, arr], axis=1)\n"
        "    elif arr.shape[1] == 1:\n"
        "        arr = np.concatenate([arr, arr], axis=1)\n"
        "    elif arr.shape[1] > 2:\n"
        "        arr = arr[:, :2]\n"
        "    if sr != 44100:\n"
        "        n_out = max(16, int(len(arr) * 44100 / float(sr)))\n"
        "        xp = np.arange(len(arr), dtype=np.float32)\n"
        "        xi = np.linspace(0.0, len(arr) - 1, n_out, dtype=np.float32)\n"
        "        arr = np.stack([np.interp(xi, xp, arr[:, 0]), np.interp(xi, xp, arr[:, 1])], axis=1).astype(np.float32)\n"
        "    pcm = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)\n"
        "    with wave.open(dst, 'wb') as wf:\n"
        "        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(44100); wf.writeframes(pcm.tobytes())\n"
        "print('RECON_BLENDER_DECODED_OK=' + str(len(pairs)))\n"
    )
    script_p = decoded_dir / "_decode_recon.py"
    script_p.write_text(expr, encoding="utf-8")
    subprocess.run([BLENDER_EXE, "-b", "--python", str(script_p)], check=True)


def _load_decoded(p: Path) -> np.ndarray:
    wav44 = RAW_DIR / "_decoded44k" / f"{p.stem}_44k.wav"
    if not wav44.exists():
        _batch_decode_via_blender([p])
    with wave.open(str(wav44), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    arr = (np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0).reshape(-1, 2)
    return arr - np.mean(arr, axis=0, keepdims=True)


def _fade(sig: np.ndarray, fi_ms: float = 4.0, fo_ms: float = 20.0) -> np.ndarray:
    out = sig.copy()
    fi = min(len(out) // 3, max(0, int(fi_ms * 0.001 * SR)))
    fo = min(len(out) // 2, max(0, int(fo_ms * 0.001 * SR)))
    if fi > 1:
        w = np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
        out[:fi] *= w
    if fo > 1:
        w = np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
        out[-fo:] *= w
    return out


def _resamp(sig: np.ndarray, rate: float) -> np.ndarray:
    if abs(rate - 1.0) < 1e-4 or len(sig) < 8:
        return sig.copy()
    n = max(8, int(len(sig) / float(rate)))
    xp = np.arange(len(sig), dtype=np.float32)
    x = np.linspace(0.0, len(sig) - 1, n, dtype=np.float32)
    l = np.interp(x, xp, sig[:, 0])
    r = np.interp(x, xp, sig[:, 1])
    return np.stack([l, r], axis=1).astype(np.float32)


def _fft_eq(sig: np.ndarray, f_lo: float, f_hi: float) -> np.ndarray:
    n = len(sig)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    lw = max(14.0, f_lo * 0.25)
    hw = max(80.0, f_hi * 0.25)
    mask = np.clip((freqs - (f_lo - lw)) / lw, 0.0, 1.0) * np.clip(((f_hi + hw) - freqs) / hw, 0.0, 1.0)
    l = np.fft.irfft(np.fft.rfft(sig[:, 0]) * mask, n=n)
    r = np.fft.irfft(np.fft.rfft(sig[:, 1]) * mask, n=n)
    return np.stack([l, r], axis=1).astype(np.float32)


def _trim_active(sig: np.ndarray, thresh: float = 0.08, pre_ms: float = 6.0) -> np.ndarray:
    env = np.max(np.abs(sig), axis=1)
    pk = float(np.max(env)) or 1.0
    hits = np.flatnonzero(env >= pk * thresh)
    if len(hits) == 0:
        return sig
    i0 = max(0, int(hits[0]) - int(pre_ms * 0.001 * SR))
    return sig[i0:]


def _equal_power_loop(sig: np.ndarray, dur_s: float, overlap_s: float = 0.35, start_s: float = 0.45) -> np.ndarray:
    i0 = min(max(0, int(start_s * SR)), max(0, len(sig) // 4))
    sub = sig[i0:]
    n = int(dur_s * SR)
    m = int(overlap_s * SR)
    if len(sub) < n + m:
        reps = (n + m) // max(1, len(sub)) + 2
        sub = np.tile(sub, (reps, 1))
    a = sub[:n].copy()
    b = sub[n : n + m]
    t = np.linspace(0.0, np.pi * 0.5, m, dtype=np.float32)[:, None]
    a[:m] = a[:m] * np.sin(t) + b * np.cos(t)
    return a


def _synth_beep(freq0: float, freq1: float, dur_s: float, amp: float = 0.32) -> np.ndarray:
    n = max(16, int(dur_s * SR))
    t = np.arange(n, dtype=np.float32) / SR
    f = np.linspace(freq0, freq1, n, dtype=np.float32)
    ph = 2.0 * np.pi * np.cumsum(f) / SR
    env = np.maximum(0.0, np.sin(np.pi * np.linspace(0.0, 1.0, n, dtype=np.float32))) ** 0.45
    tone = (np.sin(ph) * env * amp).astype(np.float32)
    return np.stack([tone, tone], axis=1)


def _save_wav(out_path: Path, sig: np.ndarray, drive: float = 1.4, target_peak: float = 0.80, apply_fade: bool = True) -> dict:
    s = sig.astype(np.float32)
    s = s - np.mean(s, axis=0, keepdims=True)
    pk = float(np.max(np.abs(s))) or 1.0
    s = np.tanh((s / pk) * float(drive)) / np.tanh(float(drive))
    pk2 = float(np.max(np.abs(s))) or 1.0
    s = s * (float(target_peak) / pk2)
    if apply_fade:
        s = _fade(s, fi_ms=2.0, fo_ms=18.0)
    final_pk = float(np.max(np.abs(s)))
    final_rms = float(np.sqrt(np.mean(s * s)))
    pcm = np.clip(s * 32767.0, -32768, 32767).astype(np.int16)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return {"file": out_path.name, "dur": len(s) / SR, "rms": final_rms, "peak": final_pk}


def build_all() -> None:
    _ensure_sources()
    _batch_decode_via_blender([RAW_DIR / s["filename"] for s in RECON_OPEN_SOURCES])

    mavic = _load_decoded(RAW_DIR / "mavic_hover_cc0.ogg")
    prop = _load_decoded(RAW_DIR / "propeller_steady.wav")
    zoom_raw = _load_decoded(RAW_DIR / "pocket_cam_servo.ogg")
    shutter_raw = _load_decoded(RAW_DIR / "canon_t50_shutter.ogg")
    static_raw = _load_decoded(RAW_DIR / "radio_static_b.wav")

    report: list[dict] = []

    # 1 & 2) Seamless Drone Hover & Fast Flight Loops (CC0 Mavic Mini 2 + light prop airframe)
    hover_m = _equal_power_loop(mavic, dur_s=3.0, overlap_s=0.38, start_s=0.5)
    hover_p = _equal_power_loop(_fft_eq(prop, 75.0, 950.0), dur_s=3.0, overlap_s=0.38, start_s=0.8)
    hover_mix = 0.84 * _fft_eq(hover_m, 70.0, 6200.0) + 0.18 * hover_p
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Hover_Loop.wav", hover_mix, drive=1.25, target_peak=0.72, apply_fade=False))

    flight_m = _equal_power_loop(_resamp(mavic, 1.14), dur_s=2.6, overlap_s=0.35, start_s=0.4)
    flight_p = _equal_power_loop(_resamp(_fft_eq(prop, 90.0, 1400.0), 1.10), dur_s=2.6, overlap_s=0.35, start_s=0.6)
    flight_mix = 0.80 * _fft_eq(flight_m, 95.0, 7400.0) + 0.28 * flight_p
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Flight_Loop.wav", flight_mix, drive=1.35, target_peak=0.78, apply_fade=False))

    # 3 & 4) Motorized Optical Zoom Servo (Public Domain pocket camera extend/retract)
    z_act = _trim_active(zoom_raw, thresh=0.10, pre_ms=4.0)
    z_in = _fft_eq(z_act[: int(0.26 * SR)], 220.0, 5400.0)
    z_out = _fft_eq(_resamp(z_act[: int(0.28 * SR)], 0.90)[: int(0.26 * SR)], 200.0, 4800.0)
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Zoom_In.wav", z_in, drive=1.45, target_peak=0.74))
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Zoom_Out.wav", z_out, drive=1.45, target_peak=0.72))

    # 5 & 6) Mechanical FLIR NUC Shutter Calibration Snap (Canon T50 CC BY-SA 3.0)
    sh_act = _trim_active(shutter_raw, thresh=0.12, pre_ms=3.0)
    sh_clip = _fft_eq(sh_act[: int(0.22 * SR)], 140.0, 7200.0)
    th_on = np.zeros((int(0.28 * SR), 2), dtype=np.float32)
    th_on[: len(sh_clip)] += 0.88 * sh_clip
    ping_on = _synth_beep(1650.0, 2050.0, 0.085, amp=0.30)
    th_on[int(0.05 * SR) : int(0.05 * SR) + len(ping_on)] += ping_on
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Thermal_On.wav", th_on, drive=1.50, target_peak=0.82))

    th_off = np.zeros((int(0.22 * SR), 2), dtype=np.float32)
    th_off[: len(sh_clip)] += 0.78 * _resamp(sh_clip, 0.94)[: len(th_off)]
    ping_off = _synth_beep(1450.0, 1020.0, 0.070, amp=0.22)
    th_off[int(0.04 * SR) : int(0.04 * SR) + len(ping_off)] += ping_off
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Thermal_Off.wav", th_off, drive=1.40, target_peak=0.76))

    # 7 & 8) Radio Link Connect / Disconnect (CC0 Static_B + clean digital telemetry squelch)
    st_clip = _fft_eq(np.tile(static_raw, (3, 1))[: int(0.38 * SR)], 350.0, 4200.0)
    link_on = 0.55 * _fade(st_clip, fi_ms=8.0, fo_ms=65.0)
    ch1 = _synth_beep(1180.0, 1480.0, 0.065, amp=0.35)
    ch2 = _synth_beep(1680.0, 1980.0, 0.080, amp=0.38)
    link_on[int(0.05 * SR) : int(0.05 * SR) + len(ch1)] += ch1
    link_on[int(0.14 * SR) : int(0.14 * SR) + len(ch2)] += ch2
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Link_On.wav", link_on, drive=1.45, target_peak=0.80))

    link_off = 0.50 * _fade(st_clip[: int(0.28 * SR)], fi_ms=6.0, fo_ms=85.0)
    cd1 = _synth_beep(1550.0, 950.0, 0.095, amp=0.32)
    link_off[int(0.04 * SR) : int(0.04 * SR) + len(cd1)] += cd1
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Link_Off.wav", link_off, drive=1.40, target_peak=0.76))

    # 9) Laser Rangefinder Target Mark (Shutter micro-click + double lock tone)
    mk = np.zeros((int(0.20 * SR), 2), dtype=np.float32)
    mk_c = sh_clip[: int(0.055 * SR)]
    mk[: len(mk_c)] += 0.45 * mk_c
    b1 = _synth_beep(2150.0, 2150.0, 0.042, amp=0.45)
    b2 = _synth_beep(2680.0, 2680.0, 0.055, amp=0.50)
    mk[int(0.02 * SR) : int(0.02 * SR) + len(b1)] += b1
    mk[int(0.085 * SR) : int(0.085 * SR) + len(b2)] += b2
    report.append(_save_wav(AK_KIT_DIR / "SFX_Recon_Mark.wav", mk, drive=1.30, target_peak=0.78))

    for r in report:
        with wave.open(str(AK_KIT_DIR / r["file"]), "rb") as wf:
            assert wf.getframerate() == 44100 and wf.getnchannels() == 2 and wf.getsampwidth() == 2
        assert 0.35 <= r["peak"] <= 0.96, f"Bad peak in {r}"
        print(f"[OK] {r['file']:28s} dur={r['dur']:.2f}s rms={r['rms']:.4f} peak={r['peak']:.3f}", flush=True)

    print(f"RECON_OPEN_AUDIO_OK=1 count={len(report)}", flush=True)


if __name__ == "__main__":
    build_all()
