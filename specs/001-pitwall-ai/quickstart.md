# Quickstart Validation Guide: PitWall AI

**Feature**: `001-pitwall-ai` | **Updated**: 2026-11-29 (Constitution v2.0.0)

## Local Environment Setup

Configure the single root `.env` file (shared by Python backend and Vite frontend via `frontend/vite.config.mjs` `envDir`):
```env
SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_ANON_KEY=your-supabase-anon-key
VITE_API_URL=http://localhost:8000
GEMINI_API_KEY=your-gemini-key
APP_ENV=local
```

Run backend & frontend:
```bash
uvicorn backend.app.main:app --reload --port 8000
cd frontend && npm install && npm run dev
```

## Validation Scenarios

### V1: Direct Historical DuckDB & Read-Only Guardrails
```bash
python -m pytest backend/tests/test_duckdb_ingestion.py backend/tests/test_sql_guardrails.py -v
```
Verifies `\N -> NULL`, read-only SQL views (`1950–2024`), and direct REST execution without Retrieval/Verification agent overhead.

### V2: Direct OpenF1 Telemetry (`2023+`), Dynamic Corners & Null-Safe Channels
```bash
python -m pytest backend/tests/test_openf1_telemetry.py backend/tests/test_corner_slicing.py -v
```
Verifies `2023+` OpenF1 direct loading, `2026` null DRS handling, MultiViewer GPS projection (`Turn 12`), and driverless P1/P2 auto-resolution.

### V3: Pre-2023 Agent Pipeline (Retrieval → Verification → Visualization) & Custom Formats
```bash
python -m pytest backend/tests/test_verification_and_viz_formats.py backend/tests/test_a2a_orchestrator_e2e.py -v
```
Verifies pre-2023 telemetry requests (e.g., 2015 / 2017 Brazil Corner 5 / 2018 Suzuka) flow through Retrieval → Verification → Visualization without dead-end refusals, and explicit format requests (`"bar chart"`, `"line chart"`, `"pie chart"`, `"table"`) render in the requested format on `#0B0F17`.

### V4: Stateless Supabase Auth & Frontend Production Build
```bash
python -m pytest backend/tests/test_auth_and_session.py backend/tests/test_deployment_hardening.py -v
cd frontend && npm run build
```
