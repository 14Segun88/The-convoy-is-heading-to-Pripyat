# -*- coding: utf-8 -*-
"""
CC0 1.0 Open-Source Artillery Shell-Flight & Building-Explosion Audio Pipeline
(`fetch_open_artillery_building_audio.py`):
  - Downloads verified CC0 1.0 studio/field recordings from Internet Archive
    (`Red_Library_Guns_Artillery`, `Red_Library_Explosions`, `SSE_Library_GUNS`,
    `SSE_Library_EXPLOSIONS`, `SSE_Library_DESTRUCTION`) into
    `D:/AirSim_UE4/StalkerPripyat2009/raw_cc0_audio/arty_bldg_cc0/`.
  - Extracts glass, masonry, wood, and metal fracture/falling CC0 stems from
    already cached `sfx_breaking_and_falling.zip`.
  - Batch-decodes every source via headless Blender `aud` into 44.1 kHz 16-bit stereo WAV.
  - Splices & masters non-clipping "War Tapes" stems for:
      1) Two-phase artillery shell flight (overhead shell rip/rustle + clean pre-impact
         Doppler incoming whistle) & realistic distant D-30 howitzer fire.
      2) Enclosed reinforced-concrete building detonations (6-apt 122mm blasts & 3-apt FPV
         drone interior blasts with early corridor/room reflections, slab collapse, window
         glass shattering, and cascading rubble tail), plus refreshed ground impacts.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
import wave
import zipfile

import numpy as np

SR = 44100
RAW_ROOT = Path(r"D:\AirSim_UE4\StalkerPripyat2009\raw_cc0_audio")
RAW_ARTY_DIR = RAW_ROOT / "arty_bldg_cc0"
DECODED_DIR = RAW_ROOT / "_decoded44k"
AK_KIT_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit")
AUDIO_DIR = Path(r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\audio")
BLENDER_EXE = r"D:\Blender\blender.exe"

ARCHIVE_CC0_SOURCES = [
    {
        "key": "shell_fly_overhead_1",
        "filename": "R18-04-Artillery_Shells_Fly_Overhead.wav",
        "url": "https://archive.org/download/Red_Library_Guns_Artillery/R18-04-Artillery%20Shells%20Fly%20Overhead.wav",
        "collection": "Red_Library_Guns_Artillery",
        "license": "CC0 1.0",
        "role": "Real artillery shells flying overhead in sky",
    },
    {
        "key": "shell_fly_overhead_2",
        "filename": "GUNArtl_Large_shells_flies_overhead.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/ARTILLERY/GUNArtl_Large%20shells%20flies%20overhead_CS_USC.wav",
        "collection": "SSE_Library_GUNS",
        "license": "CC0 1.0",
        "role": "Large artillery shell overhead supersonic air shear",
    },
    {
        "key": "long_whistle_hit",
        "filename": "R09-51-Long_Whistle_and_Hit.wav",
        "url": "https://archive.org/download/Red_Library_Explosions/R09-51-Long%20Whistle%20and%20Hit.wav",
        "collection": "Red_Library_Explosions",
        "license": "CC0 1.0",
        "role": "Long falling projectile Doppler whistle before impact",
    },
    {
        "key": "missile_whistle_exp",
        "filename": "R02-21-Missile_Whistle_and_Explosion.wav",
        "url": "https://archive.org/download/Red_Library_Guns_Artillery/R02-21-Missile%20Whistle%20and%20Explosion.wav",
        "collection": "Red_Library_Guns_Artillery",
        "license": "CC0 1.0",
        "role": "Incoming missile/shell whistle variation prior to detonation",
    },
    {
        "key": "howitzer_gun",
        "filename": "R12-38-Large_Artillery_Gun.wav",
        "url": "https://archive.org/download/Red_Library_Guns_Artillery/R12-38-Large%20Artillery%20Gun.wav",
        "collection": "Red_Library_Guns_Artillery",
        "license": "CC0 1.0",
        "role": "Heavy field howitzer firing transient",
    },
    {
        "key": "cannon_reverb",
        "filename": "GUNCano_Big_cannon_with_reverb.wav",
        "url": "https://archive.org/download/SSE_Library_GUNS/CANNON/GUNCano_Big%20cannon%20with%20reverb_CS_USC.wav",
        "collection": "SSE_Library_GUNS",
        "license": "CC0 1.0",
        "role": "Big gun distant valley roll & breech resonance",
    },
    {
        "key": "exp_metal_glass",
        "filename": "R29-33-Large_Explosion_with_Metal_and_Glass_Debris.wav",
        "url": "https://archive.org/download/Red_Library_Explosions/R29-33-Large%20Explosion%20with%20Metal%20and%20Glass_Debris.wav".replace("Glass_Debris", "Glass%20Debris"),
        "collection": "Red_Library_Explosions",
        "license": "CC0 1.0",
        "role": "Structural explosion with metal and window glass debris",
    },
    {
        "key": "crash_inside_bldg",
        "filename": "DESTRCrsh_Crash_inside_building.wav",
        "url": "https://archive.org/download/SSE_Library_DESTRUCTION/CRASH%20%26%20DEBRIS/DESTRCrsh_Crash%20inside%20building_CS_USC.wav",
        "collection": "SSE_Library_DESTRUCTION",
        "license": "CC0 1.0",
        "role": "Heavy enclosed room/building structural crash",
    },
    {
        "key": "wall_collapse",
        "filename": "DESTRClpse_Wall_falls_down_from_fire_damage.wav",
        "url": "https://archive.org/download/SSE_Library_DESTRUCTION/COLLAPSE/DESTRClpse_Wall%20falls%20down%20from%20fire%20damage_CS_USC.wav",
        "collection": "SSE_Library_DESTRUCTION",
        "license": "CC0 1.0",
        "role": "Concrete/masonry wall collapse and rubble cascade",
    },
    {
        "key": "heavy_exp_reverb",
        "filename": "EXPLReal_Heavy_explosion_with_reverberation.wav",
        "url": "https://archive.org/download/SSE_Library_EXPLOSIONS/REAL/EXPLReal_Heavy%20explosion%20with%20reverberation_CS_USC.wav",
        "collection": "SSE_Library_EXPLOSIONS",
        "license": "CC0 1.0",
        "role": "Heavy HE explosion with deep structural reverberation",
    },
    {
        "key": "sharp_exp_reverb",
        "filename": "EXPLReal_Heavy_sharp_explosion_with_reverb.wav",
        "url": "https://archive.org/download/SSE_Library_EXPLOSIONS/REAL/EXPLReal_Heavy%20sharp%20explosion%20with%20reverb_CS_USC.wav",
        "collection": "SSE_Library_EXPLOSIONS",
        "license": "CC0 1.0",
        "role": "Sharp close demolition blast with reverberant tail",
    },
    {
        "key": "large_exp_debris",
        "filename": "EXPLReal_Large_explosion_with_debris.wav",
        "url": "https://archive.org/download/SSE_Library_EXPLOSIONS/REAL/EXPLReal_Large%20explosion%20with%20debris_CS_USC.wav",
        "collection": "SSE_Library_EXPLOSIONS",
        "license": "CC0 1.0",
        "role": "Large outdoor HE detonation with falling soil/debris",
    },
    {
        "key": "exp_falling_debris",
        "filename": "EXPLReal_Explosion_with_falling_debris.wav",
        "url": "https://archive.org/download/SSE_Library_EXPLOSIONS/REAL/EXPLReal_Explosion%20with%20falling%20debris_CS_USC.wav",
        "collection": "SSE_Library_EXPLOSIONS",
        "license": "CC0 1.0",
        "role": "Outdoor blast + debris scatter",
    },
]

ZIP_EXTRA_STEMS = [
    "bfh1_glass_breaking_01.ogg",
    "bfh1_glass_breaking_02.ogg",
    "bfh1_glass_breaking_03.ogg",
    "bfh1_glass_breaking_04.ogg",
    "bfh1_glass_falling_01.ogg",
    "bfh1_glass_falling_02.ogg",
    "bfh1_glass_falling_03.ogg",
    "bfh1_glass_falling_04.ogg",
    "bfh1_rock_breaking_01.ogg",
    "bfh1_rock_breaking_02.ogg",
    "bfh1_rock_breaking_03.ogg",
    "bfh1_rock_falling_01.ogg",
    "bfh1_rock_falling_02.ogg",
    "bfh1_rock_falling_03.ogg",
    "bfh1_rock_falling_04.ogg",
    "bfh1_metal_falling_01.ogg",
    "bfh1_metal_falling_02.ogg",
    "bfh1_metal_falling_03.ogg",
    "bfh1_wood_breaking_01.ogg",
    "bfh1_wood_breaking_02.ogg",
]


def _is_valid_riff_wav(path: Path) -> bool:
    if (not path.exists()) or path.stat().st_size < 1024:
        return False
    with path.open("rb") as f:
        hdr = f.read(12)
    return len(hdr) >= 12 and hdr[:4] == b"RIFF" and hdr[8:12] == b"WAVE"


def _download_one(src: dict) -> dict:
    dst = RAW_ARTY_DIR / src["filename"]
    if _is_valid_riff_wav(dst):
        return {"key": src["key"], "file": str(dst), "cached": True, "bytes": dst.stat().st_size}

    last_err = None
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(src["url"], headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=35) as resp:
                data = resp.read()
            if len(data) < 1024 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
                raise RuntimeError(f"Invalid WAV payload ({len(data)} bytes) from {src['url']}")
            dst.write_bytes(data)
            return {"key": src["key"], "file": str(dst), "cached": False, "bytes": len(data)}
        except Exception as exc:
            last_err = exc
            time.sleep(1.5 * attempt)
    raise RuntimeError(f"Failed downloading {src['url']}: {last_err}")


def _ensure_all_sources() -> list[Path]:
    if not os.path.exists(BLENDER_EXE):
        raise RuntimeError(f"Missing Blender executable at {BLENDER_EXE}")
    RAW_ARTY_DIR.mkdir(parents=True, exist_ok=True)
    DECODED_DIR.mkdir(parents=True, exist_ok=True)

    with ThreadPoolExecutor(max_workers=4) as ex:
        dl_results = list(ex.map(_download_one, ARCHIVE_CC0_SOURCES))
    for item in dl_results:
        status = "CACHED" if item["cached"] else "DOWNLOADED"
        print(f"[{status}] {item['key']:22s} ({item['bytes']} bytes)", flush=True)

    zip_path = RAW_ROOT / "sfx_breaking_and_falling.zip"
    if not zip_path.exists():
        raise RuntimeError(f"Missing CC0 zip archive at {zip_path}")
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in ZIP_EXTRA_STEMS:
            out_p = RAW_ROOT / Path(member).name
            if (not out_p.exists()) or out_p.stat().st_size < 256:
                out_p.write_bytes(zf.read(member))

    manifest = {
        "sources": ARCHIVE_CC0_SOURCES,
        "zip_stems": {
            "archive": str(zip_path),
            "license": "CC0 1.0",
            "members": ZIP_EXTRA_STEMS,
        },
    }
    (RAW_ARTY_DIR / "LICENSES_ARTY_BLDG_CC0.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    all_inputs: list[Path] = [RAW_ARTY_DIR / s["filename"] for s in ARCHIVE_CC0_SOURCES]
    for member in ZIP_EXTRA_STEMS:
        all_inputs.append(RAW_ROOT / Path(member).name)
    for base_name in (
        "cave_in_-_starninjas.ogg",
        "rock_break.ogg",
        "Muffled_Distant_Explosion.wav",
        "Dynamite_with_sensor.wav",
    ):
        p = RAW_ROOT / base_name
        if p.exists():
            all_inputs.append(p)
    return all_inputs


def _batch_decode_via_blender(files: list[Path]) -> None:
    todo: list[tuple[str, str]] = []
    for p in files:
        wav44 = DECODED_DIR / f"{p.stem}_44k.wav"
        if (not wav44.exists()) or wav44.stat().st_mtime < p.stat().st_mtime:
            todo.append((str(p), str(wav44)))
    if not todo:
        return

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
        "print('BLENDER_ARTY_DECODED_OK=' + str(len(pairs)), flush=True)\n"
    )
    script_p = DECODED_DIR / "_decode_arty_bldg_batch.py"
    script_p.write_text(expr, encoding="utf-8")
    subprocess.run([BLENDER_EXE, "-b", "--python", str(script_p)], check=True)


def _load_f32(path: Path) -> np.ndarray:
    wav44 = DECODED_DIR / f"{path.stem}_44k.wav"
    if not wav44.exists():
        _batch_decode_via_blender([path])
    with wave.open(str(wav44), "rb") as wf:
        if wf.getnchannels() != 2 or wf.getframerate() != SR or wf.getsampwidth() != 2:
            raise RuntimeError(f"Bad decoded WAV format: {wav44}")
        raw = wf.readframes(wf.getnframes())
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    arr = arr.reshape(-1, 2)
    return arr - np.mean(arr, axis=0, keepdims=True)


def _fade(sig: np.ndarray, fade_in_ms: float = 4.0, fade_out_ms: float = 22.0) -> np.ndarray:
    out = sig.copy()
    fi = min(len(out) // 3, max(0, int(fade_in_ms * 0.001 * SR)))
    fo = min(len(out) // 2, max(0, int(fade_out_ms * 0.001 * SR)))
    if fi > 1:
        w = np.linspace(0.0, 1.0, fi, dtype=np.float32)
        if out.ndim == 2:
            w = w[:, None]
        out[:fi] *= w
    if fo > 1:
        w = np.linspace(1.0, 0.0, fo, dtype=np.float32)
        if out.ndim == 2:
            w = w[:, None]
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
    l_ch = np.interp(x, xp, sig[:, 0])
    r_ch = np.interp(x, xp, sig[:, 1])
    return np.stack([l_ch, r_ch], axis=1).astype(np.float32)


def _fft_eq(sig: np.ndarray, f_lo: float, f_hi: float) -> np.ndarray:
    n = len(sig)
    if n < 16:
        return sig.copy()
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    lw = max(12.0, f_lo * 0.25)
    hw = max(80.0, f_hi * 0.25)
    mask = np.clip((freqs - (f_lo - lw)) / lw, 0.0, 1.0) * np.clip(((f_hi + hw) - freqs) / hw, 0.0, 1.0)
    if sig.ndim == 1:
        return np.fft.irfft(np.fft.rfft(sig) * mask, n=n).astype(np.float32)
    l_ch = np.fft.irfft(np.fft.rfft(sig[:, 0]) * mask, n=n)
    r_ch = np.fft.irfft(np.fft.rfft(sig[:, 1]) * mask, n=n)
    return np.stack([l_ch, r_ch], axis=1).astype(np.float32)


def _trim_onset(sig: np.ndarray, thresh_ratio: float = 0.04, pre_ms: float = 8.0) -> np.ndarray:
    env = np.max(np.abs(sig), axis=1) if sig.ndim == 2 else np.abs(sig)
    pk = float(np.max(env))
    if pk <= 1e-6:
        return sig
    hits = np.flatnonzero(env >= pk * thresh_ratio)
    if len(hits) == 0:
        return sig
    i0 = max(0, int(hits[0]) - int(pre_ms * 0.001 * SR))
    return sig[i0:]


def _place_st(
    mix: np.ndarray,
    clip: np.ndarray,
    t_s: float,
    gain: float = 1.0,
    pan_l: float = 1.0,
    pan_r: float = 1.0,
    fade_in_ms: float = 3.0,
    fade_out_ms: float = 18.0,
) -> None:
    i0 = int(t_s * SR)
    if i0 >= len(mix) or len(clip) == 0:
        return
    c = _fade(clip, fade_in_ms=fade_in_ms, fade_out_ms=fade_out_ms)
    if c.ndim == 1:
        c = np.stack([c, c], axis=1)
    end = min(len(mix), i0 + len(c))
    n = end - i0
    if n <= 0:
        return
    mix[i0:end, 0] += c[:n, 0] * float(gain * pan_l)
    mix[i0:end, 1] += c[:n, 1] * float(gain * pan_r)


def _compress_tail_if_needed(sig: np.ndarray, drive: float = 2.1, min_rms: float = 0.075) -> np.ndarray:
    cur = sig.copy()
    pk = float(np.max(np.abs(cur))) or 1.0
    cur /= pk
    for d in (drive, drive * 1.35, drive * 1.85, drive * 2.4):
        cand = np.tanh(cur * d) / np.tanh(d)
        if float(np.sqrt(np.mean(cand * cand))) >= min_rms:
            return cand.astype(np.float32)
    return (np.tanh(cur * (drive * 2.6)) / np.tanh(drive * 2.6)).astype(np.float32)


def _master_and_save(
    out_path: Path,
    sig: np.ndarray,
    drive: float = 1.75,
    target_peak: float = 0.89,
    stereo: bool = True,
    fade_in_ms: float = 2.0,
    fade_out_ms: float = 28.0,
) -> dict:
    s = sig.astype(np.float32)
    if stereo and s.ndim == 1:
        s = np.stack([s, s], axis=1)
    elif (not stereo) and s.ndim == 2:
        s = np.mean(s, axis=1)
    s = s - np.mean(s, axis=0, keepdims=True)
    pk = float(np.max(np.abs(s))) or 1.0
    s = s / pk
    sat = np.tanh(s * float(drive)) / np.tanh(float(drive))
    pk2 = float(np.max(np.abs(sat))) or 1.0
    sat = _fade(sat * (float(target_peak) / pk2), fade_in_ms=fade_in_ms, fade_out_ms=fade_out_ms)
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
        "dur_s": round(len(sat) / float(SR), 2),
        "rms": round(final_rms, 4),
        "peak": round(final_pk, 4),
        "ch": 2 if stereo else 1,
    }


def _extract_active_segment(sig: np.ndarray, dur_s: float, search_frac: tuple[float, float] = (0.0, 1.0)) -> np.ndarray:
    n = len(sig)
    a = max(0, min(n - 1, int(n * search_frac[0])))
    b = max(a + 1, min(n, int(n * search_frac[1])))
    sub = sig[a:b]
    env = np.max(np.abs(sub), axis=1)
    win = max(64, int(0.018 * SR))
    cs = np.cumsum(np.insert(env * env, 0, 0.0))
    rms_win = np.sqrt(np.maximum(0.0, (cs[win:] - cs[:-win]) / float(win)))
    if len(rms_win) == 0:
        return sig[: min(n, int(dur_s * SR))]
    pk = float(np.max(rms_win))
    hits = np.flatnonzero(rms_win >= pk * 0.25)
    onset = max(0, int(hits[0]) - int(0.015 * SR)) if len(hits) else int(np.argmax(rms_win))
    i0 = a + onset
    k = int(dur_s * SR)
    sl = sig[i0 : i0 + k]
    if len(sl) < k:
        sl = np.pad(sl, ((0, k - len(sl)), (0, 0)))
    return _fade(sl, fade_in_ms=12.0, fade_out_ms=35.0)


def _extract_pre_impact_whistle(sig: np.ndarray, target_dur_s: float = 1.38) -> np.ndarray:
    """
    Finds the terminal explosion shock peak in the second half of a combined whistle+impact
    recording, steps back 42ms BEFORE the blast shock front so zero premature explosion bleeds
    into the flight stem, and extracts pure descending aerodynamic projectile whistle.
    """
    env = np.max(np.abs(sig), axis=1)
    win = max(64, int(0.012 * SR))
    cs = np.cumsum(np.insert(env * env, 0, 0.0))
    rms_win = np.sqrt(np.maximum(0.0, (cs[win:] - cs[:-win]) / float(win)))

    n = len(rms_win)
    half_idx = max(int(0.35 * SR), n // 3)
    blast_pk_idx = half_idx + int(np.argmax(rms_win[half_idx:]))
    blast_pk = float(rms_win[blast_pk_idx])

    # Walk backwards to find where the impact shock step rises above 32% of blast peak
    shock_onset = blast_pk_idx
    pre_cut = max(int(0.25 * SR), blast_pk_idx - int(0.35 * SR))
    for i in range(blast_pk_idx, pre_cut, -1):
        if rms_win[i] < blast_pk * 0.30:
            shock_onset = i
            break

    cut_end = max(int(0.35 * SR), shock_onset - int(0.042 * SR))
    # Trim any leading near-silence before actual whistle begins
    pre_env = env[:cut_end]
    pre_pk = float(np.max(pre_env)) if len(pre_env) else 0.0
    if pre_pk > 1e-6:
        active = np.flatnonzero(pre_env >= pre_pk * 0.06)
        i_start = int(active[0]) if len(active) else 0
    else:
        i_start = 0

    k = int(target_dur_s * SR)
    if (cut_end - i_start) >= k:
        seg = sig[cut_end - k : cut_end].copy()
    else:
        raw_seg = sig[i_start:cut_end].copy()
        if len(raw_seg) >= int(0.30 * SR):
            seg = _resamp(raw_seg, float(len(raw_seg)) / float(k))[:k]
        else:
            seg = np.pad(raw_seg, ((max(0, k - len(raw_seg)), 0), (0, 0)))[:k]

    # Emphasize downward Doppler crescendo envelope + fade edges cleanly
    u = np.linspace(0.0, 1.0, len(seg), dtype=np.float32)[:, None]
    cresc = 0.42 + 0.68 * (u ** 1.25)
    seg = seg * cresc
    return _fade(seg, fade_in_ms=35.0, fade_out_ms=18.0)


def _apply_pan_sweep(sig: np.ndarray, left_to_right: bool = True) -> np.ndarray:
    u = np.linspace(0.0, 1.0, len(sig), dtype=np.float32)
    ang = (u if left_to_right else (1.0 - u)) * (0.5 * np.pi)
    g_l = np.cos(ang) * 0.85 + 0.25
    g_r = np.sin(ang) * 0.85 + 0.25
    out = sig.copy()
    out[:, 0] *= g_l
    out[:, 1] *= g_r
    return out


def _add_concrete_room_reflections(
    mix: np.ndarray,
    dry_src: np.ndarray,
    taps: tuple[tuple[float, float, float, float], ...] = (
        (0.016, 0.34, 1.00, 0.42),
        (0.034, 0.28, 0.42, 1.00),
        (0.058, 0.22, 0.92, 0.56),
        (0.092, 0.16, 0.50, 0.92),
    ),
) -> None:
    """Adds early concrete corridor/apartment Haas reflections (130..1850 Hz)."""
    refl = _fft_eq(dry_src[: min(len(dry_src), int(1.6 * SR))], 130.0, 1850.0)
    for idx_t, (td, gn, pl, pr) in enumerate(taps):
        src_t = refl[:, ::-1] if (idx_t % 2 == 1) else refl
        _place_st(mix, src_t, td, gain=gn, pan_l=pl, pan_r=pr, fade_in_ms=4.0, fade_out_ms=80.0)


def build_all() -> None:
    all_raw = _ensure_all_sources()
    _batch_decode_via_blender(all_raw)

    # Load decoded real CC0 sources
    shell_ov1 = _trim_onset(_load_f32(RAW_ARTY_DIR / "R18-04-Artillery_Shells_Fly_Overhead.wav"), 0.03)
    shell_ov2 = _trim_onset(_load_f32(RAW_ARTY_DIR / "GUNArtl_Large_shells_flies_overhead.wav"), 0.03)
    whistle_raw1 = _load_f32(RAW_ARTY_DIR / "R09-51-Long_Whistle_and_Hit.wav")
    whistle_raw2 = _load_f32(RAW_ARTY_DIR / "R02-21-Missile_Whistle_and_Explosion.wav")

    howitzer_gun = _trim_onset(_load_f32(RAW_ARTY_DIR / "R12-38-Large_Artillery_Gun.wav"), 0.04)
    cannon_rev = _trim_onset(_load_f32(RAW_ARTY_DIR / "GUNCano_Big_cannon_with_reverb.wav"), 0.04)

    exp_glass = _trim_onset(_load_f32(RAW_ARTY_DIR / "R29-33-Large_Explosion_with_Metal_and_Glass_Debris.wav"), 0.04)
    crash_bldg = _trim_onset(_load_f32(RAW_ARTY_DIR / "DESTRCrsh_Crash_inside_building.wav"), 0.04)
    wall_collapse = _trim_onset(_load_f32(RAW_ARTY_DIR / "DESTRClpse_Wall_falls_down_from_fire_damage.wav"), 0.03)
    heavy_rev = _trim_onset(_load_f32(RAW_ARTY_DIR / "EXPLReal_Heavy_explosion_with_reverberation.wav"), 0.04)
    sharp_rev = _trim_onset(_load_f32(RAW_ARTY_DIR / "EXPLReal_Heavy_sharp_explosion_with_reverb.wav"), 0.04)
    large_deb = _trim_onset(_load_f32(RAW_ARTY_DIR / "EXPLReal_Large_explosion_with_debris.wav"), 0.04)
    fall_deb = _trim_onset(_load_f32(RAW_ARTY_DIR / "EXPLReal_Explosion_with_falling_debris.wav"), 0.04)

    muffled_exp = _trim_onset(_load_f32(RAW_ROOT / "Muffled_Distant_Explosion.wav"), 0.04)
    rock_break = _trim_onset(_load_f32(RAW_ROOT / "rock_break.ogg"), 0.04)
    cave_in = _trim_onset(_load_f32(RAW_ROOT / "cave_in_-_starninjas.ogg"), 0.04)

    glass_brk = [_trim_onset(_load_f32(RAW_ROOT / f"bfh1_glass_breaking_0{i}.ogg"), 0.04) for i in range(1, 5)]
    glass_fal = [_trim_onset(_load_f32(RAW_ROOT / f"bfh1_glass_falling_0{i}.ogg"), 0.04) for i in range(1, 5)]
    rock_brk = [_trim_onset(_load_f32(RAW_ROOT / f"bfh1_rock_breaking_0{i}.ogg"), 0.04) for i in range(1, 4)]
    rock_fal = [_trim_onset(_load_f32(RAW_ROOT / f"bfh1_rock_falling_0{i}.ogg"), 0.04) for i in range(1, 5)]
    metal_fal = [_trim_onset(_load_f32(RAW_ROOT / f"bfh1_metal_falling_0{i}.ogg"), 0.04) for i in range(1, 4)]
    wood_brk = [_trim_onset(_load_f32(RAW_ROOT / f"bfh1_wood_breaking_0{i}.ogg"), 0.04) for i in range(1, 3)]

    report: list[dict] = []

    # ------------------------------------------------------------------
    # 1) Realistic Distant D-30 Battery Firing Shot (1.35s)
    # ------------------------------------------------------------------
    fire_n = int(1.35 * SR)
    fire_mix = np.zeros((fire_n, 2), dtype=np.float32)
    h_seg = _fft_eq(howitzer_gun[:fire_n], 34.0, 2100.0)
    c_seg = _fft_eq(cannon_rev[:fire_n], 28.0, 1450.0)
    _place_st(fire_mix, h_seg, 0.0, gain=1.08, fade_in_ms=4.0, fade_out_ms=140.0)
    _place_st(fire_mix, c_seg, 0.015, gain=0.92, pan_l=0.90, pan_r=1.00, fade_in_ms=6.0, fade_out_ms=160.0)
    _place_st(fire_mix, _fft_eq(muffled_exp[: int(1.2 * SR)], 26.0, 320.0), 0.045, gain=0.65, fade_in_ms=14.0, fade_out_ms=180.0)
    fire_mix = _compress_tail_if_needed(fire_mix, drive=2.0, min_rms=0.075)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Distant_Fire.wav", fire_mix, drive=1.65, target_peak=0.86))

    # ------------------------------------------------------------------
    # 2) Two-Phase Real Projectile Flight:
    #    Phase 1: Mid-trajectory overhead artillery shell air tear (2 variants)
    #    Phase 2: Pre-impact Doppler shell whistle / howl (2 variants, NO premature explosion)
    # ------------------------------------------------------------------
    fl1_seg = _extract_active_segment(shell_ov1, 1.65, (0.0, 0.65))
    fl2_seg = _extract_active_segment(shell_ov2, 1.55, (0.0, 0.85))
    fl1_mix = _apply_pan_sweep(_fft_eq(fl1_seg, 140.0, 6800.0), left_to_right=True)
    fl1_mix = _compress_tail_if_needed(fl1_mix, drive=2.1, min_rms=0.085)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Shell_Flight_1.wav", fl1_mix, drive=1.55, target_peak=0.82, fade_in_ms=30.0, fade_out_ms=45.0))

    fl2_mix = _apply_pan_sweep(_fft_eq(fl2_seg, 130.0, 7200.0), left_to_right=False)
    fl2_mix = _compress_tail_if_needed(fl2_mix, drive=2.1, min_rms=0.085)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Shell_Flight_2.wav", fl2_mix, drive=1.55, target_peak=0.82, fade_in_ms=30.0, fade_out_ms=45.0))

    # Whistle Variant 1: pure pre-impact descending howl + terminal air shear from shell_ov2
    wh1_base = _extract_pre_impact_whistle(whistle_raw1, target_dur_s=1.38)
    wh1_n = len(wh1_base)
    wh1_mix = np.zeros((wh1_n, 2), dtype=np.float32)
    _place_st(wh1_mix, _fft_eq(wh1_base, 180.0, 7200.0), 0.0, gain=1.08, fade_in_ms=35.0, fade_out_ms=18.0)
    air_tail1 = _fft_eq(fl2_seg[: int(0.68 * SR)], 260.0, 6400.0)
    _place_st(wh1_mix, air_tail1, max(0.0, (wh1_n / float(SR)) - 0.68), gain=0.44, pan_l=0.86, pan_r=1.00, fade_in_ms=90.0, fade_out_ms=16.0)
    wh1_mix = _compress_tail_if_needed(wh1_mix, drive=2.2, min_rms=0.095)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Incoming_Whistle.wav", wh1_mix, drive=1.65, target_peak=0.87, fade_in_ms=30.0, fade_out_ms=16.0))

    # Whistle Variant 2: missile/shell scream + overhead rip layer
    wh2_base = _extract_pre_impact_whistle(whistle_raw2, target_dur_s=1.44)
    wh2_n = len(wh2_base)
    wh2_mix = np.zeros((wh2_n, 2), dtype=np.float32)
    _place_st(wh2_mix, _fft_eq(wh2_base, 180.0, 7400.0), 0.0, gain=1.05, fade_in_ms=35.0, fade_out_ms=18.0)
    air_tail2 = _fft_eq(fl1_seg[: int(0.75 * SR)], 220.0, 6200.0)
    _place_st(wh2_mix, air_tail2, max(0.0, (wh2_n / float(SR)) - 0.75), gain=0.46, pan_l=1.00, pan_r=0.84, fade_in_ms=95.0, fade_out_ms=16.0)
    wh2_mix = _compress_tail_if_needed(wh2_mix, drive=2.2, min_rms=0.095)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Incoming_Whistle_2.wav", wh2_mix, drive=1.65, target_peak=0.87, fade_in_ms=30.0, fade_out_ms=16.0))

    # ------------------------------------------------------------------
    # 3) Building Structural Explosions (6-Apartment 122mm & 3-Apartment FPV)
    # ------------------------------------------------------------------
    def _build_arty_bldg_blast(variant: int = 1, dur_s: float = 3.12) -> np.ndarray:
        n = int(dur_s * SR)
        m = np.zeros((n, 2), dtype=np.float32)
        if variant == 1:
            core = sharp_rev[: int(1.65 * SR)]
            body = heavy_rev[: int(2.20 * SR)]
            mg_deb = exp_glass[: int(2.30 * SR)]
            cr_in = crash_bldg[: int(1.85 * SR)]
            r_col = wall_collapse[: int(2.60 * SR)]
        else:
            core = heavy_rev[: int(1.85 * SR)]
            body = _resamp(sharp_rev[: int(1.80 * SR)], 0.94)
            mg_deb = _resamp(exp_glass[: int(2.30 * SR)], 1.04)
            cr_in = _resamp(crash_bldg[: int(1.85 * SR)], 0.96)
            r_col = _resamp(wall_collapse[: int(2.60 * SR)], 0.95)

        _place_st(m, core, 0.0, gain=1.06, fade_in_ms=2.0, fade_out_ms=110.0)
        _place_st(m, body, 0.008, gain=0.88, fade_in_ms=4.0, fade_out_ms=160.0)
        # Heavy enclosed sub-pressure boom (concrete interior box)
        _place_st(m, _fft_eq(muffled_exp[: int(2.6 * SR)], 26.0, 340.0), 0.006, gain=1.22, fade_in_ms=6.0, fade_out_ms=240.0)
        # Interior building crash + structural concrete wall snap
        _place_st(m, cr_in, 0.012, gain=0.96, pan_l=0.92, pan_r=1.00, fade_in_ms=4.0, fade_out_ms=140.0)
        _place_st(m, mg_deb, 0.018, gain=0.85, pan_l=1.00, pan_r=0.90, fade_in_ms=5.0, fade_out_ms=160.0)
        # Early corridor/stairwell reflections (hallmark of inside-building acoustics)
        n_refl = min(len(cr_in), len(core))
        _add_concrete_room_reflections(m, cr_in[:n_refl] * 0.72 + core[:n_refl] * 0.45)

        # Concrete panel & floor slab fracture
        _place_st(m, rock_break[: int(1.1 * SR)], 0.028, gain=0.92, pan_l=1.00, pan_r=0.78, fade_in_ms=4.0, fade_out_ms=90.0)
        _place_st(m, rock_brk[variant % len(rock_brk)], 0.048, gain=0.78, pan_l=0.72, pan_r=1.04, fade_in_ms=4.0, fade_out_ms=70.0)

        # Multi-apartment window glass blowouts across 6 apartments
        _place_st(m, glass_brk[(variant - 1) % 4], 0.032, gain=0.76, pan_l=1.08, pan_r=0.58, fade_in_ms=3.0, fade_out_ms=70.0)
        _place_st(m, glass_brk[variant % 4], 0.088, gain=0.72, pan_l=0.56, pan_r=1.08, fade_in_ms=4.0, fade_out_ms=80.0)
        _place_st(m, glass_brk[(variant + 1) % 4], 0.165, gain=0.60, pan_l=0.95, pan_r=0.72, fade_in_ms=5.0, fade_out_ms=80.0)

        # Masonry collapse rumble + glass & concrete rain tail
        _place_st(m, _fft_eq(r_col, 55.0, 3800.0), 0.140, gain=0.84, fade_in_ms=18.0, fade_out_ms=260.0)
        _place_st(m, glass_fal[variant % 4][: int(1.2 * SR)], 0.36, gain=0.52, pan_l=1.05, pan_r=0.60, fade_in_ms=14.0, fade_out_ms=120.0)
        _place_st(m, rock_fal[(variant + 1) % 4][: int(1.1 * SR)], 0.62, gain=0.58, pan_l=0.62, pan_r=1.04, fade_in_ms=14.0, fade_out_ms=140.0)
        return _compress_tail_if_needed(m, drive=2.25, min_rms=0.095)

    ab1 = _build_arty_bldg_blast(variant=1, dur_s=3.12)
    ab2 = _build_arty_bldg_blast(variant=2, dur_s=3.16)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Bldg_Blast_1.wav", ab1, drive=2.05, target_peak=0.92))
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Bldg_Blast_2.wav", ab2, drive=2.05, target_peak=0.92))

    # Far/Recon altitude building blast (air absorption LP + courtyard box echo tail)
    ab_far_n = int(3.25 * SR)
    ab_far = np.zeros((ab_far_n, 2), dtype=np.float32)
    _place_st(ab_far, _fft_eq(ab1, 34.0, 2600.0), 0.0, gain=0.96, fade_in_ms=8.0, fade_out_ms=220.0)
    _place_st(ab_far, _fft_eq(ab2[:, ::-1], 45.0, 1450.0), 0.135, gain=0.44, fade_in_ms=24.0, fade_out_ms=260.0)
    _place_st(ab_far, _fft_eq(muffled_exp[: int(2.6 * SR)], 26.0, 290.0), 0.025, gain=0.72, fade_in_ms=12.0, fade_out_ms=260.0)
    ab_far = _compress_tail_if_needed(ab_far, drive=2.15, min_rms=0.088)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Bldg_Blast_Far.wav", ab_far, drive=1.80, target_peak=0.87))

    # Cascading building debris & glass collapse tail (2.95s)
    rub_n = int(2.95 * SR)
    rub = np.zeros((rub_n, 2), dtype=np.float32)
    _place_st(rub, _fft_eq(wall_collapse[:rub_n], 50.0, 5200.0), 0.0, gain=0.95, fade_in_ms=14.0, fade_out_ms=240.0)
    _place_st(rub, _fft_eq(cave_in[: int(2.5 * SR)], 45.0, 2400.0), 0.06, gain=0.78, pan_l=0.85, pan_r=1.00, fade_in_ms=22.0, fade_out_ms=260.0)
    for idx_r, (t0, clip, pl, pr, gn) in enumerate([
        (0.08, glass_fal[0], 1.06, 0.56, 0.72),
        (0.24, rock_fal[0], 0.58, 1.05, 0.76),
        (0.46, metal_fal[0], 1.04, 0.62, 0.66),
        (0.72, glass_fal[1], 0.60, 1.06, 0.64),
        (1.04, wood_brk[0], 0.98, 0.70, 0.58),
        (1.38, rock_fal[2], 0.68, 0.98, 0.54),
        (1.82, metal_fal[1], 0.95, 0.72, 0.45),
    ]):
        _place_st(rub, clip[: int(1.2 * SR)], t0, gain=gn, pan_l=pl, pan_r=pr, fade_in_ms=10.0, fade_out_ms=120.0)
    rub = _compress_tail_if_needed(rub, drive=2.2, min_rms=0.082)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Bldg_Rubble_Cascade.wav", rub, drive=1.80, target_peak=0.86))

    # FPV Drone Building Interior / L-Breach Blasts (2 variants)
    def _build_fpv_bldg_blast(variant: int = 1, dur_s: float = 2.45) -> np.ndarray:
        n = int(dur_s * SR)
        m = np.zeros((n, 2), dtype=np.float32)
        src_core = sharp_rev[: int(1.35 * SR)] if variant == 1 else _resamp(sharp_rev[: int(1.35 * SR)], 1.05)
        _place_st(m, src_core, 0.0, gain=1.08, fade_in_ms=2.0, fade_out_ms=90.0)
        _place_st(m, _fft_eq(muffled_exp[: int(1.9 * SR)], 30.0, 420.0), 0.005, gain=1.05, fade_in_ms=4.0, fade_out_ms=190.0)
        _place_st(m, crash_bldg[: int(1.55 * SR)], 0.010, gain=0.98, pan_l=1.00, pan_r=0.88, fade_in_ms=3.0, fade_out_ms=130.0)
        _add_concrete_room_reflections(
            m,
            crash_bldg[: int(1.2 * SR)] * 0.80,
            taps=((0.014, 0.36, 1.0, 0.40), (0.031, 0.28, 0.40, 1.0), (0.054, 0.20, 0.90, 0.55)),
        )
        _place_st(m, rock_brk[(variant - 1) % 3], 0.026, gain=0.85, pan_l=0.74, pan_r=1.04, fade_in_ms=4.0, fade_out_ms=70.0)
        _place_st(m, glass_brk[variant % 4], 0.024, gain=0.88, pan_l=1.08, pan_r=0.58, fade_in_ms=3.0, fade_out_ms=70.0)
        _place_st(m, glass_brk[(variant + 2) % 4], 0.075, gain=0.72, pan_l=0.60, pan_r=1.06, fade_in_ms=4.0, fade_out_ms=70.0)
        _place_st(m, glass_fal[variant % 4][: int(1.0 * SR)], 0.28, gain=0.56, pan_l=0.95, pan_r=0.68, fade_in_ms=10.0, fade_out_ms=110.0)
        _place_st(m, rock_fal[variant % 4][: int(1.0 * SR)], 0.44, gain=0.52, pan_l=0.68, pan_r=0.95, fade_in_ms=12.0, fade_out_ms=120.0)
        return _compress_tail_if_needed(m, drive=2.2, min_rms=0.090)

    fpv1 = _build_fpv_bldg_blast(variant=1, dur_s=2.45)
    fpv2 = _build_fpv_bldg_blast(variant=2, dur_s=2.50)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_FPV_Bldg_Blast_1.wav", fpv1, drive=1.95, target_peak=0.90))
    report.append(_master_and_save(AK_KIT_DIR / "SFX_FPV_Bldg_Blast_2.wav", fpv2, drive=1.95, target_peak=0.90))

    # ------------------------------------------------------------------
    # 4) Refreshed Open-Ground CC0 Artillery Impacts (Distinct from Building Hits)
    # ------------------------------------------------------------------
    gc_n = int(2.55 * SR)
    gc_mix = np.zeros((gc_n, 2), dtype=np.float32)
    _place_st(gc_mix, large_deb[: int(1.85 * SR)], 0.0, gain=1.08, fade_in_ms=2.0, fade_out_ms=120.0)
    _place_st(gc_mix, fall_deb[: int(1.75 * SR)], 0.014, gain=0.78, pan_l=0.86, pan_r=1.00, fade_in_ms=4.0, fade_out_ms=140.0)
    _place_st(gc_mix, _fft_eq(muffled_exp[: int(2.45 * SR)], 26.0, 380.0), 0.008, gain=1.18, fade_in_ms=6.0, fade_out_ms=220.0)
    gc_mix = _compress_tail_if_needed(gc_mix, drive=2.15, min_rms=0.088)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Impact_Close.wav", gc_mix, drive=1.90, target_peak=0.90))

    gf_n = int(2.75 * SR)
    gf_mix = np.zeros((gf_n, 2), dtype=np.float32)
    _place_st(gf_mix, _fft_eq(large_deb[: int(2.1 * SR)], 30.0, 1850.0), 0.0, gain=0.95, fade_in_ms=12.0, fade_out_ms=200.0)
    _place_st(gf_mix, _fft_eq(muffled_exp[: int(2.65 * SR)], 26.0, 520.0), 0.018, gain=1.10, fade_in_ms=14.0, fade_out_ms=260.0)
    gf_mix = _compress_tail_if_needed(gf_mix, drive=2.0, min_rms=0.080)
    report.append(_master_and_save(AK_KIT_DIR / "SFX_Arty_Impact_Far.wav", gf_mix, drive=1.65, target_peak=0.82))

    # Update spatial mono building breach hits for UE4 Audio assets
    for fn, src_m in (
        ("SFX_Panelka_Breach_Hit.wav", ab1),
        ("SFX_Tower16_Breach_Hit.wav", ab2),
    ):
        mono = _fft_eq(np.mean(src_m, axis=1), 32.0, 4200.0)
        mono = _compress_tail_if_needed(mono, drive=1.95, min_rms=0.085)
        report.append(_master_and_save(AUDIO_DIR / fn, mono, drive=1.80, target_peak=0.87, stereo=False))

    # Strict validation gate
    for r in report:
        ok = (0.05 < r["rms"] < 0.45) and (0.65 <= r["peak"] <= 0.96) and (r["dur_s"] >= 1.0)
        tag = "OK" if ok else "BAD"
        print(
            f"[{tag}] {Path(r['file']).name:34s} ch={r['ch']} dur={r['dur_s']:.2f}s rms={r['rms']:.4f} peak={r['peak']:.4f}",
            flush=True,
        )
        if not ok:
            raise RuntimeError(f"Audio QA failed for {r}")
    print(f"ARTY_BLDG_CC0_AUDIO_OK=1 count={len(report)}", flush=True)


if __name__ == "__main__":
    build_all()
