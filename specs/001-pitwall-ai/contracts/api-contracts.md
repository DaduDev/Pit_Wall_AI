# API Contracts: PitWall AI

**Feature**: `001-pitwall-ai` | **Updated**: 2026-11-29 (Constitution v2.0.0 & Supabase Auth)

## Base URL
```text
http://localhost:8000
```

## Authentication (Stateless Supabase Bearer JWT)

All protected routes require `Authorization: Bearer <supabase_access_token>` verified via `PyJWT` + `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` (`audience="authenticated"`). Sign-up, sign-in, and refresh happen client-side via `@supabase/supabase-js`.

- `GET /health` & `GET /api/health` → Public HTTP 200 readiness check (`duckdb_ready`, `openf1_cache_dir`, `active_providers`).
- `GET /api/auth/me` → Protected; returns `{id, email, display_name, role}`.

---

## Direct Historical & Telemetry APIs (No Retrieval/Verification Agent Overhead)

### `POST /api/historical/query` *(Protected)*
Executes direct DuckDB read-only SQL (or NL-to-SQL when `question` is supplied) and optionally passes results through the Visualization Agent.
```json
{
  "question": "Who won the 2023 Bahrain Grand Prix?",
  "sql": null,
  "chart_format": "auto"
}
```
Response includes `success`, `dataset_id`, `row_count`, `columns`, `data`, `chart` (`viz_type`, `figure` / `kpi_card` / `data_table`), and `sql`.

### `POST /api/telemetry/compare-corners` *(Protected)*
Direct OpenF1 `2023+` corner comparison + NumPy 1m slicing + Visualization Agent.
```json
{
  "year": 2024,
  "grand_prix": "Silverstone",
  "corner": "Copse",
  "driver_1": "VER",
  "driver_2": "NOR",
  "session_type": "Q",
  "chart_format": "auto"
}
```

### `POST /api/telemetry/compare-lap` *(Protected)*
Direct OpenF1 `2023+` full-lap 5m overlay + Visualization Agent.

### `POST /api/telemetry/tyre-stints` *(Protected)*
Direct OpenF1 `2023+` tyre degradation & stint timeline + Visualization Agent.

---

## Gap-Filling Agents & Universal Visualization

### `POST /a2a/research/query` *(Protected — Retrieval Agent)*
Retrieves grounded web evidence (cached/Google Search Grounding + FastF1/DuckDB context when relevant) for uncovered years (`< 2023` telemetry, post-2024 seasons, incidents, rules).

### `POST /a2a/verify/verify` *(Protected — Verification Agent)*
Fact-checks retrieved evidence via LLM against citations, rejecting unsupported claims and returning `{success, dataset_id, verified, confidence, verified_summary, verified_facts, structured_rows, sources}`.

### `POST /a2a/viz/render` *(Protected — Visualization Agent)*
Accepts `{dataset_id, user_query, domain, summary, requested_format?}` and builds dark `#0B0F17` visual artifacts (`bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`, or standard HUD defaults).

---

## Chat (SSE Streaming): `POST /api/chat/stream` *(Protected)*

Streams events in strict order (`session` → `status` → internal `trace` → `chart` → `text` → `done`):
- **Covered DuckDB / OpenF1 2023+ queries** run directly (`Direct Historical` / `Direct Telemetry`) → `VisualizationAgent` → Race Engineer commentary.
- **Uncovered queries (`< 2023` telemetry like `2015`/`2017`, missing sessions, post-2024 races)** run `RetrievalAgent` → `VerificationAgent` → `VisualizationAgent` → Race Engineer commentary.
- Top-level `chart.viz_type` covers `"corner_telemetry"`, `"full_lap"`, `"tyre_stints"`, `"historical_sql"`, `"kpi_card"`, `"data_table"`, `"plotly_chart"`, and `"web_intelligence_card"`.
