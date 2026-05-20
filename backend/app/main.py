from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.app.api.traces import router as traces_router
from backend.app.api.ui import router as ui_router
from backend.app.config import settings
from backend.app.database import init_db
from backend.app.proxy.forwarder import router as proxy_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s :: %(message)s",
)
log = logging.getLogger("llminspect")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    log.info("llminspect ready. Upstream: %s  DB: %s", settings.upstream_base_url, settings.database_path)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="llminspect", version="0.1.0", lifespan=lifespan)
    app.include_router(proxy_router)        # /v1/...
    app.include_router(traces_router)       # /traces, /analytics
    app.include_router(ui_router)           # /ui/...
    return app


app = create_app()
