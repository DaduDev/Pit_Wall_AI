# Implementation Plan: PitWall AI — F1 Race Engineer

**Branch**: `001-pitwall-ai` | **Updated**: 2026-11-29 (Constitution v2.0.0) | **Spec**: [spec.md](./spec.md)

## Summary

PitWall AI uses a streamlined two-path backend paired with a universal Visualization Agent:
1. **Direct Data & Telemetry APIs (Zero Retrieval/Verification Agent Overhead)**:
   - **Direct Historical API (`backend/app/data/historical_service.py` + `POST /api/historical/query`)**: Deterministic read-only DuckDB queries across `1950–2024` views (with lightweight NL-to-SQL for free-form text).
   - **Direct Telemetry API (`backend/app/data/openf1_client.py` + `backend/app/agent/tools/corner_compare.py` + `telemetry.py` + `strategy.py` + `POST /api/telemetry/*`)**: Direct OpenF1 REST API (`2023–present`) + NumPy 1m/5m spatial interpolation, MultiViewer GPS projection, null-safe 2026 channels, and dynamic top-driver resolution.
2. **Gap-Filling Agent Pipeline (`RetrievalAgent` → `VerificationAgent`)**:
   - Triggered **only** when data is uncovered by DuckDB or OpenF1 (e.g., pre-2023 telemetry from 1950–2022 such as 2015/2017/2018, missing/locked OpenF1 sessions, post-2024 seasons, or off-dataset regulations/incidents).
   - **Retrieval Agent (`/a2a/research` / `RetrievalAgent`)**: Collects grounded web evidence (Google Search Grounding + cache), FastF1 (if cached/reachable for 2018–2022), and DuckDB historical context.
   - **Verification Agent (`/a2a/verify` / `VerificationAgent`)**: Uses the 4-tier cascading LLM solely to fact-check retrieved claims against sources, prevent hallucinated metrics, emit confidence/verification status, and extract plot-ready comparative series/metrics.
3. **Universal Visualization Agent (`PresentationAgent` / `VisualizationAgent` at `/a2a/viz`)**:
   - Consumes `dataset_id` from `ArtifactStore` across **every path** (Direct DuckDB, Direct OpenF1, and VerificationAgent).
   - Detects user-requested formats (`bar`, `horizontal_bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`) via `detect_requested_chart_format()` and renders dark `#0B0F17` Plotly/HUD specs dynamically, defaulting to PitWall's canonical HUD templates when unspecified.

## Constitution Check (v2.0.0)

| # | Principle | Status | Implementation Proof |
|---|-----------|--------|----------------------|
| I | Zero-Hallucination & Sourced Truth | ✅ PASS | DuckDB SQL + OpenF1/NumPy deterministic math + VerificationAgent source cross-check before plotting. |
| II | Direct APIs vs. Agent Gap Separation | ✅ PASS | Direct DuckDB & OpenF1 (`>=2023`) calls in `historical_service` / `telemetry` + `/api/*`; Retrieval+Verification agents run only on gaps (`<2023`, missing sessions, post-2024). |
| III | Universal Visualization Agent (#0B0F17) | ✅ PASS | `PresentationAgent` renders requested custom formats (`bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`) or standard HUD across all paths. |
| IV | Clean User HUD UI | ✅ PASS | `TurnItem.tsx` renders Visual Output + Race Engineer prose only; `trace` SSE event preserved internally. |
| V | Automated Verification | ✅ PASS | `pytest` covers direct APIs, dynamic corners, 2026 null DRS, Retrieval→Verification pre-2023 flow, custom chart formats, and Supabase Auth. |
| VI | Official F1 Team Colors | ✅ PASS | Season-accurate colors sourced from OpenF1/FastF1 with `#0B0F17` contrast guarantees. |
| VII | Session & Metadata Fidelity | ✅ PASS | Event, year, session, driver, and verification metadata carried cleanly in `chart.metadata`. |

## Backend & Frontend Layout

```text
backend/app/
├── main.py                       # FastAPI app, CORS, /health, Supabase-protected routers
├── config.py                     # Settings, runtime CACHE_DIR paths, SUPABASE_URL
├── auth/                         # Stateless PyJWT + PyJWKClient Supabase verification
├── chat/                         # POST /api/chat/stream (SSE orchestrator endpoint)
├── cache/                        # QueryResponseCache (Redis / LRU TTL cache)
├── llm/                          # 4-tier cascading failover (Gemini -> Groq -> OpenRouter -> Ollama)
├── data/
│   ├── duckdb_manager.py         # Read-only DuckDB + \N -> NULL + SQL guardrails
│   ├── historical_service.py     # Direct DuckDB execution & NL-to-SQL service
│   ├── openf1_client.py          # Direct OpenF1 2023+ REST client + seed cache + null-safe channels
│   ├── circuit_corners.py        # Dynamic corner/turn/circuit resolver + MultiViewer geometry
│   └── router.py                 # Direct REST endpoints (/api/historical/*, /api/telemetry/*)
├── a2a/
│   ├── artifact_store.py         # Shared TTL artifact store (datasets, charts, verified data)
│   ├── registry.py               # /a2a/verify, /a2a/research, /a2a/viz (+ compatible specialists)
│   └── agents/
│       ├── historical_agent.py   # Legacy/A2A adapter delegating to historical_service
│       ├── telemetry_agent.py    # Direct telemetry wrapper & ArtifactStore storage
│       ├── research_agent.py     # Retrieval Agent (Web Search + FastF1/DuckDB context)
│       ├── verification_agent.py # LLM Verification Agent (fact-check + structured chart series)
│       └── presentation_agent.py # Universal Visualization Agent (custom format + standard HUD)
├── charts/                       # #0B0F17 Plotly & custom chart builders
└── agent/                        # Stream orchestrator + deterministic telemetry/corner math tools

frontend/src/
├── lib/supabase.ts               # @supabase/supabase-js client
├── hooks/                        # useAuth, useSSEStream
└── components/
    ├── Auth/LoginPage.tsx        # Real Sign In / Create Account HUD
    ├── ChatPanel/TurnItem.tsx    # Status Pill -> Visual Artifact -> Race Engineer Text (no Trace drawer)
    └── ChartStage/               # PlotlyChart, TrackMiniMap, KpiCard, DataTableCard, WebIntelligenceCard
```
