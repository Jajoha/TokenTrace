from __future__ import annotations

import json
import time
from typing import Any

import httpx

from backend.app.analysis import heuristics
from backend.app.analysis.pricing import estimate_cost
from backend.app.analysis.tokens import estimate_prompt_tokens, extract_usage
from backend.app.config import settings
from backend.app.database import session_scope
from backend.app.models import Replay, Trace
from backend.app.proxy.streaming import assemble_streamed_response


class ReplayError(Exception):
    pass


async def replay_trace(trace_id: int) -> dict[str, Any]:
    """Re-send the original request body to upstream; persist as a new trace + Replay link."""
    with session_scope() as session:
        original = session.get(Trace, trace_id)
        if original is None:
            raise ReplayError(f"Trace {trace_id} not found")
        endpoint = original.endpoint
        body = original.request_body if isinstance(original.request_body, dict) else {}

    body_bytes = json.dumps(body).encode("utf-8")
    upstream_url = f"{settings.upstream_base_url}{endpoint}"
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if settings.upstream_api_key:
        headers["Authorization"] = f"Bearer {settings.upstream_api_key}"

    is_stream = bool(body.get("stream"))
    started = time.perf_counter()
    status: int | None = None
    resp_headers: dict[str, str] = {}
    resp_body: bytes = b""
    error: str | None = None

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
            if is_stream:
                buf = bytearray()
                async with client.stream("POST", upstream_url, headers=headers, content=body_bytes) as resp:
                    status = resp.status_code
                    resp_headers = dict(resp.headers)
                    async for chunk in resp.aiter_bytes():
                        buf.extend(chunk)
                resp_body = bytes(buf)
            else:
                resp = await client.post(upstream_url, headers=headers, content=body_bytes)
                status = resp.status_code
                resp_headers = dict(resp.headers)
                resp_body = resp.content
    except httpx.HTTPError as exc:
        error = f"{type(exc).__name__}: {exc}"

    latency_ms = int((time.perf_counter() - started) * 1000)

    if is_stream and resp_body:
        resp_json = assemble_streamed_response(resp_body.decode("utf-8", errors="replace"))
    else:
        try:
            parsed = json.loads(resp_body) if resp_body else None
            resp_json = parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            resp_json = None

    model = body.get("model")
    if isinstance(resp_json, dict):
        model = resp_json.get("model") or model

    prompt_tokens, completion_tokens, total_tokens = extract_usage(resp_json)
    if prompt_tokens is None:
        prompt_tokens = estimate_prompt_tokens(body)
        if prompt_tokens is not None and total_tokens is None:
            total_tokens = prompt_tokens + (completion_tokens or 0)
    cost = estimate_cost(model if isinstance(model, str) else None, prompt_tokens, completion_tokens)
    fp = heuristics.fingerprint_request(body)

    with session_scope() as session:
        new_trace = Trace(
            provider="replay",
            endpoint=endpoint,
            model=model if isinstance(model, str) else None,
            method="POST",
            request_headers={"X-LLMInspect-Replay-Of": str(trace_id)},
            request_body=body,
            response_headers=resp_headers,
            response_body=resp_json,
            status_code=status,
            error=error,
            latency_ms=latency_ms,
            streamed=is_stream,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=cost,
            request_fingerprint=fp,
            replay_of_id=trace_id,
        )
        session.add(new_trace)
        session.flush()
        session.add(Replay(original_trace_id=trace_id, new_trace_id=new_trace.id))
        heuristics.run_all(session, new_trace)
        return {
            "original_trace_id": trace_id,
            "new_trace_id": new_trace.id,
            "status_code": status,
            "latency_ms": latency_ms,
            "error": error,
        }
