# PitWall AI — Antigravity Agent Context & Instructions

Refer to [AGENTS.md](AGENTS.md), [.specify/memory/constitution.md](.specify/memory/constitution.md), and [specs/003-intent-routing-agent/spec.md](specs/003-intent-routing-agent/spec.md) for full rules, constitution principles (v2.1.0), and architecture.

## Summary Checklist for Agents
- **Intent & Routing Agent First (`RoutingAgent`)**: Every incoming prompt is classified first (hybrid rules + LLM) to separate greetings/chat (`"Hi"`), non-F1 off-topic questions, clarifications, standalone cache hits, direct DuckDB/OpenF1 APIs, and the gap-filling agent pipeline—never run SQL or plot charts on greetings or unrelated topics.
- **Direct APIs First**: Use direct DuckDB SQL (`1950–2024`) and direct OpenF1 + NumPy (`2023–present`) APIs without unnecessary retrieval/verification agent overhead.
- **Agents for Data Gaps Only**: When data is missing from DuckDB/OpenF1 (e.g., pre-2023 telemetry like 2015, unrecorded live sessions, or 2025/2026 race records), run **Retrieval Agent → Verification Agent (LLM)** so every season since 1950 can be answered accurately.
- **Universal Visualization Agent**: Route *every* output (direct or agent-verified) through the Visualization Agent—honoring user-requested chart formats (`bar`, `line`, `scatter`, `pie`, `table`, `kpi`, `radar`) or defaulting to PitWall's `#0B0F17` dark HUD standard.
- **Zero-Hallucination & Clean UI**: Every number must come from DuckDB, OpenF1/NumPy, or LLM-verified grounded sources. Render only Visual Output + Race Engineer prose to users (keep `Engineering Trace` hidden in UI).
- **Dynamic Entities & Auth**: Resolve corners/turns/circuits/drivers dynamically; enforce stateless Supabase Bearer JWT verification on protected endpoints; verify all changes with `pytest` and `npm run build`.
