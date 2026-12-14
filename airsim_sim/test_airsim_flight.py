# -*- coding: utf-8 -*-
"""
Live AirSim verification & reconnaissance flight script from VS Code.
Connects to the running UE4Editor (Play mode active), discovers all
Factory / Pier / Boat / Soldier 3D poses, configures semantic segmentation IDs,
takes off, flies toward the Factory & Harbor Pier, and captures RGB + Seg + Depth.
"""

from __future__ import annotations

from pathlib import Path
import time
import cv2
import numpy as np
import airsim

VEHICLE = "FPVDrone"


def _decode_rgb(resp) -> np.ndarray:
    buf = resp.image_data_uint8
    if isinstance(buf, (bytes, bytearray, memoryview)):
        arr = np.frombuffer(buf, dtype=np.uint8)
    else:
        arr = np.asarray(buf, dtype=np.uint8)
    channels = max(1, arr.size // (resp.height * resp.width))
    img = arr.reshape(resp.height, resp.width, channels).copy()
    if channels == 4:
        img = img[:, :, :3].copy()
    return img


def main() -> int:
    client = airsim.MultirotorClient()
    client.confirmConnection()
    print("=== CONNECTED TO LIVE AIRSIM IN UE 4.27 ===")

    # Assign semantic segmentation IDs by actor name regex
    client.simSetSegmentationObjectID(".*", 0, True)
    client.simSetSegmentationObjectID("Factory_.*", 45, True)
    client.simSetSegmentationObjectID("Harbor_Pier.*", 95, True)
    client.simSetSegmentationObjectID("Target_Boat.*", 165, True)
    client.simSetSegmentationObjectID("Target_Soldier.*", 235, True)

    # Discover tagged 3D targets and print exact NED coordinates (meters)
    scene_objs = sorted(client.simListSceneObjects("^(Factory_|Harbor_Pier|Target_).*"))
    print(f"Found {len(scene_objs)} tactical objects in 3D world:")
    for name in scene_objs:
        pose = client.simGetObjectPose(name)
        p = pose.position
        if not np.isnan(p.x_val):
            print(f"  - {name:30s} NED=({p.x_val:7.2f}m, {p.y_val:7.2f}m, {p.z_val:7.2f}m)")

    # Arm, take off, and fly to a reconnaissance vantage point overlooking Factory & Pier/Boats
    client.enableApiControl(True, vehicle_name=VEHICLE)
    client.armDisarm(True, vehicle_name=VEHICLE)
    client.simSetCameraPose(
        "fpv_front",
        airsim.Pose(airsim.Vector3r(0.46, 0.0, -0.05), airsim.to_quaternion(np.deg2rad(-12.0), 0.0, 0.0)),
        vehicle_name=VEHICLE,
    )

    print("Taking off...")
    client.takeoffAsync(vehicle_name=VEHICLE).join()
    client.moveToZAsync(-11.0, 4.0, vehicle_name=VEHICLE).join()

    print("Flying reconnaissance approach toward Factory Hangar & Harbor Pier...")
    client.moveToPositionAsync(
        10.0,
        -2.0,
        -10.0,
        5.0,
        yaw_mode=airsim.YawMode(is_rate=False, yaw_or_rate=8.0),
        vehicle_name=VEHICLE,
    ).join()
    client.hoverAsync(vehicle_name=VEHICLE).join()
    time.sleep(0.6)

    # Capture synchronized RGB + Segmentation + Planar Depth from front FPV camera
    responses = client.simGetImages(
        [
            airsim.ImageRequest("fpv_front", airsim.ImageType.Scene, False, False),
            airsim.ImageRequest("fpv_front", airsim.ImageType.Segmentation, False, False),
            airsim.ImageRequest("fpv_front", airsim.ImageType.DepthPlanar, True, False),
        ],
        vehicle_name=VEHICLE,
    )

    rgb_resp, seg_resp, depth_resp = responses
    rgb = _decode_rgb(rgb_resp)
    seg = _decode_rgb(seg_resp)
    depth_m = np.asarray(depth_resp.image_data_float, dtype=np.float32).reshape(
        depth_resp.height, depth_resp.width
    )
    depth_vis = np.clip(depth_m / 90.0, 0.0, 1.0)
    depth_color = cv2.applyColorMap((depth_vis * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
    depth_color = cv2.resize(depth_color, (rgb.shape[1], rgb.shape[0]))

    # Add clean header labels onto each panel
    for tile, title in (
        (rgb, "FPV Camera (RGB 640x360)"),
        (seg, "Auto Segmentation Mask (GT)"),
        (depth_color, "Metric Depth Radar (0-90m)"),
    ):
        cv2.rectangle(tile, (0, 0), (310, 28), (20, 20, 20), -1)
        cv2.putText(tile, title, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)

    panel = np.hstack([rgb, seg, depth_color])
    out_path = Path(__file__).resolve().parent / "latest_airsim_capture.png"
    cv2.imwrite(str(out_path), panel)
    print(f"Saved RGB + Segmentation + Depth panel -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
