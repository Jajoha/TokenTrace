from __future__ import annotations

import json
from typing import Any


def parse_sse_chunks(raw_text: str) -> list[dict[str, Any]]:
    """Extract JSON payloads from an OpenAI-style SSE stream."""
    out: list[dict[str, Any]] = []
    for line in raw_text.splitlines():
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            out.append(json.loads(payload))
        except json.JSONDecodeError:
            continue
    return out


def assemble_streamed_response(raw_text: str) -> dict[str, Any] | None:
    """Reconstruct a non-streaming-shaped response from streamed SSE chunks.

    Supports OpenAI chat.completions, /v1/responses, and embeddings stream formats.
    Best-effort: returns None if no JSON could be parsed.
    """
    chunks = parse_sse_chunks(raw_text)
    if not chunks:
        return None

    # Chat completions: chunks have choices[].delta.content; final chunk may include usage.
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None
    model: str | None = None
    id_: str | None = None

    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        id_ = chunk.get("id") or id_
        model = chunk.get("model") or model
        if isinstance(chunk.get("usage"), dict):
            usage = chunk["usage"]
        for choice in chunk.get("choices", []) or []:
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str):
                text_parts.append(delta["content"])
            if isinstance(delta.get("tool_calls"), list):
                tool_calls.extend(delta["tool_calls"])
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
        # /v1/responses event style.
        if chunk.get("type") == "response.output_text.delta" and isinstance(chunk.get("delta"), str):
            text_parts.append(chunk["delta"])
        if chunk.get("type") == "response.completed" and isinstance(chunk.get("response"), dict):
            resp = chunk["response"]
            if isinstance(resp.get("usage"), dict):
                usage = resp["usage"]
            model = resp.get("model") or model

    assembled: dict[str, Any] = {
        "id": id_,
        "model": model,
        "_streamed": True,
        "_chunk_count": len(chunks),
    }
    if text_parts:
        assembled["choices"] = [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "".join(text_parts)},
                "finish_reason": finish_reason,
            }
        ]
    if tool_calls:
        assembled.setdefault("choices", [{"index": 0, "message": {"role": "assistant"}}])
        assembled["choices"][0]["message"]["tool_calls"] = tool_calls
    if usage:
        assembled["usage"] = usage
    return assembled
