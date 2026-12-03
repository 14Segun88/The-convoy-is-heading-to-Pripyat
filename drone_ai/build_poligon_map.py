"""Procedural layout generator for the FPV Kamikaze Drone 'Poligon Princessy' test range."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import shutil
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from src.utils.config import PROJECT_ROOT

DEFAULT_MAP_DIR: Path = Path(
    r"C:\Users\123\AppData\Local\FPVKamikazeDrone\Saved\SaveGames\MapEditor\778571204FDE376842EC96B4A42CC07D"
)
DEFAULT_BACKUP_DIR: Path = (
    PROJECT_ROOT / "data" / "map_backups" / "778571204FDE376842EC96B4A42CC07D_orig"
)
DEFAULT_MANIFEST_PATH: Path = PROJECT_ROOT / "data" / "poligon_manifest.json"

# Empirically measured ground anchors along the base_er_01 road corridor (Y, Z in UE cm).
TERRAIN_ANCHORS: Tuple[Tuple[float, float], ...] = (
    (-1090.0, 171.3),
    (-252.0, 149.6),
    (0.0, 152.0),
    (735.0, 171.5),
    (1069.0, 157.7),
    (2584.0, 134.8),
    (3230.0, 110.1),
    (4090.0, 68.7),
    (5037.0, 40.8),
    (6523.0, -5.4),
    (7026.0, -14.2),
)

ENVIRONMENT_KEYS: Dict[str, str] = {
    "Building 01": "5B729D6B4C895F87EF4BF78EDBF7D7FB",
    "Examplehouse": "F9B4A1C048A658854911389EA9B2AF31",
    "Body Truck 04": "596737E0497CD859AE23C793ED97B86A",
    "SM_Cylinder": "21E819034C5648885C82C48D3572FEB6",
    "Dumpster 02": "90A25B2948C824B0A7B4FC82E640B5D3",
}


@dataclass(frozen=True)
class RangeObjectSpec:
    """Single object placement specification along the range road."""

    name: str
    json_file: str
    key: str
    category: str
    yolo_class: str
    footprint_class: str
    x: float
    y: float
    yaw: float
    z_offset: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0


def terrain_z(y: float) -> float:
    """Estimate ground elevation Z (cm) on base_er_01 from piecewise-linear anchors."""
    anchors = TERRAIN_ANCHORS
    if y <= anchors[0][0]:
        y0, z0 = anchors[0]
        y1, z1 = anchors[1]
        return z0 + (y - y0) * (z1 - z0) / (y1 - y0)
    if y >= anchors[-1][0]:
        y0, z0 = anchors[-2]
        y1, z1 = anchors[-1]
        return z1 + (y - y1) * (z1 - z0) / (y1 - y0)

    for idx in range(len(anchors) - 1):
        y0, z0 = anchors[idx]
        y1, z1 = anchors[idx + 1]
        if y0 <= y <= y1:
            t = (y - y0) / (y1 - y0)
            return z0 + t * (z1 - z0)
    return anchors[-1][1]


def _clean_num(val: float) -> Union[int, float]:
    val_f = float(val)
    if val_f == 0.0:
        return 0
    if val_f.is_integer():
        return int(val_f)
    return val_f


def _make_transform(
    x: float,
    y: float,
    z: float,
    yaw: float = 0.0,
    pitch: float = 0.0,
    roll: float = 0.0,
) -> Dict[str, Any]:
    return {
        "DataType": "Transform",
        "Value": {
            "LocationX": _clean_num(x),
            "LocationY": _clean_num(y),
            "LocationZ": _clean_num(z),
            "RotationPitch": _clean_num(pitch),
            "RotationYaw": _clean_num(yaw),
            "RotationRoll": _clean_num(roll),
            "ScaleX": 1,
            "ScaleY": 1,
            "ScaleZ": 1,
        },
    }


def _required_min_clearance(cls_a: str, cls_b: str) -> float:
    if cls_a == "large_building" and cls_b == "large_building":
        return 550.0
    if cls_a in {"large_building", "vehicle"} and cls_b in {"large_building", "vehicle"}:
        return 300.0
    return 150.0


def validate_layout(
    objects: Sequence[RangeObjectSpec],
    actors: Optional[Sequence[RangeObjectSpec]] = None,
) -> None:
    """Validate Y-range bounds and pairwise XY clearances across placed objects."""
    all_items: List[RangeObjectSpec] = list(objects) + list(actors or ())
    for item in all_items:
        if not (-500.0 <= item.y <= 7200.0):
            raise ValueError(
                f"Object '{item.name}' Y={item.y} outside calibrated corridor [-500, 7200]."
            )

    for i in range(len(objects)):
        a = objects[i]
        for j in range(i + 1, len(objects)):
            b = objects[j]
            dist = math.hypot(a.x - b.x, a.y - b.y)
            req = _required_min_clearance(a.footprint_class, b.footprint_class)
            if dist < req:
                raise ValueError(
                    f"Clearance violation: {a.name}({a.x}, {a.y}) vs {b.name}({b.x}, {b.y}) "
                    f"dist={dist:.1f} < {req:.1f} cm"
                )


def _required_actors_specs() -> List[RangeObjectSpec]:
    return [
        RangeObjectSpec("Ammo_Striker", "Actors.json", "Ammo_Striker", "actor", "pickup", "small", -620.0, 20.0, 0.0),
        RangeObjectSpec("Flag", "Actors.json", "Flag", "actor", "objective", "small", -620.0, 240.0, 0.0),
        RangeObjectSpec("TeamBStart", "Actors.json", "TeamBStart", "actor", "spawn", "small", 500.0, -60.0, -90.0),
        RangeObjectSpec("TeamAStart", "Actors.json", "TeamAStart", "actor", "spawn", "small", -620.0, -220.0, 90.0),
        RangeObjectSpec("KamikazeStart", "Actors.json", "KamikazeStart", "actor", "spawn", "small", 0.0, -450.0, 90.0, z_offset=275.0),
        RangeObjectSpec("StrikerStart", "Actors.json", "StrikerStart", "actor", "spawn", "small", -420.0, -450.0, 90.0, z_offset=275.0),
        RangeObjectSpec("SpectatorStart", "Actors.json", "SpectatorStart", "actor", "spawn", "small", 320.0, -450.0, 90.0, z_offset=380.0),
    ]


def _poligon_object_specs() -> List[RangeObjectSpec]:
    def soldier(x: float, y: float, yaw: float) -> RangeObjectSpec:
        return RangeObjectSpec("Soldier", "Characters.json", "Soldier", "military", "soldier", "small", x, y, yaw)

    def vehicle(key: str, yolo_cls: str, x: float, y: float, yaw: float) -> RangeObjectSpec:
        return RangeObjectSpec(key, "Vehicles.json", key, "military", yolo_cls, "vehicle", x, y, yaw)

    def env(name: str, yolo_cls: str, footprint: str, x: float, y: float, yaw: float) -> RangeObjectSpec:
        return RangeObjectSpec(name, "Environment.json", ENVIRONMENT_KEYS[name], "civilian", yolo_cls, footprint, x, y, yaw)

    return [
        # Zone 1: Near (Y = 700..2050)
        env("Body Truck 04", "vehicle", "vehicle", 620.0, 750.0, 10.0),
        vehicle("BMP3", "btr", -1050.0, 1050.0, 15.0),
        soldier(-820.0, 1300.0, -110.0),
        vehicle("UAZ", "vehicle", 720.0, 1500.0, 35.0),
        soldier(560.0, 1720.0, 180.0),
        vehicle("Enduro", "quad_moto", -620.0, 1750.0, 20.0),
        env("SM_Cylinder", "landmark_tank", "vehicle", -1350.0, 2050.0, 0.0),
        vehicle("ATV", "quad_moto", 680.0, 2050.0, 50.0),
        # Zone 2: Mid-Near (Y = 2300..3900)
        env("Examplehouse", "building", "large_building", -1750.0, 2400.0, 15.0),
        soldier(-580.0, 2500.0, 135.0),
        env("Dumpster 02", "building", "small", -1250.0, 2700.0, 90.0),
        vehicle("BMP3", "btr", 750.0, 2750.0, 115.0),
        soldier(550.0, 3000.0, -70.0),
        env("Building 01", "building", "large_building", -1050.0, 3150.0, 0.0),
        vehicle("UAZ", "vehicle", 740.0, 3400.0, 145.0),
        env("Body Truck 04", "vehicle", "vehicle", -1700.0, 3450.0, -30.0),
        soldier(-760.0, 3550.0, 45.0),
        vehicle("ATV", "quad_moto", -680.0, 3900.0, 165.0),
        # Zone 3: Mid-Far (Y = 4200..5600)
        env("Building 01", "building", "large_building", 880.0, 4350.0, 90.0),
        soldier(540.0, 4300.0, -150.0),
        vehicle("UAZ", "vehicle", -1200.0, 4450.0, -85.0),
        vehicle("Enduro", "quad_moto", 650.0, 4900.0, 130.0),
        env("Examplehouse", "building", "large_building", -1600.0, 4850.0, -45.0),
        env("Dumpster 02", "building", "small", -1150.0, 5050.0, 0.0),
        env("SM_Cylinder", "landmark_tank", "vehicle", 1050.0, 5150.0, 45.0),
        soldier(-620.0, 5150.0, 75.0),
        soldier(-820.0, 5250.0, -30.0),
        vehicle("BMP3", "btr", -1150.0, 5600.0, -65.0),
        # Zone 4: Far (Y = 5750..7100)
        env("Building 01", "building", "large_building", 980.0, 5750.0, 180.0),
        env("Body Truck 04", "vehicle", "vehicle", 650.0, 6200.0, -120.0),
        soldier(480.0, 6050.0, 10.0),
        vehicle("UAZ", "vehicle", -720.0, 6250.0, 210.0),
        vehicle("Enduro", "quad_moto", -1350.0, 6300.0, -45.0),
        env("Building 01", "building", "large_building", 1020.0, 6650.0, -90.0),
        soldier(580.0, 6800.0, -90.0),
        vehicle("ATV", "quad_moto", 720.0, 7100.0, -110.0),
        env("Examplehouse", "building", "large_building", -1800.0, 6950.0, 160.0),
        vehicle("BMP3", "btr", -750.0, 7000.0, 195.0),
    ]


def _entry_from_spec(spec: RangeObjectSpec) -> Dict[str, Any]:
    z = terrain_z(spec.y) + spec.z_offset
    variables: Dict[str, Any] = {
        "Transform": _make_transform(
            x=spec.x,
            y=spec.y,
            z=z,
            yaw=spec.yaw,
            pitch=spec.pitch,
            roll=spec.roll,
        )
    }
    if spec.json_file == "Environment.json":
        variables["Physics"] = {"DataType": "Bool", "Value": False}
    return {"Key": spec.key, "Variables": variables}


def build_poligon_payloads(creation_time_unix: Optional[str] = None) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Build validated UE MapEditor JSON payloads and a ground-truth manifest."""
    actors = _required_actors_specs()
    objects = _poligon_object_specs()
    validate_layout(objects, actors=actors)

    files: Dict[str, List[Dict[str, Any]]] = {
        "Actors.json": [],
        "Characters.json": [],
        "Vehicles.json": [],
        "Environment.json": [],
    }
    for spec in actors + objects:
        files[spec.json_file].append(_entry_from_spec(spec))

    unix_str = creation_time_unix or str(int(time.time()))
    info_payload: Dict[str, Any] = {
        "SaveData": [
            {
                "Key": "Info",
                "Variables": {
                    "MapName": {"DataType": "String", "Value": "Полигон Принцессы"},
                    "MapId": {"DataType": "String", "Value": "base_er_01"},
                    "CreationTimeUnix": {"DataType": "String", "Value": unix_str},
                    "Description": {
                        "DataType": "String",
                        "Value": "Полигон ИИ Принцесса: военные и гражданские объекты вдоль дороги",
                    },
                    "Tags": {"DataType": "String", "Value": "Одиночный,"},
                    "CameraLocation": _make_transform(
                        x=-220.0,
                        y=-1450.0,
                        z=1050.0,
                        yaw=92.0,
                        pitch=-14.5,
                        roll=0.0,
                    ),
                },
            }
        ]
    }

    payloads: Dict[str, Dict[str, Any]] = {
        fname: {"SaveData": entries} for fname, entries in files.items()
    }
    payloads["Info.json"] = info_payload

    by_type: Dict[str, int] = {}
    by_yolo_class: Dict[str, int] = {}
    manifest_objects: List[Dict[str, Any]] = []
    military_count = 0
    civilian_count = 0

    for spec in objects:
        if spec.category == "military":
            military_count += 1
        else:
            civilian_count += 1
        by_type[spec.name] = by_type.get(spec.name, 0) + 1
        by_yolo_class[spec.yolo_class] = by_yolo_class.get(spec.yolo_class, 0) + 1
        manifest_objects.append(
            {
                "name": spec.name,
                "key": spec.key,
                "category": spec.category,
                "yolo_class": spec.yolo_class,
                "side": "left" if spec.x > 0 else "right",
                "location": {
                    "x": round(spec.x, 2),
                    "y": round(spec.y, 2),
                    "z": round(terrain_z(spec.y) + spec.z_offset, 2),
                },
                "yaw": round(spec.yaw, 2),
            }
        )

    manifest: Dict[str, Any] = {
        "map_id": "base_er_01",
        "map_name": "Полигон Принцессы",
        "counts": {
            "total_objects": len(objects),
            "military_count": military_count,
            "civilian_count": civilian_count,
            "required_actors_count": len(actors),
            "by_type": by_type,
            "by_yolo_class": by_yolo_class,
        },
        "objects": manifest_objects,
    }
    return payloads, manifest


def _read_ue_json_text(path: Path) -> str:
    """Decode Unreal Engine JSON text handling both UTF-8 and UTF-16 BOM files."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-16")


def _read_existing_creation_time(map_dir: Path) -> Optional[str]:
    info_path = map_dir / "Info.json"
    if not info_path.exists():
        return None
    try:
        data = json.loads(_read_ue_json_text(info_path))
        return str(data["SaveData"][0]["Variables"]["CreationTimeUnix"]["Value"])
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _write_ue_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Write UE MapEditor JSON with Allman braces (UTF-8 ASCII or UTF-16 LE BOM)."""
    text = json.dumps(payload, ensure_ascii=False, indent="\t")
    text = re.sub(r'^(\t*)("[^"]+":) \{$', r"\1\2\n\1{", text, flags=re.MULTILINE)
    text_crlf = text.replace("\r\n", "\n").replace("\n", "\r\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    if text_crlf.isascii():
        path.write_bytes(text_crlf.encode("utf-8"))
    else:
        path.write_bytes(b"\xff\xfe" + text_crlf.encode("utf-16-le"))


def apply_poligon_map(
    map_dir: Union[str, Path] = DEFAULT_MAP_DIR,
    backup_dir: Union[str, Path] = DEFAULT_BACKUP_DIR,
    manifest_out: Union[str, Path] = DEFAULT_MANIFEST_PATH,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Back up the original map folder (once) and write the Poligon layout + manifest."""
    target_dir = Path(map_dir)
    bak_dir = Path(backup_dir)
    manifest_path = Path(manifest_out)

    creation_time = _read_existing_creation_time(target_dir)
    payloads, manifest = build_poligon_payloads(creation_time_unix=creation_time)
    manifest["map_dir"] = str(target_dir)
    manifest["backup_dir"] = str(bak_dir)

    if dry_run:
        return manifest

    if target_dir.exists() and not bak_dir.exists():
        bak_dir.mkdir(parents=True, exist_ok=True)
        for src_file in target_dir.iterdir():
            if src_file.is_file():
                shutil.copy2(src_file, bak_dir / src_file.name)

    target_dir.mkdir(parents=True, exist_ok=True)
    for fname, payload in payloads.items():
        _write_ue_json(target_dir / fname, payload)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for map layout generation."""
    parser = argparse.ArgumentParser(
        description="Build the 'Полигон Принцессы' training range in FPVKamikazeDrone MapEditor JSON format."
    )
    parser.add_argument("--map-dir", type=str, default=str(DEFAULT_MAP_DIR), help="Target MapEditor folder.")
    parser.add_argument("--backup-dir", type=str, default=str(DEFAULT_BACKUP_DIR), help="Backup folder for original files.")
    parser.add_argument("--manifest-out", type=str, default=str(DEFAULT_MANIFEST_PATH), help="Ground-truth JSON manifest path.")
    parser.add_argument("--apply", action="store_true", help="Write generated files to --map-dir (after one-time backup).")
    parser.add_argument("--dry-run", action="store_true", help="Validate layout and print summary without writing files.")
    return parser.parse_args()


def main() -> int:
    """Validate and optionally write the Poligon map files."""
    args = parse_args()
    do_dry_run = args.dry_run or not args.apply
    manifest = apply_poligon_map(
        map_dir=args.map_dir,
        backup_dir=args.backup_dir,
        manifest_out=args.manifest_out,
        dry_run=do_dry_run,
    )
    counts = manifest["counts"]
    mode_label = "DRY-RUN" if do_dry_run else "APPLIED"
    print(
        f"[{mode_label}] {manifest['map_name']} ({manifest['map_id']}) | "
        f"total={counts['total_objects']} (military={counts['military_count']}, "
        f"civilian={counts['civilian_count']}, actors={counts['required_actors_count']})"
    )
    print(f"By type: {counts['by_type']}")
    if not do_dry_run:
        print(f"Backup: {args.backup_dir}")
        print(f"Manifest: {args.manifest_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
