# PitWall AI — Formula 1 AI Race Engineer

**PitWall AI** is a full-stack Formula 1 AI Race Engineer application answering natural-language Formula 1 questions from **1950 to the present** on a dark `#0B0F17` telemetry HUD.

---

## Core Architecture & End-User UX

PitWall AI separates **hybrid intent routing**, **direct deterministic data APIs**, **gap-filling verification agents**, and **universal visualization**, while presenting a clean end-user chatbot experience:

1. **Intent & Routing Agent (`RoutingAgent`, `/a2a/route/route`)**
   - Classifies every incoming prompt using two-tier hybrid routing (`deterministic` rules + fast structured `llm` fallback) paired with `QueryResponseCache` (`cache`) and season/era constraints:
     - **Greetings & Conversation (`greeting`)**: Responds naturally as a Race Engineer (`"Hi"`, `"Thanks"`, `"What can you do?"`) with zero DB queries or charts.
     - **Non-F1 Guardrail (`off_topic`)**: Politely keeps conversations focused on Formula 1 and directs off-topic queries to general web chatbots.
     - **Clarification (`clarify`)**: Prompts for missing race/driver/corner details instead of guessing fallback SQL.
     - **Data & Gap Routing**: Dispatches cleanly to `cache`, `direct_historical`, `direct_telemetry`, or `agent_gap_pipeline`.
2. **Direct Data & Telemetry APIs (`/api/historical/*`, `/api/telemetry/*`)**
   - **Historical Race Data (`1950–2024`)**: Direct read-only **DuckDB** (`data/f1_data.duckdb`) queries via curated SQL views (`v_race_results`, `v_qualifying`, `v_pit_stops`, `v_driver_standings`, `v_constructor_standings`) and lightweight NL-to-SQL—without multi-agent overhead.
   - **Modern Car Telemetry (`2023–present`)**: Direct **OpenF1 REST API** + runtime/seeded cache + deterministic NumPy math (`1m` corner slicing, `5m` full-lap overlays, tyre stint degradation, null-safe 2026 channel normalization, and dynamic corner resolution via `CircuitCornerEngine`).
3. **Gap-Filling Agent Pipeline (`RetrievalAgent` → `VerificationAgent`)**
   - Invoked **only when data is missing** from DuckDB or OpenF1 (e.g., pre-2023 telemetry requests such as 2015/2017, missing OpenF1 sessions, or post-2024/regulation/incident questions).
   - **Retrieval Agent (`ResearchAgent`)**: Collects grounded evidence from Google Search Grounding, cached intelligence, DuckDB qualifying/lap speed context, and FastF1 (`2018–2022` when cached).
   - **Verification Agent (`VerificationAgent`)**: Uses the LLM to cross-check retrieved claims against sources, reject ungrounded numbers, and structure verified metrics.
4. **Universal Visualization Agent (`PresentationAgent`, `/a2a/viz/render`)**
   - Renders every data response on `#0B0F17`, honoring explicit user-requested formats (`bar`, `horizontal_bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`) or defaulting to PitWall's standard HUD visuals (5-panel corner telemetry + track mini-map, 4-panel full-lap overlay, tyre stint curves, KPI summary card, classification table, or race brief + comparison chart).
5. **Clean End-User UI**
   - Displays only Visual Output + Race Engineer commentary in a single-column chat interface. Internal stack labels (`DuckDB`, `FastF1`, agent names, and the `Engineering Trace` drawer) stay hidden from end-users while structured telemetry/trace metadata remains on internal SSE/A2A streams.

```mermaid
flowchart LR
    User["User Query (React HUD)"] -->|"POST /api/chat/stream (Supabase JWT)"| RouteAgent["Routing Agent\n(Hybrid Rules + LLM + Constraints)"]
    RouteAgent -->|"greeting / off_topic / clarify"| ChatReply["Race Engineer Prose Only\n(No Chart or DB Calls)"]
    RouteAgent -->|"cache"| CacheOut["QueryResponseCache"]
    RouteAgent -->|"direct_telemetry (2023+)"| DirectOF1["Direct OpenF1 API + NumPy"]
    RouteAgent -->|"direct_historical (1950-2024)"| DirectDB["Direct DuckDB SQL API"]
    RouteAgent -->|"agent_gap_pipeline (Pre-2023 / Gap / Rules)"| Ret["Retrieval Agent\n(Web Grounding / FastF1 / Context)"]
    Ret --> Ver["Verification Agent\n(LLM Source Fact-Check & Structuring)"]

    DirectOF1 --> Store["ArtifactStore"]
    DirectDB --> Store
    Ver --> Store

    Store --> Viz["Visualization Agent\n(Requested Format OR Standard HUD)"]
    Viz --> HUD["Visual Output + Race Engineer Response"]
    CacheOut --> HUD
```

---

## Key API Endpoints

| Area | Endpoints | Notes |
| :--- | :--- | :--- |
| **Health** | `GET /`, `GET /health`, `GET /api/health` | Public liveness, DuckDB readiness, and active LLM tiers |
| **Auth** | `GET /api/auth/me` | Validates Supabase Bearer JWT |
| **Chat Stream** | `POST /api/chat/stream` | Main authenticated SSE stream (`status`, `trace`, `chart`, `chunk`, `done`) |
| **Direct Data** | `POST /api/historical/query`, `POST /api/telemetry/compare-corners`, `POST /api/telemetry/compare-lap`, `POST /api/telemetry/tyre-stints` | Authenticated direct DuckDB & OpenF1 (`2023+`) endpoints routed straight to `PresentationAgent` |
| **A2A Specialists** | `POST /a2a/route/route`, `/a2a/historical/*`, `/a2a/telemetry/*`, `/a2a/research/*`, `/a2a/verify/verify`, `/a2a/viz/*` | Specialist endpoints + `/.well-known/agent-card.json` discovery cards |

---

## 4-Tier Cascading LLM Failover

Both sync (`generate_with_failover`) and streaming (`stream_with_failover`) calls in [`backend/app/llm/failover_client.py`](backend/app/llm/failover_client.py) cascade with independent 60s `429` circuit breakers:

| Tier | Provider | Notes |
| :--- | :--- | :--- |
| **1** | **Gemini** | Primary (`GEMINI_API_KEY` / `GOOGLE_API_KEY` or Vertex AI), supports `google_search` grounding |
| **2** | **Groq** | OpenAI-compatible fallback (`GROQ_API_KEY`, `openai/gpt-oss-120b`) |
| **3** | **OpenRouter** | OpenAI-compatible fallback (`OPENROUTER_API_KEY`, `openrouter/free`) |
| **4** | **Local Ollama** | Local fallback (`qwen3.5:4b`, `127.0.0.1:11434`), auto-disabled when `APP_ENV=production` |

---

## Authentication & Security

- **Stateless Supabase Auth**: Users register and sign in via `@supabase/supabase-js` on the frontend (`Sign In` / `Create Account` with persistent session reload and sign-out).
- **Backend JWT Verification**: [`backend/app/auth/dependencies.py`](backend/app/auth/dependencies.py) verifies `Authorization: Bearer <token>` statelessly against `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` using `PyJWT` + cached `PyJWKClient` off the async event loop (`asyncio.to_thread`), with optional HS256 `SUPABASE_JWT_SECRET` fallback.

---

## Project Structure

- [`backend/`](backend/) — FastAPI app, `RoutingAgent` & A2A specialists, DuckDB views, OpenF1/NumPy telemetry & corner engine, Plotly chart builders, and `pytest` suite
- [`frontend/`](frontend/) — React 18 + TypeScript + Vite + Tailwind `#0B0F17` HUD (`react-plotly.js`, `KpiCard`, `DataTableCard`, `WebIntelligenceCard`)
- [`data/`](data/) — Read-only historical `f1_data.duckdb`, `corner_nicknames.json`, `openf1_cache/`, and `research_cache/`
- [`specs/`](specs/) — Feature specifications (`001-pitwall-ai`, `002-real-user-auth`, `003-intent-routing-agent`)
- [`Dockerfile`](Dockerfile) & [`vercel.json`](vercel.json) — Containerized backend deployment (`APP_ENV=production`, `/tmp/pitwall_cache`, port `7860` default)

---

## Local Development Setup

### Prerequisites
- Python **3.12+**
- Node.js **20+**
- A Supabase project (`SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`)

### 1. Single Root `.env`
Both backend ([`backend/app/config.py`](backend/app/config.py)) and frontend (`frontend/vite.config.mjs` `envDir`) load environment variables from the root `.env` (gitignored):

```env
# Supabase Auth
SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_ANON_KEY=your-supabase-anon-key
VITE_API_URL=http://localhost:8000

# LLM Keys (Gemini primary + optional Groq/OpenRouter fallbacks)
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
GROQ_API_KEY=your_groq_api_key
OPENROUTER_API_KEY=your_openrouter_api_key
APP_ENV=local
```

### 2. Run Backend & Frontend

```bash
# Terminal 1: Backend
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --reload --port 8000

# Terminal 2: Frontend
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`, sign up or sign in, and ask any Formula 1 question from 1950 to the present.

---

## Running Tests & Builds

```bash
# Backend pytest suite
python -m pytest backend/tests/ -v

# Frontend TypeScript check & Vite build
cd frontend
npm run build
```
