<!--
╔══════════════════════════════════════════════════════════════╗
║                   SYNC IMPACT REPORT                        ║
╠══════════════════════════════════════════════════════════════╣
║ Version Change : 2.0.0 → 2.1.0 (Intent & Routing Agent)     ║
║                                                             ║
║ Modified Principles:                                        ║
║   - II. Data Domain & Direct-vs-Agent Routing Separation     ║
║   - V.  Automated Verification                               ║
║                                                             ║
║ Added / Updated Sections:                                   ║
║   - Hybrid Intent & Constraint Routing Agent (`RoutingAgent`)║
║   - Conversational greetings & F1-only scope guardrails      ║
║     (no accidental SQL queries or charts on chat/off-topic)  ║
╚══════════════════════════════════════════════════════════════╝
-->

# PitWall AI Constitution

## Core Principles

### I. Zero-Hallucination & Sourced Truth (NON-NEGOTIABLE)

The LLM MUST NEVER calculate statistics, averages, braking points, lap deltas,
or invent telemetry numbers from parametric memory.

- Every user-facing number MUST originate from one of three verified paths:
  1. **DuckDB SQL** — deterministic read-only queries against structured F1 records (1950–2024).
  2. **OpenF1 + Python / NumPy** — deterministic telemetry calculations executed directly against OpenF1 sensor arrays (2023–present).
  3. **Retrieval Agent → Verification Agent (LLM)** — when data is absent from DuckDB or OpenF1 (e.g., pre-2023 telemetry back to 1950, unrecorded sessions, or post-2024 seasons), numeric claims MUST be grounded in retrieved web/archive/FastF1 sources and explicitly verified by the Verification Agent against those sources before visualization.
- If a number cannot be computed deterministically or verified in retrieved sources, the system MUST say so transparently instead of fabricating figures.

**Rationale**: Motorsport analysis demands strict numerical fidelity whether using live 2023+ sensor streams or historical 1950–2022 records.

### II. Hybrid Intent Routing & Direct-vs-Agent Separation

Every incoming user message first passes through the **Intent & Routing Agent (`RoutingAgent`, `/a2a/route`)**, which inspects the prompt, conversation context, cache availability, and season/telemetry constraints using hybrid classification (instant deterministic rules + fast structured LLM fallback):

| Route | Trigger Scope | Execution Model |
|---|---|---|
| **Conversational Chat** (`greeting`) | Greetings, thanks, capability/help prompts (`"Hi"`, `"What can you do?"`) | Friendly F1 Race Engineer reply only (zero DB queries, zero charts) |
| **Off-Topic Refusal** (`off_topic`) | Non-F1 topics (coding, cooking, other sports, general trivia) | Polite F1-only scope explanation directing users to general web chatbots (zero DB/charts) |
| **Cache Hit** (`cache`) | Repeat standalone F1 queries present in `QueryResponseCache` | Serve cached verified figure + commentary immediately |
| **Direct Historical API** (`direct_historical`) | 1950–2024 structured records (`v_race_results`, `v_qualifying`, `v_pit_stops`, standings) | Direct DuckDB SQL (plus lightweight NL-to-SQL) → **Visualization Agent** |
| **Direct Telemetry API** (`direct_telemetry`) | 2023–present car telemetry & tyre stints (OpenF1 REST API + NumPy interpolation) | Direct OpenF1 REST API + Python/NumPy math → **Visualization Agent** |
| **Agent Gap Pipeline** (`agent_gap_pipeline`) | Years/events outside DuckDB or OpenF1 coverage (e.g., 1950–2022 telemetry, 2025/2026 unrecorded events, rules/incidents) | **Retrieval Agent** → **Verification Agent (LLM)** → **Visualization Agent** |
| **Clarification** (`clarify`) | Under-constrained F1 queries missing circuit/year/drivers | Ask a focused Race Engineer follow-up (never guess random fallback SQL) |

- Queries inside DuckDB (1950–2024) or OpenF1 (2023+) coverage MUST execute directly via backend data/telemetry APIs without unnecessary retrieval or verification agent hops.
- PitWall AI MUST answer questions for any season since **1950** cleanly—escalating pre-2023 telemetry and missing-data queries through **Retrieval Agent → Verification Agent → Visualization Agent** rather than refusing the user with an empty dead-end.

**Rationale**: Direct APIs keep covered queries fast, deterministic, and simple, while dedicating AI agents to genuinely uncovered historical eras, off-dataset research, and verification.

### III. Universal Visualization Agent & Dark HUD Standards (#0B0F17)

Every data-bearing response (from Direct DuckDB, Direct OpenF1, or Agent Verification) passes through the **Visualization Agent** to draw the final web output.

- **Format Compliance**: When the user explicitly requests a visualization format (e.g., bar chart, line chart, scatter plot, pie chart, data table, KPI card, radar chart), the Visualization Agent MUST render that format from the verified dataset.
- **Standard PitWall Default**: When no format is specified, the Visualization Agent MUST render the domain's standard PitWall HUD format (5-panel corner telemetry + track mini-map, 4-panel full-lap overlay, tyre degradation curves, or dark HUD KPI/table/bar/line/web card).
- **HUD Palette & Contrast**: All charts, cards, and panels MUST use `#0B0F17` (or `#121824` card surface) with WCAG AA text contrast (4.5:1 minimum) and official season-aware F1 team colors (never light backgrounds).

**Rationale**: Separating data acquisition from visualization lets the user control how any dataset—whether live telemetry or verified historical evidence—is displayed.

### IV. Clean User HUD & Internal Provenance Metadata

The user-facing conversational UI renders **only** the live status indicator (during streaming), the **Visual Output**, and the **Race Engineer explanation**.

- Internal provenance metadata (`trace` SSE events carrying SQL queries, OpenF1 parameters, verification confidence, and grounded source citations) remains structured in the API response payload for server logging, verification checks, and automated tests.
- End-user UI chrome MUST NOT clutter responses with collapsible Engineering Trace / A2A debug drawers.

**Rationale**: Users asked for a focused pit-wall experience—visual analytics plus concise race-engineer insights—while preserving machine-verifiable provenance under the hood.

### V. Automated Verification

Every core path MUST be backed by automated `pytest` suites and frontend TypeScript/Vite build verification:

- Direct DuckDB ingestion (`\N` → `NULL`), read-only SQL guardrails, and classification/qualifying/pit queries against `f1_data.duckdb`.
- Direct OpenF1 telemetry (`2023–present`), dynamic corner/turn resolution (via `corner_nicknames.json`, `learned_aliases.json`, and MultiViewer GPS geometry projection), null-safe channel coercion (`2026` null DRS), and 1-meter/5-meter NumPy interpolation.
- Agent Gap Pipeline (`RetrievalAgent` → `VerificationAgent`) for pre-2023 telemetry and off-dataset queries, verifying zero hallucinated claims and explicit confidence/source attribution.
- Universal Visualization Agent verifying both standard PitWall formats and user-requested custom formats (`bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`).
- Stateless Supabase Bearer JWT authentication across all protected endpoints (`/api/chat/stream`, `/api/historical/*`, `/api/telemetry/*`, `/api/auth/me`, `/a2a/*`).

### VI. Official F1 Team Colors

All driver and team visual encodings (chart traces, legends, badges) MUST use season-accurate official F1 team colors (from OpenF1 `team_colour` / canonical FastF1 palette), with contrast differentiation for teammates on `#0B0F17`.

### VII. Session & Metadata Fidelity

Every visualization MUST preserve accurate event metadata (Grand Prix name, season year, session type, drivers, compounds/lap numbers when telemetry is present) sourced from the verified data payload—never guessed by the LLM.

## Governance

- This constitution supersedes prior ad-hoc design assumptions for PitWall AI.
- Complexity MUST stay justified: prefer direct APIs when deterministic data exists (DuckDB / OpenF1 2023+); reserve AI agents for retrieval gaps, LLM verification, and flexible visualization.

**Version**: 2.1.0 | **Ratified**: 2026-11-22 | **Last Amended**: 2026-11-30
