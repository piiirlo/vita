"""Stop a running user-DB query on the database itself (Part 17). No FastAPI imports.

The browser picks a run id and sends it with the query (SQL Lab's run, a chart-data
request). While the query runs, `running_queries` holds the database session running it
(Postgres backend pid, MySQL thread id); `cancel_run` connects to the same database with the
same credentials and runs `pg_cancel_backend(pid)` / `KILL QUERY <id>` (both allowed on a
user's own sessions). It works across backend workers because the row is in the metadata
DB. A Stop that arrives before the query started leaves a `cancelled` row: the query then
never runs.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.engines import ConnectionDetails, create_engine_for
from app.models import RunningQuery
from app.query.errors import QueryError

STOPPED = "The query was stopped."
# Connecting to send the cancel must never take long.
CANCEL_TIMEOUT_SECONDS = 5
# Rows left behind (a Stop after the query ended, a crashed worker) are dropped after this.
STALE_AFTER = "1 hour"


def stopped_error() -> QueryError:
    return QueryError("cancelled", STOPPED)


def _register(run_id: str, connection_id: int, backend_id: int) -> None:
    with SessionLocal() as db:
        row = db.get(RunningQuery, run_id)
        if row is not None:
            if row.cancelled:  # stopped before it started
                raise stopped_error()
            row.backend_id = backend_id
            row.connection_id = connection_id
        else:
            db.add(RunningQuery(run_id=run_id, connection_id=connection_id, backend_id=backend_id))
        try:
            db.commit()
        except IntegrityError:  # a Stop inserted the row meanwhile
            db.rollback()
            raise stopped_error() from None


def _finish(run_id: str) -> bool:
    """Forget the run; True when it was cancelled."""
    with SessionLocal() as db:
        cancelled = db.scalar(select(RunningQuery.cancelled).where(RunningQuery.run_id == run_id))
        db.execute(delete(RunningQuery).where(RunningQuery.run_id == run_id))
        db.commit()
    return bool(cancelled)


@contextmanager
def tracked(run_id: str | None, connection_id: int) -> Iterator[Callable[[int], None] | None]:
    """The `on_start` callback for run_query while the query is tracked under `run_id` (None:
    not tracked). A query that fails because it was stopped raises "cancelled", not the
    database's own "canceling statement due to user request"."""
    if run_id is None:
        yield None
        return

    def on_start(backend_id: int) -> None:
        _register(run_id, connection_id, backend_id)

    try:
        yield on_start
    except QueryError as error:
        if _finish(run_id) and error.kind != "cancelled":
            raise stopped_error() from error
        raise
    else:
        _finish(run_id)


def cancel_run(db: Session, run_id: str, details_for: Callable[[int], ConnectionDetails]) -> bool:
    """Stop the run on its database. True when a running query was told to stop. A run that
    hasn't started yet (or already ended) gets a `cancelled` mark: it will refuse to start;
    marks older than STALE_AFTER are dropped here."""
    db.execute(
        delete(RunningQuery).where(
            RunningQuery.started_at < func.now() - text(f"interval '{STALE_AFTER}'")
        )
    )
    db.commit()
    row = db.get(RunningQuery, run_id)
    if row is None:
        try:
            db.add(RunningQuery(run_id=run_id, cancelled=True))
            db.commit()
            return False
        except IntegrityError:  # it registered meanwhile
            db.rollback()
            row = db.get(RunningQuery, run_id)
            if row is None:
                return False
    db.execute(update(RunningQuery).where(RunningQuery.run_id == run_id).values(cancelled=True))
    db.commit()
    if row.backend_id is None or row.connection_id is None:
        return False
    _send_cancel(details_for(row.connection_id), row.backend_id)
    return True


def _send_cancel(details: ConnectionDetails, backend_id: int) -> None:
    engine = create_engine_for(details, query_timeout_seconds=CANCEL_TIMEOUT_SECONDS)
    try:
        raw = engine.raw_connection()
        try:
            conn: Any = raw.dbapi_connection
            with conn.cursor() as cur:
                if details.db_type == "postgresql":
                    cur.execute("SELECT pg_cancel_backend(%s)", (backend_id,))
                else:
                    cur.execute(f"KILL QUERY {int(backend_id)}")
            conn.rollback()
        finally:
            raw.close()
    finally:
        engine.dispose()
