"""`/internal/render`: what the scheduler's headless browser reads to draw one run's charts
(Part 19 round 2; tokens in app/schedules/render.py).

Not under `/api` on purpose: the Vite dev proxy and nginx forward only `/api`, and the backend
port isn't published in prod, so only containers on the Docker network reach it. Every call
also needs the `X-Vita-Render` key (derived from VITA_SECRET_KEY; only the scheduler sends
it). Like the share links (api/shares.py), this router has no `require_user`: the token is the
access, checked here.

`POST /{token}/open` uses the token once (unknown / used / expired: 410) and returns the
charts, their datasets (no SQL) and the dashboard, plus a session key. With that key the page
loads chart data, time extents and filter values for **that run's charts only**, as the
schedule's owner (who must still be an active Editor of the project), until the run ends.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.charts import _out as chart_out
from app.api.charts import run_chart_data
from app.api.dashboards import _get_or_404 as get_dashboard_or_404
from app.api.dashboards import _out as dashboard_out
from app.api.datasets import ensure_time_columns, time_extent_of
from app.api.datasets_common import dataset_out, get_dataset_or_404
from app.api.datasets_values import column_values_out, parse_filters
from app.api.shares import _bare
from app.charts.dashboard_filters import MAX_COLUMN_VALUES
from app.db import get_db
from app.models import Chart, Dashboard, RenderToken, User
from app.palettes.resolve import for_dashboard, for_project
from app.permissions import RANK, role_in
from app.schedules.render import internal_key_ok, open_token, session_for
from app.schemas.charts import ChartDataOut, ChartDataRequest, ChartOut
from app.schemas.dashboards import DashboardOut
from app.schemas.datasets import ColumnValuesOut, DatasetOut, TimeExtentOut
from app.schemas.palettes import EffectivePalette

DbSession = Annotated[Session, Depends(get_db)]

GONE = "This render link was already used or has expired."


def internal_only(x_vita_render: Annotated[str | None, Header()] = None) -> None:
    """The `X-Vita-Render` key (render.HEADER): only the scheduler's browser has it."""
    if not internal_key_ok(x_vita_render):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed")


router = APIRouter(
    prefix="/internal/render", tags=["render"], dependencies=[Depends(internal_only)]
)


class RenderOut(BaseModel):
    key: str
    mode: str
    chart_ids: list[int]
    charts: list[ChartOut]
    datasets: list[DatasetOut]
    dashboard: DashboardOut | None
    # The colors to draw with: the dashboard's (with its value colors), else the project's.
    palette: EffectivePalette


def _owner_can_edit(db: Session, row: RenderToken) -> bool:
    owner = db.get(User, row.user_id) if row.user_id else None
    if owner is None or owner.is_disabled:
        return False
    role = role_in(db, owner, row.project_id)
    return role is not None and RANK[role] >= RANK["editor"]


def _charts(db: Session, row: RenderToken) -> list[Chart]:
    ids = list(row.chart_ids or [])
    found = db.scalars(
        select(Chart).where(Chart.id.in_(ids), Chart.project_id == row.project_id)
    ).all()
    return list(found)


@router.post("/{token}/open", response_model=RenderOut)
def open_render(token: str, db: DbSession) -> RenderOut:
    opened = open_token(db, token, datetime.now(UTC))
    if opened is None:
        raise HTTPException(status.HTTP_410_GONE, GONE)
    row, key = opened
    if not _owner_can_edit(db, row):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The schedule's owner lost access.")
    charts = _charts(db, row)
    dashboard = db.get(Dashboard, row.dashboard_id) if row.dashboard_id else None
    if dashboard is not None and dashboard.project_id != row.project_id:
        dashboard = None
    dataset_ids = sorted(
        {c.dataset_id for c in charts}
        | {
            int(f["dataset_id"])
            for f in (dashboard.filters if dashboard else None) or []
            if f.get("dataset_id")
        }
    )
    datasets = [_bare(dataset_out(db, get_dataset_or_404(db, i))) for i in dataset_ids]
    return RenderOut(
        key=key,
        mode=row.mode,
        chart_ids=[c.id for c in charts],
        charts=[chart_out(c) for c in charts],
        datasets=datasets,
        dashboard=dashboard_out(db, get_dashboard_or_404(db, dashboard.id)) if dashboard else None,
        palette=for_dashboard(db, dashboard) if dashboard else for_project(db, row.project_id),
    )


def render_session(key: str, db: DbSession) -> RenderToken:
    row = session_for(db, key, datetime.now(UTC))
    if row is None or not _owner_can_edit(db, row):
        raise HTTPException(status.HTTP_410_GONE, GONE)
    return row


RenderSession = Annotated[RenderToken, Depends(render_session)]


def _dataset_ids(db: Session, row: RenderToken) -> set[int]:
    ids = {c.dataset_id for c in _charts(db, row)}
    dashboard = db.get(Dashboard, row.dashboard_id) if row.dashboard_id else None
    if dashboard is not None and dashboard.project_id == row.project_id:
        ids |= {int(f["dataset_id"]) for f in dashboard.filters or [] if f.get("dataset_id")}
    return ids


@router.post("/session/{key}/chart-data", response_model=ChartDataOut)
def render_chart_data(payload: ChartDataRequest, row: RenderSession, db: DbSession) -> ChartDataOut:
    """Only the run's charts: their own dataset (the owner, an Editor, may query it)."""
    charts = {c.id: c for c in _charts(db, row)}
    chart = charts.get(payload.chart_id or -1)
    if chart is None or payload.query.dataset_id != chart.dataset_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chart not found")
    payload = payload.model_copy(update={"dashboard_id": row.dashboard_id, "cache_ttl": 0})
    return run_chart_data(db, payload, hide_sql=True)


@router.get("/session/{key}/time-extent", response_model=TimeExtentOut)
def render_time_extent(
    row: RenderSession, db: DbSession, dataset_id: int, column: str | None = None
) -> TimeExtentOut:
    if dataset_id not in _dataset_ids(db, row):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found")
    return time_extent_of(db, dataset_id, column)


@router.get("/session/{key}/values", response_model=ColumnValuesOut)
def render_values(
    row: RenderSession,
    db: DbSession,
    dataset_id: int,
    column: Annotated[str, Query(min_length=1, max_length=255)],
    q: Annotated[str | None, Query(max_length=200)] = None,
    filters: Annotated[str | None, Query(max_length=100_000)] = None,
) -> ColumnValuesOut:
    if dataset_id not in _dataset_ids(db, row):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found")
    dataset = ensure_time_columns(db, dataset_id)
    return column_values_out(
        db, dataset, column, q, parse_filters(filters), refresh=False, limit=MAX_COLUMN_VALUES
    )
