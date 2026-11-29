"""
Verification suite for Constitution v2.0.0 architecture:
1. Direct Historical DuckDB & OpenF1 Telemetry REST APIs (401 auth guard, direct SQL + viz, direct telemetry + viz, 422 pre-2023 check).
2. VerificationAgent cross-checking & zero-fabrication guarantee (LLM JSON + deterministic DuckDB fallback).
3. Orchestrator 3-agent gap pipeline (RetrievalAgent -> VerificationAgent -> PresentationAgent) for pre-2023 telemetry & 2025/2026 misses.
4. Universal Visualization Agent custom format adherence (bar, horizontal_bar, line, scatter, pie, radar, table, kpi) on #0B0F17 HUD.
"""

from __future__ import annotations

import json
from starlette.testclient import TestClient
import pytest

from backend.app.main import app
from backend.app.a2a.artifact_store import get_artifact_store
from backend.app.a2a.agents.presentation_agent import get_presentation_agent
from backend.app.a2a.agents.verification_agent import get_verification_agent
from backend.app.charts.plotly_theme import HUD_BG_COLOR


def parse_sse_events(raw_text: str):
    """Parse SSE frames into (event_type, parsed_json) pairs."""
    events = []
    for frame in raw_text.split("\n\n"):
        if not frame.strip():
            continue
        event_type = None
        data = None
        for line in frame.strip().split("\n"):
            if line.startswith("event: "):
                event_type = line[7:].strip()
            elif line.startswith("data: "):
                try:
                    data = json.loads(line[6:].strip())
                except Exception:
                    data = line[6:].strip()
        if event_type:
            events.append((event_type, data))
    return events


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# 1. Direct Historical & Telemetry REST Endpoints
# ---------------------------------------------------------------------------

def test_direct_data_endpoints_require_auth(client):
    """Direct REST endpoints MUST require Supabase Bearer auth (401 without token)."""
    r1 = client.post("/api/historical/query", json={"question": "Who won the 2021 Brazilian Grand Prix?"})
    r2 = client.post(
        "/api/telemetry/compare-corners",
        json={"year": 2024, "grand_prix": "Suzuka", "corner": "130R", "driver_1": "VER", "driver_2": "NOR"},
    )
    assert r1.status_code == 401
    assert r2.status_code == 401


def test_direct_historical_query_and_custom_format(client, auth_header):
    """POST /api/historical/query executes DuckDB directly and renders requested chart format."""
    res = client.post(
        "/api/historical/query",
        json={
            "sql": (
                "SELECT driver_name, points FROM v_driver_standings "
                "WHERE year = 2023 AND round = (SELECT max(round) FROM v_driver_standings WHERE year = 2023) "
                "ORDER BY position ASC LIMIT 5"
            ),
            "chart_title": "2023 Top 5 Standings",
            "chart_format": "pie",
        },
        headers=auth_header,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["success"] is True
    assert body["row_count"] == 5
    chart = body["chart"]
    assert chart["viz_type"] == "plotly_figure"
    fig = chart["figure"]
    assert fig["layout"]["paper_bgcolor"] == HUD_BG_COLOR
    assert fig["data"][0]["type"] == "pie"


def test_direct_corner_telemetry_and_pre2023_rejection(client, auth_header):
    """Direct OpenF1 endpoint serves 2024 Suzuka 130R directly and rejects <2023 with 422."""
    r_pre = client.post(
        "/api/telemetry/compare-corners",
        json={"year": 2018, "grand_prix": "Suzuka", "corner": "Turn 5", "driver_1": "HAM", "driver_2": "VET"},
        headers=auth_header,
    )
    assert r_pre.status_code == 422

    r_ok = client.post(
        "/api/telemetry/compare-corners",
        json={
            "year": 2024,
            "grand_prix": "Suzuka",
            "corner": "130R",
            "driver_1": "VER",
            "driver_2": "NOR",
            "session_type": "Qualifying",
        },
        headers=auth_header,
    )
    assert r_ok.status_code == 200, r_ok.text
    payload = r_ok.json()
    assert payload["success"] is True
    assert payload["chart"]["viz_type"] == "plotly_figure"
    assert len(payload["chart"]["figure"]["data"]) > 0


# ---------------------------------------------------------------------------
# 2. VerificationAgent Fact-Checking & Fallback Tests
# ---------------------------------------------------------------------------

def test_verification_agent_stores_verified_rows_without_fabrication(monkeypatch):
    """VerificationAgent structures only evidence-backed numbers and stores verified_research artifacts."""
    from backend.app.llm.failover_client import LLMResult

    def fake_generate(*args, **kwargs):
        return LLMResult(
            text=json.dumps({
                "verified": True,
                "confidence": 0.91,
                "chart_title": "2017 Brazil Fastest Lap Speeds",
                "verified_summary": "Max Verstappen set the 2017 Brazilian GP fastest lap at 1:11.044 (218.349 km/h).",
                "verified_facts": ["Max Verstappen recorded 218.349 km/h average fastest lap speed."],
                "structured_rows": [
                    {"driver_name": "Max Verstappen", "fastest_lap_kph": 218.349},
                    {"driver_name": "Lewis Hamilton", "fastest_lap_kph": 216.102},
                ],
                "caveat": "Per-corner ECU sensor traces begin in 2023 via OpenF1.",
            }),
            provider="gemini",
        )

    monkeypatch.setattr("backend.app.a2a.agents.verification_agent.generate_with_failover", fake_generate)

    agent = get_verification_agent()
    res = agent.verify_retrieved_data(
        user_query="Who was faster in 2017 Brazil corner 5?",
        retrieved_summary="Verstappen recorded the fastest race lap at 1:11.044.",
        findings=["Max Verstappen set fastest lap in lap 64."],
        sources=[{"title": "FIA Timing", "url": "https://www.formula1.com"}],
        duckdb_rows=[{"driver_name": "Max Verstappen", "fastest_lap_kph": 218.349}],
        grounded=True,
        year=2017,
        grand_prix="Brazil",
        corner="Turn 5",
        drivers=["VER", "HAM"],
    )
    assert res["success"] is True
    assert res["domain"] == "verified_research"
    assert res["confidence"] == 0.91
    assert len(res["structured_rows"]) == 2

    rec = get_artifact_store().get(res["dataset_id"])
    assert rec is not None
    assert rec["metadata"]["domain"] == "verified_research"


def test_verification_agent_rejects_ungrounded_llm_number_and_uses_duckdb(monkeypatch):
    """When ungrounded LLM fallback guesses an unverified number (e.g. 250), VerificationAgent keeps real DuckDB rows."""
    from backend.app.llm.failover_client import LLMResult

    def fake_ungrounded(*args, **kwargs):
        return LLMResult(
            text=json.dumps({
                "verified": True,
                "confidence": 0.65,
                "chart_title": "Compare Leclerc and Hamilton speed in corner 5 in 2017 in Brazil GP in line graph",
                "verified_summary": "Estimated speed comparison.",
                "verified_facts": [],
                "structured_rows": [
                    {"driver_name": "Lewis Hamilton", "metric_value": 250, "unit": "km/h"},
                ],
                "caveat": "",
            }),
            provider="groq_fallback",
        )

    monkeypatch.setattr("backend.app.a2a.agents.verification_agent.generate_with_failover", fake_ungrounded)
    agent = get_verification_agent()
    db_rows = [
        {"year": 2017, "grand_prix": "Brazilian Grand Prix", "position": 5, "driver_name": "Max Verstappen", "driver_code": "VER", "fastest_lap_kph": 218.349},
        {"year": 2017, "grand_prix": "Brazilian Grand Prix", "position": 4, "driver_name": "Lewis Hamilton", "driver_code": "HAM", "fastest_lap_kph": 215.914},
    ]
    res = agent.verify_retrieved_data(
        user_query="Compare Leclerc and Hamilton speed in corner 5 in 2017 in Brazil GP in line graph",
        retrieved_summary="Historical fastest lap context retrieved.",
        duckdb_rows=db_rows,
        provider="groq_fallback",
        grounded=False,
        year=2017,
        grand_prix="Brazil",
        corner="Turn 5",
        drivers=["LEC", "HAM"],
    )
    assert len(res["structured_rows"]) == 2
    assert all(r.get("fastest_lap_kph") in (218.349, 215.914) for r in res["structured_rows"])
    assert any("LEC" in f for f in res["verified_facts"])
    assert "line graph" not in res["chart_title"].lower()

    # Plotting as a line chart MUST put Drivers on X and Speed (km/h) on Y, never constant Year=2017 vs Position!
    viz = get_presentation_agent().render_visualization(
        dataset_id=res["dataset_id"],
        user_query="Compare Leclerc and Hamilton speed in corner 5 in 2017 in Brazil GP in line graph",
        domain="verified_research",
    )
    fig = viz["figure"]
    assert fig["data"][0]["type"] == "scatter"
    assert fig["data"][0]["x"] == ["Max Verstappen", "Lewis Hamilton"]
    assert fig["data"][0]["y"] == [218.349, 215.914]
    assert fig["layout"]["xaxis"]["title"]["text"] == "Driver"
    assert "km/h" in fig["layout"]["yaxis"]["title"]["text"]
    assert "line graph" not in viz["title"].lower()


# ---------------------------------------------------------------------------
# 3. Orchestrator Pre-2023 Gap Flow (Retrieval -> Verification -> Visualization)
# ---------------------------------------------------------------------------

def test_orchestrator_2015_telemetry_uses_retrieval_verification_viz(client, auth_header):
    """Pre-2023 telemetry (e.g. 2015 Monza) triggers RetrievalAgent -> VerificationAgent -> PresentationAgent."""
    res = client.post(
        "/api/chat/stream",
        json={"message": "Compare Hamilton and Rosberg vs Vettel telemetry at 2015 Monza Parabolica"},
        headers=auth_header,
    )
    assert res.status_code == 200
    events = parse_sse_events(res.text)
    event_types = [e[0] for e in events]
    assert "trace" in event_types
    assert "chart" in event_types
    assert "done" in event_types

    trace = next(e[1] for e in events if e[0] == "trace")
    assert trace["data_domain"] == "verified_research"
    hop_agents = [h["agent_name"] for h in trace.get("a2a_hops", [])]
    assert "RetrievalAgent" in hop_agents
    assert "VerificationAgent" in hop_agents
    assert "PresentationAgent" in hop_agents

    chart = next(e[1] for e in events if e[0] == "chart")
    assert chart.get("web_intelligence_card") is not None
    assert chart.get("figure") and len(chart["figure"].get("data", [])) > 0

    text_out = "".join(e[1].get("delta", "") for e in events if e[0] == "text")
    assert "⚠️" not in text_out
    assert "Telemetry Era Boundary Notice" not in text_out
    assert "Retrieval & Verification Agents" not in text_out

    from backend.app.data.circuit_corners import get_circuit_corner_engine
    assert (
        get_circuit_corner_engine().find_corner_in_query(
            "Who was faster between Senna and Schumacher in 1993 at Spa",
            circuit_query="spa",
        )
        is None
    )


# ---------------------------------------------------------------------------
# 4. Universal Visualization Agent Formats Across Domains
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "fmt,expected_viz,expected_trace_type",
    [
        ("bar", "plotly_figure", "bar"),
        ("horizontal_bar", "plotly_figure", "bar"),
        ("line", "plotly_figure", "scatter"),
        ("scatter", "plotly_figure", "scatter"),
        ("pie", "plotly_figure", "pie"),
        ("radar", "plotly_figure", "scatterpolar"),
        ("table", "data_table", None),
        ("kpi", "kpi_card", None),
    ],
)
def test_presentation_agent_renders_all_requested_formats(fmt, expected_viz, expected_trace_type):
    """PresentationAgent honors all user-requested formats while enforcing dark #0B0F17 HUD."""
    store = get_artifact_store()
    rows = [
        {"driver_name": "Max Verstappen", "points": 575, "wins": 19},
        {"driver_name": "Sergio Perez", "points": 285, "wins": 2},
        {"driver_name": "Lewis Hamilton", "points": 234, "wins": 0},
    ]
    ds_id = store.put(
        data=rows,
        metadata={"domain": "historical_sql", "columns": ["driver_name", "points", "wins"], "sql": "SELECT 1"},
    )
    pres = get_presentation_agent()
    viz = pres.render_visualization(
        dataset_id=ds_id,
        user_query=f"Show 2023 standings as a {fmt}",
        domain="historical_sql",
        display_preferences={"chart_format": fmt},
    )
    assert viz["viz_type"] == expected_viz
    if expected_trace_type:
        fig = viz["figure"]
        assert fig["layout"]["paper_bgcolor"] == HUD_BG_COLOR
        assert fig["data"][0]["type"] == expected_trace_type


def test_presentation_agent_custom_format_on_telemetry_domain():
    """Telemetry domain honors custom requested formats (e.g., radar/table) using real metrics."""
    store = get_artifact_store()
    ds_id = store.put(
        data={
            "metrics": {
                "VER": {"min_speed_kph": 265.2, "throttle_pct": 94.0, "max_speed_kph": 304.1},
                "NOR": {"min_speed_kph": 261.8, "throttle_pct": 91.5, "max_speed_kph": 301.4},
            },
            "metadata": {"year": 2024, "grand_prix": "Suzuka", "corner": "130R"},
        },
        metadata={"domain": "corner_telemetry", "year": 2024, "grand_prix": "Suzuka"},
    )
    pres = get_presentation_agent()

    radar_viz = pres.render_visualization(
        dataset_id=ds_id,
        user_query="Show VER vs NOR telemetry as a radar chart",
        domain="corner_telemetry",
    )
    assert radar_viz["viz_type"] == "plotly_figure"
    assert radar_viz["figure"]["data"][0]["type"] == "scatterpolar"
    assert radar_viz["figure"]["layout"]["paper_bgcolor"] == HUD_BG_COLOR

    table_viz = pres.render_visualization(
        dataset_id=ds_id,
        user_query="Show VER vs NOR telemetry as a table",
        domain="corner_telemetry",
    )
    assert table_viz["viz_type"] == "data_table"
    assert len(table_viz["data_table"]["rows"]) == 2
