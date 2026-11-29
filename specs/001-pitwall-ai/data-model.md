# Data Model: PitWall AI

**Feature**: `001-pitwall-ai` | **Updated**: 2026-11-29 (Constitution v2.0.0)

## Domain 1: Historical Race Data (Direct DuckDB, 1950–2024)

Embedded read-only DuckDB (`data/f1_data.duckdb`) built from normalized Formula 1 CSVs (`\N` → `NULL`) exposing 5 curated views:
- `v_race_results` (race outcomes, grid, finish time/ms, fastest lap number/time/speed, status, circuit location/country/ref)
- `v_qualifying` (`q1`, `q2`, `q3`, grid/quali position)
- `v_pit_stops` (stop number, lap, `duration`, `duration_ms`)
- `v_driver_standings` & `v_constructor_standings`

---

## Domain 2A: Car Telemetry Data (Direct OpenF1 API, 2023–present)

Source: OpenF1 REST API (`https://api.openf1.org/v1`) with bundled seed + runtime disk cache, rate limiter (`<= 28 req/min`), and null-safe numeric channel coercion (supporting 2026 active-aero sessions where `drs` is `null`).

### Telemetry Channels (Resampled to 1m Corner / 5m Full-Lap Grid)
- `Distance` (m), `Speed` (km/h), `Throttle` (0–100%), `Brake` (0 or 100%), `nGear` (0–8), `RPM` (float, 0-safe), `DRS` (int, 0-safe for 2026), `X`/`Y`/`Z` GPS coordinates (m), `Time` (s).

### Dynamic Corner Resolution (`CircuitCornerEngine`)
1. Curated seed [`data/corner_nicknames.json`](../../data/corner_nicknames.json) + runtime `{CACHE_DIR}/learned_aliases.json`.
2. Numeric & ordinal turn detection (`Turn 5`, `Corner 5`, `Curva 5`, `5th turn`, `T5`) with nickname-first precedence (`130R` -> Turn 15).
3. MultiViewer circuit geometry coordinates (`(x, y)`) dynamically projected onto driver OpenF1 GPS `(X, Y, Distance)` telemetry whenever static `distance_m` is absent.

---

## Domain 2B: Agent Retrieval & Verification Models (Pre-2023 & Off-Dataset Gaps)

Used only when DuckDB or OpenF1 cannot fulfill a request directly (e.g., 1950–2022 telemetry, missing/locked OpenF1 sessions, or post-2024 seasons).

### RetrievedEvidence
| Field | Type | Description |
|-------|------|-------------|
| `query` | `str` | Target question and temporal/circuit scope |
| `summary` | `str` | Grounded raw text retrieved from Web Search / cache / FastF1 / DuckDB context |
| `sources` | `list[{title, url}]` | External citations supporting claims |
| `duckdb_rows` | `list[dict]` | Optional factual historical race/qualifying records (1950–2024) |
| `provider` | `str` | `gemini` \| `cache` \| `groq_fallback` \| `openrouter_fallback` \| `ollama_fallback` |
| `grounded` | `bool` | Whether live web grounding / verified archive backed the evidence |

### VerificationResult (`VerificationAgent` output stored in `ArtifactStore`)
| Field | Type | Description |
|-------|------|-------------|
| `verified` | `bool` | Whether core answer facts were corroborated by retrieved evidence |
| `confidence` | `float` | `0.0–1.0` verification score based on source grounding & cross-checks |
| `verified_summary` | `str` | Audited summary containing strictly source-backed facts & honest caveats |
| `verified_facts` | `list[str]` | Concise verified bullet points |
| `structured_rows` | `list[dict]` | Plot-ready verified metrics/comparisons extracted strictly from evidence (empty if no comparative numeric data exists — never invented) |
| `chart_title` | `str` | Human-readable title for the Visualization Agent |
| `sources` | `list[{title, url}]` | Passed-through verified citations |

---

## Domain 3: Visualization Specification (`VisualizationAgent`)

Consumes any `ArtifactStore` dataset (`historical_sql`, `corner_telemetry`, `full_lap_telemetry`, `tyre_degradation`, or `verified_research`) + `requested_format` (`"auto"` \| `"bar"` \| `"horizontal_bar"` \| `"line"` \| `"scatter"` \| `"pie"` \| `"table"` \| `"kpi"` \| `"radar"`):
- Renders `#0B0F17` Plotly JSON (`plotly_figure`), `kpi_card`, `data_table`, or `web_intelligence_card` (with an optional paired Plotly comparison chart whenever verified numeric metrics are available!).

---

## Domain 4: Stateless Auth & Session State

- **Auth**: Stateless Supabase Bearer JWT (`sub` -> `id`, `email`, `user_metadata.display_name`, `aud="authenticated"`). Zero local user database.
- **Session**: In-memory per-browser conversation context (`session_id`, `recent_turns`, `last_entities`). User UI renders visual output + Race Engineer commentary only.
