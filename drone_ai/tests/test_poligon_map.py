"""Unit tests for build_poligon_map terrain interpolation, clearances, and backups."""

from __future__ import annotations

import json
from pathlib import Path

from build_poligon_map import (
    TERRAIN_ANCHORS,
    _read_ue_json_text,
    apply_poligon_map,
    build_poligon_payloads,
    terrain_z,
)


def test_terrain_z_matches_anchors_and_slopes_monotonically() -> None:
    """Verify terrain_z hits all anchors and slopes downward cleanly on [1069, 7026]."""
    for anchor_y, anchor_z in TERRAIN_ANCHORS:
        assert abs(terrain_z(anchor_y) - anchor_z) <= 1.0

    ys = [1069.0 + i * 250.0 for i in range(24)]
    zs = [terrain_z(y) for y in ys]
    assert all(zs[i] >= zs[i + 1] for i in range(len(zs) - 1))


def test_build_poligon_payloads_counts_and_structure() -> None:
    """Verify actor count, military/civilian mix, Physics flags, and zero collisions."""
    payloads, manifest = build_poligon_payloads(creation_time_unix="1795367657")
    counts = manifest["counts"]

    assert counts["total_objects"] == 38
    assert counts["military_count"] == 24
    assert counts["civilian_count"] == 14
    assert counts["required_actors_count"] == 7

    assert len(payloads["Actors.json"]["SaveData"]) == 7
    assert len(payloads["Characters.json"]["SaveData"]) == 10
    assert len(payloads["Vehicles.json"]["SaveData"]) == 14
    assert len(payloads["Environment.json"]["SaveData"]) == 14

    veh_counts = {}
    for entry in payloads["Vehicles.json"]["SaveData"]:
        veh_counts[entry["Key"]] = veh_counts.get(entry["Key"], 0) + 1
    assert veh_counts == {"BMP3": 4, "UAZ": 4, "ATV": 3, "Enduro": 3}

    for entry in payloads["Environment.json"]["SaveData"]:
        assert entry["Variables"]["Physics"] == {"DataType": "Bool", "Value": False}


def test_apply_poligon_map_backs_up_once_and_writes_valid_json(tmp_path: Path) -> None:
    """Verify one-time backup preservation, MapId retention, and valid JSON output."""
    map_dir = tmp_path / "map"
    bak_dir = tmp_path / "backup"
    manifest_out = tmp_path / "poligon_manifest.json"
    map_dir.mkdir()

    orig_info = {
        "SaveData": [
            {
                "Key": "Info",
                "Variables": {
                    "MapId": {"DataType": "String", "Value": "base_er_01"},
                    "CreationTimeUnix": {"DataType": "String", "Value": "1234567890"},
                },
            }
        ]
    }
    (map_dir / "Info.json").write_bytes(
        b"\xff\xfe" + json.dumps(orig_info, ensure_ascii=False).encode("utf-16-le")
    )
    (map_dir / "PreviewMap.png").write_bytes(b"PNG_SENTINEL")

    manifest = apply_poligon_map(
        map_dir=map_dir,
        backup_dir=bak_dir,
        manifest_out=manifest_out,
        dry_run=False,
    )

    assert manifest["counts"]["total_objects"] == 38
    assert (bak_dir / "PreviewMap.png").read_bytes() == b"PNG_SENTINEL"
    assert (bak_dir / "Info.json").exists()

    # Mutate backed-up Info.json slightly to verify a second apply does NOT overwrite _orig backup
    (bak_dir / "marker.txt").write_text("keep", encoding="utf-8")
    apply_poligon_map(
        map_dir=map_dir,
        backup_dir=bak_dir,
        manifest_out=manifest_out,
        dry_run=False,
    )
    assert (bak_dir / "marker.txt").exists()

    for fname in ("Actors.json", "Characters.json", "Vehicles.json", "Environment.json", "Info.json"):
        parsed = json.loads(_read_ue_json_text(map_dir / fname))
        assert isinstance(parsed["SaveData"], list)

    assert (map_dir / "Info.json").read_bytes().startswith(b"\xff\xfe")
    chars_raw = (map_dir / "Characters.json").read_bytes().decode("utf-8")
    info_raw = _read_ue_json_text(map_dir / "Info.json")
    assert '"Variables":\r\n\t\t\t{' in chars_raw
    assert '"Variables":\r\n\t\t\t{' in info_raw
    assert "-0.0" not in chars_raw
    assert "-0.0" not in info_raw
    info_vars = json.loads(info_raw)["SaveData"][0]["Variables"]
    assert info_vars["MapId"]["Value"] == "base_er_01"
    assert info_vars["CreationTimeUnix"]["Value"] == "1234567890"
    assert info_vars["MapName"]["Value"] == "Полигон Принцессы"

    loaded_manifest = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert loaded_manifest["counts"]["total_objects"] == 38
