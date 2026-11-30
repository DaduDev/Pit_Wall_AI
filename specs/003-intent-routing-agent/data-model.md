# Data Model: Hybrid Intent & Routing Agent (`RoutingAgent`)

## Entities

### `RouteConstraints`
Structured constraints extracted from the user prompt plus conversation session context (`ConversationSession.last_entities`):
- `year` (`Optional[int]`): Resolved season year (`1950–2026+`), inherited from session only when prompt omits a year and appears to be a follow-up.
- `grand_prix` (`Optional[str]`): Normalized Grand Prix or circuit label.
- `circuit_key` (`Optional[str]`): Normalized circuit slug for `CircuitCornerEngine`.
- `drivers` (`List[str]`): Extracted 3-letter FIA driver codes or inherited session drivers.
- `corner` (`Optional[str]`): Resolved corner nickname or `Turn N` (never a bare driver surname).
- `session_type` (`Optional[str]`): `'Qualifying' | 'Race' | 'Sprint' | 'FP1' | 'FP2' | 'FP3'`.
- `requested_format` (`str`): User-requested visual format (`'auto'`, `'bar'`, `'horizontal_bar'`, `'line'`, `'scatter'`, `'pie'`, `'radar'`, `'table'`, `'kpi'`).

### `RouteDecision`
Returned by `RoutingAgent.classify_and_route(...)` and `POST /a2a/route/route`:
- `route` (`Literal['greeting', 'off_topic', 'cache', 'direct_historical', 'direct_telemetry', 'agent_gap_pipeline', 'clarify']`): Target downstream handler.
- `telemetry_mode` (`Optional[Literal['corner', 'full_lap', 'tyre_stints']]`): Populated when `route == 'direct_telemetry'` or pre-2023 telemetry gap.
- `classifier_tier` (`Literal['deterministic', 'llm', 'cache']`): Which tier resolved the decision.
- `is_f1_related` (`bool`): Explicit domain relevance decision.
- `confidence` (`float`, `0.0..1.0`): Routing confidence.
- `reason` (`str`): Short diagnostic explanation (recorded internally in `trace.notes`, hidden in end-user UI).
- `conversational_reply` (`Optional[str]`): Ready-to-stream Race Engineer response for `'off_topic'` or `'clarify'` (or optional fallback for `'greeting'`).
- `cache_key` (`Optional[str]`): Standalone `QueryResponseCache` key when `route == 'cache'`.
- `constraints` (`RouteConstraints`): Extracted parameters passed to downstream handlers.
