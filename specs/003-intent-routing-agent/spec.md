# Feature Specification: Hybrid Intent & Routing Agent (`RoutingAgent`)

**Feature Branch**: `003-intent-routing-agent`  
**Created**: 2026-11-30  
**Status**: In Progress  
**Input**: User request to add an intelligent entry-point agent that understands prompts, replies naturally to greetings (`"Hi"`) without rendering charts/tables, declines non-F1 questions cleanly, and routes F1 queries to cache, DuckDB (`1950–2024`), OpenF1 (`2023+`), or `RetrievalAgent -> VerificationAgent` based on data constraints and user requirements.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Conversational Greetings & PitWall Assistance (Priority: P1)

As a user opening PitWall AI, when I type `"Hi"`, `"Hello"`, `"How are you?"`, `"Thanks"`, or `"What can you do?"`, I expect PitWall AI to respond naturally in friendly F1 Race Engineer prose without running SQL queries or plotting unrelated classification tables/charts.

**Why this priority**: P1 — sending `"Hi"` currently falls through to DuckDB NL-to-SQL and dumps a 10-row 2024 Abu Dhabi Grand Prix classification table on screen.

**Independent Test**: Send `POST /api/chat/stream` with `{"message": "Hi"}` and verify `event: text` returns a friendly Race Engineer greeting while zero `event: chart` frames and zero DuckDB queries are executed.

**Acceptance Scenarios**:

1. **Given** an authenticated session, **When** user sends `"Hi"` or `"Hey PitWall"`, **Then** `RoutingAgent` classifies `intent = "greeting"`, returns natural Race Engineer conversational text referencing available capabilities, and emits zero `chart` SSE events.
2. **Given** an authenticated session with prior F1 turns, **When** user sends `"thanks"` followed later by a follow-up F1 question, **Then** conversational session entities remain intact for subsequent F1 follow-ups.

---

### User Story 2 - Non-F1 Scope Guardrail (Priority: P1)

As a product owner, when a user asks a question unrelated to Formula 1 (e.g., cooking recipes, Python programming help, FIFA World Cup, stock prices), PitWall AI MUST clearly state that it is dedicated strictly to Formula 1 analytics/telemetry and advise using a general-purpose web chatbot for non-F1 topics—without invoking DuckDB, OpenF1, web research, or plotting charts.

**Why this priority**: P1 — prevents wasting API quota, generating misleading web cards, or running fallback SQL queries on out-of-domain questions.

**Independent Test**: Send `POST /api/chat/stream` with `{"message": "Give me a pasta recipe"}` and `{"message": "Write a Python binary search"}`, asserting `intent = "off_topic"`, zero `event: chart` frames, zero SQL execution, and a polite F1-only boundary explanation.

**Acceptance Scenarios**:

1. **Given** an unrelated prompt (`"What is the capital of France?"`), **When** processed by `RoutingAgent`, **Then** response politely redirects the user to general web chatbots while noting PitWall AI handles F1 only, with zero database or telemetry calls.
2. **Given** ambiguous multi-sport or indirect wording (`"Who won the 2022 World Cup?"`), **When** hybrid LLM classification evaluates it, **Then** it classifies `off_topic` without leaking SQL errors or charts.

---

### User Story 3 - Constraint-Aware Cache, Direct API, & Agent Pipeline Redirection (Priority: P1)

As a Race Engineer user asking valid F1 questions, `RoutingAgent` MUST analyze both the topic and constraints (`year`, `grand_prix`, `drivers`, `corner`, `session_type`, `chart_format`, prior turn entities, and cache availability) and dispatch to the lowest-complexity accurate target:
- `cache` for repeated standalone hits
- `direct_historical` (`DuckDB 1950–2024`) → `PresentationAgent`
- `direct_telemetry` (`OpenF1 2023+` corner / full-lap / tyre stints) → `PresentationAgent`
- `agent_gap_pipeline` (`< 2023` telemetry, `2025/2026+` uncovered seasons, rules/incidents) → `RetrievalAgent -> VerificationAgent -> PresentationAgent`
- `clarify` when an F1 question omits critical telemetry/query targets rather than guessing random races.

**Why this priority**: P1 — centralizes orchestration decisions cleanly inside a dedicated inspectable specialist agent (`/a2a/route`).

**Independent Test**: Call `RoutingAgent.route_query(...)` and `POST /api/chat/stream` across all target routes and confirm `a2a_hops` records `RoutingAgent` before downstream execution.

**Acceptance Scenarios**:

1. **Given** `"Who won the 2024 Monaco Grand Prix?"`, **When** routed, **Then** `RoutingAgent` selects `direct_historical` with extracted `year=2024, grand_prix="Monaco"`.
2. **Given** `"Compare VER and NOR through 130R at 2024 Suzuka"`, **When** routed, **Then** `RoutingAgent` selects `direct_telemetry` (`telemetry_mode="corner"`).
3. **Given** `"Compare Hamilton and Rosberg telemetry at 2015 Monza"`, **When** routed, **Then** `RoutingAgent` selects `agent_gap_pipeline` due to `year < 2023` constraint.
4. **Given** an F1-ambiguous prompt (`"Compare corner speeds"` with no session history or circuit), **When** routed, **Then** `RoutingAgent` selects `clarify` and asks for missing circuit/driver constraints without running fake SQL.

---

### Edge Cases

- Greeting plus immediate F1 question in one message (`"Hi, who won 2021 Brazil GP?"`) MUST NOT be treated as pure small talk — it routes directly to `direct_historical` (`2021 Brazil GP`).
- Single-word driver or GP follow-ups (`"What about Suzuka?"` or `"2022?"`) when session history exists MUST inherit prior F1 context rather than being flagged `off_topic`.
- LLM classifier outages (Gemini/Groq/OpenRouter/Ollama unreachable) MUST fall back deterministically via hybrid rule classification without throwing 500 errors or blocking F1 queries.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST provide `RoutingAgent` (`backend/app/a2a/agents/routing_agent.py`) registered at `/a2a/route` (`GET /.well-known/agent-card.json`, `POST /route`) with `A2AClient.route_query(...)` integration recorded in internal `a2a_hops`.
- **FR-002**: `RoutingAgent` MUST use hybrid two-tier classification: fast deterministic checks for obvious greetings, clear telemetry/historical signatures, session follow-ups, and cache hits, escalating nuanced/ambiguous prompts to a structured JSON LLM classifier (`generate_with_failover` cascade).
- **FR-003**: For `route == "greeting"`, orchestrator MUST stream natural friendly F1 Race Engineer prose (LLM-generated or clean fallback when offline) with zero `chart` events and zero DB/OpenF1 calls.
- **FR-004**: For `route == "off_topic"`, orchestrator MUST stream a polite F1-only boundary response advising the user to use general web chatbots for non-F1 queries, with zero `chart` events and zero DB/OpenF1/Retrieval calls.
- **FR-005**: For `route == "clarify"`, orchestrator MUST ask a concise clarifying question specifying what constraints are missing (circuit, year, drivers, or metric) with zero fallback SQL guesses.
- **FR-006**: Route decisions MUST honor dataset era constraints (`DuckDB`: `1950–2024`, `OpenF1`: `2023–present`), routing `< 2023` telemetry and `2025+` missing race records cleanly to `agent_gap_pipeline` (`RetrievalAgent -> VerificationAgent -> PresentationAgent`).

### Key Entities

- **`RouteDecision` (`backend/app/a2a/agents/routing_agent.py`)**:
  - `route`: `'greeting' | 'off_topic' | 'cache' | 'direct_historical' | 'direct_telemetry' | 'agent_gap_pipeline' | 'clarify'`
  - `telemetry_mode`: `'corner' | 'full_lap' | 'tyre_stints' | None`
  - `classifier_tier`: `'deterministic' | 'llm' | 'cache'`
  - `constraints`: Extracted `{year, grand_prix, circuit_key, drivers, corner, session_type, requested_format}`
  - `reason`: Concise human/debug explanation of why this route and data source were chosen
  - `conversational_reply`: Natural text (for `greeting`, `off_topic`, or `clarify`)

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: `POST /api/chat/stream` on `"Hi"`, `"Hello"`, and `"Thanks"` emits `0` `chart` events and `0` DuckDB SQL queries in 100% of test cases.
- **SC-002**: `POST /api/chat/stream` on non-F1 questions (`"pasta recipe"`, `"Python sort"`, `"World Cup winner"`) emits `0` `chart` events, `0` DB/OpenF1/web searches, and clearly states F1-only scope.
- **SC-003**: `"Hi, who won 2024 Monaco GP?"` classifies as F1 (`direct_historical`) rather than small talk.
- **SC-004**: All existing backend tests plus new `RoutingAgent` unit & SSE integration tests pass (`pytest backend/tests/ -v`, exit code 0) and `npm --prefix frontend run build` succeeds.
