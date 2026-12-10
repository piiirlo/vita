import logging
import time
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.auth import CurrentUser
from app.api.connections import connection_for, get_connection_or_404, saved_connection_details
from app.db import get_db
from app.engines import ConnectionDetails
from app.models import QueryHistory
from app.permissions import require_role
from app.query import DEFAULT_LIMIT, DEFAULT_TIMEOUT_SECONDS, QueryError, run_query
from app.query.cancel import cancel_run, tracked
from app.schemas.query import (
    CancelRequest,
    QueryErrorOut,
    QueryHistoryItem,
    QueryHistoryPage,
    QueryRequest,
    QueryResultOut,
)
from app.uploads.bootstrap import admin_details

router = APIRouter()
log = logging.getLogger(__name__)

DbSession = Annotated[Session, Depends(get_db)]


@router.post(
    "/query",
    response_model=QueryResultOut,
    responses={400: {"description": "The query failed", "model": QueryErrorOut}},
)
def post_query(payload: QueryRequest, db: DbSession, user: CurrentUser) -> QueryResultOut:
    """SQL Lab: editors and owners of the connection's project."""
    conn = connection_for(db, user, payload.connection_id)
    project_id = payload.project_id if conn.builtin is not None else None
    if project_id is not None:
        require_role(db, user, project_id, "editor", "Project not found")
    details = saved_connection_details(conn, project_id)
    connection_id = conn.id
    user_id = user.id
    db.close()  # don't hold a metadata-DB connection while the query runs

    started_at = datetime.now(UTC)
    started = time.perf_counter()
    entry = QueryHistory(
        connection_id=connection_id, sql=payload.sql, started_at=started_at, user_id=user_id
    )
    try:
        with tracked(payload.run_id, connection_id) as on_start:
            result = run_query(
                details,
                payload.sql,
                limit=payload.limit or DEFAULT_LIMIT,
                timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
                on_start=on_start,
            )
    except QueryError as error:
        entry.status = "error"
        entry.error_message = error.message
        entry.duration_ms = round((time.perf_counter() - started) * 1000)
        _log(db, entry)
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, QueryErrorOut(**asdict(error)).model_dump()
        ) from None

    entry.status = "success"
    entry.row_count = result.row_count
    entry.duration_ms = result.duration_ms
    _log(db, entry)
    return QueryResultOut.model_validate(asdict(result))


@router.post("/query/cancel", status_code=status.HTTP_204_NO_CONTENT)
def cancel_query(payload: CancelRequest, db: DbSession) -> Response:
    """Stop a run (SQL Lab's Stop, a chart tile that went away) on its database. Always 204:
    a run that already ended (or hasn't started) needs nothing more from the browser."""

    def details_for(connection_id: int) -> ConnectionDetails:
        conn = get_connection_or_404(db, connection_id)
        if conn.builtin is not None:  # it ran as a project's role (Part 18)
            return admin_details()
        return saved_connection_details(conn)

    try:
        cancel_run(db, payload.run_id, details_for)
    except Exception:  # the database is unreachable, the session ended: nothing to stop
        log.warning("Couldn't cancel run %s", payload.run_id, exc_info=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _log(db: Session, entry: QueryHistory) -> None:
    db.add(entry)
    db.commit()


@router.get("/query-history", response_model=QueryHistoryPage)
def get_query_history(
    db: DbSession,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    connection_id: int | None = None,
) -> QueryHistoryPage:
    """The user's own runs (an admin sees everyone's)."""
    base = select(QueryHistory)
    if not user.is_admin:
        base = base.where(QueryHistory.user_id == user.id)
    if connection_id is not None:
        base = base.where(QueryHistory.connection_id == connection_id)

    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.options(selectinload(QueryHistory.connection))
        .order_by(QueryHistory.started_at.desc(), QueryHistory.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return QueryHistoryPage(
        items=[QueryHistoryItem.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
