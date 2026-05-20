from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from backend.app.analysis import analytics
from backend.app.database import session_scope
from backend.app.models import AnalysisEvent, Trace
from backend.app.replay.replay import ReplayError, replay_trace

router = APIRouter()


def _trace_to_dict(t: Trace, *, include_bodies: bool) -> dict[str, Any]:
    base = {
        "id": t.id,
        "created_at": t.created_at.isoformat(),
        "provider": t.provider,
        "endpoint": t.endpoint,
        "model": t.model,
        "method": t.method,
        "status_code": t.status_code,
        "error": t.error,
        "latency_ms": t.latency_ms,
        "streamed": t.streamed,
        "prompt_tokens": t.prompt_tokens,
        "completion_tokens": t.completion_tokens,
        "total_tokens": t.total_tokens,
        "estimated_cost_usd": t.estimated_cost_usd,
        "retry_count": t.retry_count,
        "replay_of_id": t.replay_of_id,
    }
    if include_bodies:
        base["request_headers"] = t.request_headers
        base["request_body"] = t.request_body
        base["response_headers"] = t.response_headers
        base["response_body"] = t.response_body
    return base


@router.get("/traces")
def list_traces(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    model: str | None = None,
    status: int | None = None,
) -> dict[str, Any]:
    with session_scope() as session:
        stmt = select(Trace).order_by(Trace.id.desc())
        if model:
            stmt = stmt.where(Trace.model == model)
        if status is not None:
            stmt = stmt.where(Trace.status_code == status)
        stmt = stmt.limit(limit).offset(offset)
        rows = list(session.execute(stmt).scalars())
        return {"items": [_trace_to_dict(t, include_bodies=False) for t in rows], "count": len(rows)}


@router.get("/traces/{trace_id}")
def get_trace(trace_id: int) -> dict[str, Any]:
    with session_scope() as session:
        t = session.get(Trace, trace_id)
        if t is None:
            raise HTTPException(404, "trace not found")
        events = list(
            session.execute(
                select(AnalysisEvent).where(AnalysisEvent.trace_id == trace_id).order_by(AnalysisEvent.id)
            ).scalars()
        )
        data = _trace_to_dict(t, include_bodies=True)
        data["analysis_events"] = [
            {"kind": e.kind, "severity": e.severity, "detail": e.detail} for e in events
        ]
        return data


@router.post("/traces/{trace_id}/replay")
async def replay(trace_id: int) -> dict[str, Any]:
    try:
        return await replay_trace(trace_id)
    except ReplayError as exc:
        raise HTTPException(404, str(exc))


@router.get("/analytics/summary")
def analytics_summary(days: int = Query(7, ge=1, le=90)) -> dict[str, Any]:
    with session_scope() as session:
        return analytics.summary(session, days=days)


@router.get("/analytics/top-costs")
def analytics_top_costs(limit: int = Query(10, ge=1, le=100)) -> list[dict[str, Any]]:
    with session_scope() as session:
        return analytics.top_costs(session, limit=limit)
