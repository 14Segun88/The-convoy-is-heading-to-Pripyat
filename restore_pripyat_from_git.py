#!/usr/bin/env python3
"""
Восстановление проекта «Оборона Припяти» (v0.3-cpp-hunter-ppo-native) из GitHub Release + ветки Git.

Режимы:
  --mode game  (по умолчанию) — скачивает готовую нативную сборку WindowsNoEditor (Blocks.exe + Content),
               проверяет SHA-256 и раскладывает конфиги. Готово к запуску через start_pripyat_p6_exe.bat.
  --mode full  — дополнительно восстанавливает полный C++ проект UE 4.27 в D:\AirSim_UE4\Projects\DroneFactorySim
               и веса YOLOv8 / HunterPPO + indoor-датасет в D:\drone_ai_demos.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

OWNER_REPO = "14Segun88/The-convoy-is-heading-to-Pripyat"
RELEASE_TAG = "v0.3-cpp-hunter-ppo-native"


def read_github_token() -> str:
    """Optionally reuse local git credential helper token if available."""
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True,
            capture_output=True,
            timeout=10,
        )
        for line in proc.stdout.splitlines():
            if line.startswith("password="):
                return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return os.environ.get("GITHUB_TOKEN", "").strip()


def load_assets(repo_root: Path, token: str) -> list[dict]:
    manifest_path = repo_root / "release_manifest.json"
    if manifest_path.exists():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("assets"):
            return data["assets"]

    url = f"https://api.github.com/repos/{OWNER_REPO}/releases/tags/{RELEASE_TAG}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "PripyatRestore/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        rel = json.loads(resp.read().decode("utf-8"))
    assets = []
    for a in rel.get("assets", []):
        assets.append({
            "name": a["name"],
            "size": a["size"],
            "url": a["browser_download_url"],
            "sha256": "",
        })
    return assets


def download_and_verify(asset: dict, tmp_dir: Path, token: str) -> Path:
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out_path = tmp_dir / asset["name"]
    expected_size = int(asset.get("size", 0))
    expected_sha = str(asset.get("sha256", "")).lower().strip()

    headers = {"User-Agent": "PripyatRestore/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    print(f"[DOWNLOAD] {asset['name']} ({expected_size / (1024 * 1024):.1f} MB)...")
    req = urllib.request.Request(asset["url"], headers=headers)
    h = hashlib.sha256()
    downloaded = 0
    last_pct = -1
    with urllib.request.urlopen(req, timeout=900) as resp, out_path.open("wb") as f:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            downloaded += len(chunk)
            if expected_size > 0:
                pct = int(downloaded * 100 / expected_size)
                if pct >= last_pct + 10:
                    last_pct = pct
                    print(f"  {pct}% ({downloaded / (1024 * 1024):.1f} MB)")

    if expected_size > 0 and downloaded != expected_size:
        raise RuntimeError(f"Size mismatch for {asset['name']}: got {downloaded}, expected {expected_size}")
    got_sha = h.hexdigest().lower()
    if expected_sha and got_sha != expected_sha:
        raise RuntimeError(f"SHA-256 mismatch for {asset['name']}: got {got_sha}, expected {expected_sha}")
    print(f"[OK] {asset['name']} sha256={got_sha[:16]}...")
    return out_path


def extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    print(f"[EXTRACT] {zip_path.name} -> {dest_dir}")
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(dest_dir)
    zip_path.unlink(missing_ok=True)


def pick_default_game_dir() -> Path:
    c_drive = Path("C:/")
    if c_drive.exists():
        free_c = shutil.disk_usage(c_drive).free
        if free_c >= int(1.6 * 1024 * 1024 * 1024):
            return Path("C:/PripyatGameBuild/WindowsNoEditor")
    if Path("D:/").exists():
        return Path("D:/PripyatGameBuild/WindowsNoEditor")
    return Path.cwd() / "PripyatGameBuild" / "WindowsNoEditor"


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore Pripyat P6 v0.3 from GitHub Release.")
    parser.add_argument("--mode", choices=["game", "full"], default="game",
                        help="game: standalone WindowsNoEditor .exe only; full: + UE4 C++ project & models")
    parser.add_argument("--game-dir", default="", help="Destination directory for WindowsNoEditor")
    parser.add_argument("--ue4-project-dir", default="D:/AirSim_UE4/Projects/DroneFactorySim",
                        help="Destination UE4 DroneFactorySim project folder (full mode)")
    parser.add_argument("--demos-dir", default="D:/drone_ai_demos",
                        help="Destination D:\\drone_ai_demos folder for weights & indoor dataset (full mode)")
    parser.add_argument("--temp-dir", default="", help="Temporary folder for downloading archives one at a time")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent
    game_dir = Path(args.game_dir) if args.game_dir else pick_default_game_dir()
    if args.temp_dir:
        tmp_dir = Path(args.temp_dir)
    elif Path("D:/").exists() and shutil.disk_usage("D:/").free > 2 * 1024 * 1024 * 1024:
        tmp_dir = Path("D:/_pripyat_restore_tmp")
    else:
        tmp_dir = repo_root / "_restore_tmp"

    token = read_github_token()
    assets = {a["name"]: a for a in load_assets(repo_root, token)}
    required_game = "PripyatP6_WindowsNoEditor_v0.3.zip"
    if required_game not in assets:
        raise RuntimeError(f"Asset {required_game} not found in release {RELEASE_TAG}")

    # 1. Standalone WindowsNoEditor game
    z_game = download_and_verify(assets[required_game], tmp_dir, token)
    extract_zip(z_game, game_dir)
    cfg_dst_game = game_dir / "DroneFactorySim" / "Configs" / "PripyatP6"
    cfg_dst_game.mkdir(parents=True, exist_ok=True)
    for jf in (repo_root / "configs").glob("*.json"):
        shutil.copy2(jf, cfg_dst_game / jf.name)

    if args.mode == "full":
        ue4_proj = Path(args.ue4_project_dir)
        demos_dir = Path(args.demos_dir)

        for name, target in [
            ("PripyatP6_UE4_Content_Core_v0.3.zip", ue4_proj),
            ("PripyatP6_UE4_Content_Pripyat2009_v0.3.zip", ue4_proj),
            ("PripyatP6_UE4_Plugin_AirSim_v0.3.zip", ue4_proj),
            ("PripyatP6_Models_And_IndoorDataset_v0.3.zip", demos_dir),
        ]:
            if name not in assets:
                raise RuntimeError(f"Asset {name} not found in release {RELEASE_TAG}")
            zp = download_and_verify(assets[name], tmp_dir, token)
            extract_zip(zp, target)

        src_tree = repo_root / "ue4_cpp_source" / "DroneFactorySim"
        if not src_tree.exists():
            raise RuntimeError(f"Missing tracked C++ source directory: {src_tree}")
        print(f"[COPY] {src_tree} -> {ue4_proj}")
        shutil.copytree(src_tree, ue4_proj, dirs_exist_ok=True)
        cfg_dst_proj = ue4_proj / "Configs" / "PripyatP6"
        cfg_dst_proj.mkdir(parents=True, exist_ok=True)
        for jf in (repo_root / "configs").glob("*.json"):
            shutil.copy2(jf, cfg_dst_proj / jf.name)

    shutil.rmtree(tmp_dir, ignore_errors=True)
    print("\n[DONE] Восстановление завершено!")
    print(f"  Готовая игра (.exe): {game_dir / 'DroneFactorySim' / 'Binaries' / 'Win64' / 'Blocks.exe'}")
    print(f"  Запуск игры:          {repo_root / 'start_pripyat_p6_exe.bat'}")
    if args.mode == "full":
        print(f"  UE4 C++ проект:       {Path(args.ue4_project_dir) / 'DroneFactorySim.uproject'}")
        print(f"  Веса и датасет:       {args.demos_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
