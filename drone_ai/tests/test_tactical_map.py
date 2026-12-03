"""Unit tests for TacticalMap Battleship grid, clock bearings, and Map 1 roads."""

from __future__ import annotations

import pytest

from src.navigation.tactical_map import (
    TacticalMap,
    angle_to_clock_str,
    azimuth_deg,
)


def test_coastal_village_yaml_and_clock_bearings() -> None:
    """Verify Map 1 loads cleanly and matches 12/03/06/09/08:30 clock bearings."""
    tmap = TacticalMap.default_coastal_village()
    assert tmap.map_id == "coastal_village"
    assert tmap.name == "Прибрежный посёлок"
    assert len(tmap.roads) == 3
    assert len(tmap.waypoints) == 7

    ref = tmap.clock_reference
    assert angle_to_clock_str(azimuth_deg(ref, (500.0, 100.0))) == "12:00"
    assert angle_to_clock_str(azimuth_deg(ref, (900.0, 500.0))) == "03:00"
    assert angle_to_clock_str(azimuth_deg(ref, (500.0, 900.0))) == "06:00"
    assert angle_to_clock_str(azimuth_deg(ref, (100.0, 500.0))) == "09:00"
    assert angle_to_clock_str(azimuth_deg(ref, tmap.spawn_point)) == "08:30"


def test_battleship_grid_conversions_and_roads() -> None:
    """Verify A1-J10 cell conversions and road-corridor proximity detection."""
    tmap = TacticalMap.default_coastal_village()

    col, row, cell = tmap.xy_to_grid(*tmap.spawn_point)
    assert (col, row, cell) == (1, 5, "B6")
    assert tmap.grid_to_xy("B6") == pytest.approx((150.0, 550.0))

    assert tmap.nearest_road_info(500.0, 600.0) == pytest.approx(("main_road", 0.0, True))
    assert tmap.nearest_road_info(300.0, 240.0) == pytest.approx(("port_road_north", 0.0, True))
    assert tmap.nearest_road_info(300.0, 360.0) == pytest.approx(("port_road_south", 0.0, True))

    _, dist_far, on_road_far = tmap.nearest_road_info(950.0, 950.0)
    assert on_road_far is False
    assert dist_far > 100.0


def test_coverage_tracking_and_waypoint_lap_cycle() -> None:
    """Verify green cell coverage counts and full road-waypoint patrol cycle."""
    tmap = TacticalMap.default_coastal_village()
    tmap.reset_session()

    tel1, is_new1, _ = tmap.update_pose(152.0, 593.0, 35.0, 45.0)
    assert is_new1 is True
    assert tel1.visited_cells == 1
    assert tel1.coverage_pct == pytest.approx(1.0)

    tel2, is_new2, _ = tmap.update_pose(160.0, 580.0, 35.0, 45.0)
    assert is_new2 is False
    assert tel2.visited_cells == 1

    # Visit every waypoint in order
    reached_names = []
    for wp in tmap.waypoints:
        tel, _, reached = tmap.update_pose(wp.x, wp.y, 35.0, 0.0)
        if reached is not None:
            reached_names.append(reached)

    assert len(reached_names) == len(tmap.waypoints)
    assert tel.waypoints_reached == len(tmap.waypoints)

    # Next waypoint check starts a new patrol lap automatically
    tel_next, _, reached_again = tmap.update_pose(
        tmap.waypoints[0].x, tmap.waypoints[0].y, 35.0, 0.0
    )
    assert reached_again == tmap.waypoints[0].name
    assert tel_next.waypoints_reached == 1
