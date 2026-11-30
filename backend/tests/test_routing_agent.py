"""
Verification suite for Hybrid Intent & Constraint Routing Agent (`RoutingAgent`, Spec 003):
1. Public AgentCard & 401 auth guard on /a2a/route/route.
2. Greetings ("Hi", "Thanks", "What can you do?") return natural Race Engineer chat with 0 charts and 0 SQL.
3. Greeting + F1 question ("Hi, who won 2024 Monaco GP?") routes to direct_historical, not small talk.
4. Non-F1 off-topic prompts (deterministic & LLM-classified) politely redirect to general web chatbots with 0 charts/SQL.
5. Constraint-based routing selects cache, DuckDB (1950–2024), OpenF1 (2023+), Retrieval+Verification gaps (<2023 telemetry & 2025+), or clarify.
"""

from __future__ import annotations

import json
from starlette.testclient import TestClient
import pytest

from backend.app.main import app
from backend.app.a2a.agents.routing_agent import get_routing_agent
from backend.app.cache import get_query_cache, normalize_query_key
from backend.app.llm.failover_client import LLMResult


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


def test_routing_agent_card_and_auth_guard(client, auth_header):
    """Discovery AgentCard is public; POST /a2a/route/route requires Bearer JWT."""
    r_card = client.get("/a2a/route/.well-known/agent-card.json")
    assert r_card.status_code == 200
    assert r_card.json()["name"] == "routing_agent"

    r_unauth = client.post("/a2a/route/route", json={"query": "Hi"})
    assert r_unauth.status_code == 401

    r_auth = client.post("/a2a/route/route", json={"query": "Hi"}, headers=auth_header)
    assert r_auth.status_code == 200
    assert r_auth.json()["route"] == "greeting"


@pytest.mark.parametrize("greeting", ["Hi", "Hello PitWall", "Hey!", "Thanks", "What can you do?"])
def test_chat_stream_greeting_emits_no_chart_and_no_sql(client, auth_header, greeting, monkeypatch):
    """Greetings produce natural conversational replies with ZERO DuckDB queries and ZERO charts."""
    from backend.app.data.historical_service import get_historical_service

    def forbid_db(*args, **kwargs):
        raise AssertionError("DuckDB historical query must NOT run on greetings!")

    monkeypatch.setattr(get_historical_service(), "execute_query", forbid_db)

    res = client.post(
        "/api/chat/stream",
        json={"message": greeting},
        headers=auth_header,
    )
    assert res.status_code == 200
    events = parse_sse_events(res.text)
    event_types = [e[0] for e in events]

    assert "chart" not in event_types
    assert "error" not in event_types
    assert "done" in event_types
    trace = next(e[1] for e in events if e[0] == "trace")
    assert trace["data_domain"] == "conversation"
    assert any(h["agent_name"] == "RoutingAgent" for h in trace.get("a2a_hops", []))

    text_out = "".join(e[1].get("delta", "") for e in events if e[0] == "text")
    assert len(text_out.strip()) > 10
    assert "Abu Dhabi" not in text_out


def test_greeting_plus_f1_question_routes_to_historical():
    """'Hi, who won the 2024 Monaco GP?' must not stop at greeting; routes to direct_historical."""
    decision = get_routing_agent().classify_and_route("Hi, who won the 2024 Monaco Grand Prix?")
    assert decision.route == "direct_historical"
    assert decision.is_f1_related is True
    assert decision.constraints.year == 2024
    assert decision.constraints.grand_prix == "Monte Carlo"


@pytest.mark.parametrize(
    "prompt",
    [
        "Give me a pasta recipe",
        "Write a Python binary search function",
        "Who won the 2022 FIFA World Cup?",
    ],
)
def test_chat_stream_off_topic_declines_cleanly(client, auth_header, prompt, monkeypatch):
    """Non-F1 questions decline politely pointing to general web chatbots with ZERO charts/SQL."""
    from backend.app.data.historical_service import get_historical_service

    monkeypatch.setattr(
        get_historical_service(),
        "execute_query",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("DB must not run for off-topic queries")),
    )

    res = client.post("/api/chat/stream", json={"message": prompt}, headers=auth_header)
    assert res.status_code == 200
    events = parse_sse_events(res.text)
    event_types = [e[0] for e in events]

    assert "chart" not in event_types
    assert "done" in event_types
    trace = next(e[1] for e in events if e[0] == "trace")
    assert trace["data_domain"] == "off_topic"

    text_out = "".join(e[1].get("delta", "") for e in events if e[0] == "text").lower()
    assert "formula 1" in text_out or "f1" in text_out
    assert "chatbot" in text_out


def test_routing_agent_hybrid_llm_classifies_subtle_off_topic(monkeypatch):
    """Tier-2 structured LLM classifier handles nuanced non-F1 prompts missing static keywords."""
    monkeypatch.setattr(
        "backend.app.a2a.agents.routing_agent.generate_with_failover",
        lambda *a, **k: LLMResult(
            text=json.dumps({
                "classification": "off_topic",
                "is_f1_related": False,
                "reason": "Astronomy question outside Formula 1.",
                "reply": "We only cover Formula 1 here on the PitWall! Please ask a general web chatbot about Saturn's rings.",
            }),
            provider="gemini",
        ),
    )
    decision = get_routing_agent().classify_and_route("Tell me about Saturn's rings and moons")
    assert decision.route == "off_topic"
    assert decision.classifier_tier == "llm"
    assert decision.is_f1_related is False
    assert "Saturn" in (decision.conversational_reply or "")


def test_routing_agent_selects_cache_direct_and_gap_routes():
    """Verify constraint-aware redirection across cache, DuckDB, OpenF1, and Retrieval->Verification gaps."""
    router = get_routing_agent()

    # Direct DuckDB (1950–2024)
    d_hist = router.classify_and_route("Who won the 2021 Brazilian Grand Prix?")
    assert d_hist.route == "direct_historical"
    assert d_hist.constraints.year == 2021

    # Direct OpenF1 (2023+)
    d_corner = router.classify_and_route("Compare Verstappen and Norris through 130R at 2024 Suzuka")
    assert d_corner.route == "direct_telemetry"
    assert d_corner.telemetry_mode == "corner"
    assert d_corner.constraints.corner == "130R"

    d_lap = router.classify_and_route("Overlay Russell vs Verstappen full lap at 2024 Canadian GP")
    assert d_lap.route == "direct_telemetry"
    assert d_lap.telemetry_mode == "full_lap"

    d_stint = router.classify_and_route("Compare Leclerc vs Piastri tyre degradation at 2024 Monza")
    assert d_stint.route == "direct_telemetry"
    assert d_stint.telemetry_mode == "tyre_stints"

    # Pre-2023 telemetry & post-2024 historical gap -> Agent Gap Pipeline
    d_2015 = router.classify_and_route("Compare Hamilton and Rosberg telemetry at 2015 Monza Parabolica")
    assert d_2015.route == "agent_gap_pipeline"
    assert d_2015.telemetry_mode == "corner"

    d_2026 = router.classify_and_route("Who won the 2026 Australian Grand Prix?")
    assert d_2026.route == "agent_gap_pipeline"
    assert d_2026.telemetry_mode is None

    # Standalone Cache Hit
    ck = normalize_query_key("Who won the 2023 Bahrain Grand Prix?", has_prior_turns=False)
    assert ck is not None
    get_query_cache().set(ck, {"trace": {}, "charts": [], "text": "Max Verstappen won."})
    d_cache = router.classify_and_route("Who won the 2023 Bahrain Grand Prix?", has_prior_turns=False)
    assert d_cache.route == "cache"
    assert d_cache.classifier_tier == "cache"
    get_query_cache().clear()
