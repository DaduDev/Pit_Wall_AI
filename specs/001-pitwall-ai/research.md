# Research & Architecture Rationale: PitWall AI

**Feature**: `001-pitwall-ai` | **Updated**: 2026-11-29 (Constitution v2.0.0)

## R1: Direct Data Paths vs. Agent Gap Pipeline

**Decision**: Use direct deterministic APIs whenever DuckDB (`1950–2024`) or OpenF1 (`2023–present`) holds the data, and reserve AI Retrieval + Verification Agents for actual data gaps.

**Rationale**: Passing `2023+` OpenF1 telemetry or known `1950–2024` DuckDB queries through extra verification/agent loops adds latency and failure modes without improving accuracy. Conversely, when OpenF1 does not cover a historical season (`< 2023` like 2015 or 2017) or DuckDB stops at `2024` (asking about 2025/2026 results), refusing the user or dumping irrelevant points tables breaks the product promise. Splitting cleanly into Direct APIs (`duckdb_manager` / `historical_service` and `openf1_client`) plus a **Retrieval Agent → Verification Agent → Visualization Agent** fallback covers every season from `1950` onward cleanly.

## R2: Dynamic Corner, Driver & Circuit Resolution

**Decision**: Zero hardcoded corner `if/elif` chains in the router; resolve corners via `CircuitCornerEngine` (`corner_nicknames.json` + runtime `learned_aliases.json` + MultiViewer `(x, y)` geometry projected dynamically onto OpenF1 GPS telemetry `(X, Y, Distance)`). Unnamed drivers auto-resolve session P1/P2 fastest timed laps via `OpenF1Client.resolve_top_session_drivers`.

## R3: LLM Verification Agent

**Decision**: `VerificationAgent` cross-checks `RetrievalAgent` outputs using the 4-tier cascading LLM solely as a factual verifier & structurer. It removes ungrounded claims, preserves source URLs, assigns a `confidence` score, and extracts structured numeric rows when verified in sources so `VisualizationAgent` can render plots without LLM hallucination.

## R4: Universal Visualization Agent & User-Requested Formats

**Decision**: Route 100% of responses (Direct DuckDB, Direct OpenF1, VerificationAgent) through `PresentationAgent` (`VisualizationAgent`). Detect user-requested formats (`bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`) via `detect_requested_chart_format(user_query)` and dynamically build dark `#0B0F17` Plotly/HUD payloads, defaulting to canonical domain charts when no format is asked.

## R5: Clean Single-Column Dark HUD & Stateless Supabase Auth

**Decision**: Authentication uses Supabase Auth (`@supabase/supabase-js` on the client, stateless `PyJWT` + `PyJWKClient` on FastAPI). End-user chat displays only Visual Output + Race Engineer summary (keeping `Engineering Trace` hidden in UI while preserving `trace` SSE events internally for debugging/tests).
