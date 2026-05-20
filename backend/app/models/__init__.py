from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Trace(Base):
    __tablename__ = "traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)

    provider: Mapped[str] = mapped_column(String(64), index=True)
    endpoint: Mapped[str] = mapped_column(String(128), index=True)
    model: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)

    method: Mapped[str] = mapped_column(String(8), default="POST")
    request_headers: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    request_body: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    response_headers: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    streamed: Mapped[bool] = mapped_column(default=False)

    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[float | None] = mapped_column(nullable=True)

    request_fingerprint: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)

    # Replay linkage: if this trace was created from replaying another trace.
    replay_of_id: Mapped[int | None] = mapped_column(ForeignKey("traces.id"), nullable=True)
    replay_of: Mapped["Trace | None"] = relationship("Trace", remote_side="Trace.id", backref="replays")


class Replay(Base):
    __tablename__ = "replays"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    original_trace_id: Mapped[int] = mapped_column(ForeignKey("traces.id"), index=True)
    new_trace_id: Mapped[int] = mapped_column(ForeignKey("traces.id"), index=True)


class AnalysisEvent(Base):
    """Heuristic findings attached to a trace."""

    __tablename__ = "analysis_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    trace_id: Mapped[int] = mapped_column(ForeignKey("traces.id"), index=True)
    kind: Mapped[str] = mapped_column(String(64), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="info")
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


__all__ = ["Base", "Trace", "Replay", "AnalysisEvent"]
