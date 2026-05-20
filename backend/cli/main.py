from __future__ import annotations

import click
import uvicorn
from rich.console import Console
from rich.table import Table

from backend.app.analysis import analytics
from backend.app.config import settings
from backend.app.database import init_db, session_scope

console = Console()


@click.group()
def cli() -> None:
    """llminspect - local LLM observability proxy."""


@cli.command()
@click.option("--host", default=None, help="Bind host (default from env).")
@click.option("--port", default=None, type=int, help="Bind port (default from env).")
@click.option("--reload", is_flag=True, help="Auto-reload on code changes.")
def start(host: str | None, port: int | None, reload: bool) -> None:
    """Start the proxy + UI server."""
    init_db()
    bind_host = host or settings.host
    bind_port = port or settings.port
    console.print(f"[bold green]llminspect[/] starting on http://{bind_host}:{bind_port}")
    console.print(f"  upstream: [cyan]{settings.upstream_base_url}[/]")
    console.print(f"  database: [cyan]{settings.database_path}[/]")
    console.print(f"  ui:       [cyan]http://{bind_host}:{bind_port}/ui/traces[/]")
    uvicorn.run(
        "backend.app.main:app",
        host=bind_host,
        port=bind_port,
        reload=reload,
        log_level="info",
    )


@cli.command()
@click.option("--days", default=7, help="Window in days.")
def stats(days: int) -> None:
    """Print aggregate usage stats."""
    with session_scope() as session:
        data = analytics.summary(session, days=days)

    console.print(f"[bold]Window:[/] last {data['window_days']} days")
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold")
    grid.add_column()
    grid.add_row("Requests",           str(data["total_requests"]))
    grid.add_row("Prompt tokens",      str(data["total_prompt_tokens"]))
    grid.add_row("Completion tokens", str(data["total_completion_tokens"]))
    grid.add_row("Total tokens",       str(data["total_tokens"]))
    grid.add_row("Avg tokens/req",     str(data["avg_tokens_per_request"]))
    grid.add_row("Avg latency (ms)",   str(data["avg_latency_ms"]))
    grid.add_row("Est. cost (USD)",    f"${data['total_cost_usd']:.4f}")
    console.print(grid)

    if data["largest_requests"]:
        console.print("\n[bold]Largest requests:[/]")
        t = Table(show_header=True, header_style="bold")
        t.add_column("ID"); t.add_column("Model"); t.add_column("Tokens", justify="right"); t.add_column("Cost", justify="right")
        for r in data["largest_requests"][:5]:
            cost = f"${r['cost_usd']:.4f}" if r["cost_usd"] else "-"
            t.add_row(str(r["id"]), str(r["model"] or "-"), str(r["total_tokens"]), cost)
        console.print(t)


@cli.command("top-costs")
@click.option("--limit", default=10)
def top_costs(limit: int) -> None:
    """List top models by cost."""
    with session_scope() as session:
        rows = analytics.top_costs(session, limit=limit)
    if not rows:
        console.print("[yellow]No traces logged yet.[/]")
        return
    t = Table(show_header=True, header_style="bold")
    t.add_column("Model"); t.add_column("Calls", justify="right"); t.add_column("Tokens", justify="right"); t.add_column("Cost USD", justify="right")
    for r in rows:
        t.add_row(str(r["model"]), str(r["calls"]), str(r["tokens"]), f"${r['cost_usd']:.4f}")
    console.print(t)


if __name__ == "__main__":
    cli()
