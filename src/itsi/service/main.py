"""ASGI entry point: `uvicorn itsi.service.main:app`."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from itsi.service.api import build_router
from itsi.service.settings import ServiceSettings
from itsi.service.worker import WorkerThread
from saas_core.core import Core
from saas_core.emailer import Emailer
from saas_core.settings import CoreSettings


def create_app(core_settings: CoreSettings | None = None, svc: ServiceSettings | None = None,
               emailer: Emailer | None = None) -> FastAPI:
    core = Core(core_settings or CoreSettings.from_env(), emailer=emailer)
    svc = svc or ServiceSettings.from_env()
    svc.data_dir.mkdir(parents=True, exist_ok=True)
    app = core.create_app("IT Service Intelligence API", routers=[build_router(core, svc)])
    app.state.core, app.state.svc = core, svc

    inner = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a: FastAPI):
        worker = WorkerThread(core.db, svc) if svc.run_worker else None
        if worker:
            worker.start()
        async with inner(a):
            yield
        if worker:
            worker.stop_event.set()
            worker.join(timeout=30)

    app.router.lifespan_context = lifespan
    return app


def __getattr__(name: str):  # lazily build `app` so importing the module needs no environment
    if name == "app":
        return create_app()
    raise AttributeError(name)
