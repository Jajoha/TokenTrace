from __future__ import annotations

# USD per 1K tokens. Update as providers change pricing.
PRICING: dict[str, dict[str, float]] = {
    "gpt-4.1":         {"prompt": 0.0020, "completion": 0.0080},
    "gpt-4o":          {"prompt": 0.0025, "completion": 0.0100},
    "gpt-4o-mini":     {"prompt": 0.00015, "completion": 0.00060},
    "claude-sonnet":   {"prompt": 0.0030, "completion": 0.0150},
    "claude-opus":     {"prompt": 0.0150, "completion": 0.0750},
}


def _match_model(model: str) -> dict[str, float] | None:
    if model in PRICING:
        return PRICING[model]
    # Prefix match — e.g. "gpt-4o-2024-08-06" -> "gpt-4o".
    candidates = [k for k in PRICING if model.startswith(k)]
    if candidates:
        return PRICING[max(candidates, key=len)]
    # Family fuzzy fallback.
    lowered = model.lower()
    if "sonnet" in lowered:
        return PRICING["claude-sonnet"]
    if "opus" in lowered:
        return PRICING["claude-opus"]
    if "mini" in lowered and "gpt-4" in lowered:
        return PRICING["gpt-4o-mini"]
    return None


def estimate_cost(model: str | None, prompt_tokens: int | None, completion_tokens: int | None) -> float | None:
    if not model or prompt_tokens is None or completion_tokens is None:
        return None
    rates = _match_model(model)
    if rates is None:
        return None
    return round(
        (prompt_tokens / 1000.0) * rates["prompt"]
        + (completion_tokens / 1000.0) * rates["completion"],
        6,
    )
