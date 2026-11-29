"""
Integration Tests for OpenF1 Telemetry Provider & Disk Caching.
Validates:
- Session resolution across multiple circuits (Silverstone 2024, Spa 2024)
- Channel normalization & timestamp alignment (pd.merge_asof)
- 1-meter spatial interpolation and corner slicing across multiple circuits:
  1. 2024 British GP Qualifying (VER vs NOR through Copse / Turn 9)
  2. 2024 Belgian GP Qualifying (VER vs LEC through Eau Rouge / Turn 2)
- Zero authentication requirement (public OpenF1 REST API)
- Persistent disk caching performance (< 500ms for cached sessions)
- Pre-2023 telemetry era boundary error handling (FR-013)
"""

import time
import pytest
from backend.app.data.openf1_client import get_openf1_client
from backend.app.agent.tools.corner_compare import compare_corner_telemetry
from backend.app.agent.tools.telemetry import load_driver_lap


def test_openf1_session_resolution():
    """Verifies that OpenF1 resolves Grand Prix names and session types correctly."""
    client = get_openf1_client()

    # 1. Silverstone 2024 Qualifying
    session_uk = client.resolve_session(2024, "Silverstone", "Q")
    assert session_uk is not None
    assert session_uk["session_key"] == 9554
    assert "Silverstone" in session_uk.get("circuit_short_name", "")

    # 2. Spa 2024 Qualifying
    session_spa = client.resolve_session(2024, "Spa", "Q")
    assert session_spa is not None
    assert session_spa["session_key"] == 9570
    assert "Spa" in session_spa.get("circuit_short_name", "")


def test_openf1_driver_lap_and_channel_alignment():
    """Verifies OpenF1 lap loading, merge_asof timestamp alignment, and distance integration."""
    client = get_openf1_client()
    res = client.load_openf1_driver_lap(2024, "Silverstone", "VER", "Q")

    df = res["telemetry"]
    meta = res["metadata"]

    # Metadata check
    assert meta["driver_code"] == "VER"
    assert meta["driver_number"] == 1
    assert meta["lap_number"] == 23
    assert meta["lap_time"] == pytest.approx(86.203, abs=0.01)
    assert meta["team"] == "Red Bull Racing"
    assert meta["team_color"] == "#3671C6"

    # Channels presence check
    expected_cols = ["Distance", "Speed", "Throttle", "Brake", "nGear", "RPM", "DRS", "X", "Y", "Z", "Time"]
    for col in expected_cols:
        assert col in df.columns

    # Brake numeric normalization (0.0 or 100.0)
    assert set(df["Brake"].unique()).issubset({0.0, 100.0})

    # Distance monotonic integration scaled to circuit length (~5891m)
    assert df["Distance"].iloc[0] == 0.0
    assert df["Distance"].iloc[-1] == pytest.approx(5891.0, abs=10.0)
    assert (df["Distance"].diff().dropna() >= 0).all()

    # Time in seconds
    assert df["Time"].iloc[0] == 0.0
    assert df["Time"].iloc[-1] > 80.0


def test_openf1_corner_comparison_copse_silverstone():
    """
    Verifies full corner telemetry comparison between VER and NOR through Copse
    at 2024 British GP Qualifying using live/cached OpenF1 data.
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

    # Verify drivers & corner
    assert metadata["driver_a"]["driver_code"] == "VER"
    assert metadata["driver_b"]["driver_code"] == "NOR"
    assert metadata["corner"]["nickname"] == "Copse"

    # Verify 5 computed metrics
    assert "braking_point_delta_m" in metrics
    assert "apex_min_speed_kph" in metrics
    assert metrics["apex_min_speed_kph"]["driver_a"] > 200.0  # Copse high speed
    assert metrics["apex_min_speed_kph"]["driver_b"] > 200.0
    assert "lowest_gear" in metrics
    assert 6 <= metrics["lowest_gear"]["driver_a"] <= 8
    assert "full_throttle_pickup_m" in metrics
    assert "corner_time_delta_s" in metrics

    # Verify synchronized chart spec
    assert "data" in chart["spec"]
    assert "layout" in chart["spec"]
    assert len(chart["spec"]["data"]) >= 9

    # Verify minimap
    assert minimap["spec"]["layout"]["yaxis"]["scaleanchor"] == "x"


def test_openf1_second_circuit_spa_eau_rouge():
    """
    Verifies OpenF1 dynamic telemetry loading for a second circuit:
    2024 Belgian GP Qualifying at Spa-Francorchamps (VER vs LEC through Eau Rouge / Turn 2).
    """
    res = compare_corner_telemetry(
        year=2024,
        grand_prix="Spa",
        corner="Eau Rouge",
        driver1="VER",
        driver2="LEC",
        session_type="Q",
    )

    assert res["success"] is True
    metrics = res["metrics"]
    metadata = res["metadata"]

    assert metadata["driver_a"]["driver_code"] == "VER"
    assert metadata["driver_b"]["driver_code"] == "LEC"
    assert metadata["corner"]["nickname"] == "Eau Rouge"
    assert metadata["corner"]["turn_number"] == 2

    # Eau Rouge is iconic high speed uphill sweep: apex speed > 220 km/h in top gear
    assert metrics["apex_min_speed_kph"]["driver_a"] > 200.0
    assert metrics["apex_min_speed_kph"]["driver_b"] > 200.0
    assert metrics["lowest_gear"]["driver_a"] >= 6
    assert metrics["lowest_gear"]["driver_b"] >= 6
    assert isinstance(metrics["corner_time_delta_s"], (int, float))


def test_openf1_disk_caching_instant_response():
    """Verifies that repeat calls load from disk cache in < 500ms."""
    t0 = time.perf_counter()
    res = load_driver_lap(2024, "Silverstone", "VER", "Q")
    elapsed_ms = (time.perf_counter() - t0) * 1000

    assert res is not None
    assert elapsed_ms < 500.0  # Disk cache is sub-second


def test_pre_2023_telemetry_era_boundary():
    """Verifies that requesting pre-2023 telemetry without cache raises clear era boundary explanation."""
    with pytest.raises(ValueError) as excinfo:
        load_driver_lap(1998, "Monza", "MSC", "Q")

    msg = str(excinfo.value)
    assert "2023" in msg
    assert "OpenF1" in msg
    assert "Historical Analytics" in msg


def test_openf1_401_live_session_fails_fast_with_clear_message(tmp_path, monkeypatch):
    """
    OpenF1 returns HTTP 401 during live F1 sessions; verify we fail fast without
    retrying 4 times and preserve OpenF1's detail cleanly.
    """
    import httpx
    from backend.app.data.openf1_client import OpenF1Client

    calls = {"count": 0}

    def fake_get(self, url, params=None, **kwargs):
        calls["count"] += 1
        return httpx.Response(
            status_code=401,
            request=httpx.Request("GET", url),
            json={
                "detail": "Live F1 session in progress. Global API access is restricted to authenticated users until the session ends."
            },
        )

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    client = OpenF1Client(cache_dir=tmp_path, min_request_interval=0.0)

    with pytest.raises(RuntimeError) as excinfo:
        client.get("sessions", {"year": 2024}, max_retries=3)

    assert calls["count"] == 1
    msg = str(excinfo.value)
    assert "OpenF1 upstream API rejected unauthenticated request (HTTP 401)" in msg
    assert "Live F1 session in progress" in msg


def test_openf1_seeded_cache_fallback_when_runtime_cache_empty(tmp_path, monkeypatch):
    """
    When runtime CACHE_DIR is empty (e.g., cold Vercel container), OpenF1Client still
    serves bundled seed files from OPENF1_CACHE_DIR without calling the network.
    """
    import httpx
    from backend.app.config import settings
    from backend.app.data.openf1_client import OpenF1Client

    seed_dir = tmp_path / "seed_openf1"
    runtime_dir = tmp_path / "runtime_openf1"
    seed_dir.mkdir()
    runtime_dir.mkdir()
    (seed_dir / "sessions_year=2024.json").write_text('[{"session_key": 9586, "circuit_short_name": "Monza"}]', encoding="utf-8")

    def fail_network(self, url, params=None, **kwargs):
        raise AssertionError("Network should not be called when bundled seed cache hits")

    monkeypatch.setattr(httpx.Client, "get", fail_network)
    monkeypatch.delenv("CACHE_DIR", raising=False)
    monkeypatch.setattr(settings, "OPENF1_CACHE_DIR", seed_dir)
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path))

    client = OpenF1Client(cache_dir=None, min_request_interval=0.0)
    assert client.cache_dir == tmp_path / "openf1_cache"
    sessions = client.get_sessions(year=2024)
    assert len(sessions) == 1
    assert sessions[0]["session_key"] == 9586


def test_openf1_null_drs_channel_2026_handled_safely(tmp_path, monkeypatch):
    """
    2026 F1 cars removed DRS, so OpenF1 car_data returns drs=None on every sample.
    Verify channel normalization coerces null channels to 0 without raising TypeError.
    """
    from backend.app.data.openf1_client import OpenF1Client

    client = OpenF1Client(cache_dir=tmp_path, min_request_interval=0.0)
    monkeypatch.setattr(
        client,
        "resolve_session",
        lambda year, grand_prix, session_type="Q": {"session_key": 9999, "circuit_short_name": "Monza"},
    )
    monkeypatch.setattr(
        client,
        "get_drivers",
        lambda session_key: [{"driver_number": 1, "name_acronym": "VER", "team_name": "Red Bull Racing", "team_colour": "3671C6"}],
    )
    monkeypatch.setattr(
        client,
        "get_laps",
        lambda session_key, driver_number=None: [{"lap_number": 12, "lap_duration": 79.5, "date_start": "2026-09-05T14:30:00+00:00"}],
    )
    monkeypatch.setattr(
        client,
        "get_car_data",
        lambda session_key, driver_number, date_start, date_end: [
            {"date": "2026-09-05T14:30:00.000+00:00", "speed": 310, "throttle": 100, "brake": 0, "n_gear": 8, "rpm": 11500, "drs": None},
            {"date": "2026-09-05T14:30:00.500+00:00", "speed": 318, "throttle": 100, "brake": None, "n_gear": 8, "rpm": None, "drs": None},
        ],
    )
    monkeypatch.setattr(client, "get_location", lambda *args, **kwargs: [])
    monkeypatch.setattr(client, "get_stints", lambda *args, **kwargs: [])

    res = client.load_openf1_driver_lap(2026, "Italy", "VER", "Q")
    df = res["telemetry"]
    assert (df["DRS"] == 0).all()
    assert df["nGear"].tolist() == [8, 8]
    assert df["Speed"].tolist() == [310.0, 318.0]
