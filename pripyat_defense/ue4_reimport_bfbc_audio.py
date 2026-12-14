# -*- coding: utf-8 -*-
"""
Headless UE 4.27 SoundWave Reimporter (`ue4_reimport_bfbc_audio.py`):
Imports CC0 War Tapes WAV sets from `ue4_ready/ak47_kit/` into `/Game/Pripyat2009/AK47Kit/`
and 3D-spatialized mono breach WAVs from `ue4_ready/audio/` into `/Game/Pripyat2009/Audio/`.
Run ONLY headlessly (`UE4Editor-Cmd.exe -nullrhi`) when GUI UE4Editor.exe is closed (`UE4_PROCS == 0`).
"""

from __future__ import annotations

import os
import stat
import unreal

AK_SRC = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\ak47_kit"
AUD_SRC = r"D:\AirSim_UE4\StalkerPripyat2009\ue4_ready\audio"

AK_PKG = "/Game/Pripyat2009/AK47Kit"
AUD_PKG = "/Game/Pripyat2009/Audio"

AK_CONTENT = r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\AK47Kit"
AUD_CONTENT = r"D:\AirSim_UE4\Projects\DroneFactorySim\Content\Pripyat2009\Audio"

AK_WAVS = (
    "SFX_AK47_Shot",
    "SFX_AK47_Shot_1",
    "SFX_AK47_Shot_2",
    "SFX_AK47_Shot_3",
    "SFX_AK47_Tail",
    "SFX_AK47_Empty",
    "SFX_AK47_Reload",
    "SFX_AK47_Reload_Grab",
    "SFX_AK47_Reload_MagOut",
    "SFX_AK47_Reload_MagIn",
    "SFX_AK47_Reload_Bolt",
    "SFX_Wall_Breach_1",
    "SFX_Wall_Breach_2",
    "SFX_GP25_Boom",
)

AUD_WAVS = (
    "SFX_BC2_Breach_Punch",
    "SFX_Panelka_Breach_Hit",
    "SFX_Tower16_Breach_Hit",
    "SFX_Hall_Breach_Hit",
    "SFX_School_Breach_Hit",
    "SFX_Detsad_Breach_Hit",
    "SFX_Hospital_Breach_Hit",
    "SFX_Shop_Breach_Hit",
)


def _clear_readonly(folder: str) -> None:
    if not os.path.isdir(folder):
        return
    for root, _, files in os.walk(folder):
        for fn in files:
            p = os.path.join(root, fn)
            try:
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            except Exception:
                pass


def _import_batch(src_dir: str, pkg_path: str, names: tuple[str, ...]) -> int:
    if not unreal.EditorAssetLibrary.does_directory_exist(pkg_path):
        unreal.EditorAssetLibrary.make_directory(pkg_path)
    tasks = []
    for name in names:
        fp = os.path.join(src_dir, name + ".wav").replace("\\", "/")
        if not os.path.exists(fp):
            raise RuntimeError(f"Missing WAV source: {fp}")
        t = unreal.AssetImportTask()
        t.filename = fp
        t.destination_path = pkg_path
        t.destination_name = name
        t.automated = True
        t.replace_existing = True
        t.save = True
        tasks.append(t)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)
    loaded = 0
    for name in names:
        if unreal.EditorAssetLibrary.load_asset(f"{pkg_path}/{name}"):
            loaded += 1
    unreal.EditorAssetLibrary.save_directory(pkg_path, only_if_is_dirty=True, recursive=False)
    return loaded


def main() -> None:
    _clear_readonly(AK_CONTENT)
    _clear_readonly(AUD_CONTENT)
    n_ak = _import_batch(AK_SRC, AK_PKG, AK_WAVS)
    n_aud = _import_batch(AUD_SRC, AUD_PKG, AUD_WAVS)
    if n_ak != len(AK_WAVS) or n_aud != len(AUD_WAVS):
        raise RuntimeError(f"Incomplete SoundWave import: ak={n_ak}/{len(AK_WAVS)} aud={n_aud}/{len(AUD_WAVS)}")
    print(f"UE4_BFBC_AUDIO_REIMPORT_OK=1 ak={n_ak} aud={n_aud}", flush=True)


if __name__ == "__main__":
    main()
