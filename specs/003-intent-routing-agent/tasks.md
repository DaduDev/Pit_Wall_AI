# Tasks: Hybrid Intent & Routing Agent (`RoutingAgent`)

**Input**: Design documents from `/specs/003-intent-routing-agent/`

## Phase 1: Specification, Constitution & Agent Context Sync
- [X] T001 Create `specs/003-intent-routing-agent/` (`spec.md`, `plan.md`, `data-model.md`, `contracts/routing-agent.md`, `tasks.md`) and `.specify/feature.json`
- [X] T002 Sync `.specify/memory/constitution.md` (v2.1.0), `AGENTS.md`, `GEMINI.md`, and `README.md` with `RoutingAgent` role and greeting/off-topic/data-routing guarantees

## Phase 2: RoutingAgent & A2A Registration
- [X] T003 [US1][US2][US3] Implement `RoutingAgent` (`backend/app/a2a/agents/routing_agent.py`) with `RouteDecision`, `RouteConstraints`, hybrid deterministic + LLM classifier, cache check, and F1 vs non-F1 boundary detection
- [X] T004 Register `/a2a/route/.well-known/agent-card.json` and `POST /a2a/route/route` in `backend/app/a2a/registry.py` and add `A2AClient.route_query(...)` in `backend/app/a2a/client.py`

## Phase 3: Orchestrator Integration
- [X] T005 [US1] Wire `route == "greeting"` and `route == "off_topic"` and `route == "clarify"` handling in `backend/app/agent/orchestrator.py` (text-only response, zero charts/DB/retrieval)
- [X] T006 [US3] Connect `RoutingAgent` constraints cleanly to `direct_historical`, `direct_telemetry`, `agent_gap_pipeline`, and standalone `cache` routes in `backend/app/agent/orchestrator.py`

## Phase 4: Verification & Build
- [X] T007 [P] Add unit & SSE E2E suite `backend/tests/test_routing_agent.py` covering greetings (`"Hi"`, `"thanks"`), hybrid greeting+F1 (`"Hi, who won 2024 Monaco GP?"`), off-topic prompts (`"pasta recipe"`, `"Python binary search"`, LLM-classified non-F1), constraint routing (`1950–2024` DuckDB, `2023+` OpenF1, `< 2023` telemetry gap, `2025/2026+` gap), and clarification prompts
- [X] T008 Run full backend `pytest` suite (`backend/tests/`) and frontend production build (`npm --prefix frontend run build`)
