from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import AnalysisEvent, Trace

LARGE_HISTORY_MESSAGES = 30
RETRY_WINDOW = timedelta(seconds=60)
RETRY_THRESHOLD = 3


def fingerprint_request(body: dict[str, Any] | None) -> str | None:
    if not body:
        return None
    # Stable canonicalization — ignore stream-only flags so retries match.
    minimal = {k: v for k, v in body.items() if k != "stream"}
    raw = json.dumps(minimal, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _message_text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            c.get("text", "") for c in content if isinstance(c, dict)
        )
    return ""


def detect_duplicate_messages(body: dict[str, Any] | None) -> dict[str, Any] | None:
    if not body or not isinstance(body.get("messages"), list):
        return None
    texts = [_message_text(m) for m in body["messages"]]
    counts = Counter(t for t in texts if t.strip())
    duplicates = {t[:80]: n for t, n in counts.items() if n > 1}
    if not duplicates:
        return None
    return {"duplicates": duplicates}


def detect_repeated_system_prompt(session: Session, body: dict[str, Any] | None) -> dict[str, Any] | None:
    if not body or not isinstance(body.get("messages"), list):
        return None
    system_msgs = [_message_text(m) for m in body["messages"] if m.get("role") == "system"]
    if not system_msgs:
        return None
    head = system_msgs[0][:512]
    if not head.strip():
        return None
    sys_hash = hashlib.sha256(head.encode("utf-8")).hexdigest()
    # Count how often this same system prompt has appeared across history.
    stmt = select(Trace).order_by(Trace.id.desc()).limit(200)
    seen = 0
    for trace in session.execute(stmt).scalars():
        msgs = (trace.request_body or {}).get("messages") if isinstance(trace.request_body, dict) else None
        if not isinstance(msgs, list):
            continue
        for m in msgs:
            if m.get("role") == "system":
                txt = _message_text(m)[:512]
                if hashlib.sha256(txt.encode("utf-8")).hexdigest() == sys_hash:
                    seen += 1
                    break
    if seen < 5:
        return None
    return {"repeats_in_recent_200": seen, "preview": head[:160]}


def detect_oversized_history(body: dict[str, Any] | None) -> dict[str, Any] | None:
    if not body or not isinstance(body.get("messages"), list):
        return None
    n = len(body["messages"])
    if n < LARGE_HISTORY_MESSAGES:
        return None
    return {"message_count": n, "threshold": LARGE_HISTORY_MESSAGES}


def detect_retry_storm(session: Session, trace: Trace) -> dict[str, Any] | None:
    if not trace.request_fingerprint:
        return None
    window_start = trace.created_at - RETRY_WINDOW
    stmt = (
        select(Trace)
        .where(Trace.request_fingerprint == trace.request_fingerprint)
        .where(Trace.created_at >= window_start)
        .where(Trace.created_at <= trace.created_at)
    )
    recent = list(session.execute(stmt).scalars())
    failures = [t for t in recent if (t.status_code or 0) >= 400 or t.error]
    if len(recent) >= RETRY_THRESHOLD and len(failures) >= RETRY_THRESHOLD - 1:
        return {
            "window_seconds": int(RETRY_WINDOW.total_seconds()),
            "attempts": len(recent),
            "failures": len(failures),
        }
    return None


def run_all(session: Session, trace: Trace) -> list[AnalysisEvent]:
    events: list[AnalysisEvent] = []
    body = trace.request_body if isinstance(trace.request_body, dict) else None

    if (d := detect_duplicate_messages(body)):
        events.append(AnalysisEvent(trace_id=trace.id, kind="duplicate_messages", severity="warn", detail=d))
    if (d := detect_repeated_system_prompt(session, body)):
        events.append(AnalysisEvent(trace_id=trace.id, kind="repeated_system_prompt", severity="info", detail=d))
    if (d := detect_oversized_history(body)):
        events.append(AnalysisEvent(trace_id=trace.id, kind="oversized_history", severity="warn", detail=d))
    if (d := detect_retry_storm(session, trace)):
        events.append(AnalysisEvent(trace_id=trace.id, kind="retry_storm", severity="error", detail=d))
        trace.retry_count = d["attempts"]

    for e in events:
        session.add(e)
    return events
