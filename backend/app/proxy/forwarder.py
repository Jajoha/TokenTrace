from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from backend.app.analysis import heuristics
from backend.app.analysis.pricing import estimate_cost
from backend.app.analysis.tokens import estimate_prompt_tokens, extract_usage
from backend.app.config import settings
from backend.app.database import session_scope
from backend.app.models import Trace
from backend.app.proxy.streaming import assemble_streamed_response

router = APIRouter()

# Hop-by-hop and connection-specific headers that must not be forwarded.
_HOP_BY_HOP = {
    "host", "content-length", "connection", "keep-alive", "transfer-encoding",
    "te", "trailer", "upgrade", "proxy-authorization", "proxy-authenticate",
    "accept-encoding",  # let httpx negotiate
}

_LOGGED_ENDPOINTS = {
    "/v1/chat/completions",
    "/v1/responses",
    "/v1/embeddings",
}


def _provider_from_url(url: str) -> str:
    host = urlparse(url).hostname or "unknown"
    parts = host.split(".")
    if "openai" in host:
        return "openai"
    if "anthropic" in host:
        return "anthropic"
    if "ollama" in host or host == "localhost" or host == "127.0.0.1":
        return "local"
    return parts[-2] if len(parts) >= 2 else host


def _sanitize_request_headers(headers: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in headers.items():
        if k.lower() == "authorization":
            out[k] = "***redacted***"
        else:
            out[k] = v
    return out


def _forward_headers(incoming: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in incoming.items():
        if k.lower() in _HOP_BY_HOP:
            continue
        out[k] = v
    if settings.upstream_api_key:
        out["Authorization"] = f"Bearer {settings.upstream_api_key}"
    return out


def _safe_json(body: bytes) -> dict[str, Any] | None:
    if not body:
        return None
    try:
        parsed = json.loads(body)
        return parsed if isinstance(parsed, dict) else {"_raw": parsed}
    except json.JSONDecodeError:
        return None


async def _persist_trace(
    *,
    endpoint: str,
    method: str,
    request_headers: dict[str, str],
    request_body_bytes: bytes,
    response_status: int | None,
    response_headers: dict[str, str] | None,
    response_body_bytes: bytes,
    latency_ms: int,
    streamed: bool,
    error: str | None,
    replay_of_id: int | None = None,
) -> int:
    req_json = _safe_json(request_body_bytes)
    if streamed and response_body_bytes:
        resp_json = assemble_streamed_response(response_body_bytes.decode("utf-8", errors="replace"))
    else:
        resp_json = _safe_json(response_body_bytes)

    model = (req_json or {}).get("model") if isinstance(req_json, dict) else None
    if isinstance(resp_json, dict):
        model = resp_json.get("model") or model

    prompt_tokens, completion_tokens, total_tokens = extract_usage(resp_json if isinstance(resp_json, dict) else None)
    if prompt_tokens is None:
        prompt_tokens = estimate_prompt_tokens(req_json if isinstance(req_json, dict) else None)
        if prompt_tokens is not None and total_tokens is None:
            total_tokens = prompt_tokens + (completion_tokens or 0)

    cost = estimate_cost(model if isinstance(model, str) else None, prompt_tokens, completion_tokens)

    fp = heuristics.fingerprint_request(req_json if isinstance(req_json, dict) else None)

    trace = Trace(
        provider=_provider_from_url(settings.upstream_base_url),
        endpoint=endpoint,
        model=model if isinstance(model, str) else None,
        method=method,
        request_headers=_sanitize_request_headers(request_headers),
        request_body=req_json,
        response_headers=response_headers,
        response_body=resp_json,
        status_code=response_status,
        error=error,
        latency_ms=latency_ms,
        streamed=streamed,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=cost,
        request_fingerprint=fp,
        replay_of_id=replay_of_id,
    )

    with session_scope() as session:
        session.add(trace)
        session.flush()  # populate trace.id
        heuristics.run_all(session, trace)
        return trace.id


async def forward(
    endpoint: str,
    request: Request,
    *,
    replay_of_id: int | None = None,
    override_body: bytes | None = None,
) -> Response:
    """Forward a request to the upstream provider, capturing the full transaction."""
    upstream_url = f"{settings.upstream_base_url}{endpoint}"
    method = request.method
    incoming_headers = {k: v for k, v in request.headers.items()}
    forward_headers = _forward_headers(incoming_headers)
    body_bytes = override_body if override_body is not None else await request.body()

    req_json = _safe_json(body_bytes) if body_bytes else None
    is_stream = bool(isinstance(req_json, dict) and req_json.get("stream"))

    started = time.perf_counter()

    if is_stream:
        return await _forward_streaming(
            endpoint=endpoint,
            method=method,
            upstream_url=upstream_url,
            forward_headers=forward_headers,
            incoming_headers=incoming_headers,
            body_bytes=body_bytes,
            started=started,
            replay_of_id=replay_of_id,
        )

    error: str | None = None
    status: int | None = None
    resp_headers: dict[str, str] = {}
    resp_body: bytes = b""

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
            resp = await client.request(
                method=method,
                url=upstream_url,
                headers=forward_headers,
                content=body_bytes,
            )
            status = resp.status_code
            resp_headers = dict(resp.headers)
            resp_body = resp.content
    except httpx.HTTPError as exc:
        error = f"{type(exc).__name__}: {exc}"

    latency_ms = int((time.perf_counter() - started) * 1000)

    if endpoint in _LOGGED_ENDPOINTS:
        await _persist_trace(
            endpoint=endpoint,
            method=method,
            request_headers=incoming_headers,
            request_body_bytes=body_bytes,
            response_status=status,
            response_headers=resp_headers,
            response_body_bytes=resp_body,
            latency_ms=latency_ms,
            streamed=False,
            error=error,
            replay_of_id=replay_of_id,
        )

    if error is not None:
        return JSONResponse({"error": {"message": error, "type": "proxy_error"}}, status_code=502)

    # Pass through response headers minus hop-by-hop / encoding ones.
    pass_through = {
        k: v for k, v in resp_headers.items()
        if k.lower() not in _HOP_BY_HOP and k.lower() != "content-encoding"
    }
    return Response(
        content=resp_body,
        status_code=status or 502,
        headers=pass_through,
        media_type=resp_headers.get("content-type"),
    )


async def _forward_streaming(
    *,
    endpoint: str,
    method: str,
    upstream_url: str,
    forward_headers: dict[str, str],
    incoming_headers: dict[str, str],
    body_bytes: bytes,
    started: float,
    replay_of_id: int | None,
) -> Response:
    captured = bytearray()
    status_holder: dict[str, Any] = {"status": None, "headers": {}, "error": None}

    async def streamer():
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=15.0)) as client:
                async with client.stream(
                    method=method,
                    url=upstream_url,
                    headers=forward_headers,
                    content=body_bytes,
                ) as resp:
                    status_holder["status"] = resp.status_code
                    status_holder["headers"] = dict(resp.headers)
                    async for chunk in resp.aiter_bytes():
                        captured.extend(chunk)
                        yield chunk
        except httpx.HTTPError as exc:
            status_holder["error"] = f"{type(exc).__name__}: {exc}"
            err_payload = json.dumps({"error": {"message": status_holder["error"], "type": "proxy_error"}}).encode()
            yield err_payload
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            if endpoint in _LOGGED_ENDPOINTS:
                await _persist_trace(
                    endpoint=endpoint,
                    method=method,
                    request_headers=incoming_headers,
                    request_body_bytes=body_bytes,
                    response_status=status_holder["status"],
                    response_headers=status_holder["headers"],
                    response_body_bytes=bytes(captured),
                    latency_ms=latency_ms,
                    streamed=True,
                    error=status_holder["error"],
                    replay_of_id=replay_of_id,
                )

    return StreamingResponse(
        streamer(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


@router.post("/v1/chat/completions")
async def chat_completions(request: Request) -> Response:
    return await forward("/v1/chat/completions", request)


@router.post("/v1/responses")
async def responses(request: Request) -> Response:
    return await forward("/v1/responses", request)


@router.post("/v1/embeddings")
async def embeddings(request: Request) -> Response:
    return await forward("/v1/embeddings", request)
