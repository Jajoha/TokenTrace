# llminspect

A local-first OpenAI-compatible proxy for inspecting, replaying, and analyzing
LLM requests. No cloud, no auth, no telemetry — just a proxy and a SQLite file.

```
your app  →  http://localhost:4000/v1/...  →  upstream provider
                       │
                       └─ stored in SQLite, browsable at /ui/traces
```

## Features

- **Drop-in OpenAI-compatible proxy** for `/v1/chat/completions`, `/v1/responses`, and `/v1/embeddings`
- **Streaming support** with full server-side capture of every chunk
- **Local SQLite storage** of request + response bodies, headers, tokens, latency, status
- **Replay** any past request with one click (or one API call)
- **Deterministic analytics** — token totals, top models by cost, largest requests, daily trend
- **Heuristic detection** — duplicate messages, repeated system prompts, retry storms, oversized history
- **Minimal web UI** + REST API + CLI

## Install

Requires Python 3.12+.

```bash
git clone https://github.com/jajoha/tokentrace.git
cd tokentrace
python -m venv .venv && source .venv/bin/activate
pip install -e .
```

## Configure

Copy and edit `.env`:

```bash
cp .env.example .env
```

```dotenv
UPSTREAM_BASE_URL=https://api.openai.com
UPSTREAM_API_KEY=sk-your-real-key
HOST=127.0.0.1
PORT=4000
DATABASE_PATH=database/llminspect.db
```

The `UPSTREAM_API_KEY` is used by the proxy when calling upstream. Your client
can send any dummy key.

## Run

```bash
llminspect start
```

This starts the proxy + UI on `http://127.0.0.1:4000`.

- **UI:** http://127.0.0.1:4000/ui/traces
- **Analytics:** http://127.0.0.1:4000/ui/analytics
- **Proxy:** http://127.0.0.1:4000/v1/...

## Usage with the OpenAI SDK

```python
from openai import OpenAI

client = OpenAI(
    api_key="dummy",                              # ignored by the proxy
    base_url="http://localhost:4000/v1",
)

resp = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[{"role": "user", "content": "Hello!"}],
)
```

Streaming works identically — see `examples/openai_example.py`.

### Use with other providers

Set `UPSTREAM_BASE_URL` to any OpenAI-compatible base:

| Provider | `UPSTREAM_BASE_URL` |
|---|---|
| OpenAI | `https://api.openai.com` |
| Ollama (local) | `http://localhost:11434` |
| Anthropic | `https://api.anthropic.com` (via their OpenAI-compatible layer) |

## Replay

From the UI: open a request, click **Replay this request**.

From the API:

```bash
curl -X POST http://localhost:4000/traces/42/replay
```

The replay is stored as a new trace linked to the original (visible on both
detail pages).

## Analytics

UI: http://127.0.0.1:4000/ui/analytics

CLI:

```bash
llminspect stats --days 7
llminspect top-costs --limit 10
```

REST:

```bash
curl http://localhost:4000/analytics/summary?days=7
curl http://localhost:4000/analytics/top-costs?limit=10
```

## Heuristic findings

Each request is automatically scanned for:

- **duplicate_messages** — same message text repeated within one conversation
- **repeated_system_prompt** — same system prompt seen ≥5x in the last 200 requests
- **oversized_history** — conversation with ≥30 messages
- **retry_storm** — same request fingerprint hit ≥3x within 60s with failures

Findings are shown on the request detail page.

## Cost estimation

Configurable per-model pricing lives in
[`backend/app/analysis/pricing.py`](backend/app/analysis/pricing.py).

Shipped defaults cover `gpt-4.1`, `gpt-4o`, `gpt-4o-mini`, `claude-sonnet`, and
`claude-opus`. Add more entries as needed — prefix matching handles dated
variants (e.g. `gpt-4o-2024-08-06`).

## REST API

| Method | Path | Description |
|---|---|---|
| GET  | `/traces?limit=&offset=&model=&status=` | List traces |
| GET  | `/traces/{id}` | Trace detail (incl. heuristic findings) |
| POST | `/traces/{id}/replay` | Replay a trace |
| GET  | `/analytics/summary?days=7` | Aggregate summary |
| GET  | `/analytics/top-costs?limit=10` | Top models by cost |

## Project layout

```
backend/
  app/
    api/         # REST + UI routes
    proxy/       # forwarder + SSE capture
    replay/      # replay engine
    analysis/    # tokens, pricing, heuristics, analytics
    models/      # SQLAlchemy models
    templates/   # Jinja2 + Tailwind UI
    main.py
  cli/           # `llminspect` CLI
database/        # llminspect.db (created at runtime)
examples/        # OpenAI SDK example
```

## Notes

- `Authorization` headers from the incoming request are redacted before being
  stored in the trace; the upstream call uses `UPSTREAM_API_KEY` from `.env`.
- Streaming responses are passed through chunk-by-chunk to your client while
  being captured in full for storage and replay.
- Token counts use provider-reported `usage` when available, falling back to
  tiktoken-based estimation.
