# Query Router Integration Notes

## Behavior

- rule-based router with lightweight heuristics
- suggests payloads for downstream modules instead of mutating them
- keeps a small persistent route history
- mock fallback is available

## Integration

- wire the router after search / semantic_search / graph_query are available
- keep shared DTOs unchanged unless a separate stop is approved
- optional future enhancement: LLM-assisted classification behind the same response contract
