# API Contract: RoutingAgent (`/a2a/route`)

## Agent Card Discovery
- **GET** `/a2a/route/.well-known/agent-card.json` (Public discovery, matching sibling A2A cards)
- Returns standard `AgentCard` JSON describing `routing_agent` and `classify_and_route` skill.

## Route Classification Endpoint
- **POST** `/a2a/route/route`
- **Auth**: `Depends(get_current_user)` (Stateless Supabase Bearer JWT required)
- **Request Body (`RouteQueryRequest`)**:
```json
{
  "query": "Hi",
  "has_prior_turns": false,
  "session_entities": {
    "year": 2024,
    "grand_prix": "Silverstone",
    "circuit_key": "silverstone",
    "drivers": ["VER", "NOR"],
    "corner": "Copse"
  },
  "conversation_summary": ""
}
```
- **Response (`RouteDecision`)**:
```json
{
  "route": "greeting",
  "telemetry_mode": null,
  "classifier_tier": "deterministic",
  "is_f1_related": true,
  "confidence": 0.99,
  "reason": "Conversational greeting/small-talk without F1 data request.",
  "conversational_reply": null,
  "cache_key": null,
  "constraints": {
    "year": null,
    "grand_prix": null,
    "circuit_key": null,
    "drivers": [],
    "corner": null,
    "session_type": null,
    "requested_format": "auto"
  }
}
```
