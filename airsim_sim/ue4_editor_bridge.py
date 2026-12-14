# -*- coding: utf-8 -*-
r"""
VS Code <-> Live Unreal Engine 4.27 Editor Bridge (via PythonScriptPlugin Remote Execution).

Allows both the developer and AI agent in VS Code to inspect, build, modify, and import
3D objects directly inside the open Unreal Editor window in real time!

Usage examples:
  D:\venvs\drone_ai\Scripts\python.exe airsim_sim\ue4_editor_bridge.py ping
  D:\venvs\drone_ai\Scripts\python.exe airsim_sim\ue4_editor_bridge.py list
  D:\venvs\drone_ai\Scripts\python.exe airsim_sim\ue4_editor_bridge.py build-harbor
  D:\venvs\drone_ai\Scripts\python.exe airsim_sim\ue4_editor_bridge.py import-asset D:\AirSim_UE4\Assets\my_model.fbx
  D:\venvs\drone_ai\Scripts\python.exe airsim_sim\ue4_editor_bridge.py exec "import unreal; print(unreal.EditorLevelLibrary.get_editor_world().get_name())"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

UE4_PYTHON_DIR = Path(
    r"D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Plugins\Experimental\PythonScriptPlugin\Content\Python"
)
if str(UE4_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(UE4_PYTHON_DIR))

import remote_execution as ue_remote  # type: ignore

# Python 3.9+ removed the legacy `encoding=` keyword from json.loads used by UE 4.27's remote_execution.py
_orig_json_loads = json.loads


def _compat_json_loads(s, *args, **kwargs):
    kwargs.pop("encoding", None)
    return _orig_json_loads(s, *args, **kwargs)


ue_remote._json.loads = _compat_json_loads


def run_in_live_editor(code: str, timeout_s: float = 8.0) -> dict:
    cfg = ue_remote.RemoteExecutionConfig()
    cfg.multicast_group_endpoint = ("239.0.0.1", 6766)
    cfg.multicast_bind_address = "127.0.0.1"
    cfg.command_endpoint = ("127.0.0.1", 6776)

    remote = ue_remote.RemoteExecution(cfg)
    remote.start()
    try:
        deadline = time.time() + timeout_s
        nodes = []
        while time.time() < deadline:
            nodes = remote.remote_nodes
            if nodes:
                break
            time.sleep(0.25)

        if not nodes:
            raise RuntimeError(
                "No running UE4Editor instance found on 127.0.0.1:6766. "
                "Start Unreal Editor via start_airsim_editor.bat first."
            )

        node_id = nodes[0]["node_id"]
        remote.open_command_connection(node_id)
        if len(code) > 900:
            tmp_script = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Scripts\_bridge_exec_tmp.py")
            tmp_script.parent.mkdir(parents=True, exist_ok=True)
            tmp_script.write_text(code, encoding="utf-8")
            send_cmd = "exec(open('D:/AirSim_UE4/Projects/DroneFactorySim/Scripts/_bridge_exec_tmp.py', encoding='utf-8-sig').read())"
        else:
            send_cmd = code
        result = remote.run_command(
            send_cmd,
            unattended=True,
            exec_mode=ue_remote.MODE_EXEC_FILE,
            raise_on_failure=False,
        )
        return result
    finally:
        remote.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="VS Code <-> Live UE 4.27 Editor Python Bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ping", help="Check connection to open UE4Editor and print active map info")
    sub.add_parser("list", help="List key actors and coordinates in the active UE4 level")
    sub.add_parser("build-harbor", help="Build/rebuild IndustrialHarborMap right inside the open editor")

    p_imp = sub.add_parser("import-asset", help="Import an external .fbx / .obj 3D model into Content Browser")
    p_imp.add_argument("path", help="Path to .fbx or .obj file on disk")
    p_imp.add_argument("--dest", default="/Game/ImportedAssets", help="Unreal Content destination folder")

    p_exec = sub.add_parser("exec", help="Execute custom Python code inside the live UE4Editor")
    p_exec.add_argument("code", help="Python snippet using 'import unreal'")

    args = parser.parse_args()

    if args.cmd == "ping":
        code = (
            "import unreal\n"
            "w = unreal.EditorLevelLibrary.get_editor_world()\n"
            "actors = unreal.EditorLevelLibrary.get_all_level_actors()\n"
            "print('UE4_WORLD=' + (w.get_name() if w else 'None') + ' ACTORS=' + str(len(actors)))\n"
        )
    elif args.cmd == "list":
        code = (
            "import unreal\n"
            "for a in unreal.EditorLevelLibrary.get_all_level_actors():\n"
            "    if a:\n"
            "        loc = a.get_actor_location()\n"
            "        print(f'{a.get_actor_label():32s} [{a.get_class().get_name():20s}] '\n"
            "              f'pos=({loc.x:.0f}, {loc.y:.0f}, {loc.z:.0f})')\n"
        )
    elif args.cmd == "build-harbor":
        script_path = Path(__file__).resolve().parent / "build_industrial_harbor_ue4.py"
        code = script_path.read_text(encoding="utf-8")
    elif args.cmd == "import-asset":
        src_file = os.path.abspath(args.path).replace("\\", "/")
        dest = args.dest
        code = f"""
import unreal
task = unreal.AssetImportTask()
task.filename = r"{src_file}"
task.destination_path = "{dest}"
task.automated = True
task.replace_existing = True
task.save = True
unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
print("IMPORTED:", task.imported_object_paths)
"""
    else:
        code = args.code

    res = run_in_live_editor(code)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())
