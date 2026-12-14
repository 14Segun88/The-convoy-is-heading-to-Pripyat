# -*- coding: utf-8 -*-
"""
CC0 1.0 Public Domain Open-Source Audio Fetcher & BF:BC2 "War Tapes" Mastering Pipeline
(`fetch_open_bfbc_audio.py`):
  - Downloads & caches real recorded CC0 firearm, reload foley, demolition explosion, and
    concrete/stone fracture audio from OpenGameArt into `D:/AirSim_UE4/StalkerPripyat2009/raw_cc0_audio/`.
  - Decodes all OGG/WAV inputs via `ffmpeg.exe` to 44.1 kHz 16-bit PCM.
  - Slices real transients and masters BF:BC2-style "War Tapes" stereo WAVs into `ak47_kit/`
    plus 3D-spatialized mono WAVs into `audio/` with zero clipping (`0.65 <= peak <= 0.96`).
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.parse
import urllib.request
import wave
import zipfile
from pathlib import Path

import numpy as np

SR = 44100
RAW_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\raw_cc0_audio")
AK_KIT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit")
AUDIO_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\audio")
FFMPEG_EXE = r"D:\Blender\blender.exe"

CC0_SOURCES = [
    {
        "key": "ak47_ogg",
        "filename": "ak47.ogg",
        "url": "https://opengameart.org/sites/default/files/ak47.ogg",
        "page": "https://opengameart.org/content/the-free-firearm-sound-library",
        "license": "CC0 1.0",
        "role": "Real outdoor AK-47 shots + echo tail",
    },
    {
        "key": "rifle_sounds_zip",
        "filename": "sounds.zip",
        "url": "https://opengameart.org/sites/default/files/sounds.zip",
        "page": "https://opengameart.org/content/gunshot-sounds",
        "license": "CC0 1.0",
        "role": "Real 7.62x39mm SKS live-fire body punch",
        "extract": ["sounds/sks.wav"],
    },
    {
        "key": "ar_reload",
        "filename": "assaultriflereload1_0.wav",
        "url": "https://opengameart.org/sites/default/files/assaultriflereload1_0.wav",
        "page": "https://opengameart.org/content/gun-reload-sounds",
        "license": "CC0 1.0",
        "role": "Assault rifle magazine release & insert foley",
    },
    {
        "key": "gun_reload_1",
        "filename": "gunreload1.wav",
        "url": "https://opengameart.org/sites/default/files/gunreload1.wav",
        "page": "https://opengameart.org/content/gun-reload-sounds",
        "license": "CC0 1.0",
        "role": "Bolt rack & mechanical receiver snap",
    },
    {
        "key": "clipload_1",
        "filename": "clipload1.wav",
        "url": "https://opengameart.org/sites/default/files/clipload1.wav",
        "page": "https://opengameart.org/content/gun-reload-sound-effects",
        "license": "CC0 1.0",
        "role": "Metallic mag latch click",
    },
    {
        "key": "clipload_2",
        "filename": "clipload2.wav",
        "url": "https://opengameart.org/sites/default/files/clipload2.wav",
        "page": "https://opengameart.org/content/gun-reload-sound-effects",
        "license": "CC0 1.0",
        "role": "Steel catch lock / dry-fire snap",
    },
    {
        "key": "equip_clicks",
        "filename": "equipmentclicks.wav",
        "url": "https://opengameart.org/sites/default/files/equipmentclicks.wav",
        "page": "https://opengameart.org/content/equipment-clicks-ii",
        "license": "CC0 1.0",
        "role": "Tactical gear/pouch draw & click",
    },
    {
        "key": "starninjas_reload_zip",
        "filename": "gun_reload_-_starninjas.zip",
        "url": "https://opengameart.org/sites/default/files/gun_reload_-_starninjas.zip",
        "page": "https://opengameart.org/content/2-gun-reloads",
        "license": "CC0 1.0",
        "role": "Mechanical reload variations",
        "extract": ["gun_reload.1.ogg", "gun_reload.2.ogg"],
    },
    {
        "key": "exp_close",
        "filename": "explosion.wav",
        "url": "https://opengameart.org/sites/default/files/explosion.wav",
        "page": "https://opengameart.org/content/explosion-0",
        "license": "CC0 1.0",
        "role": "Close detonation crack & punch",
    },
    {
        "key": "dynamite_wav",
        "filename": "Dynamite_with_sensor.wav",
        "url": "https://opengameart.org/sites/default/files/Dynamite%20with%20sensor.wav",
        "page": "https://opengameart.org/content/dynamite-sound-effect",
        "license": "CC0 1.0",
        "role": "Demolition shaped-charge blast (post-peak)",
    },
    {
        "key": "muffled_exp",
        "filename": "Muffled_Distant_Explosion.wav",
        "url": "https://opengameart.org/sites/default/files/NenadSimic%20-%20Muffled%20Distant%20Explosion.wav",
        "page": "https://opengameart.org/content/muffled-distant-explosion",
        "license": "CC0 1.0",
        "role": "Sub-bass shockwave & outdoor canyon tail",
    },
    {
        "key": "rock_break",
        "filename": "rock_break.ogg",
        "url": "https://opengameart.org/sites/default/files/rock_break.ogg",
        "page": "https://opengameart.org/content/breaking-rock",
        "license": "CC0 1.0",
        "role": "Concrete/masonry fracture crack",
    },
    {
        "key": "cave_in",
        "filename": "cave_in_-_starninjas.ogg",
        "url": "https://opengameart.org/sites/default/files/cave_in_-_starninjas.ogg",
        "page": "https://opengameart.org/content/cave-in",
        "license": "CC0 1.0",
        "role": "Heavy collapsing rubble rumble",
    },
    {
        "key": "bfh_debris_zip",
        "filename": "sfx_breaking_and_falling.zip",
        "url": "https://opengameart.org/sites/default/files/sfx_breaking_and_falling.zip",
        "page": "https://opengameart.org/content/75-cc0-breaking-falling-hit-sfx",
        "license": "CC0 1.0",
        "role": "Shattering & falling rubble chunks",
        "extract": [
            "bfh1_breaking_01.ogg",
            "bfh1_breaking_02.ogg",
            "bfh1_breaking_03.ogg",
            "bfh1_falling_01.ogg",
            "bfh1_falling_02.ogg",
            "bfh1_falling_03.ogg",
            "bfh1_falling_04.ogg",
            "bfh1_falling_05.ogg",
            "bfh1_falling_06.ogg",
        ],
    },
]


def _download_file(url: str, dst: Path) -> None:
    if dst.exists() and dst.stat().st_size > 256:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    if not data or len(data) < 128:
        raise RuntimeError(f"Empty download from {url}")
    dst.write_bytes(data)


def _ensure_sources() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if not os.path.exists(FFMPEG_EXE):
        raise RuntimeError(f"Missing ffmpeg at {FFMPEG_EXE}")

    for src in CC0_SOURCES:
        dst = RAW_DIR / src["filename"]
        _download_file(src["url"], dst)
        for member in src.get("extract", []):
            out_path = RAW_DIR / Path(member).name
            if not (out_path.exists() and out_path.stat().st_size > 128):
                with zipfile.ZipFile(dst, "r") as zf:
                    out_path.write_bytes(zf.read(member))

    (RAW_DIR / "LICENSES_CC0.json").write_text(
        json.dumps({"sources": CC0_SOURCES}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _batch_decode_via_blender(files: list[Path]) -> None:
    """Decodes all OGG/WAV sources in one fast Blender `aud` pass into 44.1 kHz 16-bit stereo WAV."""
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
        "import json, wave, numpy as np, aud\n"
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
        "print('BLENDER_DECODED_OK=' + str(len(pairs)))\n"
    )
    script_p = decoded_dir / "_decode_batch.py"
    script_p.write_text(expr, encoding="utf-8")
    subprocess.run([FFMPEG_EXE, "-b", "--python", str(script_p)], check=True)


def _decode_to_stereo_f32(path: Path) -> np.ndarray:
    """Loads decoded 44.1 kHz float32 stereo (-1..1) array of shape (N, 2)."""
    decoded_dir = RAW_DIR / "_decoded44k"
    wav44 = decoded_dir / f"{path.stem}_44k.wav"
    if not wav44.exists():
        _batch_decode_via_blender([path])
    with wave.open(str(wav44), "rb") as wf:
        if wf.getnchannels() != 2 or wf.getframerate() != SR or wf.getsampwidth() != 2:
            raise RuntimeError(f"Unexpected decoded WAV format in {wav44}")
        raw = wf.readframes(wf.getnframes())
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    arr = arr.reshape(-1, 2)
    arr = arr - np.mean(arr, axis=0, keepdims=True)
    return arr


def _fade(sig: np.ndarray, fade_in_ms: float = 4.0, fade_out_ms: float = 20.0) -> np.ndarray:
    out = sig.copy()
    fi = min(len(out) // 3, max(0, int(fade_in_ms * 0.001 * SR)))
    fo = min(len(out) // 2, max(0, int(fade_out_ms * 0.001 * SR)))
    if fi > 1:
        w = np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None] if out.ndim == 2 else np.linspace(0.0, 1.0, fi, dtype=np.float32)
        out[:fi] *= w
    if fo > 1:
        w = np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None] if out.ndim == 2 else np.linspace(1.0, 0.0, fo, dtype=np.float32)
        out[-fo:] *= w
    return out


def _resamp(sig: np.ndarray, rate: float) -> np.ndarray:
    if abs(rate - 1.0) < 1e-4 or len(sig) < 8:
        return sig.copy()
    n = max(8, int(len(sig) / float(rate)))
    xp = np.arange(len(sig), dtype=np.float32)
    x = np.linspace(0.0, len(sig) - 1, n, dtype=np.float32)
    if sig.ndim == 1:
        return np.interp(x, xp, sig).astype(np.float32)
    l = np.interp(x, xp, sig[:, 0])
    r = np.interp(x, xp, sig[:, 1])
    return np.stack([l, r], axis=1).astype(np.float32)


def _fft_eq(sig: np.ndarray, f_lo: float, f_hi: float) -> np.ndarray:
    n = len(sig)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    lw = max(14.0, f_lo * 0.25)
    hw = max(80.0, f_hi * 0.25)
    mask = np.clip((freqs - (f_lo - lw)) / lw, 0.0, 1.0) * np.clip(((f_hi + hw) - freqs) / hw, 0.0, 1.0)
    if sig.ndim == 1:
        return np.fft.irfft(np.fft.rfft(sig) * mask, n=n).astype(np.float32)
    l = np.fft.irfft(np.fft.rfft(sig[:, 0]) * mask, n=n)
    r = np.fft.irfft(np.fft.rfft(sig[:, 1]) * mask, n=n)
    return np.stack([l, r], axis=1).astype(np.float32)


def _trim_onset(sig: np.ndarray, thresh_ratio: float = 0.06, pre_ms: float = 6.0) -> np.ndarray:
    env = np.max(np.abs(sig), axis=1) if sig.ndim == 2 else np.abs(sig)
    pk = float(np.max(env))
    if pk <= 1e-6:
        return sig
    hits = np.flatnonzero(env >= pk * thresh_ratio)
    if len(hits) == 0:
        return sig
    i0 = max(0, int(hits[0]) - int(pre_ms * 0.001 * SR))
    return sig[i0:]


def _slice_from_main_peak(sig: np.ndarray, pre_ms: float = 8.0) -> np.ndarray:
    env = np.max(np.abs(sig), axis=1) if sig.ndim == 2 else np.abs(sig)
    pk_idx = int(np.argmax(env))
    i0 = max(0, pk_idx - int(pre_ms * 0.001 * SR))
    return sig[i0:]


def _find_shot_peaks(sig: np.ndarray, min_spacing_s: float = 0.25, rel_thresh: float = 0.25) -> list[int]:
    env = np.max(np.abs(sig), axis=1) if sig.ndim == 2 else np.abs(sig)
    pk = float(np.max(env))
    if pk <= 1e-6:
        return [0]
    min_sp = int(min_spacing_s * SR)
    cand = np.flatnonzero(env >= pk * rel_thresh)
    peaks: list[int] = []
    idx = 0
    while idx < len(cand):
        start = int(cand[idx])
        win_end = min(len(env), start + min_sp)
        local_pk = start + int(np.argmax(env[start:win_end]))
        peaks.append(local_pk)
        while idx < len(cand) and cand[idx] < local_pk + min_sp:
            idx += 1
    return peaks or [int(np.argmax(env))]


def _place_st(mix: np.ndarray, clip: np.ndarray, t_s: float, gain: float = 1.0, pan_l: float = 1.0, pan_r: float = 1.0, fade_in_ms: float = 3.0, fade_out_ms: float = 16.0) -> None:
    i0 = int(t_s * SR)
    if i0 >= len(mix) or len(clip) == 0:
        return
    c = _fade(clip, fade_in_ms=fade_in_ms, fade_out_ms=fade_out_ms)
    if c.ndim == 1:
        c = np.stack([c, c], axis=1)
    end = min(len(mix), i0 + len(c))
    n = end - i0
    mix[i0:end, 0] += c[:n, 0] * float(gain * pan_l)
    mix[i0:end, 1] += c[:n, 1] * float(gain * pan_r)


def _master_and_save(out_path: Path, sig: np.ndarray, drive: float = 1.65, target_peak: float = 0.89, stereo: bool = True) -> dict:
    s = sig.astype(np.float32)
    if stereo and s.ndim == 1:
        s = np.stack([s, s], axis=1)
    elif (not stereo) and s.ndim == 2:
        s = np.mean(s, axis=1)
    s = s - np.mean(s, axis=0, keepdims=True)
    pk = float(np.max(np.abs(s))) or 1.0
    s = s / pk
    # BF:BC2 "War Tapes" soft-knee tape saturation + boost so transient body & tail sit cleanly in mix
    sat = np.tanh(s * float(drive)) / np.tanh(float(drive))
    pk2 = float(np.max(np.abs(sat))) or 1.0
    sat = _fade(sat * (float(target_peak) / pk2), fade_in_ms=2.0, fade_out_ms=25.0)
    final_pk = float(np.max(np.abs(sat)))
    final_rms = float(np.sqrt(np.mean(sat * sat)))
    pcm = np.clip(sat * 32767.0, -32768, 32767).astype(np.int16)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2 if stereo else 1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return {
        "file": str(out_path),
        "dur_s": round(len(sat) / SR, 2),
        "rms": round(final_rms, 4),
        "peak": round(final_pk, 4),
        "ch": 2 if stereo else 1,
    }


def _extract_active_burst(sig: np.ndarray, dur_s: float, search_frac: tuple[float, float] = (0.0, 1.0)) -> np.ndarray:
    """Finds the loudest active onset inside [search_frac[0]..search_frac[1]] of sig and slices dur_s."""
    n = len(sig)
    a = max(0, min(n - 1, int(n * search_frac[0])))
    b = max(a + 1, min(n, int(n * search_frac[1])))
    sub = sig[a:b]
    env = np.max(np.abs(sub), axis=1)
    # 15ms moving RMS window to locate transient cluster cleanly
    win = max(64, int(0.015 * SR))
    cs = np.cumsum(np.insert(env * env, 0, 0.0))
    rms_win = np.sqrt(np.maximum(0.0, (cs[win:] - cs[:-win]) / float(win)))
    if len(rms_win) == 0:
        return sig[: min(n, int(dur_s * SR))]
    pk = float(np.max(rms_win))
    hits = np.flatnonzero(rms_win >= pk * 0.35)
    onset = max(0, int(hits[0]) - int(0.010 * SR)) if len(hits) else int(np.argmax(rms_win))
    i0 = a + onset
    k = int(dur_s * SR)
    sl = sig[i0 : i0 + k]
    if len(sl) < k:
        sl = np.pad(sl, ((0, k - len(sl)), (0, 0)))
    return _fade(sl, fade_in_ms=3.0, fade_out_ms=24.0)


def _compress_tail_if_needed(sig: np.ndarray, drive: float = 2.0, min_rms: float = 0.065) -> np.ndarray:
    """Applies mild upward gain-riding on tail-heavy SFX so RMS stays cleanly in audible range without clipping."""
    cur = sig.copy()
    pk = float(np.max(np.abs(cur))) or 1.0
    cur /= pk
    for d in (drive, drive * 1.4, drive * 1.9, drive * 2.5):
        cand = np.tanh(cur * d) / np.tanh(d)
        if float(np.sqrt(np.mean(cand * cand))) >= min_rms:
            return cand.astype(np.float32)
    return (np.tanh(cur * (drive * 2.8)) / np.tanh(drive * 2.8)).astype(np.float32)


def build_all() -> None:
    _ensure_sources()
    _batch_decode_via_blender([
        p for p in RAW_DIR.iterdir() if p.is_file() and p.suffix.lower() in (".ogg", ".wav")
    ])

    # Decode raw CC0 audio assets
    ak47_raw = _decode_to_stereo_f32(RAW_DIR / "ak47.ogg")
    sks_raw = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "sks.wav"), thresh_ratio=0.05)

    ar_rel_raw = _decode_to_stereo_f32(RAW_DIR / "assaultriflereload1_0.wav")
    gun_rel_raw = _decode_to_stereo_f32(RAW_DIR / "gunreload1.wav")
    clip1_raw = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "clipload1.wav"))
    clip2_raw = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "clipload2.wav"))
    equip_raw = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "equipmentclicks.wav"))
    sn_rel1 = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "gun_reload.1.ogg"))
    sn_rel2 = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "gun_reload.2.ogg"))

    exp_close = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "explosion.wav"), thresh_ratio=0.04)
    dyn_post_peak = _slice_from_main_peak(_decode_to_stereo_f32(RAW_DIR / "Dynamite_with_sensor.wav"), pre_ms=8.0)
    muffled_exp = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "Muffled_Distant_Explosion.wav"), thresh_ratio=0.04)
    rock_break = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "rock_break.ogg"), thresh_ratio=0.04)
    cave_in = _trim_onset(_decode_to_stereo_f32(RAW_DIR / "cave_in_-_starninjas.ogg"), thresh_ratio=0.04)
    brk = [_trim_onset(_decode_to_stereo_f32(RAW_DIR / f"bfh1_breaking_0{i}.ogg")) for i in (1, 2, 3)]
    fal = [_trim_onset(_decode_to_stereo_f32(RAW_DIR / f"bfh1_falling_0{i}.ogg")) for i in range(1, 7)]

    report = []

    # ------------------------------------------------------------------
    # 1) AK-47 Shot 1..3 + Fallback + Urban Canyon Tail + Dry Fire Empty
    # ------------------------------------------------------------------
    peaks = _find_shot_peaks(ak47_raw, min_spacing_s=0.25, rel_thresh=0.28)
    print(f"AK47 detected peaks in ak47.ogg: {len(peaks)} @ {[round(p/SR, 2) for p in peaks]}s")
    mech_snap = _extract_active_burst(gun_rel_raw, 0.14, (0.55, 1.0))

    shot_len = int(0.92 * SR)
    rates = (1.000, 0.985, 1.018)
    for idx in range(3):
        pk_i = peaks[idx % len(peaks)]
        i0 = max(0, pk_i - int(0.008 * SR))
        ak_seg = ak47_raw[i0 : i0 + shot_len]
        if len(ak_seg) < shot_len:
            ak_seg = np.pad(ak_seg, ((0, shot_len - len(ak_seg)), (0, 0)))
        if len(peaks) < 3 or idx >= len(peaks):
            ak_seg = _resamp(ak_seg, rates[idx])
        mix = np.zeros((shot_len, 2), dtype=np.float32)
        _place_st(mix, ak_seg, 0.0, gain=1.05, fade_in_ms=2.0, fade_out_ms=45.0)
        # Layer real 7.62x39mm SKS body punch (35..950 Hz weight) + urban crack
        sks_seg = _resamp(sks_raw[: int(0.75 * SR)], rates[idx] * 0.96)
        _place_st(mix, _fft_eq(sks_seg, 40.0, 2400.0), 0.0, gain=0.62, fade_in_ms=2.0, fade_out_ms=40.0)
        # Right-biased AK bolt carrier receiver clack at +24ms
        _place_st(mix, _fft_eq(mech_snap, 700.0, 6200.0), 0.024, gain=0.34, pan_l=0.62, pan_r=1.05, fade_in_ms=2.0, fade_out_ms=14.0)
        # Early stereo concrete slapback reflection
        refl = _fft_eq(ak_seg[: int(0.45 * SR)], 180.0, 2600.0)
        _place_st(mix, refl, 0.068, gain=0.22, pan_l=1.0, pan_r=0.45, fade_in_ms=6.0, fade_out_ms=35.0)
        _place_st(mix, refl, 0.112, gain=0.18, pan_l=0.45, pan_r=1.0, fade_in_ms=6.0, fade_out_ms=35.0)
        mix = _compress_tail_if_needed(mix, drive=2.2, min_rms=0.085)
        st = _master_and_save(AK_KIT_DIR / f"SFX_AK47_Shot_{idx+1}.wav", mix, drive=1.90, target_peak=0.89, stereo=True)
        report.append(st)
        if idx == 0:
            st0 = _master_and_save(AK_KIT_DIR / "SFX_AK47_Shot.wav", mix, drive=1.90, target_peak=0.89, stereo=True)
            report.append(st0)

    # Tail (1.75s): real outdoor echo from ak47.ogg + sks.wav tail with 65ms L/R canyon slapback
    tail_n = int(1.75 * SR)
    tail_mix = np.zeros((tail_n, 2), dtype=np.float32)
    ak_tail_src = ak47_raw[max(0, peaks[-1] + int(0.05 * SR)) :]
    sk_tail_src = sks_raw[min(len(sks_raw) - 1, int(0.06 * SR)) :]
    _place_st(tail_mix, _fft_eq(ak_tail_src[:tail_n], 95.0, 2400.0), 0.0, gain=1.05, pan_l=1.0, pan_r=0.72, fade_in_ms=22.0, fade_out_ms=180.0)
    _place_st(tail_mix, _fft_eq(sk_tail_src[:tail_n], 65.0, 1600.0), 0.065, gain=0.88, pan_l=0.68, pan_r=1.0, fade_in_ms=24.0, fade_out_ms=180.0)
    # Cross-tap canyon reflection at 140ms & 260ms
    snap_tail = tail_mix[: int(0.95 * SR)].copy()
    _place_st(tail_mix, _fft_eq(snap_tail[:, ::-1], 110.0, 1500.0), 0.140, gain=0.45, fade_in_ms=18.0, fade_out_ms=140.0)
    _place_st(tail_mix, _fft_eq(snap_tail, 85.0, 1200.0), 0.260, gain=0.30, fade_in_ms=20.0, fade_out_ms=140.0)
    tail_mix = _compress_tail_if_needed(tail_mix, drive=2.4, min_rms=0.075)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_AK47_Tail.wav", tail_mix, drive=1.55, target_peak=0.82, stereo=True))

    # Empty dry-fire click (0.20s) from clipload2 + equipmentclicks
    emp_n = int(0.20 * SR)
    emp_mix = np.zeros((emp_n, 2), dtype=np.float32)
    _place_st(emp_mix, _extract_active_burst(clip2_raw, 0.16), 0.0, gain=1.05, fade_in_ms=1.5, fade_out_ms=20.0)
    _place_st(emp_mix, _extract_active_burst(equip_raw, 0.15), 0.010, gain=0.55, pan_l=0.75, pan_r=1.0, fade_in_ms=1.5, fade_out_ms=20.0)
    emp_mix = _compress_tail_if_needed(emp_mix, drive=1.8, min_rms=0.065)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_AK47_Empty.wav", emp_mix, drive=1.40, target_peak=0.76, stereo=True))

    # ------------------------------------------------------------------
    # 2) 4 Frame-Accurate AK-47 Reload Stages + 3.00s Composite Reload
    # ------------------------------------------------------------------
    grab_c = _extract_active_burst(sn_rel1, 0.35, (0.0, 0.55))
    eq_c = _extract_active_burst(equip_raw, 0.30, (0.0, 1.0))
    grab_mix = np.zeros((int(0.35 * SR), 2), dtype=np.float32)
    _place_st(grab_mix, grab_c, 0.0, gain=0.95, pan_l=1.10, pan_r=0.72)
    _place_st(grab_mix, _fft_eq(eq_c, 220.0, 3200.0), 0.04, gain=0.55, pan_l=1.05, pan_r=0.65)
    grab_mix = _compress_tail_if_needed(grab_mix, drive=1.9, min_rms=0.075)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_AK47_Reload_Grab.wav", grab_mix, drive=1.55, target_peak=0.80, stereo=True))

    # MagOut (~0.52s): clipload1 latch snap + ar_rel_raw release slide
    c1_b = _extract_active_burst(clip1_raw, 0.20)
    ar_out_b = _extract_active_burst(ar_rel_raw, 0.42, (0.0, 0.45))
    mag_out = np.zeros((int(0.52 * SR), 2), dtype=np.float32)
    _place_st(mag_out, c1_b, 0.0, gain=1.00, pan_l=0.90, pan_r=0.95)
    _place_st(mag_out, ar_out_b, 0.055, gain=0.95, pan_l=0.95, pan_r=0.80)
    mag_out = _compress_tail_if_needed(mag_out, drive=2.0, min_rms=0.080)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_AK47_Reload_MagOut.wav", mag_out, drive=1.60, target_peak=0.84, stereo=True))

    # MagIn (~0.55s): front lug rock-in + crisp rear steel catch snap at +0.17s
    ar_in_b = _extract_active_burst(ar_rel_raw, 0.36, (0.40, 0.95))
    c2_b = _extract_active_burst(clip2_raw, 0.22)
    sn2_b = _extract_active_burst(sn_rel2, 0.28, (0.20, 0.90))
    mag_in = np.zeros((int(0.55 * SR), 2), dtype=np.float32)
    _place_st(mag_in, ar_in_b, 0.0, gain=0.95, pan_l=0.85, pan_r=0.95)
    _place_st(mag_in, sn2_b, 0.04, gain=0.65, pan_l=0.90, pan_r=0.90)
    _place_st(mag_in, c2_b, 0.17, gain=1.10, pan_l=0.80, pan_r=1.05)
    mag_in = _compress_tail_if_needed(mag_in, drive=2.1, min_rms=0.085)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_AK47_Reload_MagIn.wav", mag_in, drive=1.65, target_peak=0.86, stereo=True))

    # Bolt (~0.62s): right-biased (0.42 L / 0.58 R scaled) bolt pull (0.00s) + spring slam (+0.33s)
    gr_pull = _extract_active_burst(gun_rel_raw, 0.28, (0.0, 0.55))
    gr_slam = _extract_active_burst(gun_rel_raw, 0.26, (0.50, 1.0))
    bolt_mix = np.zeros((int(0.62 * SR), 2), dtype=np.float32)
    _place_st(bolt_mix, gr_pull, 0.0, gain=0.95, pan_l=0.72, pan_r=1.00)
    _place_st(bolt_mix, gr_slam, 0.33, gain=1.15, pan_l=0.72, pan_r=1.00)
    _place_st(bolt_mix, c2_b, 0.34, gain=0.55, pan_l=0.70, pan_r=1.05)
    bolt_mix = _compress_tail_if_needed(bolt_mix, drive=2.0, min_rms=0.085)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_AK47_Reload_Bolt.wav", bolt_mix, drive=1.70, target_peak=0.88, stereo=True))

    # Composite 3.00s SFX_AK47_Reload.wav for UE4 asset compatibility
    comp_rel = np.zeros((int(3.00 * SR), 2), dtype=np.float32)
    _place_st(comp_rel, grab_mix, 0.09, gain=0.90)
    _place_st(comp_rel, mag_out, 1.02, gain=0.96)
    _place_st(comp_rel, mag_in, 1.68, gain=1.00)
    _place_st(comp_rel, bolt_mix, 2.34, gain=1.04)
    comp_rel = _compress_tail_if_needed(comp_rel, drive=2.2, min_rms=0.055)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_AK47_Reload.wav", comp_rel, drive=1.60, target_peak=0.86, stereo=True))

    # ------------------------------------------------------------------
    # 3) Concrete Wall Breach Explosions (Stereo War Tapes + Mono UE4)
    # ------------------------------------------------------------------
    def _build_breach_mix(variant: int = 1, dur_s: float = 2.65) -> np.ndarray:
        n = int(dur_s * SR)
        m = np.zeros((n, 2), dtype=np.float32)
        if variant == 1:
            _place_st(m, exp_close[: int(1.15 * SR)], 0.0, gain=1.10, fade_in_ms=2.0, fade_out_ms=80.0)
            _place_st(m, _fft_eq(dyn_post_peak[: int(1.60 * SR)], 35.0, 2600.0), 0.006, gain=0.90, fade_in_ms=4.0, fade_out_ms=120.0)
            _place_st(m, _fft_eq(muffled_exp[: int(2.40 * SR)], 28.0, 420.0), 0.010, gain=1.15, fade_in_ms=8.0, fade_out_ms=200.0)
            _place_st(m, rock_break[: int(1.10 * SR)], 0.025, gain=1.05, pan_l=1.00, pan_r=0.80, fade_in_ms=4.0, fade_out_ms=80.0)
            _place_st(m, brk[0][: int(0.85 * SR)], 0.038, gain=0.88, pan_l=0.78, pan_r=1.05, fade_in_ms=4.0, fade_out_ms=60.0)
            _place_st(m, brk[1][: int(0.95 * SR)], 0.145, gain=0.74, pan_l=1.05, pan_r=0.72, fade_in_ms=6.0, fade_out_ms=60.0)
            _place_st(m, _fft_eq(cave_in[: int(2.30 * SR)], 55.0, 2800.0), 0.220, gain=0.82, fade_in_ms=25.0, fade_out_ms=260.0)
            for idx_f, (tf, pl, pr, gn) in enumerate([(0.34, 1.05, 0.55, 0.65), (0.68, 0.55, 1.05, 0.60), (1.08, 0.95, 0.70, 0.50), (1.52, 0.65, 0.95, 0.42)]):
                _place_st(m, fal[idx_f % len(fal)][: int(1.1 * SR)], tf, gain=gn, pan_l=pl, pan_r=pr, fade_in_ms=12.0, fade_out_ms=120.0)
        else:
            _place_st(m, _resamp(dyn_post_peak[: int(1.50 * SR)], 0.94), 0.0, gain=1.12, fade_in_ms=2.0, fade_out_ms=90.0)
            _place_st(m, _resamp(exp_close[: int(1.15 * SR)], 1.04), 0.012, gain=0.92, fade_in_ms=3.0, fade_out_ms=80.0)
            _place_st(m, _fft_eq(muffled_exp[: int(2.45 * SR)], 28.0, 380.0), 0.008, gain=1.20, fade_in_ms=8.0, fade_out_ms=200.0)
            _place_st(m, brk[2][: int(0.95 * SR)], 0.025, gain=0.98, pan_l=0.75, pan_r=1.05, fade_in_ms=4.0, fade_out_ms=60.0)
            _place_st(m, _resamp(rock_break[: int(1.10 * SR)], 0.92), 0.055, gain=0.95, pan_l=1.05, pan_r=0.75, fade_in_ms=6.0, fade_out_ms=80.0)
            _place_st(m, _fft_eq(cave_in[: int(2.30 * SR)], 65.0, 3200.0), 0.190, gain=0.88, fade_in_ms=20.0, fade_out_ms=260.0)
            for idx_f, (tf, pl, pr, gn) in enumerate([(0.29, 0.55, 1.05, 0.66), (0.62, 1.05, 0.55, 0.62), (1.02, 0.70, 0.95, 0.52), (1.48, 0.95, 0.65, 0.44)]):
                _place_st(m, fal[(idx_f + 2) % len(fal)][: int(1.1 * SR)], tf, gain=gn, pan_l=pl, pan_r=pr, fade_in_ms=12.0, fade_out_ms=120.0)
        # Urban canyon slapback echo
        echo = _fft_eq(m[: int(1.6 * SR)], 110.0, 1900.0)
        _place_st(m, echo[:, ::-1], 0.115, gain=0.28, fade_in_ms=15.0, fade_out_ms=140.0)
        return _compress_tail_if_needed(m, drive=2.3, min_rms=0.090)

    wb1 = _build_breach_mix(variant=1, dur_s=2.65)
    wb2 = _build_breach_mix(variant=2, dur_s=2.65)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Wall_Breach_1.wav", wb1, drive=2.05, target_peak=0.91, stereo=True))
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Wall_Breach_2.wav", wb2, drive=2.05, target_peak=0.91, stereo=True))

    # GP-25 HE Boom (2.25s stereo): close explosion + sub-bass + light gravel scatter
    gp_n = int(2.25 * SR)
    gp_m = np.zeros((gp_n, 2), dtype=np.float32)
    _place_st(gp_m, exp_close[: int(1.25 * SR)], 0.0, gain=1.08, fade_in_ms=2.0, fade_out_ms=80.0)
    _place_st(gp_m, _fft_eq(muffled_exp[: int(2.15 * SR)], 28.0, 550.0), 0.008, gain=1.15, fade_in_ms=6.0, fade_out_ms=200.0)
    _place_st(gp_m, fal[2][: int(1.1 * SR)], 0.22, gain=0.45, pan_l=1.0, pan_r=0.70, fade_in_ms=15.0, fade_out_ms=120.0)
    _place_st(gp_m, fal[3][: int(1.1 * SR)], 0.45, gain=0.38, pan_l=0.70, pan_r=1.0, fade_in_ms=15.0, fade_out_ms=120.0)
    gp_m = _compress_tail_if_needed(gp_m, drive=2.1, min_rms=0.085)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_GP25_Boom.wav", gp_m, drive=1.95, target_peak=0.90, stereo=True))

    # UE4 3D Spatialized Mono Breach WAVs in ue4_ready/audio/
    spatial_specs = [
        ("SFX_BC2_Breach_Punch.wav", wb1, 1.00, (35.0, 4200.0)),
        ("SFX_Panelka_Breach_Hit.wav", wb1, 0.98, (35.0, 3800.0)),
        ("SFX_Tower16_Breach_Hit.wav", wb2, 0.93, (32.0, 3400.0)),
        ("SFX_Hall_Breach_Hit.wav", wb2, 1.02, (40.0, 4200.0)),
        ("SFX_School_Breach_Hit.wav", wb1, 1.04, (42.0, 4400.0)),
        ("SFX_Detsad_Breach_Hit.wav", wb2, 1.06, (45.0, 4600.0)),
        ("SFX_Hospital_Breach_Hit.wav", wb1, 0.96, (35.0, 3900.0)),
        ("SFX_Shop_Breach_Hit.wav", wb2, 1.05, (42.0, 4500.0)),
    ]
    for fn, src_m, rate, (flo, fhi) in spatial_specs:
        mono = np.mean(src_m, axis=1)
        var = _fft_eq(_resamp(mono, rate), flo, fhi)
        var = _compress_tail_if_needed(var, drive=1.9, min_rms=0.080)
        report.append(_master_and_save(AUDIO_DIR / fn, var, drive=1.75, target_peak=0.86, stereo=False))

    # Strict validation gate
    for r in report:
        ok = (0.05 < r["rms"] < 0.45) and (0.65 <= r["peak"] <= 0.96)
        tag = "OK" if ok else "BAD"
        print(f"[{tag}] {Path(r['file']).name:32s} ch={r['ch']} dur={r['dur_s']:.2f}s rms={r['rms']:.4f} peak={r['peak']:.4f}")
        if not ok:
            raise RuntimeError(f"Audio quality check failed for {r}")
    print("AUDIO_BUILD_CC0_OK=1 count=" + str(len(report)), flush=True)


if __name__ == "__main__":
    build_all()
