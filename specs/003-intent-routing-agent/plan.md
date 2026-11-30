# Implementation Plan: Hybrid Intent & Routing Agent (`RoutingAgent`)

**Branch**: `003-intent-routing-agent` (integrated on `master`) | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)

## Summary

Introduce `RoutingAgent` (`backend/app/a2a/agents/routing_agent.py`) as the front-door Intent & Constraint Router behind `POST /api/chat/stream` and `/a2a/route`. Using a hybrid two-tier decision flow (instant deterministic checks + structured JSON LLM classifier fallback via `generate_with_failover`), `RoutingAgent` cleanly separates greetings, non-F1 off-topic questions, standalone cache hits, covered DuckDB (`1950–2024`) queries, covered OpenF1 (`2023+`) telemetry queries, gap-filling `RetrievalAgent -> VerificationAgent` queries, and under-constrained F1 clarifications before any SQL or chart pipeline runs.

## Technical Context

**Language/Version**: Python 3.12+ (FastAPI / Pydantic v2 / Google ADK + A2A)  
**Primary Dependencies**: `fastapi`, `pydantic`, `google-genai` / `generate_with_failover` cascade, `QueryResponseCache`, `CircuitCornerEngine`  
**Storage**: Read-only in-process `QueryResponseCache` + `DuckDBManager` driver/circuit metadata lookups (no new persistent DB tables)  
**Testing**: `pytest` (`backend/tests/test_routing_agent.py` + full `backend/tests/` regression)  
**Target Platform**: Linux server / Render / Vercel Serverless + Windows local dev  
**Performance Goals**: `< 5ms` overhead on deterministic fast-path routes (greetings, clear telemetry, explicit SQL templates, standalone cache hits); `< 1.5s` structured LLM classification only when genuinely nuanced/ambiguous  
**Constraints**: Zero fake SQL/charts on greetings or off-topic prompts; offline-safe deterministic fallback when cloud/local LLMs are unreachable  

## Constitution Check

- **Zero-Hallucination & Sourced Truth**: PASS — greetings/off-topic responses never emit fabricated lap times or charts; F1 data requests still route strictly through DuckDB, OpenF1+NumPy, or `RetrievalAgent -> VerificationAgent`.
- **Direct Data APIs vs Agent Separation**: PASS — `RoutingAgent` explicitly prevents accidental agent or DB invocations on non-F1/chat turns and selects direct DuckDB or direct OpenF1 whenever constraints are covered.
- **Universal Visualization Agent**: PASS — all F1 data routes (`direct_historical`, `direct_telemetry`, `agent_gap_pipeline`) still render through `PresentationAgent`; non-data conversational routes (`greeting`, `off_topic`, `clarify`) skip charts cleanly as required.
- **Clean User HUD & Auth**: PASS — `/a2a/route/route` enforces `Depends(get_current_user)` and internal `RoutingAgent` hops remain inside the SSE `trace` frame.

## Project Structure

### Documentation (this feature)

```text
specs/003-intent-routing-agent/
├── spec.md              # Feature specification & acceptance scenarios
├── plan.md              # Architecture & hybrid classification plan
├── data-model.md        # RouteDecision & RouteConstraints schemas
├── contracts/
│   └── routing-agent.md # POST /a2a/route/route API contract
└── tasks.md             # Implementation & verification checklist
```

### Source Code Modifications

```text
backend/app/
├── a2a/
│   ├── agents/
│   │   └── routing_agent.py     # NEW: Hybrid RoutingAgent + RouteDecision
│   ├── registry.py              # Mount /a2a/route/.well-known/agent-card.json & POST /a2a/route/route
│   └── client.py                # Add async A2AClient.route_query(...)
├── agent/
│   └── orchestrator.py          # Invoke RoutingAgent at stream entry before Routes 0–4
└── tests/
    └── test_routing_agent.py    # NEW: Greeting, off-topic, hybrid LLM fallback, & constraint routing tests
```

## Complexity Tracking

No constitution violations: `RoutingAgent` eliminates accidental DuckDB/chart execution on greetings and off-topic turns while unifying intent/constraint routing in one dedicated module rather than scattering ad-hoc guards inside `orchestrator.py`.
