"""What a Viewer may load (Part 18). Viewers never send their own chart query or SQL: they
only load data for **saved charts on dashboards they can see**, with that dashboard's
filters and cross filters.

A dashboard tile sends the chart's saved query, or a narrower variant of it that the
frontend derives (`chartRequests` / `previousQuery`: a total without grain or dimensions,
the previous period, the donut / treemap total, the tile's range switch). So a viewer's
query must match the saved one field by field, where a field may only be the saved value
or "less" (empty, a prefix of the dimensions, a lower row limit); only the time range is
free (it is the dashboard time filter's job anyway).
"""

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chart, Dashboard, Dataset, User
from app.permissions import require_role
from app.schemas.charts import AppliedDashboardFilter, ChartDataRequest, ChartQuery

ONLY_DASHBOARDS = "Viewers can only load the charts of a dashboard."
NOT_THE_CHART = "Viewers can only load a chart as it was saved."


def _deny(message: str) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, message)


def _dashboard(db: Session, user: User, dashboard_id: int | None) -> Dashboard:
    if dashboard_id is None:
        raise _deny(ONLY_DASHBOARDS)
    dashboard = db.get(Dashboard, dashboard_id)
    if dashboard is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dashboard not found")
    require_role(db, user, dashboard.project_id, "viewer", "Dashboard not found")
    return dashboard


def _chart_ids(dashboard: Dashboard) -> set[int]:
    return {int(t["chart_id"]) for t in dashboard.layout if t.get("type") == "chart"}


def _base(ref: str | None) -> str | None:
    """ "order_date@month" -> "order_date"."""
    return ref.split("@", 1)[0] if ref else None


def _cross_columns(db: Session, dashboard: Dashboard) -> set[str]:
    """Columns a cross filter can come from: what the dashboard's charts group by."""
    columns: set[str] = set()
    stmt = select(Chart.params).where(Chart.id.in_(_chart_ids(dashboard)))
    rows: list[dict[str, Any] | None] = list(db.scalars(stmt))
    for params in rows:
        query: dict[str, Any] = (params or {}).get("query") or {}
        refs = [
            *(query.get("dimensions") or []),
            *(query.get("column_dimensions") or []),
            query.get("series"),
            (query.get("time") or {}).get("column"),
        ]
        columns.update(c for c in (_base(r) for r in refs) if c)
    return columns


def _check_filters(
    db: Session, dashboard: Dashboard, filters: list[AppliedDashboardFilter]
) -> None:
    """The dashboard's own filters (same id, kind and column), and cross filters on a
    column the dashboard's charts group by (when cross-filtering is on)."""
    defs = {d.get("id"): d for d in dashboard.filters or []}
    cross: set[str] | None = None
    for f in filters:
        own = defs.get(f.id)
        if own is not None:
            if own.get("kind") != f.kind or (f.kind != "time" and own.get("column") != f.column):
                raise _deny("This filter isn't one of the dashboard's.")
            continue
        if not dashboard.cross_filtering:
            raise _deny("This filter isn't one of the dashboard's.")
        if cross is None:
            cross = _cross_columns(db, dashboard)
        if f.kind == "range" or (f.column is not None and f.column not in cross):
            raise _deny("This filter isn't one of the dashboard's.")


def _empty(value: Any) -> bool:
    return value is None or value is False or value == []


def _same_or_less(
    saved: ChartQuery, asked: ChartQuery, raw_mode: bool, main_time: str | None
) -> bool:
    """`asked` is `saved` or narrower. The sort order is free (it never widens the data)."""
    s, a = saved.model_dump(mode="json"), asked.model_dump(mode="json")
    if a["dataset_id"] != s["dataset_id"] or a["filters"] != s["filters"]:
        return False
    for field in ("column_dimensions", "totals", "series", "bins", "series_limit"):
        if not (_empty(a[field]) or a[field] == s[field]):
            return False
    dims = a["dimensions"]
    if dims != s["dimensions"][: len(dims)]:
        return False
    if a["columns"] and not (raw_mode and a["columns"] == s["columns"]):
        return False
    if not (a["metrics"] == s["metrics"] or (raw_mode and not a["metrics"] and a["columns"])):
        return False
    if a["row_limit"] > s["row_limit"]:
        return False
    saved_time, time = s["time"] or {}, a["time"]
    if time is not None:
        if time["column"] not in (None, saved_time.get("column") or main_time):
            return False
        if time["grain"] not in (None, saved_time.get("grain")):
            return False
    return True


def check_chart_data_access(db: Session, user: User, payload: ChartDataRequest) -> None:
    """For a Viewer: the request must be a saved chart of a dashboard they can see (403)."""
    check_tile_query(db, _dashboard(db, user, payload.dashboard_id), payload)


def check_tile_query(db: Session, dashboard: Dashboard, payload: ChartDataRequest) -> None:
    """The request is a saved chart of this dashboard (or narrower) with its own filters:
    Viewers and share links (Part 18)."""
    if payload.chart_id is None or payload.chart_id not in _chart_ids(dashboard):
        raise _deny(ONLY_DASHBOARDS)
    chart = db.get(Chart, payload.chart_id)
    if chart is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chart not found")
    # The chart itself, a total (big number) and a big number's trend line.
    allowed = {chart.viz_type, "big_number"} | (
        {"line"} if chart.viz_type == "big_number" else set()
    )
    if payload.viz_type not in allowed:
        raise _deny(NOT_THE_CHART)
    params = chart.params or {}
    saved = ChartQuery.model_validate(params.get("query") or {})
    raw_mode = (params.get("display") or {}).get("mode") == "raw"
    main_time = db.scalar(select(Dataset.main_time_column).where(Dataset.id == chart.dataset_id))
    if not _same_or_less(saved, payload.query, raw_mode, main_time):
        raise _deny(NOT_THE_CHART)
    _check_filters(db, dashboard, payload.dashboard_filters)


def check_values_access(
    db: Session,
    user: User,
    dashboard_id: int | None,
    dataset_id: int,
    column: str,
    parents: list[AppliedDashboardFilter],
) -> None:
    """For a Viewer: the choices of a values filter of a dashboard they can see."""
    check_filter_values(db, _dashboard(db, user, dashboard_id), dataset_id, column, parents)


def check_filter_values(
    db: Session,
    dashboard: Dashboard,
    dataset_id: int,
    column: str,
    parents: list[AppliedDashboardFilter],
) -> None:
    """The choices of one of this dashboard's values filters."""
    if not any(
        d.get("kind") == "values"
        and d.get("dataset_id") == dataset_id
        and d.get("column") == column
        for d in dashboard.filters or []
    ):
        raise _deny("Viewers can only list the values of a dashboard filter.")
    _check_filters(db, dashboard, parents)
