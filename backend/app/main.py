import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app.api import (
    auth,
    charts,
    connections,
    dashboards,
    datasets,
    health,
    palettes,
    projects,
    query,
    render,
    saved_queries,
    schedules,
    shares,
    uploads,
    users,
)
from app.api import (
    settings as settings_api,
)
from app.auth import ensure_admin_user
from app.config import settings
from app.db import SessionLocal
from app.uploads.bootstrap import ensure_uploads

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    ensure_admin_user(SessionLocal)
    if settings.vita_uploads_on_startup:
        # The Uploads database, its roles and the built-in connection (idempotent).
        ensure_uploads(SessionLocal)
    yield


app = FastAPI(title="Vita", lifespan=lifespan)

# Open: health check and the auth router (login works without a session; /me, /password
# and logout check the session themselves).
app.include_router(health.router, prefix="/api", tags=["health"])
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])

# Everything else requires a logged-in user.
login_required = [Depends(auth.require_user)]
app.include_router(
    projects.router, prefix="/api/projects", tags=["projects"], dependencies=login_required
)
app.include_router(
    connections.router, prefix="/api/connections", tags=["connections"], dependencies=login_required
)
app.include_router(query.router, prefix="/api", tags=["query"], dependencies=login_required)
app.include_router(
    saved_queries.router,
    prefix="/api/saved-queries",
    tags=["saved queries"],
    dependencies=login_required,
)
app.include_router(
    datasets.router, prefix="/api/datasets", tags=["datasets"], dependencies=login_required
)
app.include_router(charts.router, prefix="/api", tags=["charts"], dependencies=login_required)
app.include_router(
    dashboards.router, prefix="/api/dashboards", tags=["dashboards"], dependencies=login_required
)
app.include_router(
    uploads.router, prefix="/api/uploads", tags=["uploads"], dependencies=login_required
)
app.include_router(users.router, prefix="/api/users", tags=["users"], dependencies=login_required)
app.include_router(settings_api.router, dependencies=login_required)
app.include_router(shares.router, prefix="/api/dashboards", dependencies=login_required)
app.include_router(schedules.router, dependencies=login_required)
app.include_router(palettes.router, dependencies=login_required)
app.include_router(palettes.project_router, dependencies=login_required)
# Share links check on their own: public links work without a login (app/api/shares.py).
app.include_router(shares.public_router)
# The scheduler's browser only (an internal key + a render token; not under /api).
app.include_router(render.router)
