"""
Integration Tests for 1-Meter Telemetry Interpolation and ±200m Corner Slicing Math.
Uses verified 2024 British GP Qualifying (Silverstone Copse / Turn 9, VER vs NOR) fixture.
Validates:
- 1-meter spatial interpolation accuracy
- Zeroed corner time delta at entry (0.000s)
- All 5 computed corner metrics
- Teammate collision styling
- Multi-panel Plotly figure structure and GPS mini-map 1:1 aspect ratio
"""

import numpy as np
import pytest
from backend.app.agent.tools.corner_compare import compare_corner_telemetry, compute_corner_metrics
from backend.app.agent.tools.telemetry import (
    extract_lap_telemetry,
    interpolate_to_distance_grid,
    load_driver_lap,
)
from backend.app.charts.plotly_theme import get_driver_trace_styles


def test_telemetry_numeric_brake_normalization():
    """Verifies that boolean or object Brake channels are cleanly converted to numeric 0 or 100."""
    import pandas as pd

    class MockLap:
        def get_telemetry(self):
            return pd.DataFrame({
                "Distance": [10.0, 20.0, 30.0],
                "Speed": [280.0, 275.0, 260.0],
                "Throttle": [100.0, 50.0, 0.0],
                "Brake": [False, True, True],
                "nGear": [8, 7, 7],
                "RPM": [11500, 11200, 10800],
                "DRS": [0, 0, 0],
                "X": [100.0, 110.0, 120.0],
                "Y": [200.0, 210.0, 220.0],
                "Z": [0.0, 0.0, 0.0],
                "Time": pd.to_timedelta([1.0, 1.1, 1.2], unit="s"),
            })

    df = extract_lap_telemetry(MockLap())
    assert df["Brake"].dtype == float or df["Brake"].dtype == np.float64
    assert df["Brake"].tolist() == [0.0, 100.0, 100.0]


def test_1_meter_spatial_interpolation():
    """Verifies that interpolation resamples onto the exact 1-meter distance grid."""
    import pandas as pd

    df = pd.DataFrame({
        "Distance": [100.0, 110.0, 120.0],
        "Speed": [200.0, 250.0, 300.0],
        "Throttle": [50.0, 75.0, 100.0],
        "Brake": [100.0, 0.0, 0.0],
        "nGear": [5, 6, 7],
        "RPM": [10000.0, 11000.0, 12000.0],
        "DRS": [0, 0, 1],
        "X": [10.0, 20.0, 30.0],
        "Y": [10.0, 20.0, 30.0],
        "Z": [0.0, 0.0, 0.0],
        "Time": [10.0, 10.15, 10.3],
    })

    grid = np.arange(100.0, 121.0, 1.0)
    res = interpolate_to_distance_grid(df, grid)

    assert len(res["Distance"]) == 21
    assert res["Distance"][0] == 100.0
    assert res["Distance"][-1] == 120.0
    assert res["Distance"][5] == 105.0
    assert res["Speed"][0] == 200.0
    assert res["Speed"][10] == 250.0  # At 110m
    assert res["Speed"][-1] == 300.0  # At 120m


def test_2024_british_gp_copse_comparison():
    """
    Verifies full corner-by-corner comparison between VER and NOR through Copse
    using the verified 2024 British GP Qualifying data fixture.
    """
    res = compare_corner_telemetry(
        year=2024,
        grand_prix="Silverstone",
        corner="Copse",
        driver1="VER",
        driver2="NOR",
        session_type="Q",
    )

    assert res["success"] is True
    metrics = res["metrics"]
    metadata = res["metadata"]
    chart = res["chart"]
    minimap = res["minimap"]
    trace = res["trace"]

    # 1. Verify Driver and Session Metadata
    assert metadata["driver_a"]["driver_code"] == "VER"
    assert metadata["driver_b"]["driver_code"] == "NOR"
    assert metadata["corner"]["nickname"] == "Copse"
    assert metadata["corner"]["turn_number"] == 9

    # 2. Verify 5 Corner Metrics
    # Braking point delta
    assert "braking_point_delta_m" in metrics
    assert isinstance(metrics["braking_point_delta_m"], (int, float))

    # Apex min speed
    assert "apex_min_speed_kph" in metrics
    assert metrics["apex_min_speed_kph"]["driver_a"] > 150.0  # Copse is high-speed ~240-290 km/h
    assert metrics["apex_min_speed_kph"]["driver_b"] > 150.0

    # Lowest gear
    assert "lowest_gear" in metrics
    assert 6 <= metrics["lowest_gear"]["driver_a"] <= 8
    assert 6 <= metrics["lowest_gear"]["driver_b"] <= 8

    # Full throttle pickup
    assert "full_throttle_pickup_m" in metrics
    assert isinstance(metrics["full_throttle_pickup_m"], (int, float))

    # Corner time delta (in seconds, non-zero total, reasonable threshold < 1.0s)
    assert "corner_time_delta_s" in metrics
    assert abs(metrics["corner_time_delta_s"]) < 1.0

    # 3. Verify Multi-Panel Chart Spec
    spec = chart["spec"]
    assert "data" in spec
    assert "layout" in spec
    # Expect traces for Speed (2), Delta (1), Throttle (2), Brake (2), Gear (2) = at least 9 traces
    assert len(spec["data"]) >= 9
    # Check delta trace starts at exactly 0.0s (first point)
    delta_trace = next(t for t in spec["data"] if "Delta" in t.get("name", ""))
    assert delta_trace["y"][0] == pytest.approx(0.0, abs=1e-4)

    # 4. Verify Mini-Map Figure Spec
    map_spec = minimap["spec"]
    assert "layout" in map_spec
    # Equal aspect ratio
    assert map_spec["layout"]["yaxis"]["scaleanchor"] == "x"
    assert map_spec["layout"]["yaxis"]["scaleratio"] == 1
    # Ticks hidden
    assert map_spec["layout"]["xaxis"]["showticklabels"] is False
    assert map_spec["layout"]["yaxis"]["showticklabels"] is False

    # 5. Verify Engineering Trace
    assert trace["data_domain"] == "telemetry"
    assert trace["telemetry_params"]["drivers"] == ["VER", "NOR"]
    assert trace["telemetry_params"]["turn_number"] == 9
    assert trace["interpolated_points"] > 350


def test_teammate_collision_styling():
    """Verifies that two drivers from the same team are distinguished with dashed line and contrast color."""
    style1, style2 = get_driver_trace_styles("#E80020", "#E80020")
    assert style1["dash"] == "solid"
    assert style2["dash"] == "dash"
    assert style1["color"] != style2["color"]

    # Different teams remain solid
    s1, s2 = get_driver_trace_styles("#3671C6", "#FF8000")
    assert s1["dash"] == "solid"
    assert s2["dash"] == "solid"
    assert s1["color"] == "#3671C6"
    assert s2["color"] == "#FF8000"


def test_dynamic_corner_parsing_across_non_marquee_and_learned_corners(tmp_path):
    """
    Verifies orchestrator parses arbitrary curated corners, turn numbers, uncached
    corner phrases, and runtime-learned aliases dynamically without hardcoded corner lists.
    """
    from backend.app.agent.orchestrator import RaceEngineerOrchestrator
    from backend.app.data.circuit_corners import CircuitCornerEngine, get_circuit_corner_engine

    orch = RaceEngineerOrchestrator()

    maggotts = orch._parse_corner_comparison_intent(
        "Compare Verstappen and Norris through Maggotts at 2024 Silverstone"
    )
    assert maggotts is not None
    assert maggotts["corner"] == "Maggotts"

    pouhon = orch._parse_corner_comparison_intent(
        "Compare Leclerc and Verstappen through Pouhon at 2024 Spa"
    )
    assert pouhon is not None
    assert pouhon["corner"] == "Pouhon"

    uncached = orch._parse_corner_comparison_intent(
        "Compare Verstappen and Norris through Phantom Apex at 2024 Suzuka"
    )
    assert uncached is not None
    assert uncached["corner"] == "Phantom Apex"

    # Also test standalone CircuitCornerEngine runtime learned alias resolution
    local_engine = CircuitCornerEngine(
        learned_aliases_file=tmp_path / "learned_aliases.json",
        cache_dir=tmp_path / "circuits",
    )
    local_engine.learn_alias("silverstone", "Wellington Chicane", turn_number=6)
    assert local_engine.find_corner_in_query(
        "Compare VER vs NOR through Wellington Chicane at Silverstone",
        circuit_query="silverstone",
    ) == "Wellington Chicane"
    assert get_circuit_corner_engine().find_corner_in_query("Turn 12 at Silverstone", "silverstone") == "Turn 12"


def test_dynamic_multiviewer_turn_distance_projection_without_static_distance():
    """
    Turn 12 at Silverstone is intentionally omitted from static corner_nicknames.json.
    Verify compare_corner_telemetry dynamically fetches MultiViewer coordinates and
    projects (x, y) onto driver GPS telemetry to locate apex_dist in meters.
    """
    res = compare_corner_telemetry(
        year=2024,
        grand_prix="Silverstone",
        corner="Turn 12",
        driver1="VER",
        driver2="NOR",
        session_type="Q",
    )
    assert res["success"] is True
    meta = res["metadata"]
    assert meta["corner"]["turn_number"] == 12
    assert meta["corner"]["distance_m"] > 3000.0
    assert len(res["chart"]["spec"]["data"]) >= 9


def test_auto_top_drivers_and_unmentioned_drivers_corner_query(monkeypatch, tmp_path):
    """
    Verifies driverless questions like 'who's faster in 2026 in turn 5 of suzuka' or
    'corner 5 of suzuka' route to TelemetryAgent with AUTO_P1/AUTO_P2, and OpenF1Client
    resolves top qualifying drivers dynamically without hardcoded driver lists.
    """
    from backend.app.agent.orchestrator import RaceEngineerOrchestrator
    from backend.app.data.circuit_corners import CircuitCornerEngine
    from backend.app.data.openf1_client import OpenF1Client

    orch = RaceEngineerOrchestrator()

    for q_text in (
        "who's faster in 2026 in turn 5 of suzuka",
        "who was fastest in corner 5 of suzuka in 2026?",
    ):
        intent = orch._parse_corner_comparison_intent(q_text)
        assert intent is not None
        assert intent["year"] == 2026
        assert intent["grand_prix"] == "Suzuka"
        assert intent["corner"] == "Turn 5"
        assert intent["driver1"] == "AUTO_P1"
        assert intent["driver2"] == "AUTO_P2"

    # Driver name beyond static 9-driver list (e.g. Antonelli vs Bearman)
    rookie_intent = orch._parse_corner_comparison_intent(
        "Compare Antonelli and Bearman through Turn 5 at 2026 Suzuka"
    )
    assert rookie_intent is not None
    assert rookie_intent["driver1"] == "ANT"
    assert rookie_intent["driver2"] == "BEA"
    assert rookie_intent["corner"] == "Turn 5"

    # Verify OpenF1Client resolves top-2 session drivers dynamically by fastest timed lap
    of1 = OpenF1Client(cache_dir=tmp_path, min_request_interval=0.0)
    monkeypatch.setattr(of1, "resolve_session", lambda **kw: {"session_key": 9901, "circuit_short_name": "Suzuka"})
    monkeypatch.setattr(
        of1,
        "get_drivers",
        lambda session_key: [
            {"driver_number": 12, "name_acronym": "ANT"},
            {"driver_number": 81, "name_acronym": "PIA"},
            {"driver_number": 87, "name_acronym": "BEA"},
        ],
    )
    monkeypatch.setattr(
        of1,
        "get_laps",
        lambda session_key: [
            {"driver_number": 87, "lap_duration": 89.2, "date_start": "2026-04-04T06:10:00Z"},
            {"driver_number": 12, "lap_duration": 88.1, "date_start": "2026-04-04T06:12:00Z"},
            {"driver_number": 81, "lap_duration": 88.4, "date_start": "2026-04-04T06:14:00Z"},
        ],
    )
    assert of1.resolve_top_session_drivers(2026, "Suzuka", "Qualifying", limit=2) == ["ANT", "PIA"]

    # Dynamic OpenF1 circuit discovery for unseen track (e.g. Madrid 2026)
    monkeypatch.setattr(
        "backend.app.data.openf1_client.get_openf1_client",
        lambda: type(
            "FakeClient",
            (),
            {
                "get_sessions": staticmethod(
                    lambda year=None: [
                        {"circuit_key": 999, "circuit_short_name": "Madrid", "country_name": "Spain", "location": "Madrid"}
                    ]
                )
            },
        )(),
    )
    engine = CircuitCornerEngine(
        learned_aliases_file=tmp_path / "learned_aliases.json",
        cache_dir=tmp_path / "circuits",
    )
    madrid_info = engine.get_circuit_info("Madrid", year=2026)
    assert madrid_info is not None
    assert madrid_info["key"] == 999
    assert madrid_info["slug"] == "madrid"
