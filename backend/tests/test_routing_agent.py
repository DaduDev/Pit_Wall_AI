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


def test_multiturn_historical_followup_and_conversational_reply(client, auth_header, monkeypatch):
    """
    Verify real multi-turn conversation continuity:
    Turn 1: 'Hamilton's performance for 2023' -> DuckDB query + saves entities & last_query.
    Turn 2: 'Then what about 2021' -> inherits Hamilton context, queries 2021 DuckDB (NOT clarify).
    Turn 3: 'Explain that concisely' -> routes to conversational_followup with session context.
    """
    from backend.app.llm.failover_client import LLMResult

    monkeypatch.setattr(
        "backend.app.data.historical_service.generate_with_failover",
        lambda *a, **k: LLMResult(text="", provider="gemini"),
    )

    async def fake_stream(prompt, **kwargs):
        if "Conversation History:" in prompt:
            yield "Copy that, comparing against the earlier turn: "
        yield "Confirmed on timing data."

    monkeypatch.setattr("backend.app.agent.orchestrator.stream_with_failover", fake_stream)

    r1 = client.post(
        "/api/chat/stream",
        json={"message": "Hamilton's performance for 2023"},
        headers=auth_header,
    )
    assert r1.status_code == 200
    ev1 = parse_sse_events(r1.text)
    session_ev = next(e[1] for e in ev1 if e[0] == "session")
    sid = session_ev["session_id"]
    assert any(e[0] == "chart" for e in ev1)

    r2 = client.post(
        "/api/chat/stream",
        json={"message": "Then what about 2021", "session_id": sid},
        headers=auth_header,
    )
    assert r2.status_code == 200
    ev2 = parse_sse_events(r2.text)
    trace2 = next(e[1] for e in ev2 if e[0] == "trace")
    assert trace2["data_domain"] == "historical"
    assert "2021" in (trace2.get("query") or "")
    assert "HAM" in (trace2.get("query") or "") or "hamilton" in (trace2.get("query") or "").lower()
    assert any(e[0] == "chart" for e in ev2)
    text2 = "".join(e[1].get("delta", "") for e in ev2 if e[0] == "text")
    assert "specify" not in text2.lower()
    assert "comparing against the earlier turn" in text2.lower()

    r3 = client.post(
        "/api/chat/stream",
        json={"message": "Explain that concisely", "session_id": sid},
        headers=auth_header,
    )
    assert r3.status_code == 200
    ev3 = parse_sse_events(r3.text)
    assert "chart" not in [e[0] for e in ev3]
    trace3 = next(e[1] for e in ev3 if e[0] == "trace")
    assert trace3["data_domain"] == "conversation"
    text3 = "".join(e[1].get("delta", "") for e in ev3 if e[0] == "text")
    assert "specify" not in text3.lower()
    assert len(text3.strip()) > 10


def test_openf1_2026_race_winner_and_no_future_hallucination(client, auth_header, tmp_path, monkeypatch):
    """
    Verify 2025/2026 race winner queries (e.g. 'Who won in Qatar 2026') pull real OpenF1
    classification rows even when LLM web search hits 429, and offline fallbacks never claim
    a past 2025/2026 race 'hasn't happened yet'.
    """
    from backend.app.a2a.agents.research_agent import ResearchAgent
    from backend.app.data.openf1_client import OpenF1Client

    fake_of1 = OpenF1Client(cache_dir=tmp_path / "of1")
    monkeypatch.setattr(
        fake_of1,
        "get_sessions",
        lambda **k: [
            {
                "session_key": 11428,
                "session_name": "Race",
                "session_type": "Race",
                "circuit_short_name": "Lusail",
                "country_name": "Qatar",
                "date_start": "2026-11-29T16:00:00+00:00",
                "date_end": "2026-11-29T18:00:00+00:00",
                "year": 2026,
                "is_cancelled": False,
            }
        ],
    )
    monkeypatch.setattr(
        fake_of1,
        "get_session_result",
        lambda sk: [
            {"position": 1, "driver_number": 12, "points": 25.0, "number_of_laps": 57, "duration": 5038.209, "gap_to_leader": 0},
            {"position": 2, "driver_number": 63, "points": 18.0, "number_of_laps": 57, "duration": 5069.685, "gap_to_leader": 31.476},
        ],
    )
    monkeypatch.setattr(
        fake_of1,
        "get_drivers",
        lambda sk: [
            {"driver_number": 12, "first_name": "Kimi", "last_name": "Antonelli", "name_acronym": "ANT", "team_name": "Mercedes"},
            {"driver_number": 63, "first_name": "George", "last_name": "Russell", "name_acronym": "RUS", "team_name": "Mercedes"},
        ],
    )
    monkeypatch.setattr("backend.app.data.openf1_client.get_openf1_client", lambda: fake_of1)
    monkeypatch.setattr(
        "backend.app.a2a.agents.verification_agent.generate_with_failover",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("429 quota")),
    )

    async def fake_stream(prompt, fallback_text="", **kwargs):
        yield fallback_text

    monkeypatch.setattr("backend.app.agent.orchestrator.stream_with_failover", fake_stream)

    r = client.post(
        "/api/chat/stream",
        json={"message": "Who won in Qatar 2026"},
        headers=auth_header,
    )
    assert r.status_code == 200
    events = parse_sse_events(r.text)
    chart = next(e[1] for e in events if e[0] == "chart")
    card = chart.get("web_intelligence_card") or {}
    assert card.get("grounded") is True
    assert "Kimi Antonelli" in (card.get("summary") or "")
    text_out = "".join(e[1].get("delta", "") for e in events if e[0] == "text")
    assert "Kimi Antonelli" in text_out
    assert "hasn't happened" not in text_out.lower()

    # Also test offline ResearchAgent guardrail when an ungrounded fallback emits a stale cutoff claim
    ra = ResearchAgent(cache_dir=tmp_path / "rcache")
    monkeypatch.setattr(
        "backend.app.a2a.agents.research_agent.generate_with_failover",
        lambda *a, **k: LLMResult(
            text="The 2026 Qatar Grand Prix hasn't happened yet so I cannot say who won.",
            provider="groq_fallback",
            grounded=False,
        ),
    )
    guarded = ra.research_topic("Who won the 2026 Qatar Grand Prix?")
    assert "hasn't happened" not in guarded["summary"].lower()
    assert "rate-limited" in guarded["summary"].lower()
