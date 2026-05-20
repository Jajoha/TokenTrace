from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from backend.app.analysis import analytics
from backend.app.database import session_scope
from backend.app.models import AnalysisEvent, Trace
from backend.app.replay.replay import ReplayError, replay_trace

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _pretty_json(value) -> str:
    if value is None:
        return ""
    try:
        return json.dumps(value, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


templates.env.filters["pretty_json"] = _pretty_json

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return RedirectResponse(url="/ui/traces")


@router.get("/ui/traces", response_class=HTMLResponse)
def ui_traces(
    request: Request,
    limit: int = Query(100, ge=1, le=500),
    model: str | None = None,
) -> HTMLResponse:
    with session_scope() as session:
        stmt = select(Trace).order_by(Trace.id.desc())
        if model:
            stmt = stmt.where(Trace.model == model)
        stmt = stmt.limit(limit)
        traces = list(session.execute(stmt).scalars())
        return templates.TemplateResponse(
            request,
            "traces.html",
            {"traces": traces, "model_filter": model, "limit": limit},
        )


@router.get("/ui/traces/{trace_id}", response_class=HTMLResponse)
def ui_trace_detail(request: Request, trace_id: int) -> HTMLResponse:
    with session_scope() as session:
        trace = session.get(Trace, trace_id)
        if trace is None:
            raise HTTPException(404, "trace not found")
        events = list(
            session.execute(
                select(AnalysisEvent).where(AnalysisEvent.trace_id == trace_id).order_by(AnalysisEvent.id)
            ).scalars()
        )
        # Surface related replays.
        replay_ids = [t.id for t in session.execute(
            select(Trace).where(Trace.replay_of_id == trace_id).order_by(Trace.id.desc())
        ).scalars()]
        return templates.TemplateResponse(
            request,
            "trace_detail.html",
            {"trace": trace, "events": events, "replay_ids": replay_ids},
        )


@router.post("/ui/traces/{trace_id}/replay")
async def ui_replay(trace_id: int) -> RedirectResponse:
    try:
        result = await replay_trace(trace_id)
    except ReplayError as exc:
        raise HTTPException(404, str(exc))
    return RedirectResponse(url=f"/ui/traces/{result['new_trace_id']}", status_code=303)


@router.get("/ui/analytics", response_class=HTMLResponse)
def ui_analytics(request: Request, days: int = Query(7, ge=1, le=90)) -> HTMLResponse:
    with session_scope() as session:
        data = analytics.summary(session, days=days)
        return templates.TemplateResponse(
            request,
            "analytics.html",
            {"data": data, "days": days},
        )
