# PitWall AI — Formula 1 AI Race Engineer

**PitWall AI** is a full-stack Formula 1 AI Race Engineer application answering natural-language Formula 1 questions from **1950 to the present** on a dark `#0B0F17` telemetry HUD.

---

## Core Architecture Intent

PitWall AI separates **hybrid intent routing**, **direct deterministic data paths**, and **agent-based gap-filling & visualization**:

1. **Intent & Routing Agent (`RoutingAgent`, `/a2a/route`)**
   - Understands every prompt using hybrid two-tier classification (instant deterministic rules paired with fast structured LLM classification) plus cache and season constraints:
     - **Greetings / Conversation**: Responds naturally as a Race Engineer (`"Hi"`, `"Thanks"`, `"What can you do?"`) with zero DB calls or charts.
     - **Off-Topic Scope Guardrail**: Politely declines non-F1 topics and directs the user to general web chatbots.
     - **Data & Gap Redirection**: Selects standalone cache hits, DuckDB (`1950–2024`), OpenF1 (`2023+`), or `RetrievalAgent -> VerificationAgent` automatically.
2. **Direct Data & Telemetry APIs (Fast, No Unnecessary Agent Overhead)**
   - **Historical Race Data (`1950–2024`)**: Direct read-only **DuckDB** (`data/f1_data.duckdb`) queries via curated SQL views (`v_race_results`, `v_qualifying`, `v_pit_stops`, `v_driver_standings`, `v_constructor_standings`), using lightweight NL-to-SQL for free-form questions.
   - **Live/Modern Car Telemetry (`2023–present`)**: Direct **OpenF1 REST API** + deterministic Python/NumPy math (`1m` corner slicing, `5m` full-lap overlays, tyre stint degradation, dynamic MultiViewer GPS projection, null-safe 2026 channels) via REST & orchestrator direct calls.
3. **Gap-Filling Agents (Only When Data Is Missing from DuckDB or OpenF1)**
   - **Data Retrieval Agent (`RetrievalAgent` / `ResearchAgent`)**: Triggered for pre-2023 telemetry requests (e.g., 2015 or 2017 telemetry comparisons), missing/locked OpenF1 sessions, or post-2024/off-dataset topics—gathering verified facts from Web Search Grounding, cached intelligence, DuckDB qualifying/lap speed records, and FastF1 (`2018–2022` when cached).
   - **LLM Verification Agent (`VerificationAgent`)**: Uses the LLM to cross-check retrieved claims against sources, filter out unverified numbers, assign verification confidence, and structure comparative metrics for plotting.
4. **Universal Visualization Agent (`PresentationAgent`) — All Data Responses**
   - Every F1 data response (Direct DuckDB, Direct OpenF1 `2023+`, or Retrieval+Verification) passes through the Visualization Agent.
   - Honors explicit user format requests (`bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`) dynamically on `#0B0F17`, or renders PitWall's standard HUD visual (5-panel corner telemetry + mini-map, 4-panel full-lap overlay, tyre degradation subplots, KPI card, classification table, or verified comparison chart + web card).

```mermaid
flowchart LR
    User["User Query (React HUD)"] -->|"POST /api/chat/stream (Supabase JWT)"| RouteAgent["Routing Agent\n(Hybrid Rules + LLM + Constraints)"]
    RouteAgent -->|"Greeting / Non-F1"| ChatReply["Conversational Reply / Scope Notice\n(Text Only — No Chart or DB)"]
    RouteAgent -->|"Cache Hit"| CacheOut["QueryResponseCache"]
    RouteAgent -->|"2023+ Telemetry"| DirectOF1["Direct OpenF1 API + NumPy"]
    RouteAgent -->|"1950-2024 SQL"| DirectDB["Direct DuckDB SQL API"]
    RouteAgent -->|"Pre-2023 Telemetry / Gap / Rules"| Ret["Retrieval Agent\n(Web Grounding / FastF1 / Context)"]
    Ret --> Ver["Verification Agent\n(LLM Source Fact-Check & Structuring)"]

    DirectOF1 --> Store["ArtifactStore"]
    DirectDB --> Store
    Ver --> Store

    Store --> Viz["Visualization Agent\n(User-Requested Format OR Standard HUD)"]
    Viz --> HUD["Visual Chart/Card + Race Engineer Answer"]
    CacheOut --> HUD
```

---

## 4-Tier Cascading LLM Failover

Both sync generation (`generate_with_failover`) and streaming (`stream_with_failover`) in [`backend/app/llm/failover_client.py`](backend/app/llm/failover_client.py) cascade with independent 60s `429` circuit breakers:

| Tier | Provider | Notes |
| :--- | :--- | :--- |
| **1** | **Gemini** | Primary (`GEMINI_API_KEY` / `GOOGLE_API_KEY` or Vertex AI), supports `google_search` grounding |
| **2** | **Groq** | OpenAI-compatible fallback (`GROQ_API_KEY`, `openai/gpt-oss-120b`) |
| **3** | **OpenRouter** | OpenAI-compatible fallback (`OPENROUTER_API_KEY`, `openrouter/free`) |
| **4** | **Local Ollama** | Local fallback (`qwen3.5:4b`, `127.0.0.1:11434`), auto-disabled when `APP_ENV=production` |

---

## Authentication & Security

- **Stateless Supabase Auth**: Users register and sign in via `@supabase/supabase-js` on the frontend (`Sign In` / `Create Account` with email confirmation feedback, persistent reload session, and sign-out).
- **Backend JWT Verification**: FastAPI verifies `Authorization: Bearer <token>` statelessly against `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` using `PyJWT` + cached `PyJWKClient` executed off the async event loop via `asyncio.to_thread` (plus optional HS256 `SUPABASE_JWT_SECRET` fallback), keeping `/`, `/health`, and `/api/health` public.

---

## Local Development Setup

### Prerequisites
- Python **3.12+**
- Node.js **20+**
- A Supabase project (`SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`)

### 1. Single Root `.env`
Both backend (`config.py`) and frontend (`frontend/vite.config.mjs` `envDir`) read the root `.env` locally (gitignored):

```env
# Supabase Auth
SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_ANON_KEY=your-supabase-anon-key
VITE_API_URL=http://localhost:8000

# LLM Keys
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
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

Open `http://localhost:5173`, sign up or sign in, and ask any F1 question from 1950 to the present.

---

## Running Tests & Builds

```bash
# Backend pytest suite
python -m pytest backend/tests/ -v

# Frontend TypeScript check & Vite build
cd frontend
npm run build
```
