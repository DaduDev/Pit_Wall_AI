# PitWall AI — Agent Context & Rules

## Project Overview
**PitWall AI** is an AI Race Engineer web application answering natural-language Formula 1 questions spanning **1950 to the present** with interactive `#0B0F17` Plotly visualizations.

- **Core Spec**: [specs/001-pitwall-ai/spec.md](specs/001-pitwall-ai/spec.md)
- **Implementation Plan**: [specs/001-pitwall-ai/plan.md](specs/001-pitwall-ai/plan.md)
- **Auth Spec**: [specs/002-real-user-auth/spec.md](specs/002-real-user-auth/spec.md)
- **Constitution**: [.specify/memory/constitution.md](.specify/memory/constitution.md)

---

## Non-Negotiable Architecture & Constitution Principles (v2.0.0)

1. **Zero-Hallucination & Sourced Truth**:
   - The LLM MUST NEVER invent statistics, lap times, or ECU telemetry values from memory.
   - Numbers MUST come from DuckDB SQL (`1950–2024`), OpenF1 + NumPy (`2023–present`), or the **Retrieval Agent → Verification Agent (LLM)** pipeline grounded in cited web/archive/FastF1 sources.
2. **Direct APIs First — Agents Only for Gaps, Verification & Visualization**:
   - **Direct Historical API (`1950–2024` DuckDB)**: Execute SQL directly (using lightweight NL-to-SQL when needed) without Retrieval/Verification agent overhead.
   - **Direct Telemetry API (`2023–present` OpenF1)**: Execute OpenF1 REST calls + deterministic NumPy spatial math directly via REST/service APIs without Retrieval/Verification agent overhead.
   - **Gap-Filling Agent Pipeline (`< 2023` telemetry e.g. 2015/2017/2018, missing OpenF1 sessions, or post-2024/off-dataset questions)**:
     1. **Retrieval Agent (`RetrievalAgent`)** gathers evidence via Web Search Grounding, cached research, DuckDB speed/qualifying context, and FastF1 (if cached/reachable for 2018–2022).
     2. **Verification Agent (`VerificationAgent`)** uses the LLM to fact-check retrieved claims against sources, verify numbers, reject ungrounded claims, and structure verified metrics.
3. **Universal Visualization Agent (`PresentationAgent` / Visualization Agent)**:
   - Runs across **all paths** (Direct DuckDB, Direct OpenF1 2023+, and Retrieval + Verification Agents).
   - If the user asks for a specific format (`bar chart`, `line chart`, `scatter plot`, `pie chart`, `table`, `kpi card`, `radar chart`), renders that exact requested format on `#0B0F17`.
   - Otherwise renders the standard PitWall HUD format (5-panel corner telemetry + mini-map, 4-panel full-lap overlay, tyre stint curves, KPI/DataTable/Plotly chart, or verified comparison + WebCard).
4. **Dynamic Corners, Drivers & Circuits**:
   - Never hardcode corner name `if/elif` lists in the router/orchestrator. Resolve corners dynamically via `CircuitCornerEngine` (`corner_nicknames.json`, `learned_aliases.json`, MultiViewer geometry + GPS-to-distance projection, and `ResearchAgent` lookup).
   - Resolve drivers (`AUTO_P1`/`AUTO_P2` when unnamed) and circuits dynamically from DuckDB + OpenF1 `/sessions`.
5. **Telemetry HUD Visual Standards & Clean User UI**:
   - All charts, cards, and dashboard panels use `#0B0F17` / `#121824` with WCAG AA contrast (4.5:1+) and season-accurate official F1 team colors.
   - End-user UI displays only Visual Output + Race Engineer commentary (no Engineering Trace drawer in UI; keep structured trace events internally on the SSE wire).
6. **Stateless Supabase Auth**:
   - Zero local `USERS_DB` and zero full `supabase` Python SDK. Verify Bearer JWTs off the event loop via `PyJWT` + cached `PyJWKClient` (`{SUPABASE_URL}/auth/v1/.well-known/jwks.json`, `audience="authenticated"`, optional HS256 `SUPABASE_JWT_SECRET` fallback).

---

## Technical Stack

### Backend (`backend/`)
- **Runtime**: Python 3.12+ / FastAPI + SSE streaming (`POST /api/chat/stream`) + Direct REST routes (`/api/historical/*`, `/api/telemetry/*`) + Specialist routes (`/a2a/*`, `/a2a/verify`)
- **LLM Cascade (`backend/app/llm/`)**: Gemini primary → Groq → OpenRouter → local Ollama (disabled when `APP_ENV=production`) with 429 circuit breakers
- **Historical Data**: Read-only DuckDB (`data/f1_data.duckdb`) curated views (`v_race_results`, `v_qualifying`, `v_pit_stops`, `v_driver_standings`, `v_constructor_standings`)
- **Car Telemetry (`2023–present`)**: Direct OpenF1 REST API + bundled seed & runtime disk cache + null-safe channel normalization (supports 2026 null DRS) + NumPy 1m/5m spatial interpolation
- **Gap Retrieval & Verification**: `ResearchAgent` / `RetrievalAgent` + `VerificationAgent`
- **Visualization**: `PresentationAgent` / Visualization Agent building dark `#0B0F17` Plotly JSON, KPI cards, data tables, and verified intelligence cards

### Frontend (`frontend/`)
- **Framework**: React 18+ + TypeScript + Vite + Tailwind CSS (`#0B0F17`, `envDir` at repo root)
- **Auth**: `@supabase/supabase-js` singleton (`VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`)
- **Charts**: `react-plotly.js` + HUD cards (`KpiCard`, `DataTableCard`, `WebIntelligenceCard`) — single-column chat displaying visual + engineer explanation only
