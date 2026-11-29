# Feature Specification: PitWall AI — F1 Race Engineer

**Feature Branch**: `001-pitwall-ai` | **Updated**: 2026-11-29 (Constitution v2.0.0 Alignment) | **Status**: Active Core Spec

**Input**: Natural-language Formula 1 Race Engineer web application spanning **1950 to the present**, using direct DuckDB & OpenF1 APIs when covered, **Retrieval Agent → LLM Verification Agent** when data is missing from DuckDB/OpenF1 (e.g., pre-2023 telemetry or post-2024 seasons), and a universal **Visualization Agent** supporting both explicit user-requested chart formats and standard PitWall dark `#0B0F17` HUD visuals.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Direct Historical F1 Question Answering (1950–2024 DuckDB) (Priority: P1)

A user asks a natural-language question covered by embedded DuckDB historical records (1950–2024 winners, standings, qualifying, pit stops, win percentages). PitWall AI executes DuckDB SQL directly (using lightweight NL-to-SQL when translating free-form text) without Retrieval/Verification agent overhead, passes the resulting dataset to the **Visualization Agent**, and streams an interactive visualization plus a concise Race Engineer answer.

**Acceptance Scenarios**:
1. **Given** the user asks `"Who won the 2023 Bahrain Grand Prix?"`, **When** processed via the direct DuckDB service, **Then** it returns Max Verstappen and passes the 1-row result to the Visualization Agent (`kpi_card` by default, or user-requested format).
2. **Given** the user asks `"Show me Lewis Hamilton's podium finishes per season as a line chart"`, **When** processed, **Then** DuckDB returns seasonal podium counts and the Visualization Agent renders a `#0B0F17` dark HUD line chart matching the requested format.

---

### User Story 2 - Direct Telemetry Analysis (2023–present OpenF1 API, No Retrieval Agents Needed) (Priority: P1)

When a user requests corner comparisons, full-lap overlays, or tyre stint degradation for a season covered by OpenF1 (`year >= 2023`), PitWall AI fetches sessions, laps, car channels, and stints **directly via OpenF1 APIs** + deterministic NumPy spatial interpolation (`1m` corner corridor / `5m` full lap), resolving corners, circuits, and session P1/P2 drivers dynamically (zero hardcoded corner lists), and hands the computed telemetry to the **Visualization Agent**.

**Acceptance Scenarios**:
1. **Given** `"Compare Verstappen and Norris through Copse at 2024 British GP Qualifying"`, **Then** OpenF1 loads both drivers directly, computes the 5 corner metrics across ±200m, and the Visualization Agent renders the standard 5-panel figure + GPS mini-map.
2. **Given** `"who's faster in 2026 in turn 5 of suzuka"` (no drivers named, 2026 null DRS), **Then** the direct telemetry service resolves Turn 5 via MultiViewer GPS projection, resolves P1 vs P2 qualifiers dynamically, coerces null DRS cleanly, and renders the comparison (falling back to Retrieval + Verification Agents only if OpenF1 lacks data or hits an upstream lock).
3. **Given** `"Compare Verstappen and Norris through Eau Rouge at 2024 Belgian GP as a bar chart"`, **Then** the Visualization Agent adapts the computed corner comparison metrics into the requested bar chart format.

---

### User Story 3 - Agent-Retrieved & LLM-Verified Data for Uncovered Eras & Data Gaps (1950–present) (Priority: P1)

When requested data is missing from DuckDB or OpenF1 — such as pre-2023 telemetry (`2015`, `2017 Brazil Corner 5`, `2018 Suzuka Turn 5`), missing/locked OpenF1 sessions, or post-2024/off-dataset questions — PitWall AI **answers the user's actual question** via a two-agent pipeline instead of refusing or dumping generic classification points:
1. **Retrieval Agent (`RetrievalAgent`)**: Searches web sources (`Google Search Grounding` + cache), FastF1 (`2018–2022` when cached/available), and relevant DuckDB timing context (e.g., pole/fastest-lap speeds).
2. **Verification Agent (`VerificationAgent`)**: Uses the LLM to cross-check retrieved figures against sources, filter out ungrounded claims, attach verification confidence, and structure verified metrics for plotting.
3. **Visualization Agent**: Plots a graph/table/card from the verified comparison data (in user-requested format or standard HUD chart + verified summary) alongside a concise Race Engineer debrief.

**Acceptance Scenarios**:
1. **Given** `"Compare telemetry or corner speed of Hamilton vs Vettel in 2015 Italian GP"` or `"Who was the fastest in 2017 Brazil in corner 5?"`, **When** OpenF1 (`< 2023`) does not cover that year, **Then** Retrieval Agent gathers grounded qualifying/speed-trap/sector evidence (plus DuckDB fastest-lap records), Verification Agent validates every number against sources, and Visualization Agent renders a verified comparison chart/table + Race Engineer summary.
2. **Given** `"Who won the 2026 Italian GP?"` (beyond 2024 DuckDB cutoff), **Then** DuckDB returns 0 rows and Retrieval Agent → Verification Agent → Visualization Agent answer with verified post-2024 results.

---

### User Story 4 - Universal Visualization Agent & Clean HUD Experience (Priority: P1)

Every path (Direct DuckDB, Direct OpenF1, and Retrieval+Verification Agents) outputs through the **Visualization Agent**, which honors explicit user chart formats (`bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`) or selects the standard `#0B0F17` HUD visual. The chat UI shows only live status, the rendered visualization, and the Race Engineer summary (no Engineering Trace debug drawer in the user interface).

## Functional Requirements *(aligned with Constitution v2.0.0)*

- **FR-001 (Direct vs. Agent Domain Routing)**: System MUST route `1950–2024` covered historical SQL queries directly to DuckDB (`HistoricalService`) and `2023+` telemetry queries directly to OpenF1 + NumPy (`TelemetryService`), invoking Retrieval + Verification Agents *only* when DuckDB or OpenF1 cannot fulfill the query (e.g., `< 2023` telemetry, unrecorded OpenF1 sessions, post-2024 races, incidents/regulations).
- **FR-002 (Direct DuckDB Historical SQL & Read-Only Guardrails)**: All DuckDB queries MUST run read-only (`SELECT`/`WITH` only) against normalized views (`\N` → `NULL`) with dynamic circuit/GP alias support.
- **FR-003 (Direct OpenF1 2023+ Telemetry & Null-Safe Channels)**: When `year >= 2023`, `TelemetryService` MUST load OpenF1 data directly (seeded + runtime cache), handle nullable channels (`2026` null DRS), compute deterministic NumPy 1m/5m grids & metrics, and surface clean direct REST endpoints (`/api/telemetry/*`, `/api/historical/*`).
- **FR-004 (Dynamic Corner, Turn & Driver Resolution)**: Corner and circuit resolution MUST NEVER rely on hardcoded corner lists in the router; corners resolve dynamically via `CircuitCornerEngine` (`corner_nicknames.json`, `learned_aliases.json`, MultiViewer geometry + GPS-to-distance projection, ordinal/number matching, and `ResearchAgent` lookup), and unnamed drivers auto-resolve session P1/P2 fastest drivers when asking corner-speed questions.
- **FR-005 (Retrieval + Verification Agent Gap Pipeline for Any Year Since 1950)**: For pre-2023 telemetry or any DuckDB/OpenF1 data miss, `RetrievalAgent` MUST gather grounded web/archive/DuckDB/FastF1 evidence and `VerificationAgent` (LLM) MUST verify every numeric claim against retrieved sources, output confidence + structured verified series/metrics (`metrics`, `series`, `verification_status`, `sources`), and reject unverified fabrications.
- **FR-006 (Universal Visualization Agent — Custom Format Compliance + Standard HUD)**: `VisualizationAgent` MUST accept datasets from all three sources (DuckDB, OpenF1, VerificationAgent), detect explicit user format preferences (`bar`, `horizontal_bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`), render the exact requested format on dark `#0B0F17` HUD when asked, or render standard PitWall HUD visuals by default.
- **FR-007 (Clean Single-Column HUD & Hidden UI Trace)**: React UI (`frontend/src/`) displays only live status pill, interactive Visual Output (`PlotlyChart`, `KpiCard`, `DataTableCard`, `WebIntelligenceCard`), and Race Engineer prose—keeping internal `trace` metadata off end-user chat panels.
- **FR-008 (Stateless Supabase Authentication)**: All chat, historical, telemetry, and agent endpoints MUST enforce stateless Supabase Bearer JWT verification (`PyJWT` + `PyJWKClient` off the event loop, `audience="authenticated"`), while `/`, `/health`, `/api/health`, and discovery cards stay public.
- **FR-009 (4-Tier Cascading LLM Failover & Response Caching)**: Retain shared LLM helper (Gemini → Groq → OpenRouter → local Ollama gated by `APP_ENV`) with 429 circuit breakers and `QueryResponseCache`.

## Success Criteria

- **SC-001**: Direct DuckDB queries (`1950–2024`) and OpenF1 `2023+` telemetry queries execute directly without Retrieval/Verification agent overhead.
- **SC-002**: Any pre-2023 telemetry or post-2024/missing-data query back to `1950` produces an agent-retrieved, LLM-verified answer + dark HUD visualization rather than a dead-end refusal.
- **SC-003**: Explicit user chart format requests (`"as a bar chart"`, `"line chart"`, `"pie chart"`, `"table"`, `"scatter plot"`) render in the requested format on `#0B0F17`.
- **SC-004**: Dynamic corner names (`Maggotts`, `Pouhon`), corner/turn numbers (`corner 5`, `turn 12`, `5th turn`), and driverless comparisons (`"who's faster in 2026 in turn 5 of suzuka"`) resolve cleanly without hardcoded corner `if/elif` chains.
- **SC-005**: Full backend `pytest` suite and strict frontend `tsc && vite build` pass cleanly.
