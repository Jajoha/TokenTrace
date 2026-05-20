from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.analysis.pricing import estimate_cost
from backend.app.models import Trace


def summary(session: Session, days: int = 7) -> dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    base = select(Trace).where(Trace.created_at >= since)

    traces = list(session.execute(base).scalars())
    total = len(traces)
    with_tokens = [t for t in traces if t.total_tokens is not None]
    total_prompt = sum(t.prompt_tokens or 0 for t in with_tokens)
    total_completion = sum(t.completion_tokens or 0 for t in with_tokens)
    total_tokens = sum(t.total_tokens or 0 for t in with_tokens)
    total_cost = sum(t.estimated_cost_usd or 0.0 for t in traces)
    avg_latency = (
        sum(t.latency_ms or 0 for t in traces) / total if total else 0
    )
    avg_tokens = (total_tokens / len(with_tokens)) if with_tokens else 0

    # Top models by spend.
    model_totals: dict[str, dict[str, float]] = {}
    for t in traces:
        if not t.model:
            continue
        bucket = model_totals.setdefault(t.model, {"calls": 0, "tokens": 0, "cost": 0.0})
        bucket["calls"] += 1
        bucket["tokens"] += t.total_tokens or 0
        bucket["cost"] += t.estimated_cost_usd or 0.0
    top_models = sorted(
        ({"model": m, **v} for m, v in model_totals.items()),
        key=lambda r: r["cost"],
        reverse=True,
    )[:10]

    # Largest requests by total tokens.
    largest = sorted(
        with_tokens, key=lambda t: t.total_tokens or 0, reverse=True
    )[:10]

    # Daily token usage trend.
    day_buckets: dict[str, int] = {}
    for t in with_tokens:
        day = t.created_at.date().isoformat()
        day_buckets[day] = day_buckets.get(day, 0) + (t.total_tokens or 0)
    trend = [{"day": d, "tokens": n} for d, n in sorted(day_buckets.items())]

    return {
        "window_days": days,
        "total_requests": total,
        "total_prompt_tokens": total_prompt,
        "total_completion_tokens": total_completion,
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 6),
        "avg_latency_ms": round(avg_latency, 1),
        "avg_tokens_per_request": round(avg_tokens, 1),
        "top_models_by_cost": top_models,
        "largest_requests": [
            {
                "id": t.id,
                "model": t.model,
                "total_tokens": t.total_tokens,
                "cost_usd": t.estimated_cost_usd,
                "created_at": t.created_at.isoformat(),
            }
            for t in largest
        ],
        "token_usage_trend": trend,
    }


def top_costs(session: Session, limit: int = 10) -> list[dict[str, Any]]:
    stmt = (
        select(
            Trace.model,
            func.count(Trace.id).label("calls"),
            func.sum(Trace.total_tokens).label("tokens"),
            func.sum(Trace.estimated_cost_usd).label("cost"),
        )
        .where(Trace.model.is_not(None))
        .group_by(Trace.model)
        .order_by(func.sum(Trace.estimated_cost_usd).desc().nulls_last())
        .limit(limit)
    )
    rows = session.execute(stmt).all()
    out: list[dict[str, Any]] = []
    for model, calls, tokens, cost in rows:
        # Recompute cost on the fly if missing (e.g. unknown pricing at write time).
        out.append({
            "model": model,
            "calls": calls,
            "tokens": int(tokens or 0),
            "cost_usd": round(float(cost or 0.0), 6),
        })
    return out


__all__ = ["summary", "top_costs", "estimate_cost"]
