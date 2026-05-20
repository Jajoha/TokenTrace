from __future__ import annotations

import json
from typing import Any

try:
    import tiktoken
except Exception:  # pragma: no cover - tiktoken optional at runtime
    tiktoken = None  # type: ignore[assignment]


def _encoding_for(model: str | None):
    if tiktoken is None:
        return None
    try:
        return tiktoken.encoding_for_model(model or "gpt-4o-mini")
    except Exception:
        return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str, model: str | None = None) -> int:
    enc = _encoding_for(model)
    if enc is None:
        # Crude fallback: ~4 chars per token.
        return max(1, len(text) // 4)
    return len(enc.encode(text))


def _messages_to_text(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for chunk in content:
                if isinstance(chunk, dict) and isinstance(chunk.get("text"), str):
                    parts.append(chunk["text"])
    return "\n".join(parts)


def estimate_prompt_tokens(request_body: dict[str, Any] | None) -> int | None:
    """Fallback prompt-token estimation from the request body."""
    if not request_body:
        return None
    model = request_body.get("model")
    if isinstance(request_body.get("messages"), list):
        return count_tokens(_messages_to_text(request_body["messages"]), model)
    if isinstance(request_body.get("input"), str):
        return count_tokens(request_body["input"], model)
    if isinstance(request_body.get("input"), list):
        joined = "\n".join(
            x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
            for x in request_body["input"]
        )
        return count_tokens(joined, model)
    if isinstance(request_body.get("prompt"), str):
        return count_tokens(request_body["prompt"], model)
    return None


def extract_usage(response_body: dict[str, Any] | None) -> tuple[int | None, int | None, int | None]:
    """Pull provider-reported usage from an OpenAI/Anthropic-style response body."""
    if not response_body:
        return None, None, None
    usage = response_body.get("usage")
    if not isinstance(usage, dict):
        return None, None, None
    prompt = usage.get("prompt_tokens") or usage.get("input_tokens")
    completion = usage.get("completion_tokens") or usage.get("output_tokens")
    total = usage.get("total_tokens")
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    return prompt, completion, total
