"""Share a dashboard by link (Part 18 round 2).

`/api/dashboards/{id}/shares` (Editors and Owners): list, create (optional expiry, public
or members-only), revoke. A link is read-only: the dashboard, its filters, cross-filters
and CSV, nothing else.

`/api/shared/{token}/...` serves the dashboard behind a link: by default only to logged-in
members of its project (Viewer or more); a public link to anyone, but only while the admin
setting `public_links` is on. The data endpoints take only what a Viewer may load
(`viewer_access`: the dashboard's own charts and filters), never any SQL. This router is
the one besides auth and health without `require_user` (see main.py and test_auth.py).
"""

import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth
from app.activity import record
from app.api.auth import COOKIE_NAME, CurrentUser
from app.api.charts import _out as chart_out
from app.api.charts import run_chart_data
from app.api.dashboards import _get_or_404 as get_dashboard_or_404
from app.api.dashboards import _out as dashboard_out
from app.api.datasets import ensure_time_columns, time_extent_of
from app.api.datasets_common import dataset_out, get_dataset_or_404
from app.api.datasets_values import column_values_out, parse_filters
from app.api.viewer_access import check_filter_values, check_tile_query
from app.charts.dashboard_filters import MAX_COLUMN_VALUES
from app.db import get_db
from app.models import Chart, Dashboard, DashboardShare, User
from app.permissions import require_role, role_in
from app.schemas.charts import ChartDataOut, ChartDataRequest, ChartOut
from app.schemas.dashboards import DashboardOut
from app.schemas.datasets import ColumnValuesOut, DatasetOut, TimeExtentOut
from app.settings_store import get_setting

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(tags=["shares"])  # under /api/dashboards, login required
public_router = APIRouter(prefix="/api/shared", tags=["shares"])  # checks on its own

GONE = "This link has expired or was turned off."


# ---------- managing links (Editors) ----------


class ShareIn(BaseModel):
    is_public: bool = False
    expires_at: datetime | None = None


class ShareOut(BaseModel):
    id: int
    token: str
    is_public: bool
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    created_by: str | None
    # Usable now: not revoked, not expired, and (public) public links allowed.
    active: bool


def _active(db: Session, share: DashboardShare) -> bool:
    if share.revoked_at is not None:
        return False
    if share.expires_at is not None and share.expires_at <= datetime.now(UTC):
        return False
    return not share.is_public or bool(get_setting(db, "public_links"))


def _share_out(db: Session, share: DashboardShare) -> ShareOut:
    creator = db.get(User, share.created_by) if share.created_by else None
    return ShareOut(
        id=share.id,
        token=share.token,
        is_public=share.is_public,
        expires_at=share.expires_at,
        revoked_at=share.revoked_at,
        created_at=share.created_at,
        created_by=(creator.name or creator.username) if creator else None,
        active=_active(db, share),
    )


@router.get("/{dashboard_id}/shares", response_model=list[ShareOut])
def list_shares(dashboard_id: int, db: DbSession, user: CurrentUser) -> list[ShareOut]:
    get_dashboard_or_404(db, dashboard_id, user, "editor")
    shares = db.scalars(
        select(DashboardShare)
        .where(DashboardShare.dashboard_id == dashboard_id)
        .order_by(DashboardShare.id.desc())
    )
    return [_share_out(db, s) for s in shares]


@router.post("/{dashboard_id}/shares", response_model=ShareOut, status_code=status.HTTP_201_CREATED)
def create_share(dashboard_id: int, payload: ShareIn, db: DbSession, user: CurrentUser) -> ShareOut:
    dashboard = get_dashboard_or_404(db, dashboard_id, user, "editor")
    if payload.is_public and not get_setting(db, "public_links"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Public links are turned off (an admin setting)."
        )
    expires = payload.expires_at
    if expires is not None:
        expires = expires if expires.tzinfo else expires.replace(tzinfo=UTC)
        if expires <= datetime.now(UTC):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pick an expiry date in the future.")
    share = DashboardShare(
        dashboard_id=dashboard.id,
        token=secrets.token_urlsafe(32),
        is_public=payload.is_public,
        expires_at=expires,
        created_by=user.id,
    )
    db.add(share)
    db.flush()
    detail = ("public link" if share.is_public else "link for members") + (
        f", until {expires:%Y-%m-%d}" if expires else ""
    )
    record(
        db, user, dashboard.project_id, "shared", "dashboard", dashboard.id, dashboard.name, detail
    )
    db.commit()
    db.refresh(share)
    return _share_out(db, share)


@router.delete("/{dashboard_id}/shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_share(dashboard_id: int, share_id: int, db: DbSession, user: CurrentUser) -> Response:
    """Turn a link off (kept, so the list says when)."""
    dashboard = get_dashboard_or_404(db, dashboard_id, user, "editor")
    share = db.get(DashboardShare, share_id)
    if share is None or share.dashboard_id != dashboard.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found")
    if share.revoked_at is None:
        share.revoked_at = datetime.now(UTC)
        kind = "public link" if share.is_public else "link for members"
        record(
            db,
            user,
            dashboard.project_id,
            "revoked",
            "dashboard",
            dashboard.id,
            dashboard.name,
            kind,
        )
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- opening a link ----------


def _optional_user(request: Request, db: Session) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    session = auth.session_for_token(db, token) if token else None
    if session is None or session.user.is_disabled or session.user.must_change_password:
        return None
    return session.user


def shared_dashboard(token: str, request: Request, db: DbSession) -> Dashboard:
    """The dashboard behind a link, or why not: 404 (no such link, or not a member), 410
    (expired / revoked / public links turned off), 401 (members-only, not logged in)."""
    share = db.scalar(select(DashboardShare).where(DashboardShare.token == token))
    if share is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found")
    if not _active(db, share):
        raise HTTPException(status.HTTP_410_GONE, GONE)
    dashboard = db.get(Dashboard, share.dashboard_id)
    if dashboard is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found")
    if not share.is_public:
        user = _optional_user(request, db)
        if user is None:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Log in to open this link (project members only)."
            )
        require_role(db, user, dashboard.project_id, "viewer", "Link not found")
    request.state.share_public = share.is_public
    return dashboard


SharedDashboard = Annotated[Dashboard, Depends(shared_dashboard)]


class SharedOut(BaseModel):
    dashboard: DashboardOut
    charts: list[ChartOut]
    datasets: list[DatasetOut]
    # The opener's role in the project (None for a public link opened by a non-member).
    role: str | None


def _dashboard_chart_ids(dashboard: Dashboard) -> list[int]:
    return [int(t["chart_id"]) for t in dashboard.layout if t.get("type") == "chart"]


def _bare(dataset: DatasetOut) -> DatasetOut:
    """What a public page needs of a dataset: names, labels, formats; never SQL."""
    return dataset.model_copy(
        update={
            "sql": None,
            "sqllab_sql": "",
            "connection_name": "",
            "upload_source": None,
            "notes": [],
            "warnings": [],
            "metrics": [m.model_copy(update={"expression": ""}) for m in dataset.metrics],
        }
    )


@public_router.get("/{token}", response_model=SharedOut)
def open_shared(request: Request, dashboard: SharedDashboard, db: DbSession) -> SharedOut:
    ids = _dashboard_chart_ids(dashboard)
    charts = list(db.scalars(select(Chart).where(Chart.id.in_(ids)))) if ids else []
    dataset_ids = sorted(
        {c.dataset_id for c in charts}
        | {int(f["dataset_id"]) for f in dashboard.filters or [] if f.get("dataset_id")}
    )
    datasets = [dataset_out(db, get_dataset_or_404(db, i)) for i in dataset_ids]
    user = _optional_user(request, db)
    role = role_in(db, user, dashboard.project_id) if user else None
    return SharedOut(
        dashboard=dashboard_out(db, get_dashboard_or_404(db, dashboard.id)),
        charts=[chart_out(c) for c in charts],
        datasets=[_bare(d) for d in datasets],
        role=role,
    )


@public_router.post("/{token}/chart-data", response_model=ChartDataOut)
def shared_chart_data(
    payload: ChartDataRequest, dashboard: SharedDashboard, db: DbSession
) -> ChartDataOut:
    """What a Viewer may load: the dashboard's own charts (or narrower) and filters."""
    payload = payload.model_copy(update={"dashboard_id": dashboard.id})
    check_tile_query(db, dashboard, payload)
    return run_chart_data(db, payload, hide_sql=True)


@public_router.get("/{token}/values", response_model=ColumnValuesOut)
def shared_column_values(
    dashboard: SharedDashboard,
    db: DbSession,
    dataset_id: int,
    column: Annotated[str, Query(min_length=1, max_length=255)],
    q: Annotated[str | None, Query(max_length=200)] = None,
    filters: Annotated[str | None, Query(max_length=100_000)] = None,
    refresh: bool = False,
) -> ColumnValuesOut:
    parents = parse_filters(filters)
    check_filter_values(db, dashboard, dataset_id, column, parents)
    dataset = ensure_time_columns(db, dataset_id)
    return column_values_out(
        db, dataset, column, q, parents, refresh=refresh, limit=MAX_COLUMN_VALUES
    )


@public_router.get("/{token}/time-extent", response_model=TimeExtentOut)
def shared_time_extent(
    dashboard: SharedDashboard, db: DbSession, dataset_id: int, column: str | None = None
) -> TimeExtentOut:
    """For tiles of the dashboard's charts only."""
    ids = _dashboard_chart_ids(dashboard)
    used = set(db.scalars(select(Chart.dataset_id).where(Chart.id.in_(ids)))) if ids else set()
    if dataset_id not in used:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found")
    return time_extent_of(db, dataset_id, column)
